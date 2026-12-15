"""History guarantees: immutable idempotent writes, supersession, typed links, UTC stamps in any zone."""

import datetime as dtm
import os
import time

import pytest
from typedb.driver import TransactionType

from typedb_brain.core.identifiers import (
    Decision,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 13, 12, 30, 45, 123456, tzinfo=dtm.UTC)
LATER = T + dtm.timedelta(hours=5)
VEC = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]


def docs(db, query, rows=None):
    with db.driver.transaction(db.name, TransactionType.READ) as tx:
        answer = tx.query(query, given_rows=rows).resolve()
        return list(answer.as_concept_documents())


def count(db, query):
    return len(db.read(query))


def document(db, note_id):
    [row] = docs(
        db,
        'given $i: string; match $n isa note, has note_id == $i; fetch { "doc": { $n.* } };',
        [{"i": note_id}],
    )
    return row["doc"]


@pytest.fixture
def notes(repo, secret_filter):
    def add(note_id, text="t", **kw):
        kw.setdefault("valid_from", T)
        kw.setdefault("origin", Origin.USER)
        return repo.add_note(
            note_id, NoteKind.PROJECT_FACT, secret_filter.clean(text), **kw
        )

    return add


# --- time zones (D-10) ---


@pytest.fixture
def tz():
    old = os.environ.get("TZ")

    def set_tz(name):
        os.environ["TZ"] = name
        time.tzset()

    yield set_tz
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


ZONES = [
    ("UTC", 0),
    ("Europe/Berlin", 3600),
    ("America/New_York", -18000),
    ("Asia/Kolkata", 19800),
]


@pytest.mark.parametrize(("zone", "offset"), ZONES)
def test_stamps_equal_the_utc_instant_in_any_process_zone(
    zone, offset, tz, repo, db, notes
):
    tz(zone)
    assert time.localtime(0).tm_gmtoff == offset  # the zone really changed
    repo_clock = repo._clock
    repo._clock = lambda: T
    try:
        assert notes("n1")
    finally:
        repo._clock = repo_clock
    for attr in ("valid_from", "recorded_at"):
        q = f"match $n isa note, has note_id == 'n1', has {attr} == 2026-12-13T12:30:45.123456; select $n;"
        assert count(db, q) == 1


def test_dst_fold_hour_is_exact(tz, db, notes):
    tz("Europe/Berlin")
    assert time.localtime(0).tm_gmtoff == 3600
    first = dtm.datetime(2026, 10, 25, 0, 30, tzinfo=dtm.UTC)
    second = dtm.datetime(2026, 10, 25, 1, 30, tzinfo=dtm.UTC)
    notes("a", valid_from=first)
    notes("b", valid_from=second)
    for note_id, literal in (
        ("a", "2026-10-25T00:30:00"),
        ("b", "2026-10-25T01:30:00"),
    ):
        q = f"match $n isa note, has note_id == '{note_id}', has valid_from == {literal}; select $n;"
        assert count(db, q) == 1


def test_aware_non_utc_input_is_converted(db, notes):
    plus2 = dtm.timezone(dtm.timedelta(hours=2))
    notes("n1", valid_from=dtm.datetime(2026, 12, 13, 12, 30, tzinfo=plus2))
    q = "match $n isa note, has note_id == 'n1', has valid_from == 2026-12-13T10:30:00; select $n;"
    assert count(db, q) == 1


# --- supersession ---


def test_supersession_leaves_the_old_note_intact(repo, db, notes):
    notes("old", "old text", valid_from=T)
    notes("new", "new text", valid_from=LATER)
    before = document(db, "old")
    assert repo.supersede("new", "old", origin=Origin.USER)
    assert document(db, "old") == before
    assert not repo.supersede(
        "new", "old", origin=Origin.CLI, recorded_at=LATER + dtm.timedelta(days=1)
    )
    assert count(db, "match $s isa supersession; select $s;") == 1
    [row] = docs(
        db,
        "match $o isa note, has note_id == 'old'; $s isa supersession (newer: $x, older: $o); "
        '$x has valid_from $vf; fetch { "end": $vf };',
    )
    assert row["end"].startswith("2026-12-13T17:30:45.123456")


def test_supersession_of_a_missing_note_is_a_no_op(repo, notes):
    notes("new")
    assert not repo.supersede("new", "ghost", origin=Origin.USER)


# --- touch ---


def test_touch_is_the_only_change(repo, db, notes):
    notes("n1", embedding=VEC)
    before = document(db, "n1")
    assert repo.touch_last_used("n1", T)
    assert repo.touch_last_used("n1", LATER)
    after = document(db, "n1")
    assert after.pop("last_used_at").startswith("2026-12-13T17:30:45.123456")
    assert after == before
    q = "match $n isa note, has last_used_at $t; select $t;"
    assert count(db, q) == 1
    assert not repo.touch_last_used("ghost", T)


# --- links ---


def test_links_of_every_kind_are_typed_relations(repo, db, notes):
    notes("a")
    notes("b")
    for kind in LinkKind:
        assert repo.add_link(kind, "a", "b", origin=Origin.USER)
        assert not repo.add_link(kind, "a", "b", origin=Origin.CLI, recorded_at=LATER)
        assert count(db, f"match $l isa {kind.value}; select $l;") == 1
    assert repo.supersede("a", "b", origin=Origin.USER)
    kinds = docs(
        db,
        "match $l isa! $t, links (source: $x, target: $y); "
        'fetch { "kind": label($t) };',
    )
    assert sorted(k["kind"] for k in kinds) == [
        "contradicts",
        "refines",
        "related",
        "supersession",
        "supports",
    ]


# --- sessions, episodes, derivations ---


def test_episode_creates_its_session_and_is_idempotent(repo, db, secret_filter):
    t = secret_filter.clean("transcript")
    assert repo.add_episode("e1", "s1", t)
    assert not repo.add_episode(
        "e1", "s1", secret_filter.clean("other"), recorded_at=LATER
    )
    assert count(db, "match $s isa session; select $s;") == 1
    assert (
        count(db, "match $e isa episode, has transcript 'transcript'; select $e;") == 1
    )
    assert count(db, "match $l isa session_episode; select $l;") == 1


def test_derivations_from_session_and_episode(repo, db, notes, secret_filter):
    notes("n1")
    repo.add_episode("e1", "s1", secret_filter.clean("t"))
    for kind, src in ((SourceKind.SESSION, "s1"), (SourceKind.EPISODE, "e1")):
        assert repo.add_derivation(
            "n1",
            source_kind=kind,
            source_id=src,
            extraction_version="v1",
            model_id="m-1",
        )
        assert not repo.add_derivation("n1", source_kind=kind, source_id=src)
    assert count(db, "match $d isa derivation; select $d;") == 2


# --- concepts, review, retraction ---


def test_mention_twice_gives_one_concept_and_one_mention(
    repo, db, notes, secret_filter
):
    notes("n1")
    name = secret_filter.clean("umsatzsteuer")
    assert repo.add_mention("n1", name)
    assert not repo.add_mention("n1", name)  # IN-06: written, not merely present
    assert count(db, "match $c isa concept; select $c;") == 1
    assert count(db, "match $m isa mention; select $m;") == 1


def test_concept_replay_returns_false(repo, db, notes, secret_filter):
    notes("n1")
    notes("n2")
    name = secret_filter.clean("vorsteuer")
    assert repo.add_concept(name)
    assert not repo.add_concept(name)
    assert repo.add_mention("n1", name)  # the concept exists, the mention is new
    assert repo.add_mention("n2", name)
    assert not repo.add_concept(name)
    assert count(db, "match $c isa concept; select $c;") == 1
    assert count(db, "match $m isa mention; select $m;") == 2


def test_mention_of_a_missing_note_creates_nothing(repo, db, secret_filter):
    assert not repo.add_mention("ghost", secret_filter.clean("x"))
    assert count(db, "match $c isa concept; select $c;") == 0


def test_first_review_wins(repo, db, notes):
    notes("n1")
    assert repo.record_review("n1", Decision.ACCEPTED, decided_by="u1", decided_at=T)
    assert not repo.record_review("n1", Decision.REJECTED, decided_by="u2")
    [row] = db.read("match $r isa review, has decision $d; select $d;")
    assert row["d"] == "accepted"


def test_restore_retraction_once(repo, db, notes, secret_filter):
    notes("n1")
    kw = {"retracted_at": T, "retracted_by": "u1", "reason": secret_filter.clean("why")}
    assert repo.restore_retraction("n1", **kw)
    assert not repo.restore_retraction("n1", **kw)
    assert count(db, "match $r isa retraction; select $r;") == 1
