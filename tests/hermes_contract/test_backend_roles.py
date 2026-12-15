"""CR-01 / WR-04 / WR-08: recall and warm-up share a read Backend, the writer owns a write Backend, and a
failure in one role never closes the other's connection."""

import threading
import time

import pytest

from typedb_brain.adapters.typedb.errors import ReadFailed
from typedb_brain.backend import RECALL_TIMEOUT_MS, WRITE_TIMEOUT_MS

from .fakes import join_warmup

pytestmark = pytest.mark.hermes

QUERY = "deploy the brain"


def wait_for(pred, what="the condition", timeout=5.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.01)


def handles(h, role):
    return [x for x in h.factory.handles if x.role == role]


def test_each_role_opens_its_own_backend_with_its_own_timeout(make):
    h = make(manager=False)
    h.provider.sync_turn("u", "a")
    wait_for(lambda: h.fake.episodes, "the stored turn")
    [read], [write] = handles(h, "read"), handles(h, "write")
    assert read is not write
    assert (read.timeout_ms, write.timeout_ms) == (RECALL_TIMEOUT_MS, WRITE_TIMEOUT_MS)
    assert (
        RECALL_TIMEOUT_MS * 2 < 1500
    )  # an open connection can take twice the timeout: inside the deadline


def test_a_recall_failure_does_not_close_the_writers_backend(make):
    h = make(manager=False)
    h.provider.sync_turn("first", "turn")
    wait_for(lambda: len(h.fake.episodes) == 1, "the first turn")
    h.fake.exc = ReadFailed("CONN")
    assert h.provider.prefetch(QUERY, session_id="s1") == ""
    [write] = handles(h, "write")
    assert handles(h, "read")[0].is_closed and not write.is_closed
    h.provider.sync_turn("second", "turn")
    wait_for(lambda: len(h.fake.episodes) == 2, "the second turn")
    assert len(handles(h, "write")) == 1  # never reopened


def test_a_recall_failure_does_not_fail_a_write_in_flight(make):
    h = make(manager=False)
    h.fake.store_block = threading.Event()
    h.provider.sync_turn("u", "a")
    wait_for(lambda: h.provider._queue.empty(), "the writer to take the turn")
    wait_for(lambda: handles(h, "write"), "the writer's Backend")
    h.fake.exc = ReadFailed("CONN")
    assert h.provider.prefetch(QUERY, session_id="s1") == ""
    h.fake.store_block.set()  # the write finishes after the recall side failed and closed its Backend
    wait_for(lambda: len(h.fake.episodes) == 1, "the in-flight write")
    assert len(handles(h, "write")) == 1 and not handles(h, "write")[0].is_closed


def test_a_write_failure_does_not_close_the_read_backend(make):
    h = make(manager=False, retry_max_s=0.05)
    h.fake.store_fail_n = 1
    h.provider.sync_turn("u", "a")
    wait_for(lambda: len(h.fake.episodes) == 1, "the retried turn")
    [read] = handles(h, "read")
    assert not read.is_closed and handles(h, "write")[0].is_closed
    assert h.provider.prefetch(QUERY, session_id="s1") != ""
    assert len(handles(h, "read")) == 1  # recall used the warm-up's connection


def test_a_model_load_failure_keeps_the_healthy_backend(make):
    h = make(initialize=False, manager=False)

    def broken(config, model_dir):
        raise RuntimeError("corrupt model file")

    h.provider._make_embedder = broken
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()
    [read] = handles(h, "read")
    assert not read.is_closed and h.fake.closed == 0


def test_a_bad_query_does_not_drop_the_backend(make):
    h = make(manager=False)
    h.fake.exc = ValueError("bad query")
    h.provider.prefetch(QUERY, session_id="s1")
    assert h.fake.closed == 0 and len(handles(h, "read")) == 1


def test_shutdown_closes_both_backends_and_never_reopens(make):
    h = make(manager=False)
    h.provider.sync_turn("u", "a")
    wait_for(lambda: h.fake.episodes, "the stored turn")
    h.provider.shutdown()
    assert all(x.is_closed for x in h.factory.handles)
    opens = h.factory.opens
    assert h.provider.prefetch(QUERY, session_id="s1") == ""
    h.provider.sync_turn("late", "turn")  # queued, never stored: the writer is gone
    assert h.factory.opens == opens
