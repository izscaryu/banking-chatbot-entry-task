import sys
from collections import Counter
from pathlib import Path

# Omogućuje pokretanje skripte izravno (python bot/tests/...) iz korijena projekta.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.config_loader import load_bot_config
from core.semantic_router import SemanticRouter

SUITES = {'english_main': [("I can't find my card anywhere", ['card_blocking']),
                  ('Please block my Visa card', ['card_blocking']),
                  ('My wallet was stolen with my cards in it', ['card_blocking']),
                  ("There is a payment on my card I don't recognize", ['card_blocking']),
                  ('Someone stole my credit card.', ['card_blocking']),
                  ('How much can I borrow for a mortgage?', ['loan_info']),
                  ('What is the interest rate on a car loan?', ['loan_info']),
                  ('I want to apply for a personal loan', ['loan_info']),
                  ('What do I need to get a home loan?', ['loan_info']),
                  ('What documents do I need for a home loan?', ['loan_info']),
                  ('How much is on my account right now?', ['account_balance']),
                  ('Has my paycheck come in?', ['account_balance']),
                  ('List my recent payments', ['account_balance']),
                  ('Hey there', ['small_talk']),
                  ('Thank you so much', ['small_talk']),
                  ('Bye', ['small_talk']),
                  ('Goodbye and thank you.', ['small_talk']),
                  ('I want a real person, please.', ['agent_handoff']),
                  ('Let me talk to someone from the bank', ['agent_handoff']),
                  ('Please transfer me to an operator', ['agent_handoff']),
                  ('Increment my Redis demo counter and tell me its value.', ['redis_counter']),
                  ('How many times have I used the demo?', ['redis_counter']),
                  ('Will it rain today?', ['weather_lookup']),
                  ('How warm is it in Zagreb?', ['weather_lookup']),
                  ('How much does an international transfer cost?', ['international_payments']),
                  ('Do you support instant SEPA payments?', ['international_payments']),
                  ('How do I send money abroad?', ['international_payments']),
                  ('What details do I need to pay someone in the USA?', ['international_payments']),
                  ('How long does a transfer to Germany take?', ['international_payments']),
                  ('Can I receive money from abroad into my account?', ['international_payments']),
                  ('Can I open a savings account for my child?', ['savings_accounts']),
                  ('What interest do you pay on savings?', ['savings_accounts']),
                  ('I want to start saving money', ['savings_accounts']),
                  ('How does a term deposit work?', ['savings_accounts']),
                  ('Can I withdraw money early from a fixed deposit?', ['savings_accounts']),
                  ('What is the daily ATM withdrawal limit?', ['card_limits']),
                  ('How much can I pay with my card per day?', ['card_limits']),
                  ('Can I increase my card limit?', ['card_limits']),
                  ('My card payment was declined because of the limit', ['card_limits']),
                  ('Can I set a lower limit for online purchases?', ['card_limits']),
                  ('How do I change my standing order?', ['standing_orders']),
                  ('I want to set up a monthly automatic payment', ['standing_orders']),
                  ('How do I cancel a direct debit?', ['standing_orders']),
                  ('Can I pay my rent automatically every month?', ['standing_orders']),
                  ('Stop my standing order', ['standing_orders']),
                  ('What are your branch opening hours?', ['contact_info']),
                  ('What is your customer service phone number?', ['contact_info']),
                  ('Where can I find the nearest branch?', ['contact_info']),
                  ('Are you open on Saturday?', ['contact_info']),
                  ('What number do I call from abroad?', ['contact_info']),
                  ('What is the capital of France?', ['fallback']),
                  ('Recommend me a good pizza place', ['fallback']),
                  ('Write me a poem about cats', ['fallback']),
                  ('Who won the football match yesterday?', ['fallback']),
                  ('How do I fix my car engine?', ['fallback']),
                  ('Should I buy Bitcoin?', ['fallback'])],
 'english_boundaries': [('can i play najbrzi prst', ['prize_game']),
                        ('I want to play Najbrzi prst', ['prize_game']),
                        ('enter  the Najbrzi prst game', ['prize_game']),
                        ('Is registration required to play the giveaway?', ['prize_game']),
                        ('How is the order of entries decided?', ['prize_game']),
                        ('Who is behind this prize game?', ['prize_game']),
                        ('I would like to take part in the prize game', ['prize_game']),
                        ('Enter me into Najbrži prst please', ['prize_game']),
                        ('Sign me up for the contest, I want that car!', ['prize_game']),
                        ('Can I participate in the giveaway?', ['prize_game']),
                        ('What can I win in the prize game?', ['prize_game']),
                        ('How many keychains are there in the giveaway?', ['prize_game']),
                        ('Do I need to be logged in to play the prize game?', ['prize_game']),
                        ('What happens if two people enter at the same time?', ['prize_game']),
                        ('Who is the organizer of the giveaway?', ['prize_game']),
                        ('I want to win the lottery', ['fallback']),
                        ('Prijavi me u nagradnu igru', ['fallback', 'prize_game']),
                        ('What time does the branch close?', ['contact_info']),
                        ('Is the office open tomorrow morning?', ['contact_info']),
                        ('Which phone number can I call if I need help?', ['contact_info']),
                        ('Is there a cash machine close to me?', ['contact_info']),
                        ('I want to stop a direct debit to my electricity provider', ['standing_orders']),
                        ('Block my debit card please', ['card_blocking']),
                        ('Is there a cap on SEPA instant transfers?', ['international_payments']),
                        ('Do you know what day it is today?', ['fallback', 'small_talk']),
                        ('I need the customer service email address', ['contact_info']),
                        ('Put me through to your support staff', ['agent_handoff']),
                        ('Can someone from the bank call me back?', ['agent_handoff']),
                        ('I want to talk to customer support', ['agent_handoff']),
                        ('Give me the customer support number', ['contact_info']),
                        ('Where is the nearest ATM?', ['contact_info']),
                        ('Are you open on Christmas?', ['contact_info']),
                        ('What is the interest rate on a housing loan?', ['loan_info']),
                        ('What interest do I get on a term deposit?', ['savings_accounts']),
                        ('How much money is in my savings account?', ['account_balance']),
                        ('Can I open an account for my 10-year-old son?', ['savings_accounts']),
                        ('Is my money safe if the bank goes bankrupt?', ['savings_accounts']),
                        ('Cancel my card', ['card_blocking']),
                        ('My card was declined at the store', ['card_blocking', 'card_limits']),
                        ('Cancel my standing order for rent', ['standing_orders']),
                        ('Block a direct debit from my phone company', ['standing_orders']),
                        ('Pay my loan installment automatically every month', ['standing_orders']),
                        ('I was charged twice by a direct debit, can I get the money back?',
                         ['standing_orders']),
                        ('What is the limit for instant payments?', ['international_payments']),
                        ('How much can I withdraw from an ATM abroad?', ['card_limits']),
                        ('Can I pay more than 3000 euros with my card in one day?', ['card_limits']),
                        ('My friend in London needs my account details to send me money',
                         ['international_payments']),
                        ('I sent money abroad to the wrong IBAN', ['international_payments']),
                        ('What is the euro to dollar exchange rate today?',
                         ['exchange_rates']),
                        ('How do I invest in stocks?', ['fallback']),
                        ('Book me a flight to Paris', ['fallback']),
                        ('What time is it?', ['fallback', 'small_talk']),
                        ('Koliko kosta medunarodna uplata?', ['fallback', 'international_payments'])],
 'croatian': [('Izgubio sam karticu, što da radim?', ['card_blocking']),
              ('Netko mi je ukrao novčanik s karticama', ['card_blocking']),
              ('Zanima me stambeni kredit', ['loan_info']),
              ('Koja je kamata na gotovinski kredit?', ['loan_info']),
              ('Koje je stanje na mom računu?', ['account_balance']),
              ('Kolika je naknada za SWIFT uplatu?', ['international_payments']),
              ('Podržavate li instant plaćanja?', ['international_payments']),
              ('Kolika je kamata na oročenu štednju?', ['savings_accounts']),
              ('Mogu li podići više gotovine s bankomata?', ['card_limits']),
              ('Kako postaviti trajni nalog za stanarinu?', ['standing_orders']),
              ('Radite li subotom?', ['contact_info']),
              ('Gdje je najbliža poslovnica?', ['contact_info']),
              ('Prijavi me u nagradnu igru', ['prize_game']),
              ('Kako si danas?', ['small_talk']),
              ('Trebam razgovarati sa živom osobom', ['agent_handoff']),
              ('Koji je glavni grad Francuske?', ['fallback']),
              ('Preporuči mi dobar restoran', ['fallback']),
              ('Tko je pobijedio na utakmici?', ['fallback'])],
 'croatian_held_out': [('Molim vas blokirajte mi debitnu karticu', ['card_blocking']),
                       ('Vidim transakcije koje nisam napravio', ['card_blocking']),
                       ('Mogu li dobiti kredit za auto?', ['loan_info']),
                       ('Koliko imam na tekućem računu?', ['account_balance']),
                       ('Pokaži mi zadnje transakcije', ['account_balance']),
                       ('Trebam poslati eure u Austriju', ['international_payments']),
                       ('Koji je vaš BIC kod?', ['international_payments']),
                       ('Koliku kamatu dajete na štednju?', ['savings_accounts']),
                       ('Što ako razbijem oročenje prije roka?', ['savings_accounts']),
                       ('Koliko mogu dnevno platiti karticom?', ['card_limits']),
                       ('Odbijena mi je kartica jer sam premašio limit', ['card_limits']),
                       ('Želim da mi se računi plaćaju automatski', ['standing_orders']),
                       ('Kako otkazati trajni nalog?', ['standing_orders']),
                       ('Na koji broj mogu nazvati korisničku podršku?', ['contact_info']),
                       ('Gdje je najbliži bankomat?', ['contact_info']),
                       ('Želim igrati Najbrži prst', ['prize_game']),
                       ('Koje nagrade mogu osvojiti?', ['prize_game']),
                       ('Dobro jutro', ['small_talk']),
                       ('Hvala, doviđenja', ['small_talk']),
                       ('Želim razgovarati s pravom osobom', ['agent_handoff']),
                       ('Prebacite me na nekoga iz banke', ['agent_handoff'])],
 'balkan_languages': [('Izgubio sam karticu, šta da radim?', ['card_blocking']),
                      ('Koliko košta slanje para u inostranstvo?', ['international_payments']),
                      ('Hoću da razgovaram sa operaterom', ['agent_handoff']),
                      ('Da li mogu da otvorim štednju za dete?', ['savings_accounts']),
                      ('Пријави ме у наградну игру', ['prize_game']),
                      ('Изгубио сам картицу', ['card_blocking']),
                      ('Izgubila sam karticu, trebam je blokirati', ['card_blocking']),
                      ('Koliki je limit na bankomatu?', ['card_limits']),
                      ('Kako promijeniti trajni nalog?', ['standing_orders']),
                      ('Izgubil sem kartico', ['card_blocking']),
                      ('Kakšen je dnevni limit na bankomatu?', ['card_limits']),
                      ('Želim govoriti z operaterjem', ['agent_handoff'])],
 'bot_capabilities': [('Što mozes za mene sve napraviti?', ['bot_capabilities']),
                      ('What can you do for me?', ['bot_capabilities']),
                      ('Koje su tvoje mogućnosti?', ['bot_capabilities']),
                      ('Which topics do you know about?', ['bot_capabilities']),
                      ('Na koja pitanja možeš odgovoriti?', ['bot_capabilities']),
                      ('Can you help me with a loan?', ['loan_info']),
                      ('Možeš li mi pomoći blokirati karticu?', ['card_blocking']),
                      ('Radite li subotom?', ['contact_info']),
                      ('Radite li nedjeljom?', ['contact_info']),
                      ('Povećaj moj brojač', ['redis_counter']),
                      ('Kakvo je vrijeme u Zagrebu?', ['weather_lookup'])]}


# Upiti iz priložene baze (data/app.db), s anotacijom iz analysis/analysis.py.
# Teme koje u vrijeme analize nisu bile pokrivene sada imaju svoje rute.
SUITES["dataset_annotated"] = [
    ("Did my salary arrive today?", ["account_balance"]),
    ("Show my five latest transactions.", ["account_balance"]),
    ("What is my current account balance?", ["account_balance"]),
    ("Goodbye and thank you.", ["small_talk"]),
    ("Hello!", ["small_talk"]),
    ("Thanks for your help.", ["small_talk"]),
    ("Who are you?", ["small_talk"]),
    ("Can a bank employee call me?", ["agent_handoff"]),
    ("I need to speak to a human agent.", ["agent_handoff"]),
    ("This bot is not helping. Connect me to support.", ["agent_handoff"]),
    ("I want a real person, please.", ["agent_handoff"]),
    ("I lost my debit card.", ["card_blocking"]),
    ("My card was stolen, block it now!", ["card_blocking"]),
    ("There are transactions on my card that I did not make.", ["card_blocking"]),
    ("Someone stole my credit card.", ["card_blocking"]),
    ("What is the interest rate on a car loan?", ["loan_info"]),
    ("What documents do I need for a home loan?", ["loan_info"]),
    ("Can I apply for a personal loan?", ["loan_info"]),
    ("How do you decide if I am eligible for a loan?", ["loan_info"]),
    ("I would like information about a personal loan.", ["loan_info"]),
    ("What documents do I need?", ["loan_info"]),
    ("Increment my Redis demo counter and tell me its value.", ["redis_counter"]),
    ("What is the weather in Zagreb?", ["weather_lookup"]),
    ("Can I open a savings account for my child?", ["savings_accounts"]),
    ("Do you support instant SEPA payments?", ["international_payments"]),
    ("How do I change my standing order?", ["standing_orders"]),
    ("How much does an international transfer cost?", ["international_payments"]),
    ("What is the daily ATM withdrawal limit?", ["card_limits"]),
]

# Nove hrvatske poruke napisane prije dorade primjera. Namjerno se ne koriste
# kao primjeri na rutama, pa mjere stvarnu generalizaciju.
SUITES["croatian_fresh"] = [
    ("Netko mi je potrošio novac s kartice bez mog znanja", ["card_blocking"]),
    ("Ne mogu naći novčanik, a u njemu su kartice", ["card_blocking"]),
    ("Na izvodu vidim plaćanje koje nisam napravio", ["card_blocking"]),
    ("Dajte mi nekog živog", ["agent_handoff"]),
    ("Hoću razgovarati s vašim zaposlenikom", ["agent_handoff"]),
    ("Možete li me spojiti s nekim iz podrške?", ["agent_handoff"]),
    ("Ne razumiješ me, trebam čovjeka", ["agent_handoff"]),
    ("Koliko iznosi kamata na stambeni kredit?", ["loan_info"]),
    ("Mogu li dobiti kredit ako radim na određeno?", ["loan_info"]),
    ("Koliko mi je ostalo novca?", ["account_balance"]),
    ("Jesu li mi uplatili plaću?", ["account_balance"]),
    ("Trebam platiti račun firmi u Italiji", ["international_payments"]),
    ("Koliko traje uplata u Njemačku?", ["international_payments"]),
    ("Koja je kamata na štednju?", ["savings_accounts"]),
    ("Želim oročiti novac na godinu dana", ["savings_accounts"]),
    ("Koliko gotovine mogu podići odjednom?", ["card_limits"]),
    ("Kartica mi ne prolazi jer sam dosegao limit", ["card_limits"]),
    ("Kako postaviti da mi se stanarina plaća automatski svaki mjesec?", ["standing_orders"]),
    ("Želim ukinuti trajni nalog", ["standing_orders"]),
    ("Kako vas mogu nazvati?", ["contact_info"]),
    ("U koliko sati se zatvara poslovnica?", ["contact_info"]),
    ("Hvala puno", ["small_talk"]),
    ("Doviđenja", ["small_talk"]),
    ("Bok", ["small_talk"]),
    ("Što se može osvojiti u nagradnoj igri?", ["prize_game"]),
    ("Koliko je sati?", ["fallback", "small_talk"]),
    ("Napiši mi pjesmu o moru", ["fallback", "small_talk"]),
    ("Kakav je rezultat utakmice?", ["fallback", "small_talk"]),
    ("Preporuči mi film za večeras", ["fallback", "small_talk"]),
    ("Kako se kuha sarma?", ["fallback", "small_talk"]),
]

SUITES["exchange_rates"] = [
    ("Koliko eura dobijem za 300 dolara?", ["exchange_rates"]),
    ("What's the pound sterling rate today?", ["exchange_rates"]),
    ("Tečaj švicarskog franka", ["exchange_rates"]),
    ("Kolika je vrijednost dolara u odnosu na euro?", ["exchange_rates"]),
    ("How much is 1000 yen in euros?", ["exchange_rates"]),
    ("Koliko je danas jedan euro u dolarima?", ["exchange_rates"]),
    ("Koliko košta slanje novca u SAD?", ["international_payments"]),
    ("Koliko košta poslati novac u Švicarsku?", ["international_payments"]),
    ("I need to pay an invoice in US dollars", ["international_payments", "exchange_rates"]),
]

SUITES["loan_calculator"] = [
    ("Koliko bi iznosila mjesečna rata za 30.000 eura na 7 godina?", ["loan_calculator"]),
    ("If I borrow 12000 euros for 3 years, what is the monthly instalment?", ["loan_calculator"]),
    ("Izračunaj ratu za stambeni kredit od 200.000 € na 30 godina", ["loan_calculator"]),
    ("How much would I pay back in total for a 25000 euro loan over 6 years?", ["loan_calculator"]),
    ("Rata za auto kredit 18.000 eura na 5 godina?", ["loan_calculator"]),
    ("What documents do I need for a car loan?", ["loan_info"]),
    ("Koje vrste kredita nudite?", ["loan_info"]),
    ("Can I get a loan if I am unemployed?", ["loan_info"]),
]

SUITES["prize_status"] = [
    ("Have I won something in the fastest finger game?", ["prize_game"]),
    ("Are there any prizes left in the prize game?", ["prize_game"]),
    ("Što sam osvojio u nagradnoj igri?", ["prize_game"]),
    ("Ima li još nagrada u Najbržem prstu?", ["prize_game"]),
    ("Da li sam dobio nešto u nagradnoj igri?", ["prize_game"]),
]

# Pitanja izvan bankarstva sada mogu završiti i na ruti out_of_scope, koja daje
# isti ishod kao fallback (popis tema i ponudu djelatnika), ali i za hrvatske
# poruke, koje zbog embedding modela rijetko padnu ispod praga.
for _cases in SUITES.values():
    for _message, _accepted in _cases:
        if "fallback" in _accepted and "out_of_scope" not in _accepted:
            _accepted.append("out_of_scope")

def main() -> int:
    selected = set(sys.argv[1:])
    router = SemanticRouter.from_config(load_bot_config("bot"))
    totals = Counter()

    for suite_name, cases in SUITES.items():
        if selected and suite_name not in selected:
            continue

        print()
        print(f"=== {suite_name}")
        passed = 0

        for message, accepted in cases:
            result = router.route(message)
            ok = result.route_id in accepted
            passed += ok
            if not ok:
                print(
                    f"FAIL  {message!r} -> {result.route_id} "
                    f"(conf {result.confidence:.3f}, expected {accepted}, "
                    f"closest example {result.matched_example!r})"
                )

        totals["passed"] += passed
        totals["total"] += len(cases)
        print(f"{suite_name}: {passed}/{len(cases)}")

    print()
    print(f"TOTAL {totals['passed']}/{totals['total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
