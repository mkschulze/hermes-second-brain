"""Backend read facade over a fake snapshot: neighbour policy, error mapping (no TypeDB)."""

import contextlib
from datetime import UTC, datetime

import pytest

from typedb_brain.adapters.typedb.connection import OpenProject
from typedb_brain.adapters.typedb.errors import ReadFailed, WriteFailed
from typedb_brain.backend import Backend, neighbours_of
from typedb_brain.core.extraction_model import BatchState
from typedb_brain.core.identifiers import Decision, ExtractionState
from typedb_brain.core.ports import NoteDetails
from typedb_brain.core.project import EmbeddingConfig

T = datetime(2026, 12, 15, tzinfo=UTC)
CFG = EmbeddingConfig(
    model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)


def det(note_id):
    return NoteDetails(note_id, "project_fact", f"text {note_id}", T, None, 0)


class FakeSnap:
    def __init__(self, rows, reasons=None):
        self.rows, self.reasons, self.asked = rows, reasons or {}, None

    def vector_unfiltered(self, vector, floor, limit):
        self.asked = limit
        return self.rows[:limit]

    def details(self, ids):
        return {i: det(i) for i in ids}

    def exclusion_reasons(self, ids):
        return {i: self.reasons[i] for i in ids if i in self.reasons}


def test_neighbour_policy_keeps_live_candidate_rejected_and_drops_the_rest():
    rows = [("a", 0.9), ("b", 0.8), ("c", 0.7), ("d", 0.6), ("e", 0.5)]
    reasons = {
        "b": ("candidate", None),
        "c": ("rejected", None),
        "d": ("retracted", None),
        "e": ("superseded", "x"),
    }
    out = neighbours_of(FakeSnap(rows, reasons), [1.0], limit=5, floor=0.0)
    assert [(n.note_id, n.status) for n in out] == [
        ("a", "live"),
        ("b", "candidate"),
        ("c", "rejected"),
    ]
    assert [n.score for n in out] == [0.9, 0.8, 0.7]


@pytest.mark.parametrize(
    ("limit", "asked"), [(1, 20), (5, 20), (6, 24), (500, 1000), (5000, 1000)]
)
def test_neighbour_search_overfetches_within_the_cap(limit, asked):
    snap = FakeSnap([("a", 0.9)])
    neighbours_of(snap, [1.0], limit=limit, floor=0.0)
    assert snap.asked == asked


def test_neighbours_return_at_most_limit():
    rows = [(f"n{i}", 1.0 - i / 100) for i in range(30)]
    out = neighbours_of(FakeSnap(rows), [1.0], limit=3, floor=0.0)
    assert [n.note_id for n in out] == ["n0", "n1", "n2"]


class _Reader:
    db_name = "test_x"

    def __init__(self, snap=None, error=None):
        self.snap, self.error = snap, error

    @contextlib.contextmanager
    def snapshot(self):
        if self.error:
            raise self.error
        yield self.snap


def backend(reader):
    b = Backend(object(), OpenProject("test_x", 3, CFG))
    b._reader = reader
    return b


class BoomSnap:
    def __getattr__(self, name):
        def boom(*a, **k):
            raise RuntimeError("SECRET-driver-text [CNT9] key=abc")

        return boom


READS = [
    lambda b: b.covered_keys("s"),
    lambda b: b.existing_ids(["a"]),
    lambda b: b.origins(["a"]),
    lambda b: b.neighbours([1.0], limit=1, floor=0.0),
    lambda b: b.batch_state("xb"),
]


@pytest.mark.parametrize("read", READS)
def test_a_driver_error_is_a_code_only_read_failure(read):
    with pytest.raises(ReadFailed) as exc:
        read(backend(_Reader(BoomSnap())))
    assert "SECRET" not in str(exc.value) and "abc" not in str(exc.value)
    assert exc.value.code == "RuntimeError"


@pytest.mark.parametrize("read", READS)
def test_a_reader_failure_passes_through_unchanged(read):
    with pytest.raises(ReadFailed) as exc:
        read(backend(_Reader(error=ReadFailed("CXN39"))))
    assert exc.value.code == "CXN39"


def test_a_caller_value_error_passes_through():
    class Bad:
        def covered_keys(self, s):
            raise ValueError("key contains NUL")

    with pytest.raises(ValueError, match="NUL"):
        backend(_Reader(Bad())).covered_keys("x")


def test_batch_state_maps_to_the_typed_value():
    class Snap:
        def batch_state(self, k):
            return ("done", 2) if k == "xb" else None

    b = backend(_Reader(Snap()))
    assert b.batch_state("xb") == BatchState(ExtractionState.DONE, 2)
    assert b.batch_state("other") is None


def test_existing_ids_is_a_frozenset():
    class Snap:
        def present(self, ids):
            return {"a"}

    assert backend(_Reader(Snap())).existing_ids(["a", "b"]) == frozenset({"a"})


class _Repo:
    def __init__(self, error):
        self.error = error

    def _boom(self, *a, **k):
        raise self.error

    commit = mark_batch = record_review = retract = _boom


WRITES = [
    lambda b: b.commit(None),
    lambda b: b.mark_batch(
        "k", "s", state=ExtractionState.PENDING, attempts=0, version="v"
    ),
    lambda b: b.record_review("n", Decision.ACCEPTED, decided_by="cli:x"),
    lambda b: b.retract("n", retracted_by="cli:x"),
]


@pytest.mark.parametrize("write", WRITES)
def test_a_driver_error_in_a_write_is_a_code_only_write_failure(write):
    b = backend(None)
    b._repo = _Repo(RuntimeError("SECRET-driver-text [CNT9] key=abc"))
    with pytest.raises(WriteFailed) as exc:
        write(b)
    assert "SECRET" not in str(exc.value) and exc.value.code == "RuntimeError"


@pytest.mark.parametrize("write", WRITES)
@pytest.mark.parametrize(
    "error", [WriteFailed("STC2"), ValueError("v"), TypeError("t")]
)
def test_write_errors_already_code_only_or_caller_input_pass_through(write, error):
    b = backend(None)
    b._repo = _Repo(error)
    with pytest.raises(type(error)) as exc:
        write(b)
    assert exc.value is error
