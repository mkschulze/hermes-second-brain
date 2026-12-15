"""Seeded background notes: plausible distractors around the hand-written clusters (D-19).

Modest on purpose: generic meeting, tooling and bookkeeping notes, not dense near-duplicates of the
authored clusters (research Pitfall 8). generate(n, seed) is a pure function of its arguments and a
prefix of generate(m, seed) for n <= m, so a smaller background is always the first part of a larger one.
"""

import json
import random
from datetime import UTC, datetime, timedelta

from eval.fixtures import Note
from typedb_brain.core.identifiers import NoteKind

CLUSTER = "bg"
_FIRST_DAY = datetime(2025, 1, 1, 10, tzinfo=UTC)
_DAYS = (datetime(2026, 11, 30, tzinfo=UTC) - _FIRST_DAY).days + 1

_PEOPLE = [
    "Anna",
    "Bernd",
    "Clara",
    "David",
    "Elena",
    "Felix",
    "Greta",
    "Hannes",
    "Ines",
    "Jonas",
    "Karla",
    "Lukas",
]
_TOPICS = {
    "de": [
        "die Quartalsplanung",
        "den Umzug des Büros",
        "die neue Webseite",
        "das Inventar",
        "die Schulung im Herbst",
        "den Lieferantenvertrag",
        "die Reisekosten",
        "das Archiv",
        "die Wartung der Server",
        "den Jahresrückblick",
        "die Urlaubsplanung",
        "den Messestand",
        "die Kundenumfrage",
        "das Backup-Konzept",
        "die Raumbelegung",
    ],
    "en": [
        "the quarterly plan",
        "the office move",
        "the new website",
        "the inventory",
        "the autumn training",
        "the supplier contract",
        "travel expenses",
        "the archive",
        "server maintenance",
        "the annual review",
        "holiday planning",
        "the trade fair stand",
        "the customer survey",
        "the backup concept",
        "room booking",
    ],
}
_DAY = {
    "de": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag"],
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
}
_TOOLS = [
    "Make",
    "Docker",
    "Git",
    "Ruff",
    "Bash",
    "Cron",
    "Rsync",
    "Ansible",
    "Terraform",
    "Vim",
    "Tmux",
    "Nginx",
]
_TASKS = {
    "de": [
        "nächtliche Sicherungen",
        "das Verteilen der Berichte",
        "die Formatprüfung",
        "den Abgleich der Dateien",
        "die Testläufe",
        "das Aufräumen alter Logs",
    ],
    "en": [
        "nightly backups",
        "distributing the reports",
        "format checks",
        "syncing files",
        "test runs",
        "cleaning old logs",
    ],
}
_PLACES = [
    "dem Ordner config",
    "dem Verzeichnis ops",
    "der Datei setup.toml",
    "dem Unterordner tools",
    "der Datei defaults.yaml",
]
_PLACES_EN = [
    "the config folder",
    "the ops directory",
    "the file setup.toml",
    "the tools subfolder",
    "the file defaults.yaml",
]
_ITEMS = [
    "Büromaterial",
    "Softwarelizenz",
    "Druckerpapier",
    "Bahnticket",
    "Hotelrechnung",
    "Porto",
    "Kaffeemaschine",
    "Schulungsgebühr",
]
_ITEMS_EN = [
    "office supplies",
    "software licence",
    "printer paper",
    "train ticket",
    "hotel invoice",
    "postage",
    "coffee machine",
    "training fee",
]
_CONCEPTS = [
    "meeting",
    "planung",
    "backup",
    "tooling",
    "inventar",
    "reise",
    "vertrag",
    "archiv",
    "server",
    "umfrage",
    "kosten",
    "schulung",
    "website",
    "büro",
    "logs",
    "format",
]


def _version(rng: random.Random) -> str:
    return f"{rng.randrange(1, 9)}.{rng.randrange(20)}"


def _text(rng: random.Random, lang: str) -> str:
    family = rng.randrange(3)
    hour = rng.randrange(8, 18)
    if lang == "de":
        return [
            f"Das Treffen mit {rng.choice(_PEOPLE)} über {rng.choice(_TOPICS['de'])} findet am {rng.choice(_DAY['de'])} um {hour} Uhr statt.",
            f"Das Werkzeug {rng.choice(_TOOLS)} wird für {rng.choice(_TASKS['de'])} verwendet, die Einstellungen liegen seit Version {_version(rng)} in {rng.choice(_PLACES)}.",
            f"Die Position {rng.choice(_ITEMS)} wurde am {rng.choice(_DAY['de'])} dem Konto {rng.randrange(1000, 9999)} zugeordnet.",
        ][family]
    return [
        f"The meeting with {rng.choice(_PEOPLE)} about {rng.choice(_TOPICS['en'])} is scheduled for {rng.choice(_DAY['en'])} at {hour}:00.",
        f"The tool {rng.choice(_TOOLS)} is used for {rng.choice(_TASKS['en'])}; its settings live in {rng.choice(_PLACES_EN)} since version {_version(rng)}.",
        f"The entry {rng.choice(_ITEMS_EN)} was assigned to account {rng.randrange(1000, 9999)} on {rng.choice(_DAY['en'])}.",
    ][family]


def generate(n: int = 2000, seed: int = 7) -> list[Note]:
    rng = random.Random(seed)
    # Only the auto-approved kinds: review-gated kinds would never be recallable, so not distractors.
    kinds = [NoteKind.PROJECT_FACT, NoteKind.LEARNED_WORKFLOW]
    seen: set[str] = set()
    notes = []
    for i in range(n):
        lang = rng.choice(("de", "en"))
        text = _text(rng, lang)
        while text in seen:
            text = _text(rng, lang)
        seen.add(text)
        valid = _FIRST_DAY + timedelta(days=rng.randrange(_DAYS))
        notes.append(
            Note(
                id=f"bg-{i + 1:05d}",
                cluster=CLUSTER,
                kind=kinds[i % len(kinds)],
                lang=lang,
                text=text,
                valid_from=valid.strftime("%Y-%m-%dT%H:%M:%SZ"),
                recorded_at=(valid + timedelta(minutes=5)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                concepts=tuple(sorted(rng.sample(_CONCEPTS, rng.randrange(3)))),
            )
        )
    return notes


def json_lines(notes: list[Note]) -> str:
    """The notes as fixture-format JSON lines (the form the unit test hashes)."""
    return "".join(
        json.dumps(
            {
                "rec": "note",
                "id": n.id,
                "cluster": n.cluster,
                "kind": n.kind.value,
                "lang": n.lang,
                "text": n.text,
                "valid_from": n.valid_from,
                "recorded_at": n.recorded_at,
                "last_used_at": n.last_used_at,
                "concepts": list(n.concepts),
            },
            ensure_ascii=False,
        )
        + "\n"
        for n in notes
    )
