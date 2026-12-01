import json
import os
import re
from datetime import datetime, timezone
from typing import Any

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from core.actions_sdk import ActionInput, ActionResult, run_action

DEFAULT_KEY_PREFIX = "prize_game"
REDIS_SOCKET_TIMEOUT_SECONDS = 1.5
REDIS_RETRIES = 1
SAFE_NAMESPACE_PART = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

STATUS_WON = "won"
STATUS_ALREADY_PARTICIPATED = "already_participated"
STATUS_POOL_EXHAUSTED = "prize_pool_exhausted"
STATUS_ANONYMOUS = "anonymous_not_allowed"
STATUS_NO_ENTRY_REQUESTED = "no_entry_requested"
STATUS_TECHNICAL_ERROR = "technical_error"
STATUS_CHECKED = "status_checked"

# Pitanja o vlastitom rezultatu ili preostalim nagradama. Takva poruka samo čita
# stanje u Redisu i nikad ne upisuje prijavu.
STATUS_REQUEST_PATTERN = re.compile(
    r"\b(jesam\s+li|da\s+li\s+sam)\s+(se\s+)?(što\s+|nešto\s+|nesto\s+)?"
    r"(osvoji\w*|dobi\w*|prijavi\w*)"
    r"|\b(što|sto|šta|sta)\s+sam\s+(osvoji\w*|dobi\w*)"
    r"|\bmoj\w*\s+(prijav\w*|nagrad\w*|rezultat\w*|status\w*)"
    r"|\bstatus\w*|\b(pre)?ostal\w*|\bjoš\s+(ima|dostupn\w*|slobodn\w*)|\bjos\s+(ima|dostupn\w*)"
    r"|\bima\s+li\s+(još|jos)"
    r"|\bdid\s+i\s+win|\bwhat\s+did\s+i\s+win|\bhave\s+i\s+(won|entered)"
    r"|\bam\s+i\s+(in|entered|a\s+winner)|\bmy\s+(entry|prize|result|status)"
    r"|\b(prizes?|rewards?)\s+(are\s+)?(left|remaining|still\s+available)"
    r"|\bremaining\s+prizes?|\bhow\s+many\s+prizes"
)
STATUS_ERROR_MESSAGE = (
    "Status nagradne igre „Najbrži prst” trenutačno ne mogu provjeriti zbog tehničkog "
    "problema. Pokušajte ponovno kasnije."
)

QUESTION_WORDS = {
    "who", "what", "when", "where", "why", "how", "which", "whose",
    "is", "are", "am", "do", "does", "did", "can", "could", "will",
    "would", "should", "shall", "may", "might", "must", "have", "has",
    "tko", "ko", "što", "sto", "šta", "sta", "kada", "kad", "gdje", "gde",
    "zašto", "zasto", "kako", "koji", "koja", "koje", "mogu", "smijem",
    "smem", "je", "li", "kdo", "kaj", "kdaj", "kje", "zakaj",
    "lahko", "ко", "шта", "када", "где", "зашто", "како", "који", "која",
    "које", "могу", "ли",
}
# Riječi kojima korisnik često započne odgovor („Da, prijavi me…”, „Ali ja želim…”).
# Preskaču se prije provjere je li poruka pitanje, pa „Da li…” i slovensko
# „Ali lahko…” i dalje ostaju pitanja.
LEADING_FILLER_WORDS = {
    "da", "ali", "pa", "i", "ok", "okej", "okay", "dobro", "naravno", "svakako",
    "yes", "yeah", "yep", "sure", "and", "so", "then", "да", "па",
}
# Upitna čestica „li” bilo gdje u rečenici („Da li mogu…”, „Mogu li…”).
QUESTION_PARTICLE_PATTERN = re.compile(r"\b(li|ли)\b")
# Izravna molba botu da korisnika prijavi („Možete li me prijaviti…?”,
# „Can you sign me up…?”). To je zahtjev za prijavom, a ne pitanje o pravilima.
# „Mogu li igrati?” / „Can I play?” namjerno nisu ovdje: to su pitanja o pravu
# sudjelovanja.
POLITE_ENTRY_REQUEST_PATTERN = re.compile(
    r"^(please\s+|molim\s+(vas|te)\s+)?"
    r"(("
    r"(can|could|would|will)\s+you\s+(please\s+)?"
    r"(sign\s+me\s+up|enter\s+me|register\s+me|add\s+me|count\s+me\s+in|put\s+me\s+down)"
    r")|("
    r"(da\s+li\s+)?(možete|možeš|mozete|mozes|biste|bi)\s+(li\s+)?"
    r"(da\s+)?me\s+(prijav\w*|upis\w*|upiš\w*|uključ\w*|ukljuc\w*)"
    r")|("
    r"(да\s+ли\s+)?(можете|можеш)\s+(ли\s+)?(да\s+)?ме\s+(пријав\w*|упиш\w*|укључ\w*)"
    r"))"
)
GAME_WORDS_PATTERN = re.compile(
    r"\b(prizes?|games?|giveaways?|contests?|draws?|competitions?|sweepstakes?"
    r"|najbr\w*|fastest finger|nagrad\w*|igr\w*|најбрж\w*|наград\w*|игр\w*)\b"
)
ENTRY_VERBS_PATTERN = re.compile(
    r"\b(enter|join|play|participate|register|sign\s+(me\s+)?up|count\s+me\s+in"
    r"|take\s+part|prijav\w*|sudjel\w*|učestv\w*|ucestv\w*|sodelova\w*|igrati|igram"
    r"|zaigra\w*|upiši|upisi|пријав\w*|учеств\w*|играти|играм|упиши)\b"
)
NEGATION_PATTERN = re.compile(
    r"\b(not|never|no|ne|nemoj\w*|neću|necu|nećem|necem|nočem|nocem|не|нећу|немој\w*)\b"
    r"|n['’]t\b"
)
INFORMATION_REQUEST_PATTERN = re.compile(
    r"\b(how|rules?|explain|tell\s+me|information|info|know|details?"
    r"|pravil\w*|objasn\w*|pojasn\w*|kako|reci\s+mi|informacij\w*|detalj\w*"
    r"|правил\w*|објасн\w*|како)\b"
)

NO_ENTRY_CONTEXT = (
    "The user did not clearly ask to enter the prize game, so no entry was recorded "
    "and no prize was assigned. The user was shown the rules summary."
)
SIGNED_IN_HINT = (
    "Vi ste poznati (prijavljeni) korisnik, pa ako još ne sudjelujete u igri, samo "
    "napišite: „Prijavi me u nagradnu igru”."
)
ANONYMOUS_HINT = (
    "Ovaj je razgovor anoniman, pa u njemu ne možete sudjelovati. Za sudjelovanje "
    "pokrenite novi razgovor kao poznati korisnik i napišite: „Prijavi me u nagradnu igru”."
)

TECHNICAL_ERROR_MESSAGE = (
    "Nažalost, vašu prijavu u nagradnu igru „Najbrži prst” trenutačno nije moguće obraditi "
    "zbog tehničkog problema. Trenutačno ne možemo potvrditi nikakvu prijavu ni nagradu, "
    "pa vam nagrada nije obećana. Pokušajte ponovno kasnije; ako je vaša prijava već "
    "evidentirana, tada ćete vidjeti njezin potvrđeni rezultat."
)

ANONYMOUS_MESSAGE = (
    "U nagradnoj igri „Najbrži prst” mogu sudjelovati samo prijavljeni (poznati) korisnici. "
    "Ovaj je razgovor anoniman, pa vašu prijavu nije bilo moguće evidentirati. Za "
    "sudjelovanje pokrenite novi razgovor kao poznati korisnik."
)

CLAIM_PRIZE_LUA = """
local winners_key = KEYS[1]
local awarded_count_key = KEYS[2]
local entries_key = KEYS[3]
local late_attempts_key = KEYS[4]

local participant = ARGV[1]
local participant_type = ARGV[2]
local conversation_id = ARGV[3]
local alias_count = tonumber(ARGV[4])
local first_alias_index = 5
local last_alias_index = first_alias_index + alias_count - 1
local first_prize_index = last_alias_index + 1
local prizes_total = #ARGV - first_prize_index + 1

local existing_entry = false
for index = first_alias_index, last_alias_index do
    existing_entry = redis.call('HGET', winners_key, ARGV[index])
    if existing_entry then
        break
    end
end

local awarded_count = tonumber(redis.call('GET', awarded_count_key) or '0')

if existing_entry then
    for index = first_alias_index, last_alias_index do
        redis.call('HSETNX', winners_key, ARGV[index], existing_entry)
    end
    return {'already_participated', existing_entry, awarded_count}
end

if awarded_count >= prizes_total then
    redis.call('SADD', late_attempts_key, participant)
    return {'prize_pool_exhausted', '', awarded_count}
end

local position = redis.call('INCR', awarded_count_key)
local prize = ARGV[first_prize_index + position - 1]
local now = redis.call('TIME')
local awarded_at_us = now[1] .. string.format('%06d', tonumber(now[2]))

local entry_id = redis.call(
    'XADD', entries_key, '*',
    'participant', participant,
    'participant_type', participant_type,
    'position', position,
    'prize', prize,
    'conversation_id', conversation_id,
    'awarded_at_us', awarded_at_us
)

local entry = cjson.encode({
    position = position,
    prize = prize,
    participant_type = participant_type,
    conversation_id = conversation_id,
    awarded_at_us = awarded_at_us,
    entry_id = entry_id
})

for index = first_alias_index, last_alias_index do
    redis.call('HSET', winners_key, ARGV[index], entry)
end

return {'won', entry, position}
"""


class GameConfigError(ValueError):
    pass


def handle(action_input: ActionInput) -> ActionResult:
    game_id = None
    prizes: list[str] = []

    try:
        key_prefix, game_id, prizes, rules_summary = read_game_config(action_input.config)

        participant_type, participant, aliases = resolve_participant(action_input)

        is_entry = is_explicit_entry_request(action_input.message.text)

        if not is_entry and is_status_request(action_input.message.text):
            return status_result(
                key_prefix, game_id, prizes, participant_type, participant, aliases
            )

        if not is_entry:
            return no_entry_requested_result(
                game_id,
                len(prizes),
                rules_summary,
                is_signed_in=participant is not None,
            )

        if participant is None:
            return anonymous_result(game_id, len(prizes))

        redis_client = create_redis_client()
        claim_prize = redis_client.register_script(CLAIM_PRIZE_LUA)

        status, raw_entry, awarded_count = claim_prize(
            keys=game_keys(key_prefix, game_id),
            args=[
                participant,
                participant_type,
                action_input.conversation.conversation_id or "",
                len(aliases),
                *aliases,
                *prizes,
            ],
        )

        entry = json.loads(raw_entry) if raw_entry else None

        return outcome_result(
            status=status,
            entry=entry,
            awarded_count=int(awarded_count),
            game_id=game_id,
            prizes=prizes,
            participant_type=participant_type,
            participant=participant,
        )

    except redis.exceptions.RedisError as exc:
        return technical_error_result(
            game_id, len(prizes), f"Redis error: {type(exc).__name__}"
        )
    except GameConfigError as exc:
        return technical_error_result(game_id, len(prizes), f"Invalid game config: {exc}")
    except Exception as exc:
        return technical_error_result(
            game_id, len(prizes), f"Unexpected error: {type(exc).__name__}"
        )


def read_game_config(config: dict[str, Any]) -> tuple[str, str, list[str], str]:
    key_prefix = config.get("key_prefix", DEFAULT_KEY_PREFIX)
    game_id = config.get("game_id")
    prizes = config.get("prizes")
    rules_summary = config.get("rules_summary")

    if not isinstance(key_prefix, str) or not SAFE_NAMESPACE_PART.match(key_prefix):
        raise GameConfigError("key_prefix must be a short identifier")

    if not isinstance(game_id, str) or not SAFE_NAMESPACE_PART.match(game_id):
        raise GameConfigError("game_id must be a short identifier")

    if not isinstance(prizes, list) or not prizes:
        raise GameConfigError("prizes must be a non-empty list")

    if not all(isinstance(prize, str) and prize.strip() for prize in prizes):
        raise GameConfigError("every prize must be a non-empty string")

    if not isinstance(rules_summary, str) or not rules_summary.strip():
        raise GameConfigError("rules_summary must be a non-empty string")

    return key_prefix, game_id, [prize.strip() for prize in prizes], rules_summary.strip()


def resolve_participant(
    action_input: ActionInput,
) -> tuple[str | None, str | None, list[str]]:
    user = action_input.user

    if user.is_anonymous:
        return None, None, []

    user_id = (user.user_id or "").strip()
    username = (user.username or "").strip()

    aliases = []
    if user_id:
        aliases.append(f"id:{user_id}")
    if username:
        aliases.append(f"username:{username}")

    if user_id:
        return "user_id", aliases[0], aliases

    if username:
        return "username", aliases[0], aliases

    return None, None, []


def is_explicit_entry_request(text: str) -> bool:
    normalized = " ".join(text.lower().split())

    if not normalized:
        return False

    words = [word.strip(".,!?:;\"'") for word in normalized.split(" ")]
    while (
        len(words) > 1
        and words[0] in LEADING_FILLER_WORDS
        and words[1] not in {"li", "ли"}
    ):
        words.pop(0)
    core_text = " ".join(word for word in words if word)
    first_word = words[0]

    asks_for_information = INFORMATION_REQUEST_PATTERN.search(normalized) is not None
    is_polite_entry_request = POLITE_ENTRY_REQUEST_PATTERN.match(core_text) is not None
    looks_like_question = not is_polite_entry_request and (
        normalized.endswith("?")
        or first_word in QUESTION_WORDS
        or QUESTION_PARTICLE_PATTERN.search(normalized) is not None
    )
    mentions_game = GAME_WORDS_PATTERN.search(normalized) is not None
    asks_to_enter = (
        is_polite_entry_request or ENTRY_VERBS_PATTERN.search(normalized) is not None
    )
    is_negated = NEGATION_PATTERN.search(normalized) is not None

    return (
        mentions_game
        and asks_to_enter
        and not looks_like_question
        and not asks_for_information
        and not is_negated
    )


def is_status_request(text: str) -> bool:
    normalized = " ".join(text.lower().split())
    return STATUS_REQUEST_PATTERN.search(normalized) is not None


def status_result(
    key_prefix: str,
    game_id: str,
    prizes: list[str],
    participant_type: str | None,
    participant: str | None,
    aliases: list[str],
) -> ActionResult:
    """Samo čitanje: vlastiti rezultat korisnika i broj preostalih nagrada.

    Korisnik vidi samo svoj zapis, nikad tko je osvojio ostale nagrade.
    """
    prizes_total = len(prizes)
    winners_key, awarded_count_key, _, late_attempts_key = game_keys(key_prefix, game_id)
    variables = base_variables(game_id, STATUS_CHECKED, prizes_total)
    variables["participant_type"] = participant_type
    variables["participant"] = participant
    variables["late_attempt"] = False

    try:
        redis_client = create_redis_client()
        awarded_count = int(redis_client.get(awarded_count_key) or 0)
        entry = None
        for alias in aliases:
            raw_entry = redis_client.hget(winners_key, alias)
            if raw_entry:
                entry = json.loads(raw_entry)
                break
        late_attempt = bool(
            participant and entry is None and redis_client.sismember(late_attempts_key, participant)
        )
    except (redis.exceptions.RedisError, ValueError) as exc:
        failed = technical_error_result(game_id, prizes_total, f"Status check failed: {type(exc).__name__}")
        failed.variables["status"] = STATUS_TECHNICAL_ERROR
        failed.assistant_message_override = STATUS_ERROR_MESSAGE
        failed.llm_context = "The prize game status could not be read. Do not state any result."
        return failed

    remaining = max(prizes_total - awarded_count, 0)
    variables["prizes_remaining"] = remaining
    variables["late_attempt"] = late_attempt
    remaining_line = (
        f"Preostalo nagrada: {remaining} od {prizes_total}."
        if remaining
        else f"Svih {prizes_total} nagrada već je dodijeljeno, pa je nagradni fond iscrpljen."
    )

    if participant is None:
        message = (
            f"Ovaj je razgovor anoniman, pa ne mogu provjeriti vašu prijavu. {remaining_line} "
            f"Za sudjelovanje pokrenite razgovor kao poznati korisnik."
        )
    elif entry is not None:
        variables["position"] = int(entry["position"])
        variables["prize"] = entry["prize"]
        variables["awarded_at"] = microseconds_to_iso(entry["awarded_at_us"])
        variables["entry_id"] = entry["entry_id"]
        message = (
            f"Vaša prijava u nagradnu igru „Najbrži prst” evidentirana je kao prijava br. "
            f"{variables['position']} i osvojili ste: {variables['prize']}. {remaining_line}"
        )
    elif late_attempt:
        message = (
            "Pokušali ste se prijaviti nakon što je nagradni fond već bio iscrpljen, pa "
            f"nagradu niste osvojili. {remaining_line}"
        )
    elif remaining:
        message = (
            f"Još niste sudjelovali u nagradnoj igri „Najbrži prst”. {remaining_line} "
            f"Za sudjelovanje napišite: „Prijavi me u nagradnu igru”."
        )
    else:
        message = f"Još niste sudjelovali u nagradnoj igri „Najbrži prst”. {remaining_line}"

    return ActionResult(
        ok=True,
        variables=variables,
        llm_context=(
            "The user's prize game status was read without recording an entry. "
            f"Prizes remaining: {remaining} of {prizes_total}."
        ),
        assistant_message_override=message,
    )


def create_redis_client() -> redis.Redis:
    return redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        decode_responses=True,
        socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        retry=Retry(NoBackoff(), REDIS_RETRIES),
    )


def game_keys(key_prefix: str, game_id: str) -> list[str]:
    namespace = f"{key_prefix}:{game_id}"

    return [
        f"{namespace}:winners",
        f"{namespace}:awarded_count",
        f"{namespace}:entries",
        f"{namespace}:late_attempts",
    ]


def microseconds_to_iso(awarded_at_us: str) -> str:
    timestamp = datetime.fromtimestamp(int(awarded_at_us) / 1_000_000, tz=timezone.utc)

    return timestamp.isoformat(timespec="microseconds").replace("+00:00", "Z")


def base_variables(game_id: str | None, status: str, prizes_total: int) -> dict[str, Any]:
    return {
        "game_id": game_id,
        "status": status,
        "participant_type": None,
        "participant": None,
        "position": None,
        "prize": None,
        "awarded_at": None,
        "prizes_total": prizes_total,
        "prizes_remaining": None,
        "entry_id": None,
    }


def anonymous_result(game_id: str, prizes_total: int) -> ActionResult:
    return ActionResult(
        ok=True,
        variables=base_variables(game_id, STATUS_ANONYMOUS, prizes_total),
        llm_context=(
            "The user is anonymous and is not allowed to enter the prize game. "
            "No entry was recorded and no prize was assigned."
        ),
        assistant_message_override=ANONYMOUS_MESSAGE,
    )


def no_entry_requested_result(
    game_id: str, prizes_total: int, rules_summary: str, is_signed_in: bool
) -> ActionResult:
    identity_hint = SIGNED_IN_HINT if is_signed_in else ANONYMOUS_HINT

    return ActionResult(
        ok=True,
        variables=base_variables(game_id, STATUS_NO_ENTRY_REQUESTED, prizes_total),
        llm_context=NO_ENTRY_CONTEXT,
        assistant_message_override=f"{rules_summary}\n\n{identity_hint}",
    )


def technical_error_result(
    game_id: str | None, prizes_total: int, diagnostic: str
) -> ActionResult:
    return ActionResult(
        ok=False,
        variables=base_variables(game_id, STATUS_TECHNICAL_ERROR, prizes_total),
        llm_context=(
            "The prize game entry could not be processed because of a technical error. "
            "No prize result is confirmed. Do not promise any prize."
        ),
        assistant_message_override=TECHNICAL_ERROR_MESSAGE,
        error=diagnostic,
    )


def outcome_result(
    status: str,
    entry: dict[str, Any] | None,
    awarded_count: int,
    game_id: str,
    prizes: list[str],
    participant_type: str,
    participant: str,
) -> ActionResult:
    prizes_total = len(prizes)
    variables = base_variables(game_id, status, prizes_total)
    variables["participant_type"] = participant_type
    variables["participant"] = participant
    variables["prizes_remaining"] = max(prizes_total - awarded_count, 0)

    if entry is not None:
        variables["position"] = int(entry["position"])
        variables["prize"] = entry["prize"]
        variables["awarded_at"] = microseconds_to_iso(entry["awarded_at_us"])
        variables["entry_id"] = entry["entry_id"]

    if status == STATUS_WON and entry is not None:
        message = (
            f"Čestitamo! Vaša prijava u nagradnu igru „Najbrži prst” je evidentirana. "
            f"Vi ste sudionik br. {variables['position']} i osvojili ste: "
            f"{variables['prize']}."
        )
        context = (
            f"The user's entry was recorded as valid entry #{variables['position']} "
            f"and the prize assigned is: {variables['prize']}."
        )
    elif status == STATUS_ALREADY_PARTICIPATED and entry is not None:
        message = (
            f"Već ste se prijavili u nagradnu igru „Najbrži prst”. Vaša prijava br. "
            f"{variables['position']} osvojila je: {variables['prize']}. Svaki korisnik "
            f"može sudjelovati samo jednom i osvojiti najviše jednu nagradu, pa se ovaj "
            f"novi pokušaj ne računa kao nova prijava."
        )
        context = (
            f"The user had already entered as entry #{variables['position']} and won "
            f"{variables['prize']}. No new prize was assigned."
        )
    elif status == STATUS_POOL_EXHAUSTED:
        message = (
            f"Hvala na interesu za nagradnu igru „Najbrži prst”. Nažalost, svih "
            f"{prizes_total} nagrada već je dodijeljeno, pa je nagradni fond iscrpljen i "
            f"nove prijave više ne mogu osvojiti nagradu."
        )
        context = (
            "The prize pool is exhausted. The user did not win a prize and no prize "
            "was assigned."
        )
    else:
        return technical_error_result(
            game_id, prizes_total, f"Unexpected game script status: {status}"
        )

    return ActionResult(
        ok=True,
        variables=variables,
        llm_context=context,
        assistant_message_override=message,
    )


if __name__ == "__main__":
    run_action(handle)
