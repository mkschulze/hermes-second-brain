"""D-03 model provisioning through Hermes' real MemoryManager: only a primary session downloads, on the
warm-up thread, after a notice; the recall path never waits (RECL-01, PLUG-03, PLUG-04, R-4)."""

import time
from pathlib import Path

import pytest

from typedb_brain.adapters.typedb.errors import ReadFailed

from .fakes import EMBEDDING, UNSET, fetch_stub, join_warmup

pytestmark = pytest.mark.hermes

QUERY = "deploy the QUERYMARK brain"


def fetching(**kw):
    """A `fetch=` factory for the make fixture: the stub flips the embedder available unless told not to."""
    return lambda h: fetch_stub(h.events, on_fetch=h.make_available, **kw)


def fetches(h):
    return [e for e in h.events if e[0] == "fetch"]


def test_a_cached_model_is_never_fetched(make):
    h = make(fetch=fetching())
    assert fetches(h) == []
    assert h.manager.prefetch_all(QUERY, session_id="s1") != ""


def test_a_missing_model_is_announced_then_fetched_on_the_warmup_thread(make):
    h = make(available=False, fetch=fetching())
    kinds = [(e[0], e[1]) for e in h.events]
    assert kinds == [
        ("notice", "typedb_brain.model"),
        ("fetch", EMBEDDING.model_id),
    ]
    text = h.events[0][2]
    assert "1.2 GB" in text and EMBEDDING.model_id in text
    assert h.events[1][3] == "typedb-brain-warmup"
    # no restart: the same warm-up loaded the model after the download
    assert h.manager.prefetch_all(QUERY, session_id="s1") != ""
    assert h.provider.recall_status().count == 2
    assert len(h.embedder_calls) == 1


def test_the_download_goes_to_the_default_dir_or_the_override(
    make, monkeypatch, tmp_path
):
    h = make(available=False, fetch=fetching())
    assert fetches(h)[0][2] == Path.home() / ".local/share/typedb_brain/models"
    monkeypatch.setenv("TYPEDB_BRAIN_MODEL_DIR", str(tmp_path / "models"))
    h2 = make(available=False, fetch=fetching())
    assert Path(fetches(h2)[0][2]) == tmp_path / "models"
    assert h2.embedder_calls[0][1] == tmp_path / "models"


@pytest.mark.parametrize("ctx", ["cron", "subagent", "flush", "weird", None, UNSET])
def test_only_the_exact_primary_context_downloads(make, ctx):
    h = make(ctx=ctx, available=False, cooloff_s=0.05, fetch=fetching(), manager=False)
    h.advance(0.1)
    h.provider.prefetch(
        QUERY, session_id="s1"
    )  # a prefetch-triggered warm-up, cron only (R-4)
    join_warmup()
    assert (len(h.embedder_calls) > 0) is (
        ctx == "cron"
    )  # no other context ever starts one
    assert fetches(h) == []
    assert h.provider.prefetch(QUERY, session_id="s1") == ""
    assert not [e for e in h.events if e[0] == "notice" and e[1].endswith(".model")]


def test_a_failed_download_is_reported_once_and_left_to_the_next_session(make, caplog):
    exc = RuntimeError("boom-secret-text")
    h = make(available=False, cooloff_s=0.05, fetch=fetching(exc=exc))
    assert [e[1] for e in h.events if e[0] == "notice"] == [
        "typedb_brain.model",
        "typedb_brain.model_failed",
    ]
    for _ in range(3):  # prefetch-triggered warm-ups of the same instance
        h.advance(0.1)
        h.provider.prefetch(QUERY, session_id="s1")
        join_warmup()
    assert len(fetches(h)) == 1
    assert "RuntimeError" in caplog.text and "boom-secret-text" not in caplog.text
    assert all("boom-secret-text" not in str(e) for e in h.events)
    # a new provider instance (a later session) tries again
    h2 = make(available=False, cooloff_s=0.05, fetch=fetching(exc=exc))
    assert len(fetches(h2)) == 1


def test_prefetch_never_waits_for_the_download(make):
    import threading

    gate = threading.Event()
    h = make(available=False, initialize=False, fetch=fetching(block=gate))
    h.manager.add_provider(h.provider)
    h.manager.initialize_all(session_id="s1", **h.init_kwargs)
    deadline = time.monotonic() + 3
    while not fetches(h):  # the warm-up is now inside the blocked download
        assert time.monotonic() < deadline
        time.sleep(0.01)
    for _ in range(5):
        start = time.monotonic()
        assert h.manager.prefetch_all(QUERY, session_id="s1") == ""
        assert (
            time.monotonic() - start < 1.0
        )  # the download is blocked until gate.set()
    gate.set()
    join_warmup()
    assert [e[3] for e in fetches(h)] == ["typedb-brain-warmup"]
    assert threading.current_thread().name != "typedb-brain-warmup"
    assert h.manager.prefetch_all(QUERY, session_id="s1") != ""


def test_a_slow_first_open_is_retried_once_before_it_counts_as_a_failure(make):
    h = make(initialize=False, manager=False)
    real, calls = h.factory, []

    def slow_first(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise ReadFailed(
                "CXN39"
            )  # the handshake timed out while the server loaded the database
        return real(*a, **kw)

    h.provider._open_backend = slow_first
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()
    assert len(calls) == 2 and h.provider._embedder is not None
    assert h.notices == [] and h.provider._breaker.allow()


def test_two_failed_opens_still_count_once_and_post_the_notice(make):
    h = make(initialize=False, manager=False)
    h.factory.open_exc = ReadFailed("CXN04")
    h.provider.initialize("s1", **h.init_kwargs)
    join_warmup()
    assert h.factory.opens == 2 and h.provider._embedder is None
    assert [n.key for n in h.notices] == ["typedb_brain.down"]
