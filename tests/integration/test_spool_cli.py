"""brain spool --retry against the live server, test_ databases and tmp_path only (H-4, A-1)."""

import pytest
from conftest import TEST_NAMING
from past_filter import write_spool_fixture

from typedb_brain import cli
from typedb_brain.core.identifiers import ExtractionState
from typedb_brain.extraction.spool import Spool, scan_files

pytestmark = pytest.mark.integration

BATCHES = (
    "match $b isa extraction_batch, has batch_key $k, has extraction_state $s, "
    "has extraction_attempts $a, has extraction_version $v; select $k, $s, $a, $v;"
)


def test_retry_resets_a_failed_batch_and_moves_the_job_back(
    repo, db, project_slug, settings, tmp_path, capsys
):
    # a failed job of this project, written by the fixture helper, then moved the way the worker does it
    files = write_spool_fixture(tmp_path, project_slug, "irrelevant-value")
    failed = files["failed"]
    job_id = failed.stem
    assert repo.mark_batch(
        job_id, "s1", state=ExtractionState.FAILED, attempts=5, version="extract_v1"
    )
    assert db.read(BATCHES) == [{"k": job_id, "s": "failed", "a": 5, "v": "extract_v1"}]
    before = len(scan_files(tmp_path))

    code = cli.main(
        ["spool", project_slug, "--spool-root", str(tmp_path), "--retry"],
        naming=TEST_NAMING,
        settings=settings,
    )

    out = capsys.readouterr().out
    assert code == 0, out
    assert "requeued 1" in out
    assert db.read(BATCHES) == [
        {"k": job_id, "s": "pending", "a": 0, "v": "extract_v1"}
    ]
    assert (tmp_path / "jobs" / failed.name).exists() and not failed.exists()
    assert Spool(tmp_path).load(job_id) is not None
    assert len(scan_files(tmp_path)) == before


def test_listing_works_without_settings(tmp_path, capsys, monkeypatch):
    for var in (
        "TYPEDB_BRAIN_ADDRESS",
        "TYPEDB_BRAIN_USERNAME",
        "TYPEDB_BRAIN_PASSWORD",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    assert cli.main(["spool", "p", "--spool-root", str(tmp_path / "none")]) == 0
    assert "jobs 0, failed 0" in capsys.readouterr().out
