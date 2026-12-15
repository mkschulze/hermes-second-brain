"""Locate the pinned Hermes checkout (scripts/hermes-ref-up) for the hermes and hermes_e2e tiers."""

import os
import subprocess
import tomllib
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def pinned_commit() -> str:
    return tomllib.loads((_ROOT / "versions.toml").read_text())["hermes"]["commit"]


def ref_dir() -> Path:
    """HERMES_REF (advisory runs), else this checkout's clone, else the main checkout's (git worktrees share one)."""
    if env := os.environ.get("HERMES_REF"):
        return Path(env)
    local = _ROOT / ".hermes-ref"
    if local.exists():
        return local
    out = subprocess.run(
        [
            "git",
            "-C",
            str(_ROOT),
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    common = (
        Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None
    )
    return common.parent / ".hermes-ref" if common and common.name == ".git" else local


def ref_python(ref: Path) -> Path:
    return ref / ".venv" / "bin" / "python"
