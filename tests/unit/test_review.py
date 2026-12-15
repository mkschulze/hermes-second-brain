"""ReviewService and the curation handlers over a fake store (REVW-01, REVW-03, REVW-04, STOR-07, D-18)."""

import datetime as dtm

import pytest

from typedb_brain.cli import notes as cli_notes
from typedb_brain.core.extraction_model import (
    PlannedReview,
    PlannedSupersession,
)
from typedb_brain.core.identifiers import Decision, NoteKind, Origin
from typedb_brain.core.ports import NoteRecord, NoteSummary, StatusCounts
from typedb_brain.core.reconcile import note_id_for
from typedb_brain.core.review import ReviewService
from typedb_brain.core.secrets import SecretFilter

T = dtm.datetime(2026, 12, 15, 9, 0, tzinfo=dtm.UTC)
CLEAN = SecretFilter(exact_values=tuple)


def _record(note_id, kind, status, *, review=None, content="some text"):
    summary = NoteSummary(note_id, kind, status, T, content)
    return NoteRecord(summary, "extraction", T, "h", review, None, (), (), (), ())


class FakeStore:
    def __init__(self, *records):
        self.records = {r.summary.note_id: r for r in records}
        self.reviews, self.commits, self.retractions = [], [], []

    def list_notes(self, *, pending_only=False):
        return [
            r.summary
            for r in self.records.values()
            if not pending_only or r.summary.status == "candidate"
        ]

    def note_record(self, note_id):
        return self.records.get(note_id)

    def record_review(self, note_id, decision, *, decided_by):
        self.reviews.append((note_id, decision, decided_by))
        return True

    def commit(self, plan):
        self.commits.append(plan)
        return True

    def retract(self, note_id, *, retracted_by, reason=None, redact=True):
        self.retractions.append((note_id, retracted_by, reason))
        return len(self.retractions) == 1

    def status_counts(self):
        return StatusCounts({"project_fact": 1}, 1, 0, 0, 0, 0, {})


class Emb:
    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]


CANDIDATE = _record("n_c1", "user_preference", "candidate")
LIVE = _record("n_live", "project_fact", "live")
DECIDED = _record(
    "n_dec", "user_preference", "rejected", review=("rejected", "cli:a", T)
)


def test_accept_and_reject_only_act_on_candidates():
    store = FakeStore(
        CANDIDATE, LIVE, DECIDED, _record("n_c2", "user_preference", "candidate")
    )
    svc = ReviewService(store)
    assert svc.accept("n_c1", decided_by="cli:me") == "accepted"
    assert svc.reject("n_c2", decided_by="cli:me") == "rejected"
    assert store.reviews == [
        ("n_c1", Decision.ACCEPTED, "cli:me"),
        ("n_c2", Decision.REJECTED, "cli:me"),
    ]
    assert svc.accept("n_live", decided_by="cli:me") == "not a candidate"
    assert svc.reject("n_dec", decided_by="cli:me") == "already decided"
    assert svc.accept("n_nope", decided_by="cli:me") == "unknown note"
    assert len(store.reviews) == 2


def test_a_lost_race_reports_already_decided():
    store = FakeStore(CANDIDATE)
    store.record_review = lambda *a, **k: (
        False
    )  # the schema refused the second decision
    assert ReviewService(store).accept("n_c1", decided_by="cli:me") == "already decided"


def test_edit_a_live_fact_supersedes_without_review():
    store = FakeStore(LIVE)
    out = ReviewService(store, clock=lambda: T).edit(
        "n_live",
        CLEAN.clean("new text"),
        project="p",
        embedder=Emb(),
        decided_by="cli:me",
    )
    new_id = note_id_for("p", NoteKind.PROJECT_FACT, "new text")
    assert out == ("edited", new_id)
    (plan,) = store.commits
    (note,) = plan.notes
    assert (note.note_id, note.kind, note.origin) == (
        new_id,
        NoteKind.PROJECT_FACT,
        Origin.CLI,
    )
    assert note.embedding == (1.0, 0.0) and note.content == "new text"
    assert plan.supersessions == (PlannedSupersession(new_id, "n_live"),)
    assert plan.reviews == ()


def test_edit_a_steering_note_is_accepted_at_once():
    store = FakeStore(CANDIDATE)
    _, new_id = ReviewService(store).edit(
        "n_c1",
        CLEAN.clean("prefer tabs"),
        project="p",
        embedder=Emb(),
        decided_by="cli:me",
    )
    assert store.commits[0].reviews == (
        PlannedReview(new_id, Decision.ACCEPTED, "cli:me"),
    )


def test_edit_refuses_retracted_unknown_and_identical():
    store = FakeStore(_record("n_r", "project_fact", "retracted"), LIVE)
    svc = ReviewService(store)
    args = {"project": "p", "embedder": Emb(), "decided_by": "cli:me"}
    assert svc.edit("n_r", CLEAN.clean("x"), **args) == ("retracted", None)
    assert svc.edit("n_nope", CLEAN.clean("x"), **args) == ("unknown note", None)
    same = note_id_for("p", NoteKind.PROJECT_FACT, "same")
    store.records[same] = _record(same, "project_fact", "live")
    assert svc.edit(same, CLEAN.clean("same"), **args) == ("unchanged", None)
    assert store.commits == []


def test_retract_reports_each_outcome():
    store = FakeStore(LIVE)
    svc = ReviewService(store)
    assert svc.retract("n_live", retracted_by="cli:me") == "retracted"
    assert svc.retract("n_live", retracted_by="cli:me") == "already retracted"
    assert svc.retract("n_nope", retracted_by="cli:me") == "unknown note"


def _scripted(*keys):
    keys = iter(keys)

    def read(_prompt):
        try:
            return next(keys)
        except StopIteration:
            raise EOFError from None

    return read


def _three():
    return FakeStore(
        *(_record(f"n_c{i}", "user_preference", "candidate") for i in (1, 2, 3))
    )


def test_review_loop_accepts_rejects_skips_and_reasks_on_unknown_key():
    store, lines = _three(), []
    code = cli_notes.review(
        ReviewService(store),
        input_fn=_scripted("a", "r", "x", "s", "q"),
        out=lines.append,
    )
    assert code == 0
    assert [(n, d) for n, d, _ in store.reviews] == [
        ("n_c1", Decision.ACCEPTED),
        ("n_c2", Decision.REJECTED),
    ]
    assert "unknown key" in lines and lines[-1] == "accepted 1, rejected 1, skipped 1"
    assert all(by.startswith("cli:") for _, _, by in store.reviews)


def test_review_loop_quit_and_end_of_input_stop_early():
    for keys in (("q",), ()):  # () is EOF at the first prompt
        store, lines = _three(), []
        cli_notes.review(
            ReviewService(store), input_fn=_scripted(*keys), out=lines.append
        )
        assert store.reviews == []
        assert lines[-1] == "accepted 0, rejected 0, skipped 0"


def test_review_with_nothing_pending():
    lines = []
    cli_notes.review(ReviewService(FakeStore(LIVE)), out=lines.append)
    assert lines == ["no pending candidates"]


def test_printed_note_text_loses_terminal_escapes():
    store = FakeStore(
        _record("n_esc", "project_fact", "live", content="a\x1b[31mred\x9b\x07b\nc")
    )
    lines = []
    cli_notes.notes_list(ReviewService(store), pending=False, out=lines.append)
    cli_notes.notes_show(ReviewService(store), "n_esc", out=lines.append)
    text = "\n".join(lines)
    assert "\x1b" not in text and "\x9b" not in text and "\x07" not in text
    assert "a[31mredb" in text


def test_notes_list_line_and_empty():
    lines = []
    cli_notes.notes_list(
        ReviewService(FakeStore(LIVE)), pending=False, out=lines.append
    )
    assert lines == ["n_live | project_fact | live | 2026-12-15 | some text"]
    lines.clear()
    cli_notes.notes_list(ReviewService(FakeStore()), pending=False, out=lines.append)
    assert lines == ["no notes"]


def test_notes_show_prints_every_section():
    rec = NoteRecord(
        NoteSummary("n_s", "project_fact", "superseded", T, "txt"),
        "cli",
        T,
        "h",
        ("accepted", "cli:me", T),
        ("cli:me", T, "wrong"),
        ("n_old",),
        ("n_new",),
        (("supports", "n_x"),),
        (("s1", "user", "extract_v1"),),
    )
    lines = []
    assert (
        cli_notes.notes_show(ReviewService(FakeStore(rec)), "n_s", out=lines.append)
        == 0
    )
    text = "\n".join(lines)
    for expected in (
        "kind: project_fact",
        "status: superseded",
        "review: accepted by cli:me",
        "retraction: by cli:me",
        "reason wrong",
        "supersedes: n_old",
        "superseded by: n_new",
        "link: supports -> n_x",
        "derivation: session s1, evidence user, version extract_v1",
    ):
        assert expected in text


def test_notes_show_unknown_id_returns_1(capsys):
    assert cli_notes.notes_show(ReviewService(FakeStore()), "n_none") == 1
    assert "unknown note" in capsys.readouterr().err


def test_status_lines():
    lines = []
    cli_notes.status(ReviewService(FakeStore()), out=lines.append)
    assert lines[-2:] == [
        "live 1, pending review 0, rejected 0, retracted 0, superseded 0",
        "extraction: done 0, pending 0, failed 0",
    ]


def test_edit_masks_secrets_and_refuses_empty(capsys):
    store = FakeStore(LIVE)
    svc = ReviewService(store, clock=lambda: T)
    token = "sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE"
    assert (
        cli_notes.notes_edit(
            svc, "n_live", f"key {token} here", project="p", embedder=Emb()
        )
        == 0
    )
    assert token not in store.commits[0].notes[0].content
    assert cli_notes.notes_edit(svc, "n_live", "   ", project="p", embedder=Emb()) == 1
    assert cli_notes.notes_edit(svc, "n_live", token, project="p", embedder=Emb()) == 1
    assert len(store.commits) == 1


def test_retract_reason_is_masked():
    store = FakeStore(LIVE)
    token = "sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE"
    out = []
    assert (
        cli_notes.notes_retract(
            ReviewService(store), "n_live", f"bad {token}", out=out.append
        )
        == 0
    )
    assert token not in store.retractions[0][2] and out == ["retracted"]
    cli_notes.notes_retract(ReviewService(store), "n_live", None, out=out.append)
    assert out[-1] == "already retracted"


@pytest.mark.parametrize("who", ["", "sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE", "A Name"])
def test_actor_is_always_a_valid_id(monkeypatch, who):
    monkeypatch.setattr(cli_notes.getpass, "getuser", lambda: who)
    assert cli_notes._actor().startswith("cli:")
    assert who not in cli_notes._actor() or who == ""
