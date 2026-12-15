"""The extraction worker's lifecycle for one spooled job: attempts, batch state, spool cleanup (D-09, D-10).

It never writes the graph itself: a plan or a state mark is handed to `enqueue`, which runs it on the
single writer thread (R-5). The spool file is deleted only inside that writer function, after the commit.
Every terminal outcome records an attempt, so a job that cannot succeed reaches `failed` after max_attempts
sessions; its spool file is then moved aside for inspection, never deleted unprocessed (WR-03, WR-04).
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from ..core.extraction_model import GraphPort
from ..core.identifiers import ExtractionState
from ..core.reconcile import ReconcileConfig
from ..core.secrets import SecretFilter
from .pipeline import Disabled, ExtractionLlm, Ok, Retry, run_job, run_mirror
from .schema import EXTRACTION_VERSION
from .spool import Job, Spool

log = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ExtractionWorker:
    def __init__(
        self,
        *,
        project: str,
        spool: Spool,
        secret_filter: SecretFilter,
        cfg: ReconcileConfig,
        max_attempts: int = 5,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._project = project
        self._spool = spool
        self._filter = secret_filter
        self._cfg = cfg
        self._max = max_attempts
        self._clock = clock
        self._attempted: set[str] = (
            set()
        )  # one attempt per job per instance: backoff is the next session

    def attempted(self, job_id: str) -> bool:
        """True when this instance already dealt with the job: backoff is the next session."""
        return job_id in self._attempted

    def process(
        self,
        job_id: str,
        *,
        graph: GraphPort,
        llm: ExtractionLlm,
        embedder,
        enqueue: Callable[[str, Callable], None],
    ) -> str:
        """ "committed" | "skipped" | "deferred" | "failed" | "disabled" | "missing".

        Never raises for LLM, validation or spool problems. A graph read error (BrainError from
        `graph`) propagates and leaves the job spooled for a later session.
        """
        if job_id in self._attempted:
            return "deferred"
        try:
            job = self._spool.load(job_id)
        except ValueError:  # not a job id
            return "missing"
        if job is None or job.project != self._project:
            return "missing"
        if job.kind == "mirror":
            return self._mirror(job, graph, embedder, enqueue)
        if job.kind != "window":
            self._attempted.add(job_id)
            return "missing"
        state = graph.batch_state(job.job_id)
        if state is not None and state.state == ExtractionState.DONE:
            self._spool.done(
                job
            )  # repairs a crash between the commit and the ledger update
            return "skipped"
        if state is not None and state.state == ExtractionState.FAILED:
            self._attempted.add(job_id)
            self._spool.quarantine(job.job_id)
            return "skipped"
        attempts = (state.attempts if state is not None else 0) + 1
        if (
            attempts > self._max
        ):  # attempts recorded by failed commits ran out: no LLM call
            self._attempted.add(job_id)
            self._fail(job, attempts - 1, "commit", enqueue)
            return "failed"
        out = run_job(
            job,
            llm=llm,
            embedder=embedder,
            graph=graph,
            secret_filter=self._filter,
            cfg=self._cfg,
            attempts=attempts,
            now=self._clock(),
        )
        if isinstance(out, Retry) and out.reason == "embedder":
            return "deferred"  # not an attempt: the model was not ready
        self._attempted.add(
            job_id
        )  # a graph read error above never gets here: a rescan retries it
        if isinstance(out, Disabled):
            return "disabled"
        if isinstance(out, Ok):
            self._commit(job, out, enqueue, attempts)
            return "committed"
        if attempts >= self._max:
            self._fail(job, attempts, out.reason, enqueue)
            return "failed"
        self._mark(job, attempts, ExtractionState.PENDING, enqueue)
        return "deferred"

    def _mark(
        self,
        job: Job,
        attempts: int,
        state: ExtractionState,
        enqueue: Callable[[str, Callable], None],
    ) -> None:
        def mark(backend) -> None:
            backend.mark_batch(
                job.job_id,
                job.session_id,
                state=state,
                attempts=attempts,
                version=EXTRACTION_VERSION,
            )
            if state == ExtractionState.FAILED:
                self._spool.quarantine(job.job_id)

        enqueue("batch_state", mark)

    def _fail(self, job: Job, attempts: int, reason: str, enqueue) -> None:
        # the reason is a fixed code, never text; the spool file moves to failed/ for inspection (WR-04)
        log.warning(
            "typedb_brain extraction job failed reason=%s attempts=%d", reason, attempts
        )
        self._mark(job, attempts, ExtractionState.FAILED, enqueue)

    def _commit(
        self,
        job: Job,
        out: Ok,
        enqueue: Callable[[str, Callable], None],
        attempts: int = 0,
    ) -> None:
        def write(backend) -> None:
            try:
                backend.commit(out.plan)
            except Exception:
                # a failing commit (malformed, poison, outage) counts as an attempt, so a plan that can
                # never be written reaches `failed` instead of being re-billed every session (WR-03);
                # best effort: during an outage this mark fails too, and the writer retries the commit
                if attempts:
                    self._mark_best_effort(backend, job, attempts)
                raise
            self._spool.done(job)

        enqueue("extraction", write)

    @staticmethod
    def _mark_best_effort(backend, job: Job, attempts: int) -> None:
        try:
            backend.mark_batch(
                job.job_id,
                job.session_id,
                state=ExtractionState.PENDING,
                attempts=attempts,
                version=EXTRACTION_VERSION,
            )
        except Exception as e:  # noqa: BLE001 - the original failure is the one that matters
            log.warning("typedb_brain attempt not recorded code=%s", type(e).__name__)

    def _mirror(self, job: Job, graph, embedder, enqueue) -> str:
        out = run_mirror(
            job,
            embedder=embedder,
            graph=graph,
            secret_filter=self._filter,
            cfg=self._cfg,
            now=self._clock(),
        )
        if isinstance(out, Retry):
            return "deferred"
        self._attempted.add(job.job_id)
        p = out.plan
        if not (p.notes or p.supersessions or p.retractions or p.links):
            self._spool.done(job)  # nothing to write
            return "skipped"
        self._commit(job, out, enqueue)
        return "committed"
