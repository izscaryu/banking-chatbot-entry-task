import re
import sys
import time
from pathlib import Path

# Omogućuje pokretanje skripte izravno (python bot/tests/...) iz korijena projekta.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.chat_engine import ChatEngine

CASES = [
    ("Koliko košta poslati novac u Švicarsku?", "international_payments", ["besplat"]),
    ("What is your BIC code?", "international_payments", ["DEMOHR22"]),
    ("How much does a SWIFT payment cost?", "international_payments", ["0,3", "0.3"]),
    ("Imate li oročenu štednju?", "savings_accounts", ["500", "oroč"]),
    ("What interest do I get on a 12 month term deposit?", "savings_accounts", ["2,10", "2.10", "2,1 %", "2.1%"]),
    ("Can I open a savings account for my son?", "savings_accounts", ["poslovnic", "18"]),
    ("Koliki je limit za beskontaktno plaćanje?", "card_limits", ["50"]),
    ("How much cash can I withdraw per day?", "card_limits", ["1.000", "1,000", "1000", "1 000"]),
    ("Kako otkazati izravno terećenje?", "standing_orders", ["Izravna terećenja", "izravna terećenja"]),
    ("I want to pay my rent automatically every month", "standing_orders", ["trajn"]),
    ("Izgubio sam karticu", "card_blocking", ["blokir"]),
    ("What loans do you offer?", "loan_info", ["stamben"]),
]
ENGLISH_MARKERS = re.compile(r"\b(the|your|you|is|are|our|can|with|for|and)\b", re.IGNORECASE)

bot_dir = sys.argv[1] if len(sys.argv) > 1 else "bot"
engine = ChatEngine.from_bot_dir(bot_dir)
facts = croatian = 0
for question, route, expected in CASES:
    started = time.time()
    response = engine.chat(question)
    answer = response.answer.strip()
    fact_ok = response.route_id == route and any(token.lower() in answer.lower() for token in expected)
    is_croatian = len(ENGLISH_MARKERS.findall(answer)) < 2
    facts += fact_ok
    croatian += is_croatian
    print(f"{'F+' if fact_ok else 'F-'} {'HR' if is_croatian else 'EN'} [{time.time() - started:4.1f}s] {question!r} -> {response.route_id} | {answer[:170]!r}")
print(f"FACTS {facts}/{len(CASES)}  CROATIAN {croatian}/{len(CASES)}")
