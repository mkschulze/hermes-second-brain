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
        {"half_life_project_fact_days": 0},
        {"half_life_learned_workflow_days": -1.0},
        {"stale_after_days": 0},
        {"stale_factor": math.nan},
        {"w_vector": math.nan},
        {"w_concept": math.inf},
        {"vector_limit": 5000},
        {"floor": "0.5"},
    ],
)
def test_config_validation(change):
    with pytest.raises(ValueError):
        dataclasses.replace(BASE, **change)


def test_vector_limit_cap_matches_the_query_layer():
    from typedb_brain.adapters.typedb.queries import MAX_VECTOR_LIMIT
    from typedb_brain.core.recall import VECTOR_LIMIT_CAP

    assert VECTOR_LIMIT_CAP == MAX_VECTOR_LIMIT


def test_for_model_uses_the_calibrated_floors():
    for model_id, (floor, floor_low) in CALIBRATED_FLOORS.items():
        cfg = RecallConfig.for_model(model_id)
        assert (cfg.floor, cfg.floor_low) == (floor, floor_low)
    unknown = RecallConfig.for_model("no/such-model")
    assert (unknown.floor, unknown.floor_low) == (
        RecallConfig().floor,
        RecallConfig().floor_low,
    )


# --- Task 2: concept leg, seed gate, expansion, factors ---

CONCEPT_ONLY = dataclasses.replace(BASE, concept=True)
EXPAND_ONLY = dataclasses.replace(BASE, expansion=True)
FULL = dataclasses.replace(BASE, concept=True, expansion=True)


class SpyReader(StubReader):
    """Records the names every concept_notes call received."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.concept_lookups = []

    @contextlib.contextmanager
    def snapshot(self):
        with super().snapshot() as snap:
            orig = snap.concept_notes
            snap.concept_notes = lambda names: (
                self.concept_lookups.append(list(names)) or orig(names)
            )
            yield snap


def test_concept_names_must_match_at_word_boundaries():
    reader = SpyReader(
        [("a", 0.9)],
        [note("a")],
        concept_names=["uv", "umsatzsteuer"],
        concept_to_notes={"umsatzsteuer": ["a"]},
    )
    run(reader, CONCEPT_ONLY, query="Umsatzsteuer-Voranmeldung mit uvicorn")
    assert reader.concept_text == "umsatzsteuer-voranmeldung mit uvicorn"
    assert reader.concept_lookups == [["umsatzsteuer"]]


def test_hub_concepts_are_ignored_and_exactly_the_cap_is_kept():
    reader = SpyReader(
        [("a", 0.9)],
        [note("a")],
        concept_names=["steuer", "elster"],
        mentions={"steuer": 21, "elster": 20},
        concept_to_notes={"elster": ["a"]},
    )
    run(reader, CONCEPT_ONLY, query="steuer elster")
    assert reader.concept_lookups == [["elster"]]


def test_seed_gate_needs_concept_match_for_the_low_band():
    notes = [note("lo"), note("hi"), note("far")]
    rows = [("hi", 0.60), ("lo", 0.38)]
    # lo is concept matched: seed; far has no cosine row: never a seed
    reader = StubReader(
        rows, notes, concept_names=["tax"], concept_to_notes={"tax": ["lo", "far"]}
    )
    assert set(ids(run(reader, CONCEPT_ONLY, query="tax"))) == {"hi", "lo"}
    # without the concept match lo stays below the floor
    assert ids(run(StubReader(rows, notes), CONCEPT_ONLY, query="tax")) == ["hi"]


def test_two_legs_outrank_one():
    reader = StubReader(
        [("a", 0.80), ("b", 0.70)],
        [note("a"), note("b")],
        concept_names=["tax"],
        concept_to_notes={"tax": ["b"]},
    )
    assert ids(run(reader, CONCEPT_ONLY, query="tax")) == ["b", "a"]


def test_expansion_decays_per_hop_and_best_path_wins():
    notes = [note(i) for i in ("s1", "s2", "n1", "n2")]
    reader = StubReader(
        [("s1", 0.9), ("s2", 0.5)],
        notes,
        links={"s1": ["n1"], "s2": ["n1"], "n1": ["n2", "s1"]},
    )
    result = run(reader, EXPAND_ONLY)
    scores = {n.note_id: n.score for n in result.notes}
    assert scores["s1"] == pytest.approx(1 / 61)  # fresh notes: every factor is 1.0
    assert scores["n1"] == pytest.approx(0.6 / 61)  # via s1, the larger share
    assert scores["n2"] == pytest.approx(0.36 / 61)
    assert ids(result) == ["s1", "s2", "n1", "n2"]


def test_shared_concept_adds_notes_at_hop_one_unless_hub():
    reader = StubReader(
        [("s1", 0.9)],
        [note(i) for i in ("s1", "x", "y")],
        note_to_concepts={"s1": ["small", "huge"]},
        mentions={"small": 20, "huge": 21},
        concept_to_notes={"small": ["s1", "x"], "huge": ["y"]},
    )
    result = run(reader, EXPAND_ONLY)
    assert ids(result) == ["s1", "x"]
    assert result.notes[1].score == pytest.approx(0.6 / 61)


def test_expansion_off_makes_no_neighbour_call():
    reader = StubReader([("s1", 0.9)], [note("s1")], links={"s1": ["n1"]})
    run(reader, BASE)
    assert "neighbours" not in reader.calls
    assert "note_concepts" not in reader.calls


def test_neighbours_alone_never_make_a_result():
    reader = StubReader(
        [("a", 0.40), ("b", 0.38)], [note(i) for i in "abn"], links={"a": ["n"]}
    )
    result = run(reader, FULL)
    assert (result.notes, result.empty_reason) == ((), "no_seed")
    assert "neighbours" not in reader.calls


def test_factors_reorder_seeds():
    # a_fact ranks first by cosine; at 400 days its recency (~0.61) drops it below the preference
    reader = StubReader(
        [("a_fact", 0.80), ("b_pref", 0.79)],
        [
            note("a_fact", kind="project_fact", age_days=400),
            note("b_pref", kind="user_preference", age_days=400),
        ],
    )
    assert ids(run(reader)) == ["b_pref", "a_fact"]


# --- Task 3: trace, de-duplication, determinism, no state ---


def test_already_injected_is_excluded_before_the_budget():
    reader = StubReader([("a", 0.9), ("b", 0.8)], [note("a"), note("b")])
    result = run(reader, already_injected=frozenset({"a"}), trace=True)
    assert ids(result) == ["b"]
    by_id = {c.note_id: c for c in result.trace.candidates}
    assert (by_id["a"].decision, by_id["a"].reason) == ("excluded", "already_injected")


def test_equal_normalised_content_is_a_duplicate_of_the_higher_ranked_note():
    reader = StubReader(
        [("a", 0.9), ("b", 0.8)], [note("a", "Same  text"), note("b", "same text")]
    )
    result = run(reader, trace=True)
    assert ids(result) == ["a"]
    assert result.trace.candidates[1].reason == "duplicate"


TRACE_KEYS = {
    "trace_version",
    "query",
    "db",
    "embedder",
    "config",
    "timings_ms",
    "empty_reason",
    "candidates",
    "hub_concepts",
}
CANDIDATE_KEYS = {
    "note_id",
    "category",
    "legs",
    "rrf",
    "factors",
    "final",
    "decision",
    "reason",
    "by",
    "chars",
}


def test_trace_json_has_the_documented_shape_and_order():
    reader = StubReader(
        [("a", 0.70), ("b", 0.45), ("c", 0.38)],
        [note("a"), note("b")],
        unfiltered=[("a", 0.70), ("s", 0.60), ("r", 0.60), ("b", 0.45), ("k", 0.40)],
        reasons={
            "s": ("superseded", "a"),
            "r": ("rejected", None),
            "k": ("candidate", None),
        },
    )
    doc = run(reader, trace=True).trace.to_json()
    assert set(doc) == TRACE_KEYS
    assert doc["trace_version"] == 1
    assert doc["db"] == "test_db"
    assert doc["embedder"] == {"model_id": "stub-model", "dim": 2, "prefix_fp": "fp"}
    assert set(doc["timings_ms"]) == {
        "embed",
        "vector",
        "concept",
        "expand",
        "rank",
        "total",
    }
    assert all(set(c) == CANDIDATE_KEYS for c in doc["candidates"])
    # ranked, then below floor, then policy-filtered by cosine descending then id
    assert [
        (c["note_id"], c["decision"], c["reason"], c["by"]) for c in doc["candidates"]
    ] == [
        ("a", "injected", None, None),
        ("b", "injected", None, None),
        ("c", "excluded", "below_floor", None),
        ("r", "excluded", "filtered:rejected", None),
        ("s", "excluded", "filtered:superseded", "a"),
        ("k", "excluded", "filtered:candidate", None),
    ]
    first = doc["candidates"][0]
    assert set(first["legs"]) == {"vector", "concept", "expansion"}
    assert first["legs"]["vector"] == {"rank": 1, "cosine": 0.7}
    assert set(first["factors"]) == {"recency", "staleness", "links", "hop"}


def test_trace_rounds_only_in_json():
    reader = StubReader([("a", 0.7123456)], [note("a")])
    trace = run(reader, trace=True).trace
    assert trace.candidates[0].legs["vector"]["cosine"] == 0.7123456
    assert trace.to_json()["candidates"][0]["legs"]["vector"]["cosine"] == 0.7123
    assert trace.to_json()["candidates"][0]["rrf"] == round(1 / 61, 4)


def test_diagnostics_run_only_when_tracing():
    reader = StubReader([("a", 0.9)], [note("a")], unfiltered=[("a", 0.9), ("s", 0.8)])
    result = run(reader)
    assert result.trace is None
    assert "vector_unfiltered" not in reader.calls
    assert "exclusion_reasons" not in reader.calls
    run(reader, trace=True)
    assert "vector_unfiltered" in reader.calls


@pytest.mark.parametrize(
    ("query", "reader", "reason"),
    [
        (" ", StubReader([], []), "empty_query"),
        ("q", StubReader([("a", 0.40)], [note("a")]), "no_seed"),
    ],
)
def test_empty_results_still_carry_a_trace(query, reader, reason):
    result = run(reader, query=query, trace=True)
    doc = result.trace.to_json()
    assert result.empty_reason == reason == doc["empty_reason"]
    assert set(doc) == TRACE_KEYS
    assert doc["query"] == query
    assert [c["note_id"] for c in doc["candidates"]] == (
        ["a"] if reason == "no_seed" else []
    )


def test_hub_concepts_are_listed_in_the_trace():
    reader = StubReader(
        [("a", 0.9)],
        [note("a")],
        concept_names=["steuer"],
        mentions={"steuer": 21},
    )
    doc = run(reader, CONCEPT_ONLY, query="steuer", trace=True).trace.to_json()
    assert doc["hub_concepts"] == ["steuer"]


def test_budget_exclusions_are_traced_with_their_reason():
    notes = [note("a", "x" * 2920), note("b", "y" * 100)]
    reader = StubReader([("a", 0.9), ("b", 0.8)], notes)
    trace = run(reader, dataclasses.replace(BASE, budget_chars=3000), trace=True).trace
    assert [(c.note_id, c.reason) for c in trace.candidates] == [
        ("a", None),
        ("b", "budget"),
    ]


def test_equal_scores_are_ordered_by_id_and_repeat_exactly():
    # two neighbours of one seed score exactly the same and have no cosine: the id decides
    reader = StubReader(
        [("s", 0.9)],
        [note(i) for i in ("s", "m", "z")],
        links={"s": ["z", "m"]},
    )
    first = ids(run(reader, EXPAND_ONLY))
    assert first == ["s", "m", "z"]
    assert ids(run(reader, EXPAND_ONLY)) == first


def test_two_engines_share_no_state():
    r1 = StubReader([("a", 0.9)], [note("a")], db_name="db1")
    r2 = StubReader([("z", 0.9)], [note("z")], db_name="db2")
    e1, e2 = (
        RecallEngine(r1, StubEmbedder(), BASE),
        RecallEngine(r2, StubEmbedder(), BASE),
    )
    request = RecallRequest(clean("q"), now=NOW)
    for _ in range(2):
        assert [n.note_id for n in e1.recall(request).notes] == ["a"]
        assert [n.note_id for n in e2.recall(request).notes] == ["z"]


def test_engine_and_modules_hold_no_mutable_state():
    from typedb_brain.core import budget, rank, recall, trace

    offenders = [
        f"{m.__name__}.{k}"
        for m in (recall, rank, budget, trace)
        for k, v in vars(m).items()
        if not k.startswith("__") and isinstance(v, (dict, list, set))
    ]
    offenders += [
        f"RecallEngine.{k}"
        for k, v in vars(RecallEngine).items()
        if not k.startswith("__") and isinstance(v, (dict, list, set))
    ]
    assert offenders == []
    assert not hasattr(
        RecallEngine(StubReader([], []), StubEmbedder(), BASE), "__dict__"
    )


# --- Phase 4: per-note status shown to the model (R-3) ---


def test_status_is_current_for_fresh_and_never_used_notes():
    fresh = note("a", last_used=NOW - timedelta(days=1))
    never = note("b")
    result = run(StubReader([("a", 0.9), ("b", 0.8)], [fresh, never]))
    assert [n.status for n in result.notes] == ["current", "current"]


def test_status_is_stale_after_stale_after_days_without_use():
    old = note("a", last_used=NOW - timedelta(days=BASE.stale_after_days + 1))
    result = run(StubReader([("a", 0.9)], [old]))
    assert [n.status for n in result.notes] == ["stale"]


# --- Phase 5: assistant-only workflows are marked unverified (D-22, R-8) ---


def workflow(note_id, roles, kind="learned_workflow", last_used=None):
    return dataclasses.replace(
        note(note_id, kind=kind, last_used=last_used), evidence_roles=frozenset(roles)
    )


@pytest.mark.parametrize(
    ("kind", "roles", "status"),
    [
        ("learned_workflow", {"assistant"}, "current unverified"),
        ("learned_workflow", {"assistant", "tool"}, "current unverified"),
        ("learned_workflow", {"assistant", "user"}, "current"),
        ("learned_workflow", set(), "current"),
        ("project_fact", {"assistant"}, "current"),
    ],
)
def test_unverified_status_only_for_workflows_without_user_evidence(
    kind, roles, status
):
    result = run(StubReader([("a", 0.9)], [workflow("a", roles, kind)]))
    assert [n.status for n in result.notes] == [status]


def test_a_stale_unverified_workflow_says_both():
    old = NOW - timedelta(days=BASE.stale_after_days + 1)
    result = run(
        StubReader([("a", 0.9)], [workflow("a", {"assistant"}, last_used=old)])
    )
    assert [n.status for n in result.notes] == ["stale unverified"]
