"""Project database lifecycle: create (one schema transaction), the gate, schema v1 behaviour."""

import dataclasses
import re
import threading
import types

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch
from typedb.driver import TransactionType, TypeDBDriverException

from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import (
    inspect_project,
    open_project,
    read_meta,
)
from typedb_brain.adapters.typedb.errors import (
    EmbeddingMismatch,
    InitFailed,
    NotInitialised,
    ProjectExists,
    ProjectMissing,
    SchemaMismatch,
)
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.queries import SCHEMA_VERSION
from typedb_brain.core.boundary import threshold_literal
from typedb_brain.infra.settings import connect

pytestmark = pytest.mark.integration

T0 = "2026-01-01T00:00:00"
NOTE_ATTRS = (
    f"has content 'c', has content_hash 'h', has valid_from {T0}, "
    f"has recorded_at {T0}, has origin 'user'"
)
INSERT_NOTE = (
    'given $i: string, $v: vector(8,"float32"); '
    "insert $n isa {kind}, has note_id == $i, " + NOTE_ATTRS + ", has embedding == $v;"
)
INSERT_FACT = INSERT_NOTE.format(kind="project_fact")
SEARCH = (
    'given $q: vector(8,"float32"); '
    "match let $e,$s in cosine_similarity_search(embedding,$q,{thr}); "
    "$n isa note, has embedding $e, has note_id $i; select $i,$s; sort $s desc;"
)
VEC = [1.0] + [0.0] * 7
KINDS = ("user_preference", "project_fact", "architectural_rule", "learned_workflow")


def test_create_project_db_and_gate_opens_it(driver, fresh_slug):
    name = create_project_db(driver, TEST_NAMING, fresh_slug, TEST_EMBEDDING)
    assert name == "test_" + fresh_slug
    assert driver.databases.contains(name)
    opened = open_project(driver, TEST_NAMING, fresh_slug, embedding=TEST_EMBEDDING)
    assert opened.schema_version == SCHEMA_VERSION
    assert opened.embedding == TEST_EMBEDDING

    db = Scratch(driver, name)
    db.write(INSERT_FACT, [{"i": "n1", "v": VEC}])
    rows = db.read(SEARCH.format(thr=threshold_literal(0.5)), [{"q": VEC}])
    assert [r["i"] for r in rows] == ["n1"]


# --- the gate ----------------------------------------------------------------


def test_second_create_is_refused_and_keeps_one_brain_meta(driver, project_slug):
    with pytest.raises(ProjectExists):
        create_project_db(driver, TEST_NAMING, project_slug, TEST_EMBEDDING)
    db = Scratch(driver, "test_" + project_slug)
    assert len(db.read("match $m isa brain_meta; $m has meta_key $k; select $k;")) == 1


def test_open_missing_never_creates(driver, fresh_slug):
    with pytest.raises(ProjectMissing):
        open_project(driver, TEST_NAMING, fresh_slug, embedding=TEST_EMBEDDING)
    with pytest.raises(ProjectMissing):
        inspect_project(driver, TEST_NAMING, fresh_slug)
    assert not driver.databases.contains("test_" + fresh_slug)


@pytest.mark.parametrize("foreign", [False, True], ids=["empty", "foreign-schema"])
def test_uninitialised_database_is_refused(driver, fresh_slug, foreign):
    name = "test_" + fresh_slug
    driver.databases.create(name)  # the fresh_slug fixture deletes it
    if foreign:
        Scratch(driver, name).define("define entity person;")
    with pytest.raises(NotInitialised):
        inspect_project(driver, TEST_NAMING, fresh_slug)
    with pytest.raises(NotInitialised):
        open_project(driver, TEST_NAMING, fresh_slug, embedding=TEST_EMBEDDING)


def test_schema_version_mismatch_in_both_directions(driver, project_slug):
    kw = {"embedding": TEST_EMBEDDING}
    with pytest.raises(SchemaMismatch, match="brain migrate"):
        open_project(
            driver, TEST_NAMING, project_slug, expected_version=SCHEMA_VERSION + 1, **kw
        )
    with pytest.raises(SchemaMismatch, match="newer"):
        open_project(driver, TEST_NAMING, project_slug, expected_version=0, **kw)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("model_id", "test/other"),
        ("dim", 9),
        ("doc_prefix", "x: "),
        ("query_prefix", "y: "),
    ],
)
def test_embedding_mismatch_names_the_field(driver, project_slug, field, value):
    other = dataclasses.replace(TEST_EMBEDDING, **{field: value})
    with pytest.raises(EmbeddingMismatch) as e:
        open_project(driver, TEST_NAMING, project_slug, embedding=other)
    assert f"differs in: {field}" in str(e.value)


def test_gate_refuses_an_embedding_attribute_the_schema_does_not_define(db, driver):
    # WR-02: init can no longer record one; a database that somehow does is refused at the gate
    db.write(
        "match $m isa brain_meta; update $m has embedding_attribute == 'embedding_v2';"
    )
    with pytest.raises(SchemaMismatch, match="cannot use"):
        read_meta(driver, db.name)


def test_read_meta_returns_the_init_config(driver, project_slug):
    meta = read_meta(driver, "test_" + project_slug)
    assert meta.schema_version == SCHEMA_VERSION
    assert meta.embedding == TEST_EMBEDDING


def test_failed_init_leaves_no_database(driver, fresh_slug, monkeypatch):
    monkeypatch.setattr(queries, "INSERT_BRAIN_META", "match $x isa nothing;")
    with pytest.raises(InitFailed) as e:
        create_project_db(driver, TEST_NAMING, fresh_slug, TEST_EMBEDDING)
    assert re.search(r"failed \(\w+\)", str(e.value))
    assert not driver.databases.contains("test_" + fresh_slug)


class _Databases:
    """Delegates to the real databases; contains() can be forced and delete() can be made to fail."""

    def __init__(self, real, *, contains=None, delete_fails=False):
        self._real, self._contains, self._delete_fails = real, contains, delete_fails

    def contains(self, name):
        return (
            self._contains(self._real, name)
            if self._contains
            else self._real.contains(name)
        )

    def get(self, name):
        db = self._real.get(name)
        if self._delete_fails:
            db = types.SimpleNamespace(delete=_boom)
        return db

    def __getattr__(self, attr):
        return getattr(self._real, attr)


def _boom():
    raise RuntimeError("delete refused")


class _Driver:
    def __init__(self, real, **kw):
        self._real, self.databases = real, _Databases(real.databases, **kw)

    def __getattr__(self, attr):
        return getattr(self._real, attr)


def test_concurrent_inits_one_wins_and_nothing_is_deleted(settings, fresh_slug, driver):
    # both callers pass the contains() check before either creates: the worst interleaving
    barrier = threading.Barrier(2, timeout=30)

    def racing_contains(real, name):
        found = real.contains(name)
        barrier.wait()
        return found

    results = []

    def run():
        mine = connect(settings, timeout_ms=60_000)
        try:
            wrapped = _Driver(mine, contains=racing_contains)
            try:
                results.append(
                    create_project_db(wrapped, TEST_NAMING, fresh_slug, TEST_EMBEDDING)
                )
            except Exception as e:  # noqa: BLE001 - the outcome is what is asserted
                results.append(e)
        finally:
            mine.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    names = [r for r in results if isinstance(r, str)]
    errors = [r for r in results if isinstance(r, Exception)]
    assert names == ["test_" + fresh_slug]
    assert len(errors) == 1 and isinstance(errors[0], ProjectExists)
    meta = inspect_project(
        driver, TEST_NAMING, fresh_slug
    )  # the winner's database survives
    assert meta.schema_version == SCHEMA_VERSION
    db = Scratch(driver, "test_" + fresh_slug)
    assert len(db.read("match $m isa brain_meta; select $m;")) == 1


def test_a_failing_init_never_drops_a_database_it_could_not_prove_it_created(
    driver, fresh_slug
):
    # another caller holds the schema lock on a database this call believes it just created
    name = "test_" + fresh_slug
    driver.databases.create(name)
    stale = _Driver(driver, contains=lambda real, n: False)
    with (
        driver.transaction(name, TransactionType.SCHEMA),
        pytest.raises(InitFailed, match=r"not removed.*concurrent init") as e,
    ):
        create_project_db(
            stale, TEST_NAMING, fresh_slug, TEST_EMBEDDING, lock_timeout_ms=500
        )
    assert name in str(e.value)
    assert driver.databases.contains(name)


def test_a_failed_cleanup_is_reported_with_the_database_name(
    driver, fresh_slug, monkeypatch
):
    monkeypatch.setattr(queries, "INSERT_BRAIN_META", "match $x isa nothing;")
    with pytest.raises(InitFailed) as e:
        create_project_db(
            _Driver(driver, delete_fails=True), TEST_NAMING, fresh_slug, TEST_EMBEDDING
        )
    message = str(e.value)
    assert "test_" + fresh_slug in message and "remains" in message
    assert "delete it" in message
    assert driver.databases.contains("test_" + fresh_slug)  # fresh_slug deletes it


# --- schema v1 ---------------------------------------------------------------


@pytest.fixture
def db(driver, project_slug):
    return Scratch(driver, "test_" + project_slug)


def _two_notes(db):
    for i in ("n1", "n2"):
        db.write(INSERT_FACT, [{"i": i, "v": VEC}])


LINK = (
    "match $a isa note, has note_id 'n1'; $b isa note, has note_id 'n2'; "
    f"insert $l isa {{kind}} ({{r1}}: $a, {{r2}}: $b), has recorded_at {T0}, has origin 'user';"
)
REVIEW = (
    "match $a isa note, has note_id 'n1'; insert $r isa review (note: $a), "
    f"has decision 'accepted', has decided_at {T0}, has decided_by 'u';"
)
RETRACTION = (
    "match $a isa note, has note_id 'n1'; insert $r isa retraction (note: $a), "
    f"has retracted_at {T0}, has retracted_by 'u';"
)
SESSION = (
    f"insert $s isa session, has session_id 's1', has recorded_at {T0}; "
    f"$e isa episode, has episode_id 'e1', has transcript 't', has recorded_at {T0}; "
    "$r isa session_episode (session: $s, episode: $e);"
)


def test_all_note_subtypes_share_one_vector_index(db):
    with_refs = INSERT_NOTE.replace(
        "has embedding == $v",
        "has external_ref 'a', has external_ref 'b', has embedding == $v",
    )
    for kind in KINDS:
        db.write(with_refs.format(kind=kind), [{"i": "id_" + kind, "v": VEC}])
    found = db.read(SEARCH.format(thr=threshold_literal(0.5)), [{"q": VEC}])
    assert {r["i"] for r in found} == {"id_" + k for k in KINDS}
    # two external_ref values on each of the four notes
    assert len(db.read("match $n isa note, has external_ref $x; select $n, $x;")) == 8


def test_concept_session_episode_mention_derivation(db):
    _two_notes(db)
    db.write("insert $c isa concept, has concept_name 'x';")
    db.write(SESSION)
    db.write(
        "match $n isa note, has note_id 'n1'; $c isa concept, has concept_name 'x'; "
        "insert $m isa mention (note: $n, concept: $c);"
    )
    for src, key in (("session", "s1"), ("episode", "e1")):
        db.write(
            f"match $s isa {src}, has {src}_id '{key}'; $n isa note, has note_id 'n1'; "
            "insert $d isa derivation (source: $s, note: $n), "
            "has extraction_version 'v1', has model_id 'm';"
        )
    for t in ("mention", "derivation", "session_episode"):
        assert db.read(f"match $x isa {t}; select $x;")


@pytest.mark.parametrize("kind", ["supports", "refines", "contradicts", "related"])
def test_typed_links_use_source_and_target(db, kind):
    _two_notes(db)
    db.write(LINK.format(kind=kind, r1="source", r2="target"))
    assert db.read(f"match $l isa {kind}; select $l;")


def test_supersession_review_retraction(db):
    _two_notes(db)
    db.write(LINK.format(kind="supersession", r1="newer", r2="older"))
    db.write(REVIEW)
    db.write(RETRACTION)
    for t in ("supersession", "review", "retraction"):
        assert db.read(f"match $x isa {t}; select $x;")


def _fails(db, code, query, rows=None):
    with pytest.raises(TypeDBDriverException, match=code):
        db.write(query, rows)


def test_abstract_note_cannot_be_inserted(db):
    _fails(db, "INF11", f"insert $n isa note, has note_id 'x', {NOTE_ATTRS};")


def test_note_id_is_unique_across_subtypes(db):
    db.write(INSERT_NOTE.format(kind="user_preference"), [{"i": "dup", "v": VEC}])
    _fails(db, "CNT9", INSERT_FACT, [{"i": "dup", "v": VEC}])


def test_required_and_enumerated_attributes(db):
    base = "insert $n isa project_fact, has note_id 'x', "
    _fails(
        db,
        "CNT5",
        base
        + f"has content_hash 'h', has valid_from {T0}, has recorded_at {T0}, has origin 'user';",
    )
    _fails(db, "CNT8", base + NOTE_ATTRS.replace("'user'", "'bogus'") + ";")
    _two_notes(db)
    _fails(db, "CNT8", REVIEW.replace("'accepted'", "'maybe'"))


def test_at_most_one_review_and_one_retraction_per_note(db):
    _two_notes(db)
    db.write(REVIEW)
    _fails(db, "CNT5", REVIEW.replace("'accepted'", "'rejected'"))
    db.write(RETRACTION)
    _fails(db, "CNT5", RETRACTION.replace("'u'", "'v'"))


def test_supersession_roles_are_newer_and_older(db):
    _two_notes(db)
    _fails(db, "INF11", LINK.format(kind="supersession", r1="source", r2="target"))


def test_embedding_dimension_is_enforced(db):
    _fails(db, "GVN7", INSERT_FACT, [{"i": "short", "v": [1.0, 0.0]}])


def test_episode_has_transcript_not_content(db):
    # D-03: content is a note attribute; an episode owning it is a schema error (observed: INF11)
    _fails(
        db,
        "INF11",
        "insert $e isa episode, has episode_id 'e1', has content 'x', "
        f"has transcript 't', has recorded_at {T0};",
    )
