"""Testovi kreditnog kalkulatora (bot/actions/loan_calculator.py).

Pokretanje iz korijena projekta:
    docker compose exec api uv run python bot/tests/loan_calculator_test.py

Provjerava formulu anuiteta, prepoznavanje iznosa, roka i vrste kredita,
granice proizvoda, poruke kada podatak nedostaje i da se demo kamatne stope
u routes.yaml slažu s tablicom u corpus/loans.md.
"""

import json
import os
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACTION_SCRIPT = PROJECT_ROOT / "bot" / "actions" / "loan_calculator.py"

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(ACTION_SCRIPT.parent))
import loan_calculator  # noqa: E402

failures: list[str] = []


def check(name: str, condition: bool, detail: Any = "") -> None:
    if condition:
        print(f"PASS  {name}")
    else:
        failures.append(name)
        print(f"FAIL  {name}  {detail}")


def route_config() -> dict[str, Any]:
    routes = yaml.safe_load((PROJECT_ROOT / "bot" / "routes.yaml").read_text(encoding="utf-8"))
    route = next(r for r in routes["routes"] if r["id"] == "loan_calculator")
    return route["on_enter"]["config"]


def run_action(message: str, config: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "event": "route_entry",
        "user": {"user_id": None, "username": None, "is_anonymous": True},
        "conversation": {"conversation_id": "loan-calculator-test"},
        "message": {"text": message},
        "route": {"id": "loan_calculator", "name": "Loan Calculator", "description": "test"},
        "config": config,
    }
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    completed = subprocess.run(
        [sys.executable, str(ACTION_SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        cwd=str(PROJECT_ROOT),
    )
    lines = [line for line in completed.stdout.strip().splitlines() if line.strip()]
    assert len(lines) == 1, f"action must print exactly one JSON line, got: {completed.stdout!r}"
    return json.loads(lines[0])


def reference_annuity(principal: float, annual_rate_percent: float, months: int) -> float:
    r = annual_rate_percent / 100 / 12
    return principal * r / (1 - (1 + r) ** -months)


# --- testovi ---------------------------------------------------------------


def test_formula() -> None:
    for principal, rate, months in [(20000, 6.99, 60), (150000, 3.49, 300), (10000, 5.49, 48), (1000, 6.99, 12)]:
        got = loan_calculator.annuity(Decimal(principal), Decimal(str(rate)), months)
        expected = round(reference_annuity(principal, rate, months), 2)
        check(f"annuity {principal} EUR, {rate} %, {months} months", abs(float(got) - expected) < 0.01, (got, expected))
    check("annuity with zero interest", loan_calculator.annuity(Decimal(1200), Decimal(0), 12) == Decimal("100.00"))


def test_parsing() -> None:
    term_cases = {
        "na 5 godina": 60, "for 10 years": 120, "36 mjeseci": 36, "24 months": 24,
        "na 25 god.": 300, "na 1 godinu": 12,
    }
    for text, expected in term_cases.items():
        months, _ = loan_calculator.parse_term(text)
        check(f"term {text!r}", months == expected, months)

    amount_cases = {
        "Kolika je rata za 20.000 € na 5 godina?": "20000.00",
        "rata za 20000 eura na 5 godina": "20000.00",
        "kredit od 150 000 EUR na 25 godina": "150000.00",
        "20 tisuća eura na 5 godina": "20000.00",
        "15k eura na 4 godine": "15000.00",
        "Kolika je rata za 8000 na 36 mjeseci?": "8000.00",
    }
    for text, expected in amount_cases.items():
        _, span = loan_calculator.parse_term(text)
        value = loan_calculator.parse_principal(text, span)
        check(f"amount {text!r}", value is not None and str(value) == expected, value)

    type_cases = {
        "stambeni kredit od 120.000 €": "housing",
        "mortgage of 200000 euros": "housing",
        "auto kredit od 15.000 eura": "car",
        "car loan 10000 euros": "car",
        "gotovinski kredit 5000 eura": "personal",
        "kredit od 5000 eura na 2 godine": "personal",
    }
    for text, expected in type_cases.items():
        got = loan_calculator.detect_loan_type(text)
        check(f"loan type {text!r}", got == expected, got)


def test_action(config: dict[str, Any]) -> None:
    ok = run_action("Kolika bi mi bila rata za kredit od 20.000 eura na 5 godina?", config)
    v = ok["variables"]
    expected = round(reference_annuity(20000, 6.99, 60), 2)
    check("action: personal loan calculated", ok["ok"] and v["status"] == "calculated"
          and v["loan_type"] == "personal" and v["term_months"] == 60, v)
    check("action: monthly payment matches reference", abs(float(v["monthly_payment"]) - expected) < 0.01,
          (v["monthly_payment"], expected))
    check("action: total interest is consistent",
          Decimal(v["total_paid"]) - Decimal(v["principal"]) == Decimal(v["total_interest"]), v)
    message = ok["assistant_message_override"]
    check("action: message shows Croatian formatted payment",
          loan_calculator.format_eur(Decimal(v["monthly_payment"])) in message and "EKS" in message, message)

    housing = run_action("Izračunaj ratu stambenog kredita od 150.000 € na 25 godina", config)["variables"]
    check("action: housing loan uses housing rate", housing["loan_type"] == "housing"
          and housing["annual_rate_percent"] == "3.49" and housing["status"] == "calculated", housing)

    missing_term = run_action("Koliko bih mjesečno plaćao za auto kredit od 15.000 eura?", config)
    check("action: missing term asks for it", missing_term["variables"]["status"] == "needs_input"
          and missing_term["variables"]["missing"] == ["rok otplate"]
          and "rok otplate" in missing_term["assistant_message_override"], missing_term)

    missing_both = run_action("Izračunaj mi kredit", config)["variables"]
    check("action: missing amount and term", missing_both["missing"] == ["iznos kredita", "rok otplate"], missing_both)

    too_big = run_action("Gotovinski kredit od 90.000 eura na 5 godina", config)
    check("action: amount above product limit is explained", too_big["variables"]["status"] == "out_of_range"
          and "50.000" in too_big["assistant_message_override"]
          and too_big["variables"]["monthly_payment"] is None, too_big)

    too_long = run_action("Auto kredit od 10.000 eura na 15 godina", config)
    check("action: term above product limit is explained", too_long["variables"]["status"] == "out_of_range"
          and "od 1 do 8 godina" in too_long["assistant_message_override"], too_long)

    broken = run_action("Kolika je rata za 20.000 € na 5 godina?", {})
    check("action: missing config fails safely", not broken["ok"]
          and broken["variables"]["status"] == "config_error" and broken["assistant_message_override"] is None, broken)


def test_config_matches_corpus(config: dict[str, Any]) -> None:
    corpus = (PROJECT_ROOT / "bot" / "corpus" / "loans.md").read_text(encoding="utf-8")
    for key, product in config["products"].items():
        row = next((line for line in corpus.splitlines() if line.startswith(f"| {product['name']} |")), None)
        check(f"corpus row exists for {key}", row is not None)
        if row is None:
            continue
        numbers = [n.replace(".", "").replace(",", ".") for n in re.findall(r"\d[\d.,]*", row)]
        expected = [
            str(Decimal(str(product["annual_rate_percent"]))),
            str(product["min_amount"]), str(product["max_amount"]),
            str(product["min_years"]), str(product["max_years"]),
        ]
        check(f"corpus values match routes.yaml for {key}", numbers == expected, (numbers, expected))


def main() -> int:
    config = route_config()
    test_formula()
    test_parsing()
    test_action(config)
    test_config_matches_corpus(config)

    print()
    if failures:
        print(f"{len(failures)} FAILED: {failures}")
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
