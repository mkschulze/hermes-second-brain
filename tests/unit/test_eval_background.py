"""The seeded background is reproducible to the byte (D-19)."""

import hashlib
import re

from eval import background
from eval.fixtures import Dataset
from typedb_brain.core.identifiers import NoteKind
from typedb_brain.core.secrets import SecretFilter

PINNED_SHA256 = "db4af2f3c7c31740271a5939f958510e200159b94cfc45437c2a3168ec7752c6"


def test_generate_is_pinned_by_hash():
    notes = background.generate(2000, seed=7)
    assert len(notes) == 2000
    assert (
        hashlib.sha256(background.json_lines(notes).encode()).hexdigest()
        == PINNED_SHA256
    )


def test_shape():
    notes = background.generate(2000, seed=7)
    assert [n.id for n in notes[:2]] == ["bg-00001", "bg-00002"]
    assert notes[-1].id == "bg-02000"
    assert {n.cluster for n in notes} == {"bg"}
    assert [n.kind for n in notes[:4]] == [
        NoteKind.PROJECT_FACT,
        NoteKind.LEARNED_WORKFLOW,
    ] * 2
    assert {n.lang for n in notes} == {"de", "en"}
    assert len({n.text for n in notes}) == 2000
    assert all("2025-01-01" <= n.valid_from[:10] <= "2026-11-30" for n in notes)
    assert all(len(n.concepts) <= 2 for n in notes)
    assert all(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", n.valid_from) for n in notes
    )


def test_prefix_and_seed():
    assert background.generate(10, seed=7) == background.generate(2000, seed=7)[:10]
    assert background.generate(10, seed=8) != background.generate(10, seed=7)


def test_every_text_passes_the_secret_check():
    secret_filter = SecretFilter(exact_values=lambda: ())
    for n in background.generate(2000, seed=7):
        assert secret_filter.clean(n.text) == n.text


def test_every_background_note_is_recallable_under_the_policy_mirror():
    notes = background.generate(2000, seed=7)
    ds = Dataset(notes=tuple(notes))
    assert ds.recallable_ids() == {n.id for n in notes}
