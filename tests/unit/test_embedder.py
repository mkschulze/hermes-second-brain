"""Contract of the local embedder: CleanText only, config prefixes, unit vectors, never a download on load (RECL-07)."""

import math
import time

import pytest

from typedb_brain.adapters.embedder import FastembedEmbedder, default_model_dir
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.secrets import SecretFilter

GEMMA = EmbeddingConfig(
    model_id="google/embeddinggemma-300m",
    dim=768,
    doc_prefix="title: none | text: ",
    query_prefix="task: search result | query: ",
)
SMALL = EmbeddingConfig(
    model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)
FILTER = SecretFilter(exact_values=lambda: ())


def clean(text):
    return FILTER.clean(text)


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


# --- the real model (needs: uv run python -m eval.models fetch) ---


@pytest.fixture(scope="module")
def real():
    emb = FastembedEmbedder(GEMMA, default_model_dir())
    assert emb.load() is True
    return emb


@pytest.mark.model
def test_real_model_embeds_with_prefix(real):
    text = "Umsatzsteuer-Voranmeldung Frist"
    vec = real.embed_query(clean(text))
    assert len(vec) == 768
    assert abs(math.hypot(*vec) - 1.0) < 1e-5
    raw = real._model  # the underlying fastembed model, no prefix handling of ours
    with_prefix = list(next(iter(raw.embed([GEMMA.query_prefix + text]))))
    bare = list(next(iter(raw.embed([text]))))
    assert cosine(vec, with_prefix) > 0.9999
    assert cosine(vec, bare) < 0.99


@pytest.mark.model
def test_real_model_is_deterministic_and_ranks(real):
    q = clean("Wie erneuere ich das ELSTER-Zertifikat?")
    a, b = real.embed_query(q), real.embed_query(q)
    assert all(abs(x - y) < 1e-6 for x, y in zip(a, b, strict=True))
    notes = real.embed_documents(
        [
            clean("Das ELSTER-Zertifikat muss alle drei Jahre erneuert werden."),
            clean("Docker-Volumes werden mit docker volume prune entfernt."),
        ]
    )
    assert cosine(a, notes[0]) > cosine(a, notes[1])


def test_load_never_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")  # safety net only
    emb = FastembedEmbedder(GEMMA, tmp_path)
    start = time.monotonic()
    assert emb.load() is False
    assert time.monotonic() - start < 10
    assert emb.ready is False
    assert not any(tmp_path.rglob("*.onnx"))
