"""One window end to end: spooled job -> LLM -> validated drafts -> CommitPlan -> graph (EXTR-01..05)."""

from datetime import UTC, datetime

import pytest
from conftest import TEST_EMBEDDING
from fake_embedder import FakeEmbedder
from fake_graph import FakeGraph
from fake_llm import MODEL_ID, RecordedLlm
from secret_corpus import ANT

from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import OpenProject
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.extraction_model import BatchMark
from typedb_brain.core.identifiers import EvidenceRole, NoteKind, Origin
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.reconcile import ReconcileConfig, note_id_for
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.extraction import window
from typedb_brain.extraction.pipeline import Ok, run_job
from typedb_brain.extraction.spool import Job
from typedb_brain.extraction.window import Turn, eligible_turns, job_id_for

from .test_repository_guards import FakeDriver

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


def go(
    j,
    llm,
    graph=None,
    *,
    ready=True,
    attempts=0,
    secret_filter=FILTER,
    emb=None,
    cfg=CFG,
):
    return run_job(
        j,
        llm=llm,
        embedder=emb or embedder(ready),
        graph=graph if graph is not None else FakeGraph(),
        secret_filter=secret_filter,
        cfg=cfg,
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


def test_a_plan_with_concepts_passes_the_repository_write_boundary():
    # FakeGraph takes any str; the real Repository.commit requires CleanText concepts (0, 1, 2 here)
    driver = FakeDriver(
        empty={queries.BATCH_DONE, queries.BATCH_EXISTS, queries.MENTION_EXISTS}
    )
    repo = Repository(driver, OpenProject("test_x", 1, TEST_EMBEDDING))
    out = go(job(), RecordedLlm([reply(PREF, FLOW, note())]))
    pref, _, fact = out.plan.notes
    assert repo.commit(out.plan)
    mentions = {
        (r["i"], r["n"])
        for text, rows in driver.queries
        if text == queries.PUT_MENTION
        for r in rows
    }
    assert mentions == {
        (pref.note_id, "ruff"),
        (pref.note_id, "taxon"),
        (fact.note_id, "database"),
    }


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


def test_a_host_masked_draft_is_dropped_and_the_rest_survive():
    masked = note(
        text="The deploy key is sk-ant...wxyz for staging use.",
        evidence_turn=2,
        evidence_quote="database is called hermes_memory_taxon",
    )
    out = go(job(), RecordedLlm([reply(masked, PREF)]))
    assert [n.kind for n in out.plan.notes] == [NoteKind.USER_PREFERENCE]
    assert "sk-ant" not in repr(out.plan)


def test_a_masked_concept_name_is_dropped():
    n = note(concepts=["sk-ant...wxyz", "Ruff"])
    out = go(job(), RecordedLlm([reply(n)]))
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


# ---- Task 2: dedup and reconcile -----------------------------------------------------------------
import math
import re
from pathlib import Path

from typedb_brain.core.extraction_model import (
    CommitPlan,
    PlannedNote,
    PlannedRetraction,
)
from typedb_brain.extraction.pipeline import Disabled, Retry

DIM = 64
OLD = datetime(2026, 1, 1, tzinfo=UTC)
Q = "database is called hermes_memory_taxon"


def vec(cos, base=0, other=1):
    v = [0.0] * DIM
    v[base], v[other] = cos, math.sqrt(1 - cos * cos)
    return v


class Mapped:
    """text -> given vector; any other text gets its own axis, so unrelated texts have cosine 0."""

    model_id, dim, prefix_fingerprint, ready = "test/mapped", DIM, "", True

    def __init__(self, table):
        self.table, self._next = dict(table), DIM - 1

    def embed_documents(self, texts):
        out = []
        for t in texts:
            if t not in self.table:
                self.table[t] = vec(1.0, self._next, self._next - 1)
                self._next -= 2
            out.append(self.table[t])
        return out


def seed(g, text, v, *, kind=NoteKind.PROJECT_FACT, origin=Origin.EXTRACTION):
    nid = note_id_for(PROJECT, kind, text)
    n = PlannedNote(nid, kind, FILTER.clean(text), OLD, origin, tuple(v))
    g.commit(CommitPlan(origin, AT, notes=(n,)))
    return nid


def pn(text, **kw):
    return note(text=text, evidence_turn=2, evidence_quote=Q, **kw)


def rec(*decisions):
    return {
        "decisions": [
            {"item": i, "decision": d, "target": t, "evidence_quote": q}
            for i, (d, t, q) in enumerate(decisions)
        ]
    }


NEW = "The project database lives on port 1760."
OLDER = "The project database listens on port 1760 for every client."


def test_an_exact_match_in_any_category_is_a_no_op_even_when_retracted():
    g = FakeGraph()
    nid = seed(g, NEW, vec(1.0), kind=NoteKind.LEARNED_WORKFLOW)
    g.commit(CommitPlan(Origin.CLI, AT, retractions=(PlannedRetraction(nid, "u"),)))
    llm = RecordedLlm([reply(pn(NEW))])
    out = go(job(), llm, g)
    assert out.plan.notes == () and out.plan.derivations == ()
    assert len(llm.calls) == 1 and len(g.notes) == 1


@pytest.mark.parametrize(
    ("evidence", "expect"), [(2, "user"), (4, None)], ids=["user", "assistant"]
)
def test_duplicate_band_adds_no_note_and_only_user_words_add_evidence(evidence, expect):
    g = FakeGraph()
    old = seed(g, OLDER, vec(1.0))
    emb = Mapped({NEW: vec(0.98)})
    quote = (
        "project database is called hermes_memory_taxon and lives on port 1760"
        if evidence == 2
        else "stop the writer"
    )
    n = note(text=NEW, evidence_turn=evidence, evidence_quote=quote)
    out = go(job(), RecordedLlm([reply(n)]), g, emb=emb)
    assert out.plan.notes == ()
    got = [(d.note_id, d.evidence_role.value) for d in out.plan.derivations]
    assert got == ([] if expect is None else [(old, expect)])


@pytest.mark.parametrize("status", ["rejected", "candidate"])
def test_a_duplicate_of_a_rejected_or_candidate_note_does_nothing(status):
    g = FakeGraph()
    if status == "rejected":
        old = seed(g, OLDER, vec(1.0))
        g.decisions[old] = {"rejected"}
    else:
        seed(g, OLDER, vec(1.0), kind=NoteKind.USER_PREFERENCE)
    out = go(job(), RecordedLlm([reply(pn(NEW))]), g, emb=Mapped({NEW: vec(0.98)}))
    assert out.plan.notes == () and out.plan.derivations == ()


def test_a_changed_number_goes_to_reconcile_not_duplicate():
    g = FakeGraph()
    seed(g, "The project database listens on port 1750 for all clients.", vec(1.0))
    llm = RecordedLlm([reply(pn(NEW)), rec(("add", 0, ""))])
    out = go(job(), llm, g, emb=Mapped({NEW: vec(0.98)}))
    assert len(llm.calls) == 2 and out.added == 1


@pytest.mark.parametrize(
    ("decision", "notes", "link"),
    [
        ("add", 1, None),
        ("duplicate", 0, None),
        ("refines", 1, "refines"),
        ("related", 1, "related"),
        ("contradicts", 1, "contradicts"),
    ],
)
def test_one_reconcile_call_maps_each_decision(decision, notes, link):
    g = FakeGraph()
    old = seed(g, OLDER, vec(1.0))
    target = 0 if decision == "add" else 1
    llm = RecordedLlm([reply(pn(NEW)), rec((decision, target, ""))])
    out = go(job(), llm, g, emb=Mapped({NEW: vec(0.8)}))
    assert len(llm.calls) == 2 and len(out.plan.notes) == notes
    assert [(k.kind.value, k.target) for k in out.plan.links] == (
        [] if link is None else [(link, old)]
    )
    shown = llm.calls[1]["text"]
    assert "[1]" in shown and old not in shown
    assert llm.calls[1]["schema_name"] == "typedb_brain_reconcile_v1"


def _four(g):
    texts = [
        f"The project database setting number {i} is configured." for i in range(4)
    ]
    olds = [
        f"The project database setting number {i} was configured." for i in range(4)
    ]
    for i, t in enumerate(olds):
        seed(g, t, vec(1.0, i * 2, i * 2 + 1))
    return texts, {t: vec(0.8, i * 2, i * 2 + 1) for i, t in enumerate(texts)}


def test_supersedes_needs_every_gate_and_at_most_three_per_window():
    g = FakeGraph()
    texts, table = _four(g)
    quote = "lives on port 1760"  # verbatim in the user turn
    llm = RecordedLlm(
        [reply(*[pn(t) for t in texts]), rec(*[("supersedes", 1, quote)] * 4)]
    )
    out = go(job(), llm, g, emb=Mapped(table))
    assert len(out.plan.supersessions) == 3 and len(out.plan.notes) == 4
    assert [k.kind.value for k in out.plan.links] == ["contradicts"]


def test_a_supersede_quoting_an_assistant_turn_becomes_contradicts():
    g = FakeGraph()
    old = seed(g, OLDER, vec(1.0))
    quote = "stop the writer, run the migration"  # assistant words only
    llm = RecordedLlm([reply(pn(NEW)), rec(("supersedes", 1, quote))])
    out = go(job(), llm, g, emb=Mapped({NEW: vec(0.8)}))
    assert out.plan.supersessions == ()
    assert [(k.kind.value, k.target) for k in out.plan.links] == [("contradicts", old)]
    assert len(out.plan.notes) == 1


def test_a_passing_supersede_replaces_the_target():
    g = FakeGraph()
    old = seed(g, OLDER, vec(1.0))
    llm = RecordedLlm([reply(pn(NEW)), rec(("supersedes", 1, "lives on port 1760"))])
    out = go(job(), llm, g, emb=Mapped({NEW: vec(0.8)}))
    (s,) = out.plan.supersessions
    assert (s.older, out.plan.links) == (old, ())
    assert g.commit(out.plan) and not g.is_recallable(old)


def test_every_supersession_comes_from_the_gate():
    path = Path(__file__).parents[2] / "src/typedb_brain/extraction/pipeline.py"
    src = path.read_text().split("def run_mirror")[0]  # run_job only
    assert len(re.findall(r"PlannedSupersession\(", src)) == 1
    assert src.index("gate_supersede(") < src.index("PlannedSupersession(c.note_id")


def test_a_model_duplicate_of_a_near_miss_is_only_related():
    g = FakeGraph()
    old = seed(
        g, "The project database listens on port 1750 for all clients.", vec(1.0)
    )
    llm = RecordedLlm([reply(pn(NEW)), rec(("duplicate", 1, ""))])
    out = go(job(), llm, g, emb=Mapped({NEW: vec(0.98)}))
    assert len(out.plan.notes) == 1
    assert [(k.kind.value, k.target) for k in out.plan.links] == [("related", old)]


def test_a_model_duplicate_that_passes_the_guard_drops_the_note():
    g = FakeGraph()
    seed(g, OLDER, vec(1.0))
    llm = RecordedLlm([reply(pn(NEW)), rec(("duplicate", 1, ""))])
    out = go(job(), llm, g, emb=Mapped({NEW: vec(0.8)}))
    assert out.plan.notes == () and out.plan.links == ()


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        (None, Retry("llm")),
        ({"decisions": "x"}, Retry("invalid")),
        (PermissionError(), Disabled("host_refused")),
    ],
)
def test_reconcile_failures(second, expected):
    g = FakeGraph()
    seed(g, OLDER, vec(1.0))
    llm = RecordedLlm([reply(pn(NEW)), second])
    assert go(job(), llm, g, emb=Mapped({NEW: vec(0.8)})) == expected


def test_the_extraction_call_being_refused_disables():
    assert go(job(), RecordedLlm([PermissionError()])) == Disabled("host_refused")


def test_a_paraphrase_in_a_later_window_leaves_one_note():
    g = FakeGraph()
    emb = Mapped({NEW: vec(1.0), OLDER: vec(0.97)})
    first = go(job(), RecordedLlm([reply(pn(NEW))]), g, emb=emb)
    assert g.commit(first.plan)
    later = tuple(
        Turn(t.index, t.role, t.text, f"m{t.index}", t.untrusted) for t in turns()
    )
    second = go(job(later), RecordedLlm([reply(pn(OLDER))]), g, emb=emb)
    assert second.plan.notes == () and g.commit(second.plan)
    assert len(g.notes) == 1


def test_links_only_join_notes_created_in_this_plan():
    g = FakeGraph()
    seed(g, OLDER, vec(1.0))
    links = [{"from_note": 0, "to_note": 1, "kind": "related"}]
    other = pn("An unrelated second fact about the project.")
    out = go(
        job(),
        RecordedLlm([reply(pn(NEW), other, links=links)]),
        g,
        emb=Mapped({NEW: vec(0.98)}),
    )
    assert len(out.plan.notes) == 1 and out.plan.links == ()


# ---- Task 3: MEMORY.md mirror --------------------------------------------------------------------
from typedb_brain.extraction.pipeline import run_mirror
from typedb_brain.extraction.spool import MirrorOp

MEM = "The staging database listens on port 1761 for tests."
MEM2 = "The staging database listens on port 1762 for tests."


def mirror_job(action, content, previous=None, session="s9"):
    op = MirrorOp(
        action,
        FILTER.clean(content),
        None if previous is None else FILTER.clean(previous),
    )
    return Job("xm-" + "0" * 40, "mirror", PROJECT, session, "extract_v1", AT, (), op)


def mirror(j, g, emb=None):
    return run_mirror(
        j, embedder=emb or embedder(), graph=g, secret_filter=FILTER, cfg=CFG, now=AT
    )


def test_mirror_add_creates_a_live_memory_write_note():
    g = FakeGraph()
    out = mirror(mirror_job("add", MEM), g)
    (n,) = out.plan.notes
    assert (n.kind, n.origin) == (NoteKind.PROJECT_FACT, Origin.MEMORY_WRITE)
    assert n.note_id == note_id_for(PROJECT, NoteKind.PROJECT_FACT, MEM)
    (d,) = out.plan.derivations
    assert (d.evidence_role, d.session_id) == (EvidenceRole.ASSISTANT, "s9")
    assert out.plan.batch is None
    g.commit(out.plan)
    assert g.is_recallable(n.note_id)


def test_the_same_text_from_extraction_and_the_mirror_is_one_note():
    g = FakeGraph()
    seed(g, MEM, vec(1.0))
    assert mirror(mirror_job("add", MEM), g).plan.notes == ()


def test_mirror_add_next_to_a_duplicate_band_note_is_empty():
    g = FakeGraph()
    seed(g, MEM2, vec(1.0))
    emb = Mapped({MEM: vec(0.99)})
    # numbers differ (1761 vs 1762): the guard keeps it out of the duplicate band
    assert len(mirror(mirror_job("add", MEM), g, emb).plan.notes) == 1
    g2 = FakeGraph()
    seed(g2, "The staging database listens on port 1761 for every test.", vec(1.0))
    assert mirror(mirror_job("add", MEM), g2, emb).plan.notes == ()


def test_mirror_with_an_unready_embedder_is_a_retry():
    assert mirror(mirror_job("add", MEM), FakeGraph(), embedder(False)) == Retry(
        "embedder"
    )


def test_mirror_replace_supersedes_only_a_note_it_created():
    g = FakeGraph()
    old = mirror(mirror_job("add", MEM), g).plan
    g.commit(old)
    old_id = old.notes[0].note_id
    out = mirror(mirror_job("replace", MEM2, MEM), g)
    (n,) = out.plan.notes
    (s,) = out.plan.supersessions
    assert (s.newer, s.older) == (n.note_id, old_id)
    # an extracted old note is not touched: a plain add
    g2 = FakeGraph()
    seed(g2, MEM, vec(1.0))
    out = mirror(mirror_job("replace", MEM2, MEM), g2, Mapped({}))
    assert len(out.plan.notes) == 1 and out.plan.supersessions == ()
    # the new text already exists: only the supersession
    g.commit(mirror(mirror_job("add", MEM2), g).plan)
    out = mirror(mirror_job("replace", MEM2, MEM), g)
    assert out.plan.notes == () and len(out.plan.supersessions) == 1


def test_mirror_remove_retracts_softly_and_only_what_the_mirror_made():
    g = FakeGraph()
    plan = mirror(mirror_job("add", MEM), g).plan
    g.commit(plan)
    nid = plan.notes[0].note_id
    before = dict(g.notes[nid])
    out = mirror(mirror_job("remove", MEM, MEM), g)
    (r,) = out.plan.retractions
    assert (r.note_id, r.retracted_by, r.reason, r.redact) == (
        nid,
        "mirror:s9",
        "memory.md remove",
        False,
    )
    g.commit(out.plan)
    assert not g.is_recallable(nid)
    assert nid not in [
        n.note_id for n in g.neighbours(before["vector"], limit=5, floor=0.1)
    ]
    assert g.notes[nid]["content"] == before["content"]
    assert g.notes[nid]["vector"] == before["vector"]


def test_mirror_remove_without_a_target_or_for_an_extracted_note_is_empty():
    g = FakeGraph()
    seed(g, MEM, vec(1.0))
    for j in (mirror_job("remove", MEM, MEM), mirror_job("remove", MEM, None)):
        assert mirror(j, g).plan.retractions == ()
    assert mirror(mirror_job("remove", MEM, MEM2), g).plan.retractions == ()
