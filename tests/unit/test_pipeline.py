"""One window end to end: spooled job -> LLM -> validated drafts -> CommitPlan -> graph (EXTR-01..05)."""

from datetime import UTC, datetime

import pytest
from fake_embedder import FakeEmbedder
from fake_graph import FakeGraph
from fake_llm import MODEL_ID, RecordedLlm
from secret_corpus import ANT

from typedb_brain.core.extraction_model import BatchMark
from typedb_brain.core.identifiers import EvidenceRole, NoteKind, Origin
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.reconcile import ReconcileConfig, note_id_for
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.extraction import window
from typedb_brain.extraction.pipeline import Ok, run_job
from typedb_brain.extraction.spool import Job
from typedb_brain.extraction.window import Turn, eligible_turns, job_id_for

PROJECT = "taxon"
FILTER = SecretFilter(exact_values=lambda: ())
CFG = ReconcileConfig()
AT = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
USER0 = (
    "Please always run ruff before every commit, and never skip the lint step in this project, "
    "because that is how I like to work on all of my repositories every single day."
)
ASSIST3 = (
    "To rebuild the index I stop the writer, run the migration script, start the writer again "
    "and then wait for the readiness log line before I send any new request to the server."
)


def embedder(ready=True):
    e = FakeEmbedder(EmbeddingConfig("test/fake-8", 8, "", ""), ready=ready)
    e.load()
    return e


def turns(*extra):
    rows = [
        ("user", USER0),
        ("assistant", "Understood, I will keep that in mind. " * 4),
        (
            "user",
            "The project database is called hermes_memory_taxon and lives on port 1760.",
        ),
        ("tool", "stdout: listening on 127.0.0.1:1760"),
        ("assistant", ASSIST3),
        (
            "user",
            "Thanks, that looks right to me and we can continue with the next topic.",
        ),
        *extra,
    ]
    return tuple(Turn(i, r, t, f"k{i}", r == "tool") for i, (r, t) in enumerate(rows))


def job(ts=None, session="s1"):
    ts = turns() if ts is None else ts
    jid = job_id_for(PROJECT, "extract_v1", [t.key for t in ts])
    return Job(jid, "window", PROJECT, session, "extract_v1", AT, ts)


def reply(*notes, links=()):
    return {"notes": list(notes), "links": list(links)}


def note(**kw):
    n = {
        "category": "project_fact",
        "text": "The project database is hermes_memory_taxon on port 1760.",
        "evidence_turn": 2,
        "evidence_quote": "database is called hermes_memory_taxon and lives on port 1760",
        "concepts": ["database"],
        "valid_from": "",
    }
    return n | kw


PREF = note(
    category="user_preference",
    text="Always run ruff before every commit.",
    evidence_turn=0,
    evidence_quote="always run ruff before every commit",
    concepts=["  Ruff ", "ＴａｘＯｎ"],
)
FLOW = note(
    category="learned_workflow",
    text="To rebuild the index: stop the writer, run the migration, restart and wait for readiness.",
    evidence_turn=4,
    evidence_quote="stop the writer, run the migration script, start the writer again",
    concepts=[],
)


def go(j, llm, graph=None, *, ready=True, attempts=0, secret_filter=FILTER):
    return run_job(
        j,
        llm=llm,
        embedder=embedder(ready),
        graph=graph if graph is not None else FakeGraph(),
        secret_filter=secret_filter,
        cfg=CFG,
        attempts=attempts,
        now=AT,
    )


def test_one_window_becomes_one_commit_plan():
    j = job()
    out = go(j, RecordedLlm([reply(PREF, FLOW)]), attempts=1)
    assert isinstance(out, Ok) and out.added == 2
    plan = out.plan
    assert plan.origin == Origin.EXTRACTION and plan.at == AT
    pref, flow = plan.notes
    assert pref.note_id == note_id_for(PROJECT, NoteKind.USER_PREFERENCE, pref.content)
    assert flow.note_id == note_id_for(PROJECT, NoteKind.LEARNED_WORKFLOW, flow.content)
    assert pref.concepts == ("ruff", "taxon")
    assert pref.origin == Origin.EXTRACTION and pref.valid_from == AT
    assert len(pref.embedding) == 8
    roles = {d.note_id: d for d in plan.derivations}
    assert roles[pref.note_id].evidence_role == EvidenceRole.USER
    assert roles[flow.note_id].evidence_role == EvidenceRole.ASSISTANT
    assert {d.extraction_version for d in plan.derivations} == {"extract_v1"}
    assert {d.model_id for d in plan.derivations} == {MODEL_ID}
    assert {d.session_id for d in plan.derivations} == {"s1"}
    assert plan.batch == BatchMark(
        j.job_id, "s1", "extract_v1", tuple(t.key for t in j.turns), 1
    )
    assert len(plan.batch.message_keys) == 6


def test_a_dated_note_uses_that_date_and_links_stay_inside_the_plan():
    links = [{"from_note": 0, "to_note": 1, "kind": "related"}]
    out = go(
        job(), RecordedLlm([reply(note(valid_from="2026-11-30"), FLOW, links=links)])
    )
    first, second = out.plan.notes
    assert first.valid_from == datetime(2026, 11, 30, tzinfo=UTC)
    (link,) = out.plan.links
    assert (link.kind.value, link.source, link.target) == (
        "related",
        first.note_id,
        second.note_id,
    )


def test_a_second_pass_changes_nothing():
    j, g = job(), FakeGraph()
    first = go(j, RecordedLlm([reply(PREF, FLOW)]))
    assert g.commit(first.plan) is True
    assert len(g.notes) == 2
    llm = RecordedLlm()
    again = go(j, llm, g)
    assert llm.calls == [] and again.plan.notes == ()
    assert g.commit(again.plan) is False
    assert len(g.notes) == 2


def test_a_draft_holding_a_secret_is_dropped_and_the_rest_survive():
    leaky = note(
        text=f"The deploy key is {ANT} for staging use.",
        evidence_turn=2,
        evidence_quote="database is called hermes_memory_taxon",
    )
    out = go(job(), RecordedLlm([reply(leaky, PREF)]))
    assert [n.kind for n in out.plan.notes] == [NoteKind.USER_PREFERENCE]
    assert ANT not in repr(out.plan)


def test_a_masked_concept_is_dropped():
    f = SecretFilter(exact_values=lambda: ("hunter2secret",))
    n = note(concepts=["Hunter2Secret", "Ruff"])
    out = go(job(), RecordedLlm([reply(n)]), secret_filter=f)
    assert out.plan.notes[0].concepts == ("ruff",)


def test_the_prompt_holds_no_secret_the_window_held():
    messages = [
        {"role": "user", "content": USER0 + f" My key is {ANT} ok."},
        {"role": "assistant", "content": ASSIST3 + " " + ASSIST3},
    ]
    ts = tuple(eligible_turns(messages, FILTER))
    llm = RecordedLlm([reply()])
    out = go(job(ts), llm)
    assert isinstance(out, Ok) and len(llm.calls) == 1
    assert ANT not in llm.calls[0]["text"] and "[0] user:" in llm.calls[0]["text"]
    assert llm.calls[0]["schema_name"] == "typedb_brain_extract_v1"


def test_a_window_not_worth_extracting_only_marks_the_batch():
    j = job((Turn(0, "user", "ok", "k0", False),))
    llm = RecordedLlm()
    out = go(j, llm)
    assert (
        llm.calls == []
        and out.plan.notes == ()
        and out.plan.batch.message_keys == ("k0",)
    )


@pytest.mark.parametrize(
    "bad", [None, {"notes": "x", "links": []}, [], {"notes": [], "links": 1}]
)
def test_an_unusable_reply_is_a_retry(bad):
    from typedb_brain.extraction.pipeline import Retry

    assert go(job(), RecordedLlm([bad])) == Retry("llm" if bad is None else "invalid")


def test_not_ready_embedder_is_a_retry_without_an_llm_call():
    from typedb_brain.extraction.pipeline import Retry

    llm = RecordedLlm()
    assert go(job(), llm, ready=False) == Retry("embedder") and llm.calls == []


def test_window_uses_the_shared_normaliser():
    assert not hasattr(window, "_norm") and window.norm_text is not None
