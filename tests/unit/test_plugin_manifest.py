"""The Hermes install contract (D-01): plugin.yaml agrees with pyproject, register() is literal, only hermes_plugin imports Hermes (D-13)."""

import ast
import tomllib
from pathlib import Path

from ruamel.yaml import YAML

_ROOT = Path(__file__).resolve().parents[2]
_PKG = _ROOT / "src" / "typedb_brain"
_HERMES_TOP_LEVEL = {
    "agent",
    "hermes_cli",
    "plugins",
    "session_rules",
    "hermes_constants",
    "hermes",
    "run_agent",
}


def _manifest() -> dict:
    return YAML(typ="safe").load((_PKG / "plugin.yaml").read_text())


def _project() -> dict:
    return tomllib.loads((_ROOT / "pyproject.toml").read_text())["project"]


def test_manifest_agrees_with_pyproject():
    manifest, project = _manifest(), _project()
    assert manifest["name"] == "typedb_brain"
    assert manifest["version"] == project["version"]
    assert manifest["description"] == project["description"]
    assert manifest["requires_hermes"] == ">=1.0.2"
    assert sorted(manifest["pip_dependencies"]) == sorted(project["dependencies"])


def test_register_makes_the_literal_call_and_imports_hermes_plugin_lazily():
    tree = ast.parse((_PKG / "__init__.py").read_text())
    register = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "register"
    )
    assert any(
        isinstance(n, ast.Call)
        and getattr(n.func, "attr", None) == "register_memory_provider"
        for n in ast.walk(register)
    )
    # no module-level import at all, so importing the package needs no Hermes
    assert [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)] == []


def test_only_hermes_plugin_imports_hermes():
    offenders = []
    for path in _PKG.rglob("*.py"):
        if path.relative_to(_PKG) == Path("hermes_plugin.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            offenders += [
                f"{path.relative_to(_PKG)}:{node.lineno}"
                for n in names
                if n.split(".")[0] in _HERMES_TOP_LEVEL
            ]
    assert offenders == []
