"""Contract of the local embedder: CleanText only, config prefixes, unit vectors, never a download on load (RECL-07)."""

import math
import time
from typing import ClassVar

import pytest
from fake_embedder import FakeEmbedder

from typedb_brain.adapters.embedder import (
    EmbedderNotReady,
    FastembedEmbedder,
    default_model_dir,
    fetch_model,
    select_embedder,
)
from typedb_brain.adapters.embedder import fastembed_embedder as fe
from typedb_brain.adapters.typedb.errors import EmbeddingMismatch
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


# --- no model, no network: a recorder stands in for fastembed's TextEmbedding ---


class Recorder:
    calls: ClassVar[list] = []
    output: ClassVar[list | None] = (
        None  # what embed() yields per text; default: a fixed vector of the config's dim
    )

    def __init__(self, **kwargs):
        type(self).calls.append(("init", kwargs))

    def embed(self, texts, batch_size=None):
        type(self).calls.append(("embed", list(texts)))
        for _ in texts:
            yield (
                type(self).output if type(self).output is not None else [3, 4] + [0] * 6
            )


@pytest.fixture
def rec(monkeypatch):
    Recorder.calls, Recorder.output = [], None
    monkeypatch.setattr(fe, "TextEmbedding", Recorder)
    return Recorder


@pytest.fixture
def loaded(rec, tmp_path):
    emb = FastembedEmbedder(SMALL, tmp_path)
    assert emb.load() is True
    rec.calls.clear()
    return emb


def sent(rec):
    return [c[1] for c in rec.calls if c[0] == "embed"]


def test_load_is_offline_and_fetch_is_not(rec, tmp_path):
    emb = FastembedEmbedder(SMALL, tmp_path)
    assert emb.ready is False
    assert emb.load() is True and emb.ready is True
    assert rec.calls[0][1]["local_files_only"] is True
    assert rec.calls[0][1]["cache_dir"] == str(tmp_path)
    rec.calls.clear()
    target = tmp_path / "models"
    assert fetch_model("test/fake-8", target) == target
    assert "local_files_only" not in rec.calls[0][1]
    assert (target.stat().st_mode & 0o777) == 0o700


def test_prefixes_and_context(loaded, rec):
    loaded.embed_query(clean("q"))
    loaded.embed_query(clean("q"), clean("ctx"))
    loaded.embed_documents([clean("a"), clean("b")])
    assert sent(rec) == [["q: q"], ["q: ctx\nq"], ["d: a", "d: b"]]


def test_query_cap_counts_code_points(loaded, rec):
    loaded.embed_query(clean("ä" * 5000))
    assert sent(rec) == [["q: " + "ä" * 2000]]
    rec.calls.clear()
    loaded.embed_query(clean("a" * 3000 + "😀"))  # an emoji is one code point
    [[text]] = sent(rec)
    assert len(text) == 3 + 2000 and text.endswith("a😀")


def test_plain_str_is_refused_before_any_model_call(loaded, rec):
    with pytest.raises(TypeError):
        loaded.embed_query("q")
    with pytest.raises(TypeError):
        loaded.embed_query(clean("q"), "ctx")
    with pytest.raises(TypeError):
        loaded.embed_documents([clean("a"), "b"])
    assert sent(rec) == []


def test_not_ready_and_empty_edges(rec, tmp_path):
    emb = FastembedEmbedder(SMALL, tmp_path)
    with pytest.raises(EmbedderNotReady):
        emb.embed_query(clean("q"))
    assert emb.embed_documents([]) == []
    assert rec.calls == []  # nothing loaded, nothing embedded
    emb.load()
    with pytest.raises(ValueError):
        emb.embed_query(clean(""))


def test_output_is_normalised(loaded, rec):
    vec = loaded.embed_query(clean("q"))
    assert vec[:2] == pytest.approx([0.6, 0.8]) and vec[2:] == [0.0] * 6
    assert all(type(x) is float for x in vec)


@pytest.mark.parametrize(
    "output", [[0.0] * 8, [float("nan")] + [1.0] * 7, [float("inf")] + [1.0] * 7]
)
def test_broken_model_output_raises(loaded, rec, output):
    rec.output = output
    with pytest.raises(ValueError):
        loaded.embed_query(clean("q"))


def test_wrong_length_output_raises_mismatch(loaded, rec):
    rec.output = [1.0, 0.0]
    with pytest.raises(EmbeddingMismatch):
        loaded.embed_documents([clean("a")])


def test_default_provider_is_local(rec, tmp_path):
    emb = select_embedder(SMALL, cache_dir=tmp_path)
    assert isinstance(emb, FastembedEmbedder)
    assert emb.model_id == SMALL.model_id and emb.ready is False
    assert rec.calls == []


@pytest.mark.parametrize("provider", ["voyage", "openai", "", "FASTEMBED "])
def test_hosted_provider_is_refused(rec, provider):
    with pytest.raises(ValueError) as err:
        select_embedder(SMALL, provider=provider)
    msg = str(err.value)
    assert repr(provider) in msg and "'fastembed'" in msg
    assert "hosted embedders are not implemented yet" in msg
    assert rec.calls == []


# --- FakeEmbedder: the same port for the other plans ---


def test_fake_embedder_same_text_same_vector():
    fake = FakeEmbedder(SMALL)
    assert fake.load() is True and fake.ready
    q = fake.embed_query(clean("same text"))
    [d] = fake.embed_documents([clean("same text")])
    assert cosine(q, d) == pytest.approx(1.0)
    assert math.hypot(*q) == pytest.approx(1.0)
    assert fake.embed_documents([]) == []
    assert cosine(q, fake.embed_query(clean("other text"))) < 0.99
    with pytest.raises(TypeError):
        fake.embed_query("plain")
    with pytest.raises(TypeError):
        fake.embed_documents(["plain"])


def test_fake_embedder_not_ready():
    fake = FakeEmbedder(SMALL, ready=False)
    assert fake.load() is False and fake.ready is False
    with pytest.raises(EmbedderNotReady):
        fake.embed_query(clean("q"))
