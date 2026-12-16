"""WR-03: a second initialize() that changes or loses memory.project never writes to the old project."""

import json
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


def test_a_changed_slug_drops_the_cached_backends_and_writes_to_the_new_project(make):
    h = make(manager=False)
    opened = []
    real_open = h.provider._open_backend

    def spy(settings, naming, slug, **kw):
        opened.append(slug)
        return real_open(settings, naming, slug, **kw)

    h.provider._open_backend = spy
    h.provider.sync_turn("first", "turn")
    wait_for(lambda: len(h.fake.episodes) == 1, "the first turn")
    old = list(h.factory.handles)
    assert (
        old and opened == [] or opened
    )  # the writer opened its backend before the spy or after it
    opened.clear()

    set_project(h, "other_proj")
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()
    assert all(
        x.is_closed for x in old
    )  # nothing bound to the previous database survives
    h.provider.sync_turn("second", "turn")
    wait_for(lambda: len(h.fake.episodes) == 2, "the second turn")
    assert opened and set(opened) == {"other_proj"} and SLUG not in opened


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
