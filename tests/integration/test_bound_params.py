"""Driver facts F1-F3: text binds byte-exact through given_rows; NUL and lone surrogates."""

import pytest

from typedb_brain.core.boundary import bindable_key, bindable_text

pytestmark = pytest.mark.integration

SCHEMA = (
    "define attribute note_id, value string; attribute content, value string; "
    "entity note, owns note_id @key, owns content @card(1);"
)
INSERT = (
    "given $i: string, $c: string; "
    "insert $n isa note, has note_id == $i, has content == $c;"
)
READ = (
    "given $i: string; match $n isa note, has note_id == $i, has content $c; select $c;"
)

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
IDS = [
    "plain",
    "quote",
    "backslash-combo",
    "trailing-backslash",
    "crlf-tab",
    "injection",
    "unicode-emoji",
    "braces-semi-tick",
    "typeql-text",
    "u2028-u2029",
    "empty",
    "space",
]


@pytest.fixture
def notes(scratch):
    scratch.define(SCHEMA)
    return scratch


def put(db, note_id, content):
    db.write(INSERT, [{"i": note_id, "c": content}])


def get(db, note_id):
    rows = db.read(READ, [{"i": note_id}])
    assert len(rows) == 1
    return rows[0]["c"]


@pytest.mark.parametrize("payload", PAYLOADS, ids=IDS)
def test_bound_text_roundtrip_byte_exact(notes, payload):
    put(notes, "n", payload)
    got = get(notes, "n")
    assert got == payload
    assert got.encode("utf-8") == payload.encode("utf-8")


def test_injection_payload_inserts_nothing_else(notes):
    put(notes, "n", PAYLOADS[5])
    assert notes.read('match $n isa note, has note_id "pwn"; select $n;') == []
    assert len(notes.read("match $n isa note; select $n;")) == 1


def test_nul_is_truncated_by_driver(notes):
    """F2. Pins upstream behaviour: if this starts failing the driver stopped truncating
    at NUL, so revisit bindable_text/bindable_key and docs/driver-facts.md F2."""
    put(notes, "n", "null\x00byte")
    assert get(notes, "n") == "null"


def test_bindable_text_output_round_trips(notes):
    put(notes, "n", bindable_text("null\x00byte"))
    assert get(notes, "n") == "nullbyte"


def test_nul_in_raw_key_collapses_to_prefix(notes):
    put(notes, "k\x00a", "x")
    assert get(notes, "k") == "x"
    with pytest.raises(ValueError):
        bindable_key("k\x00a")


def test_lone_surrogate_raises_in_driver(notes):
    """F3. SWIG raises TypeError from concept_new_string for a lone surrogate."""
    text = "lone \ud800 surrogate?"
    with pytest.raises(TypeError, match="concept_new_string"):
        put(notes, "n", text)
    with pytest.raises(ValueError):
        bindable_text(text)
