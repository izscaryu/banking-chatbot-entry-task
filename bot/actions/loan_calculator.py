"""Informativni izračun mjesečne rate kredita (anuitet).

Iz poruke se prepoznaju vrsta kredita, iznos i rok otplate. Kamatne stope i
dopušteni rasponi čitaju se iz konfiguracije rute u routes.yaml (iste vrijednosti
navedene su u corpus/loans.md). Izračun radi Python, a korisnik dobiva fiksni
tekst (assistant_message_override), pa LLM ne može pogriješiti u iznosu rate.

Formula anuiteta: rata = P * r / (1 - (1 + r) ** -n),
gdje je P iznos kredita, r mjesečna kamatna stopa, a n broj mjeseci.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, getcontext
from typing import Any

from core.actions_sdk import ActionInput, ActionResult, run_action

getcontext().prec = 28

STATUS_OK = "calculated"
STATUS_NEEDS_INPUT = "needs_input"
STATUS_OUT_OF_RANGE = "out_of_range"
STATUS_CONFIG_ERROR = "config_error"

CENT = Decimal("0.01")

# Redoslijed: prvo specifične vrste, a gotovinski kredit je zadana vrsta.
LOAN_TYPE_PATTERNS: list[tuple[str, str]] = [
    ("housing", r"stamben\w*|hipotek\w*|nekretnin\w*|\bstan(a|om)?\b|\bkuć\w*|\bkuc(a|e|u)\b"
                r"|housing|mortgage|home\s+loan|\bhouse\b|apartment"),
    ("car", r"\bauto\w*|automobil\w*|vozil\w*|\bcar\b|vehicle"),
    ("personal", r"gotovinsk\w*|nenamjensk\w*|potrošač\w*|personal|cash\s+loan"),
]

NUMBER = r"\d{1,3}(?:[.\s]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
TERM_PATTERN = re.compile(
    rf"(?P<value>{NUMBER})\s*(?P<unit>godin\w*|god\.?|g\.|years?|yrs?|mjesec\w*|mj\.?|months?)",
    re.IGNORECASE,
)
AMOUNT_PATTERN = re.compile(
    rf"(?P<prefix>€|eur\s*)?(?P<value>{NUMBER})\s*(?P<mult>tisuć\w*|tisuc\w*|thousand|k\b)?"
    r"\s*(?P<suffix>€|eur\w*|euros?)?",
    re.IGNORECASE,
)


def handle(action_input: ActionInput) -> ActionResult:
    products = action_input.config.get("products")
    if not isinstance(products, dict) or not products:
        return ActionResult(
            ok=False,
            variables={"status": STATUS_CONFIG_ERROR},
            error="Missing 'products' in action config.",
        )

    text = action_input.message.text
    loan_type = detect_loan_type(text)
    product = products.get(loan_type)
    if not isinstance(product, dict):
        return ActionResult(
            ok=False,
            variables={"status": STATUS_CONFIG_ERROR, "loan_type": loan_type},
            error=f"Missing product config for '{loan_type}'.",
        )

    try:
        annual_rate = Decimal(str(product["annual_rate_percent"]))
        min_amount, max_amount = Decimal(str(product["min_amount"])), Decimal(str(product["max_amount"]))
        min_years, max_years = int(product["min_years"]), int(product["max_years"])
        name = str(product["name"])
    except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
        return ActionResult(
            ok=False,
            variables={"status": STATUS_CONFIG_ERROR, "loan_type": loan_type},
            error=f"Invalid product config for '{loan_type}': {type(exc).__name__}",
        )

    term_months, term_span = parse_term(text)
    principal = parse_principal(text, term_span)

    variables: dict[str, Any] = {
        "status": STATUS_NEEDS_INPUT,
        "loan_type": loan_type,
        "product_name": name,
        "annual_rate_percent": str(annual_rate),
        "principal": str(principal) if principal is not None else None,
        "term_months": term_months,
        "monthly_payment": None,
        "total_paid": None,
        "total_interest": None,
    }

    if principal is None or term_months is None:
        missing = []
        if principal is None:
            missing.append("iznos kredita")
        if term_months is None:
            missing.append("rok otplate")
        message = (
            f"Za izračun rate trebam još: {' i '.join(missing)}. Napišite, na primjer: "
            f"„Kolika je rata za {format_eur(Decimal(20000), 0)} € na 5 godina?” ili "
            f"„Izračunaj stambeni kredit od {format_eur(Decimal(150000), 0)} € na 25 godina”."
        )
        variables["missing"] = missing
        return result(variables, message)

    problems = []
    if not min_amount <= principal <= max_amount:
        problems.append(
            f"iznos mora biti od {format_eur(min_amount, 0)} do {format_eur(max_amount, 0)} EUR"
        )
    if not min_years * 12 <= term_months <= max_years * 12:
        problems.append(f"rok otplate mora biti od {min_years} do {max_years} godina")
    if problems:
        variables["status"] = STATUS_OUT_OF_RANGE
        message = (
            f"Za {name.lower()} {' i '.join(problems)}. Pošaljite iznos i rok unutar tih "
            f"granica pa ću izračunati okvirnu ratu."
        )
        return result(variables, message)

    monthly = annuity(principal, annual_rate, term_months)
    total_paid = (monthly * term_months).quantize(CENT, rounding=ROUND_HALF_UP)
    total_interest = (total_paid - principal).quantize(CENT, rounding=ROUND_HALF_UP)

    variables.update(
        status=STATUS_OK,
        monthly_payment=str(monthly),
        total_paid=str(total_paid),
        total_interest=str(total_interest),
    )
    message = "\n".join([
        f"Okvirni izračun ({name.lower()}, demo kamatna stopa {format_percent(annual_rate)} fiksno):",
        f"- iznos kredita: {format_eur(principal)} EUR",
        f"- rok otplate: {format_term(term_months)}",
        f"- mjesečna rata: {format_eur(monthly)} EUR",
        f"- ukupno za otplatu: {format_eur(total_paid)} EUR, od čega kamate {format_eur(total_interest)} EUR",
        "Izračun je informativan i ne uključuje naknade ni efektivnu kamatnu stopu (EKS). "
        "Konačni uvjeti ovise o procjeni kreditne sposobnosti.",
    ])
    return result(variables, message)


def result(variables: dict[str, Any], message: str) -> ActionResult:
    return ActionResult(
        ok=True,
        variables=variables,
        llm_context=message,
        assistant_message_override=message,
    )


# --- prepoznavanje iz poruke ---------------------------------------------------


def detect_loan_type(text: str) -> str:
    lowered = text.lower()
    for loan_type, pattern in LOAN_TYPE_PATTERNS:
        if re.search(pattern, lowered):
            return loan_type
    return "personal"


def to_decimal(raw: str) -> Decimal | None:
    value = raw.replace(" ", "")
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", value):
        value = value.replace(".", "")
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def parse_term(text: str) -> tuple[int | None, tuple[int, int] | None]:
    match = TERM_PATTERN.search(text)
    if not match:
        return None, None
    value = to_decimal(match.group("value"))
    if value is None or value <= 0:
        return None, match.span()
    unit = match.group("unit").lower()
    months = value if unit.startswith(("mj", "mjesec", "month")) else value * 12
    if months != months.to_integral_value():
        return None, match.span()
    return int(months), match.span()


def parse_principal(text: str, term_span: tuple[int, int] | None) -> Decimal | None:
    candidates: list[tuple[int, Decimal]] = []
    for match in AMOUNT_PATTERN.finditer(text):
        if term_span and match.start("value") < term_span[1] and term_span[0] < match.end("value"):
            continue
        value = to_decimal(match.group("value"))
        if value is None or value <= 0:
            continue
        if match.group("mult"):
            value *= 1000
        has_currency = bool(match.group("prefix") or match.group("suffix"))
        # Iznos s oznakom valute ima prednost; inače se uzima broj od barem 100.
        if has_currency or value >= 100:
            candidates.append((1 if has_currency else 0, value))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][1].quantize(CENT, rounding=ROUND_HALF_UP)


# --- izračun i oblikovanje -------------------------------------------------------


def annuity(principal: Decimal, annual_rate_percent: Decimal, months: int) -> Decimal:
    monthly_rate = annual_rate_percent / Decimal(100) / Decimal(12)
    if monthly_rate == 0:
        payment = principal / months
    else:
        payment = principal * monthly_rate / (1 - (1 + monthly_rate) ** -months)
    return payment.quantize(CENT, rounding=ROUND_HALF_UP)


def format_eur(value: Decimal, decimals: int = 2) -> str:
    number = value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    integer, _, fraction = f"{number:f}".partition(".")
    groups = []
    while len(integer) > 3:
        groups.insert(0, integer[-3:])
        integer = integer[:-3]
    groups.insert(0, integer)
    joined = ".".join(groups)
    return f"{joined},{fraction}" if decimals else joined


def format_percent(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",") + " %"


def format_term(months: int) -> str:
    years, rest = divmod(months, 12)
    if rest == 0:
        return (
            f"{years} {plural(years, 'godina', 'godine', 'godina')} "
            f"({months} {plural(months, 'mjesec', 'mjeseca', 'mjeseci')})"
        )
    return f"{months} {plural(months, 'mjesec', 'mjeseca', 'mjeseci')}"


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


if __name__ == "__main__":
    run_action(handle)
