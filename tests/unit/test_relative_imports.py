"""Hermes loads src/typedb_brain/ under another module name, so the package must import itself relatively."""

import ast
from pathlib import Path

_PKG = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"


def test_package_never_imports_itself_absolutely():
    offenders = []
    for path in _PKG.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            names = []
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            offenders += [
                f"{path.relative_to(_PKG)}:{node.lineno}"
                for n in names
                if n == "typedb_brain" or n.startswith("typedb_brain.")
            ]
    assert offenders == []
