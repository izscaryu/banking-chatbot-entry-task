"""Testovi akcije tečajne liste HNB-a (bot/actions/exchange_rates.py).

Pokretanje iz korijena projekta:
    docker compose exec api uv run python bot/tests/exchange_rates_test.py

Akcija se pokreće kao zaseban proces, isto kao na platformi. Testovi koriste
stvarni HNB API (potreban je internet) i privremene Redis ključeve koji se na
kraju brišu. Kvar API-ja simulira se lokalnim HTTP serverom.
"""

import json
import os
import subprocess
import sys
import threading
import uuid
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import redis

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACTION_SCRIPT = PROJECT_ROOT / "bot" / "actions" / "exchange_rates.py"
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"
HNB_API_URL = "https://api.hnb.hr/tecajn-eur/v3"

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(ACTION_SCRIPT.parent))
import exchange_rates  # noqa: E402

failures: list[str] = []
created_prefixes: list[str] = []


def check(name: str, condition: bool, detail: Any = "") -> None:
    if condition:
        print(f"PASS  {name}")
    else:
        failures.append(name)
        print(f"FAIL  {name}  {detail}")


def new_prefix() -> str:
    prefix = f"hnb_rates_test_{uuid.uuid4().hex[:10]}"
    created_prefixes.append(prefix)
    return prefix


def run_action(
    message: str, config: dict[str, Any], redis_url: str = REDIS_URL
) -> dict[str, Any]:
    payload = {
        "event": "route_entry",
        "user": {"user_id": None, "username": None, "is_anonymous": True},
        "conversation": {"conversation_id": "exchange-rates-test"},
        "message": {"text": message},
        "route": {"id": "exchange_rates", "name": "Exchange Rates", "description": "test"},
        "config": config,
    }
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    env["REDIS_URL"] = redis_url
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


def config_for(prefix: str, api_url: str = HNB_API_URL) -> dict[str, Any]:
    return {
        "api_url": api_url,
        "http_timeout_seconds": 4,
        "cache_prefix": prefix,
        "cache_ttl_seconds": 3600,
        "default_currencies": ["USD", "GBP", "CHF", "BAM"],
    }


class FakeHnbHandler(BaseHTTPRequestHandler):
    responses = {
        "/empty": (200, "[]"),
        "/html": (200, "<html>maintenance</html>"),
        "/missing-fields": (200, json.dumps([{"valuta": "USD"}])),
        "/server-error": (500, "error"),
    }

    def do_GET(self) -> None:  # noqa: N802
        status, body = self.responses.get(self.path, (404, "not found"))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, *args: Any) -> None:
        pass


def start_fake_server() -> tuple[HTTPServer, str]:
    server = HTTPServer(("127.0.0.1", 0), FakeHnbHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


# --- testovi ---------------------------------------------------------------


def test_parsing() -> None:
    cases = {
        "Koliki je tečaj dolara?": ["USD"],
        "What is the euro to dollar exchange rate?": ["USD"],
        "Koliko je 50 funti u eurima?": ["GBP"],
        "Tečaj australskog dolara i kanadskog dolara": ["AUD", "CAD"],
        "Koliko vrijedi švicarski franak?": ["CHF"],
        "Preračunaj 200 eura u konvertibilne marke": ["BAM"],
        "Tečaj češke krune": ["CZK"],
        "How many yen for one euro?": ["JPY"],
        "Pokaži mi tečajnu listu": [],
    }
    for text, expected in cases.items():
        found = exchange_rates.find_currencies(text)
        check(f"parse currencies {text!r}", found == expected, found)

    amounts = {"100": "100", "1.000": "1000", "1.250,50": "1250.50", "12,5": "12.5", "2.5": "2.5"}
    for raw, expected in amounts.items():
        value = exchange_rates.parse_amount(raw)
        check(f"parse amount {raw!r}", value == Decimal(expected), value)
    check("parse amount rejects zero", exchange_rates.parse_amount("0") is None)

    rates = {"USD": {"srednji_tecaj": "1,100000"}, "GBP": {"srednji_tecaj": "0,850000"}}
    to_eur = exchange_rates.build_conversion("Koliko je 110 dolara u eurima?", ["USD"], rates)
    check("conversion USD -> EUR", to_eur and to_eur["from"] == "USD" and to_eur["to"] == "EUR"
          and to_eur["result"] == "100.00", to_eur)
    from_eur = exchange_rates.build_conversion("Convert 200 euros to pounds", ["GBP"], rates)
    check("conversion EUR -> GBP", from_eur and from_eur["from"] == "EUR" and from_eur["to"] == "GBP"
          and from_eur["result"] == "170.00", from_eur)
    symbol = exchange_rates.build_conversion("How much is $55 in euros?", ["USD"], rates)
    check("conversion with $ symbol", symbol and symbol["from"] == "USD" and symbol["result"] == "50.00", symbol)
    check("no conversion without amount",
          exchange_rates.build_conversion("Tečaj dolara", ["USD"], rates) is None)
    check("formats Croatian numbers",
          exchange_rates.format_number(Decimal("1234.5"), 2) == "1.234,50"
          and exchange_rates.format_number(Decimal("1.0907"), 4) == "1,0907")


def test_live_api_and_cache(redis_client: redis.Redis) -> None:
    prefix = new_prefix()
    config = config_for(prefix)

    first = run_action("Koliki je tečaj dolara?", config)
    v = first["variables"]
    check("live: ok result", first["ok"] and v["status"] == "ok", first)
    check("live: first call fetched from HNB", v["source"] == "hnb_api" and v["cache_status"] == "stored", v)
    check("live: USD rate present", "USD" in v["rates"] and v["rates"]["USD"]["middle"], v)
    check("live: message comes from the action", first["assistant_message_override"].startswith("Tečajna lista HNB-a"))
    ttl = redis_client.ttl(f"{prefix}:latest")
    check("live: cache key expires after about an hour", 3500 <= ttl <= 3600, ttl)
    check("live: last good copy stored", redis_client.exists(f"{prefix}:last_good") == 1)

    second = run_action("What is the euro to dollar exchange rate?", config)
    check("cache: second call served from Redis",
          second["variables"]["source"] == "cache" and second["variables"]["cache_status"] == "hit", second["variables"])
    check("cache: same rate as first call",
          second["variables"]["rates"]["USD"] == v["rates"]["USD"])

    middle = Decimal(v["rates"]["USD"]["middle"].replace(",", "."))
    conversion = run_action("Koliko je 100 dolara u eurima?", config)["variables"]["conversion"]
    expected = (Decimal(100) / middle).quantize(Decimal("0.01"))
    check("live: conversion uses the middle rate",
          conversion and conversion["from"] == "USD" and Decimal(conversion["result"]) == expected,
          (conversion, expected))

    defaults = run_action("Pokaži mi tečajnu listu", config)["variables"]
    check("live: list without currency shows defaults", defaults["currencies"] == ["USD", "GBP", "CHF", "BAM"], defaults)

    unsupported = run_action("Koliki je tečaj dinara?", config)
    check("unsupported currency is explained", unsupported["variables"]["status"] == "unsupported_currency"
          and "ne objavljuje" in unsupported["assistant_message_override"], unsupported)


def test_api_failures(redis_client: redis.Redis, fake_url: str) -> None:
    # API pao, ali postoji zadnja dobra lista: prikazuje se uz napomenu.
    prefix = new_prefix()
    run_action("Koliki je tečaj dolara?", config_for(prefix))
    redis_client.delete(f"{prefix}:latest")
    stale = run_action("Koliki je tečaj dolara?", config_for(prefix, f"{fake_url}/server-error"))
    check("stale: last good list used when HNB fails",
          stale["ok"] and stale["variables"]["source"] == "stale_cache", stale["variables"])
    check("stale: user is told the data may be old", "nije dostupan" in stale["assistant_message_override"])
    check("stale: diagnostic error kept", "HTTP 500" in (stale["variables"]["error"] or ""), stale["variables"])

    # API pao i nema nikakve spremljene liste: nema izmišljenih brojeva.
    for path in ["/server-error", "/empty", "/html", "/missing-fields", "/does-not-exist"]:
        result = run_action("Koliki je tečaj dolara?", config_for(new_prefix(), f"{fake_url}{path}"))
        message = result["assistant_message_override"] or ""
        check(f"unavailable ({path}): no rate invented",
              not result["ok"] and result["variables"]["status"] == "rates_unavailable"
              and "ne mogu dohvatiti" in message and not any(ch.isdigit() for ch in message),
              result)

    timeout_result = run_action(
        "Koliki je tečaj dolara?",
        {**config_for(new_prefix(), "http://10.255.255.1/"), "http_timeout_seconds": 1},
    )
    check("unavailable (timeout): handled", timeout_result["variables"]["status"] == "rates_unavailable"
          and "timeout" in (timeout_result["error"] or "").lower(), timeout_result)


def test_redis_unavailable() -> None:
    result = run_action("Koliki je tečaj funte?", config_for(new_prefix()), redis_url=UNREACHABLE_REDIS_URL)
    v = result["variables"]
    check("redis down: still answers from HNB API",
          result["ok"] and v["source"] == "hnb_api" and v["cache_status"] == "unavailable", v)
    check("redis down: GBP rate present", "GBP" in v["rates"], v)


def cleanup(redis_client: redis.Redis) -> None:
    for prefix in created_prefixes:
        redis_client.delete(f"{prefix}:latest", f"{prefix}:last_good")


def main() -> int:
    redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    server, fake_url = start_fake_server()
    try:
        test_parsing()
        test_live_api_and_cache(redis_client)
        test_api_failures(redis_client, fake_url)
        test_redis_unavailable()
    finally:
        cleanup(redis_client)
        server.shutdown()

    print()
    if failures:
        print(f"{len(failures)} FAILED: {failures}")
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
