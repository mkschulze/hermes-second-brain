"""All TypeQL text of the package, including the schema migration files (D-09).

Values only via given rows; the only interpolations are enum labels from core.identifiers.label()
and validated ints.
"""

import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from ...core.boundary import threshold_literal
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
    source_kind: SourceKind,
    with_version: bool,
    with_model: bool,
    with_role: bool = False,
) -> str:
    kind = label(source_kind, SourceKind)
    given = "$i: string, $src: string"
    has = ""
    if with_role:
        given += ", $er: string"
        has += ", has evidence_role == $er"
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
# put returns a row whether it inserted or matched, so replays are detected with a read first
CONCEPT_EXISTS = (
    "given $n: string; match $c isa concept, has concept_name == $n; select $c;"
)
MENTION_EXISTS = (
    "given $i: string, $n: string; "
    "match $x isa note, has note_id == $i; $c isa concept, has concept_name == $n; "
    "$m isa mention (note: $x, concept: $c); select $m;"
)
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


# The only queries that change a note attribute: last_used_at here, content and embedding on
# retraction (STOR-07). SET_SCHEMA_VERSION and SET_BATCH_STATE update brain_meta and extraction_batch.
TOUCH_LAST_USED = (
    "given $i: string, $t: datetime; "
    "match $n isa note, has note_id == $i; "
    "update $n has last_used_at == $t;"
)
RETRACT_CONTENT = (
    "given $i: string, $p: string; "
    "match $n isa note, has note_id == $i; "
    "update $n has content == $p;"
)
# The attribute name is the one SCHEMA_EMBEDDING_ATTRIBUTES allows (pinned by test_structural).
DROP_EMBEDDING = (
    "given $i: string; "
    "match $n isa note, has note_id == $i, has embedding $e; "
    "delete has $e of $n;"
)

# brain purge's mutations (STOR-08, D-02): the only deletes of knowledge, run only by
# adapters/typedb/incident.py (test_structural pins that). A note still plays a @card(1) role while its
# relations exist (CNT5), so DELETE_NOTE_RELATIONS runs first in the same transaction.
DELETE_NOTE_RELATIONS = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; $r isa $t, links ($n); "
    "delete $r;"
)
DELETE_NOTE = "given $i: string; match $n isa note, has note_id == $i; delete $n;"
REDACT_TRANSCRIPT = (
    "given $i: string, $p: string; "
    "match $e isa episode, has episode_id == $i; "
    "update $e has transcript == $p;"
)
# concept names are @key: every concept gets its own placeholder (CNT9 otherwise)
REDACT_CONCEPT_NAME = (
    "given $o: string, $p: string; "
    "match $c isa concept, has concept_name == $o; "
    "update $c has concept_name == $p;"
)
# keyed by the old value, so one row rewrites every record that holds it
REDACT_DECIDED_BY = (
    "given $o: string, $p: string; "
    "match $r isa review, has decided_by == $o; "
    "update $r has decided_by == $p;"
)
REDACT_RETRACTED_BY = (
    "given $o: string, $p: string; "
    "match $r isa retraction, has retracted_by == $o; "
    "update $r has retracted_by == $p;"
)
REDACT_RETRACTION_REASON = (
    "given $o: string, $p: string; "
    "match $r isa retraction, has retraction_reason == $o; "
    "update $r has retraction_reason == $p;"
)

# --- extraction progress (migration 0003, R-1): one batch per job, state done only together with its notes ---

INSERT_BATCH = (
    "given $b: string, $s: string, $st: string, $at: integer, $ev: string, $ra: datetime; "
    "match $x isa session, has session_id == $s; "
    "not { $y isa extraction_batch, has batch_key == $b; }; "
    "insert $y isa extraction_batch, has batch_key == $b, has extraction_state == $st, "
    "has extraction_attempts == $at, has extraction_version == $ev, has recorded_at == $ra; "
    "batch_session (session: $x, batch: $y);"
)
SET_BATCH_STATE = (
    "given $b: string, $st: string, $at: integer; "
    "match $x isa extraction_batch, has batch_key == $b; "
    "update $x has extraction_state == $st; update $x has extraction_attempts == $at;"
)
ADD_BATCH_KEY = (
    "given $b: string, $k: string; "
    "match $x isa extraction_batch, has batch_key == $b; "
    "not { $x has message_key == $k; }; "
    "insert $x has message_key == $k;"
)
BATCH_EXISTS = (
    "given $b: string; match $x isa extraction_batch, has batch_key == $b; select $x;"
)
BATCH_DONE = (
    "given $b: string; "
    'match $x isa extraction_batch, has batch_key == $b, has extraction_state "done"; select $x;'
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

# Every string attribute of the schema, parsed from the migration files: the audit and the purge
# cover exactly this set, so a string attribute added by a later migration is covered or a test fails.
_STRING_DECL = re.compile(r"attribute\s+(\w+),\s*value\s+string([^;]*);")
_DECLARED = [m for mig in load_migrations() for m in _STRING_DECL.finditer(mig.text)]
STRING_ATTRIBUTES = frozenset(m[1] for m in _DECLARED)
CLOSED_ATTRIBUTES = frozenset(m[1] for m in _DECLARED if "@values" in m[2])


def initial_schema(embedding: EmbeddingConfig) -> str:
    """Migration 1 with the vector dimension filled in."""
    text = load_migrations()[0].text.replace(_SLOT, str(embedding.dim))
    if _SLOT in text:
        raise ValueError("embedding dimension placeholder left in the schema")
    return text


# --- export, restore and counts (Plan 02-05) ---

COUNTED_TYPES = (
    *(k.value for k in NoteKind),
    "concept",
    "session",
    "episode",
    "brain_meta",
    "session_episode",
    "mention",
    "derivation",
    "review",
    "retraction",
    *(k.value for k in LinkKind),
    "supersession",
)
_OWNED = re.compile(r"embedding(_[a-z0-9]+)?|external_ref|last_used_at")


def count_query(type_label: str) -> str:
    """Instances of exactly one type, counted through a bound variable (role-player pairs are not instances)."""
    if type_label not in COUNTED_TYPES:
        raise ValueError("not a counted type")
    return f"match $x isa! {type_label}; reduce $total = count($x);"


def count_owned(attribute: str) -> str:
    """Owner-attribute pairs of a note attribute (shared attribute nodes still count once per owner)."""
    if not _OWNED.fullmatch(attribute):
        raise ValueError("not a countable note attribute")
    return f"match $n isa note, has {attribute} $a; reduce $total = count($a);"


# Export reads. Datetimes arrive as ISO strings without a zone (UTC), vectors as float lists.
EXPORT_NOTES = (
    'match $n isa! $t; $t sub note; fetch { "kind": label($t), "attrs": { $n.* } };'
)
EXPORT_CONCEPTS = 'match $c isa concept; fetch { "attrs": { $c.* } };'
EXPORT_MENTIONS = (
    "match $m isa mention, links (note: $n, concept: $c); "
    '$n has note_id $i; $c has concept_name $cn; fetch { "note": $i, "concept": $cn };'
)
# the two types the export leaves out (progress markers and the project's own config), for the audit
AUDIT_BATCHES = 'match $b isa extraction_batch; fetch { "attrs": { $b.* } };'
AUDIT_META = 'match $m isa brain_meta; fetch { "attrs": { $m.* } };'
EXPORT_SESSIONS = 'match $s isa session; fetch { "attrs": { $s.* } };'
EXPORT_EPISODES = (
    "match $e isa episode; $s isa session, has session_id $sid; "
    'session_episode (session: $s, episode: $e); fetch { "attrs": { $e.* }, "session_id": $sid };'
)
EXPORT_SUPERSESSIONS = (
    "match $l isa supersession, links (newer: $x, older: $y); "
    '$x has note_id $a; $y has note_id $b; fetch { "newer": $a, "older": $b, "attrs": { $l.* } };'
)
EXPORT_REVIEWS = (
    "match $r isa review, links (note: $n); $n has note_id $i; "
    'fetch { "note": $i, "attrs": { $r.* } };'
)
EXPORT_RETRACTIONS = (
    "match $r isa retraction, links (note: $n); $n has note_id $i; "
    'fetch { "note": $i, "attrs": { $r.* } };'
)


def export_derivations(source_kind: SourceKind) -> str:
    kind = label(source_kind, SourceKind)
    sid = _SOURCE_ID[source_kind]
    return (
        f"match $d isa derivation, links (source: $s, note: $n); $s isa {kind}, has {sid} $sid; "
        '$n has note_id $i; fetch { "note": $i, "source_id": $sid, "attrs": { $d.* } };'
    )


def export_links(kind: LinkKind) -> str:
    k = label(kind, LinkKind)
    return (
        f"match $l isa! {k}, links (source: $x, target: $y); $x has note_id $a; $y has note_id $b; "
        'fetch { "source": $a, "target": $b, "attrs": { $l.* } };'
    )


# --- recall reads (Plan 03-05). READ transactions only; values through given rows (D-15). ---

MAX_VECTOR_LIMIT = 1000


def _vector_search_stage(embedding: EmbeddingConfig, floor: float, limit: int) -> str:
    if type(limit) is not int or not 1 <= limit <= MAX_VECTOR_LIMIT:
        raise ValueError(f"vector limit must be an int in 1..{MAX_VECTOR_LIMIT}")
    attr = embedding.attribute  # validated against SCHEMA_EMBEDDING_ATTRIBUTES
    return (
        f'given $q: vector({embedding.dim}, "float32"); '
        f"match let $e, $s in cosine_similarity_search({attr}, $q, {threshold_literal(floor)}); "
        f"$n isa note, has {attr} $e, has note_id $i; select $n, $i, $s; "
    )


def vector_candidates(embedding: EmbeddingConfig, floor: float, limit: int) -> str:
    """Shape S1 (D-09): the search alone in the first stage, is_recallable in the second.

    Do not move is_recallable into the search stage: the same stage flips the planner to the lossy ANN path (research Pitfall 1).
    """
    return (
        _vector_search_stage(embedding, floor, limit)
        + f"match let $ok in is_recallable($n); select $i, $s; sort $s desc; limit {limit};"
    )


def vector_unfiltered(embedding: EmbeddingConfig, floor: float, limit: int) -> str:
    """The first stage alone, no policy: trace only, to name what the policy removed."""
    return (
        _vector_search_stage(embedding, floor, limit).replace(
            "select $n, $i, $s;", "select $i, $s;"
        )
        + f"sort $s desc; limit {limit};"
    )


# kind label, content, valid_from and the optional last_used_at per note; never the embedding
NOTE_DETAILS = (
    "given $i: string; "
    "match $n isa! $t, has note_id == $i, has content $c, has valid_from $vf; $t sub note; "
    "try { $n has last_used_at $lu; }; select $i, $t, $c, $vf, $lu;"
)
# every note_link relation the note plays in, supersession included; counted in Python per note
LINK_COUNTS = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; $l isa note_link, links ($n); select $i, $l;"
)


# --- concept leg, expansion and trace diagnostics (Plan 03-08). Never like, or, or not {} here
# (typedb#8061, #8062/#8065); policy is the is_recallable / is_approved schema functions. ---

# reverse contains: the bound query text contains the stored concept name (6 ms at 10k concepts)
CONCEPTS_IN_TEXT = (
    "given $q: string; "
    "match $c isa concept, has concept_name $cn; $q contains $cn; select $cn;"
)
# every mention relation of the concept counts, recallable or not; counted in Python per name
CONCEPT_MENTION_COUNTS = (
    "given $cn: string; "
    "match $c isa concept, has concept_name == $cn; $m isa mention, links (concept: $c); "
    "select $cn, $m;"
)
CONCEPT_NOTES = (
    "given $cn: string; "
    "match $c isa concept, has concept_name == $cn; mention (note: $x, concept: $c); "
    "let $ok in is_recallable($x); $x has note_id $i; select $cn, $i;"
)
NOTE_CONCEPTS = (
    "given $i: string; "
    "match $x isa note, has note_id == $i; mention (note: $x, concept: $c); "
    "$c has concept_name $cn; select $i, $cn;"
)
# any note_link kind, either direction; supersession labels and the seed itself are dropped in Python
NEIGHBOURS = (
    "given $i: string; "
    "match $a isa note, has note_id == $i; $l isa! $lt, links ($a, $b); $lt sub note_link; "
    "$b isa note; let $ok in is_recallable($b); $b has note_id $j; select $i, $j, $lt;"
)
EXCLUDED_RETRACTED = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; retraction (note: $n); select $i;"
)
EXCLUDED_REVIEW = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; $r isa review, links (note: $n), has decision $d; "
    "select $i, $d;"
)
EXCLUDED_SUPERSEDED_BY = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; supersession (older: $n, newer: $m); "
    "let $ok in is_approved($m); $m has note_id $by; select $i, $by;"
)


# --- Phase 5 reads (Plan 05-05): extraction coverage, dedup and review. READ transactions; given rows only. ---

NOTE_IDS_PRESENT = "given $i: string; match $n isa note, has note_id == $i; select $i;"
NOTE_ORIGINS = "given $i: string; match $n isa note, has note_id == $i, has origin $o; select $i, $o;"
BATCH_STATE_OF = (
    "given $b: string; "
    "match $x isa extraction_batch, has batch_key == $b, has extraction_state $st, "
    "has extraction_attempts $at; select $b, $st, $at;"
)
# only batches in state done count as covered (R-1): a pending or failed job covers nothing
SESSION_COVERAGE = (
    "given $s: string; "
    "match $x isa session, has session_id == $s; "
    'batch_session (session: $x, batch: $y); $y isa extraction_batch, has extraction_state "done", '
    "has message_key $k; select $s, $k;"
)

# every note with its concrete kind; content and dates come from NOTE_DETAILS (list, status counts)
ALL_NOTES = "match $n isa! $t, has note_id $i; $t sub note; select $i, $t;"
NOTE_RECORD = (
    "given $i: string; "
    "match $n isa note, has note_id == $i, has recorded_at $ra, has origin $o, has content_hash $h; "
    "select $i, $ra, $o, $h;"
)
REVIEW_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; "
    "$r isa review, links (note: $n), has decision $d, has decided_by $by, has decided_at $da; "
    "select $i, $d, $by, $da;"
)
RETRACTION_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; "
    "$r isa retraction, links (note: $n), has retracted_by $by, has retracted_at $at; "
    "try { $r has retraction_reason $re; }; select $i, $by, $at, $re;"
)
# newer/older, never source/target (INF11)
SUPERSEDES_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; supersession (newer: $n, older: $o); "
    "$o has note_id $j; select $i, $j;"
)
SUPERSEDED_BY_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; supersession (older: $n, newer: $m); "
    "$m has note_id $j; select $i, $j;"
)
# any note_link kind, either direction; policy-free (show, not recall); supersession dropped in Python
NOTE_LINKS = (
    "given $i: string; "
    "match $a isa note, has note_id == $i; $l isa! $lt, links ($a, $b); $lt sub note_link; "
    "$b isa note, has note_id $j; select $i, $j, $lt;"
)
# shortcut: session-sourced derivations only; episode-sourced ones from Phase 3 fixtures are not shown
DERIVATIONS_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; $d isa derivation, links (source: $s, note: $n); "
    "$s isa session, has session_id $sid; "
    "try { $d has evidence_role $er; }; try { $d has extraction_version $ev; }; "
    "select $i, $sid, $er, $ev;"
)
BATCH_STATES = "match $x isa extraction_batch, has batch_key $b, has extraction_state $st; select $b, $st;"
# evidence_role of each derivation of a note (D-22); no or, like or not {} (typedb#8061)
NOTE_EVIDENCE = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; $d isa derivation, links (note: $n), has evidence_role $er; "
    "select $i, $er;"
)
