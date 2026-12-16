"""Incident response on a project database: find secrets that slipped past the filter (audit) and
remove a value from it (purge, STOR-08).

read_texts is the one reader of every string attribute: it walks every exported record plus the two
types the export leaves out, inside ONE read transaction, and keeps the keys that the schema declares
as string attributes (queries.STRING_ATTRIBUTES, parsed from the migration files). find_matches sorts
the hits of a value over that reader; purge_in_place is the one place that runs the seven purge
mutations, the single documented exception to never-delete. Nothing in here prints, logs or raises
with a text; ids that may themselves hold a secret go through safe_ref.
"""

import hashlib
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.secrets import detect
from . import export, queries, repository
from .connection import ProjectMeta
from .errors import ReadFailed, error_code


@dataclass(frozen=True)
class TextRecord:
    field: str  # "<record type>.<attribute>"
    record_id: str
    text: str


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def concept_ref(name: str) -> str:
    """A concept is identified by its name, which is the value: report a hash prefix instead."""
    return "concept#" + _digest(name)


def safe_ref(kind: str, record_id: str, exact: Iterable[str]) -> str:
    """The id, unless the id itself holds a finding: then kind#<sha256 prefix>."""
    return record_id if not detect(record_id, exact) else f"{kind}#{_digest(record_id)}"


def _owner(rec_type: str, rec: dict, attrs: dict) -> str:
    """The id a finding is reported under: the record's own id, else the note it hangs off."""
    match rec_type:
        case "note":
            return attrs["note_id"]
        case "concept":
            return concept_ref(attrs["concept_name"])
        case "session":
            return attrs["session_id"]
        case "episode":
            return attrs["episode_id"]
        case "batch":
            return attrs["batch_key"]
        case "meta":
            return attrs["meta_key"]
        case "link":
            return rec["source"]
        case "supersession":
            return rec["newer"]
        case _:  # derivation, review, retraction
            return rec["note"]


def _texts(rec_type: str, rec: dict, attrs: dict) -> Iterator[TextRecord]:
    if rec_type == "mention":  # references only
        return
    owner = _owner(rec_type, rec, attrs)
    for key, value in attrs.items():
        if key not in queries.STRING_ATTRIBUTES:
            continue
        for text in value if isinstance(value, list) else [value]:
            yield TextRecord(f"{rec_type}.{key}", owner, text)


def _own_attrs(rec: dict) -> dict:
    """The record's own attributes. The export renames retraction_reason to reason, and an episode's
    session_id is a reference to its session, not an attribute of the episode."""
    if rec["rec"] == "note":
        return rec["attrs"]
    attrs = {k: v for k, v in rec.items() if k != "rec"}
    if rec["rec"] == "episode":
        del attrs["session_id"]
    if rec["rec"] == "retraction" and "reason" in attrs:
        attrs["retraction_reason"] = attrs.pop("reason")
    return attrs


def read_texts(driver, meta: ProjectMeta) -> list[TextRecord]:
    """Every string attribute value of every record of the project, from one READ transaction."""
    out: list[TextRecord] = []
    try:
        with driver.transaction(meta.db_name, TransactionType.READ) as tx:
            for rec in export.records(tx, meta.embedding.attribute):
                out += _texts(rec["rec"], rec, _own_attrs(rec))
            for rec_type, query in (
                ("batch", queries.AUDIT_BATCHES),
                ("meta", queries.AUDIT_META),
            ):
                for doc in export._docs(tx, query):
                    out += _texts(rec_type, doc, doc["attrs"])
    except TypeDBDriverException as e:
        raise ReadFailed(error_code(e)) from None
    return out


# --- purge (STOR-08, D-02) ---

PURGED_TEXT = "[purged]"
PURGED_ACTOR = "purged"  # a valid id, so a later JSONL import still loads
_CHUNK = 200  # rows per purge query

NOTE_FIELDS = frozenset(
    {"note.content", "note.note_id", "note.external_ref", "note.content_hash"}
)  # a hit here deletes the note
REDACT_FIELDS = frozenset({"episode.transcript", "concept.concept_name"})
REWRITE_FIELDS = frozenset(
    {"review.decided_by", "retraction.retracted_by", "retraction.retraction_reason"}
)
# records whose record_id is a note id: they go with a deleted note
NOTE_OWNED = frozenset(
    {"note", "derivation", "review", "retraction", "link", "supersession"}
)
_REWRITE_QUERIES = {
    "review.decided_by": (queries.REDACT_DECIDED_BY, PURGED_ACTOR),
    "retraction.retracted_by": (queries.REDACT_RETRACTED_BY, PURGED_ACTOR),
    "retraction.retraction_reason": (queries.REDACT_RETRACTION_REASON, PURGED_TEXT),
}


def concept_placeholder() -> str:
    """Concept names are @key, so each concept gets its own; never derived from the value or old name."""
    return "[purged-" + uuid.uuid4().hex[:8] + "]"


@dataclass(frozen=True)
class Matches:
    hits: tuple[TextRecord, ...]
    note_ids: tuple[str, ...]  # notes to delete
    blocked: tuple[TextRecord, ...]  # copies purge cannot rewrite
    resurrected: tuple[str, ...]  # older notes that may become current again (O-1)

    @property
    def empty(self) -> bool:
        return not self.hits


def find_matches(driver, meta: ProjectMeta, value: str) -> Matches:
    """Every copy of value (case-insensitive) in any string attribute, sorted by what purge does with it."""
    if not value:
        raise ValueError("value must not be empty")
    needle = value.casefold()
    hits = tuple(t for t in read_texts(driver, meta) if needle in t.text.casefold())
    note_ids = tuple(sorted({t.record_id for t in hits if t.field in NOTE_FIELDS}))
    deleted = set(note_ids)
    handled = NOTE_FIELDS | REDACT_FIELDS | REWRITE_FIELDS
    blocked = tuple(
        t
        for t in hits
        if t.field not in handled
        and not (t.field.split(".")[0] in NOTE_OWNED and t.record_id in deleted)
    )
    return Matches(hits, note_ids, blocked, _resurrected(driver, meta, note_ids))


def _resurrected(
    driver, meta: ProjectMeta, note_ids: tuple[str, ...]
) -> tuple[str, ...]:
    if not note_ids:  # no zero-row given list (QEX23)
        return ()
    try:
        with driver.transaction(meta.db_name, TransactionType.READ) as tx:
            answer = tx.query(
                queries.SUPERSEDES_OF, given_rows=[{"i": i} for i in note_ids]
            ).resolve()
            older = {
                r.get("j").as_attribute().get_value() for r in answer.as_concept_rows()
            }
    except TypeDBDriverException as e:
        raise ReadFailed(error_code(e)) from None
    return tuple(sorted(older - set(note_ids)))


def purge_in_place(driver, db_name: str, matches: Matches) -> dict[str, int]:
    """Delete the matched notes with their relations and rewrite the other fields, in one transaction.

    Refuses before any write when a copy sits where purge cannot rewrite it, so a purge never reports
    success with a copy left behind. The text of a hit never enters an error or a log.
    """
    if matches.blocked:
        raise ValueError("purge: blocked fields")
    deleted = set(matches.note_ids)
    transcripts = sorted(
        {t.record_id for t in matches.hits if t.field == "episode.transcript"}
    )
    names = sorted({t.text for t in matches.hits if t.field == "concept.concept_name"})
    steps = [
        (queries.DELETE_NOTE_RELATIONS, [{"i": i} for i in matches.note_ids]),
        (queries.DELETE_NOTE, [{"i": i} for i in matches.note_ids]),
        (queries.REDACT_TRANSCRIPT, [{"i": i, "p": PURGED_TEXT} for i in transcripts]),
        (
            queries.REDACT_CONCEPT_NAME,
            [{"o": n, "p": concept_placeholder()} for n in names],
        ),
    ]
    fields = 0
    for field, (query, placeholder) in _REWRITE_QUERIES.items():
        olds = sorted(
            {
                t.text
                for t in matches.hits
                if t.field == field and t.record_id not in deleted
            }
        )
        fields += len(olds)
        steps.append((query, [{"o": o, "p": placeholder} for o in olds]))
    steps = [(query, rows) for query, rows in steps if rows]
    if steps:

        def work(q):
            for query, rows in steps:
                for i in range(0, len(rows), _CHUNK):
                    q(query, rows[i : i + _CHUNK])

        repository.run_write(driver, db_name, work)
    return {
        "notes": len(matches.note_ids),
        "episodes": len(transcripts),
        "concepts": len(names),
        "fields": fields,
    }
