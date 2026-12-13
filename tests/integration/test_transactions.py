"""Driver facts F17-F21: shared-driver concurrency, conflict semantics, database management."""

import math
import random
import threading
import time
import uuid

import pytest
from typedb.driver import TransactionType, TypeDBDriverException

from typedb_brain.core.boundary import threshold_literal

pytestmark = pytest.mark.integration

DIM = 8
SCHEMA = (
    "define attribute note_id, value string; "
    "attribute name, value string; "
    "attribute last_used_at, value datetime; "
    f'attribute embedding, value vector({DIM}, "float32") @index(hnsw:cosine); '
    "entity note, owns note_id @key, owns embedding @card(0..1), owns last_used_at @card(0..1); "
    "entity concept, owns name @key;"
)
INSERT_NOTE = (
    f'given $i: string, $v: vector({DIM},"float32"); '
    "insert $n isa note, has note_id == $i, has embedding == $v;"
)
SEARCH = (
    f'given $q: vector({DIM},"float32"); '
    "match let $e,$s in cosine_similarity_search(embedding,$q,{thr}); "
    "$n isa note, has embedding $e; select $n; limit 10;"
)
JOIN_TIMEOUT = 60


def unit_vectors(n, seed=3):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        v = [rng.gauss(0, 1) for _ in range(DIM)]
        norm = math.sqrt(sum(x * x for x in v))
        out.append([x / norm for x in v])
    return out


def run_threads(targets):
    """Run callables in plain threads; return the list of exceptions they raised."""
    errors = []

    def wrap(fn):
        def inner():
            try:
                fn()
            except Exception as e:  # noqa: BLE001 - collected and asserted by the caller
                errors.append(e)

        return inner

    threads = [threading.Thread(target=wrap(t)) for t in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(JOIN_TIMEOUT)
    assert not any(t.is_alive() for t in threads), "a worker thread is still running"
    return errors


def racing_commit(db, barrier, query, rows=None):
    """Open a write tx, run the query, meet the other racer at a barrier, then commit."""
    with db.driver.transaction(db.name, TransactionType.WRITE) as tx:
        tx.query(query, given_rows=rows).resolve()
        barrier.wait()
        time.sleep(0.2)
        tx.commit()


def race(db, queries):
    """Two transactions commit concurrently; returns (committed_count, errors)."""
    barrier = threading.Barrier(len(queries), timeout=10)
    errors = run_threads([lambda q=q: racing_commit(db, barrier, *q) for q in queries])
    return len(queries) - len(errors), errors


def count(db, query):
    return db.read(query)[0]["k"]


def test_readers_and_one_writer_share_one_driver(scratch):
    """F17: one shared Driver is safe for 8 readers plus 1 writer (one tx per operation)."""
    scratch.define(SCHEMA)
    vecs = unit_vectors(500)
    scratch.write(INSERT_NOTE, [{"i": f"n{i}", "v": v} for i, v in enumerate(vecs)])
    query = SEARCH.format(thr=threshold_literal(-1.0))
    extra = unit_vectors(30, seed=4)
    bad_rows = []

    def reader(k):
        for j in range(30):
            rows = scratch.read(query, [{"q": vecs[(k * 30 + j) % 500]}])
            if len(rows) != 10:
                bad_rows.append(len(rows))

    def writer():
        for j, v in enumerate(extra):
            scratch.write(INSERT_NOTE, [{"i": f"w{j}", "v": v}])

    errors = run_threads([lambda k=k: reader(k) for k in range(8)] + [writer])
    assert errors == []
    assert bad_rows == []
    assert count(scratch, "match $n isa note; reduce $k = count;") == 530


def test_concurrent_put_same_concept_conflicts_with_retryable_stc2(scratch):
    """F18: the losing commit fails with STC2; the retried put keeps one concept."""
    scratch.define(SCHEMA)
    put = 'put $c isa concept, has name "same";'
    committed, errors = race(scratch, [(put,), (put,)])
    assert committed == 1
    assert len(errors) == 1 and "STC2" in str(errors[0])
    scratch.write(put)  # the retry of the loser commits
    assert (
        count(scratch, 'match $c isa concept, has name "same"; reduce $k = count;') == 1
    )


def test_duplicate_key_race_then_retry_is_key_violation(scratch):
    """F19: a race on a fresh key gives STC2; once committed, a retry is CNT9 (not retryable)."""
    scratch.define(SCHEMA)
    ins = 'insert $n isa note, has note_id "racekey";'
    committed, errors = race(scratch, [(ins,), (ins,)])
    assert committed == 1
    assert len(errors) == 1 and "STC2" in str(errors[0])
    with pytest.raises(TypeDBDriverException, match="CNT9"):
        scratch.write(ins)
    assert (
        count(scratch, 'match $n isa note, has note_id "racekey"; reduce $k = count;')
        == 1
    )


def test_disjoint_inserts_commit_but_same_attribute_update_conflicts(scratch):
    """F20: disjoint inserts both commit; concurrent updates of one attribute on one note conflict."""
    scratch.define(SCHEMA)
    committed, errors = race(
        scratch,
        [
            ('insert $n isa note, has note_id "d1";',),
            ('insert $n isa note, has note_id "d2";',),
        ],
    )
    assert committed == 2 and errors == []

    scratch.write(
        'insert $n isa note, has note_id "lu", has last_used_at 2026-01-01T00:00:00;'
    )
    upd = 'match $n isa note, has note_id "lu"; update $n has last_used_at {ts};'
    committed, errors = race(
        scratch,
        [
            (upd.format(ts="2026-01-02T00:00:00"),),
            (upd.format(ts="2026-01-03T00:00:00"),),
        ],
    )
    assert committed == 1
    assert len(errors) == 1 and "STC2" in str(errors[0])


def test_database_create_existing_returns_none_and_get_missing_raises(scratch, driver):
    """F21: create on an existing name is a silent no-op; a missing database raises SRV3."""
    assert driver.databases.create(scratch.name) is None
    assert driver.databases.contains(scratch.name)
    missing = "test_" + uuid.uuid4().hex
    assert not driver.databases.contains(missing)
    with pytest.raises(TypeDBDriverException, match="SRV3"):
        driver.databases.get(missing).delete()
