"""One eval run end to end on the sample fixtures: seed, recall, metrics, result schema, cleanup (EVAL-01)."""

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING
from fake_embedder import FakeEmbedder

from eval import runner
from eval.cache import EmbeddingCache
from eval.fixtures import load
from eval.metrics import METRIC_LINES, choose_floor
from typedb_brain.core.recall import RecallConfig, RecallEngine

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).parent.parent / "data" / "eval_sample.jsonl"
BACKGROUND = 50


def _embedder():
    e = FakeEmbedder(TEST_EMBEDDING)
    e.load()
    return e


def _cache(root, embedder):
    return EmbeddingCache(
        root, model_id=embedder.model_id, prefix_fp=embedder.prefix_fingerprint
    )


def _run(driver, root, *, dataset=None, paths=(SAMPLE,), embedder=None, **flags):
    embedder = embedder or _embedder()
    return runner.run_eval(
        driver,
        dataset or load(paths),
        embedder,
        embedding=TEST_EMBEDDING,
        config=RecallConfig(),
        background=BACKGROUND,
        cache=_cache(root, embedder),
        naming=TEST_NAMING,
        fixture_paths=paths,
        **flags,
    )


class Spy:
    """Names of the databases the engine recalled from; `fail` makes recall raise."""

    def __init__(self):
        self.seen: list[str] = []
        self.fail = False


@pytest.fixture
def spy(monkeypatch):
    spy, real = Spy(), RecallEngine.recall

    def recall(self, request):
        spy.seen.append(self._reader.db_name)
        if spy.fail:
            raise RuntimeError("forced engine error")
        return real(self, request)

    monkeypatch.setattr(RecallEngine, "recall", recall)
    return spy


@pytest.fixture(scope="module")
def sample_run(driver, tmp_path_factory):
    return _run(driver, tmp_path_factory.mktemp("cache"))


@pytest.fixture(scope="module")
def flag_run(driver, tmp_path_factory):
    return _run(
        driver, tmp_path_factory.mktemp("cache"), ablation=True, sweep_floors=True
    )


def test_run_eval_on_the_sample(driver, spy, tmp_path):
    ds = load([SAMPLE])
    r = _run(driver, tmp_path)
    assert r["format"] == "typedb-brain-eval/1"
    assert set(r["metrics"]) == set(METRIC_LINES)
    assert [o["query_id"] for o in r["per_query"]] == sorted(q.id for q in ds.queries)
    assert r["db_notes"] == len(ds.notes) + BACKGROUND
    assert r["background"] == BACKGROUND
    assert r["metrics"]["overall"]["hit@5"]["n"] == sum(
        q.category != "negative" for q in ds.queries
    )
    n = len(ds.queries)
    name = spy.seen[0]
    assert spy.seen[:n] == [name] * n  # the dev queries all hit the eval database
    assert (
        len(spy.seen) == 2 * n + 3
    )  # then the canary: one control on A, n + 2 probes on B
    assert spy.seen[n + 1 :] == [name] * (n + 2) and spy.seen[n] != name
    for db in set(spy.seen):
        assert db.startswith("test_") and not driver.databases.contains(db)


def test_database_is_deleted_when_a_query_raises(driver, spy, tmp_path):
    spy.fail = True
    with pytest.raises(RuntimeError, match="forced engine error"):
        _run(driver, tmp_path)
    assert len(spy.seen) == 1
    name = spy.seen[0]
    assert name.startswith("test_") and not driver.databases.contains(name)


def test_dirty_fixture_is_refused_before_any_database(driver, monkeypatch, tmp_path):
    recs = [json.loads(line) for line in SAMPLE.read_text("utf-8").splitlines()]
    note = next(r for r in recs if r["rec"] == "note")
    note["text"] += " key sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE"
    path = tmp_path / "dirty.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in recs), "utf-8")

    def boom(*a, **k):
        raise AssertionError("no database may be created for a dirty fixture")

    monkeypatch.setattr(runner, "create_project_db", boom)
    with pytest.raises(ValueError, match=note["id"]):
        _run(driver, tmp_path, paths=(path,))


def test_non_test_prefix_is_refused(driver, tmp_path):
    with pytest.raises(ValueError, match="test_"):
        runner.run_eval(
            driver,
            load([SAMPLE]),
            _embedder(),
            embedding=TEST_EMBEDDING,
            config=RecallConfig(),
            naming=dataclasses.replace(TEST_NAMING, prefix="hermes_memory_"),
        )


class _Counting:
    """Counts how many document texts reach the wrapped embedder."""

    def __init__(self, inner):
        self.inner, self.documents = inner, 0

    def embed_documents(self, texts):
        self.documents += len(texts)
        return self.inner.embed_documents(texts)


def test_embedding_cache_second_run_computes_nothing(tmp_path):
    inner = _embedder()
    counting = _Counting(inner)
    cache = _cache(tmp_path, inner)
    texts = _clean(["alpha", "beta", "alpha", "gamma"])
    first = cache.embed_documents(counting, texts)
    assert counting.documents == 3  # the duplicate is computed once
    again = _cache(tmp_path, inner)  # a fresh object reads the file from disk
    assert again.embed_documents(counting, texts) == first
    assert counting.documents == 3
    key = hashlib.sha256(
        f"{inner.model_id}|{inner.prefix_fingerprint}|alpha".encode()
    ).hexdigest()
    assert again.key("alpha") == key


def _clean(texts):
    from typedb_brain.core.secrets import SecretFilter

    f = SecretFilter(exact_values=tuple)
    return [f.clean(t) for t in texts]


def test_cli_exits_1_with_the_fetch_command_when_the_model_is_missing(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    model_dir = tmp_path / "no-model"
    code = runner.main(
        [
            "--set",
            "dev",
            "--out",
            str(tmp_path / "o.json"),
            "--model-dir",
            str(model_dir),
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "eval.models fetch" in err and str(model_dir) in err
    assert not (tmp_path / "o.json").exists()
    assert not list(model_dir.rglob("*.onnx*"))  # nothing was downloaded


@pytest.mark.parametrize("forced", [{"leaks": 1}, {"control_ok": False}])
def test_run_eval_raises_on_a_canary_failure(driver, monkeypatch, tmp_path, forced):
    real = runner.run_canary

    def tampered(*args, **kwargs):
        return dataclasses.replace(real(*args, **kwargs), **forced)

    monkeypatch.setattr(runner, "run_canary", tampered)
    with pytest.raises(RuntimeError, match="canary failed"):
        _run(driver, tmp_path)


def test_result_schema_is_pinned(sample_run):
    r = sample_run
    assert set(r) == runner.RESULT_KEYS
    assert not set(r) & runner.OPTIONAL_RESULT_KEYS
    assert set(r["embedder"]) == {
        "model_id",
        "dim",
        "prefix_fingerprint",
        "onnx_sha256",
    }
    assert r["embedder"]["onnx_sha256"] == {}
    assert set(r["typedb"]) == {"image", "digest", "server_version"}
    assert set(r["versions"]) == {"typedb_driver", "fastembed", "onnxruntime"}
    assert set(r["fixtures"]) == {"files", "manifest_sha256"}
    assert r["fixtures"]["files"] == [SAMPLE.as_posix()]
    assert set(r["config"]) == {f.name for f in dataclasses.fields(RecallConfig)}
    assert "floor" in r["config"] and "floor_low" in r["config"]
    assert set(r["metrics"]) == {
        "direct",
        "paraphrase",
        "cross-lingual",
        "anaphora",
        "temporal-current",
        "multihop",
        "gated",
        "negative",
        "negative-offdomain",
        "negative-near",
        "overall",
    }
    assert r["set"] == "dev"
    assert r["clock"] == "2026-12-01T00:00:00Z"
    assert set(r["canary"]) == {"leaks", "queries", "control_ok", "marker_id"}
    assert r["canary"]["leaks"] == 0 and r["canary"]["control_ok"] is True
    assert r["canary"]["queries"] == 2 + len(r["per_query"])
    assert r["schema_version"] >= 1
    json.dumps(r)  # the whole result is JSON


def test_result_schema_with_ablation_and_sweep(flag_run, sample_run):
    r = flag_run
    assert set(r) == runner.RESULT_KEYS | {"variants", "sweep"}
    assert set(r["variants"]) == {"full", "vector", "vector+concept"}
    for v in r["variants"].values():
        assert set(v) == {"metrics", "per_query"}
        assert set(v["metrics"]) == set(METRIC_LINES)
        assert len(v["per_query"]) == len(r["per_query"])
    assert r["variants"]["full"]["metrics"] == r["metrics"]
    assert r["variants"]["full"]["per_query"] == r["per_query"]
    # the flags change nothing about the full run (compare ids: timings differ run to run)
    assert [o["injected"] for o in r["per_query"]] == [
        o["injected"] for o in sample_run["per_query"]
    ]
    sweep = r["sweep"]
    assert set(sweep) == {"rows", "chosen"}
    assert all(set(row) == {"floor", "floor_low", "metrics"} for row in sweep["rows"])
    floors = [row["floor"] for row in sweep["rows"][: len(runner.FLOORS)]]
    assert floors == runner.FLOORS
    assert all(
        row["floor_low"] == min(RecallConfig().floor_low, row["floor"])
        for row in sweep["rows"][: len(runner.FLOORS)]
    )
    chosen = sweep["chosen"]
    assert set(chosen) == {"floor", "floor_low", "metrics", "per_query"}
    assert chosen["floor"] == choose_floor(sweep["rows"][: len(runner.FLOORS)])
    low_rows = sweep["rows"][len(runner.FLOORS) :]
    assert low_rows[0]["floor_low"] == 0.25
    assert all(row["floor"] == chosen["floor"] for row in low_rows)
    assert chosen["floor_low"] == choose_floor(low_rows, key="floor_low")
    assert "negative-offdomain" in chosen["metrics"]
    assert "negative-near" in chosen["metrics"]
    json.dumps(r)


def test_set_config_override_reaches_the_run(driver, tmp_path):
    cfg = runner.parse_set_config(["hop_decay=0.4", "expansion=false"])
    r = runner.run_eval(
        driver,
        load([SAMPLE]),
        _embedder(),
        embedding=TEST_EMBEDDING,
        config=cfg,
        background=BACKGROUND,
        cache=_cache(tmp_path, _embedder()),
        naming=TEST_NAMING,
        fixture_paths=(SAMPLE,),
    )
    assert r["config"]["hop_decay"] == 0.4 and r["config"]["expansion"] is False
