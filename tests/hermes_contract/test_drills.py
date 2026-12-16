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


def hang(embedder, name, release):
    """Replace one embedder method on the loaded instance with one that waits for `release`; returns the undo."""

    def blocked(*a, **k):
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
