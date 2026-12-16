"""Incident response on a project database: find secrets that slipped past the filter (audit now,
purge in Plan 06-03).

read_texts is the one reader of every string attribute: it walks every exported record plus the two
types the export leaves out, inside ONE read transaction, and keeps the keys that the schema declares
as string attributes (queries.STRING_ATTRIBUTES, parsed from the migration files). Nothing in here
prints, logs or raises with a text; ids that may themselves hold a secret go through safe_ref.
"""

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.secrets import detect
from . import export, queries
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
