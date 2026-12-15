"""ISOL-03: a note stored in project A is never recalled in project B, with a control against a vacuous pass."""

import dataclasses

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING
from fake_embedder import FakeEmbedder

from eval import canary
from eval.cache import EmbeddingCache
from eval.fixtures import load
from eval.runner import DEV_DIR, EVAL_NOW
from eval.seed import seed
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.recall import RecallConfig, RecallEngine

pytestmark = pytest.mark.integration

CONFIG = RecallConfig()


class Counting:
    """Wraps an engine; counts the queries that returned at least one note."""

    def __init__(self, engine):
        self.engine, self.non_empty = engine, 0

    def recall(self, request):
        res = self.engine.recall(request)
        self.non_empty += bool(res.notes)
        return res


class NoVectors:
    """Embedder whose documents get no vector, so the marker can never be found by similarity."""

    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def embed_documents(self, texts):
        return [None] * len(texts)


@pytest.fixture
def embedder():
    e = FakeEmbedder(TEST_EMBEDDING)
    e.load()
    return e


@pytest.fixture
def b_project(driver, fresh_slug, embedder, secret_filter, tmp_path):
    """Project B seeded with the full dev fixtures (no background), and its prepared queries."""
    paths = sorted(DEV_DIR.glob("*.jsonl"))
    ds = load(paths)
    create_project_db(driver, TEST_NAMING, fresh_slug, TEST_EMBEDDING)
    project = open_project(driver, TEST_NAMING, fresh_slug, embedding=TEST_EMBEDDING)
    cache = EmbeddingCache(
        tmp_path, model_id=embedder.model_id, prefix_fp=embedder.prefix_fingerprint
    )
    seed(Repository(driver, project), ds, embedder, secret_filter, cache)
    queries = []
    for q in ds.queries:
        if q.context:
            context, text = secret_filter.clean_window([q.context, q.text])
        else:
            context, text = None, secret_filter.clean(q.text)
        queries.append((text, context))
    return RecallReader(driver, project), queries


def _run(driver, embedder, b_engine, queries, secret_filter, *, a_embedder=None):
    return canary.run_canary(
        driver,
        a_embedder or embedder,
        b_engine,
        queries,
        embedding=TEST_EMBEDDING,
        config=CONFIG,
        naming=TEST_NAMING,
        secret_filter=secret_filter,
        now=EVAL_NOW,
    )


def _canary_databases(driver):
    return {d.name for d in driver.databases.all() if d.name.startswith("test_canary")}


def test_canary_finds_no_leak_with_control(
    driver, embedder, b_project, secret_filter, fresh_slug
):
    reader, queries = b_project
    before = _canary_databases(driver)
    b = Counting(RecallEngine(reader, embedder, CONFIG))
    result = _run(driver, embedder, b, queries, secret_filter)
    assert len(queries) == 112
    assert result.leaks == 0
    assert result.queries == 114  # marker text, paraphrase, 112 dev queries
    assert result.control_ok is True
    assert result.marker_id.startswith("canary-")
    assert (
        b.non_empty >= 1
    )  # B does recall things, so zero leaks is not an empty-engine artifact
    assert _canary_databases(driver) == before  # project A is deleted


def test_canary_detects_a_leak(driver, embedder, b_project, secret_filter, monkeypatch):
    _, queries = b_project
    built = []
    real = canary.RecallEngine

    def recording(*args, **kwargs):
        built.append(real(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(canary, "RecallEngine", recording)

    class WrongWiring:
        """'B' that answers from project A."""

        def recall(self, request):
            return built[-1].recall(request)

    result = _run(driver, embedder, WrongWiring(), queries, secret_filter)
    assert result.leaks >= 1


def test_canary_control_failure_raises(driver, embedder, b_project, secret_filter):
    reader, queries = b_project
    before = _canary_databases(driver)
    b = RecallEngine(reader, embedder, CONFIG)
    with pytest.raises(canary.CanaryVacuous):
        _run(
            driver, embedder, b, queries, secret_filter, a_embedder=NoVectors(embedder)
        )
    assert _canary_databases(driver) == before


def test_canary_refuses_a_non_test_prefix(driver, embedder, secret_filter):
    with pytest.raises(ValueError, match="test_"):
        canary.run_canary(
            driver,
            embedder,
            None,
            [],
            embedding=TEST_EMBEDDING,
            config=CONFIG,
            naming=dataclasses.replace(TEST_NAMING, prefix="hermes_memory_"),
            secret_filter=secret_filter,
            now=EVAL_NOW,
        )
