"""The seeded background is reproducible to the byte (D-19)."""

import hashlib
import re

from eval import background
from typedb_brain.core.identifiers import NoteKind
from typedb_brain.core.secrets import SecretFilter

PINNED_SHA256 = "b7b349ffd6e51fb562e6644d5896780b831523607f878255e045f83f41cdab80"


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
    assert [n.kind for n in notes[:4]] == list(NoteKind)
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
