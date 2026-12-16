"""The heldout gate: report without the flag, logged confirmed run, refusals (EVAL-03). tmp_path copies only."""

import copy
import dataclasses
import json
import stat
from datetime import date
from pathlib import Path

import pytest

from eval import heldout, heldout_gate
from typedb_brain.core.recall import RecallConfig

SAMPLE = Path(__file__).parent.parent / "data" / "eval_sample.jsonl"
DEV = json.loads(heldout_gate.DEV_RESULT.read_text("utf-8"))


@pytest.fixture
def sealed(tmp_path):
    d = tmp_path / "heldout"
    d.mkdir(mode=0o700)
    d.chmod(0o700)
    f = d / "heldout-v1.jsonl"
    f.write_bytes(SAMPLE.read_bytes())
    f.chmod(0o600)
    manifest = tmp_path / "MANIFEST.json"
    heldout.seal(f, manifest, authored=date(2026, 12, 15))
    return f, manifest


def _result(hit5=0.9, stale=0.0, leaks=0):
    return {
        "metrics": {
            "overall": {"hit@5": {"value": hit5}, "stale_leak": {"value": stale}}
        },
        "canary": {"leaks": leaks},
        "fixtures": {"files": ["x"]},
    }


def _gate(
    sealed, tmp_path, monkeypatch, result, *, target=0.7163, again=False, config=None
):
    f, manifest = sealed

    def run_eval(*a, **k):
        if isinstance(result, Exception):
            raise result
        return copy.deepcopy(result)

    monkeypatch.setattr(heldout_gate.runner, "run_eval", run_eval)
    config = config or RecallConfig.for_model("google/embeddinggemma-300m")
    return heldout_gate.run_gate(
        None,
        None,
        embedding=None,
        config=config,
        heldout_file=f,
        manifest_path=manifest,
        dev=DEV,
        target=target,
        again=again,
        results_dir=tmp_path / "results",
    )


def _log(sealed):
    return heldout_gate.runs_path(sealed[0])


def test_report_without_the_flag_reads_no_plaintext_and_writes_nothing(
    sealed, monkeypatch, capsys
):
    f, manifest = sealed

    def boom(*a, **k):
        raise AssertionError("the report must not load the heldout")

    monkeypatch.setattr(heldout, "load_heldout", boom)
    code = heldout_gate.main(
        [
            "--dev-result",
            str(heldout_gate.DEV_RESULT),
            "--heldout",
            str(f),
            "--manifest",
            str(manifest),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    needles = [
        "0.8265",
        "0.7163",
        "paraphrase 0.5714",
        "gated 0.7143",
        "anaphora 0.7857",
    ]
    pos = [out.index(n) for n in needles]
    assert pos == sorted(pos)
    for line in (
        "config matches the dev result: yes",
        "prior runs: 0",
        "predicted: pass",
    ):
        assert line in out
    assert not _log(sealed).exists()


def test_weakest_orders_ties_by_name():
    dev = copy.deepcopy(DEV)
    for c, v in (("direct", 0.5), ("anaphora", 0.5), ("gated", 0.5), ("multihop", 0.9)):
        dev["metrics"][c]["hit@5"]["value"] = v
    assert [n for n, _ in heldout_gate.weakest(dev, 3)] == [
        "anaphora",
        "direct",
        "gated",
    ]


def test_predict():
    def dev(point, low, stale=0.0, leaks=0):
        d = copy.deepcopy(DEV)
        d["metrics"]["overall"]["hit@5"].update(value=point, interval=[low, 1.0])
        d["metrics"]["overall"]["stale_leak"]["value"] = stale
        d["canary"]["leaks"] = leaks
        return d

    assert heldout_gate.predict(dev(0.8, 0.72), 0.7163) == "pass"
    assert heldout_gate.predict(dev(0.8, 0.70), 0.7163) == "uncertain"
    assert heldout_gate.predict(dev(0.7, 0.6), 0.7163) == "fail"
    assert heldout_gate.predict(dev(0.9, 0.8, stale=0.01), 0.7163) == "fail"
    assert heldout_gate.predict(dev(0.9, 0.8, leaks=1), 0.7163) == "fail"


@pytest.mark.parametrize(
    ("hit5", "stale", "leaks", "code", "verdict"),
    [
        (0.7163, 0.0, 0, 0, "pass"),  # equal to the target passes
        (0.7162, 0.0, 0, 1, "fail"),  # 0.0001 below fails
        (0.9, 0.01, 0, 1, "fail"),
        (0.9, 0.0, 1, 1, "fail"),
    ],
)
def test_verdict_boundary(
    sealed, tmp_path, monkeypatch, hit5, stale, leaks, code, verdict
):
    assert _gate(sealed, tmp_path, monkeypatch, _result(hit5, stale, leaks)) == code
    lines = [json.loads(x) for x in _log(sealed).read_text().splitlines()]
    assert [r["event"] for r in lines] == ["started", "finished"]
    assert lines[1]["verdict"] == verdict
    assert stat.S_IMODE(_log(sealed).stat().st_mode) == 0o600
    (out,) = (tmp_path / "results").glob("heldout-*.json")
    r = json.loads(out.read_text())
    assert r["set"] == "heldout" and r["gate"]["verdict"] == verdict
    assert (
        r["fixtures"]["manifest_sha256"] == json.loads(sealed[1].read_text())["sha256"]
    )


def test_second_run_needs_again(sealed, tmp_path, monkeypatch):
    assert _gate(sealed, tmp_path, monkeypatch, _result()) == 0
    before = _log(sealed).read_text()
    assert _gate(sealed, tmp_path, monkeypatch, _result()) == 1
    assert _log(sealed).read_text() == before
    assert _gate(sealed, tmp_path, monkeypatch, _result(), again=True) == 0
    after = _log(sealed).read_text().splitlines()
    assert len(after) == 4 and "\n".join(after[:2]) + "\n" == before


def test_a_crash_appends_failed_and_a_failed_run_does_not_block(
    sealed, tmp_path, monkeypatch
):
    assert _gate(sealed, tmp_path, monkeypatch, RuntimeError("boom")) == 1
    events = [json.loads(x)["event"] for x in _log(sealed).read_text().splitlines()]
    assert events == ["started", "failed"]
    assert not (tmp_path / "results").exists()
    assert _gate(sealed, tmp_path, monkeypatch, _result()) == 0


def test_config_mismatch_refuses_before_anything_is_appended(
    sealed, tmp_path, monkeypatch
):
    other = dataclasses.replace(
        RecallConfig.for_model("google/embeddinggemma-300m"), floor=0.5
    )
    assert _gate(sealed, tmp_path, monkeypatch, _result(), config=other) == 1
    assert not _log(sealed).exists()


def test_missing_dev_result_names_the_file(sealed, tmp_path, capsys):
    f, manifest = sealed
    missing = tmp_path / "nope.json"
    assert (
        heldout_gate.main(
            [
                "--dev-result",
                str(missing),
                "--heldout",
                str(f),
                "--manifest",
                str(manifest),
            ]
        )
        == 1
    )
    assert str(missing) in capsys.readouterr().err


def test_missing_runs_is_zero_prior_runs(tmp_path):
    assert heldout_gate.prior_runs(tmp_path / "runs.jsonl") == []


@pytest.mark.parametrize("dirty", [True, False, None])
def test_the_run_records_whether_the_tree_was_dirty(
    sealed, tmp_path, monkeypatch, dirty
):
    monkeypatch.setattr(heldout_gate, "_dirty", lambda: dirty)
    assert _gate(sealed, tmp_path, monkeypatch, _result()) == 0
    started, finished = (json.loads(x) for x in _log(sealed).read_text().splitlines())
    assert started["dirty"] is dirty and finished["dirty"] is dirty
    (out,) = (tmp_path / "results").glob("heldout-*.json")
    assert json.loads(out.read_text())["gate"]["dirty"] is dirty
