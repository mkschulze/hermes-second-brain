"""WR-03, WR-05, WR-06: a second initialize() that changes or loses memory.project turns memory off for good.

Nothing queued, in flight or cached for the old project is ever written to another one.
"""

import json
import threading
import time

import pytest

from .fakes import SLUG, join_warmup

pytestmark = pytest.mark.hermes


def wait_for(pred, what, timeout=3.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.01)


def set_project(h, project):
    memory = {"provider": "typedb_brain"}
    if project is not None:
        memory["project"] = project
    (h.home / "config.yaml").write_text(json.dumps({"memory": memory}))


OTHER = "other_proj"


def route_by_slug(h):
    """Open each project on its own fake, so a write to the wrong project is visible."""
    from .fakes import FakeBackend, backend_factory

    factories = {SLUG: h.factory, OTHER: backend_factory(FakeBackend())}
    h.provider._open_backend = lambda settings, naming, slug, **kw: factories[slug](
        settings, naming, slug, **kw
    )
    return factories[OTHER]


def switch(h, project=OTHER):
    set_project(h, project)
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()


def writer_idle(h):
    return h.provider._queue.unfinished_tasks == 0


def test_a_changed_slug_latches_memory_off_with_one_notice_and_opens_nothing_new(make):
    h = make(manager=False)
    other = route_by_slug(h)
    h.provider.sync_turn("first", "turn")
    wait_for(lambda: len(h.fake.episodes) == 1, "the first turn")
    old = list(h.factory.handles)
    assert old

    switch(h)
    assert all(
        x.is_closed for x in old
    )  # nothing bound to the previous database survives
    assert (
        h.provider._latched and h.provider._disabled and not h.provider._hooks_ready()
    )
    h.provider.sync_turn("second", "turn")
    assert h.provider.prefetch("anything at all") == ""
    switch(h, OTHER)  # asking again changes nothing, and posts nothing again
    switch(h, SLUG)  # not even a return to the first slug lifts the latch
    time.sleep(0.2)
    assert len(h.fake.episodes) == 1 and other.opens == 0 and h.provider._backends == {}
    assert h.provider.get_tool_schemas() == []
    assert [n.key for n in h.notices if n.key == "typedb_brain.restart"] == [
        "typedb_brain.restart"
    ]
    assert "typedb_brain.down" not in [n.key for n in h.notices]


def test_a_turn_still_queued_when_the_slug_changes_is_never_written_to_the_new_project(
    make,
):
    h = make(manager=False)
    other = route_by_slug(h)
    h.fake.store_block = threading.Event()
    h.provider.sync_turn("IN-FLIGHT", "turn")
    wait_for(
        lambda: h.fake.write_threads == [] and h.provider._queue.empty(), "pick-up"
    )
    h.provider.sync_turn("QUEUED-TURN", "turn")  # waits behind the blocked write
    assert h.provider._queue.qsize() == 1

    switch(h)
    h.fake.store_block.set()
    wait_for(lambda: writer_idle(h), "the writer to settle")
    texts = [e[2] for e in h.fake.episodes + other.backend.episodes]
    assert other.opens == 0 and other.backend.episodes == []
    assert not any("QUEUED-TURN" in t for t in texts)  # dropped, written nowhere
    assert h.provider._queue.empty()


def test_a_write_retrying_through_an_outage_is_dropped_after_the_switch(make):
    h = make(manager=False)
    other = route_by_slug(h)
    h.fake.store_fail_n = 10_000  # connection refused: the writer retries the same turn
    h.provider.sync_turn("RETRIED-TURN", "turn")
    wait_for(lambda: h.fake.store_fail_n < 10_000, "the first failed attempt")

    switch(h)
    h.fake.store_fail_n = 0  # a retry would now succeed, on whichever backend it opens
    wait_for(lambda: writer_idle(h), "the retrying item to be dropped", timeout=5.0)
    assert h.fake.episodes == [] and other.backend.episodes == []
    assert other.opens == 0
    assert h.provider.dropped >= 1


def test_the_extraction_worker_and_its_queues_do_not_survive_a_switch(make):
    from fake_llm import RecordedLlm

    from .test_extraction_hooks import GOOD, conversation

    gate = threading.Event()
    llm = RecordedLlm(lambda **kw: (gate.wait(5), GOOD)[1])
    h = make(manager=False, make_llm=lambda: llm)
    other = route_by_slug(h)
    h.provider.on_session_end(conversation())
    wait_for(lambda: len(llm.calls) == 1 and h.provider._worker is not None, "the job")
    h.provider.on_session_end(
        conversation("A different statement about the second window, long enough. " * 8)
    )
    stale_worker = h.provider._worker

    switch(h)
    assert h.provider._worker is None and stale_worker is not None
    assert h.provider._cqueue.empty() and h.provider._xqueue.empty()
    gate.set()
    wait_for(lambda: writer_idle(h), "the writer to settle")
    time.sleep(0.3)
    assert h.provider._worker is None  # never rebuilt for the new slug
    assert other.opens == 0 and other.backend.graph.notes == {}
    assert len(llm.calls) == 1  # the queued capture was never extracted


def test_a_failed_re_resolve_stops_every_write_hook(make):
    h = make(manager=False)
    h.provider.sync_turn("first", "turn")
    wait_for(lambda: len(h.fake.episodes) == 1, "the first turn")

    set_project(h, None)
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()
    assert h.provider._disabled and not h.provider._hooks_ready()
    h.provider.sync_turn("second", "turn")
    h.provider.on_memory_write("add", "memory", "a remembered fact")
    time.sleep(0.2)  # the writer would have stored it by now
    assert len(h.fake.episodes) == 1
