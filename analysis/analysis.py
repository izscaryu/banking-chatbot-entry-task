import argparse
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parent
FIGURES_DIR = ANALYSIS_DIR / "figures"
TABLES_DIR = ANALYSIS_DIR / "tables"

WELCOME_ROUTE = "welcome"
FALLBACK_ROUTE = "fallback"
UNCOVERED = "nepokrivena_tema"

ROUTE_LABELS = {
    "card_blocking": "Blokada kartice (RAG)",
    "loan_info": "Krediti (RAG)",
    "account_balance": "Stanje računa (statično)",
    "small_talk": "Small talk (LLM)",
    "agent_handoff": "Handoff agentu",
    "redis_counter": "Redis brojač (akcija)",
    "weather_lookup": "Vrijeme (akcija)",
    "fallback": "Fallback",
}

ROUTE_TYPES = {
    "card_blocking": "rag",
    "loan_info": "rag",
    "account_balance": "static",
    "small_talk": "llm",
    "agent_handoff": "handoff",
    "redis_counter": "llm + akcija",
    "weather_lookup": "llm + akcija",
    "fallback": "fallback",
}

ROUTE_CORPUS = {
    "card_blocking": {"corpus/card_blocking.md"},
    "loan_info": {"corpus/loans.md"},
}

EXPECTED_ROUTE_BY_TEXT = {
    "Did my salary arrive today?": "account_balance",
    "Show my five latest transactions.": "account_balance",
    "What is my current account balance?": "account_balance",
    "Goodbye and thank you.": "small_talk",
    "Hello!": "small_talk",
    "Thanks for your help.": "small_talk",
    "Who are you?": "small_talk",
    "Can a bank employee call me?": "agent_handoff",
    "I need to speak to a human agent.": "agent_handoff",
    "This bot is not helping. Connect me to support.": "agent_handoff",
    "I want a real person, please.": "agent_handoff",
    "I lost my debit card.": "card_blocking",
    "My card was stolen, block it now!": "card_blocking",
    "There are transactions on my card that I did not make.": "card_blocking",
    "Someone stole my credit card.": "card_blocking",
    "What is the interest rate on a car loan?": "loan_info",
    "What documents do I need for a home loan?": "loan_info",
    "Can I apply for a personal loan?": "loan_info",
    "How do you decide if I am eligible for a loan?": "loan_info",
    "I would like information about a personal loan.": "loan_info",
    "What documents do I need?": "loan_info",
    "Increment my Redis demo counter and tell me its value.": "redis_counter",
    "What is the weather in Zagreb?": "weather_lookup",
    "Can I open a savings account for my child?": UNCOVERED,
    "Do you support instant SEPA payments?": UNCOVERED,
    "How do I change my standing order?": UNCOVERED,
    "How much does an international transfer cost?": UNCOVERED,
    "What is the daily ATM withdrawal limit?": UNCOVERED,
}

UNCOVERED_TOPIC_BY_TEXT = {
    "Can I open a savings account for my child?": "štednja (dječja štednja)",
    "Do you support instant SEPA payments?": "plaćanja (instant SEPA)",
    "How do I change my standing order?": "trajni nalozi",
    "How much does an international transfer cost?": "međunarodna plaćanja (naknade)",
    "What is the daily ATM withdrawal limit?": "limiti kartice (bankomat)",
}

CONTENT_ISSUE_BY_ANSWER_PREFIX = {
    "Wait until tomorrow": "savjet suprotan korpusu (odgoda blokade kartice)",
}

OUTCOME_CORRECT = "ruta prihvatljiva"
OUTCOME_MISROUTE = "pogrešna ruta"
OUTCOME_MISSED = "propušteno (fallback, a ruta postoji)"
OUTCOME_FALLBACK_OK = "opravdan fallback (tema nije pokrivena)"
OUTCOME_ORDER = [OUTCOME_CORRECT, OUTCOME_MISROUTE, OUTCOME_MISSED, OUTCOME_FALLBACK_OK]

RATING_POSITIVE = "pozitivna"
RATING_NEGATIVE = "negativna"
RATING_NONE = "bez ocjene"

COLOR_SURFACE = "#fcfcfb"
COLOR_TEXT_PRIMARY = "#0b0b0b"
COLOR_TEXT_SECONDARY = "#52514e"
COLOR_TEXT_MUTED = "#898781"
COLOR_GRID = "#e1e0d9"
COLOR_AXIS = "#c3c2b7"
COLOR_BLUE = "#2a78d6"
COLOR_ORANGE = "#eb6834"
COLOR_RED = "#e34948"
COLOR_NEUTRAL = "#c3c2b7"

RATING_COLORS = {
    RATING_POSITIVE: COLOR_BLUE,
    RATING_NONE: COLOR_NEUTRAL,
    RATING_NEGATIVE: COLOR_RED,
}


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Analiza povijesti razgovora chatbota (Zadatak 3)."
    )
    parser.add_argument(
        "db_path",
        nargs="?",
        help="Putanja do SQLite baze. Ako se izostavi, izvorna baza se izvlači iz git HEAD:data/app.db.",
    )
    return parser.parse_args()


def resolve_database_path(db_path_argument):
    if db_path_argument:
        path = Path(db_path_argument)
        if not path.exists():
            sys.exit(f"Baza ne postoji: {path}")
        return path
    extracted = subprocess.run(
        ["git", "show", "HEAD:data/app.db"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    ).stdout
    temporary_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    temporary_file.write(extracted)
    temporary_file.close()
    print(f"Izvorna baza izvučena iz git HEAD u {temporary_file.name}")
    return Path(temporary_file.name)


def load_tables(database_path):
    connection = sqlite3.connect(f"file:{database_path.as_posix()}?mode=ro", uri=True)
    users = pd.read_sql("select * from userprofile", connection)
    conversations = pd.read_sql("select * from conversation", connection)
    messages = pd.read_sql("select * from chatmessage", connection)
    connection.close()
    for frame in (users, conversations, messages):
        for column in ("created_at", "updated_at"):
            if column in frame:
                frame[column] = pd.to_datetime(frame[column])
    messages["retrieved_documents"] = messages["retrieved_documents"].map(
        lambda raw: json.loads(raw) if raw else []
    )
    messages["action_result"] = messages["action_result"].map(
        lambda raw: json.loads(raw) if raw else None
    )
    return users, conversations, messages


def rating_label(value):
    if pd.isna(value):
        return RATING_NONE
    return RATING_POSITIVE if int(value) == 1 else RATING_NEGATIVE


def build_excel_equivalent_views(users, conversations, messages):
    user_columns = users.rename(columns={"id": "user_id"})[
        ["user_id", "external_user_id", "username"]
    ]
    message_counts = messages.groupby("conversation_id").size().rename("message_count")
    conversations_sheet = (
        conversations.rename(columns={"id": "conversation_id", "user_profile_id": "user_id"})
        .merge(user_columns, on="user_id", how="left")
        .merge(message_counts, left_on="conversation_id", right_index=True, how="left")
    )[
        [
            "conversation_id",
            "status",
            "user_id",
            "external_user_id",
            "username",
            "created_at",
            "updated_at",
            "message_count",
        ]
    ]
    messages_sheet = (
        messages.rename(
            columns={
                "id": "message_id",
                "detected_route_id": "route_id",
                "detected_route_name": "route_name",
            }
        )
        .merge(
            conversations_sheet[
                ["conversation_id", "status", "user_id", "external_user_id", "username"]
            ].rename(columns={"status": "conversation_status"}),
            on="conversation_id",
            how="left",
        )
        .assign(rating=lambda frame: frame["user_rating"].map(rating_label))
    )
    return conversations_sheet, messages_sheet


def build_turn_pairs(messages_sheet):
    ordered = messages_sheet.sort_values(["conversation_id", "created_at"])
    rows = []
    for conversation_id, group in ordered.groupby("conversation_id", sort=False):
        records = group.to_dict("records")
        user_turn_index = 0
        for position, record in enumerate(records):
            if record["role"] != "user":
                continue
            user_turn_index += 1
            reply = records[position + 1] if position + 1 < len(records) else None
            rows.append(
                {
                    "conversation_id": conversation_id,
                    "username": record["username"],
                    "is_anonymous": record["user_id"] is None or pd.isna(record["user_id"]),
                    "conversation_status": record["conversation_status"],
                    "turn_index": user_turn_index,
                    "user_text": record["content"],
                    "user_created_at": record["created_at"],
                    "assistant_message_id": reply["message_id"] if reply else None,
                    "assistant_text": reply["content"] if reply else None,
                    "route_id": reply["route_id"] if reply else None,
                    "user_rating": reply["user_rating"] if reply else None,
                    "rating": reply["rating"] if reply else RATING_NONE,
                    "handoff_requested": bool(reply["handoff_requested"]) if reply else False,
                    "handed_to_agent": bool(reply["handed_to_agent"]) if reply else False,
                    "retrieved_documents": reply["retrieved_documents"] if reply else [],
                    "action_result": reply["action_result"] if reply else None,
                    "reply_delay_seconds": (
                        (reply["created_at"] - record["created_at"]).total_seconds()
                        if reply
                        else None
                    ),
                }
            )
    pairs = pd.DataFrame(rows)
    turns_per_conversation = pairs.groupby("conversation_id")["turn_index"].transform("max")
    pairs["turns_in_conversation"] = turns_per_conversation
    pairs["is_last_turn"] = pairs["turn_index"] == turns_per_conversation
    return pairs


def classify_routing_outcome(row):
    expected = EXPECTED_ROUTE_BY_TEXT.get(row["user_text"])
    if expected is None:
        return "neoznačeno"
    detected = row["route_id"]
    if expected == UNCOVERED:
        return OUTCOME_FALLBACK_OK if detected == FALLBACK_ROUTE else OUTCOME_MISROUTE
    if detected == expected:
        return OUTCOME_CORRECT
    if detected == FALLBACK_ROUTE:
        return OUTCOME_MISSED
    return OUTCOME_MISROUTE


def numbers_in_text(text):
    return [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", text or "")]


def find_answer_issues(row):
    issues = []
    route = row["route_id"]
    action = row["action_result"]
    documents = row["retrieved_documents"] or []
    answer = row["assistant_text"] or ""
    if ROUTE_TYPES.get(route) == "rag" and not documents:
        issues.append("RAG ruta bez dohvaćenih dokumenata")
    if route in ROUTE_CORPUS and documents:
        sources = {document.get("source") for document in documents}
        if not sources <= ROUTE_CORPUS[route]:
            issues.append("izvor dokumenta ne odgovara ruti")
    if isinstance(action, dict):
        variables = action.get("variables") or {}
        if action.get("ok") is False:
            issues.append(f"akcija neuspješna ({action.get('error')})")
        if route == "redis_counter" and "counter_value" in variables:
            if float(variables["counter_value"]) not in numbers_in_text(answer):
                issues.append(
                    f"brojač u odgovoru ≠ akcija ({numbers_in_text(answer)} vs {variables['counter_value']})"
                )
        if route == "weather_lookup" and "temperature" in variables:
            if float(variables["temperature"]) not in numbers_in_text(answer):
                issues.append("temperatura u odgovoru ≠ akcija")
            mentions_condition = re.search(r"cloud|sun|rain|snow|clear|fog|overcast", answer, re.I)
            if mentions_condition and "weather_description" not in variables:
                issues.append("opis vremena bez podloge u rezultatu akcije")
    for prefix, issue in CONTENT_ISSUE_BY_ANSWER_PREFIX.items():
        if answer.startswith(prefix):
            issues.append(issue)
    if row["user_text"].startswith("Thanks") and answer.startswith("Hello!"):
        issues.append("odgovor na zahvalu je pozdrav (ne prati namjeru)")
    return issues


def share(numerator, denominator):
    return 0.0 if denominator == 0 else 100.0 * numerator / denominator


def print_section(title):
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def print_frame(frame):
    with pd.option_context(
        "display.max_rows", 200, "display.max_columns", 30, "display.width", 200,
        "display.max_colwidth", 70,
    ):
        print(frame.to_string())


def rating_table(frame, group_column, order=None):
    table = (
        frame.groupby(group_column)["rating"]
        .value_counts()
        .unstack(fill_value=0)
        .reindex(columns=[RATING_POSITIVE, RATING_NEGATIVE, RATING_NONE], fill_value=0)
    )
    if order is not None:
        table = table.reindex([item for item in order if item in table.index])
    table["ukupno"] = table.sum(axis=1)
    rated = table[RATING_POSITIVE] + table[RATING_NEGATIVE]
    table["ocijenjeno_%"] = (100 * rated / table["ukupno"]).round(1)
    table["negativno_od_ocijenjenih_%"] = (
        100 * table[RATING_NEGATIVE] / rated.where(rated > 0)
    ).round(1)
    return table


def apply_chart_style():
    plt.rcParams.update(
        {
            "font.family": ["Segoe UI", "DejaVu Sans", "sans-serif"],
            "font.size": 10,
            "figure.facecolor": COLOR_SURFACE,
            "axes.facecolor": COLOR_SURFACE,
            "savefig.facecolor": COLOR_SURFACE,
            "axes.edgecolor": COLOR_AXIS,
            "axes.labelcolor": COLOR_TEXT_SECONDARY,
            "axes.titlecolor": COLOR_TEXT_PRIMARY,
            "axes.titlesize": 13,
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "axes.titlepad": 14,
            "xtick.color": COLOR_TEXT_MUTED,
            "ytick.color": COLOR_TEXT_SECONDARY,
            "xtick.labelcolor": COLOR_TEXT_MUTED,
            "ytick.labelcolor": COLOR_TEXT_SECONDARY,
            "axes.grid": True,
            "axes.grid.axis": "x",
            "grid.color": COLOR_GRID,
            "grid.linewidth": 0.8,
            "axes.axisbelow": True,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.spines.left": False,
        }
    )


def add_subtitle(axis, text, offset_points=4):
    axis.annotate(
        text, xy=(0, 1), xycoords="axes fraction", xytext=(0, offset_points),
        textcoords="offset points", fontsize=9.5, color=COLOR_TEXT_SECONDARY,
        va="bottom", ha="left",
    )


def add_header(axis, title, subtitle, legend_handles=None, legend_labels=None, legend_columns=3):
    axis.set_title(title, pad=50)
    add_subtitle(axis, subtitle, offset_points=28)
    legend_arguments = dict(
        ncol=legend_columns, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0),
        borderaxespad=0.3, fontsize=9, labelcolor=COLOR_TEXT_SECONDARY, handlelength=1.2,
    )
    if legend_handles is None:
        axis.legend(**legend_arguments)
    else:
        axis.legend(legend_handles, legend_labels, **legend_arguments)


def save_figure(figure, file_name):
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    path = FIGURES_DIR / file_name
    figure.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(figure)
    print(f"  slika: {path.relative_to(REPO_ROOT).as_posix()}")


def plot_route_distribution(answers):
    counts = answers["route_id"].value_counts().sort_values()
    total = counts.sum()
    labels = [ROUTE_LABELS.get(route, route) for route in counts.index]
    colors = [COLOR_RED if route == FALLBACK_ROUTE else COLOR_BLUE for route in counts.index]
    figure, axis = plt.subplots(figsize=(8.5, 4.6))
    axis.barh(labels, counts.values, height=0.55, color=colors)
    for position, value in enumerate(counts.values):
        axis.text(
            value + 0.4, position, f"{value}  ({share(value, total):.0f} %)",
            va="center", fontsize=9.5, color=COLOR_TEXT_PRIMARY,
        )
    axis.set_xlim(0, counts.max() * 1.25)
    axis.set_xlabel("Broj odgovora bota")
    axis.set_title("Raspodjela prepoznatih ruta", pad=24)
    add_subtitle(
        axis,
        f"{total} odgovora na korisničke poruke (bez automatske poruke dobrodošlice); fallback istaknut crveno",
    )
    axis.tick_params(axis="y", length=0)
    save_figure(figure, "01_raspodjela_ruta.png")


def plot_stacked_ratings(table, file_name, title, subtitle, label_map=None, height=4.8):
    ordered = table.sort_values(
        ["negativno_od_ocijenjenih_%", "ukupno"], ascending=[True, True], na_position="first"
    )
    labels = [label_map.get(index, index) if label_map else index for index in ordered.index]
    figure, axis = plt.subplots(figsize=(9.2, height))
    left = pd.Series(0.0, index=ordered.index)
    for rating in (RATING_POSITIVE, RATING_NONE, RATING_NEGATIVE):
        values = ordered[rating]
        axis.barh(
            labels, values, left=left, height=0.55, color=RATING_COLORS[rating],
            label=rating, edgecolor=COLOR_SURFACE, linewidth=1.5,
        )
        for position, (value, start) in enumerate(zip(values, left)):
            if value >= 2:
                axis.text(
                    start + value / 2, position, str(int(value)), ha="center", va="center",
                    fontsize=8.5, color="#ffffff" if rating != RATING_NONE else COLOR_TEXT_PRIMARY,
                )
        left = left + values
    for position, (index, row) in enumerate(ordered.iterrows()):
        rated = row[RATING_POSITIVE] + row[RATING_NEGATIVE]
        note = (
            f"neg. {int(row[RATING_NEGATIVE])}/{int(rated)} ocijenjenih"
            if rated
            else "nema ocjena"
        )
        axis.text(
            row["ukupno"] + 0.4, position, note, va="center", fontsize=9,
            color=COLOR_TEXT_SECONDARY,
        )
    axis.set_xlim(0, ordered["ukupno"].max() * 1.45)
    axis.set_xlabel("Broj odgovora bota")
    add_header(axis, title, subtitle)
    axis.tick_params(axis="y", length=0)
    save_figure(figure, file_name)


def plot_fallback_topics(pairs):
    fallbacks = pairs[pairs["route_id"] == FALLBACK_ROUTE].copy()
    fallbacks["kategorija"] = fallbacks["routing_outcome"].map(
        {
            OUTCOME_FALLBACK_OK: "tema nije pokrivena nijednom rutom",
            OUTCOME_MISSED: "postojeća ruta je trebala prepoznati upit",
        }
    )
    fallbacks["tema"] = fallbacks.apply(
        lambda row: UNCOVERED_TOPIC_BY_TEXT.get(row["user_text"], row["user_text"]), axis=1
    )
    fallbacks["oznaka"] = fallbacks.apply(
        lambda row: f"„{row['user_text']}”"
        if row["kategorija"].startswith("postojeća")
        else f"{row['tema']}: „{row['user_text']}”",
        axis=1,
    )
    grouped = (
        fallbacks.groupby(["oznaka", "kategorija"]).size().reset_index(name="broj")
        .sort_values(["kategorija", "oznaka"], ascending=[False, False])
    )
    category_colors = {
        "tema nije pokrivena nijednom rutom": COLOR_BLUE,
        "postojeća ruta je trebala prepoznati upit": COLOR_ORANGE,
    }
    figure, axis = plt.subplots(figsize=(9.5, 4.6))
    for category, color in category_colors.items():
        subset = grouped[grouped["kategorija"] == category]
        axis.barh(subset["oznaka"], subset["broj"], height=0.55, color=color, label=category)
    for position, value in enumerate(grouped["broj"]):
        axis.text(value + 0.05, position, str(value), va="center", fontsize=9.5,
                  color=COLOR_TEXT_PRIMARY)
    axis.set_xlim(0, grouped["broj"].max() + 0.8)
    axis.set_xticks(range(0, int(grouped["broj"].max()) + 1))
    axis.set_xlabel("Broj fallback odgovora")
    negatives = int((fallbacks["rating"] == RATING_NEGATIVE).sum())
    add_header(
        axis,
        "Koji upiti završavaju fallbackom",
        f"{len(fallbacks)} fallback odgovora, {negatives} negativno ocijenjeno; kategorija je autorova ručna procjena",
        legend_columns=2,
    )
    axis.tick_params(axis="y", length=0)
    save_figure(figure, "04_fallback_teme.png")


def plot_inconsistent_routing(pairs):
    routes_per_text = pairs.groupby("user_text")["route_id"].nunique()
    inconsistent_texts = routes_per_text[routes_per_text > 1].index
    subset = pairs[pairs["user_text"].isin(inconsistent_texts)]
    rows = []
    for text, group in subset.groupby("user_text"):
        expected = EXPECTED_ROUTE_BY_TEXT.get(text)
        for route, route_group in group.groupby("route_id"):
            rows.append(
                {
                    "user_text": text,
                    "route_id": route,
                    "is_expected": route == expected,
                    "count": len(route_group),
                    "negative": int((route_group["rating"] == RATING_NEGATIVE).sum()),
                    "positive": int((route_group["rating"] == RATING_POSITIVE).sum()),
                }
            )
    table = pd.DataFrame(rows)
    texts = sorted(inconsistent_texts, key=lambda text: table[table["user_text"] == text]["count"].sum())
    figure, axis = plt.subplots(figsize=(9.5, 3.6))
    for position, text in enumerate(texts):
        left = 0
        for _, row in table[table["user_text"] == text].sort_values("is_expected", ascending=False).iterrows():
            color = COLOR_BLUE if row["is_expected"] else COLOR_RED
            axis.barh(position, row["count"], left=left, height=0.55, color=color,
                      edgecolor=COLOR_SURFACE, linewidth=1.5)
            axis.text(
                left + row["count"] / 2, position, str(row["count"]),
                ha="center", va="center", fontsize=8.5, color="#ffffff",
            )
            left += row["count"]
        summary = "   ".join(
            f"{row['route_id']} ×{row['count']} (+{row['positive']}/−{row['negative']})"
            for _, row in table[table["user_text"] == text].sort_values("is_expected", ascending=False).iterrows()
        )
        axis.text(left + 0.15, position, summary, va="center", fontsize=8.5, color=COLOR_TEXT_SECONDARY)
    axis.set_xlim(0, 17)
    axis.set_xticks(range(0, 11, 2))
    axis.set_yticks(range(len(texts)))
    axis.set_yticklabels([f"„{text}”" for text in texts])
    axis.set_xlabel("Broj pojavljivanja istog korisničkog teksta")
    handles = [
        plt.Rectangle((0, 0), 1, 1, color=COLOR_BLUE),
        plt.Rectangle((0, 0), 1, 1, color=COLOR_RED),
    ]
    add_header(
        axis,
        "Isti upit, različite prepoznate rute",
        "isti korisnički tekst usmjeren na različite rute; desno: ruta ×broj (pozitivne/negativne ocjene)",
        legend_handles=handles,
        legend_labels=["očekivana ruta (autorova procjena)", "druga ruta"],
        legend_columns=2,
    )
    axis.tick_params(axis="y", length=0)
    save_figure(figure, "05_isti_upit_razlicite_rute.png")
    return table


def plot_anonymous_vs_known(pairs):
    frame = pairs.assign(
        korisnik=pairs["is_anonymous"].map({True: "anonimni", False: "poznati"})
    )
    table = rating_table(frame, "korisnik", order=["poznati", "anonimni"])
    percentages = table[[RATING_POSITIVE, RATING_NONE, RATING_NEGATIVE]].div(table["ukupno"], axis=0) * 100
    conversation_counts = frame.groupby("korisnik")["conversation_id"].nunique()
    labels = [
        f"{name}\n{conversation_counts[name]} razgovora, {int(table.loc[name, 'ukupno'])} odgovora"
        for name in percentages.index
    ]
    figure, axis = plt.subplots(figsize=(8.5, 2.9))
    left = pd.Series(0.0, index=percentages.index)
    for rating in (RATING_POSITIVE, RATING_NONE, RATING_NEGATIVE):
        values = percentages[rating]
        axis.barh(labels, values, left=left, height=0.5, color=RATING_COLORS[rating], label=rating,
                  edgecolor=COLOR_SURFACE, linewidth=1.5)
        for position, (value, start) in enumerate(zip(values, left)):
            if value >= 6:
                axis.text(
                    start + value / 2, position, f"{value:.0f} %", ha="center", va="center",
                    fontsize=9, color="#ffffff" if rating != RATING_NONE else COLOR_TEXT_PRIMARY,
                )
        left = left + values
    axis.set_xlim(0, 100)
    axis.set_xlabel("Udio odgovora bota (%)")
    add_header(axis, "Ocjene: poznati i anonimni korisnici", "oprez: teme su u datasetu raspoređene po korisničkim slotovima, pa usporedba nije kontrolirana")
    axis.tick_params(axis="y", length=0)
    save_figure(figure, "06_anonimni_vs_poznati.png")
    return table


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    arguments = parse_arguments()
    database_path = resolve_database_path(arguments.db_path)
    users, conversations, messages = load_tables(database_path)
    conversations_sheet, messages_sheet = build_excel_equivalent_views(users, conversations, messages)
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    apply_chart_style()

    print_section("1. PODACI")
    print(f"baza: {database_path}")
    print(f"userprofile: {len(users)}  conversation: {len(conversations)}  chatmessage: {len(messages)}")
    print("Excel export (api/excel_export.py) = isti podaci: list Conversations = conversation ⨝ userprofile "
          "(+ message_count); list Messages = chatmessage ⨝ conversation ⨝ userprofile.")
    print(f"raspon vremena poruka: {messages['created_at'].min()} → {messages['created_at'].max()}")
    print("uloge poruka:", messages["role"].value_counts().to_dict())
    welcome_count = int((messages["detected_route_id"] == WELCOME_ROUTE).sum())
    print(f"automatske poruke dobrodošlice (isključene iz metrika odgovora): {welcome_count}")

    pairs = build_turn_pairs(messages_sheet)
    pairs["routing_outcome"] = pairs.apply(classify_routing_outcome, axis=1)
    pairs["answer_issues"] = pairs.apply(find_answer_issues, axis=1)
    answers = pairs[pairs["route_id"].notna()]

    print_section("2. RAZGOVORI I KORISNICI")
    anonymous_conversations = int(conversations["user_profile_id"].isna().sum())
    print(f"razgovora: {len(conversations)}, anonimnih: {anonymous_conversations}, "
          f"poznatih: {len(conversations) - anonymous_conversations}")
    print("status razgovora:", conversations["status"].value_counts().to_dict())
    print("korisničkih poruka po razgovoru:",
          pairs.groupby("conversation_id").size().value_counts().sort_index().to_dict())
    per_user = conversations_sheet.groupby("username").size()
    print(f"profila bez razgovora: {len(set(users['username']) - set(per_user.index.dropna()))} "
          f"({sorted(set(users['username']) - set(per_user.index.dropna()))})")
    print("razgovora po poznatom korisniku:", per_user.dropna().value_counts().to_dict())
    unique_texts = pairs["user_text"].nunique()
    print(f"korisničkih poruka: {len(pairs)}, jedinstvenih tekstova: {unique_texts} "
          f"({share(unique_texts, len(pairs)):.0f} %)")
    print(f"jedinstvenih tekstova odgovora (bez dobrodošlice): {answers['assistant_text'].nunique()} "
          f"od {len(answers)}")
    starts = conversations.sort_values("created_at")["created_at"]
    gaps = starts.diff().dropna().value_counts()
    print("razmak između početaka uzastopnih razgovora:", {str(key): int(value) for key, value in gaps.items()})
    print("kašnjenje odgovora (s):", pairs["reply_delay_seconds"].value_counts().to_dict())
    print("sat početka razgovora (broj po satu):",
          starts.dt.hour.value_counts().sort_index().to_dict())

    print_section("3. RUTE")
    route_counts = answers["route_id"].value_counts()
    route_table = pd.DataFrame(
        {
            "tip": [ROUTE_TYPES.get(route, "") for route in route_counts.index],
            "odgovora": route_counts.values,
            "udio_%": (100 * route_counts / route_counts.sum()).round(1).values,
        },
        index=route_counts.index,
    )
    print_frame(route_table)
    plot_route_distribution(answers)

    print_section("4. OCJENE")
    rating_counts = answers["rating"].value_counts()
    rated = rating_counts.get(RATING_POSITIVE, 0) + rating_counts.get(RATING_NEGATIVE, 0)
    print(f"odgovora: {len(answers)}, ocijenjeno: {rated} ({share(rated, len(answers)):.1f} %), "
          f"pozitivno: {rating_counts.get(RATING_POSITIVE, 0)}, negativno: {rating_counts.get(RATING_NEGATIVE, 0)}, "
          f"bez ocjene: {rating_counts.get(RATING_NONE, 0)}")
    print(f"udio negativnih među ocijenjenima: {share(rating_counts.get(RATING_NEGATIVE, 0), rated):.1f} %")
    welcome_rated = messages[(messages["detected_route_id"] == WELCOME_ROUTE) & messages["user_rating"].notna()]
    print(f"ocijenjenih poruka dobrodošlice: {len(welcome_rated)}")
    per_route_ratings = rating_table(answers, "route_id")
    print_frame(per_route_ratings)
    per_route_ratings.to_csv(TABLES_DIR / "ocjene_po_ruti.csv", encoding="utf-8")
    plot_stacked_ratings(
        per_route_ratings,
        "02_ocjene_po_ruti.png",
        "Ocjene odgovora po prepoznatoj ruti",
        "sortirano po udjelu negativnih među ocijenjenima; desno: negativne / ocijenjene",
        label_map=ROUTE_LABELS,
    )
    print("\nocjene prema poziciji u razgovoru (višekoračni razgovori):")
    multi_turn = pairs[pairs["turns_in_conversation"] > 1].assign(
        pozicija=lambda frame: frame["is_last_turn"].map({True: "zadnji odgovor", False: "raniji odgovor"})
    )
    print_frame(rating_table(multi_turn, "pozicija"))
    print("\nocjene po (ruta, korisnički tekst) za tekstove bez ocjene:")
    print_frame(
        answers[answers["rating"] == RATING_NONE]
        .groupby(["route_id", "user_text"]).size().rename("bez_ocjene").to_frame()
    )

    print_section("5. PROCJENA ROUTINGA (autorova ručna anotacija, nije ground truth)")
    print(f"jedinstvenih tekstova anotirano: {len(EXPECTED_ROUTE_BY_TEXT)} / {unique_texts}")
    outcome_table = rating_table(pairs, "routing_outcome", order=OUTCOME_ORDER)
    print_frame(outcome_table)
    outcome_table.to_csv(TABLES_DIR / "ocjene_po_procjeni_routinga.csv", encoding="utf-8")
    routed = pairs[pairs["route_id"] != FALLBACK_ROUTE]
    misroutes = routed[routed["routing_outcome"] == OUTCOME_MISROUTE]
    print(f"\nodgovora na rutama (bez fallbacka): {len(routed)}, procijenjeno pogrešno: {len(misroutes)} "
          f"({share(len(misroutes), len(routed)):.1f} %)")
    covered = pairs[pairs["user_text"].map(EXPECTED_ROUTE_BY_TEXT) != UNCOVERED]
    correct = covered[covered["routing_outcome"] == OUTCOME_CORRECT]
    print(f"upita s pokrivenom temom: {len(covered)}, ispravno usmjereno: {len(correct)} "
          f"({share(len(correct), len(covered)):.1f} %)")
    print("\npogrešne i propuštene rute:")
    print_frame(
        pairs[pairs["routing_outcome"].isin([OUTCOME_MISROUTE, OUTCOME_MISSED])]
        .assign(ocekivano=lambda frame: frame["user_text"].map(EXPECTED_ROUTE_BY_TEXT))
        .groupby(["user_text", "ocekivano", "route_id", "routing_outcome"])["rating"]
        .agg(lambda values: dict(values.value_counts()))
    )
    plot_stacked_ratings(
        outcome_table,
        "03_ocjene_po_procjeni_routinga.png",
        "Ocjene prema procjeni ispravnosti routinga",
        "procjena je autorova ručna anotacija 28 jedinstvenih upita, a ne ground truth iz podataka",
        height=3.6,
    )
    misroute_matrix = pd.crosstab(
        pairs["user_text"].map(EXPECTED_ROUTE_BY_TEXT).rename("ocekivana_ruta"),
        pairs["route_id"].rename("prepoznata_ruta"),
    )
    print("\nmatrica očekivana × prepoznata ruta:")
    print_frame(misroute_matrix)
    misroute_matrix.to_csv(TABLES_DIR / "matrica_ocekivana_prepoznata_ruta.csv", encoding="utf-8")

    print_section("6. ISTI UPIT → RAZLIČITE RUTE")
    inconsistent = plot_inconsistent_routing(pairs)
    print_frame(inconsistent)
    last_turns = multi_turn[multi_turn["is_last_turn"]]
    print("\nkorisnik × ruta drugog koraka u višekoračnim razgovorima:")
    print_frame(
        pd.crosstab(last_turns["username"], last_turns["route_id"])
    )

    print_section("7. FALLBACK")
    fallbacks = pairs[pairs["route_id"] == FALLBACK_ROUTE]
    print(f"fallback odgovora: {len(fallbacks)} ({share(len(fallbacks), len(answers)):.1f} % odgovora)")
    print_frame(fallbacks.groupby(["user_text", "routing_outcome"])["rating"].agg(lambda v: dict(v.value_counts())))
    fallback_conversations = set(fallbacks["conversation_id"])
    followups = pairs[pairs["conversation_id"].isin(fallback_conversations) & (pairs["turn_index"] > 1)]
    print(f"razgovora s fallbackom: {len(fallback_conversations)}, nastavak nakon fallbacka: {len(followups)}")
    print("varijante teksta fallback odgovora:", fallbacks["assistant_text"].value_counts().to_dict())
    plot_fallback_topics(pairs)

    print_section("8. HANDOFF")
    handoffs = pairs[pairs["handoff_requested"]]
    print(f"handoff odgovora: {len(handoffs)}, razgovora u statusu handoff_requested: "
          f"{int((conversations['status'] == 'handoff_requested').sum())}")
    print(f"handed_to_agent == handoff_requested u svim porukama: "
          f"{bool((messages['handed_to_agent'] == messages['handoff_requested']).all())}")
    print("ocjene handoff odgovora:", handoffs["rating"].value_counts().to_dict())
    wanted_handoff = pairs[pairs["user_text"].map(EXPECTED_ROUTE_BY_TEXT) == "agent_handoff"]
    print(f"upita koji traže čovjeka (anotacija): {len(wanted_handoff)}, dobili handoff: "
          f"{int(wanted_handoff['handoff_requested'].sum())} "
          f"({share(int(wanted_handoff['handoff_requested'].sum()), len(wanted_handoff)):.0f} %)")
    print_frame(wanted_handoff.groupby(["user_text", "route_id"])["rating"].agg(lambda v: dict(v.value_counts())))
    after_handoff = pairs[pairs["conversation_id"].isin(set(handoffs["conversation_id"])) & (pairs["turn_index"] > 1)]
    print(f"poruka nakon handoffa: {len(after_handoff)}")

    print_section("9. RAG")
    rag_answers = answers[answers["route_id"].map(ROUTE_TYPES) == "rag"].copy()
    rag_answers["broj_dokumenata"] = rag_answers["retrieved_documents"].map(len)
    rag_answers["izvori"] = rag_answers["retrieved_documents"].map(
        lambda documents: ", ".join(sorted({document["source"] for document in documents})) or "—"
    )
    rag_answers["ima_dokumente"] = rag_answers["broj_dokumenata"] > 0
    print_frame(rating_table(rag_answers, "ima_dokumente"))
    print_frame(rag_answers.groupby(["route_id", "izvori", "broj_dokumenata"]).size().rename("odgovora").to_frame())
    print("chunk_index vrijednosti:", sorted({document.get("chunk_index") for documents in rag_answers["retrieved_documents"] for document in documents}))
    print("previewi:", sorted({document.get("preview") for documents in rag_answers["retrieved_documents"] for document in documents}))
    print("RAG odgovori bez dokumenata po ishodu routinga:",
          rag_answers[~rag_answers["ima_dokumente"]]["routing_outcome"].value_counts().to_dict())

    print_section("10. AKCIJE (redis_counter, weather_lookup)")
    action_answers = answers[answers["action_result"].notna()].copy()
    action_answers["ok"] = action_answers["action_result"].map(lambda result: result.get("ok"))
    action_answers["vrijednost_akcije"] = action_answers["action_result"].map(
        lambda result: (result.get("variables") or {}).get("counter_value",
                                                            (result.get("variables") or {}).get("temperature"))
    )
    action_answers["brojevi_u_odgovoru"] = action_answers["assistant_text"].map(numbers_in_text)
    print_frame(action_answers[["route_id", "username", "ok", "vrijednost_akcije", "brojevi_u_odgovoru", "rating", "assistant_text"]])
    redis_answers = action_answers[action_answers["route_id"] == "redis_counter"].copy()
    redis_answers["kljuc"] = redis_answers["action_result"].map(lambda result: result["variables"].get("redis_key"))
    redis_answers["anonimni_kljuc"] = redis_answers["kljuc"].str.contains(":anonymous:")
    print("\nredis vrijednosti po tipu ključa:",
          redis_answers.groupby("anonimni_kljuc")["vrijednost_akcije"].apply(list).to_dict())
    print("napomena: anonimni ključ je jedinstven po razgovoru, pa bi prvi inkrement trebao biti 1.")

    print_section("11. PROBLEMI U SADRŽAJU ODGOVORA")
    issue_rows = answers.explode("answer_issues").dropna(subset=["answer_issues"])
    issue_table = (
        issue_rows.groupby("answer_issues")["rating"].agg(
            ukupno="size",
            negativno=lambda values: int((values == RATING_NEGATIVE).sum()),
            pozitivno=lambda values: int((values == RATING_POSITIVE).sum()),
        ).sort_values("ukupno", ascending=False)
    )
    print_frame(issue_table)
    issue_table.to_csv(TABLES_DIR / "problemi_u_odgovorima.csv", encoding="utf-8")
    correctly_routed_negative = pairs[(pairs["routing_outcome"] == OUTCOME_CORRECT) & (pairs["rating"] == RATING_NEGATIVE)]
    print("\nnegativne ocjene na prihvatljivo usmjerenim odgovorima:")
    print_frame(correctly_routed_negative[["route_id", "user_text", "assistant_text", "answer_issues"]])

    print_section("12. ANONIMNI VS POZNATI")
    print_frame(plot_anonymous_vs_known(pairs))
    print("\nruta × anonimnost:")
    print_frame(pd.crosstab(answers["route_id"], answers["is_anonymous"].map({True: "anonimni", False: "poznati"})))

    export_columns = [
        "conversation_id", "username", "turn_index", "user_text", "route_id", "routing_outcome",
        "rating", "handoff_requested", "assistant_text", "answer_issues",
    ]
    pairs[export_columns].assign(
        expected_route=pairs["user_text"].map(EXPECTED_ROUTE_BY_TEXT),
        answer_issues=pairs["answer_issues"].map("; ".join),
    ).to_csv(TABLES_DIR / "parovi_upit_odgovor.csv", index=False, encoding="utf-8")
    print(f"\ntablice: {TABLES_DIR.relative_to(REPO_ROOT).as_posix()}/*.csv")


if __name__ == "__main__":
    main()
