"""last_used_at batching: recall only records, the writer flushes once per interval and at shutdown (EVAL-09, D-12)."""

import time
from datetime import UTC, datetime

import pytest

from typedb_brain.adapters.typedb.errors import WriteFailed

from .fakes import make_note

pytestmark = pytest.mark.hermes

NOTES = tuple(make_note(f"n{i}", f"note {i}") for i in range(8))
IDS = {n.note_id for n in NOTES}


def wait_for(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def touch_calls(h):
    return [c for c in h.fake.graph_calls if c[1] == "touch_last_used_many"]


def test_a_burst_of_recalls_writes_once_at_shutdown_on_the_writer(make):
    h = make(flush_s=3600, notes=NOTES)
    for i in range(50):
        h.manager.prefetch_all("deploy the brain", session_id=f"s{i % 25}")
    assert h.fake.graph.touches == [] and touch_calls(h) == []
    h.manager.shutdown_all()
    assert [set(t) for t in h.fake.graph.touches] == [IDS]
    calls = touch_calls(h)
    assert calls and {(role, thread) for role, _, thread in calls} == {
        ("write", "typedb-brain-writer")
    }


def test_the_writer_flushes_once_per_interval_and_never_on_an_empty_map(make):
    h = make(flush_s=0.2, notes=NOTES)
    h.manager.prefetch_all("deploy the brain", session_id="s1")
    wait_for(lambda: len(h.fake.graph.touches) == 1)
    assert set(h.fake.graph.touches[0]) == IDS
    h.manager.prefetch_all("deploy the brain", session_id="s2")
    wait_for(lambda: len(h.fake.graph.touches) == 2)
    time.sleep(1.0)
    assert len(h.fake.graph.touches) == 2


def test_a_failed_flush_keeps_its_ids_for_the_next_interval(make):
    h = make(flush_s=0.2, notes=NOTES)
    h.fake.graph.touch_error = WriteFailed("CXN04")
    h.manager.prefetch_all("deploy the brain", session_id="s1")
    wait_for(lambda: touch_calls(h))
    assert h.fake.graph.touches == []
    h.fake.graph.touch_error = None
    wait_for(lambda: h.fake.graph.touches)
    assert set(h.fake.graph.touches[0]) == IDS


def test_a_cron_context_records_and_writes_nothing(make):
    h = make(ctx="cron", flush_s=0.2, notes=NOTES)
    assert "note 0" in h.manager.prefetch_all("deploy the brain", session_id="s1")
    assert h.provider._used == {}
    h.manager.shutdown_all()
    assert touch_calls(h) == [] and h.fake.graph.touches == []


def test_the_same_note_twice_keeps_one_entry_with_the_later_time(make):
    h = make(manager=False, flush_s=3600)
    h.provider._note_used(["n1"])
    first = h.provider._used["n1"]
    time.sleep(0.002)
    h.provider._note_used(["n1"])
    assert list(h.provider._used) == ["n1"]
    assert h.provider._used["n1"] > first
    assert h.provider._used["n1"].tzinfo is UTC
    assert isinstance(first, datetime)


def test_the_map_is_capped_and_drops_the_oldest(make):
    h = make(manager=False, flush_s=3600)
    h.provider._note_used(f"id{i}" for i in range(10_001))
    assert len(h.provider._used) == 10_000 and "id0" not in h.provider._used
    assert "id10000" in h.provider._used
