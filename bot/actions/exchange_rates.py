"""Tečajna lista Hrvatske narodne banke (HNB) s Redis cacheom.

Tok:
1. iz poruke se prepoznaju valuta i, ako postoji, iznos za preračun;
2. tečajna lista čita se iz Redisa (ključ s rokom trajanja), a ako je nema,
   dohvaća se s javnog HNB API-ja i sprema u Redis;
3. ako HNB API nije dostupan, koristi se zadnja uspješno dohvaćena lista uz
   jasnu napomenu o datumu; ako ni nje nema, korisnik dobiva poruku da tečaj
   trenutačno nije dostupan (bez izmišljenih brojeva);
4. svi brojevi i preračuni računaju se ovdje, a odgovor je fiksni tekst
   (assistant_message_override), pa LLM ne može pogriješiti u iznosu.

Redis je samo ubrzanje: ako nije dostupan, akcija i dalje radi izravno s API-jem.
"""

import json
import os
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import redis
import requests
from redis.backoff import NoBackoff
from redis.retry import Retry

from core.actions_sdk import ActionInput, ActionResult, run_action

DEFAULT_API_URL = "https://api.hnb.hr/tecajn-eur/v3"
DEFAULT_CACHE_PREFIX = "hnb_rates"
DEFAULT_CACHE_TTL_SECONDS = 3600
DEFAULT_LAST_GOOD_TTL_SECONDS = 7 * 24 * 3600
DEFAULT_HTTP_TIMEOUT_SECONDS = 4
DEFAULT_CURRENCIES = ["USD", "GBP", "CHF", "BAM"]
REDIS_TIMEOUT_SECONDS = 1.0
MAX_AMOUNT = Decimal("1000000000")

STATUS_OK = "ok"
STATUS_UNSUPPORTED = "unsupported_currency"
STATUS_UNAVAILABLE = "rates_unavailable"

SOURCE_CACHE = "cache"
SOURCE_API = "hnb_api"
SOURCE_STALE = "stale_cache"

# Redoslijed je važan: specifični nazivi (australski dolar, češka kruna) provjeravaju
# se prije općih (dolar). Uzorci pokrivaju hrvatske padeže i engleske nazive.
CURRENCY_PATTERNS: list[tuple[str, str]] = [
    ("AUD", r"\baud\b|australsk\w*\s+dolar\w*|australian\s+dollars?"),
    ("CAD", r"\bcad\b|kanadsk\w*\s+dolar\w*|canadian\s+dollars?"),
    ("CZK", r"\bczk\b|češk\w*\s+krun\w*|cesk\w*\s+krun\w*|czech\s+korun\w*"),
    ("DKK", r"\bdkk\b|dansk\w*\s+krun\w*|danish\s+kron\w*"),
    ("NOK", r"\bnok\b|norvešk\w*\s+krun\w*|norvesk\w*\s+krun\w*|norwegian\s+kron\w*"),
    ("SEK", r"\bsek\b|švedsk\w*\s+krun\w*|svedsk\w*\s+krun\w*|swedish\s+kron\w*"),
    ("BAM", r"\bbam\b|konvertibiln\w*\s+mar\w*|\bmar(ka|ke|aka|ki|ku)\b|convertible\s+marks?"),
    ("USD", r"\busd\b|\$|dolar\w*|dollars?"),
    ("GBP", r"\bgbp\b|£|\bfunt\w*|pounds?(\s+sterling)?\b"),
    ("CHF", r"\bchf\b|\bfran(ak|ka|ku|kom|ci|aka|cima)\b|\bfranc\w*|swiss\s+francs?"),
    ("JPY", r"\bjpy\b|¥|\bjen(a|i|ima|ova)?\b|\byen\b"),
    ("HUF", r"\bhuf\b|forint\w*"),
    ("PLN", r"\bpln\b|zlot\w*"),
]
EUR_PATTERN = r"€|\beur(a|e|o|u|om|ima|os)?\b"
# Valute koje korisnici često traže, a HNB ih ne objavljuje u tečajnoj listi.
UNSUPPORTED_PATTERN = re.compile(
    r"\b(rsd|dinar\w*|rub|rubl\w*|rublj\w*|lir(a|e|i|u|ama)|liras?|cny|juan\w*|yuan"
    r"|bitcoin\w*|btc|kun(a|e|i|u|ama))\b"
)
AMOUNT_PATTERN = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.\s]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)(?![\w])")


class RatesUnavailableError(Exception):
    pass


def handle(action_input: ActionInput) -> ActionResult:
    config = action_input.config
    text = action_input.message.text
    default_currencies = [c.upper() for c in config.get("default_currencies", DEFAULT_CURRENCIES)]

    requested = find_currencies(text)
    if not requested and UNSUPPORTED_PATTERN.search(text.lower()):
        return unsupported_result()

    rates_payload, source, cache_status, fetch_error = load_rates(config)
    if rates_payload is None:
        return unavailable_result(cache_status, fetch_error)

    rates_by_code = {row["valuta"]: row for row in rates_payload["rates"]}
    currencies = [c for c in requested if c in rates_by_code] or [
        c for c in default_currencies if c in rates_by_code
    ]

    conversion = build_conversion(text, requested, rates_by_code)

    variables: dict[str, Any] = {
        "status": STATUS_OK,
        "source": source,
        "cache_status": cache_status,
        "fetched_at": rates_payload["fetched_at"],
        "date_applied": rates_payload["date_applied"],
        "rate_list_number": rates_payload["rate_list_number"],
        "currencies": currencies,
        "rates": {
            code: {
                "middle": rates_by_code[code]["srednji_tecaj"],
                "buying": rates_by_code[code]["kupovni_tecaj"],
                "selling": rates_by_code[code]["prodajni_tecaj"],
            }
            for code in currencies
        },
        "conversion": conversion,
        "error": fetch_error,
    }

    message = format_message(variables, rates_by_code)
    return ActionResult(
        ok=True,
        variables=variables,
        llm_context=message,
        assistant_message_override=message,
    )


# --- prepoznavanje valute i iznosa ---------------------------------------------


def find_currencies(text: str) -> list[str]:
    """Vraća valute redom kojim se pojavljuju u poruci (bez EUR)."""
    lowered = text.lower()
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []

    for code, pattern in CURRENCY_PATTERNS:
        for match in re.finditer(pattern, lowered):
            span = match.span()
            if any(span[0] < end and start < span[1] for start, end in taken):
                continue
            taken.append(span)
            found.append((span[0], code))

    ordered: list[str] = []
    for _, code in sorted(found):
        if code not in ordered:
            ordered.append(code)
    return ordered


def parse_amount(raw: str) -> Decimal | None:
    value = raw.replace(" ", "")
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", value):
        value = value.replace(".", "")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    if amount <= 0 or amount > MAX_AMOUNT:
        return None
    return amount


def currency_right_after(text: str, position: int) -> str | None:
    """Valuta napisana neposredno iza iznosa („100 dolara”, „50 EUR”, „20 €”)."""
    window = text[position:position + 30].lower()
    window = re.split(r"\s+(u|to|into|in|na|za)\s+", window, maxsplit=1)[0]
    if re.match(r"\s*(" + EUR_PATTERN + r")", window):
        return "EUR"
    for code, pattern in CURRENCY_PATTERNS:
        if re.match(r"\s*(" + pattern + r")", window):
            return code
    return None


def currency_right_before(text: str, position: int) -> str | None:
    """Oznaka valute ispred iznosa („$100”, „€50”, „USD 100”)."""
    window = text[max(0, position - 5):position].lower()
    if re.search(r"(€|\beur)\s*$", window):
        return "EUR"
    for code, pattern in CURRENCY_PATTERNS:
        if re.search(r"(" + pattern + r")\s*$", window):
            return code
    return None


def build_conversion(
    text: str, requested: list[str], rates_by_code: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    match = AMOUNT_PATTERN.search(text)
    if not match:
        return None

    amount = parse_amount(match.group(1))
    if amount is None:
        return None

    amount_currency = currency_right_after(text, match.end()) or currency_right_before(
        text, match.start()
    )
    foreign = [c for c in requested if c in rates_by_code]

    if amount_currency == "EUR" and foreign:
        source_code, target_code = "EUR", foreign[0]
    elif amount_currency in rates_by_code:
        source_code, target_code = amount_currency, "EUR"
    else:
        return None

    foreign_code = target_code if source_code == "EUR" else source_code
    middle = parse_rate(rates_by_code[foreign_code]["srednji_tecaj"])
    result = amount * middle if source_code == "EUR" else amount / middle

    return {
        "amount": str(amount),
        "from": source_code,
        "to": target_code,
        "rate_used": "middle",
        "result": str(result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
    }


# --- dohvat tečajne liste i cache ------------------------------------------------


def load_rates(
    config: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None, str, str | None]:
    """Vraća (lista, izvor, status cachea, pogreška dohvata)."""
    prefix = config.get("cache_prefix", DEFAULT_CACHE_PREFIX)
    latest_key = f"{prefix}:latest"
    last_good_key = f"{prefix}:last_good"
    client = create_redis_client()

    cached = redis_get_json(client, latest_key)
    if cached is not None:
        return cached, SOURCE_CACHE, "hit", None
    cache_status = "miss" if client is not None else "unavailable"

    try:
        payload = fetch_rates(
            config.get("api_url", DEFAULT_API_URL),
            float(config.get("http_timeout_seconds", DEFAULT_HTTP_TIMEOUT_SECONDS)),
        )
    except RatesUnavailableError as exc:
        stale = redis_get_json(client, last_good_key)
        if stale is not None:
            return stale, SOURCE_STALE, cache_status, str(exc)
        return None, None, cache_status, str(exc)

    ttl = int(config.get("cache_ttl_seconds", DEFAULT_CACHE_TTL_SECONDS))
    if redis_set_json(client, latest_key, payload, ttl) and redis_set_json(
        client, last_good_key, payload, DEFAULT_LAST_GOOD_TTL_SECONDS
    ):
        cache_status = "stored"
    return payload, SOURCE_API, cache_status, None


def fetch_rates(api_url: str, timeout: float) -> dict[str, Any]:
    try:
        response = requests.get(api_url, timeout=timeout)
        response.raise_for_status()
        rows = response.json()
    except requests.Timeout as exc:
        raise RatesUnavailableError("HNB API timeout") from exc
    except requests.HTTPError as exc:
        raise RatesUnavailableError(f"HNB API HTTP {exc.response.status_code}") from exc
    except (requests.RequestException, ValueError) as exc:
        raise RatesUnavailableError(f"HNB API error: {type(exc).__name__}") from exc

    if not isinstance(rows, list) or not rows:
        raise RatesUnavailableError("HNB API returned an empty or unexpected response")

    required = ("valuta", "srednji_tecaj", "kupovni_tecaj", "prodajni_tecaj", "datum_primjene")
    rates = []
    for row in rows:
        if not isinstance(row, dict) or not all(row.get(field) for field in required):
            continue
        try:
            parse_rate(row["srednji_tecaj"])
        except (InvalidOperation, ValueError):
            continue
        rates.append({field: str(row[field]) for field in required})

    if not rates:
        raise RatesUnavailableError("HNB API response has no valid rates")

    return {
        "date_applied": rates[0]["datum_primjene"],
        "rate_list_number": str(rows[0].get("broj_tecajnice", "")),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rates": rates,
    }


def create_redis_client() -> redis.Redis | None:
    try:
        client = redis.Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            decode_responses=True,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), 0),
        )
        client.ping()
        return client
    except redis.exceptions.RedisError:
        return None


def redis_get_json(client: redis.Redis | None, key: str) -> dict[str, Any] | None:
    if client is None:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except (redis.exceptions.RedisError, ValueError):
        return None


def redis_set_json(client: redis.Redis | None, key: str, value: dict[str, Any], ttl: int) -> bool:
    if client is None:
        return False
    try:
        client.set(key, json.dumps(value, ensure_ascii=False), ex=ttl)
        return True
    except redis.exceptions.RedisError:
        return False


# --- oblikovanje odgovora ----------------------------------------------------------


def parse_rate(raw: str) -> Decimal:
    return Decimal(str(raw).replace(",", "."))


def format_number(value: Decimal | str, decimals: int) -> str:
    number = Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    integer, _, fraction = f"{number:f}".partition(".")
    sign = "-" if integer.startswith("-") else ""
    integer = integer.lstrip("-")
    groups = []
    while len(integer) > 3:
        groups.insert(0, integer[-3:])
        integer = integer[:-3]
    groups.insert(0, integer)
    result = sign + ".".join(groups)
    return f"{result},{fraction}" if decimals else result


def format_date(iso_date: str) -> str:
    try:
        return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%d.%m.%Y.")
    except ValueError:
        return iso_date


def format_message(variables: dict[str, Any], rates_by_code: dict[str, dict[str, Any]]) -> str:
    date_text = format_date(variables["date_applied"])
    lines = [f"Tečajna lista HNB-a za {date_text} (iznos strane valute za 1 EUR):"]

    for code in variables["currencies"]:
        row = rates_by_code[code]
        lines.append(
            f"- {code}: srednji {format_number(parse_rate(row['srednji_tecaj']), 4)}, "
            f"kupovni {format_number(parse_rate(row['kupovni_tecaj']), 4)}, "
            f"prodajni {format_number(parse_rate(row['prodajni_tecaj']), 4)}"
        )

    conversion = variables["conversion"]
    if conversion:
        lines.append(
            f"Preračun po srednjem tečaju: {format_number(conversion['amount'], 2)} "
            f"{conversion['from']} = {format_number(conversion['result'], 2)} {conversion['to']}."
        )

    if variables["source"] == SOURCE_STALE:
        lines.append(
            f"Napomena: HNB-ov servis trenutačno nije dostupan, pa prikazujem zadnju "
            f"dohvaćenu tečajnu listu (za {date_text})."
        )

    lines.append(
        "Izvor: Hrvatska narodna banka. Tečaj banke pri stvarnoj konverziji može se "
        "razlikovati od srednjeg tečaja HNB-a."
    )
    return "\n".join(lines)


def unsupported_result() -> ActionResult:
    message = (
        "Tu valutu HNB ne objavljuje u tečajnoj listi. Mogu vam dati tečaj za: AUD, CAD, "
        "CHF, CZK, DKK, GBP, HUF, JPY, NOK, PLN, SEK, USD i BAM."
    )
    return ActionResult(
        ok=True,
        variables={"status": STATUS_UNSUPPORTED, "currencies": [], "conversion": None},
        llm_context=message,
        assistant_message_override=message,
    )


def unavailable_result(cache_status: str, error: str | None) -> ActionResult:
    message = (
        "Tečajnu listu HNB-a trenutačno ne mogu dohvatiti, pa vam ne mogu navesti točan "
        "tečaj. Pokušajte ponovno za nekoliko minuta ili pogledajte tečajnu listu na "
        "stranici hnb.hr."
    )
    return ActionResult(
        ok=False,
        variables={"status": STATUS_UNAVAILABLE, "cache_status": cache_status, "conversion": None},
        llm_context=message,
        assistant_message_override=message,
        error=error,
    )


if __name__ == "__main__":
    run_action(handle)
