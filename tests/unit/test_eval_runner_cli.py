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


def test_parse_set_config_overrides_fields():
    cfg = runner.parse_set_config(["hop_decay=0.4", "w_concept=1.5", "expansion=false"])
    assert (cfg.hop_decay, cfg.w_concept, cfg.expansion) == (0.4, 1.5, False)
    assert cfg.floor == runner.RecallConfig().floor
    base = runner.RecallConfig(floor=0.5, floor_low=0.4)
    assert runner.parse_set_config(["rrf_k=30"], base).floor == 0.5


@pytest.mark.parametrize(
    ("item", "key"),
    [
        ("nope=1", "nope"),
        ("floor=abc", "floor"),
        ("floor=2", "floor"),
        ("rrf_k=1.5", "rrf_k"),
        ("expansion=maybe", "expansion"),
        ("floor", "floor"),
    ],
)
def test_parse_set_config_rejects_bad_items(item, key):
    with pytest.raises(ValueError, match=key):
        runner.parse_set_config([item])


def test_cli_rejects_a_bad_set_config(no_connect, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        runner.main(
            ["--set", "dev", "--out", str(tmp_path / "x.json"), "--set-config", "x=1"]
        )
    assert exc.value.code == 2
    assert "x" in capsys.readouterr().err
