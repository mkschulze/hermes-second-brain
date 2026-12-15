"""Our fence stripping and recall block are stable under Hermes' own sanitizer (D-04, SAFE-03, T-04-16)."""

import pytest
from fence_corpus import FENCE_CORPUS, ROLE_CORPUS

from .fakes import make_note

pytestmark = pytest.mark.hermes


def _notes(texts):
    return tuple(make_note(f"n{i}", t) for i, t in enumerate(texts))


@pytest.mark.parametrize("text", FENCE_CORPUS)
def test_strip_fences_equals_hermes_sanitize_context(hermes_src, text):
    from session_rules.turns import sanitize_context

    from typedb_brain.core.render import strip_fences

    assert strip_fences(text) == sanitize_context(text)


def test_rendered_block_is_unchanged_by_sanitize_context(hermes_src):
    from session_rules.turns import sanitize_context

    from typedb_brain.core.render import render_recall

    corpus = FENCE_CORPUS + ROLE_CORPUS
    for notes in (*[_notes([t]) for t in corpus], _notes(corpus)):
        rendered = render_recall(notes)
        assert sanitize_context(rendered) == rendered


def test_host_block_keeps_every_note_line(hermes_src):
    from agent.memory_context import build_memory_context_block

    from typedb_brain.core.render import render_recall

    # the same text in every note: only the unique id prefix keeps the host's duplicate collapse off
    rendered = render_recall(_notes(["same text"] * 5 + FENCE_CORPUS + ROLE_CORPUS))
    assert rendered.count("\n- [") >= 5
    assert rendered in build_memory_context_block(rendered)
