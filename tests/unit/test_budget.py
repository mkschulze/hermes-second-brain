"""Budget fill and duplicate-content key."""

import pytest

from typedb_brain.core.budget import content_key, fill


def test_cost_equal_to_the_remainder_fits_and_one_more_does_not():
    assert fill([("a", 3000)], 3000, 8) == (["a"], {})
    assert fill([("a", 3001)], 3000, 8) == ([], {"a": "budget"})


def test_a_note_that_does_not_fit_is_skipped_and_filling_continues():
    injected, skipped = fill([("a", 2000), ("b", 1500), ("c", 900)], 3000, 8)
    assert (injected, skipped) == (["a", "c"], {"b": "budget"})


def test_ninth_fitting_note_is_max_notes():
    ordered = [(f"n{i}", 10) for i in range(9)]
    injected, skipped = fill(ordered, 3000, 8)
    assert injected == [f"n{i}" for i in range(8)]
    assert skipped == {"n8": "max_notes"}


def test_empty_sequence_returns_nothing():
    assert fill([], 3000, 8) == ([], {})


def test_content_key_ignores_form_case_and_whitespace():
    assert content_key("Ä b") == content_key("ä  B")
    assert content_key("a\n b") == content_key(" a b ")
    assert content_key("a b") != content_key("ab")


@pytest.mark.parametrize("text", ["", " ", "x"])
def test_content_key_is_a_sha256_hex_digest(text):
    assert len(content_key(text)) == 64
