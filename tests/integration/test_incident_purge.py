"""find_matches and purge_in_place against the live server, test_ databases only (STOR-08, D-02).

VALUE is seeded past the filter into every purgeable field; the purge must leave no copy in any string
attribute, keep every record that did not hold it, and refuse when a copy sits where it cannot rewrite.
"""

import datetime as dtm
import re
from unittest.mock import MagicMock

import pytest
from conftest import TEST_NAMING
from past_filter import past_the_filter, seed_incident
from secret_corpus import leaked

from typedb_brain.adapters.typedb import queries, repository
from typedb_brain.adapters.typedb.connection import inspect_project
from typedb_brain.adapters.typedb.errors import ProjectMissing
from typedb_brain.adapters.typedb.incident import (
    PURGED_ACTOR,
    PURGED_TEXT,
    find_matches,
    purge_in_place,
    read_texts,
)
from typedb_brain.adapters.typedb.lifecycle import drop_project_db
from typedb_brain.core.identifiers import Decision, NoteKind, Origin

pytestmark = pytest.mark.integration

VALUE = "Zq83-TopSecretValue-Kp"
T = dtm.datetime(2026, 12, 13, 12, 30, tzinfo=dtm.UTC)


def counts(db):
    return {
        t: db.read(queries.count_query(t))[0]["total"] for t in queries.COUNTED_TYPES
    }


def note_contents(db):
    rows = db.read("match $n isa note, has note_id $i, has content $c; select $i, $c;")
    return {r["i"]: r["c"] for r in rows}


def field_values(db, rel, attribute):
    rows = db.read(
        f"match $r isa {rel}, links (note: $n), has {attribute} $v; $n has note_id $i; select $i, $v;"
    )
    return {r["i"]: r["v"] for r in rows}


@pytest.fixture
def seeded(repo, db, driver, project_slug, monkeypatch):
    past_the_filter(monkeypatch)
    ids = seed_incident(repo, VALUE)
    meta = inspect_project(driver, TEST_NAMING, project_slug)
    return ids, meta


def test_find_matches_sorts_every_hit_by_field(driver, seeded):
    ids, meta = seeded
    found = find_matches(driver, meta, VALUE)
    assert found.note_ids == ("n_head", "n_long", "n_mid", "n_ref")
    fields = {(h.field, h.record_id) for h in found.hits}
    assert ("episode.transcript", ids["episode"]) in fields
    assert any(f == "concept.concept_name" for f, _ in fields)
    assert ("review.decided_by", "n_rev") in fields
    assert ("retraction.retracted_by", "n_ret") in fields
    assert ("retraction.retraction_reason", "n_ret") in fields
    assert found.blocked == ()
    assert found.resurrected == ("n_old",)
    assert not found.empty
    assert find_matches(driver, meta, VALUE.upper()).note_ids == found.note_ids


def test_purge_in_place_leaves_no_copy_and_keeps_everything_else(driver, db, seeded):
    _, meta = seeded
    found = find_matches(driver, meta, VALUE)
    before = counts(db)
    embeddings = db.read(queries.count_owned("embedding"))[0]["total"]
    contents = note_contents(db)

    done = purge_in_place(driver, meta.db_name, found)
    assert done == {"notes": 4, "episodes": 1, "concepts": 1, "fields": 3}

    assert not any(
        VALUE.casefold() in r.text.casefold() for r in read_texts(driver, meta)
    )
    after = note_contents(db)
    gone = {"n_head", "n_long", "n_mid", "n_ref"}
    assert set(after) == set(contents) - gone
    assert all(
        after[i] == contents[i] for i in after
    )  # every clean note keeps its text

    now = counts(db)
    delta = {k: before[k] - now[k] for k in before if before[k] != now[k]}
    assert delta == {
        "project_fact": 4,
        "mention": 1,
        "derivation": 1,
        "related": 1,
        "supersession": 1,
        "review": 1,  # n_mid's; n_rev's stays
        "retraction": 1,  # n_head's; n_ret's stays
    }
    assert db.read(queries.count_owned("embedding"))[0]["total"] == embeddings - 1

    assert field_values(db, "review", "decided_by") == {"n_rev": PURGED_ACTOR}
    retracted_by = field_values(db, "retraction", "retracted_by")
    assert retracted_by == {"n_ret": PURGED_ACTOR}
    assert field_values(db, "retraction", "retraction_reason") == {"n_ret": PURGED_TEXT}

    transcripts = {
        r["i"]: r["t"]
        for r in db.read(
            "match $e isa episode, has episode_id $i, has transcript $t; select $i, $t;"
        )
    }
    assert transcripts == {"e_val": PURGED_TEXT, "e_clean": "nothing to see"}
    names = [
        r["n"] for r in db.read("match $c isa concept, has concept_name $n; select $n;")
    ]
    assert "deploy" in names
    [placeholder] = [n for n in names if n.startswith("[purged-")]
    assert re.fullmatch(r"\[purged-[0-9a-f]{8}\]", placeholder)
    assert find_matches(driver, meta, VALUE).empty


def test_a_copy_in_a_session_id_blocks_the_purge_before_any_write(
    driver, db, repo, seeded
):
    _, meta = seeded
    assert repo.add_session("s-" + VALUE)
    found = find_matches(driver, meta, VALUE)
    assert [h.field for h in found.blocked] == ["session.session_id"]
    before, texts = counts(db), sorted(read_texts(driver, meta), key=repr)

    with pytest.raises(ValueError) as exc:
        purge_in_place(driver, meta.db_name, found)
    assert not leaked(str(exc.value), VALUE)
    assert counts(db) == before
    assert sorted(read_texts(driver, meta), key=repr) == texts  # attribute order varies


def test_a_value_found_nowhere_writes_nothing(driver, seeded, monkeypatch):
    _, meta = seeded
    found = find_matches(driver, meta, "no-such-value-anywhere")
    assert found.empty and found.note_ids == () and found.resurrected == ()

    def boom(*a, **kw):
        raise AssertionError("run_write called")

    monkeypatch.setattr(repository, "run_write", boom)
    assert purge_in_place(driver, meta.db_name, found) == {
        "notes": 0,
        "episodes": 0,
        "concepts": 0,
        "fields": 0,
    }


def test_a_value_in_a_note_and_in_its_own_review_is_handled_by_the_note_delete(
    driver, db, repo, project_slug, monkeypatch
):
    past_the_filter(monkeypatch)
    for nid in ("n_both", "n_a", "n_b"):
        assert repo.add_note(
            nid,
            NoteKind.PROJECT_FACT,
            VALUE if nid == "n_both" else "clean",
            valid_from=T,
            origin=Origin.USER,
        )
    actor = "cli:" + VALUE
    for nid in ("n_both", "n_a", "n_b"):
        assert repo.record_review(nid, Decision.ACCEPTED, decided_by=actor)
    meta = inspect_project(driver, TEST_NAMING, project_slug)

    found = find_matches(driver, meta, VALUE)
    assert found.note_ids == ("n_both",) and found.blocked == ()
    done = purge_in_place(driver, meta.db_name, found)
    assert done["notes"] == 1
    assert done["fields"] == 1  # one row rewrites the actor of both surviving reviews
    assert field_values(db, "review", "decided_by") == {
        "n_a": PURGED_ACTOR,
        "n_b": PURGED_ACTOR,
    }


def test_drop_project_db_deletes_once_and_checks_the_slug_first(driver, project_slug):
    name = drop_project_db(driver, TEST_NAMING, project_slug)
    assert name == TEST_NAMING.db_name(project_slug)
    assert not driver.databases.contains(name)
    with pytest.raises(ProjectMissing):
        drop_project_db(driver, TEST_NAMING, project_slug)
    untouched = MagicMock()
    with pytest.raises(ValueError):
        drop_project_db(untouched, TEST_NAMING, "Bad Slug")
    assert untouched.mock_calls == []
