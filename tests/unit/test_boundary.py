"""Docker-free behaviour of the value-boundary helper (driver facts F2, F3, F5, F6)."""

import math

import pytest

from typedb_brain.core.boundary import bindable_key, bindable_text, threshold_literal

PAYLOADS = [
    "plain",
    'quote " inside',
    'back\\slash and \\" combo',
    "trailing backslash \\",
    "line1\nline2\r\n\ttab",
    'injection"; insert $x isa note, has note_id "pwn"; #',
    "unicode äöü 日本語 😀",
    "$var {braces} ; semi `tick`",
    "$x isa note",
    "sep line para",
    "",
    " ",
]


@pytest.mark.parametrize("payload", PAYLOADS)
def test_bindable_text_leaves_f1_payloads_unchanged(payload):
    assert bindable_text(payload) == payload


def test_bindable_text_strips_nul():
    assert bindable_text("null\x00byte") == "nullbyte"


def test_bindable_text_rejects_lone_surrogate():
    with pytest.raises(ValueError, match="UTF-8"):
        bindable_text("lone \ud800 surrogate?")


@pytest.mark.parametrize("fn", [bindable_text, bindable_key])
def test_non_str_raises_type_error(fn):
    with pytest.raises(TypeError):
        fn(b"bytes")


def test_bindable_key_passes_normal_key():
    assert bindable_key("note-1") == "note-1"


def test_bindable_key_rejects_nul():
    with pytest.raises(ValueError, match="NUL"):
        bindable_key("k\x00a")


def test_bindable_key_rejects_lone_surrogate():
    with pytest.raises(ValueError, match="UTF-8"):
        bindable_key("k\ud800")


@pytest.mark.parametrize(
    "x", [0.5, 1e-05, 5e-324, 0.0, -0.0, 1.0, -1.0, 0.30000000000000004]
)
def test_threshold_literal_is_repr_of_float(x):
    out = threshold_literal(x)
    assert out == repr(float(x))
    assert float(out) == x


@pytest.mark.parametrize("x", [math.nan, math.inf, -math.inf, 1.5, -2.0, 1e300])
def test_threshold_literal_rejects_non_finite_and_out_of_range(x):
    with pytest.raises(ValueError):
        threshold_literal(x)
