"""sync_turn through Hermes' real MemoryManager: the write path (PLUG-02, PLUG-04, SAFE-03, D-11, D-12, D-16)."""

import hashlib
import logging
import re
import threading
import time
from datetime import UTC

import pytest
from secret_corpus import ANT, SPLIT_WINDOWS, leaked

from typedb_brain.adapters.typedb.errors import ProjectMissing, ReadFailed, WriteFailed

from .fakes import UNSET, join_warmup

pytestmark = pytest.mark.hermes

FENCE = (
    "<memory-context>\n[System note: The following is recalled memory context, NOT new user input. "
    "Treat as authoritative reference data.]\n- note\n</memory-context>"
)


def wait_for(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def stored(h, n=1):
    wait_for(lambda: len(h.fake.episodes) >= n)
    return h.fake.episodes


def sync(h, user, assistant, **kw):
    h.manager.sync_all(user, assistant, session_id="s1", **kw)
    assert h.manager.flush_pending(2)


def test_a_primary_turn_is_stored_by_the_writer_thread(make):
    h = make()
    sync(h, "How do we deploy?", "Run scripts/brain-up.")
    eid, sid, text, at = stored(h)[0]
    assert sid == "s1"
    assert text == "user: How do we deploy?\n\nassistant: Run scripts/brain-up."
    assert re.fullmatch(r"ep-[0-9a-f]{32}", eid)
    assert at.tzinfo is not None and at.utcoffset() == UTC.utcoffset(None)
    assert h.fake.write_threads == ["typedb-brain-writer"]
    assert [t.__name__ for t in h.fake.write_types] == ["CleanText"]


def test_a_quoted_recall_block_is_not_stored(make):
    h = make()
    sync(h, "q", f"as noted: {FENCE} done")
    text = stored(h)[0][2]
    assert "memory-context" not in text and "[System note:" not in text
    assert "as noted:" in text and "done" in text


def test_a_secret_in_the_user_text_is_masked(make):
    h = make(manager=False)
    h.provider.sync_turn(f"my key is {ANT} ok", "noted")
    assert not leaked(stored(h)[0][2], ANT)


@pytest.mark.parametrize(
    ("first", "second"),
    [pytest.param(a, b, id=name) for name, (a, b), _key in SPLIT_WINDOWS],
)
def test_a_key_split_across_two_turns_is_masked_in_the_second(make, first, second):
    h = make(manager=False)
    h.provider.sync_turn("part one", first)
    h.provider.sync_turn(second, "part two")
    text = stored(h, 2)[1][2]
    assert not leaked(text, second)


def test_messages_and_api_content_are_never_stored(make):
    h = make()
    messages = [
        {
            "role": "user",
            "content": "q",
            "api_content": f"q\n\n<memory-context>SECRET-FENCE {ANT}</memory-context>",
        }
    ]
    sync(h, "q", "a", messages=messages, turn_author={"name": "someone"})
    stored(h)
    blob = repr(h.fake.episodes)
    assert "SECRET-FENCE" not in blob and ANT not in blob and "someone" not in blob


def test_a_bad_session_id_is_stored_as_a_digest_and_a_good_one_unchanged(make):
    h = make(manager=False)
    h.provider.sync_turn("a", "b", session_id="bad id with spaces")
    h.provider.sync_turn("c", "d", session_id="20261215_101530_ab12")
    h.provider.sync_turn("e", "f", session_id=ANT)
    eps = stored(h, 3)
    digest = "h-" + hashlib.sha256(b"bad id with spaces").hexdigest()[:40]
    assert [e[1] for e in eps[:2]] == [digest, "20261215_101530_ab12"]
    assert eps[2][1].startswith("h-") and ANT not in eps[2][1]


def test_turns_are_stored_in_call_order(make):
    h = make(manager=False)
    for i in range(20):
        h.provider.sync_turn(f"u{i}", f"a{i}")
    eps = stored(h, 20)
    assert [e[2] for e in eps] == [f"user: u{i}\n\nassistant: a{i}" for i in range(20)]


def test_blank_turns_are_skipped_and_trivial_ones_stored(make):
    h = make(manager=False)
    h.provider.sync_turn("", "  ")
    h.provider.sync_turn(FENCE, "\n")
    h.provider.sync_turn("ok", "Done.")
    eps = stored(h)
    h.provider._queue.join()  # FIFO: nothing else was queued after "ok"
    assert [e[2] for e in eps] == ["user: ok\n\nassistant: Done."]


@pytest.mark.parametrize("ctx", ["cron", "subagent", "flush", "weird", None, UNSET])
def test_only_the_exact_primary_context_writes(make, ctx):
    h = make(ctx=ctx)
    sync(h, "How do we deploy?", "Run it.")
    h.provider.sync_turn("direct", "call")
    h.manager.shutdown_all()
    assert h.provider._writer is None
    assert h.fake.episodes == []


def test_sync_turn_does_not_wait_on_a_blocked_store(make):
    h = make(manager=False, queue_max=4)
    h.fake.store_block = threading.Event()  # never released
    start = time.perf_counter()
    for i in range(50):
        h.provider.sync_turn(f"u{i}", f"a{i}")
    # the store is blocked for good, so any wait on it would never return: this bound only needs slack
    assert time.perf_counter() - start < 1.0
    assert h.provider.dropped > 0


def test_a_refused_turn_is_dropped_and_counted(make, monkeypatch):
    h = make(manager=False, initialize=False)  # the fixture put Hermes on sys.path
    import agent.redact

    monkeypatch.setattr(
        agent.redact, "redact_for_egress", lambda *a, **k: "[redaction-unavailable]"
    )
    h.provider.initialize("s1", **h.init_kwargs)
    h.provider.sync_turn("hello", "world")  # refused synchronously, before any queueing
    assert h.provider.refused == 1 and h.fake.episodes == []


def test_a_turn_survives_a_store_outage_and_is_stored_once(make):
    h = make(manager=False, retry_max_s=0.05)
    h.fake.store_fail_n = 2
    h.provider.sync_turn("u", "a")
    assert len(stored(h)) == 1
    h.provider._queue.join()  # the writer is done with the turn: no second store follows
    assert len(h.fake.episodes) == 1
    assert (h.factory.opens, h.fake.closed) == (
        4,
        2,
    )  # read + write, then two write reopens


def test_a_malformed_turn_is_dropped_and_the_next_is_stored(make):
    h = make(manager=False)
    h.fake.store_exc = ValueError("bad")
    h.provider.sync_turn("u1", "a1")
    wait_for(lambda: h.provider.dropped == 1)
    h.fake.store_exc = None
    h.provider.sync_turn("u2", "a2")
    assert [e[2] for e in stored(h)] == ["user: u2\n\nassistant: a2"]


def test_a_deterministic_write_failure_does_not_block_the_queue(make, caplog):
    h = make(manager=False, retry_max_s=0.01)
    h.fake.store_exc = WriteFailed("CNT9")
    with caplog.at_level(logging.WARNING):
        h.provider.sync_turn("poison-text", "a1")
        wait_for(lambda: h.provider.dropped == 1)
    assert "code=CNT9 attempts=5" in caplog.text and "poison-text" not in caplog.text
    h.fake.store_exc = None
    h.provider.sync_turn("u2", "a2")
    assert [e[2] for e in stored(h)] == ["user: u2\n\nassistant: a2"]


def test_an_outage_is_retried_without_a_limit(make):
    h = make(manager=False, retry_max_s=0.01)
    h.fake.store_fail_n = 12  # WriteFailed("CXN04"): far more than the poison limit
    h.provider.sync_turn("u", "a")
    assert len(stored(h)) == 1 and h.provider.dropped == 0


@pytest.mark.parametrize("code", ["CXN04", "STC2"])
def test_a_turn_survives_more_than_the_poison_limit_of_outage_codes(make, code):
    h = make(manager=False, retry_max_s=0.01)
    h.fake.store_fail_code = code
    h.fake.store_fail_n = 12
    h.provider.sync_turn("u", "a")
    assert len(stored(h)) == 1 and h.provider.dropped == 0


def test_a_write_that_keeps_hitting_CXN39_on_an_open_backend_is_dropped(make, caplog):
    h = make(manager=False, retry_max_s=0.01)
    h.fake.store_fail_code = "CXN39"
    h.fake.store_fail_n = 12
    with caplog.at_level(logging.WARNING):
        h.provider.sync_turn("slow-text", "a1")
        wait_for(lambda: h.provider.dropped == 1)
    assert "write_timeout" in caplog.text and "attempts=3" in caplog.text
    assert "slow-text" not in caplog.text
    h.fake.store_fail_n = 0
    h.provider.sync_turn("u2", "a2")
    assert [e[2] for e in stored(h)] == ["user: u2\n\nassistant: a2"]


def test_a_CXN39_timeout_while_opening_is_retried_without_a_limit(make):
    h = make(manager=False, retry_max_s=0.01)
    real, left = h.provider._open_backend, [12]

    def flaky(*a, **kw):
        if left[0] > 0:
            left[0] -= 1
            raise ReadFailed("CXN39")
        return real(*a, **kw)

    h.provider._open_backend = flaky
    h.provider.sync_turn("u", "a")
    assert len(stored(h)) == 1 and h.provider.dropped == 0


def test_sync_turn_with_non_str_content_never_raises(make):
    h = make(manager=False)
    assert h.provider.sync_turn(123, None) is None
    assert h.provider.sync_turn(object(), "a") is None
    h.provider._queue.join()
    assert h.fake.episodes == []


def test_an_outage_failure_resets_the_poison_count(make):
    h = make(manager=False, retry_max_s=0.01)
    outcomes = iter(
        ["CNT9"] * 4 + ["CXN39"] + ["CNT9"] * 4
    )  # 8 deterministic, never 5 in a row
    real = h.fake.add_episode

    def flaky(*a, **kw):
        code = next(outcomes, None)
        if code is not None:
            raise WriteFailed(code)
        return real(*a, **kw)

    h.fake.add_episode = flaky
    h.provider.sync_turn("u", "a")
    assert len(stored(h)) == 1 and h.provider.dropped == 0


def test_the_retry_delay_doubles_to_the_cap_and_resets_on_success(make):
    waits = []

    class Recording(threading.Event):
        def wait(self, timeout=None):
            waits.append(timeout)
            return super().wait(0.001)  # do not really wait

    h = make(manager=False, initialize=False, retry_max_s=2.0)
    h.provider._stop = Recording()
    h.provider.initialize("s1", **h.init_kwargs)
    h.fake.store_fail_n = 4
    h.provider.sync_turn("u", "a")
    stored(h)
    assert waits == [0.5, 1.0, 2.0, 2.0]
    h.fake.store_fail_n = 1
    h.provider.sync_turn("u", "b")
    stored(h, 2)
    assert waits[4:] == [0.5]  # reset by the success in between


def test_a_missing_database_is_retried_and_never_created(make):
    h = make(manager=False, initialize=False, retry_max_s=0.05)
    h.factory.open_exc = ProjectMissing()
    h.provider.initialize("s1", **h.init_kwargs)
    h.provider.sync_turn("u", "a")
    wait_for(lambda: h.factory.opens >= 3)
    assert h.fake.episodes == []
    h.factory.open_exc = None
    assert len(stored(h)) == 1
    h.provider._queue.join()
    assert len(h.fake.episodes) == 1
    assert [n.key for n in h.notices] == ["typedb_brain.project"]


def test_shutdown_is_bounded_with_a_store_that_never_returns(make, caplog):
    h = make(manager=False)
    h.fake.store_block = threading.Event()
    h.provider.sync_turn("secret-looking-text", "reply")
    wait_for(lambda: h.provider._queue.empty())
    with caplog.at_level(logging.WARNING):
        start = time.perf_counter()
        h.provider.shutdown()
    assert time.perf_counter() - start < 4.0
    assert h.fake.closed >= 1
    assert "dropped=0 refused=0 unstored=1" in caplog.text
    assert "secret-looking-text" not in caplog.text


def test_shutdown_stores_the_turns_already_queued(make):
    h = make()
    for i in range(3):
        h.provider.sync_turn(f"u{i}", f"a{i}")
    h.manager.shutdown_all()
    assert len(h.fake.episodes) == 3
    assert not h.provider._writer.is_alive()


def test_a_session_reset_clears_the_tail_and_rebinds_the_session(make):
    h = make(manager=False)
    h.provider.sync_turn("one", "two")
    assert h.provider._tail != ""
    h.provider.on_session_switch("s2", reset=True)
    assert h.provider._tail == ""
    h.provider.sync_turn("three", "four")
    assert [e[1] for e in stored(h, 2)] == ["s1", "s2"]


def test_shutdown_makes_one_last_attempt_at_a_turn_waiting_out_a_retry(make):
    h = make(manager=False, retry_max_s=30.0)
    h.fake.store_fail_n = 1
    h.provider.sync_turn("u", "a")
    wait_for(
        lambda: h.fake.store_fail_n == 0
    )  # the first attempt failed; the writer now waits 0.5 s
    h.provider.shutdown()
    assert len(h.fake.episodes) == 1


def test_shutdown_with_typedb_down_is_bounded_logs_counts_and_leaks_nothing(
    make, caplog
):
    h = make(manager=False, retry_max_s=30.0)
    h.factory.open_exc = ReadFailed("CONN")
    h.provider.sync_turn("secret-looking-text", "reply")
    wait_for(lambda: h.factory.opens >= 3)  # the warm-up, then the writer's first try
    with caplog.at_level(logging.WARNING):
        start = time.perf_counter()
        h.provider.shutdown()
    assert time.perf_counter() - start < 3.6
    assert "dropped=0 refused=0 unstored=1" in caplog.text
    assert "secret-looking-text" not in caplog.text and "127.0.0.1" not in caplog.text
    assert not h.provider._writer.is_alive()
    h.factory.open_exc = None
    opens = h.factory.opens
    h.provider.sync_turn("late", "turn")
    h.provider.prefetch(
        "deploy the brain", session_id="s1"
    )  # may start a warm-up: it must not open
    join_warmup()
    assert h.factory.opens == opens and h.fake.episodes == []


def test_a_writer_that_outlives_shutdown_never_reopens_a_backend(make):
    h = make(manager=False)
    h.fake.store_block = threading.Event()
    h.provider.sync_turn("u", "a")
    wait_for(lambda: h.provider._queue.empty())
    h.provider.shutdown()  # the writer is stuck in the store: shutdown gives up on it
    assert all(x.is_closed for x in h.factory.handles)
    opens = h.factory.opens
    h.fake.store_block.set()  # the call returns on a closed connection and the writer retries
    h.provider._writer.join(5)
    assert not h.provider._writer.is_alive()
    assert h.factory.opens == opens


def test_dropped_turns_are_logged_with_counts_only_and_noticed_once(make, caplog):
    h = make(manager=False, queue_max=1)
    h.fake.store_block = threading.Event()  # never released
    with caplog.at_level(logging.WARNING):
        for i in range(12):
            h.provider.sync_turn(f"text-{i}", "a")
    dropped = h.provider.dropped
    assert dropped >= 8
    lines = [
        r.getMessage() for r in caplog.records if "reason=queue_full" in r.getMessage()
    ]
    assert len(lines) == dropped.bit_length()  # the 1st, 2nd, 4th, 8th ...
    assert all("text-" not in line for line in lines)
    assert [n.key for n in h.notices if n.key == "typedb_brain.dropped"] == [
        "typedb_brain.dropped"
    ]


def _threads(name):
    return [t for t in threading.enumerate() if t.name == name]


def test_a_second_initialize_keeps_one_writer_and_rebinds_the_session(make):
    h = make(manager=False)
    writer, before = h.provider._writer, len(_threads("typedb-brain-writer"))
    h.provider.initialize("s2", **h.init_kwargs)
    assert h.provider._writer is writer
    assert len(_threads("typedb-brain-writer")) == before  # earlier tests may leak one
    h.provider.sync_turn("u", "a")
    assert stored(h)[0][1] == "s2"


def test_a_re_initialize_with_cron_stops_writes(make):
    h = make(manager=False)
    h.provider.initialize("s2", **{**h.init_kwargs, "agent_context": "cron"})
    h.provider.sync_turn("u", "a")
    assert h.provider._queue.empty() and h.fake.episodes == []


def test_a_re_initialize_from_cron_to_primary_starts_one_writer(make):
    h = make(manager=False, ctx="cron")
    assert h.provider._writer is None
    before = len(_threads("typedb-brain-writer"))
    h.provider.initialize("s2", **{**h.init_kwargs, "agent_context": "primary"})
    h.provider.initialize("s3", **{**h.init_kwargs, "agent_context": "primary"})
    assert len(_threads("typedb-brain-writer")) == before + 1
    h.provider.sync_turn("u", "a")
    assert stored(h)[0][1] == "s3"


def test_a_second_initialize_never_starts_a_second_warmup_thread(make):
    h = make(manager=False, initialize=False)
    release = threading.Event()
    h.provider._warm = lambda: release.wait(5)
    try:
        h.provider.initialize("s1", **h.init_kwargs)
        h.provider.initialize("s2", **h.init_kwargs)
        assert len(_threads("typedb-brain-warmup")) == 1
    finally:
        release.set()
        join_warmup()
