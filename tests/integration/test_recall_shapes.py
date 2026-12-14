"""Query shape S1 against a numpy brute force (D-09, research Pitfall 1).

The vector leg must return exactly the notes whose cosine reaches the floor and that the policy
mirror recalls. A same-stage variant (is_recallable beside the search) is measured for information.
"""

import time

import numpy as np
import pytest
from conftest import TEST_NAMING, Scratch
from typedb.driver import TransactionType

from integration.test_recall_policy import mirror
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.core.project import EmbeddingConfig

pytestmark = pytest.mark.integration

CONFIG = EmbeddingConfig("test/parity-768", 768, "", "")
DIM, NOTES, CLUSTERS, QUERIES, BATCH = 768, 4000, 40, 40, 500
KINDS = ("project_fact", "learned_workflow", "user_preference", "architectural_rule")
FLOORS = (0.3, 0.4, 0.5)
T0 = "2026-01-01T00:00:00"
INSERT_NOTE = (
    'given $i: string, $v: vector(768,"float32"); '
    "insert $n isa {kind}, has note_id == $i, has content 'c', has content_hash 'h', "
    f"has valid_from {T0}, has recorded_at {T0}, has origin 'user', has embedding == $v;"
)
SUPERSEDE = (
    "given $a: string, $b: string; "
    "match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
    f"insert $s isa supersession (newer: $x, older: $y), has recorded_at {T0}, has origin 'user';"
)
REVIEW = (
    "given $a: string, $d: string; match $x isa note, has note_id == $a; "
    f"insert review (note: $x), has decision == $d, has decided_at {T0}, has decided_by 'u';"
)
RETRACT = (
    "given $a: string; match $x isa note, has note_id == $a; "
    f"insert retraction (note: $x), has retracted_at {T0}, has retracted_by 'u';"
)
# The planner flips to the lossy ANN path when the policy sits beside the search (Pitfall 1).
SAME_STAGE = (
    'given $q: vector(768, "float32"); '
    "match let $e, $s in cosine_similarity_search(embedding, $q, {floor}); "
    "$n isa note, has embedding $e, has note_id $i; let $ok in is_recallable($n); "
    "select $i, $s; sort $s desc; limit 1000;"
)


def write_in_batches(db, query, rows):
    for start in range(0, len(rows), BATCH):
        db.write(query, rows[start : start + BATCH])


def fixture_vectors():
    rng = np.random.default_rng(20261214)
    centres = rng.normal(size=(CLUSTERS, DIM))
    centres /= np.linalg.norm(centres, axis=1, keepdims=True)
    sigma = rng.uniform(0.02, 0.08, size=(NOTES, 1))
    notes = centres[np.arange(NOTES) % CLUSTERS] + sigma * rng.normal(size=(NOTES, DIM))
    notes = (notes / np.linalg.norm(notes, axis=1, keepdims=True)).astype(np.float32)
    queries = centres[np.arange(QUERIES) % CLUSTERS] + 0.03 * rng.normal(
        size=(QUERIES, DIM)
    )
    queries = (queries / np.linalg.norm(queries, axis=1, keepdims=True)).astype(
        np.float32
    )
    return notes, queries


def policy_spec():
    """kinds, reviews, retracted, supersessions of the fixture: mixed, with chains of rejected and unreviewed newer notes."""
    kinds = {f"n{i}": KINDS[i % 4] for i in range(NOTES)}
    reviews, retracted, supersessions = {}, set(), []
    for i in range(NOTES):
        note = f"n{i}"
        if kinds[note] in ("user_preference", "architectural_rule"):
            if (i // 4) % 2 == 0:
                reviews[note] = "accepted"
            elif (i // 4) % 11 == 1:
                reviews[note] = "rejected"
        elif i % 37 == 0:
            reviews[note] = "rejected"
        if i % 53 == 0:
            retracted.add(note)
        if i % 20 == 7:  # about 5 percent are superseded by the next project_fact
            supersessions.append((f"n{i + 1}", note))
    return kinds, reviews, retracted, supersessions


@pytest.fixture
def parity_db(driver, fresh_slug):
    create_project_db(driver, TEST_NAMING, fresh_slug, CONFIG)
    db = Scratch(driver, TEST_NAMING.db_name(fresh_slug))
    notes, queries = fixture_vectors()
    spec = policy_spec()
    for kind in KINDS:
        rows = [
            {"i": f"n{i}", "v": notes[i].tolist()}
            for i in range(NOTES)
            if KINDS[i % 4] == kind
        ]
        write_in_batches(db, INSERT_NOTE.format(kind=kind), rows)
    write_in_batches(db, SUPERSEDE, [{"a": a, "b": b} for a, b in spec[3]])
    write_in_batches(db, REVIEW, [{"a": n, "d": d} for n, d in spec[1].items()])
    write_in_batches(db, RETRACT, [{"a": n} for n in sorted(spec[2])])
    project = open_project(driver, TEST_NAMING, fresh_slug, embedding=CONFIG)
    return db, RecallReader(driver, project), notes, queries, spec


def test_s1_matches_numpy_brute_force(parity_db):
    db, reader, notes, queries, spec = parity_db
    recallable = mirror(*spec)
    assert 0 < len(recallable) < NOTES
    note_ids = np.array([f"n{i}" for i in range(NOTES)])
    problems, latencies, same_stage_missed, sizes = [], [], 0, []
    for floor in FLOORS:
        with reader.snapshot() as snap:
            for qi, q in enumerate(queries):
                cos = notes.astype(np.float64) @ q.astype(np.float64)
                boundary = set(note_ids[np.abs(cos - floor) < 1e-5])
                above = set(note_ids[cos >= floor])
                want = (above & recallable) - boundary
                assert len(above) < 1000, (
                    "fixture must keep every expected set below the limit"
                )
                start = time.perf_counter()
                rows = snap.vector_candidates(q.tolist(), floor, 1000)
                sizes.append(len(want))
                latencies.append((time.perf_counter() - start) * 1000)
                got = {i for i, _ in rows} - boundary
                assert len(rows) == len({i for i, _ in rows}), "duplicate rows"
                if got != want:
                    problems.append(
                        f"floor {floor} query {qi}: missing {sorted(want - got)[:8]} "
                        f"({len(want - got)}), extra {sorted(got - want)[:8]} ({len(got - want)})"
                    )
                if qi % 8 == 0:  # information only: the lossy same-stage shape
                    with db.driver.transaction(db.name, TransactionType.READ) as tx:
                        answer = tx.query(
                            SAME_STAGE.format(floor=repr(floor)),
                            given_rows=[{"q": q.tolist()}],
                        ).resolve()
                        lossy = {
                            r.get("i").as_attribute().get_value()
                            for r in answer.as_concept_rows()
                        }
                    same_stage_missed += len(want - lossy)
    print(
        f"expected rows per query {min(sizes)}..{max(sizes)} (median {int(np.median(sizes))}); "
        f"S1 latency at {NOTES} notes: median {np.median(latencies):.1f} ms, "
        f"p95 {np.percentile(latencies, 95):.1f} ms over {len(latencies)} queries; "
        f"same-stage variant missed {same_stage_missed} expected rows (sampled)"
    )
    assert problems == [], "\n".join(problems[:10])
