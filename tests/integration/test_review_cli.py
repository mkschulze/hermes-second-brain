"""brain review / notes / status against a test_ database: argv -> gate -> ReviewService -> Backend -> TypeDB (D-06, D-18, D-19)."""

import datetime as dtm
import getpass
import json

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING
from fake_embedder import FakeEmbedder

from typedb_brain import cli
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.backend import Backend
from typedb_brain.core.canon import actor_id
from typedb_brain.core.extraction_model import BatchMark, CommitPlan
from typedb_brain.core.identifiers import Decision, ExtractionState, NoteKind, Origin
from typedb_brain.core.reconcile import note_id_for

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 15, 9, 0, tzinfo=dtm.UTC)
ACTOR = actor_id("cli", getpass.getuser())
TOKEN = "sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE"


def scripted(*keys):
    it = iter(keys)

    def read(_prompt):
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None

    return read


@pytest.fixture
def add(repo, secret_filter):
    fake = FakeEmbedder(TEST_EMBEDDING)
    fake.load()

    def add_note(note_id, kind, text, *, origin=Origin.EXTRACTION):
        clean = secret_filter.clean(text)
        assert repo.add_note(
            note_id,
            NoteKind(kind),
            clean,
            valid_from=T,
            origin=origin,
            embedding=fake.embed_documents([clean])[0],
        )

    return add_note


def run(slug, settings, capsys, *argv, input_fn=input, code=0):
    head = (
        2 if argv[0] == "notes" else 1
    )  # the slug follows the command (and notes' subcommand)
    got = cli.main(
        [*argv[:head], slug, *argv[head:]],
        naming=TEST_NAMING,
        settings=settings,
        embedder=FakeEmbedder(TEST_EMBEDDING),
        input_fn=input_fn,
    )
    captured = capsys.readouterr()
    assert got == code, captured.err
    return captured


def recalled(slug, settings, capsys, text):
    out = run(slug, settings, capsys, "recall", text)
    return {n["note_id"] for n in json.loads(out.out)["notes"]}


def backend(driver, slug):
    return Backend(
        driver, open_project(driver, TEST_NAMING, slug, embedding=TEST_EMBEDDING)
    )


def test_review_accepts_and_rejects_with_who_and_when(
    driver, project_slug, settings, capsys, add
):
    add("n_p1", "user_preference", "always use tabs")
    add("n_p2", "user_preference", "never use semicolons")
    add("n_f1", "project_fact", "the build uses uv")

    out = run(project_slug, settings, capsys, "review", input_fn=scripted("a", "r"))
    assert "accepted 1, rejected 1, skipped 0" in out.out

    assert "n_p1" in recalled(project_slug, settings, capsys, "always use tabs")
    assert "n_p2" not in recalled(
        project_slug, settings, capsys, "never use semicolons"
    )

    b = backend(driver, project_slug)
    for note_id, decision in (("n_p1", "accepted"), ("n_p2", "rejected")):
        d, by, at = b.note_record(note_id).review
        assert (d, by) == (decision, ACTOR)
        assert abs(
            dtm.datetime.now(dtm.UTC) - at.replace(tzinfo=at.tzinfo or dtm.UTC)
        ) < dtm.timedelta(minutes=1)

    again = run(project_slug, settings, capsys, "review", input_fn=scripted())
    assert "no pending candidates" in again.out


def test_list_show_and_status_cover_every_status(
    driver, project_slug, settings, capsys, add, repo
):
    add("n_live", "project_fact", "the build uses uv")
    add("n_cand", "user_preference", "always use tabs")
    add("n_rej", "user_preference", "never use semicolons")
    add("n_ret", "project_fact", "port is 1750")
    add("n_old", "project_fact", "port is 1760")
    add("n_new", "project_fact", "the port is 1761")
    repo.record_review("n_rej", Decision.REJECTED, decided_by=ACTOR)
    repo.retract("n_ret", retracted_by=ACTOR, reason=None)
    repo.supersede("n_new", "n_old", origin=Origin.USER)
    assert repo.commit(
        CommitPlan(
            origin=Origin.EXTRACTION,
            at=T,
            batch=BatchMark("xb-1", "s1", "extract_v1", ("k1",)),
        )
    )
    assert repo.mark_batch(
        "xb-2", "s1", state=ExtractionState.PENDING, attempts=1, version="extract_v1"
    )

    listing = run(project_slug, settings, capsys, "notes", "list").out
    status_of = {
        line.split(" | ")[0]: line.split(" | ")[2] for line in listing.splitlines()
    }
    assert status_of == {
        "n_live": "live",
        "n_cand": "candidate",
        "n_rej": "rejected",
        "n_ret": "retracted",
        "n_old": "superseded",
        "n_new": "live",
    }
    assert "n_live | project_fact | live | 2026-12-15 | the build uses uv" in listing

    pending = run(project_slug, settings, capsys, "notes", "list", "--pending").out
    assert [line.split(" | ")[0] for line in pending.splitlines()] == ["n_cand"]

    shown = run(project_slug, settings, capsys, "notes", "show", "n_old").out
    assert "status: superseded" in shown and "superseded by: n_new" in shown
    shown = run(project_slug, settings, capsys, "notes", "show", "n_rej").out
    assert f"review: rejected by {ACTOR}" in shown
    missing = run(project_slug, settings, capsys, "notes", "show", "n_nope", code=1)
    assert "unknown note" in missing.err

    status = run(project_slug, settings, capsys, "status").out
    assert "live 2, pending review 1, rejected 1, retracted 1, superseded 1" in status
    assert "extraction: done 1, pending 1, failed 0" in status
    assert "project_fact: 4" in status and "user_preference: 2" in status


def test_edit_supersedes_and_retract_brings_the_old_note_back(
    driver, project_slug, settings, capsys, add
):
    add("n_old", "project_fact", "Deploy uses port 1760")
    new_text = "Deploy uses port 1761"
    new_id = note_id_for(project_slug, NoteKind.PROJECT_FACT, new_text)

    run(project_slug, settings, capsys, "notes", "edit", "n_old", new_text)
    assert "n_old" not in recalled(
        project_slug, settings, capsys, "Deploy uses port 1760"
    )
    assert new_id in recalled(project_slug, settings, capsys, new_text)
    b = backend(driver, project_slug)
    assert b.note_record(new_id).origin == "cli"
    assert b.note_record(new_id).supersedes == ("n_old",)

    run(
        project_slug,
        settings,
        capsys,
        "notes",
        "retract",
        new_id,
        "--reason",
        f"wrong {TOKEN}",
    )
    rec = b.note_record(new_id)
    assert rec.summary.content == "[retracted]" and rec.summary.status == "retracted"
    by, _, reason = rec.retraction
    assert by == ACTOR and "wrong" in reason and TOKEN not in reason
    assert new_id not in recalled(project_slug, settings, capsys, new_text)
    assert "n_old" in recalled(project_slug, settings, capsys, "Deploy uses port 1760")

    out = run(project_slug, settings, capsys, "notes", "retract", new_id)
    assert "already retracted" in out.out


def test_edit_masks_secrets_and_refuses_text_that_is_nothing_after_cleaning(
    driver, project_slug, settings, capsys, add
):
    add("n_old", "project_fact", "key setup")
    run(project_slug, settings, capsys, "notes", "edit", "n_old", f"key is {TOKEN} ok")
    contents = [n.content for n in backend(driver, project_slug).list_notes()]
    assert all(TOKEN not in c for c in contents) and any(
        "[REDACTED]" in c for c in contents
    )

    run(project_slug, settings, capsys, "notes", "edit", "n_old", "   ", code=1)
    run(project_slug, settings, capsys, "notes", "edit", "n_nope", "text", code=1)


def test_rejecting_the_newer_steering_candidate_keeps_the_older_note(
    driver, project_slug, settings, capsys, add, repo
):
    add("n_old", "user_preference", "use tabs")
    repo.record_review("n_old", Decision.ACCEPTED, decided_by=ACTOR)
    add("n_new", "user_preference", "use spaces")
    repo.supersede("n_new", "n_old", origin=Origin.EXTRACTION)

    run(project_slug, settings, capsys, "review", input_fn=scripted("r"))
    assert "n_old" in recalled(project_slug, settings, capsys, "use tabs")
    assert "n_new" not in recalled(project_slug, settings, capsys, "use spaces")


def test_commands_never_create_a_database(driver, settings, capsys):
    got = cli.main(["status", "nosuchproject"], naming=TEST_NAMING, settings=settings)
    assert got == 1 and "brain:" in capsys.readouterr().err
    assert not driver.databases.contains(TEST_NAMING.db_name("nosuchproject"))
