"""prefetch through Hermes' real MemoryManager, with a fake Backend and embedder (RECL-01, PLUG-03, D-04..D-10)."""

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_embedder import FakeEmbedder
from secret_corpus import ANT

from .fakes import EMBEDDING, FakeBackend, backend_factory, join_warmup, make_note

pytestmark = pytest.mark.hermes

SLUG = "my_proj"
ENV = {
    "TYPEDB_BRAIN_ADDRESS": "127.0.0.1:1760",
    "TYPEDB_BRAIN_USERNAME": "brain-user",
    "TYPEDB_BRAIN_PASSWORD": "s3cret-test-pass",
}
N1, N2 = make_note("n1", "first note"), make_note("n2", "second note")
_UNSET = object()


@pytest.fixture
def make(hermes_src, scratch_home, monkeypatch):
    """build(...) -> a provider wired to fakes and registered with a real MemoryManager."""
    cleanup = []

    def build(
        *,
        notes=(N1, N2),
        ctx="primary",
        available=True,
        notices=True,
        initialize=True,
        manager=True,
        **kw,
    ):
        from agent.memory_manager import MemoryManager

        from typedb_brain.hermes_plugin import TypeDBBrainProvider

        (scratch_home / "config.yaml").write_text(
            json.dumps({"memory": {"provider": "typedb_brain", "project": SLUG}})
        )
        for k, v in ENV.items():
            monkeypatch.setenv(k, v)
        h = SimpleNamespace(
            fake=FakeBackend(notes),
            available=available,
            embedder_calls=[],
            notices=[],
            home=scratch_home,
        )
        h.factory = backend_factory(h.fake)

        def make_embedder(config, model_dir):
            h.embedder_calls.append((config, model_dir))
            return FakeEmbedder(config, ready=h.available)

        h.provider = TypeDBBrainProvider(
            open_backend=h.factory, make_embedder=make_embedder, **kw
        )
        h.manager = MemoryManager() if manager else None
        h.init_kwargs = {"platform": "cli", "hermes_home": str(scratch_home)}
        if ctx is not _UNSET:
            h.init_kwargs["agent_context"] = ctx
        if notices:
            h.init_kwargs["notice_callback"] = h.notices.append
        if initialize:
            if manager:
                h.manager.add_provider(h.provider)
                h.manager.initialize_all(session_id="s1", **h.init_kwargs)
            else:
                h.provider.initialize("s1", **h.init_kwargs)
            join_warmup()
        cleanup.append(h)
        return h

    yield build
    for h in cleanup:
        if h.fake.hang is not None:
            h.fake.hang.set()
    join_warmup()
    deadline = time.monotonic() + 3
    while any(t.name == "typedb-brain-recall" for t in threading.enumerate()):
        assert time.monotonic() < deadline, "recall thread leaked"
        time.sleep(0.01)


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
    before = threading.active_count()
    assert h.provider.prefetch(query, session_id="s1") == ""
    assert h.fake.calls == 0 and threading.active_count() == before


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


@pytest.mark.parametrize("ctx", ["subagent", "flush", "weird", None, _UNSET])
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
