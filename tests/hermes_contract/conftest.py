"""Contract tier: the pinned Hermes checkout on sys.path, and a scratch HOME so nothing touches ~/.hermes."""

import json
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_embedder import FakeEmbedder
from hermes_ref import pinned_commit, ref_dir

from .fakes import (
    ENV,
    N1,
    N2,
    SLUG,
    UNSET,
    FakeBackend,
    backend_factory,
    fetch_stub,
    join_warmup,
)

_SRC = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"


@pytest.fixture(scope="session")
def hermes_src():
    ref = ref_dir()
    if not ref.is_dir():
        pytest.fail(
            f"Hermes reference checkout missing at {ref}: run scripts/hermes-ref-up",
            pytrace=False,
        )
    if not os.environ.get(
        "HERMES_REF"
    ):  # an override is an advisory run against another SHA
        head = subprocess.run(
            ["git", "-C", str(ref), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if head != pinned_commit():
            pytest.fail(
                f"{ref} is at {head or 'no commit'}, pinned {pinned_commit()}: run scripts/hermes-ref-up",
                pytrace=False,
            )
    # appended, never inserted at 0: Hermes ships a top-level tests package that would shadow ours
    sys.path.append(str(ref))
    try:
        import dotenv  # noqa: F401
    except ImportError:
        # hermes_cli.env_loader imports dotenv only as an install sentinel (its parser is its own);
        # a stub keeps python-dotenv, a package nobody approved here, out of the dev dependencies
        sys.modules["dotenv"] = types.ModuleType("dotenv")
    return ref


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    home, hermes_home = tmp_path / "home", tmp_path / "hermes-home"
    home.mkdir()
    hermes_home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    for name in [n for n in os.environ if n.startswith("TYPEDB_BRAIN_")]:
        monkeypatch.delenv(name)
    assert Path(os.environ["HERMES_HOME"]).resolve().is_relative_to(tmp_path.resolve())
    return hermes_home


@pytest.fixture
def plugin_home(scratch_home):
    """$HERMES_HOME/plugins/typedb_brain -> this checkout's src/typedb_brain (the dev loop of D-01)."""
    plugins = scratch_home / "plugins"
    plugins.mkdir()
    (plugins / "typedb_brain").symlink_to(_SRC)
    return scratch_home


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
        fetch=None,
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
            events=[],  # ("notice", key, text) and ("fetch", model_id, dir, thread), in call order
            embedders=[],
            home=scratch_home,
        )

        def make_available():
            h.available = True
            for e in h.embedders:
                e._available = True

        h.make_available = make_available
        # a provider that is not told otherwise must never reach the real, 1.2 GB fetch_model
        fetch = (fetch or (lambda h: fetch_stub(h.events)))(h)
        h.factory = backend_factory(h.fake)

        def make_embedder(config, model_dir):
            h.embedder_calls.append((config, model_dir))
            h.embedders.append(FakeEmbedder(config, ready=h.available))
            return h.embedders[-1]

        h.provider = TypeDBBrainProvider(
            open_backend=h.factory,
            make_embedder=make_embedder,
            fetch_model=fetch,
            **kw,
        )
        # the breaker's cool-off runs on a clock the test advances, so no test sleeps through a window
        now = [time.monotonic()]
        h.provider._breaker._clock = lambda: now[0]
        h.advance = lambda seconds: now.__setitem__(0, now[0] + seconds)
        h.manager = MemoryManager() if manager else None
        h.init_kwargs = {"platform": "cli", "hermes_home": str(scratch_home)}
        if ctx is not UNSET:
            h.init_kwargs["agent_context"] = ctx
        if notices:
            h.init_kwargs["notice_callback"] = lambda n: (
                h.notices.append(n),
                h.events.append(("notice", n.key, n.text)),
            )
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
        if h.fake.store_block is not None:
            h.fake.store_block.set()
        h.provider.shutdown()
    join_warmup()
    deadline = time.monotonic() + 3
    while any(t.name == "typedb-brain-recall" for t in threading.enumerate()):
        assert time.monotonic() < deadline, "recall thread leaked"
        time.sleep(0.01)
