"""The provider's TypeDB access: open an existing project database, recall, store an episode.

Hermes-free. It never creates, migrates or deletes a database (D-14): open_project is the gate.
Every driver failure leaves here as a BrainError carrying a code only (D-08, D-13).
"""

import datetime as dtm
import logging
from collections.abc import Sequence
from types import MappingProxyType

from .adapters.typedb.connection import OpenProject, inspect_project, open_project
from .adapters.typedb.errors import BrainError, ReadFailed, WriteFailed, error_code
from .adapters.typedb.queries import MAX_VECTOR_LIMIT
from .adapters.typedb.recall_read import NEEDS_REVIEW, RecallReader
from .adapters.typedb.repository import Repository
from .core.extraction_model import BatchState, CommitPlan, Neighbour
from .core.identifiers import Decision, ExtractionState
from .core.ports import NoteRecord, NoteSummary, StatusCounts
from .core.project import EmbeddingConfig, NamePolicy
from .core.recall import RecallConfig, RecallEngine, RecallRequest, RecallResult
from .core.secrets import CleanText
from .infra.settings import Settings, connect

log = logging.getLogger(__name__)

# A hung server costs one attempt at most this long to a new connection, and this plus a fixed ~2 s to
# a call on an open one (measured 04-REVIEW-FIX: 0.65 s -> 2.65 s, 1 s -> 3.0 s, 2 s -> 4.0 s). The
# provider's 1.5 s recall deadline therefore always fires first on a hung open connection (F-A is
# inherent); a short read timeout only shortens how long the abandoned recall thread holds its guard.
# The write Backend only serves the background writer and may wait longer.
RECALL_TIMEOUT_MS = 650
WRITE_TIMEOUT_MS = 5000
# The background extraction worker's role: longer than recall, never on the recall path.
EXTRACT_TIMEOUT_MS = 10_000

# dedup neighbour policy (D-13): live, candidate and rejected notes are neighbours, never retracted or superseded ones
_NEIGHBOUR_STATUS = MappingProxyType(
    {None: "live", "candidate": "candidate", "rejected": "rejected"}
)


def _close(driver) -> None:
    try:
        driver.close()
    except Exception as e:  # noqa: BLE001 - a broken connection must not stop shutdown
        log.warning("driver close failed code=%s", error_code(e))


def neighbours_of(snap, vector, *, limit: int, floor: float) -> list[Neighbour]:
    """Cosine-descending neighbours under the D-13 policy. Over-fetches: the policy drops rows after the search."""
    rows = snap.vector_unfiltered(
        vector, floor, min(max(limit * 4, 20), MAX_VECTOR_LIMIT)
    )
    ids = [i for i, _ in rows]
    details = snap.details(ids)
    reasons = snap.exclusion_reasons(ids)
    out: list[Neighbour] = []
    for note_id, score in rows:
        reason = reasons.get(note_id, (None, None))[0]
        if note_id in details and reason in _NEIGHBOUR_STATUS:
            d = details[note_id]
            out.append(
                Neighbour(
                    note_id,
                    d.kind,
                    d.content,
                    d.valid_from,
                    _NEIGHBOUR_STATUS[reason],
                    score,
                )
            )
    return out[:limit]


class Backend:
    def __init__(self, driver, project: OpenProject) -> None:
        self._driver = driver
        self._project = project
        self._reader = RecallReader(driver, project)
        self._repo = Repository(driver, project)
        self._closed = False

    @classmethod
    def open(
        cls,
        settings: Settings,
        naming: NamePolicy,
        slug: str,
        *,
        timeout_ms: int = RECALL_TIMEOUT_MS,
    ) -> "Backend":
        try:
            driver = connect(settings, timeout_ms=timeout_ms)
        except Exception as e:  # noqa: BLE001 - the driver's text can echo the address and user
            raise ReadFailed(error_code(e)) from None
        try:
            meta = inspect_project(driver, naming, slug)
            project = open_project(driver, naming, slug, embedding=meta.embedding)
        except BrainError:
            _close(driver)
            raise
        except Exception as e:  # noqa: BLE001
            _close(driver)
            raise ReadFailed(error_code(e)) from None
        return cls(driver, project)

    @property
    def embedding(self) -> EmbeddingConfig:
        return self._project.embedding

    @property
    def db_name(self) -> str:
        return self._project.db_name

    def recall(self, embedder, request: RecallRequest) -> RecallResult:
        engine = RecallEngine(
            self._reader, embedder, RecallConfig.for_model(self.embedding.model_id)
        )
        try:
            return engine.recall(request)
        except (BrainError, ValueError):  # already code-only, or the caller's input
            raise
        except Exception as e:  # noqa: BLE001
            raise ReadFailed(error_code(e)) from None

    def _read(self, fn):
        """One snapshot; every driver failure leaves as a code-only ReadFailed."""
        try:
            with self._reader.snapshot() as snap:
                return fn(snap)
        except (BrainError, ValueError):  # already code-only, or the caller's input
            raise
        except Exception as e:  # noqa: BLE001
            raise ReadFailed(error_code(e)) from None

    # --- GraphPort: what the extraction worker reads (Plan 05-05) ---

    def covered_keys(self, session_id: str) -> frozenset[str]:
        return self._read(lambda s: s.covered_keys(session_id))

    def existing_ids(self, note_ids: Sequence[str]) -> frozenset[str]:
        return self._read(lambda s: frozenset(s.present(note_ids)))

    def origins(self, note_ids: Sequence[str]) -> dict[str, str]:
        return self._read(lambda s: s.origins(note_ids))

    def neighbours(
        self, vector: Sequence[float], *, limit: int, floor: float
    ) -> list[Neighbour]:
        return self._read(lambda s: neighbours_of(s, vector, limit=limit, floor=floor))

    def batch_state(self, batch_key: str) -> BatchState | None:
        found = self._read(lambda s: s.batch_state(batch_key))
        return (
            None if found is None else BatchState(ExtractionState(found[0]), found[1])
        )

    # --- review and status reads (Plan 05-05) ---

    def list_notes(self, *, pending_only: bool = False) -> list[NoteSummary]:
        """Every note with its status; pending_only gives exactly the candidates (REVW-01).

        shortcut: one given row per note; page this when a graph outgrows a few thousand notes.
        """

        def read(snap):
            notes = snap.all_notes()
            ids = [i for i, kind in notes if not pending_only or kind in NEEDS_REVIEW]
            found = snap.summaries(ids)
            return [n for n in found if not pending_only or n.status == "candidate"]

        return self._read(read)

    def note_record(self, note_id: str) -> NoteRecord | None:
        return self._read(lambda s: s.record(note_id))

    def status_counts(self) -> StatusCounts:
        def read(snap):
            notes = snap.summaries([i for i, _ in snap.all_notes()])
            by_status = dict.fromkeys(
                ("live", "candidate", "rejected", "retracted", "superseded"), 0
            )
            kinds: dict[str, int] = {}
            for n in notes:
                by_status[n.status] += 1
                kinds[n.kind] = kinds.get(n.kind, 0) + 1
            return StatusCounts(
                kinds,
                by_status["live"],
                by_status["candidate"],
                by_status["rejected"],
                by_status["retracted"],
                by_status["superseded"],
                snap.batch_counts(),
            )

        return self._read(read)

    def pending_count(self) -> int:
        """Candidates among the steering kinds only.

        shortcut: one pass over the steering ids per call; cache it when it shows up in prefetch latency.
        """

        def read(snap):
            ids = [i for i, kind in snap.all_notes() if kind in NEEDS_REVIEW]
            return sum(
                1 for r, _ in snap.exclusion_reasons(ids).values() if r == "candidate"
            )

        return self._read(read)

    # --- write pass-throughs: the Repository already maps driver errors to WriteFailed (Plan 05-02) ---

    def _write(self, fn):
        try:
            return fn()
        except (
            BrainError,
            TypeError,
            ValueError,
        ):  # already code-only, or the caller's input
            raise
        except Exception as e:  # noqa: BLE001
            raise WriteFailed(error_code(e)) from None

    def commit(self, plan: CommitPlan) -> bool:
        return self._write(lambda: self._repo.commit(plan))

    def mark_batch(
        self,
        batch_key: str,
        session_id: str,
        *,
        state: ExtractionState,
        attempts: int,
        version: str,
    ) -> bool:
        return self._write(
            lambda: self._repo.mark_batch(
                batch_key, session_id, state=state, attempts=attempts, version=version
            )
        )

    def record_review(
        self, note_id: str, decision: Decision, *, decided_by: str
    ) -> bool:
        return self._write(
            lambda: self._repo.record_review(note_id, decision, decided_by=decided_by)
        )

    def touch_last_used_many(self, items) -> int:
        return self._write(lambda: self._repo.touch_last_used_many(items))

    def retract(
        self,
        note_id: str,
        *,
        retracted_by: str,
        reason: str | None = None,
        redact: bool = True,
    ) -> bool:
        return self._write(
            lambda: self._repo.retract(
                note_id, retracted_by=retracted_by, reason=reason, redact=redact
            )
        )

    def add_episode(
        self,
        episode_id: str,
        session_id: str,
        transcript: CleanText,
        *,
        recorded_at: dtm.datetime,
    ) -> bool:
        return self._repo.add_episode(
            episode_id, session_id, transcript, recorded_at=recorded_at
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        _close(self._driver)
