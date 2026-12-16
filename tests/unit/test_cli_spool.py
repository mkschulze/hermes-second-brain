"""brain spool without a server: counts, --retry through a fake Backend, and no delete path (H-4, A-1)."""

import ast
import io
from datetime import UTC, datetime
from pathlib import Path

import pytest

from typedb_brain import cli
from typedb_brain.cli import spool as spool_cmd
from typedb_brain.core.identifiers import ExtractionState
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.extraction.schema import EXTRACTION_VERSION
from typedb_brain.extraction.spool import Job, MirrorOp, Spool, mirror_job_id
from typedb_brain.extraction.window import Turn

T0 = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
TEXT = "private turn text that must never be printed"
FILTER = SecretFilter(exact_values=lambda: ())


def window(char: str, project: str = "p") -> Job:
    turns = (Turn(0, "user", FILTER.clean(TEXT), "k" + char, False),)
    return Job(
        "xb-" + char * 40, "window", project, "s-" + char, "extract_v1", T0, turns
    )


def mirror(project: str = "p") -> Job:
    op = MirrorOp("add", FILTER.clean("mirrored " + TEXT), None)
    return Job(
        mirror_job_id("s1", op, T0), "mirror", project, "s1", "extract_v1", T0, (), op
    )


class FakeBackend:
    def __init__(self, reset: bool = True):
        self.reset, self.calls = reset, []

    def mark_batch(self, job_id, session_id, *, state, attempts, version):
        self.calls.append((job_id, session_id, state, attempts, version))
        return self.reset


@pytest.fixture
def seeded(tmp_path):
    """jobs: 1 of p, 1 unreadable; failed: a window and a mirror of p, a job of q; 2 temp files."""
    spool = Spool(tmp_path)
    jobs = {
        "pending": window("1"),
        "failed_window": window("2"),
        "failed_mirror": mirror(),
        "foreign": window("3", "q"),
    }
    for job in jobs.values():
        spool.write(job)
    for key in ("failed_window", "failed_mirror", "foreign"):
        spool.quarantine(jobs[key].job_id)
    (tmp_path / "jobs" / ("xb-" + "9" * 40 + ".jsonl")).write_text("not json\n")
    (
        tmp_path / "jobs" / (".xb-" + "1" * 40 + ".jsonl." + "e" * 32 + ".tmp")
    ).write_text("{")
    (
        tmp_path / "failed" / (".xb-" + "2" * 40 + ".jsonl." + "f" * 32 + ".tmp")
    ).write_text("{")
    return tmp_path, jobs


def files_under(root: Path) -> set[Path]:
    return {p for p in root.rglob("*") if p.is_file()}


def test_counts_need_no_server_and_print_no_contents(seeded, monkeypatch, capsys):
    root, _ = seeded

    def boom(*a, **k):
        raise AssertionError("connect must not be called")

    monkeypatch.setattr(cli, "connect", boom)
    for var in (
        "TYPEDB_BRAIN_ADDRESS",
        "TYPEDB_BRAIN_USERNAME",
        "TYPEDB_BRAIN_PASSWORD",
    ):
        monkeypatch.delenv(var, raising=False)
    before = files_under(root)

    assert cli.main(["spool", "p", "--spool-root", str(root)]) == 0

    out = capsys.readouterr().out
    assert (
        out
        == f"{root}: jobs 1, failed 2, orphan tmp 2, unreadable 1, other projects 1\n"
    )
    assert TEXT not in out
    assert files_under(root) == before


def test_retry_resets_a_window_batch_then_moves_it_back(seeded):
    root, jobs = seeded
    backend, out = FakeBackend(), io.StringIO()
    before = len(files_under(root))

    assert spool_cmd.run("p", [root], retry=True, backend=backend, out=out) == 0

    window_job, mirror_job = jobs["failed_window"], jobs["failed_mirror"]
    assert backend.calls == [
        (
            window_job.job_id,
            window_job.session_id,
            ExtractionState.PENDING,
            0,
            EXTRACTION_VERSION,
        )
    ]  # the mirror job has no batch
    spool = Spool(root)
    assert spool.load(window_job.job_id) == window_job
    assert spool.load(mirror_job.job_id) == mirror_job
    assert not (root / "failed" / f"{window_job.job_id}.jsonl").exists()
    assert (
        root / "failed" / f"{jobs['foreign'].job_id}.jsonl"
    ).exists()  # q's job stays
    assert "requeued 2, already done 0, not moved 0" in out.getvalue()
    assert TEXT not in out.getvalue()
    assert len(files_under(root)) == before


def test_a_done_batch_stays_in_failed(seeded):
    root, jobs = seeded
    out = io.StringIO()

    spool_cmd.run("p", [root], retry=True, backend=FakeBackend(reset=False), out=out)

    stay = jobs["failed_window"]
    assert (root / "failed" / f"{stay.job_id}.jsonl").exists()
    assert Spool(root).load(stay.job_id) is None
    assert "already done" in out.getvalue() and stay.job_id in out.getvalue()
    assert (
        Spool(root).load(jobs["failed_mirror"].job_id) is not None
    )  # mirror jobs just move


def test_a_pending_job_with_the_same_id_is_never_overwritten(seeded):
    root, jobs = seeded
    stay = jobs["failed_mirror"]
    Spool(root).write(stay)  # the same job is pending again
    pending_bytes = (root / "jobs" / f"{stay.job_id}.jsonl").read_bytes()
    out = io.StringIO()

    spool_cmd.run("p", [root], retry=True, backend=FakeBackend(), out=out)

    assert (root / "failed" / f"{stay.job_id}.jsonl").exists()
    assert (root / "jobs" / f"{stay.job_id}.jsonl").read_bytes() == pending_bytes
    assert "not moved" in out.getvalue() and stay.job_id in out.getvalue()


def test_the_spool_command_has_no_delete_path():
    tree = ast.parse(Path(spool_cmd.__file__).read_text())
    called = {
        (
            n.func.attr
            if isinstance(n.func, ast.Attribute)
            else getattr(n.func, "id", "")
        )
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
    }
    assert not called & {"unlink", "remove", "rmtree", "rmdir"}


def test_spool_help_lists_retry_and_spool_root(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["spool", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--retry" in out and "--spool-root" in out
    assert "--clear" not in out and "--delete" not in out
