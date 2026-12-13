"""Tracer round trip against the real brain server as the brain user."""

import pytest

pytestmark = pytest.mark.integration

SCHEMA = """define
  attribute note_id, value string;
  attribute content, value string;
  entity note, owns note_id @key, owns content @card(1);
"""

NASTY = 'say "hi" \\ done; $x isa note'


def test_brain_user_bound_roundtrip_in_scratch_db(settings, scratch):
    assert settings.username != "admin"
    scratch.define(SCHEMA)
    rows = [
        {"i": "plain", "c": "hello"},
        {"i": "nasty", "c": NASTY},
    ]
    scratch.write(
        "given $i: string, $c: string; "
        "insert $n isa note, has note_id == $i, has content == $c;",
        rows,
    )
    for row in rows:
        got = scratch.read(
            "given $i: string; "
            "match $n isa note, has note_id == $i, has content $c; select $c;",
            [{"i": row["i"]}],
        )
        assert got == [{"c": row["c"]}]
