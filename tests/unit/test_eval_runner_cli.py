"""The runner can run the dev set and nothing else (D-21, T-03-29)."""

import ast
from pathlib import Path

import pytest

from eval import runner

SOURCE = Path(runner.__file__)


@pytest.fixture
def no_connect(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("connect must not be called")

    monkeypatch.setattr(runner, "connect", boom)


@pytest.mark.parametrize("value", ["heldout", "test", "Dev", ""])
def test_runner_rejects_every_set_but_dev(value, no_connect, tmp_path):
    with pytest.raises(SystemExit) as exc:
        runner.main(["--set", value, "--out", str(tmp_path / "x.json")])
    assert exc.value.code == 2


def test_runner_has_no_heldout_path():
    tree = ast.parse(SOURCE.read_text("utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("eval.heldout")
            assert "heldout" not in (node.module or "").split(".")[-1]
        if isinstance(node, ast.Import):
            assert not any("heldout" in a.name for a in node.names)
        if isinstance(node, ast.alias):
            assert "load_heldout" not in node.name
        if isinstance(node, ast.Name | ast.Attribute):
            assert "load_heldout" not in getattr(node, "id", getattr(node, "attr", ""))
    (action,) = (a for a in runner._parser()._actions if a.dest == "which")
    assert tuple(action.choices) == ("dev",)
