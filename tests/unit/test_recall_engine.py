"""Behaviour of the recall engine over in-test stub ports (no TypeDB, no model)."""

import contextlib
import dataclasses
import math
from datetime import UTC, datetime, timedelta

import pytest

from typedb_brain.core.ports import NoteDetails
from typedb_brain.core.recall import (
    CALIBRATED_FLOORS,
    RecallConfig,
    RecallEngine,
    RecallRequest,
)
from typedb_brain.core.secrets import SecretFilter

NOW = datetime(2026, 12, 15, tzinfo=UTC)
_FILTER = SecretFilter(exact_values=lambda: ())
VEC = [0.1, 0.2]

# explicit values, never the tunable defaults (plan 03-13 may change those)
BASE = RecallConfig(
    floor=0.42,
    floor_low=0.35,
    rrf_k=60,
    budget_chars=3000,
    max_notes=8,
    note_overhead=80,
    concept=False,
    expansion=False,
)


def clean(text):
    return _FILTER.clean(text)


def note(
    note_id, content=None, kind="project_fact", age_days=0, last_used=None, links=0
):
    return NoteDetails(
        note_id,
        kind,
        content if content is not None else f"content of {note_id}",
        NOW - timedelta(days=age_days),
        last_used,
        links,
    )


class StubSnapshot:
    def __init__(self, reader):
        self.r = reader
        self.calls = []

    def _log(self, name):
        self.calls.append(name)
        self.r.calls.append(name)

    def vector_candidates(self, vector, floor, limit):
        self._log("vector_candidates")
        return [(i, c) for i, c in self.r.rows if c >= floor][:limit]

    def vector_unfiltered(self, vector, floor, limit):
        self._log("vector_unfiltered")
        return [(i, c) for i, c in self.r.unfiltered if c >= floor][:limit]

    def concepts_in(self, text):
        self._log("concepts_in")
        self.r.concept_text = text
        return list(self.r.concept_names)

    def mention_counts(self, names):
        self._log("mention_counts")
        return {n: self.r.mentions.get(n, 1) for n in names}

    def concept_notes(self, names):
        self._log("concept_notes")
        return {n: list(self.r.concept_to_notes.get(n, [])) for n in names}

    def note_concepts(self, note_ids):
        self._log("note_concepts")
        return {i: list(self.r.note_to_concepts.get(i, [])) for i in note_ids}

    def neighbours(self, note_ids):
        self._log("neighbours")
        return {i: list(self.r.links.get(i, [])) for i in note_ids}

    def details(self, note_ids):
        self._log("details")
        return {i: self.r.notes[i] for i in note_ids if i in self.r.notes}

    def exclusion_reasons(self, note_ids):
        self._log("exclusion_reasons")
        return {i: self.r.reasons[i] for i in note_ids if i in self.r.reasons}


class StubReader:
    def __init__(self, rows, notes, db_name="test_db", **kw):
        self.db_name = db_name
        self.rows = rows
        self.unfiltered = kw.get("unfiltered", rows)
        self.notes = {n.note_id: n for n in notes}
        self.concept_names = kw.get("concept_names", [])
        self.mentions = kw.get("mentions", {})
        self.concept_to_notes = kw.get("concept_to_notes", {})
        self.note_to_concepts = kw.get("note_to_concepts", {})
        self.links = kw.get("links", {})
        self.reasons = kw.get("reasons", {})
        self.snapshots = 0
        self.calls = []
        self.concept_text = None

    @contextlib.contextmanager
    def snapshot(self):
        self.snapshots += 1
        yield StubSnapshot(self)


class StubEmbedder:
    model_id = "stub-model"
    dim = 2
    prefix_fingerprint = "fp"

    def __init__(self, ready=True):
        self._ready = ready
        self.queries = []

    @property
    def ready(self):
        return self._ready

    def load(self):
        return self._ready

    def embed_query(self, query, context=None):
        self.queries.append((query, context))
        return list(VEC)

    def embed_documents(self, texts):
        return [list(VEC) for _ in texts]


def run(reader, config=BASE, query="what", embedder=None, **req):
    embedder = embedder or StubEmbedder()
    engine = RecallEngine(reader, embedder, config)
    return engine.recall(RecallRequest(clean(query), now=NOW, **req))


def ids(result):
    return [n.note_id for n in result.notes]


# --- Task 1: vector leg end to end ---


def test_vector_leg_injects_hits_and_excludes_below_floor():
    reader = StubReader(
        [("a", 0.70), ("b", 0.45), ("c", 0.38)], [note("a"), note("b"), note("c")]
    )
    result = run(reader)
    assert ids(result) == ["a", "b"]
    assert result.empty_reason is None
    assert reader.snapshots == 1
    assert set(result.timings_ms) == {
        "embed",
        "vector",
        "concept",
        "expand",
        "rank",
        "total",
    }


def test_rows_all_below_floor_is_no_seed():
    reader = StubReader([("a", 0.40), ("b", 0.36)], [note("a"), note("b")])
    result = run(reader)
    assert result.notes == ()
    assert result.empty_reason == "no_seed"


def test_embedder_not_ready_never_enters_the_reader():
    reader = StubReader([("a", 0.9)], [note("a")])
    result = run(reader, embedder=StubEmbedder(ready=False))
    assert (result.notes, result.empty_reason) == ((), "embedder_not_ready")
    assert reader.snapshots == 0


def test_whitespace_query_is_empty_and_never_embeds():
    reader = StubReader([("a", 0.9)], [note("a")])
    embedder = StubEmbedder()
    result = run(reader, query=" \n\t ", embedder=embedder)
    assert (result.notes, result.empty_reason) == ((), "empty_query")
    assert embedder.queries == []
    assert reader.snapshots == 0


def test_plain_str_query_is_refused_before_the_embedder():
    embedder = StubEmbedder()
    engine = RecallEngine(StubReader([], []), embedder, BASE)
    with pytest.raises(TypeError):
        engine.recall(RecallRequest("plain str", now=NOW))
    with pytest.raises(TypeError):
        engine.recall(RecallRequest(clean("ok"), context="plain", now=NOW))
    assert embedder.queries == []


def test_naive_now_is_refused():
    with pytest.raises(ValueError):
        RecallRequest(clean("q"), now=datetime(2026, 1, 1))


def test_budget_skips_what_does_not_fit_and_continues():
    notes = [
        note("a", "x" * 1920),  # cost 2000
        note("b", "y" * 1420),  # cost 1500
        note("c", "z" * 820),  # cost 900
    ]
    reader = StubReader([("a", 0.9), ("b", 0.8), ("c", 0.7)], notes)
    result = run(reader)
    assert ids(result) == ["a", "c"]


def test_query_and_context_reach_the_embedder_as_clean_text():
    embedder = StubEmbedder()
    run(StubReader([], []), embedder=embedder, query="q", context=clean("ctx"))
    ((query, context),) = embedder.queries
    assert (str(query), str(context)) == ("q", "ctx")


@pytest.mark.parametrize(
    "change",
    [
        {"floor_low": 0.5},  # above floor
        {"floor": 1.5},
        {"floor": math.nan},
        {"budget_chars": 0},
        {"max_notes": 0},
        {"rrf_k": 0},
        {"factor_min": 1.3},
    ],
)
def test_config_validation(change):
    with pytest.raises(ValueError):
        dataclasses.replace(BASE, **change)


def test_for_model_uses_the_calibrated_floors():
    for model_id, (floor, floor_low) in CALIBRATED_FLOORS.items():
        cfg = RecallConfig.for_model(model_id)
        assert (cfg.floor, cfg.floor_low) == (floor, floor_low)
    unknown = RecallConfig.for_model("no/such-model")
    assert (unknown.floor, unknown.floor_low) == (
        RecallConfig().floor,
        RecallConfig().floor_low,
    )
