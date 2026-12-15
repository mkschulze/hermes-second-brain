"""Spool lifecycle: pending order, done with ledger, quarantine, covered, corrupt files (D-09, R-1)."""

import hashlib
import os
import stat
from datetime import UTC, datetime, timedelta

import pytest
from secret_corpus import ANT, leaked

from typedb_brain.core.secrets import SecretFilter
from typedb_brain.extraction.spool import Job, MirrorOp, Spool, mirror_job_id
from typedb_brain.extraction.window import eligible_turns, job_id_for

FILTER = SecretFilter(exact_values=lambda: ())
T0 = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def _job(session="s1", texts=("one", "two")):
    turns = tuple(
        eligible_turns([{"role": "user", "content": t} for t in texts], FILTER)
    )
    return Job(
        job_id_for("p", "extract_v1", [t.key for t in turns]),
        "window",
        "p",
        session,
        "extract_v1",
        T0,
        turns,
    )


def test_pending_is_oldest_first_and_ignores_foreign_files(tmp_path):
    spool = Spool(tmp_path)
    jobs = [_job(texts=(f"text {i}",)) for i in range(3)]
    paths = [spool.write(j) for j in jobs]
    for i, p in enumerate(reversed(paths)):  # newest written file gets the oldest mtime
        os.utime(p, (1_000_000 + i, 1_000_000 + i))
    (tmp_path / "jobs" / "notes.txt").write_text("x")
    (tmp_path / "jobs" / "xb-short.jsonl").write_text("x")
    assert spool.pending() == [j.job_id for j in reversed(jobs)]
    assert Spool(tmp_path / "empty").pending() == []


def test_done_records_keys_in_the_ledger_then_deletes_the_job(tmp_path):
    spool = Spool(tmp_path)
    job = _job()
    path = spool.write(job)
    assert spool.covered("s1") == frozenset()
    spool.done(job)
    spool.done(job)  # harmless twice
    assert not path.exists()
    assert spool.pending() == []
    assert spool.covered("s1") == {t.key for t in job.turns}
    ledger = tmp_path / "ledger" / f"{hashlib.sha256(b's1').hexdigest()[:32]}.json"
    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    assert stat.S_IMODE(ledger.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "jobs").stat().st_mode) == 0o700
    other = _job(texts=("three",))
    spool.write(other)
    spool.done(other)
    assert spool.covered("s1") == {t.key for t in (*job.turns, *other.turns)}
    assert spool.covered("s2") == frozenset()


def test_a_hostile_session_id_stays_inside_the_ledger_directory(tmp_path):
    spool = Spool(tmp_path)
    job = _job(session="../../etc/passwd")
    spool.write(job)
    spool.done(job)
    files = list((tmp_path / "ledger").iterdir())
    assert len(files) == 1
    assert spool.covered("../../etc/passwd") == {t.key for t in job.turns}


def test_quarantine_moves_the_job_aside_and_keeps_it(tmp_path):
    spool = Spool(tmp_path)
    job = _job()
    spool.write(job)
    spool.quarantine(job.job_id)
    spool.quarantine(job.job_id)  # twice is fine
    assert spool.pending() == [] and spool.load(job.job_id) is None
    assert (tmp_path / "failed" / f"{job.job_id}.jsonl").read_text()
    assert spool.covered("s1") == frozenset()  # no coverage was recorded


def test_pending_for_a_project_skips_foreign_and_unreadable_files_but_keeps_them(
    tmp_path,
):
    spool = Spool(tmp_path)
    mine, other = _job(), _job(texts=("three", "four"))
    other = Job(
        other.job_id, "window", "elsewhere", "s9", "extract_v1", T0, other.turns
    )
    spool.write(mine)
    spool.write(other)
    junk = tmp_path / "jobs" / ("xb-" + "c" * 40 + ".jsonl")
    junk.write_text("not json\n")
    assert spool.pending("p") == [mine.job_id]
    assert sorted(spool.pending()) == sorted([mine.job_id, other.job_id, junk.stem])
    assert junk.exists() and (tmp_path / "jobs" / f"{other.job_id}.jsonl").exists()


def test_corrupt_or_missing_files_load_as_none(tmp_path):
    spool = Spool(tmp_path)
    job = _job()
    path = spool.write(job)
    assert spool.load("xb-" + "0" * 40) is None
    path.write_text(path.read_text()[:60])  # truncated header
    assert spool.load(job.job_id) is None
    path.write_text("not json\n")
    assert spool.load(job.job_id) is None
    path.write_bytes(b"\xff\xfe\x00")
    assert spool.load(job.job_id) is None
    with pytest.raises(ValueError, match="job id"):
        spool.load("../../x")
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / f"{hashlib.sha256(b's1').hexdigest()[:32]}.json").write_text("{")
    assert spool.covered("s1") == frozenset()


def test_mirror_job_round_trips(tmp_path):
    spool = Spool(tmp_path)
    op = MirrorOp("replace", FILTER.clean("new text"), FILTER.clean("old text"))
    jid = mirror_job_id("s1", op, T0)
    assert jid.startswith("xm-") and len(jid) == 43
    assert jid != mirror_job_id("s1", op, T0 + timedelta(seconds=1))
    job = Job(jid, "mirror", "p", "s1", "extract_v1", T0, (), op)
    spool.write(job)
    assert spool.load(jid) == job
    spool.done(job)  # no turns: no ledger entry
    assert spool.pending() == []
    assert spool.covered("s1") == frozenset()


def test_unfiltered_text_is_refused(tmp_path):
    job = _job()
    bad = Job(
        job.job_id, "mirror", "p", "s1", "v", T0, (), MirrorOp("add", "raw text", None)
    )
    with pytest.raises(TypeError):
        Spool(tmp_path).write(bad)
    assert Spool(tmp_path).pending() == []


def test_a_filtered_window_leaves_no_token_on_disk(tmp_path):
    turns = tuple(eligible_turns([{"role": "user", "content": f"key {ANT} x"}], FILTER))
    job = Job("xb-" + "1" * 40, "window", "p", "s1", "v", T0, turns)
    path = Spool(tmp_path).write(job)
    assert not leaked(path.read_bytes().decode(), ANT)
