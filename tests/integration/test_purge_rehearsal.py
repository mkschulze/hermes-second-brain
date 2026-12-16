"""The D-05 purge rehearsal: after brain purge no copy of the value is left on disk or in the server log (STOR-08).

TypeDB splits strings across storage key segments (research P10), so a grep for the whole value can
report clean while residue exists. Every check here searches each 8-character window of the value, at
stride 1, and the same search must FIND the value before the purge (the control), or a clean result
after it would prove nothing. Test_ database and tmp_path only; the shared brain container is read with
`docker exec grep` and `docker logs`, never stopped, paused or reconfigured.
"""

import subprocess
from pathlib import Path

import pytest
from compression import zstd
from conftest import TEST_NAMING
from past_filter import (
    past_the_filter,
    seed_incident,
    write_foreign_export,
    write_spool_fixture,
)
from secret_corpus import ANT, leaked

from typedb_brain import cli
from typedb_brain.cli import purge as purge_cmd

pytestmark = pytest.mark.integration

VALUE = ANT
CONTAINER = "hermes-brain-typedb"
DATA_DIR = "/var/lib/typedb/data/"
WINDOW = 8


def windows(value: str) -> list[str]:
    """Every WINDOW-character slice of value at stride 1; the whole value when it is shorter."""
    if len(value) <= WINDOW:
        return [value]
    return list(
        dict.fromkeys(value[i : i + WINDOW] for i in range(len(value) - WINDOW + 1))
    )


def container_grep(db_name: str, patterns: list[str]) -> int:
    """grep return code for the patterns over the database directory inside the container.

    0 = some file holds a window, 1 = none does, 2 = grep itself failed (the caller fails the test).
    """
    assert db_name.startswith("test_"), "the rehearsal only touches test_ databases"
    done = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            CONTAINER,
            "grep",
            "-rlaF",
            "-f",
            "-",
            DATA_DIR + db_name,
        ],
        input="\n".join(patterns),
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode not in (0, 1):
        pytest.fail(
            f"grep failed in the container (code {done.returncode}): {done.stderr}"
        )
    return done.returncode


def _bytes(path: Path) -> bytes:
    """File content as stored; the native snapshot is zstd-compressed, so it is decompressed first."""
    data = path.read_bytes()
    return zstd.decompress(data) if path.suffix == ".typedb" else data


def holds_window(data: bytes, wins: list[str]) -> bool:
    low = data.lower()
    return any(w.lower().encode() in low for w in wins)


def files_with_window(root: Path, wins: list[str]) -> list[Path]:
    return sorted(
        p for p in root.rglob("*") if p.is_file() and holds_window(_bytes(p), wins)
    )


def server_log() -> bytes:
    done = subprocess.run(
        ["docker", "logs", CONTAINER], capture_output=True, check=False
    )
    return done.stdout + done.stderr


def exports_of(root: Path, db_name: str) -> list[Path]:
    return sorted(d for d in root.iterdir() if d.name.startswith(db_name + "-"))


def test_purge_rehearsal_leaves_no_residue(
    settings, db, repo, project_slug, tmp_path, capsys, monkeypatch
):
    slug = project_slug
    db_name = TEST_NAMING.db_name(slug)
    assert db_name.startswith("test_")
    wins = windows(VALUE)
    assert (
        len(wins) > 50
    )  # a long value: many windows, so a split cannot hide all of them
    exports, spool = tmp_path / "exports", tmp_path / "spool"
    past_the_filter(monkeypatch)

    def export() -> set[Path]:
        code = cli.main(
            ["export", slug, "--out", str(exports)],
            naming=TEST_NAMING,
            settings=settings,
        )
        assert code == 0
        return set(exports.iterdir())

    def audit() -> int:
        code = cli.main(["audit-secrets", slug], naming=TEST_NAMING, settings=settings)
        captured = capsys.readouterr()
        assert not leaked(captured.out + captured.err, VALUE)
        return code

    older = export()  # before the value existed
    seed_incident(repo, VALUE)
    (holding_dir,) = export() - older  # the value is in it
    foreign = write_foreign_export(exports, VALUE)
    files = write_spool_fixture(spool, slug, VALUE)
    capsys.readouterr()

    # control: the checks below must see the value before the purge
    assert audit() == 1
    assert container_grep(db_name, wins) == 0, (
        "control: the value is not in the database files"
    )
    assert holds_window(_bytes(holding_dir / "data.jsonl"), wins)
    assert purge_cmd.file_contains(holding_dir / "data.jsonl", VALUE)
    for key in ("job", "other", "failed", "tmp"):
        assert purge_cmd.file_contains(files[key], VALUE), key
    assert not purge_cmd.file_contains(files["clean"], VALUE)

    code = cli.main(
        ["purge", slug, "--export-root", str(exports), "--spool-root", str(spool)],
        naming=TEST_NAMING,
        settings=settings,
        secret_fn=lambda prompt: VALUE,
        input_fn=lambda prompt: slug,
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert not leaked(captured.out + captured.err, VALUE)

    assert audit() == 0
    assert container_grep(db_name, wins) == 1, (
        "a window of the value is left in the database files"
    )
    mine = exports_of(exports, db_name)
    (new_dir,) = set(mine) - older  # the clean export of this purge
    assert (new_dir / "data.typedb").is_file()
    assert files_with_window(new_dir, wins) == []
    assert files_with_window(spool, wins) == []
    # every remaining export of this project; the other project's export is reported, never touched
    assert [p for d in mine for p in files_with_window(d, wins)] == []
    assert foreign.exists() and holds_window(_bytes(foreign / "data.jsonl"), wins)
    assert not holds_window(server_log(), wins), (
        "a window of the value is in the server log"
    )
