"""Repository.add_note end to end: bound values only, byte-exact read-back, idempotent replays."""

import datetime as dtm
import hashlib
import struct

import pytest

from typedb_brain.core.identifiers import NoteKind, Origin

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 13, 12, 30, 45, 123456, tzinfo=dtm.UTC)
LATER = T + dtm.timedelta(days=1)
VEC = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
TEXT = 'Umsatzsteuer "19%" \\ ä 日本語 😀\n$x isa note; # {braces}'

READ_NOTE = (
    "given $i: string; match $n isa project_fact, has note_id == $i, has content $c, "
    "has content_hash $h, has origin $o, has embedding $e; select $c, $h, $o, $e;"
)
READ_REFS = "given $i: string; match $n isa note, has note_id == $i, has external_ref $r; select $r;"
COUNT_NOTES = "match $n isa note; select $n;"


def f32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


def add(repo, text, note_id="n1", **kw):
    kw.setdefault("valid_from", T)
    kw.setdefault("origin", Origin.USER)
    return repo.add_note(note_id, kw.pop("kind", NoteKind.PROJECT_FACT), text, **kw)


def test_note_round_trips_byte_exact(repo, db, secret_filter):
    assert add(repo, secret_filter.clean(TEXT), embedding=VEC)
    [row] = db.read(READ_NOTE, [{"i": "n1"}])
    assert row["c"].encode("utf-8") == TEXT.encode("utf-8")
    assert row["h"] == hashlib.sha256(TEXT.encode("utf-8")).hexdigest()
    assert row["o"] == "user"
    assert row["e"] == [f32(x) for x in VEC]


def test_nul_is_stripped_from_text(repo, db, secret_filter):
    add(repo, secret_filter.clean("nul\x00inside"), embedding=VEC)
    [row] = db.read(READ_NOTE, [{"i": "n1"}])
    assert row["c"] == "nulinside"


def test_replay_is_a_silent_no_op(repo, db, secret_filter):
    assert add(repo, secret_filter.clean("first"), embedding=VEC)
    assert not add(repo, secret_filter.clean("first"), embedding=VEC)
    assert not add(
        repo,
        secret_filter.clean("different"),
        embedding=VEC,
        valid_from=LATER,
        origin=Origin.CLI,
        recorded_at=LATER,
    )
    [row] = db.read(READ_NOTE, [{"i": "n1"}])
    assert row["c"] == "first"
    assert len(db.read(COUNT_NOTES)) == 1


def test_external_refs_are_a_set_fixed_at_creation(repo, db, secret_filter):
    text = secret_filter.clean("with refs")
    assert add(repo, text, external_refs=("taxkg:b", "taxkg:a", "taxkg:a"))
    refs = {r["r"] for r in db.read(READ_REFS, [{"i": "n1"}])}
    assert refs == {"taxkg:a", "taxkg:b"}
    assert not add(repo, text, external_refs=("taxkg:c",))
    refs = {r["r"] for r in db.read(READ_REFS, [{"i": "n1"}])}
    assert refs == {"taxkg:a", "taxkg:b"}


def test_note_without_embedding(repo, db, secret_filter):
    assert add(repo, secret_filter.clean("x"), kind=NoteKind.USER_PREFERENCE)
    assert len(db.read("match $n isa user_preference; select $n;")) == 1


READ_LAST_USED = "given $i: string; match $n isa note, has note_id == $i, has last_used_at $t; select $t;"


def test_touch_last_used_many_updates_each_note_in_one_write(repo, db, secret_filter):
    for nid in ("n1", "n2"):
        add(repo, secret_filter.clean(nid), note_id=nid)
    t2 = T + dtm.timedelta(hours=2)
    assert repo.touch_last_used_many({"n1": T, "n2": t2, "absent-1": LATER}) == 2
    [r1] = db.read(READ_LAST_USED, [{"i": "n1"}])
    [r2] = db.read(READ_LAST_USED, [{"i": "n2"}])
    assert str(r1["t"]).startswith("2026-12-13T12:30:45.123456")
    assert str(r2["t"]).startswith("2026-12-13T14:30:45.123456")
    assert repo.touch_last_used_many({"absent-1": T}) == 0
    assert repo.touch_last_used_many({}) == 0


def test_touch_last_used_many_splits_into_chunks(repo, db, secret_filter, monkeypatch):
    monkeypatch.setattr("typedb_brain.adapters.typedb.repository._TOUCH_CHUNK", 1)
    for nid in ("n1", "n2", "n3"):
        add(repo, secret_filter.clean(nid), note_id=nid)
    assert repo.touch_last_used_many({"n1": T, "n2": T, "n3": LATER}) == 3
    [r3] = db.read(READ_LAST_USED, [{"i": "n3"}])
    assert str(r3["t"]).startswith("2026-12-14T12:30:45.123456")
