"""brain audit-secrets against the live server, test_ databases only: every string attribute is read,
a secret seeded past the filter is reported by field and kind, never shown, and nothing is written."""

import datetime as dtm

import pytest
from conftest import TEST_NAMING
from past_filter import past_the_filter
from populate import populate
from secret_corpus import ANT, GHP, GITLAB, HF, NPM, SLACK, VOYAGE, leaked

from typedb_brain import cli
from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import inspect_project
from typedb_brain.adapters.typedb.incident import read_texts
from typedb_brain.core.canon import canon_concept
from typedb_brain.core.extraction_model import (
    BatchMark,
    CommitPlan,
    PlannedDerivation,
    PlannedNote,
)
from typedb_brain.core.identifiers import Decision, EvidenceRole, NoteKind, Origin

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 13, 12, 30, tzinfo=dtm.UTC)


def run(settings, slug):
    return cli.main(["audit-secrets", slug], naming=TEST_NAMING, settings=settings)


def counts(db):
    return {
        t: db.read(queries.count_query(t))[0]["total"] for t in queries.COUNTED_TYPES
    }


def clean_note(repo, secret_filter, note_id, text="a clean note"):
    assert repo.add_note(
        note_id,
        NoteKind.PROJECT_FACT,
        secret_filter.clean(text),
        valid_from=T,
        origin=Origin.USER,
    )


def test_the_audit_reads_exactly_the_schemas_string_attributes(
    repo, driver, project_slug, secret_filter
):
    populate(repo, secret_filter)
    plan = CommitPlan(
        origin=Origin.EXTRACTION,
        at=T,
        batch=BatchMark("xb-1", "s1", "extract_v1", ("k1", "k2")),
        notes=(
            PlannedNote(
                "x1",
                NoteKind.PROJECT_FACT,
                secret_filter.clean("extracted fact"),
                T,
                Origin.EXTRACTION,
            ),
        ),
        derivations=(
            PlannedDerivation(
                "x1", "s1", EvidenceRole.USER, "extract_v1", "claude-sonnet-5-5"
            ),
        ),
    )
    assert repo.commit(plan)
    meta = inspect_project(driver, TEST_NAMING, project_slug)
    seen = {r.field.split(".", 1)[1] for r in read_texts(driver, meta)}
    assert seen == queries.STRING_ATTRIBUTES


def test_a_secret_in_any_text_attribute_is_found_by_field_and_never_shown(
    repo, db, settings, project_slug, secret_filter, monkeypatch, capsys
):
    clean_note(repo, secret_filter, "n-clean")
    clean_note(repo, secret_filter, "n-retracted")
    clean_note(repo, secret_filter, "n-reviewed")
    past_the_filter(monkeypatch)
    secrets = {
        "note.content": ANT,
        "note.external_ref": "ref:" + GHP,
        "episode.transcript": SLACK,
        "concept.concept_name": VOYAGE.lower(),
        "retraction.retracted_by": "cli:" + HF,
        "retraction.retraction_reason": NPM,
        "review.decided_by": "cli:" + GITLAB,
    }
    assert repo.add_note(
        "n-content",
        NoteKind.PROJECT_FACT,
        "leaky " + ANT,
        valid_from=T,
        origin=Origin.USER,
    )
    assert repo.add_note(
        "n-ref",
        NoteKind.PROJECT_FACT,
        "fine",
        valid_from=T,
        origin=Origin.USER,
        external_refs=[secrets["note.external_ref"]],
    )
    assert repo.add_episode("e-leaky", "s-leaky", "log " + SLACK)
    name = canon_concept("see " + VOYAGE.lower())
    assert repo.add_concept(name) and repo.add_mention("n-clean", name)
    assert repo.retract(
        "n-retracted",
        retracted_by=secrets["retraction.retracted_by"],
        reason="because " + NPM,
    )
    assert repo.record_review(
        "n-reviewed", Decision.ACCEPTED, decided_by=secrets["review.decided_by"]
    )
    before = counts(db)

    assert run(settings, project_slug) == 1
    out = capsys.readouterr()
    lines = [ln for ln in out.out.splitlines() if "\t" in ln]
    assert {ln.split("\t")[0] for ln in lines} == set(secrets)
    assert len(lines) == len(secrets)
    assert any(ln.startswith("concept.concept_name\tconcept#") for ln in lines)
    assert any("anthropic" in ln for ln in lines)
    for secret in secrets.values():
        assert not leaked(out.out + out.err, secret)
    assert counts(db) == before


def test_a_clean_project_exits_0_with_a_zero_finding_summary(
    repo, settings, project_slug, secret_filter, capsys
):
    clean_note(repo, secret_filter, "n1")
    clean_note(repo, secret_filter, "n2", "another clean note")
    assert run(settings, project_slug) == 0
    out = capsys.readouterr().out
    assert ": 0 findings in " in out and "environment values checked: " in out
