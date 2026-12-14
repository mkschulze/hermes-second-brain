"""All TypeQL text of the package, including the schema migration files (D-09).

Values only via given rows; the only interpolations are enum labels from core.identifiers.label()
and validated ints.
"""

import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from ...core.identifiers import NoteKind, label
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
