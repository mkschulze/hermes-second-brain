"""The heldout seal and its refusing loader. Only tmp_path files; the real heldout is never touched."""

import copy
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from eval import fixtures, heldout
from eval.heldout import HeldoutRefused

SAMPLE = Path(__file__).parent.parent / "data" / "eval_sample.jsonl"
REPO = Path(__file__).parent.parent.parent


@pytest.fixture
def sealed(tmp_path):
    """A strict-mode copy of the sample plus its manifest."""
    d = tmp_path / "heldout"
    d.mkdir(mode=0o700)
    d.chmod(0o700)
    f = d / "heldout-v1.jsonl"
    f.write_bytes(SAMPLE.read_bytes())
    f.chmod(0o600)
    manifest = tmp_path / "MANIFEST.json"
    heldout.seal(f, manifest, authored=date(2026, 12, 15))
    return f, manifest


def test_seal_writes_the_manifest(sealed):
    _, manifest = sealed
    m = json.loads(manifest.read_text())
    assert m["format"] == "typedb-brain-heldout-manifest/1"
    assert m["file"] == "heldout-v1.jsonl"
    assert len(m["sha256"]) == 64
    assert m["authored"] == "2026-12-15"
    assert m["queries"] == 9
    assert m["per_category"]["negative"] == 2
    assert m["negative"] == {"offdomain": 1, "near": 1}
    assert m["clusters"] == ["s-off", "s01", "s02"]
    assert heldout.check_manifest(m) == []


def test_seal_refuses_loose_modes(sealed, tmp_path):
    f, manifest = sealed
    f.chmod(0o644)
    with pytest.raises(HeldoutRefused):
        heldout.seal(f, manifest, authored=date(2026, 12, 15))
    f.chmod(0o600)
    f.parent.chmod(0o755)
    with pytest.raises(HeldoutRefused):
        heldout.seal(f, manifest, authored=date(2026, 12, 15))
    f.parent.chmod(0o700)


def test_seal_refuses_an_invalid_fixture(sealed):
    f, manifest = sealed
    f.write_text(f.read_text().replace('"gold": ["s01-n1"]', '"gold": ["zz-n9"]', 1))
    with pytest.raises(ValueError):
        heldout.seal(f, manifest, authored=date(2026, 12, 15))


def test_check_manifest_problems(sealed):
    good = json.loads(sealed[1].read_text())
    assert heldout.check_manifest(good) == []

    def broken(edit):
        m = copy.deepcopy(good)
        edit(m)
        return heldout.check_manifest(m)

    assert len(broken(lambda m: m.pop("sha256"))) == 1
    assert len(broken(lambda m: m.update(sha256="z" * 64))) == 1
    assert len(broken(lambda m: m.update(sha256="A" * 64))) == 1
    assert len(broken(lambda m: m.update(queries=10))) == 1
    assert len(broken(lambda m: m["negative"].update(near=0))) == 1
    assert len(broken(lambda m: m.update(clusters=["s02", "s01"]))) == 1
    assert heldout.check_manifest([]) == ["manifest is not an object"]


def test_load_refuses_without_confirm(sealed):
    f, manifest = sealed
    with pytest.raises(HeldoutRefused) as e:
        heldout.load_heldout(f, manifest, confirm=False)
    assert "confirm=True" in str(e.value)
    assert "--confirm-heldout" not in str(e.value)
    with pytest.raises(HeldoutRefused):
        heldout.load_heldout(f, manifest)
    with pytest.raises(HeldoutRefused):
        heldout.load_heldout(
            f, manifest, confirm="yes"
        )  # only the keyword value True counts


def test_load_refuses_a_changed_byte(sealed):
    f, manifest = sealed
    data = bytearray(f.read_bytes())
    data[-3] ^= 0x01
    f.write_bytes(bytes(data))
    with pytest.raises(HeldoutRefused, match="sha256"):
        heldout.load_heldout(f, manifest, confirm=True)


def test_load_refuses_loose_modes(sealed):
    f, manifest = sealed
    f.chmod(0o644)
    with pytest.raises(HeldoutRefused, match="accessible"):
        heldout.load_heldout(f, manifest, confirm=True)
    f.chmod(0o600)
    f.parent.chmod(0o750)
    with pytest.raises(HeldoutRefused, match="accessible"):
        heldout.load_heldout(f, manifest, confirm=True)
    f.parent.chmod(0o700)


def test_load_refuses_a_missing_or_malformed_manifest(sealed, tmp_path):
    f, manifest = sealed
    with pytest.raises(HeldoutRefused):
        heldout.load_heldout(f, tmp_path / "none.json", confirm=True)
    manifest.write_text("{}")
    with pytest.raises(HeldoutRefused, match="malformed"):
        heldout.load_heldout(f, manifest, confirm=True)


def test_load_with_everything_in_order_returns_the_dataset(sealed):
    f, manifest = sealed
    ds = heldout.load_heldout(f, manifest, confirm=True)
    assert isinstance(ds, fixtures.Dataset) and len(ds.queries) == 9


def test_the_real_heldout_path_is_out_of_tree():
    assert heldout.heldout_path().parts[-3:] == (
        "typedb_brain",
        "heldout",
        "heldout-v1.jsonl",
    )
    assert REPO not in heldout.heldout_path().parents
    assert heldout.MANIFEST_PATH == REPO / "eval" / "heldout" / "MANIFEST.json"


def test_cli_check_manifest_reads_only_the_manifest(tmp_path, sealed):
    env = {**os.environ, "PYTHONWARNINGS": "ignore"}

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "eval.heldout", *args],
            cwd=REPO,
            env=env,
            capture_output=True,
            check=False,
            text=True,
        )

    missing = run("check-manifest", "--manifest", str(tmp_path / "none.json"))
    assert missing.returncode == 1 and "no manifest" in missing.stderr
    ok = run("check-manifest", "--manifest", str(sealed[1]))
    assert ok.returncode == 0, ok.stderr
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    assert run("check-manifest", "--manifest", str(bad)).returncode == 1


def test_cli_seal(tmp_path, sealed, capsys):
    f, _ = sealed
    out = tmp_path / "m2.json"
    assert (
        heldout.main(
            ["seal", str(f), "--manifest", str(out), "--authored", "2026-12-15"]
        )
        == 0
    )
    assert json.loads(out.read_text())["queries"] == 9
    f.chmod(0o644)
    assert heldout.main(["seal", str(f), "--manifest", str(out)]) == 1
    assert "accessible" in capsys.readouterr().err


def test_load_parses_the_bytes_it_verified(sealed, monkeypatch):
    """A file swapped after the first read must not reach the parser (WR-03)."""
    f, manifest = sealed
    original, real_read = f.read_bytes(), Path.read_bytes
    reads = []

    def swapping(self):
        data = real_read(self)
        if self == f:
            reads.append(1)
            f.write_bytes(b"swapped\n")
        return data

    monkeypatch.setattr(Path, "read_bytes", swapping)
    ds = heldout.load_heldout(f, manifest, confirm=True)
    assert len(reads) == 1
    assert len(ds.queries) == 9
    monkeypatch.undo()
    assert f.read_bytes() == b"swapped\n" != original
