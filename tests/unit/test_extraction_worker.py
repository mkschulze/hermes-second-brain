"""The worker lifecycle: attempts, batch state, spool cleanup only after the writer committed (D-09, D-10)."""

from datetime import UTC, datetime

import pytest
from fake_embedder import FakeEmbedder
from fake_graph import FakeGraph
from fake_llm import RecordedLlm

from typedb_brain.adapters.typedb.errors import BrainError
from typedb_brain.core.extraction_model import BatchMark, CommitPlan
from typedb_brain.core.identifiers import ExtractionState, Origin
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.reconcile import ReconcileConfig
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.extraction.spool import Job, MirrorOp, Spool
from typedb_brain.extraction.window import Turn, job_id_for
from typedb_brain.extraction.worker import ExtractionWorker

PROJECT = "taxon"
FILTER = SecretFilter(exact_values=lambda: ())
AT = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
USER = (
    "The project database is called hermes_memory_taxon and lives on port 1760, "
    "and every other service in this project talks to it through the local socket only. "
) * 3
NOTE = {
    "category": "project_fact",
    "text": "The project database is hermes_memory_taxon on port 1760.",
    "evidence_turn": 0,
    "evidence_quote": "database is called hermes_memory_taxon and lives on port 1760",
    "concepts": [],
    "valid_from": "",
}
GOOD = {"notes": [NOTE], "links": []}


def embedder(ready=True):
    e = FakeEmbedder(EmbeddingConfig("test/fake-8", 8, "", ""), ready=ready)
    e.load()
    return e


class Queue:
    """enqueue(label, fn): runs fn(backend) at once, like an idle writer thread."""

    def __init__(self, backend):
        self.backend, self.labels = backend, []

    def __call__(self, label, fn):
        self.labels.append(label)
        fn(self.backend)


@pytest.fixture
def env(tmp_path):
    spool, graph = Spool(tmp_path), FakeGraph()
    worker = ExtractionWorker(
        project=PROJECT,
        spool=spool,
        secret_filter=FILTER,
        cfg=ReconcileConfig(),
        clock=lambda: AT,
    )
    return spool, graph, worker, Queue(graph)


def window_job(spool, text=USER, session="s1"):
    ts = (Turn(0, "user", FILTER.clean(text), "k0", False),)
    job = Job(
        job_id_for(PROJECT, "extract_v1", ["k0"]),
        "window",
        PROJECT,
        session,
        "extract_v1",
        AT,
        ts,
    )
    spool.write(job)
    return job


def run(worker, job_id, graph, llm, q, emb=None):
    return worker.process(
        job_id, graph=graph, llm=llm, embedder=emb or embedder(), enqueue=q
    )


def test_a_good_job_is_committed_then_the_spool_file_goes(env):
    spool, graph, worker, q = env
    job = window_job(spool)
    llm = RecordedLlm([GOOD])
    assert run(worker, job.job_id, graph, llm, q) == "committed"
    assert q.labels == ["extraction"] and len(graph.notes) == 1
    assert spool.pending() == [] and spool.covered("s1") == {"k0"}
    assert graph.batch_state(job.job_id).state == ExtractionState.DONE


def test_the_file_stays_when_the_writer_fails_before_the_commit(env):
    spool, graph, worker, _ = env
    job = window_job(spool)

    def broken(label, fn):
        raise OSError("writer down")

    with pytest.raises(OSError):
        run(worker, job.job_id, graph, RecordedLlm([GOOD]), broken)
    assert spool.pending() == [job.job_id]


def test_a_done_batch_is_skipped_without_an_llm_call(env):
    spool, graph, worker, q = env
    job = window_job(spool)
    graph.commit(
        CommitPlan(
            Origin.EXTRACTION,
            AT,
            BatchMark(job.job_id, "s1", "extract_v1", ("k0",), 1),
        )
    )
    llm = RecordedLlm()
    assert run(worker, job.job_id, graph, llm, q) == "skipped"
    assert llm.calls == [] and spool.pending() == [] and q.labels == []


def test_a_failed_batch_is_moved_aside_not_deleted(env, tmp_path):
    spool, graph, worker, q = env
    job = window_job(spool)
    graph.mark_batch(
        job.job_id, "s1", state=ExtractionState.FAILED, attempts=5, version="extract_v1"
    )
    assert run(worker, job.job_id, graph, RecordedLlm(), q) == "skipped"
    assert spool.pending() == []
    assert (tmp_path / "failed" / f"{job.job_id}.jsonl").exists()


def test_a_missing_or_corrupt_file_is_missing(env, tmp_path):
    spool, graph, worker, q = env
    assert run(worker, "xb-" + "a" * 40, graph, RecordedLlm(), q) == "missing"
    job = window_job(spool)
    (tmp_path / "jobs" / f"{job.job_id}.jsonl").write_text("not json\n")
    assert run(worker, job.job_id, graph, RecordedLlm(), q) == "missing"


def test_a_retry_records_pending_and_one_attempt_per_instance(env):
    spool, graph, worker, q = env
    job = window_job(spool)
    llm = RecordedLlm([None])
    assert run(worker, job.job_id, graph, llm, q) == "deferred"
    assert q.labels == ["batch_state"]
    state = graph.batch_state(job.job_id)
    assert (state.state, state.attempts) == (ExtractionState.PENDING, 1)
    assert spool.pending() == [job.job_id]
    assert run(worker, job.job_id, graph, llm, q) == "deferred"
    assert len(llm.calls) == 1  # no second attempt in this instance


def test_the_fifth_failure_marks_failed_and_keeps_the_file(env, tmp_path):
    spool, graph, worker, q = env
    job = window_job(spool)
    graph.mark_batch(
        job.job_id,
        "s1",
        state=ExtractionState.PENDING,
        attempts=4,
        version="extract_v1",
    )
    assert run(worker, job.job_id, graph, RecordedLlm([None]), q) == "failed"
    state = graph.batch_state(job.job_id)
    assert (state.state, state.attempts) == (ExtractionState.FAILED, 5)
    assert spool.pending() == []
    assert (tmp_path / "failed" / f"{job.job_id}.jsonl").exists()  # kept for inspection


class FailingCommit(FakeGraph):
    """A graph whose commit raises, like a poison or malformed plan on the writer."""

    def commit(self, plan):
        raise ValueError("poison")


def test_a_commit_that_always_fails_records_an_attempt_and_reaches_failed(
    tmp_path,
):
    spool, graph = Spool(tmp_path), FailingCommit()
    job = window_job(spool)
    for session, expected in ((1, "pending"), (2, "pending")):
        w = ExtractionWorker(
            project=PROJECT,
            spool=spool,
            secret_filter=FILTER,
            cfg=ReconcileConfig(),
            max_attempts=2,
            clock=lambda: AT,
        )  # a new instance is a new session
        llm = RecordedLlm([GOOD])
        with pytest.raises(ValueError):
            run(w, job.job_id, graph, llm, Queue(graph))
        state = graph.batch_state(job.job_id)
        assert (state.state.value, state.attempts) == (expected, session)
        assert len(llm.calls) == 1 and spool.pending() == [job.job_id]
    # the third session spends no LLM call: the recorded attempts ran out
    llm = RecordedLlm([GOOD])
    w = ExtractionWorker(
        project=PROJECT,
        spool=spool,
        secret_filter=FILTER,
        cfg=ReconcileConfig(),
        max_attempts=2,
        clock=lambda: AT,
    )
    assert run(w, job.job_id, graph, llm, Queue(graph)) == "failed"
    assert (
        llm.calls == []
        and graph.batch_state(job.job_id).state == ExtractionState.FAILED
    )
    assert (
        spool.pending() == [] and (tmp_path / "failed" / f"{job.job_id}.jsonl").exists()
    )


def test_an_embedder_that_raises_counts_as_an_attempt(env):
    spool, graph, worker, q = env
    job = window_job(spool)

    class Raising:
        ready = True
        model_id = "x"

        def embed_documents(self, texts):
            raise RuntimeError("onnx")

    assert (
        run(worker, job.job_id, graph, RecordedLlm([GOOD]), q, Raising()) == "deferred"
    )
    state = graph.batch_state(job.job_id)
    assert (state.state, state.attempts) == (ExtractionState.PENDING, 1)


def test_an_unready_embedder_defers_without_counting_an_attempt(env):
    spool, graph, worker, q = env
    job = window_job(spool)
    llm = RecordedLlm([GOOD])
    assert run(worker, job.job_id, graph, llm, q, embedder(False)) == "deferred"
    assert q.labels == [] and llm.calls == [] and graph.batch_state(job.job_id) is None
    assert (
        run(worker, job.job_id, graph, llm, q) == "committed"
    )  # not counted as attempted


def test_a_refused_host_disables_and_keeps_the_job(env):
    spool, graph, worker, q = env
    job = window_job(spool)
    assert (
        run(worker, job.job_id, graph, RecordedLlm([PermissionError()]), q)
        == "disabled"
    )
    assert q.labels == [] and spool.pending() == [job.job_id]


def test_a_graph_read_error_propagates_and_the_job_stays_spooled(env):
    spool, graph, worker, q = env
    job = window_job(spool)
    graph.read_error = BrainError("typedb down")
    with pytest.raises(BrainError):
        run(worker, job.job_id, graph, RecordedLlm(), q)
    assert spool.pending() == [job.job_id]


def test_a_mirror_job_commits_through_the_writer_and_leaves_no_batch(env):
    spool, graph, worker, q = env
    op = MirrorOp("add", FILTER.clean("The staging database uses port 1761."), None)
    job = Job("xm-" + "1" * 40, "mirror", PROJECT, "s2", "extract_v1", AT, (), op)
    spool.write(job)
    assert run(worker, job.job_id, graph, RecordedLlm(), q) == "committed"
    assert len(graph.notes) == 1 and graph.batches == {} and spool.pending() == []
