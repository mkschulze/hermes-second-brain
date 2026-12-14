"""Structure rules of the package, checked on the source tree."""

import ast
from pathlib import Path

_PKG = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"
_LIFECYCLE = Path("adapters/typedb/lifecycle.py")


def _sources():
    for path in sorted(_PKG.rglob("*.py")):
        yield path.relative_to(_PKG), path.read_text()


def test_only_lifecycle_creates_databases():
    offenders = [
        f"{rel}:{n}"
        for rel, text in _sources()
        if rel != _LIFECYCLE
        for n, line in enumerate(text.splitlines(), 1)
        if "databases.create" in line or "import_from_file" in line
    ]
    assert offenders == []
    assert "databases.create" in (_PKG / _LIFECYCLE).read_text()  # not vacuous


def test_only_adapter_and_infra_import_the_driver():
    offenders = []
    for rel, text in _sources():
        if rel.parts[0] in ("infra",) or rel.parts[:2] == ("adapters", "typedb"):
            continue
        for node in ast.walk(ast.parse(text)):
            names = []
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            offenders += [
                f"{rel}:{node.lineno}"
                for n in names
                if n == "typedb" or n.startswith("typedb.")
            ]
    assert offenders == []
