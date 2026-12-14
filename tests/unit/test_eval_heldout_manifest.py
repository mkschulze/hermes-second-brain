"""The committed heldout manifest is well formed and disjoint from dev; no tracked file holds the heldout (D-21).

None of these tests opens the heldout plaintext: the manifest is the only heldout artefact in the repository.
"""

import hashlib
import json
import subprocess
from pathlib import Path

from eval import fixtures, heldout

ROOT = Path(__file__).resolve().parents[2]
DEV_DIR = ROOT / "eval" / "fixtures" / "dev"
MANIFEST = json.loads(heldout.MANIFEST_PATH.read_text("utf-8"))


def test_manifest_is_well_formed():
    assert heldout.check_manifest(MANIFEST) == []
    assert MANIFEST["format"] == "typedb-brain-heldout-manifest/1"
    assert MANIFEST["file"] == "heldout-v1.jsonl"
    assert len(MANIFEST["sha256"]) == 64
    assert MANIFEST["sha256"] == MANIFEST["sha256"].lower()


def test_manifest_category_plan():
    assert MANIFEST["queries"] == 80
    assert MANIFEST["per_category"] == dict.fromkeys(fixtures.CATEGORIES, 10)
    assert MANIFEST["negative"] == {"offdomain": 5, "near": 5}


def test_heldout_clusters_are_disjoint_from_dev():
    dev = fixtures.load(sorted(DEV_DIR.glob("*.jsonl")))
    assert dev.clusters  # an empty dev set would make the check below vacuous
    assert not set(MANIFEST["clusters"]) & {c.id for c in dev.clusters}


def test_no_repository_file_has_the_heldout_hash():
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.split(b"\0")
    hashes = {
        hashlib.sha256(p.read_bytes()).hexdigest()
        for name in listed
        if name and (p := ROOT / name.decode()).is_file()
    }
    assert MANIFEST["sha256"] not in hashes
