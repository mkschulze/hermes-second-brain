"""brain recall end to end: argv -> gate -> embedder -> RecallEngine -> RecallReader -> JSON (D-08, D-13)."""

import datetime as dtm
import json

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING
from fake_embedder import FakeEmbedder

from typedb_brain import cli
from typedb_brain.core.identifiers import NoteKind, Origin
from typedb_brain.core.secrets import SecretFilter

pytestmark = pytest.mark.integration

TEXT = "the build uses uv"
_CLEAN = SecretFilter(exact_values=tuple)


def _seed(repo, secret_filter, notes):
    """notes: {note_id: (kind, text)}; vectors from the fake embedder, so equal text means cosine 1.0."""
    fake = FakeEmbedder(TEST_EMBEDDING)
    fake.load()
    when = dtm.datetime.now(dtm.UTC)
    for note_id, (kind, text) in notes.items():
        clean = secret_filter.clean(text)
        repo.add_note(
            note_id,
            NoteKind(kind),
            clean,
            valid_from=when,
            origin=Origin.USER,
            embedding=fake.embed_documents([clean])[0],
        )


def _recall(slug, settings, capsys, *extra, query=TEXT):
    code = cli.main(
        ["recall", slug, query, *extra],
        naming=TEST_NAMING,
        settings=settings,
        embedder=FakeEmbedder(TEST_EMBEDDING),
    )
    assert code == 0
    return json.loads(capsys.readouterr().out)


def _cos(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def _far_texts(anchors, count, ceiling=0.3):
    """Texts whose fake vectors sit below the ceiling from every anchor and from each other (8-d random vectors correlate by chance)."""
    fake = FakeEmbedder(TEST_EMBEDDING)
    fake.load()
    vectors = [fake.embed_query(_CLEAN.clean(a)) for a in anchors]
    found = []
    for k in range(10_000):
        text = f"other topic {k}"
        v = fake.embed_query(_CLEAN.clean(text))
        if all(abs(_cos(v, u)) < ceiling for u in vectors):
            found.append(text)
            vectors.append(v)
            if len(found) == count:
                return found
    raise AssertionError("no far texts found")


@pytest.fixture
def seeded(repo, secret_filter, project_slug):
    old_text, new_text = _far_texts([TEXT], 2)
    _seed(
        repo,
        secret_filter,
        {
            "a": ("project_fact", TEXT),
            "d": ("user_preference", TEXT),  # a candidate: no review, never recalled
            "o": ("project_fact", old_text),
            "n": ("project_fact", new_text),
        },
    )
    repo.supersede("n", "o", origin=Origin.USER)
    return project_slug


def test_brain_recall_returns_the_approved_note(seeded, settings, capsys):
    out = _recall(seeded, settings, capsys)
    ids = [n["note_id"] for n in out["notes"]]
    assert ids[0] == "a"
    assert "d" not in ids and "o" not in ids
    assert out["db"] == TEST_NAMING.db_name(seeded)
    assert out["empty_reason"] is None
    assert (
        out["notes"][0]["content"] == TEXT and out["notes"][0]["kind"] == "project_fact"
    )
    assert "trace" not in out

    traced = _recall(seeded, settings, capsys, "--trace")
    assert traced["trace"]["trace_version"] == 1
    cand = {c["note_id"]: c for c in traced["trace"]["candidates"]}
    assert cand["a"]["decision"] == "injected"


def test_brain_recall_no_seed(seeded, settings, capsys):
    fake = FakeEmbedder(TEST_EMBEDDING)
    fake.load()
    stored = fake.embed_documents(
        [_CLEAN.clean(t) for t in (TEXT, *_far_texts([TEXT], 2))]
    )
    query = next(  # deterministic: the fake is hash-based
        q
        for q in (f"unrelated question {k}" for k in range(10_000))
        if all(_cos(fake.embed_query(_CLEAN.clean(q)), v) < 0.3 for v in stored)
    )
    out = _recall(seeded, settings, capsys, query=query)
    assert out["empty_reason"] == "no_seed" and out["notes"] == []


def test_brain_recall_without_model_exits_1(
    seeded, settings, capsys, tmp_path, monkeypatch
):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    code = cli.main(
        ["recall", seeded, "x", "--model-dir", str(tmp_path)],
        naming=TEST_NAMING,
        settings=settings,
    )
    captured = capsys.readouterr()
    assert code == 1
    assert TEST_EMBEDDING.model_id in captured.err
    assert "never downloads" in captured.err
    assert captured.out == ""
    assert list(tmp_path.iterdir()) == []
