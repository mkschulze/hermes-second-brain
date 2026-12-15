"""Migration runner (STOR-06): populated database keeps its data, replay is a no-op, runners race safely."""

import dataclasses
import threading
import time

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch

from typedb_brain import cli
from typedb_brain.adapters.typedb import migrate as migrate_module
from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import open_project, read_meta
from typedb_brain.adapters.typedb.errors import SchemaMismatch
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.migrate import migrate
from typedb_brain.adapters.typedb.queries import Migration, load_migrations
from typedb_brain.core.boundary import threshold_literal

pytestmark = pytest.mark.integration

# D-15: the migration that proves the runner exists only here, never in the package;
# it sits one above the newest shipped migration, so it follows the code version
TEST_0002 = Migration(
    queries.SCHEMA_VERSION + 1,
    "test_additive",
    "define attribute test_marker, value string; "
    "note owns test_marker @card(0..1); "
    "fun note_total() -> integer: match $n isa note; return count;",
)
T0 = "2026-01-01T00:00:00"
KINDS = ("user_preference", "project_fact", "architectural_rule", "learned_workflow")
INSERT_NOTE = (
    'given $i: string, $v: vector(8,"float32"); '
    "insert $n isa {kind}, has note_id == $i, has content 'c', has content_hash 'h', "
    f"has valid_from {T0}, has recorded_at {T0}, has origin 'user', has embedding == $v;"
)
SUPERSEDE = (
    "given $a: string, $b: string; "
    "match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
    f"insert $s isa supersession (newer: $x, older: $y), has recorded_at {T0}, has origin 'user';"
)
SEARCH = (
    'given $q: vector(8,"float32"); '
    "match let $e,$s in cosine_similarity_search(embedding,$q,{thr}); "
    "$n isa note, has embedding $e, has note_id $i; select $i;"
)
COUNT = "match $x isa {kind}; reduce $k = count;"


def populate(driver, name):
    db = Scratch(driver, name)
    for i in range(20):
        vec = [0.0] * 8
        vec[i % 8] = 1.0
        db.write(
            INSERT_NOTE.format(kind=KINDS[i % 4]),
            [{"i": f"n{i}", "v": vec}],
        )
    for i in range(5):
        db.write(SUPERSEDE, [{"a": f"n{i}", "b": f"n{i + 5}"}])
    return db


def counts(db):
    return {
        kind: db.read(COUNT.format(kind=kind))[0]["k"]
        for kind in (*KINDS, "supersession")
    }


@pytest.fixture
def with_0002(monkeypatch):
    real = load_migrations
    monkeypatch.setattr(
        queries, "load_migrations", lambda directory=None: [*real(directory), TEST_0002]
    )
    return [*real(), TEST_0002]


@pytest.fixture
def populated(driver, project_slug):
    return populate(driver, TEST_NAMING.db_name(project_slug))


def test_migrate_populated_database_keeps_data(driver, populated, with_0002):
    before = counts(populated)
    assert sum(before[k] for k in KINDS) == 20 and before["supersession"] == 5
    assert migrate(driver, populated.name, with_0002) == [TEST_0002.version]
    assert read_meta(driver, populated.name).schema_version == TEST_0002.version
    assert counts(populated) == before
    populated.write(
        INSERT_NOTE.format(kind="project_fact").replace(
            "has embedding == $v;", "has embedding == $v, has test_marker 'm';"
        ),
        [{"i": "extra", "v": [1.0] + [0.0] * 7}],
    )
    assert populated.read("match let $t = note_total(); select $t;") == [{"t": 21}]
    rows = populated.read(
        SEARCH.format(thr=threshold_literal(0.5)), [{"q": [1.0] + [0.0] * 7}]
    )
    assert rows


def test_migrate_replay_is_a_noop(driver, populated, with_0002):
    assert migrate(driver, populated.name, with_0002) == [TEST_0002.version]
    assert migrate(driver, populated.name, with_0002) == []
    assert read_meta(driver, populated.name).schema_version == TEST_0002.version


def test_concurrent_runners_apply_a_migration_exactly_once(
    driver, populated, with_0002
):
    barrier = threading.Barrier(2, timeout=10)
    results, errors = [], []

    def runner():
        try:
            barrier.wait()
            results.append(migrate(driver, populated.name, with_0002))
        except Exception as e:  # noqa: BLE001 - collected and asserted below
            errors.append(e)

    started = time.monotonic()
    threads = [threading.Thread(target=runner) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    print(f"concurrent runners took {time.monotonic() - started:.2f}s")
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert sorted(v for r in results for v in r) == [TEST_0002.version]
    assert read_meta(driver, populated.name).schema_version == TEST_0002.version


def test_stale_version_read_is_rechecked_under_the_lock(
    driver, populated, with_0002, monkeypatch
):
    """A1 deterministically: the runner saw the version before, a rival already applied TEST_0002."""
    assert migrate(driver, populated.name, with_0002) == [TEST_0002.version]
    stale = read_meta(driver, populated.name)
    monkeypatch.setattr(
        migrate_module,
        "read_meta",
        lambda d, n: dataclasses.replace(stale, schema_version=TEST_0002.version - 1),
    )
    assert migrate(driver, populated.name, with_0002) == []
    assert read_meta(driver, populated.name).schema_version == TEST_0002.version


def test_database_newer_than_code_is_refused(driver, populated):
    migrate(driver, populated.name, [*load_migrations(), TEST_0002])
    with pytest.raises(SchemaMismatch, match="newer"):
        migrate(driver, populated.name, load_migrations())
    slug = populated.name.removeprefix("test_")
    with pytest.raises(SchemaMismatch):
        open_project(driver, TEST_NAMING, slug, embedding=TEST_EMBEDDING)


def test_init_leaves_a_fresh_database_at_the_code_version(
    driver, fresh_slug, with_0002
):
    name = create_project_db(driver, TEST_NAMING, fresh_slug, TEST_EMBEDDING)
    assert read_meta(driver, name).schema_version == TEST_0002.version


def _create_at(driver, fresh_slug, monkeypatch, versions):
    real = load_migrations
    with (
        monkeypatch.context() as m
    ):  # only the create step sees a package that ships the first migrations
        m.setattr(
            queries,
            "load_migrations",
            lambda directory=None: real(directory)[:versions],
        )
        return create_project_db(driver, TEST_NAMING, fresh_slug, TEST_EMBEDDING)


def test_v1_database_upgrades_to_v3_keeping_data(driver, fresh_slug, monkeypatch):
    name = _create_at(driver, fresh_slug, monkeypatch, 1)
    assert read_meta(driver, name).schema_version == 1
    db = populate(driver, name)
    before = counts(db)
    assert sum(before[k] for k in KINDS) == 20 and before["supersession"] == 5
    assert migrate(driver, name) == [2, 3]
    assert counts(db) == before
    assert read_meta(driver, name).schema_version == 3
    rows = db.read(
        "match $n isa note, has note_id $i; let $r in is_recallable($n); $r is $n; select $i;"
    )
    # project_fact and learned_workflow are the odd ids; the superseded n6 and n8 were candidates already
    assert {r["i"] for r in rows} == {f"n{i}" for i in range(1, 20, 2)}


def test_v2_database_upgrades_to_v3_keeping_every_count(
    driver, fresh_slug, monkeypatch
):
    name = _create_at(driver, fresh_slug, monkeypatch, 2)
    assert read_meta(driver, name).schema_version == 2
    db = populate(driver, name)
    before = {
        t: db.read(queries.count_query(t))[0]["total"] for t in queries.COUNTED_TYPES
    }
    assert migrate(driver, name) == [3]
    assert read_meta(driver, name).schema_version == 3
    after = {
        t: db.read(queries.count_query(t))[0]["total"] for t in queries.COUNTED_TYPES
    }
    assert after == before
    assert migrate(driver, name) == []


def test_cli_migrate(settings, project_slug, fresh_slug, capsys):
    assert (
        cli.main(["migrate", project_slug], naming=TEST_NAMING, settings=settings) == 0
    )
    assert "nothing to apply" in capsys.readouterr().out
    unknown = "missing_" + fresh_slug[:10]
    assert cli.main(["migrate", unknown], naming=TEST_NAMING, settings=settings) == 1
    assert "does not exist" in capsys.readouterr().err
