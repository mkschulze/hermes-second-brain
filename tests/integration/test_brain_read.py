"""Phase 5 read shapes on the rc1 server, through the Backend facade (typedb#8061/#8062/#8063: every shape is regression-tested)."""

import datetime as dtm

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING

from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.backend import Backend
from typedb_brain.core.extraction_model import BatchMark, BatchState, CommitPlan
from typedb_brain.core.identifiers import (
    Decision,
    EvidenceRole,
    ExtractionState,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 13, 12, 30, tzinfo=dtm.UTC)
NOTES = ("n_a", "n_b", "n_c", "n_d", "n_e", "n_f")


def vec(k):
    """First component 1, so every vector has positive cosine with every other; the tilt orders them."""
    return [1.0, 0.1 * k] + [0.0] * 6


@pytest.fixture
def seeded(driver, project_slug, repo, db, secret_filter):
    """n_a live, n_b candidate, n_c rejected, n_d soft-retracted, n_e superseded by approved n_f."""
    kinds = {"n_b": NoteKind.USER_PREFERENCE, "n_c": NoteKind.USER_PREFERENCE}
    for k, note_id in enumerate(NOTES):
        assert repo.add_note(
            note_id,
            kinds.get(note_id, NoteKind.PROJECT_FACT),
            secret_filter.clean(f"content of {note_id}"),
            valid_from=T,
            origin=Origin.EXTRACTION if note_id != "n_f" else Origin.USER,
            embedding=vec(k),
        )
    assert repo.record_review("n_c", Decision.REJECTED, decided_by="cli:cell")
    assert repo.retract(
        "n_d",
        retracted_by="mirror:s1",
        reason=secret_filter.clean("memory.md remove"),
        redact=False,
    )
    assert repo.supersede("n_f", "n_e", origin=Origin.USER)
    assert repo.add_link(LinkKind.SUPPORTS, "n_a", "n_b", origin=Origin.USER)
    repo.add_session("s1")
    assert repo.add_derivation(
        "n_a",
        source_kind=SourceKind.SESSION,
        source_id="s1",
        extraction_version="extract_v1",
        evidence_role=EvidenceRole.USER,
    )
    assert repo.commit(
        CommitPlan(
            origin=Origin.EXTRACTION,
            at=T,
            batch=BatchMark("xb-1", "s1", "extract_v1", ("k1", "k2", "k3"), attempts=2),
        )
    )
    assert repo.mark_batch(
        "xb-2", "s1", state=ExtractionState.PENDING, attempts=1, version="extract_v1"
    )
    db.write(queries.ADD_BATCH_KEY, [{"b": "xb-2", "k": "k9"}])  # a pending job's key
    project = open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING)
    return Backend(driver, project)


def test_covered_keys_are_the_keys_of_done_batches_of_that_session(seeded):
    assert seeded.covered_keys("s1") == frozenset({"k1", "k2", "k3"})  # not k9
    assert seeded.covered_keys("s2") == frozenset()


def test_existing_ids_include_retracted_and_rejected_notes(seeded):
    assert seeded.existing_ids(["n_a", "n_c", "n_d", "n_000000000000"]) == {
        "n_a",
        "n_c",
        "n_d",
    }
    assert seeded.existing_ids([]) == frozenset()


def test_origins(seeded):
    assert seeded.origins(["n_a", "n_f", "n_000000000000"]) == {
        "n_a": "extraction",
        "n_f": "user",
    }


def test_batch_state(seeded):
    assert seeded.batch_state("xb-1") == BatchState(ExtractionState.DONE, 2)
    assert seeded.batch_state("xb-2") == BatchState(ExtractionState.PENDING, 1)
    assert seeded.batch_state("xb-unknown") is None


def test_neighbours_follow_the_dedup_policy(seeded):
    out = seeded.neighbours(vec(0), limit=5, floor=0.1)
    assert [(n.note_id, n.status) for n in out] == [
        ("n_a", "live"),
        ("n_b", "candidate"),
        ("n_c", "rejected"),
        ("n_f", "live"),
    ]
    assert [n.score for n in out] == sorted((n.score for n in out), reverse=True)
    assert out[0].content == "content of n_a" and out[0].kind == "project_fact"
    assert len(seeded.neighbours(vec(0), limit=2, floor=0.1)) == 2


def test_neighbours_never_returns_a_soft_retracted_note(seeded):
    # the vector of n_d is still stored (R-4) and found by the raw stage, so only the policy hides it
    with seeded._reader.snapshot() as snap:
        assert "n_d" in {i for i, _ in snap.vector_unfiltered(vec(3), 0.1, 10)}
    assert "n_d" not in {
        n.note_id for n in seeded.neighbours(vec(3), limit=10, floor=0.1)
    }
