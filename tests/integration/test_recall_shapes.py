"""Query shape S1 against a numpy brute force (D-09, research Pitfall 1).

The vector leg must return exactly the notes whose cosine reaches the floor and that the policy
mirror recalls. A same-stage variant (is_recallable beside the search) is measured for information.
"""

import datetime as dtm
import json
import time

import numpy as np
import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch
from fake_embedder import FakeEmbedder
from typedb.driver import TransactionType

from integration.test_recall_policy import mirror
from typedb_brain import cli
from typedb_brain.adapters.typedb import recall_read
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.core.identifiers import LinkKind, NoteKind, Origin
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


# --- concept leg, expansion and trace diagnostics (Plan 03-08) ---

QUERY = "wie verlängere ich das elster zertifikat"
WHEN = dtm.datetime(2026, 1, 1, tzinfo=dtm.UTC)


def _embed(text):
    fake = FakeEmbedder(TEST_EMBEDDING)
    fake.load()
    return fake.embed_documents([text])[0]


def _add(repo, secret_filter, note_id, kind, text):
    clean = secret_filter.clean(text)
    repo.add_note(
        note_id,
        NoteKind(kind),
        clean,
        valid_from=WHEN,
        origin=Origin.USER,
        embedding=_embed(clean),
    )


def _recall(slug, settings, capsys, query, *extra):
    code = cli.main(
        ["recall", slug, query, *extra],
        naming=TEST_NAMING,
        settings=settings,
        embedder=FakeEmbedder(TEST_EMBEDDING),
    )
    assert code == 0
    return json.loads(capsys.readouterr().out)


def test_recall_trace_shows_concept_and_expansion_legs(
    repo, secret_filter, project_slug, settings, capsys
):
    _add(repo, secret_filter, "s", "project_fact", QUERY)
    _add(repo, secret_filter, "x", "project_fact", "totally unrelated words alpha")
    _add(repo, secret_filter, "y", "user_preference", "another unrelated beta text")
    repo.add_mention("s", secret_filter.clean("elster"))
    repo.add_link(LinkKind.SUPPORTS, "s", "x", origin=Origin.USER)
    repo.add_link(LinkKind.RELATED, "s", "y", origin=Origin.USER)

    out = _recall(project_slug, settings, capsys, QUERY, "--trace")
    cand = {c["note_id"]: c for c in out["trace"]["candidates"]}
    legs = cand["s"]["legs"]
    assert legs["vector"] is not None
    assert legs["concept"] is not None and "elster" in legs["concept"]["concepts"]
    assert cand["x"]["legs"]["expansion"]["hop"] == 1
    assert cand["x"]["legs"]["expansion"]["via"] == "s"
    assert "y" not in cand and "y" not in {n["note_id"] for n in out["notes"]}
    assert {"s", "x"} <= {n["note_id"] for n in out["notes"]}


# Shape fixture: concepts + a 25-mention hub, link chains, and EXTRA (>= 65) each of superseded,
# rejected and retracted notes, so the negation inside is_recallable runs past typedb#8061's count.
HUB = "hubconcept"
HUB_MENTIONS = 25
EXTRA = 70

INSERT_PLAIN = (
    'given $i: string, $v: vector(8,"float32"); '
    "insert $n isa {kind}, has note_id == $i, has content 'c', has content_hash 'h', "
    f"has valid_from {T0}, has recorded_at {T0}, has origin 'user', has embedding == $v;"
)
LINK = (
    "given $a: string, $b: string; "
    "match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
    f"insert {{kind}} (source: $x, target: $y), has recorded_at {T0}, has origin 'user';"
)
MENTION = (
    "given $i: string, $cn: string; "
    "match $x isa note, has note_id == $i; $c isa concept, has concept_name == $cn; "
    "insert mention (note: $x, concept: $c);"
)
CONCEPT = "given $cn: string; insert $c isa concept, has concept_name == $cn;"
LIVE = [f"p{i}" for i in range(6)]  # recallable project facts
RECALLABLE = (
    set(LIVE)
    | {f"new{i}" for i in range(EXTRA)}
    | {f"hub{i}" for i in range(HUB_MENTIONS)}
)


@pytest.fixture
def shape_db(project_slug, driver):
    db = Scratch(driver, TEST_NAMING.db_name(project_slug))

    def notes(kind, ids):
        # all-positive vectors: every note has cosine > 0 with the all-ones query
        rows = [
            {"i": i, "v": [1.0] + [0.1 * (k % 9 + 1)] * 7} for k, i in enumerate(ids)
        ]
        write_in_batches(db, INSERT_PLAIN.format(kind=kind), rows)

    notes("project_fact", LIVE)
    notes("project_fact", [f"old{i}" for i in range(EXTRA)])  # superseded by new*
    notes("project_fact", [f"new{i}" for i in range(EXTRA)])
    notes("project_fact", [f"rej{i}" for i in range(EXTRA)])  # rejected
    notes("project_fact", [f"ret{i}" for i in range(EXTRA)])  # retracted
    notes("user_preference", ["cand0", "cand1"])  # candidates: no review
    notes("project_fact", [f"hub{i}" for i in range(HUB_MENTIONS)])
    pairs = [{"a": f"new{i}", "b": f"old{i}"} for i in range(EXTRA)]
    write_in_batches(db, SUPERSEDE, pairs)
    write_in_batches(
        db, REVIEW, [{"a": f"rej{i}", "d": "rejected"} for i in range(EXTRA)]
    )
    write_in_batches(db, RETRACT, [{"a": f"ret{i}"} for i in range(EXTRA)])
    links = {
        "supports": [("p0", "p1")],
        "refines": [("p1", "p2")],
        "related": [("p3", "p0"), ("p0", "old0"), ("p0", "rej0"), ("p0", "ret0")],
        "contradicts": [("p0", "cand0")],
    }
    for kind, ends in links.items():
        rows = [{"a": a, "b": b} for a, b in ends]
        write_in_batches(db, LINK.format(kind=kind), rows)
    names = ["umsatzsteuer", "elster", "uv", HUB]
    write_in_batches(db, CONCEPT, [{"cn": c} for c in names])
    mentions = [
        ("p0", "umsatzsteuer"),
        ("p1", "umsatzsteuer"),
        ("cand0", "umsatzsteuer"),
        ("old0", "umsatzsteuer"),
        ("rej0", "umsatzsteuer"),
        ("ret0", "umsatzsteuer"),
        ("p2", "elster"),
        ("p0", "uv"),
        ("p4", "uv"),
    ] + [(f"hub{i}", HUB) for i in range(HUB_MENTIONS)]
    write_in_batches(db, MENTION, [{"i": i, "cn": c} for i, c in mentions])
    return db


def _reader(driver, slug):
    project = open_project(driver, TEST_NAMING, slug, embedding=TEST_EMBEDDING)
    return RecallReader(driver, project)


def _waits():
    yield "after_commit"
    time.sleep(1.5)
    yield "after_1.5s"


def test_recall_shapes_after_stats_wait(shape_db, driver, project_slug):
    reader = _reader(driver, project_slug)
    for wait in _waits():
        with reader.snapshot() as snap:
            got = snap.concepts_in("umsatzsteuer-voranmeldung über elster mit uvicorn")
            assert got == ["elster", "umsatzsteuer", "uv"], wait
            assert snap.concepts_in("nichts davon") == []
            counts = snap.mention_counts(["umsatzsteuer", "elster", "uv", HUB, "nope"])
            assert counts == {
                "umsatzsteuer": 6,
                "elster": 1,
                "uv": 2,
                HUB: HUB_MENTIONS,
                "nope": 0,
            }, wait
            assert snap.concept_notes(["umsatzsteuer", "elster", "uv", "nope"]) == {
                "umsatzsteuer": ["p0", "p1"],
                "elster": ["p2"],
                "uv": ["p0", "p4"],
            }, wait
            assert len(snap.concept_notes([HUB])[HUB]) == HUB_MENTIONS, wait
            assert snap.note_concepts(["p0", "p2", "p5", "ret0"]) == {
                "p0": ["umsatzsteuer", "uv"],
                "p2": ["elster"],
                "ret0": ["umsatzsteuer"],
            }, wait
            # both directions, all four kinds; never self, a supersession partner or a
            # non-recallable neighbour (old0, rej0, ret0, cand0 hang off p0)
            assert snap.neighbours(["p0", "p1", "p2", "new0", "old0", "p5"]) == {
                "p0": ["p1", "p3"],
                "p1": ["p0", "p2"],
                "p2": ["p1"],
                "old0": ["p0"],  # the seed itself need not be recallable
            }, wait
            assert snap.neighbours([]) == {} and snap.concept_notes([]) == {}
            details = snap.details(["p0", "p1", "p5", "new0", "nope"])
            assert set(details) == {"p0", "p1", "p5", "new0"}, wait
            assert details["p0"].kind == "project_fact"
            assert details["p0"].content == "c"
            assert details["p0"].last_used_at is None
            # p1, p3, old0, rej0, ret0, cand0; supersession links count too
            assert details["p0"].link_count == 6
            assert details["p1"].link_count == 2
            assert details["p5"].link_count == 0
            assert details["new0"].link_count == 1  # new0 supersedes old0
            # S1 with is_recallable: exactly the recallable notes, once each
            rows = snap.vector_candidates([1.0] * 8, 0.0, 1000)
            ids = [i for i, _ in rows]
            assert len(ids) == len(set(ids)), wait
            assert set(ids) == RECALLABLE, wait


def test_exclusion_reasons_after_stats_wait(shape_db, driver, project_slug):
    # a retracted note that is also superseded, and an accepted preference (not excluded)
    rows = [{"i": "rs0", "v": [1.0] * 8}]
    shape_db.write(INSERT_PLAIN.format(kind="project_fact"), rows)
    shape_db.write(SUPERSEDE, [{"a": "new1", "b": "rs0"}])
    shape_db.write(RETRACT, [{"a": "rs0"}])
    shape_db.write(REVIEW, [{"a": "cand1", "d": "accepted"}])
    reader = _reader(driver, project_slug)
    want = {
        "ret0": ("retracted", None),
        "rej0": ("rejected", None),
        "old0": ("superseded", "new0"),
        "cand0": ("candidate", None),
        "rs0": ("retracted", None),  # precedence: retracted before superseded
    }
    for wait in _waits():
        with reader.snapshot() as snap:
            got = snap.exclusion_reasons(
                ["ret0", "rej0", "old0", "cand0", "rs0", "cand1", "p0", "nope"]
            )
            assert got == want, wait
            assert snap.exclusion_reasons([]) == {}


def test_trace_explains_a_filtered_candidate(
    repo, secret_filter, project_slug, settings, capsys, monkeypatch
):
    _add(repo, secret_filter, "pref", "user_preference", QUERY)
    calls = []
    original = recall_read._Snapshot.exclusion_reasons
    monkeypatch.setattr(
        recall_read._Snapshot,
        "exclusion_reasons",
        lambda self, ids: calls.append(list(ids)) or original(self, ids),
    )

    plain = _recall(project_slug, settings, capsys, QUERY)
    assert "trace" not in plain and plain["notes"] == []
    assert calls == [], "exclusion_reasons must not run without --trace (D-17)"

    traced = _recall(project_slug, settings, capsys, QUERY, "--trace")
    cand = {c["note_id"]: c for c in traced["trace"]["candidates"]}
    assert cand["pref"]["reason"] == "filtered:candidate"
    assert cand["pref"]["decision"] == "excluded"
    assert calls == [["pref"]]
