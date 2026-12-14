"""All TypeQL text of the package, including the schema migration files (D-09).

Values only via given rows; the only interpolations are enum labels from core.identifiers.label()
and validated ints.
"""

import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from ...core.identifiers import LinkKind, NoteKind, SourceKind, label
from ...core.project import EmbeddingConfig

META_KEY = "brain"

INSERT_BRAIN_META = (
    "given $k: string, $v: integer, $a: string, $m: string, $d: integer, "
    "$dp: string, $qp: string, $ra: datetime; "
    "insert $x isa brain_meta, has meta_key == $k, has schema_version == $v, "
    "has embedding_attribute == $a, has embedding_model_id == $m, has embedding_dim == $d, "
    "has embedding_doc_prefix == $dp, has embedding_query_prefix == $qp, has recorded_at == $ra;"
)
READ_BRAIN_META = 'match $m isa brain_meta; fetch { "meta": { $m.* } };'
SET_SCHEMA_VERSION = (
    "given $v: integer; match $m isa brain_meta; update $m has schema_version == $v;"
)

MAX_EXTERNAL_REFS = 32


def insert_note(
    kind: NoteKind, embedding: EmbeddingConfig | None, ref_count: int
) -> str:
    """Immutable idempotent note insert (P2-F3). Refs are part of the creating insert, so a replay adds none."""
    if type(ref_count) is not int or not 0 <= ref_count <= MAX_EXTERNAL_REFS:
        raise ValueError("ref_count out of range")
    given = (
        "$i: string, $c: string, $h: string, $vf: datetime, $ra: datetime, $o: string"
    )
    has = (
        "has note_id == $i, has content == $c, has content_hash == $h, "
        "has valid_from == $vf, has recorded_at == $ra, has origin == $o"
    )
    if embedding is not None:
        given += f', $v: vector({embedding.dim}, "float32")'
        has += f", has {embedding.attribute} == $v"
    for k in range(ref_count):
        given += f", $r{k}: string"
        has += f", has external_ref == $r{k}"
    return (
        f"given {given}; match not {{ $x isa note, has note_id == $i; }}; "
        f"insert $n isa {label(kind, NoteKind)}, {has};"
    )


def insert_link(kind: LinkKind) -> str:
    """supports/refines/contradicts/related between two existing notes; one per kind and pair."""
    k = label(kind, LinkKind)
    return (
        "given $a: string, $b: string, $ra: datetime, $o: string; "
        "match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
        f"not {{ $l isa {k} (source: $x, target: $y); }}; "
        f"insert $l isa {k} (source: $x, target: $y), has recorded_at == $ra, has origin == $o;"
    )


# newer/older, never source/target: the overridden roles refuse them (INF11, P2-F20).
INSERT_SUPERSESSION = (
    "given $a: string, $b: string, $ra: datetime, $o: string; "
    "match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
    "not { $l isa supersession (newer: $x, older: $y); }; "
    "insert $l isa supersession (newer: $x, older: $y), has recorded_at == $ra, has origin == $o;"
)
INSERT_SESSION = (
    "given $s: string, $ra: datetime; "
    "match not { $x isa session, has session_id == $s; }; "
    "insert $x isa session, has session_id == $s, has recorded_at == $ra;"
)
INSERT_EPISODE = (
    "given $e: string, $s: string, $t: string, $ra: datetime; "
    "match $x isa session, has session_id == $s; "
    "not { $y isa episode, has episode_id == $e; }; "
    "insert $y isa episode, has episode_id == $e, has transcript == $t, has recorded_at == $ra; "
    "session_episode (session: $x, episode: $y);"
)
_SOURCE_ID = {SourceKind.SESSION: "session_id", SourceKind.EPISODE: "episode_id"}


def insert_derivation(
    source_kind: SourceKind, with_version: bool, with_model: bool
) -> str:
    kind = label(source_kind, SourceKind)
    given = "$i: string, $src: string"
    has = ""
    if with_version:
        given += ", $ev: string"
        has += ", has extraction_version == $ev"
    if with_model:
        given += ", $mi: string"
        has += ", has model_id == $mi"
    return (
        f"given {given}; match $n isa note, has note_id == $i; "
        f"$s isa {kind}, has {_SOURCE_ID[source_kind]} == $src; "
        "not { $d isa derivation (source: $s, note: $n); }; "
        f"insert $d isa derivation (source: $s, note: $n){has};"
    )


# put only where identity is the whole pattern (D-09, P2-F4): no clock, no other attribute.
PUT_CONCEPT = "given $n: string; put $c isa concept, has concept_name == $n;"
NOTE_EXISTS = "given $i: string; match $n isa note, has note_id == $i; select $n;"
PUT_MENTION = (
    "given $i: string, $n: string; "
    "match $x isa note, has note_id == $i; $c isa concept, has concept_name == $n; "
    "put mention (note: $x, concept: $c);"
)
INSERT_REVIEW = (
    "given $i: string, $d: string, $da: datetime, $by: string; "
    "match $n isa note, has note_id == $i; not { $r isa review (note: $n); }; "
    "insert $r isa review (note: $n), has decision == $d, has decided_at == $da, has decided_by == $by;"
)


def insert_retraction_record(with_reason: bool) -> str:
    given = "$i: string, $ra: datetime, $by: string"
    has = ", has retracted_at == $ra, has retracted_by == $by"
    if with_reason:
        given += ", $re: string"
        has += ", has retraction_reason == $re"
    return (
        f"given {given}; match $n isa note, has note_id == $i; "
        "not { $r isa retraction (note: $n); }; "
        f"insert $r isa retraction (note: $n){has};"
    )


# The only query that changes a note attribute (with SET_SCHEMA_VERSION on brain_meta).
TOUCH_LAST_USED = (
    "given $i: string, $t: datetime; "
    "match $n isa note, has note_id == $i; "
    "update $n has last_used_at == $t;"
)


_FILE = re.compile(r"(\d{4})_([a-z0-9_]+)\.tql")
_SLOT = "__EMBEDDING_DIM__"


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    text: str


def load_migrations(directory: Path | None = None) -> list[Migration]:
    """Read NNNN_name.tql files: unique, contiguous versions from 1; only migration 1 has the dim slot."""
    folder = directory if directory is not None else files(__package__) / "schema"
    found: list[Migration] = []
    for entry in folder.iterdir():
        if not entry.name.endswith(".tql"):
            continue
        m = _FILE.fullmatch(entry.name)
        if not m:
            raise ValueError(f"migration file name must be NNNN_name.tql: {entry.name}")
        found.append(Migration(int(m[1]), m[2], entry.read_text(encoding="utf-8")))
    found.sort(key=lambda mig: mig.version)
    if [mig.version for mig in found] != list(range(1, len(found) + 1)):
        raise ValueError("migration versions must be unique and contiguous from 1")
    for mig in found[1:]:
        if _SLOT in mig.text:
            raise ValueError(f"only migration 1 may contain {_SLOT}")
    return found


SCHEMA_VERSION = load_migrations()[-1].version


def initial_schema(embedding: EmbeddingConfig) -> str:
    """Migration 1 with the vector dimension filled in."""
    text = load_migrations()[0].text.replace(_SLOT, str(embedding.dim))
    if _SLOT in text:
        raise ValueError("embedding dimension placeholder left in the schema")
    return text
