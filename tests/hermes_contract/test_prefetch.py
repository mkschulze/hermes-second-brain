"""prefetch through Hermes' real MemoryManager, with a fake Backend and embedder (RECL-01, PLUG-03, D-04..D-10)."""

import threading
import time
from pathlib import Path

import pytest
from secret_corpus import ANT

from typedb_brain.adapters.embedder import EmbedderNotReady
from typedb_brain.adapters.typedb.errors import (
    EmbeddingMismatch,
    ProjectMissing,
    ReadFailed,
    SchemaMismatch,
)

from .fakes import (
    EMBEDDING,
    N1,
    N2,
    SLUG,
    UNSET,
    join_warmup,
    make_note,
)

pytestmark = pytest.mark.hermes


def test_prefetch_returns_the_rendered_block_and_sets_status(make):
    from typedb_brain.core.render import render_recall

    h = make()
    out = h.manager.prefetch_all("deploy the brain", session_id="s1")
    assert render_recall((N1, N2)) in out
    status = h.provider.recall_status()
    assert (status.provider_label, status.count) == ("typedb_brain", 2)
    assert len(out) <= 3000


def test_second_prefetch_in_a_session_does_not_reinject(make):
    h = make()
    h.manager.prefetch_all("deploy the brain", session_id="s1")
    out = h.manager.prefetch_all("deploy the brain again", session_id="s1")
    assert out == ""
    assert h.fake.requests[-1].already_injected == {"n1", "n2"}
    assert h.provider.recall_status() is None


def test_another_session_injects_again_and_a_switch_starts_empty(make):
    h = make()
    h.manager.prefetch_all("deploy the brain", session_id="s1")
    assert h.manager.prefetch_all("deploy the brain", session_id="s2") != ""
    h.provider.on_session_switch("s3", parent_session_id="s2", reset=True)
    assert h.provider._injected.get("s3", set()) == set()
    assert (
        h.manager.prefetch_all("deploy the brain", session_id="") != ""
    )  # the rebound id s3
    assert h.fake.requests[-1].already_injected == frozenset()


def test_at_most_64_sessions_are_tracked_oldest_first(make):
    h = make()
    for i in range(65):
        h.provider.prefetch("deploy the brain", session_id=f"x{i}")
    assert len(h.provider._injected) == 64
    assert "x0" not in h.provider._injected and "x1" in h.provider._injected


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
def test_blank_query_starts_nothing(make, query):
    h = make()
    before = set(threading.enumerate())
    assert h.provider.prefetch(query, session_id="s1") == ""
    assert h.fake.calls == 0 and not set(threading.enumerate()) - before


def test_system_prompt_block_is_the_abc_default(hermes_src):
    from agent.memory_provider import MemoryProvider

    from typedb_brain.hermes_plugin import TypeDBBrainProvider

    assert TypeDBBrainProvider.system_prompt_block is MemoryProvider.system_prompt_block
    assert TypeDBBrainProvider().system_prompt_block() == ""


def test_the_query_is_cleaned_before_the_backend_sees_it(make):
    h = make()
    h.provider.prefetch(f"my key is {ANT} please recall", session_id="s1")
    seen = h.fake.requests[-1].query
    assert ANT not in seen and type(seen).__name__ == "CleanText"


def test_a_refused_query_returns_nothing(make, monkeypatch):
    h = make()
    from typedb_brain.core import secrets

    monkeypatch.setattr(
        secrets, "redact", lambda *a, **k: (_ for _ in ()).throw(RuntimeError)
    )
    assert h.provider.prefetch("anything", session_id="s1") == ""
    assert h.fake.calls == 0


@pytest.mark.parametrize("ctx", ["primary", "cron"])
def test_primary_and_cron_start_one_warmup(make, ctx):
    h = make(ctx=ctx)
    assert h.factory.threads == ["typedb-brain-warmup"]
    assert len(h.embedder_calls) == 1


@pytest.mark.parametrize("ctx", ["subagent", "flush", "weird", None, UNSET])
def test_other_contexts_start_no_warmup(make, ctx):
    h = make(ctx=ctx, manager=False)
    assert h.factory.opens == 0 and h.embedder_calls == []


def test_initialize_does_no_io_on_the_calling_thread(make):
    h = make()
    assert h.factory.threads and "typedb-brain-warmup" in set(h.factory.threads)
    assert threading.current_thread().name not in h.factory.threads


def test_model_dir_comes_from_the_secret_else_the_default(make, monkeypatch, tmp_path):
    h = make()
    assert h.embedder_calls[0][1] == Path.home() / ".local/share/typedb_brain/models"
    monkeypatch.setenv("TYPEDB_BRAIN_MODEL_DIR", str(tmp_path / "models"))
    h2 = make()
    assert h2.embedder_calls[0][1] == tmp_path / "models"
    assert h2.embedder_calls[0][0] == EMBEDDING


# -- fail open (Task 2) ---------------------------------------------------------------------

DEADLINE = 0.6
FAST = 0.3  # "not blocked": half the deadline, so a call that waited for it fails; far above scheduling noise
STALL_MAX = DEADLINE + 1.0  # "bounded": the deadline plus generous slack
QUERY = "deploy the QUERYMARK brain"


def timed(fn, *a, **k):
    start = time.monotonic()
    out = fn(*a, **k)
    return out, time.monotonic() - start


def wait_for(cond, what, limit=3.0):
    end = time.monotonic() + limit
    while not cond():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.01)


def test_hung_recall_is_abandoned_without_a_pile_up(make):
    h = make(deadline_s=DEADLINE, cooloff_s=30.0)
    h.fake.hang = threading.Event()
    out, took = timed(h.manager.prefetch_all, QUERY, session_id="s1")
    assert out == "" and took < STALL_MAX
    for _ in range(3):
        out, took = timed(h.manager.prefetch_all, QUERY, session_id="s1")
        assert out == "" and took < FAST
    assert h.fake.calls == 1
    assert h.provider._breaker.is_open


def test_one_probe_after_the_cooloff_closes_the_breaker(make):
    h = make(deadline_s=DEADLINE, cooloff_s=0.2)
    h.fake.hang = threading.Event()
    h.manager.prefetch_all(QUERY, session_id="s1")
    h.fake.hang.set()
    wait_for(lambda: not h.provider._inflight.locked(), "the abandoned recall")
    h.advance(0.25)  # the cool-off window ends
    assert h.manager.prefetch_all(QUERY, session_id="s1") != ""
    assert not h.provider._breaker.is_open


def test_bounded_stall_one_per_cooloff_window(make):
    h = make(deadline_s=DEADLINE, cooloff_s=30.0)
    h.fake.hang_s = DEADLINE + 0.1
    out, took = timed(h.provider.prefetch, QUERY, session_id="s1")
    assert out == "" and took < STALL_MAX
    for _ in range(5):
        out, took = timed(h.provider.prefetch, QUERY, session_id="s1")
        assert out == "" and took < FAST
    assert h.fake.calls == 1
    wait_for(lambda: not h.provider._inflight.locked(), "the abandoned recall")
    h.advance(31)  # the window ends; hang_s is still set
    out, took = timed(h.provider.prefetch, QUERY, session_id="s1")
    assert out == "" and took < STALL_MAX
    for _ in range(3):
        assert timed(h.provider.prefetch, QUERY, session_id="s1")[1] < FAST
    assert h.fake.calls == 2
    wait_for(lambda: not h.provider._inflight.locked(), "the abandoned recall")


def test_an_abandoned_recall_that_fails_late_drops_its_backend(make):
    h = make(deadline_s=DEADLINE, cooloff_s=0.5)
    h.fake.hang_s = DEADLINE + 0.1
    h.provider.prefetch(QUERY, session_id="s1")
    wait_for(lambda: h.fake.closed >= 1, "the late failure to close the Backend")
    opens = h.factory.opens
    h.advance(0.55)
    h.provider.prefetch(QUERY, session_id="s1")
    assert h.factory.opens == opens + 1
    wait_for(lambda: not h.provider._inflight.locked(), "the abandoned recall")


def test_a_stopped_server_never_stalls(make):
    h = make(deadline_s=DEADLINE)
    h.fake.exc = ReadFailed("CONN")
    for _ in range(5):
        out, took = timed(h.manager.prefetch_all, QUERY, session_id="s1")
        assert out == "" and took < FAST


@pytest.mark.parametrize(
    "exc",
    [
        EmbedderNotReady("MSGMARK"),
        ValueError("MSGMARK"),
        ReadFailed("CODE1"),
        ProjectMissing("MSGMARK"),
        SchemaMismatch("MSGMARK"),
        EmbeddingMismatch("MSGMARK"),
        RuntimeError("MSGMARK"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_every_recall_failure_is_absorbed(make, caplog, exc):
    caplog.set_level("DEBUG")
    h = make(cooloff_s=30.0)
    h.fake.exc = exc
    assert h.manager.prefetch_all(QUERY, session_id="s1") == ""
    assert h.provider.recall_status() is None
    # the Backend is discarded, except for the caller's own bad input (ValueError)
    assert (h.fake.closed >= 1) is not isinstance(exc, ValueError)
    assert "QUERYMARK" not in caplog.text and "MSGMARK" not in caplog.text
    config_error = isinstance(exc, (ProjectMissing, SchemaMismatch, EmbeddingMismatch))
    assert h.provider._breaker.is_open is config_error
    if config_error:  # one retry per window: nothing more is attempted now
        assert h.manager.prefetch_all(QUERY, session_id="s1") == ""
        assert h.fake.calls == 1
    else:
        opens = h.factory.opens
        assert h.manager.prefetch_all(QUERY, session_id="s1") == ""
        # reconnected on the next attempt, unless the connection was never dropped
        assert h.factory.opens == opens + (0 if isinstance(exc, ValueError) else 1)
        assert h.provider._breaker.is_open


def test_one_down_notice_per_outage(make):
    h = make(deadline_s=DEADLINE, cooloff_s=0.2)
    h.fake.exc = ReadFailed("CONN")
    for _ in range(3):
        h.provider.prefetch(QUERY, session_id="s1")
    assert [n.key for n in h.notices] == ["typedb_brain.down"]
    assert h.notices[0].level == "warn"
    h.fake.exc = None
    h.advance(0.25)
    assert h.provider.prefetch(QUERY, session_id="s1") != ""
    assert len(h.notices) == 1  # recovery posts nothing
    h.fake.exc = ReadFailed("CONN")
    h.provider.prefetch(QUERY, session_id="s2")
    assert [n.key for n in h.notices] == ["typedb_brain.down"] * 2


def test_notice_texts_hold_no_query_address_or_password(make):
    h = make(deadline_s=DEADLINE)
    h.fake.exc = RuntimeError("MSGMARK 127.0.0.1:1760 s3cret-test-pass")
    h.provider.prefetch(QUERY, session_id="s1")
    assert h.notices
    for n in h.notices:
        for secret in ("QUERYMARK", "MSGMARK", "127.0.0.1", "s3cret-test-pass"):
            assert secret not in n.text


def test_missing_notice_callback_is_harmless(make):
    h = make(notices=False)
    h.fake.exc = ReadFailed("CONN")
    assert h.provider.prefetch(QUERY, session_id="s1") == ""


def test_project_missing_notice_names_brain_init(make):
    h = make()
    h.fake.exc = ProjectMissing("x")
    h.provider.prefetch(QUERY, session_id="s1")
    [n] = h.notices
    assert n.key == "typedb_brain.project" and f"brain init {SLUG}" in n.text
    assert "s3cret-test-pass" not in n.text and "127.0.0.1" not in n.text


def test_mismatch_notice_names_brain_migrate(make):
    h = make()
    h.fake.exc = EmbeddingMismatch("x")
    h.provider.prefetch(QUERY, session_id="s1")
    [n] = h.notices
    assert n.key == "typedb_brain.project" and f"brain migrate {SLUG}" in n.text


def test_an_absent_database_is_retried_once_per_cooloff_and_never_created(make):
    h = make(initialize=False, manager=False, cooloff_s=0.5)
    h.factory.open_exc = ProjectMissing("x")
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()
    [n] = h.notices
    assert n.key == "typedb_brain.project" and f"brain init {SLUG}" in n.text
    assert h.provider.prefetch(QUERY, session_id="s1") == ""
    assert (
        h.fake.calls == 0 and h.factory.opens == 1
    )  # inside the window: no second attempt
    h.advance(0.55)
    assert h.provider.prefetch(QUERY, session_id="s1") == ""
    join_warmup()
    assert h.factory.opens == 2 and len(h.notices) == 1
    h.factory.open_exc = None  # the database now exists
    h.advance(0.55)
    h.provider.prefetch(QUERY, session_id="s1")
    join_warmup()
    assert h.provider.prefetch(QUERY, session_id="s1") != ""
    assert not hasattr(h.fake, "create") and not hasattr(h.factory, "create")


def test_prefetch_is_empty_until_the_embedder_is_ready_then_recovers(make):
    h = make(available=False, cooloff_s=0.3)
    assert len(h.embedder_calls) == 1  # the initialize warm-up found no cached model
    # ... and opened the breaker: no warm-up thread per prompt inside the cool-off window (WR-05)
    for _ in range(3):
        out, took = timed(h.manager.prefetch_all, QUERY, session_id="s1")
        assert out == "" and h.provider.recall_status() is None and took < FAST
    join_warmup()
    assert len(h.embedder_calls) == 1
    h.advance(0.35)
    h.provider.prefetch(QUERY, session_id="s1")  # the window ended: exactly one restart
    join_warmup()
    assert len(h.embedder_calls) == 2
    h.available = True
    h.advance(0.35)
    h.provider.prefetch(QUERY, session_id="s1")
    join_warmup()
    assert len(h.embedder_calls) == 3
    assert h.provider.prefetch(QUERY, session_id="s1") != ""
    assert h.fake.calls == 1  # recall never ran while the model was missing


def test_a_missing_model_does_not_spawn_a_warmup_per_prompt(make):
    h = make(ctx="cron", available=False, cooloff_s=30.0)
    for _ in range(10):
        assert h.provider.prefetch(QUERY, session_id="s1") == ""
    join_warmup()
    assert len(h.embedder_calls) == 1


def test_queue_prefetch_is_a_no_op(make):
    h = make()
    assert h.provider.queue_prefetch("anything", session_id="s1") is None
    assert h.fake.calls == 0


# -- the pending nudge (D-20, R-6) ---------------------------------------------------------


def seed_pending(h, n=2):
    from datetime import UTC, datetime

    for i in range(n):
        h.fake.graph.notes[f"n_{i:012x}"] = {
            "kind": "user_preference",
            "content": f"Candidate rule {i}",
            "valid_from": datetime(2026, 12, 1, tzinfo=UTC),
            "origin": "extraction",
            "vector": None,
            "concepts": (),
        }


def pending_calls(h):
    """pending_count reads that ran on the recall path: there must be none (WR-05)."""
    return [
        c
        for c in h.fake.graph_calls
        if c[1] == "pending_count" and c[2] == "typedb-brain-recall"
    ]


def refresh_pending(h):
    """What the warm-up and extract threads do: re-read the count the recall path only reads."""
    h.provider._refresh_pending(h.provider._get_backend("read"))


def test_the_first_block_of_a_session_carries_the_nudge_once(make):
    h = make(notes=(N1, N2, make_note("n3", "third note")))
    seed_pending(h)
    refresh_pending(h)
    first = h.manager.prefetch_all("deploy the brain", session_id="s1")
    last = first.split("\n")[-1]
    assert last.startswith("- [review") and "2 candidate" in last
    assert "memory_review_list" in last and f"brain review {SLUG}" in last
    h.fake.notes = (*h.fake.notes, make_note("n4", "fourth note"))
    second = h.manager.prefetch_all("deploy the brain again", session_id="s1")
    assert second != "" and "[review" not in second
    assert pending_calls(h) == []  # never read inside the recall deadline (WR-05)


def test_a_new_session_after_a_reset_is_nudged_again(make):
    h = make()
    seed_pending(h, 1)
    refresh_pending(h)
    assert "1 candidate" in h.manager.prefetch_all("deploy the brain", session_id="s1")
    h.provider.on_session_switch("s2", parent_session_id="s1", reset=True)
    assert "1 candidate" in h.manager.prefetch_all("deploy the brain", session_id="s2")
    assert pending_calls(h) == []


def test_no_pending_candidates_means_no_line(make):
    h = make()
    assert "[review" not in h.manager.prefetch_all("deploy the brain", session_id="s1")


def test_an_empty_recall_leaves_the_nudge_for_the_next_block(make):
    h = make(notes=())
    seed_pending(h)
    refresh_pending(h)
    assert h.manager.prefetch_all("deploy the brain", session_id="s1") == ""
    h.fake.notes = (N1,)
    assert "2 candidate" in h.manager.prefetch_all("deploy the brain", session_id="s1")


def test_a_failing_pending_count_costs_the_nudge_not_the_notes(make):
    h = make()
    seed_pending(h)

    def boom():
        raise ReadFailed("CXN04")

    h.fake.graph.pending_count = boom
    refresh_pending(
        h
    )  # fails quietly: the warm-up and extract threads never break on it
    out = h.manager.prefetch_all("deploy the brain", session_id="s1")
    assert "first note" in out and "[review" not in out
    assert not h.provider._breaker.is_open
    assert not any(
        handle.is_closed for handle in h.factory.handles
    )  # no Backend dropped


def test_prefetch_latency_with_the_nudge_stays_in_the_deadline(make):
    h = make()
    seed_pending(h)
    refresh_pending(h)
    t0 = time.monotonic()
    h.manager.prefetch_all("deploy the brain", session_id="s1")
    assert time.monotonic() - t0 < 1.5


def test_a_slow_pending_count_cannot_make_the_recall_miss_its_deadline(make):
    """The count is cached by the warm-up thread; prefetch only reads it (WR-05)."""
    h = make(notes=(N1, N2, make_note("n3", "third note")))
    seed_pending(h)
    refresh_pending(h)

    def slow():
        time.sleep(3)
        return 99

    h.fake.graph.pending_count = slow
    t0 = time.monotonic()
    out = h.manager.prefetch_all("deploy the brain", session_id="s1")
    assert "2 candidate" in out and time.monotonic() - t0 < 1.5
    assert not h.provider._breaker.is_open
