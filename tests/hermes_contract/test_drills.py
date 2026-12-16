"""EVAL-04 fault drills through Hermes' real MemoryManager: a fault never changes the turn the host sees (D-09).

A turn is what the host waits for: prefetch_all plus sync_all. Each drill compares the p95 of TURNS fault turns,
without their `stalls` slowest, against the no-fault p95 plus MARGIN_S, and bounds the slowest turn by the
no-fault maximum plus the recall deadline plus the margin (the one bounded stall per cool-off window that
Phase 4's amended PLUG-03 allows). MARGIN_S and DEADLINE_S are never widened to make a run pass.
"""

import statistics
import threading
import time

import pytest
from fake_llm import RecordedLlm

from typedb_brain.adapters.typedb.errors import ReadFailed

from .test_extraction_hooks import conversation, jobs, llm_provider, wait_for

pytestmark = pytest.mark.hermes

MARGIN_S = 0.5  # allowed extra seconds per turn over the no-fault baseline (Phase 4's MARGIN_S)
DEADLINE_S = 1.5  # production recall deadline (D-05)
TURNS = 12
QUERY = "deploy the brain database"


def turn_seconds(h, query, sid) -> float:
    start = time.monotonic()
    h.manager.prefetch_all(query, session_id=sid)
    h.manager.sync_all(query, "reply", session_id=sid)
    return time.monotonic() - start


def p95(xs) -> float:
    return statistics.quantiles(xs, n=20, method="inclusive")[18]


def assert_unchanged(base, fault, *, stalls) -> None:
    kept = sorted(fault)[: len(fault) - stalls]
    assert p95(kept) <= p95(base) + MARGIN_S, (
        f"p95 moved: base={sorted(base)} fault={sorted(fault)} stalls={stalls}"
    )
    assert max(fault) <= max(base) + DEADLINE_S + MARGIN_S, (
        f"slowest turn too slow: base={sorted(base)} fault={sorted(fault)}"
    )


def turns(h, prefix, count=TURNS) -> list[float]:
    return [turn_seconds(h, QUERY, f"{prefix}{i}") for i in range(count)]


def recalls(h, sid) -> bool:
    return "first note" in h.manager.prefetch_all(QUERY, session_id=sid)


def embed_before_recall(h) -> None:
    """The real RecallEngine embeds the query first; the fake Backend does not, so do it here."""
    recall = h.fake.recall

    def go(embedder, request):
        embedder.embed_query(request.query)
        return recall(embedder, request)

    h.fake.recall = go


def hang(embedder, name, release, entered=None):
    """Replace one embedder method on the loaded instance with one that waits for `release`; returns the undo."""

    def blocked(*a, **k):
        if entered is not None:
            entered.set()
        release.wait(30)
        raise RuntimeError("released")

    setattr(embedder, name, blocked)
    return lambda: delattr(embedder, name)  # back to the class method


def test_the_p95_rule_flags_added_latency_and_allows_one_bounded_stall():
    base = [1.0] * TURNS
    assert_unchanged(base, base, stalls=0)
    assert p95(base) == 1.0
    one = [1.0] * (TURNS - 1)
    with pytest.raises(AssertionError):
        assert_unchanged(base, [*one, 4.0], stalls=0)
    with pytest.raises(
        AssertionError
    ):  # a stall beyond deadline + margin is never allowed
        assert_unchanged(base, [*one, 4.0], stalls=1)
    assert_unchanged(base, [*one, 2.9], stalls=1)
    with pytest.raises(AssertionError):  # slow turns beyond the one allowed stall
        assert_unchanged(base, [*one[:-2], 2.0, 2.0, 2.0], stalls=1)


def test_hung_embedder_costs_one_bounded_stall(make):
    h = make()
    embed_before_recall(h)
    release = threading.Event()
    try:
        turn_seconds(h, QUERY, "warm")
        base = turns(h, "b")
        assert all(recalls(h, f"r{i}") for i in range(3))  # the baseline really recalls
        undo = hang(h.provider._embedder, "embed_query", release)
        fault = turns(h, "f")
        assert_unchanged(base, fault, stalls=1)
        assert max(fault) >= 1.4  # the stall really happened
        assert not any(
            recalls(h, f"after{i}") for i in range(3)
        )  # breaker open: nothing recalled
    finally:
        release.set()
    end = time.monotonic() + 3
    while h.provider._inflight.locked():  # the abandoned recall ends
        assert time.monotonic() < end, "the abandoned recall never ended"
        time.sleep(0.01)
    undo()
    h.advance(31)
    assert recalls(h, "recovered")
    h.manager.shutdown_all()


def hook_seconds(fn, *a) -> float:
    start = time.monotonic()
    fn(*a)
    return time.monotonic() - start


def test_raising_extractor_leaves_turns_unchanged(make, caplog):
    caplog.set_level("DEBUG")
    llm = RecordedLlm(lambda **kw: RuntimeError("drill-boom"))
    h = make(make_llm=lambda: llm)
    turn_seconds(h, QUERY, "warm")
    base = turns(h, "b")
    fault, hooks = [], []
    for i in range(TURNS):
        if i == 3:
            hooks.append(hook_seconds(h.manager.on_session_end, conversation()))
        if i == 6:
            hooks.append(hook_seconds(h.manager.on_pre_compress, conversation()))
        fault.append(turn_seconds(h, QUERY, f"f{i}"))
    wait_for(lambda: llm.calls, "the raising extractor")
    assert_unchanged(base, fault, stalls=0)
    assert max(hooks) <= MARGIN_S, hooks
    assert hook_seconds(h.manager.shutdown_all) < 4.0
    assert jobs(h)  # the failed extraction stays spooled
    assert "drill-boom" not in caplog.text


def test_hung_extraction_embedding_leaves_turns_unchanged(make):
    h, _ = llm_provider(make)
    release, entered = threading.Event(), threading.Event()
    try:
        turn_seconds(h, QUERY, "warm")
        base = turns(h, "b")
        hang(h.provider._embedder, "embed_documents", release, entered)
        fault = []
        for i in range(TURNS):
            if i == 3:
                h.manager.on_session_end(conversation())
            fault.append(turn_seconds(h, QUERY, f"f{i}"))
        wait_for(entered.is_set, "the extraction to reach the hung embedder")
        assert_unchanged(base, fault, stalls=0)
        assert hook_seconds(h.manager.shutdown_all) < 4.0
    finally:
        release.set()


def test_killed_typedb_costs_at_most_one_stall_then_recovers(make):
    h = make(retry_max_s=0.05)
    base = turns(h, "b")
    h.fake.exc = ReadFailed("CXN04")
    h.factory.open_exc = ReadFailed("CXN04")
    h.fake.store_fail_code = "CXN04"
    h.fake.store_fail_n = 10**6
    fault = turns(h, "f")
    assert_unchanged(base, fault, stalls=1)
    assert not any(recalls(h, f"down{i}") for i in range(3))
    h.fake.exc = h.factory.open_exc = None
    h.fake.store_fail_n = 0
    h.advance(31)
    assert recalls(h, "recovered")
    wait_for(
        lambda: len(h.fake.episodes) == 2 * TURNS, "every queued turn to be stored"
    )
    h.manager.shutdown_all()
