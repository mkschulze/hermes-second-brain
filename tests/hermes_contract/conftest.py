"""Contract tier: the pinned Hermes checkout on sys.path, and a scratch HOME so nothing touches ~/.hermes."""

import os
import subprocess
import sys
import types
from pathlib import Path

import pytest
from hermes_ref import pinned_commit, ref_dir

_SRC = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"


@pytest.fixture(scope="session")
def hermes_src():
    ref = ref_dir()
    if not ref.is_dir():
        pytest.fail(
            f"Hermes reference checkout missing at {ref}: run scripts/hermes-ref-up",
            pytrace=False,
        )
    if not os.environ.get(
        "HERMES_REF"
    ):  # an override is an advisory run against another SHA
        head = subprocess.run(
            ["git", "-C", str(ref), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if head != pinned_commit():
            pytest.fail(
                f"{ref} is at {head or 'no commit'}, pinned {pinned_commit()}: run scripts/hermes-ref-up",
                pytrace=False,
            )
    # appended, never inserted at 0: Hermes ships a top-level tests package that would shadow ours
    sys.path.append(str(ref))
    try:
        import dotenv  # noqa: F401
    except ImportError:
        # hermes_cli.env_loader imports dotenv only as an install sentinel (its parser is its own);
        # a stub keeps python-dotenv, a package nobody approved here, out of the dev dependencies
        sys.modules["dotenv"] = types.ModuleType("dotenv")
    return ref


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    home, hermes_home = tmp_path / "home", tmp_path / "hermes-home"
    home.mkdir()
    hermes_home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    for name in [n for n in os.environ if n.startswith("TYPEDB_BRAIN_")]:
        monkeypatch.delenv(name)
    assert Path(os.environ["HERMES_HOME"]).resolve().is_relative_to(tmp_path.resolve())
    return hermes_home


@pytest.fixture
def plugin_home(scratch_home):
    """$HERMES_HOME/plugins/typedb_brain -> this checkout's src/typedb_brain (the dev loop of D-01)."""
    plugins = scratch_home / "plugins"
    plugins.mkdir()
    (plugins / "typedb_brain").symlink_to(_SRC)
    return scratch_home
