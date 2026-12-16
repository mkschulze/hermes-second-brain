"""The heldout gate end to end on a sealed copy of the sample: real eval database, run log, result file (EVAL-03)."""

import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest
from conftest import TEST_EMBEDDING
from fake_embedder import FakeEmbedder

from eval import heldout, heldout_gate
from eval.cache import EmbeddingCache
from typedb_brain.core.recall import RecallConfig

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).parent.parent / "data" / "eval_sample.jsonl"


def test_confirmed_run_on_a_sealed_sample(driver, tmp_path):
    d = tmp_path / "heldout"
    d.mkdir(mode=0o700)
    d.chmod(0o700)
    f = d / "heldout-v1.jsonl"
    f.write_bytes(SAMPLE.read_bytes())
    f.chmod(0o600)
    manifest = tmp_path / "MANIFEST.json"
    heldout.seal(f, manifest, authored=date(2026, 12, 15))
    embedder = FakeEmbedder(TEST_EMBEDDING)
    embedder.load()
    config = RecallConfig()
    before = {n.name for n in driver.databases.all() if n.name.startswith("test_eval")}
    code = heldout_gate.run_gate(
        driver,
        embedder,
        embedding=TEST_EMBEDDING,
        config=config,
        heldout_file=f,
        manifest_path=manifest,
        dev={"config": dataclasses.asdict(config)},
        target=0.0,
        again=False,
        results_dir=tmp_path / "results",
        background=50,
        cache=EmbeddingCache(
            tmp_path / "cache",
            model_id=embedder.model_id,
            prefix_fp=embedder.prefix_fingerprint,
        ),
    )
    assert code == 0
    (out,) = (tmp_path / "results").glob("heldout-*.json")
    r = json.loads(out.read_text())
    assert r["set"] == "heldout"
    assert r["gate"]["verdict"] == "pass" and r["canary"]["leaks"] == 0
    events = [
        json.loads(x)["event"]
        for x in heldout_gate.runs_path(f).read_text().splitlines()
    ]
    assert events == ["started", "finished"]
    assert {
        n.name for n in driver.databases.all() if n.name.startswith("test_eval")
    } == before
