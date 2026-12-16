"""Extraction hooks through Hermes' real MemoryManager: spool, extract thread, single writer (EXTR-01/02/04/05).

D-08 triggers, D-09 spool, D-12 one writer, D-17 mirror, D-21 primary only, R-5, R-7, R-10.
"""

import json
import logging
import threading
import time

import pytest
from fake_llm import RecordedLlm
from secret_corpus import ANT, PEM, PEM_BODY

from typedb_brain.adapters.typedb.errors import ReadFailed
from typedb_brain.core.identifiers import ExtractionState

pytestmark = pytest.mark.hermes

USER = (
    "The project database is called hermes_memory_taxon and lives on port 1760, "
    "and every other service in this project talks to it through the local socket only. "
) * 3
NOTE = {
    "category": "project_fact",
    "text": "The project database is hermes_memory_taxon on port 1760.",
    "evidence_turn": 0,
    "evidence_quote": "database is called hermes_memory_taxon and lives on port 1760",
    "concepts": [],
    "valid_from": "",
}
GOOD = {"notes": [NOTE], "links": []}
FENCE = (
    "<memory-context>\n[System note: The following is recalled memory context, NOT new user input. "
    "Treat as authoritative reference data.]\n- FENCED-RECALL\n</memory-context>"
)
SENTINEL = "SENTINEL-ZEBRA-4242"


def wait_for(pred, what="the condition", timeout=5.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.01)


def conversation(first=USER):
    return [
        {"role": "user", "content": first},
        {"role": "assistant", "content": "Understood, I will remember that."},
        {"role": "user", "content": "Which port does it use again?"},
        {"role": "assistant", "content": "It lives on port 1760."},
    ]


def jobs(h):
    d = h.home / "plugin-data" / "typedb_brain" / "jobs"
    return sorted(d.glob("*.jsonl")) if d.is_dir() else []


def threads(name="typedb-brain-extract"):
    return [t for t in threading.enumerate() if t.name == name]


def llm_provider(make, replies=(GOOD,), **kw):
    llm = RecordedLlm(list(replies))
    return make(make_llm=lambda: llm, **kw), llm


def write_config(h, **memory):
    (h.home / "config.yaml").write_text(
        json.dumps(
            {"memory": {"provider": "typedb_brain", "project": "my_proj", **memory}}
        )
    )


# -- Task 1: session end to graph ----------------------------------------------------------


def test_session_end_spools_then_the_writer_commits_the_extracted_note(make):
    h, llm = llm_provider(make)
    t0 = time.monotonic()
    h.manager.on_session_end(conversation())
    assert time.monotonic() - t0 < 0.1  # the hook only copies, filters and spools
    wait_for(lambda: h.fake.graph.notes, "the committed note")
    wait_for(lambda: not jobs(h), "the spool file to go")
    [note] = h.fake.graph.notes.values()
    assert note["content"] == NOTE["text"] and note["origin"] == "extraction"
    assert (
        len(h.provider._spool.covered("s1")) == 4
    )  # the ledger lists the window's keys
    assert len(llm.calls) == 1


def test_the_commit_runs_on_the_writer_and_reads_on_the_extract_role(make):
    h, _ = llm_provider(make)
    h.manager.on_session_end(conversation())
    wait_for(lambda: h.fake.graph.notes, "the committed note")
    calls = h.fake.graph_calls
    commits = [c for c in calls if c[1] == "commit"]
    assert commits and {(r, t) for r, _, t in commits} == {
        ("write", "typedb-brain-writer")
    }
    reads = [c for c in calls if c[1] not in ("commit", "pending_count")]
    assert {"batch_state", "covered_keys", "existing_ids"} <= {n for _, n, _ in reads}
    assert {(r, t) for r, _, t in reads} == {("extract", "typedb-brain-extract")}


def test_the_same_session_end_twice_changes_nothing(make):
    h, llm = llm_provider(make)
    h.manager.on_session_end(conversation())
    wait_for(lambda: h.fake.graph.notes and not jobs(h), "the first extraction")
    notes, calls = dict(h.fake.graph.notes), len(llm.calls)
    h.manager.on_session_end(conversation())
    time.sleep(0.3)
    assert not jobs(h) and len(llm.calls) == calls == 1
    assert h.fake.graph.notes == notes


def test_a_session_switch_by_compression_does_not_extract_covered_messages_again(make):
    h, llm = llm_provider(make)
    h.manager.on_pre_compress(
        conversation()
    )  # session s1: the window is spooled and extracted
    wait_for(lambda: h.fake.graph.notes and not jobs(h), "the first extraction")
    notes = dict(h.fake.graph.notes)
    # Hermes compression: a child session, reset=False, the preserved messages stay in the list
    h.provider.on_session_switch("s2", parent_session_id="s1", reset=False)
    h.manager.on_session_end(conversation())
    time.sleep(0.3)
    assert not jobs(h) and len(llm.calls) == 1
    assert h.fake.graph.notes == notes
    # a new session (reset) has no such memory
    h.provider.on_session_switch("s3", parent_session_id="s2", reset=True)


def _stray_job(spool, project, *, texts):
    """A window job written straight into the spool, as a former session or another project left it."""
    from datetime import UTC, datetime

    from typedb_brain.core.secrets import SecretFilter
    from typedb_brain.extraction.spool import Job
    from typedb_brain.extraction.window import eligible_turns, job_id_for

    turns = tuple(
        eligible_turns(
            [{"role": "user", "content": t} for t in texts],
            SecretFilter(exact_values=lambda: ()),
        )
    )
    keys = [t.key for t in turns]
    job = Job(
        job_id_for(project, "extract_v1", keys),
        "window",
        project,
        "s0",
        "extract_v1",
        datetime.now(UTC),
        turns,
    )
    spool.write(job)
    return job


def test_foreign_and_unreadable_jobs_never_crowd_out_this_projects_catch_up(
    make, tmp_path
):
    root = tmp_path / "spool"
    (root / "jobs").mkdir(parents=True)
    llm = RecordedLlm([GOOD])
    h = make(
        initialize=False,
        manager=False,
        make_llm=lambda: llm,
        spool_root=root,
        xqueue_max=2,
    )
    from typedb_brain.extraction.spool import Spool

    spool = Spool(root)

    def put(project, text):
        return _stray_job(spool, project, texts=[text])

    foreign = [put("elsewhere", f"foreign {i} " + USER) for i in range(5)]
    corrupt = root / "jobs" / ("xb-" + "d" * 40 + ".jsonl")
    corrupt.write_text("not json\n")
    mine = put("my_proj", USER)
    h.provider.initialize("s1", **h.init_kwargs)
    wait_for(lambda: llm.calls, "this project's job despite xqueue_max=2")
    wait_for(
        lambda: not (root / "jobs" / f"{mine.job_id}.jsonl").exists(), "its spool file"
    )
    assert corrupt.exists()
    assert all((root / "jobs" / f"{j.job_id}.jsonl").exists() for j in foreign)


def test_a_job_that_missed_the_start_scan_is_found_by_the_idle_rescan(
    make, monkeypatch
):
    monkeypatch.setattr("typedb_brain.hermes_plugin._RESCAN_S", 0.2)
    h, llm = llm_provider(make)
    time.sleep(0.3)
    assert not llm.calls
    _stray_job(
        h.provider._spool, h.provider._slug, texts=[USER]
    )  # dropped on a full queue, say
    wait_for(lambda: llm.calls, "the rescan to find it")
    wait_for(lambda: h.fake.graph.notes, "its note")


def test_a_switch_during_a_busy_extract_thread_still_inherits_the_parents_capture(make):
    """The parent's capture is still queued when compression switches the session (EXTR-02)."""
    release = threading.Event()
    llm = RecordedLlm(lambda **kw: release.wait(30) and None)
    h = make(make_llm=lambda: llm)
    mark = "TAILMARK"
    tail = conversation(USER.replace("hermes", mark))
    fresh = [
        {"role": "user", "content": USER.replace("hermes", "freshtopic")},
        {"role": "assistant", "content": "Noted, a completely different subject."},
    ]
    try:
        h.manager.on_session_end(
            conversation()
        )  # keeps the extract thread inside the LLM call
        wait_for(lambda: llm.calls, "the extract thread to be busy")
        h.manager.on_pre_compress(tail)  # parent s1: queued, not yet captured
        h.provider.on_session_switch("s2", parent_session_id="s1", reset=False)
        h.manager.on_session_end(
            [*tail, *fresh]
        )  # child s2: preserved tail plus new messages
        release.set()
        wait_for(lambda: len(jobs(h)) == 3, "the three windows")
        bodies = [j.read_text() for j in jobs(h)]
        assert (
            sum(mark in b for b in bodies) == 1
        )  # the tail went out once, under the parent
        assert sum("freshtopic" in b for b in bodies) == 1
    finally:
        release.set()


def test_api_content_and_fenced_secrets_reach_neither_the_spool_nor_the_llm(make):
    msgs = conversation(USER + f" key {ANT} " + FENCE)
    msgs[0]["api_content"] = f"{FENCE} {ANT} API-ONLY-TEXT"
    h = make(
        make_llm=lambda: RecordedLlm([GOOD]), available=False
    )  # the job stays spooled
    h.manager.on_session_end(msgs)
    wait_for(lambda: jobs(h), "the spool file")
    body = jobs(h)[0].read_text()
    assert "API-ONLY-TEXT" not in body and "FENCED-RECALL" not in body
    assert ANT not in body and "memory-context" not in body
    assert oct(jobs(h)[0].stat().st_mode & 0o777) == "0o600"
    h2, llm = llm_provider(make)
    h2.manager.on_session_end(msgs)
    wait_for(lambda: llm.calls, "the LLM call")
    prompt = llm.calls[0]["text"]
    assert "API-ONLY-TEXT" not in prompt and "FENCED-RECALL" not in prompt
    assert ANT not in prompt


def test_the_extract_thread_opens_no_backend_until_a_job_arrives(make):
    h, _ = llm_provider(make)
    assert threads() and not [x for x in h.factory.handles if x.role == "extract"]
    assert "typedb-brain-extract" not in h.factory.threads


# -- Task 2: the other triggers and every guard --------------------------------------------


def test_pre_compress_returns_nothing_at_once_and_spools_the_window(make):
    h = make(available=False)
    msgs = conversation() * 50
    t0 = time.monotonic()
    assert h.manager.on_pre_compress(msgs) == ""
    assert time.monotonic() - t0 < 0.5
    wait_for(lambda: len(jobs(h)) == 1, "the spooled window")


def test_pre_compress_with_an_unwritable_spool_returns_empty_and_never_raises(make):
    h = make(available=False)
    root = h.home / "plugin-data" / "typedb_brain"
    assert root.is_dir()
    root.chmod(0o500)
    try:
        assert h.provider.on_pre_compress(conversation()) == ""
        h.provider.on_session_end(conversation())
    finally:
        root.chmod(0o700)
    assert not jobs(h)


def test_periodic_windows_follow_the_turn_count_per_session(make):
    h = make(available=False, window_turns=3)
    msgs = conversation()

    def turn(sid):
        # a job id is project + version + keys, so two sessions need different text to get two windows
        m = msgs if sid == "s1" else conversation(USER.replace("hermes", "other"))
        h.manager.sync_all("question", "answer", session_id=sid, messages=m)
        assert h.manager.flush_pending(2)

    turn("s1"), turn("s1"), turn("s2"), turn("s2")
    assert jobs(h) == []  # two turns each: neither session reached 3
    turn("s1")
    wait_for(lambda: len(jobs(h)) == 1, "the periodic window")
    turn("s2")  # s2's third turn: its own counter, its own window
    wait_for(lambda: len(jobs(h)) == 2, "the second session's window")


def test_a_periodic_window_also_follows_the_character_count(make):
    h = make(available=False, window_chars=500)
    h.manager.sync_all("q" * 600, "a", session_id="s1", messages=conversation())
    assert h.manager.flush_pending(2)
    wait_for(lambda: len(jobs(h)) == 1, "the window after 500 characters")


def test_the_mirror_adds_replaces_and_retracts_through_the_writer(make):
    h = make()
    g = h.fake.graph
    h.manager.on_memory_write("add", "memory", "Deploy uses port 1760", {})
    wait_for(lambda: len(g.notes) == 1 and not jobs(h), "the mirror note")
    [old] = g.notes
    assert g.notes[old]["origin"] == "memory_write" and g.is_recallable(old)
    h.manager.on_memory_write(
        "replace",
        "memory",
        "Deploy uses port 1761",
        {"previous_content": "Deploy uses port 1760"},
    )
    wait_for(lambda: len(g.notes) == 2 and not jobs(h), "the replacement note")
    [new] = [i for i in g.notes if i != old]
    assert g.supersessions == [(new, old)] and not g.is_recallable(old)
    h.manager.on_memory_write(
        "remove", "memory", "x", {"previous_content": "Deploy uses port 1761"}
    )
    wait_for(lambda: new in g.retractions and not jobs(h), "the soft retraction")
    assert g.notes[new]["content"] == "Deploy uses port 1761"  # kept, not redacted
    assert not g.is_recallable(new)
    assert {t for _, n, t in h.fake.graph_calls if n == "commit"} == {
        "typedb-brain-writer"
    }


def test_the_user_target_and_a_remove_without_previous_content_do_nothing(make):
    h = make(available=False)
    h.manager.on_memory_write("add", "user", "Name is Ada", {})
    h.manager.on_memory_write("remove", "memory", "Deploy uses port 1760", {})
    h.manager.on_memory_write("remove", "memory", "Deploy uses port 1760", None)
    h.manager.on_memory_write("patch", "memory", "Deploy uses port 1760", {})
    assert jobs(h) == [] and h.provider._xqueue.empty()


@pytest.mark.parametrize("ctx", ["cron", "subagent", "flush", None, "weird"])
def test_only_the_exact_primary_context_acts(make, ctx):
    before = len(threads())
    h = make(ctx=ctx, manager=False, window_turns=1)
    msgs = conversation()
    h.provider.on_session_end(msgs)
    assert h.provider.on_pre_compress(msgs) == ""
    h.provider.sync_turn("u", "a", session_id="s1", messages=msgs)
    h.provider.on_memory_write("add", "memory", "Deploy uses port 1760", {})
    assert len(threads()) == before and h.provider._extractor is None
    assert not list((h.home / "plugin-data").rglob("*.jsonl"))
    assert h.provider._xqueue.empty()


def test_the_switch_off_stops_spooling_and_llm_calls_but_not_the_mirror(make):
    calls = []
    h = make(
        initialize=False,
        manager=False,
        make_llm=lambda: calls.append(1) or RecordedLlm([GOOD]),
    )
    write_config(h, extraction=False)
    h.provider.initialize("s1", **h.init_kwargs)
    h.provider.on_session_end(conversation())
    h.provider.sync_turn("u", "a", session_id="s1", messages=conversation() * 80)
    assert jobs(h) == []
    h.provider.on_memory_write("add", "memory", "Deploy uses port 1760", {})
    wait_for(lambda: len(h.fake.graph.notes) == 1, "the mirror note", timeout=8)
    assert calls == []


@pytest.mark.parametrize("value", ["false", "off", "no", 0, False])
def test_every_off_spelling_switches_extraction_off(make, value):
    h = make(initialize=False, manager=False)
    write_config(h, extraction=value)
    h.provider.initialize("s1", **h.init_kwargs)
    assert h.provider._extract_on is False


def test_the_switch_defaults_on_and_survives_a_save_config_round_trip(make):
    h = make(manager=False)
    assert h.provider._extract_on is True
    write_config(h, extraction=False)
    from hermes_cli.config import (
        cfg_get,
        load_config,
        load_config_readonly,
        save_config,
    )

    save_config(load_config())
    assert cfg_get(load_config_readonly(), "memory", "extraction") is False


class Refusing:
    def complete(self, **kw):
        raise PermissionError("trust gate")


def test_a_host_refusal_turns_extraction_off_with_one_fixed_notice(make, caplog):
    caplog.set_level(logging.DEBUG)
    msgs = conversation(SENTINEL + " " + USER)
    h = make(make_llm=Refusing)
    h.manager.on_session_end(msgs)
    wait_for(lambda: h.notices, "the notice")
    assert [n.key for n in h.notices] == ["typedb_brain.extraction_off"]
    text = h.notices[0].text
    assert "auxiliary.typedb_brain_extraction" in text and "memory.extraction" in text
    assert SENTINEL not in text and SENTINEL not in caplog.text
    held = jobs(h)
    assert len(held) == 1  # the job stays spooled
    h.manager.on_session_end(conversation(USER.replace("hermes", "other") + " more"))
    time.sleep(0.2)
    assert jobs(h) == held and len(h.notices) == 1  # nothing new is spooled
    assert h.fake.graph.notes == {}


def test_a_failed_extraction_stays_pending_with_its_attempts(make, caplog):
    caplog.set_level(logging.DEBUG)
    h, _ = llm_provider(make, replies=(None,))
    h.manager.on_session_end(conversation(SENTINEL + " " + USER))
    g = h.fake.graph
    wait_for(lambda: g.batches, "the pending mark")
    [(key, batch)] = g.batches.items()
    assert batch["state"] == ExtractionState.PENDING and batch["attempts"] == 1
    assert [j.stem for j in jobs(h)] == [key]
    assert SENTINEL not in caplog.text and g.notes == {}


def test_a_hanging_llm_blocks_neither_prefetch_nor_shutdown(make):
    release = threading.Event()
    llm = RecordedLlm(lambda **kw: release.wait(30) and None)
    h = make(make_llm=lambda: llm)
    try:
        h.manager.on_session_end(conversation())
        wait_for(lambda: llm.calls, "the hanging call")
        t0 = time.monotonic()
        assert "first note" in h.provider.prefetch("deploy the brain", session_id="s1")
        assert time.monotonic() - t0 < 1.5
        t0 = time.monotonic()
        h.manager.shutdown_all()
        assert time.monotonic() - t0 < 4.0
        assert len(jobs(h)) == 1
    finally:
        release.set()


def test_a_graph_read_failure_leaves_the_job_spooled_and_never_raises(make):
    h, llm = llm_provider(make)
    h.fake.graph.read_error = ReadFailed("CONN")
    h.manager.on_session_end(conversation())
    wait_for(lambda: any(x.is_closed for x in h.factory.handles), "the dropped Backend")
    assert len(jobs(h)) == 1 and llm.calls == []


def test_the_capture_takes_the_newest_messages_within_the_cap(make):
    from typedb_brain.hermes_plugin import _CAPTURE_CAP, TypeDBBrainProvider

    big = "x" * (_CAPTURE_CAP + 1)
    picked, lead, skipped = TypeDBBrainProvider._newest(
        [{"role": "user", "content": big}, {"role": "user", "content": "kept"}]
    )
    assert [m["content"] for m in picked] == ["kept"] and skipped == 1
    chunk = "y" * (_CAPTURE_CAP // 2 + 1)
    rows = [{"role": "user", "content": f"{i}{chunk}"} for i in range(4)]
    picked, lead, skipped = TypeDBBrainProvider._newest(rows)
    assert [m["content"][0] for m in picked] == ["3"] and skipped == 3
    assert lead == chunk[-256:]  # the end of the message before the cut


def test_tool_output_is_cut_before_it_counts_against_the_cap(make):
    from typedb_brain.hermes_plugin import _TOOL_MARGIN, _TOOL_RAW, TypeDBBrainProvider

    rows = [{"role": "user", "content": "what is the port of the brain database?"}]
    rows += [{"role": "tool", "content": "t" * 100_000}] * 10  # 1 MB of tool output
    rows.append({"role": "user", "content": "and the user of it?"})
    picked, _, skipped = TypeDBBrainProvider._newest(rows)
    assert skipped == 0 and len(picked) == 12  # the older user turn is not pushed out
    tools = [r for r in picked if r["role"] == "tool"]
    assert all(len(r["content"]) == _TOOL_RAW - _TOOL_MARGIN for r in tools)
    assert all(r["_raw_cut"] for r in tools)


@pytest.mark.parametrize(
    "offset", [10, 1900, 1980]
)  # 1980: the key straddles the 2 KB cut
@pytest.mark.parametrize(
    ("secret", "parts"),
    [(ANT, [ANT]), (PEM, PEM_BODY)],
    ids=["key", "pem"],
)
def test_a_key_in_tool_output_never_reaches_the_spool(make, secret, parts, offset):
    """The filter masks the key before the 2 KB cut; with the filter stubbed out this fails."""
    h = make(available=False)
    tool = "t" * offset + "\n" + secret + "\n" + "t" * 3000
    h.provider.on_session_end([{"role": "tool", "content": tool}, *conversation()])
    wait_for(lambda: len(jobs(h)) == 1, "the spooled window")
    body = jobs(h)[0].read_text()
    assert "t" * 10 in body  # the tool text itself was kept
    for part in parts:
        assert not any(part[i : i + 12] in body for i in range(len(part) - 11))


@pytest.mark.parametrize("newlines", [False, True], ids=["one-line", "with-newlines"])
@pytest.mark.parametrize(
    ("secret", "parts"), [(ANT, [ANT]), (PEM, PEM_BODY)], ids=["key", "pem"]
)
def test_a_key_split_by_the_raw_cut_is_never_stored_even_when_fences_shrink_the_text(
    make, secret, parts, newlines
):
    """A huge fenced block is stripped, so the raw cut lands next to text that would be kept (WR-06)."""
    from typedb_brain.hermes_plugin import _TOOL_MARGIN, _TOOL_RAW

    h = make(available=False)
    cut = _TOOL_RAW - _TOOL_MARGIN
    fenced = f"<memory-context>{'x' * (cut - 100)}</memory-context>"  # stripped: almost nothing is left
    gap = (
        "\n" if newlines else ""
    )  # a line break lets the cut fall back to the end of the fence
    # the key starts 20 characters before the plain cut, so only its first characters survive the cut
    tool = (
        fenced + gap + "t" * (cut - 20 - len(fenced) - len(gap)) + secret + "u" * 6000
    )
    assert len(tool) > _TOOL_RAW
    h.provider.on_session_end([{"role": "tool", "content": tool}, *conversation()])
    wait_for(lambda: len(jobs(h)) == 1, "the spooled window")
    stored = jobs(h)[0].read_text()
    assert "x" * 50 not in stored  # the fence really was stripped
    for part in parts:
        assert not any(part[i : i + 12] in stored for i in range(len(part) - 11))
    assert '"role": "tool"' not in stored  # the row next to the cut is dropped


def test_the_hooks_return_at_once_and_a_capture_behind_a_busy_job_survives_shutdown(
    make,
):
    release = threading.Event()
    llm = RecordedLlm(lambda **kw: release.wait(30) and None)
    h = make(make_llm=lambda: llm)
    try:
        h.manager.on_session_end(conversation())
        wait_for(lambda: llm.calls, "the extract thread to be busy")
        other = conversation(USER.replace("hermes", "other"))
        t0 = time.monotonic()
        h.manager.on_session_end(other)
        assert h.manager.on_pre_compress(other * 20) == ""
        assert time.monotonic() - t0 < 0.1
        assert len(jobs(h)) == 1  # the capture waits behind the running job ...
        h.provider.shutdown()  # ... and shutdown spools it
        assert len(jobs(h)) > 1
    finally:
        release.set()


def test_concurrent_captures_corrupt_nothing_and_raise_nothing(make, caplog):
    caplog.set_level(logging.WARNING)
    h = make(available=False, window_turns=2)
    errors = []

    def hammer(n):
        try:
            for i in range(30):
                sid = f"s{n}-{i % 3}"
                msgs = conversation(USER.replace("hermes", f"x{n}{i}"))
                h.provider.sync_turn("q", "a", session_id=sid, messages=msgs)
                h.provider.on_pre_compress(msgs)
                h.provider.on_session_switch(f"c{n}-{i}", parent_session_id=sid)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    workers = [threading.Thread(target=hammer, args=(n,)) for n in range(4)]
    [w.start() for w in workers]
    [w.join(20) for w in workers]
    h.provider._drain_captures()
    assert not errors and "capture failed" not in caplog.text
    assert "session switch failed" not in caplog.text and jobs(h)


def test_a_huge_history_still_spools_its_newest_window(make):
    h = make(available=False)
    msgs = [
        {"role": "tool", "content": "z" * 400_000} for _ in range(5)
    ] + conversation()
    h.provider.on_session_end(msgs)
    wait_for(lambda: len(jobs(h)) == 1, "the newest window")


def test_a_hook_never_raises_into_the_host(make):
    h = make(available=False)
    for bad in (None, 5, [None, 3, "x"], [{"role": "user", "content": object()}]):
        h.provider.on_session_end(bad)
        assert h.provider.on_pre_compress(bad) == ""
    h.provider.on_memory_write("add", "memory", None, None)
    h.provider.on_memory_write("add", "memory", "x", {"previous_content": 7})


def test_the_shutdown_capture_drain_stops_at_its_time_budget(make):
    h = make(
        manager=False, initialize=False
    )  # no extract thread competes for the queue
    h.provider._capture_now = lambda item: time.sleep(0.5)
    for _ in range(8):
        h.provider._cqueue.put_nowait(object())
    start = time.monotonic()
    h.provider._drain_captures(deadline=start + 0.6)
    assert time.monotonic() - start < 1.6
    assert h.provider._cqueue.qsize() >= 5


def test_a_context_that_is_no_longer_primary_extracts_nothing(make):
    h, llm = llm_provider(make)
    job = _stray_job(h.provider._spool, h.provider._slug, texts=[USER])
    opens = h.factory.opens
    h.provider._ctx = "cron"
    h.provider._enqueue_pending()
    h.provider._extract_one(job.job_id)
    time.sleep(0.3)
    assert h.provider._xqueue.qsize() == 0 and h.factory.opens == opens
    assert not llm.calls and (jobs(h) or h.provider._spool.pending(h.provider._slug))
