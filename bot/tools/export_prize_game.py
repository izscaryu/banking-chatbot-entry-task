"""Izvoz dobitnika nagradne igre „Najbrži prst” u CSV.

Odgovor na pitanje iz zadatka: kako doći do prijava kad igra završi?

Prijave se čitaju iz Redis streama `<key_prefix>:<game_id>:entries`, koji akcija
puni istim redoslijedom kojim su nagrade dodijeljene. `key_prefix` i `game_id`
zadano se čitaju iz rute `prize_game` u bot/routes.yaml, pa ih ne treba ponavljati.

Pokretanje iz korijena projekta (bot/ je u containeru samo za čitanje, pa se CSV
piše na standardni izlaz i preusmjerava u datoteku na računalu):
    docker compose exec api uv run python bot/tools/export_prize_game.py > dobitnici.csv
    docker compose exec api uv run python bot/tools/export_prize_game.py --late > zakasnjeli.csv
    docker compose exec api uv run python bot/tools/export_prize_game.py --game-id druga_igra
"""

import argparse
import csv
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import redis
import yaml

ROUTES_FILE = Path(__file__).resolve().parents[1] / "routes.yaml"
ENTRY_COLUMNS = [
    "position", "prize", "participant", "participant_type",
    "conversation_id", "awarded_at", "entry_id",
]


def game_defaults() -> tuple[str, str]:
    routes = yaml.safe_load(ROUTES_FILE.read_text(encoding="utf-8"))
    route = next(r for r in routes["routes"] if r["id"] == "prize_game")
    config = route["on_enter"]["config"]
    return config.get("key_prefix", "prize_game"), config["game_id"]


def microseconds_to_iso(value: str) -> str:
    timestamp = datetime.fromtimestamp(int(value) / 1_000_000, tz=timezone.utc)
    return timestamp.isoformat(timespec="microseconds").replace("+00:00", "Z")


def export_entries(client: redis.Redis, namespace: str, out) -> int:
    writer = csv.DictWriter(out, fieldnames=ENTRY_COLUMNS)
    writer.writeheader()
    rows = client.xrange(f"{namespace}:entries", "-", "+")
    for entry_id, fields in rows:
        writer.writerow({
            "position": fields.get("position"),
            "prize": fields.get("prize"),
            "participant": fields.get("participant"),
            "participant_type": fields.get("participant_type"),
            "conversation_id": fields.get("conversation_id"),
            "awarded_at": microseconds_to_iso(fields["awarded_at_us"]) if fields.get("awarded_at_us") else "",
            "entry_id": entry_id,
        })
    return len(rows)


def export_late_attempts(client: redis.Redis, namespace: str, out) -> int:
    writer = csv.writer(out)
    writer.writerow(["participant"])
    members = sorted(client.smembers(f"{namespace}:late_attempts"))
    for member in members:
        writer.writerow([member])
    return len(members)


def main(argv: list[str] | None = None) -> int:
    default_prefix, default_game_id = game_defaults()
    parser = argparse.ArgumentParser(description="Izvoz dobitnika nagradne igre u CSV.")
    parser.add_argument("--game-id", default=default_game_id)
    parser.add_argument("--key-prefix", default=default_prefix)
    parser.add_argument("--late", action="store_true",
                        help="izvezi korisnike koji su se javili nakon iscrpljenja fonda")
    args = parser.parse_args(argv)

    client = redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True
    )
    namespace = f"{args.key_prefix}:{args.game_id}"

    try:
        if args.late:
            count = export_late_attempts(client, namespace, sys.stdout)
            print(f"Izvezeno zakašnjelih pokušaja: {count} ({namespace})", file=sys.stderr)
        else:
            count = export_entries(client, namespace, sys.stdout)
            print(f"Izvezeno dobitnika: {count} ({namespace})", file=sys.stderr)
    except redis.exceptions.RedisError as exc:
        print(f"Redis nije dostupan: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
