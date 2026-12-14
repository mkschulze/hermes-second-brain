"""The RC-bump runbook keeps its order: export before any pin or container change, restore after the switch."""

from pathlib import Path

RUNBOOK = Path(__file__).resolve().parents[2] / "docs" / "runbooks" / "rc-bump.md"


def test_export_comes_before_any_change_and_restore_after_the_switch():
    text = RUNBOOK.read_text()
    export = text.index("uv run brain export --all")
    assert export < text.index("versions.toml")
    assert export < text.index("docker compose down")
    assert text.index("brain restore") > text.index("docker compose down")
    assert "uv run pytest -m rehearsal" in text


def test_recall_policy_and_shape_tests_are_must_pass_after_the_switch():
    text = RUNBOOK.read_text()
    switch = text.index("docker compose down")
    for name in (
        "tests/integration/test_recall_policy.py",
        "tests/integration/test_recall_shapes.py",
    ):
        assert text.index(name) > switch
    assert "roll back" in text
