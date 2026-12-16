"""Phase 5 write shapes on the rc1 server: batch marker, one-transaction commit, retraction against recall.

Every new shape (given header, match, not-exists guard, insert/update/delete) is regression-tested here
(typedb#8061/#8062/#8063: shapes can break between RC builds).
"""

import datetime as dtm

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING

from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.adapters.typedb.repository import RETRACTED_CONTENT, Repository
from typedb_brain.core.extraction_model import (
    BatchMark,
    CommitPlan,
    PlannedDerivation,
    PlannedLink,
    PlannedNote,
    PlannedRetraction,
    PlannedReview,
    PlannedSupersession,
)
from typedb_brain.core.identifiers import (
    Decision,
    EvidenceRole,
    ExtractionState,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)

from .test_safe_wire import SpyDriver, strings

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 13, 12, 30, tzinfo=dtm.UTC)
V1 = [1.0] + [0.0] * 7
V2 = [0.0, 1.0] + [0.0] * 6
V3 = [0.0, 0.0, 1.0] + [0.0] * 5
FLOOR = 0.5

RECALLABLE = "match $n isa note, has note_id $i; let $r in is_recallable($n); $r is $n; select $i;"
BATCHES = (
    "match $b isa extraction_batch, has batch_key $k, has extraction_state $s, "
    "has extraction_attempts $a, has extraction_version $v; select $k, $s, $a, $v;"
)
BATCH_KEYS = (
    "given $b: string; match $x isa extraction_batch, has batch_key == $b, has message_key $m; "
    "select $m;"
)
BATCH_SESSIONS = (
    "match $x isa extraction_batch, has batch_key $k; batch_session (session: $s, batch: $x); "
    "$s has session_id $sid; select $k, $sid;"
)
DERIVATIONS = (
    "match $d isa derivation, links (note: $n), has evidence_role $er, has extraction_version $ev, "
    "has model_id $mi; $n has note_id $i; select $i, $er, $ev, $mi;"
)
NOTE_TEXT = (
    "given $i: string; match $n isa note, has note_id == $i, has content $c, has content_hash $h; "
    "select $c, $h;"
)
NOTE_EMBEDDING = "given $i: string; match $n isa note, has note_id == $i, has embedding $e; select $e;"
RETRACTIONS = (
    "match $r isa retraction, links (note: $n), has retracted_by $by, has retracted_at $at; "
    "$n has note_id $i; try { $r has retraction_reason $re; }; select $i, $by, $at, $re;"
)


EMBEDDING_INSTANCES = "match $e isa embedding; reduce $total = count($e);"


def counts(db):
    return {
        t: db.read(queries.count_query(t))[0]["total"] for t in queries.COUNTED_TYPES
    }


def clean(secret_filter, text):
    return secret_filter.clean(text)


def note(secret_filter, note_id, text, vec=None, kind=NoteKind.PROJECT_FACT, **kw):
    return PlannedNote(
        note_id,
        kind,
        clean(secret_filter, text),
        T,
        Origin.EXTRACTION,
        None if vec is None else tuple(vec),
        **kw,
    )


def full_plan(secret_filter):
    return CommitPlan(
        origin=Origin.EXTRACTION,
        at=T,
        batch=BatchMark("xb-1", "s1", "extract_v1", ("k1", "k2", "k3"), attempts=2),
        notes=(
            note(
                secret_filter,
                "n1",
                "Vorsteuer wird in der ELSTER Maske eingetragen",
                V1,
                concepts=(
                    clean(secret_filter, "elster"),
                    clean(secret_filter, "vorsteuer"),
                ),
            ),
            note(
                secret_filter,
                "n2",
                "Vorsteuer geht nur mit Rechnung",
                None,
                kind=NoteKind.USER_PREFERENCE,
            ),
        ),
        links=(PlannedLink(LinkKind.REFINES, "n2", "n1"),),
        supersessions=(PlannedSupersession("n2", "n1"),),
        derivations=(
            PlannedDerivation(
                "n1", "s1", EvidenceRole.USER, "extract_v1", "claude-sonnet-5-5"
            ),
            PlannedDerivation(
                "n2", "s1", EvidenceRole.ASSISTANT, "extract_v1", "claude-sonnet-5-5"
            ),
        ),
        reviews=(PlannedReview("n2", Decision.ACCEPTED, "cli:cell"),),
    )


def test_commit_writes_the_whole_plan_and_a_replay_writes_nothing(
    repo, db, secret_filter
):
    plan = full_plan(secret_filter)
    before = counts(db)
    assert repo.commit(plan) is True
    after = counts(db)
    assert after["project_fact"] - before["project_fact"] == 1
    assert after["user_preference"] - before["user_preference"] == 1
    assert after["concept"] == 2 and after["mention"] == 2
    assert after["refines"] == 1 and after["supersession"] == 1
    assert after["derivation"] == 2 and after["review"] == 1
    assert db.read(NOTE_EMBEDDING, [{"i": "n1"}])
    assert db.read(BATCHES) == [{"k": "xb-1", "s": "done", "a": 2, "v": "extract_v1"}]
    assert {r["m"] for r in db.read(BATCH_KEYS, [{"b": "xb-1"}])} == {"k1", "k2", "k3"}
    assert db.read(BATCH_SESSIONS) == [{"k": "xb-1", "sid": "s1"}]
    assert sorted(db.read(DERIVATIONS), key=lambda r: r["i"]) == [
        {"i": "n1", "er": "user", "ev": "extract_v1", "mi": "claude-sonnet-5-5"},
        {"i": "n2", "er": "assistant", "ev": "extract_v1", "mi": "claude-sonnet-5-5"},
    ]
    assert repo.commit(plan) is False
    assert counts(db) == after


def test_commit_without_a_batch_is_idempotent(repo, db, secret_filter):
    plan = CommitPlan(
        origin=Origin.MEMORY_WRITE,
        at=T,
        notes=(note(secret_filter, "n1", "plain fact", V1),),
    )
    assert repo.commit(plan) is True
    assert repo.commit(plan) is False


def test_commit_sends_no_value_in_query_text(driver, project_slug, db, secret_filter):
    spy = SpyDriver(driver)
    project = open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING)
    assert Repository(spy, project).commit(full_plan(secret_filter))
    assert spy.log
    values = {
        "n1", "n2", "k1", "k2", "k3", "xb-1", "s1", "elster", "vorsteuer",
        "Vorsteuer wird in der ELSTER Maske eingetragen", "cli:cell",
    }  # fmt: skip
    for text, rows in spy.log:
        assert not any(v in text for v in values), text
        assert rows is None or all(isinstance(s, str) for s in strings(rows))


def test_mark_batch_records_pending_then_failed_and_never_downgrades_done(
    repo, db, secret_filter
):
    assert repo.mark_batch(
        "xb-1", "s1", state=ExtractionState.PENDING, attempts=1, version="extract_v1"
    )
    assert repo.mark_batch(
        "xb-1", "s1", state=ExtractionState.FAILED, attempts=5, version="extract_v1"
    )
    assert db.read(BATCHES) == [{"k": "xb-1", "s": "failed", "a": 5, "v": "extract_v1"}]
    assert repo.commit(
        CommitPlan(
            origin=Origin.EXTRACTION,
            at=T,
            batch=BatchMark("xb-1", "s1", "extract_v1", ("k1",), attempts=6),
        )
    )
    assert db.read(BATCHES) == [{"k": "xb-1", "s": "done", "a": 6, "v": "extract_v1"}]
    assert not repo.mark_batch(
        "xb-1", "s1", state=ExtractionState.PENDING, attempts=9, version="extract_v1"
    )
    assert db.read(BATCHES) == [{"k": "xb-1", "s": "done", "a": 6, "v": "extract_v1"}]
    with pytest.raises(ValueError):
        repo.mark_batch(
            "xb-2", "s1", state=ExtractionState.DONE, attempts=0, version="extract_v1"
        )


def _seed(repo, secret_filter, note_id, vec, text="seed fact"):
    assert repo.add_note(
        note_id,
        NoteKind.PROJECT_FACT,
        clean(secret_filter, text),
        valid_from=T,
        origin=Origin.USER,
        embedding=vec,
    )


def _hits(driver, project_slug, vec):
    """(raw cosine stage ids, recall vector query ids) for one vector."""
    project = open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING)
    with RecallReader(driver, project).snapshot() as snap:
        raw = {i for i, _ in snap.vector_unfiltered(vec, FLOOR, 10)}
        recall = {i for i, _ in snap.vector_candidates(vec, FLOOR, 10)}
    return raw, recall


def test_redacting_retraction_removes_content_and_vector_but_keeps_the_graph(
    repo, db, driver, project_slug, secret_filter
):
    _seed(repo, secret_filter, "n1", V1)
    _seed(repo, secret_filter, "n9", V3, "other")
    repo.add_mention("n1", clean(secret_filter, "elster"))
    repo.add_link(LinkKind.SUPPORTS, "n1", "n9", origin=Origin.USER)
    repo.add_session("s1")
    repo.add_derivation("n1", source_kind=SourceKind.SESSION, source_id="s1")
    [kept] = db.read(NOTE_TEXT, [{"i": "n1"}])
    before = counts(db)
    vectors_before = db.read(EMBEDDING_INSTANCES)[0]["total"]
    assert repo.retract(
        "n1", retracted_by="cli:cell", reason=clean(secret_filter, "wrong")
    )
    # the attribute instance (and with it the HNSW entry) is gone, not just the owner pair (H-3)
    assert db.read(EMBEDDING_INSTANCES)[0]["total"] == vectors_before - 1
    [row] = db.read(NOTE_TEXT, [{"i": "n1"}])
    assert row["c"] == RETRACTED_CONTENT and row["h"] == kept["h"]
    assert db.read(NOTE_EMBEDDING, [{"i": "n1"}]) == []
    [r] = db.read(RETRACTIONS)
    assert (r["i"], r["by"], r["re"]) == ("n1", "cli:cell", "wrong") and r["at"]
    after = counts(db)
    assert after.pop("retraction") - before.pop("retraction") == 1
    assert after == before  # mentions, links, derivations, notes all stay
    raw, recall = _hits(driver, project_slug, V1)
    assert "n1" not in raw and "n1" not in recall
    assert "n1" not in {r["i"] for r in db.read(RECALLABLE)}
    assert "n9" in {r["i"] for r in db.read(RECALLABLE)}
    assert (
        "n9" in _hits(driver, project_slug, V3)[0]
    )  # the other note's vector is still indexed
    assert not repo.retract("n1", retracted_by="cli:cell")
    assert not repo.add_note(
        "n1",
        NoteKind.PROJECT_FACT,
        clean(secret_filter, "resurrected"),
        valid_from=T,
        origin=Origin.USER,
    )
    assert db.read(NOTE_TEXT, [{"i": "n1"}])[0]["c"] == RETRACTED_CONTENT


def _assert_soft(db, driver, project_slug, note_id, vec, text):
    [row] = db.read(NOTE_TEXT, [{"i": note_id}])
    assert row["c"] == text  # content unchanged
    assert db.read(NOTE_EMBEDDING, [{"i": note_id}])  # vector kept
    raw, recall = _hits(driver, project_slug, vec)
    assert note_id in raw  # the raw cosine stage still finds it
    assert note_id not in recall  # the recall query does not
    assert note_id not in {r["i"] for r in db.read(RECALLABLE)}


def test_soft_retraction_keeps_content_and_vector_but_leaves_recall(
    repo, db, driver, project_slug, secret_filter
):
    _seed(repo, secret_filter, "n2", V2, "mirror fact")
    assert "n2" in _hits(driver, project_slug, V2)[1]
    assert repo.retract(
        "n2",
        retracted_by="mirror:s1",
        reason=clean(secret_filter, "memory.md remove"),
        redact=False,
    )
    [r] = db.read(RETRACTIONS)
    assert (r["i"], r["by"], r["re"]) == ("n2", "mirror:s1", "memory.md remove")
    _assert_soft(db, driver, project_slug, "n2", V2, "mirror fact")


def test_a_commit_plan_with_a_soft_retraction_has_the_same_result(
    repo, db, driver, project_slug, secret_filter
):
    _seed(repo, secret_filter, "n3", V3, "another mirror fact")
    plan = CommitPlan(
        origin=Origin.MEMORY_WRITE,
        at=T,
        retractions=(
            PlannedRetraction(
                "n3",
                "mirror:s1",
                clean(secret_filter, "memory.md remove"),
                redact=False,
            ),
        ),
    )
    assert repo.commit(plan) is True
    _assert_soft(db, driver, project_slug, "n3", V3, "another mirror fact")
    assert repo.commit(plan) is False


def test_retraction_of_an_absent_note_writes_nothing(repo, db):
    assert not repo.retract("nope", retracted_by="cli:cell")
    assert db.read(RETRACTIONS) == []
