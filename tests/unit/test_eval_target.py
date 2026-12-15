"""The heldout target cannot drift from the untuned first dev baseline it cites (D-07, EVAL-02)."""

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = tomllib.loads((ROOT / "eval" / "target.toml").read_text("utf-8"))


def _baseline() -> dict:
    return json.loads((ROOT / TARGET["target"]["baseline_file"]).read_text("utf-8"))


def test_target_matches_its_baseline():
    t, b = TARGET["target"], _baseline()
    hit5 = b["metrics"]["overall"]["hit@5"]["value"]
    assert t["baseline"] == hit5
    assert t["value"] == round(max(0.0, hit5 - 0.10), 4)
    assert t["embedder"] == b["embedder"]["model_id"]
    assert b["set"] == "dev"
    inv = TARGET["invariants"]
    assert inv["stale_leak"] == b["metrics"]["overall"]["stale_leak"]["value"] == 0
    assert inv["cross_project_leaks"] == b["canary"]["leaks"] == 0
    assert b["canary"]["control_ok"] is True


def test_target_invariants():
    assert TARGET["target"]["metric"] == "hit@5"
    assert TARGET["invariants"]["stale_leak"] == 0
    assert TARGET["invariants"]["cross_project_leaks"] == 0
    assert ">=" in TARGET["target"]["rule"]
