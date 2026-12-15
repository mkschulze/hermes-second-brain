"""The one review backend (REVW-01, REVW-03, REVW-04, STOR-07): the CLI uses it now, the chat tools next.

Hermes-free and driver-free: `store` is a Backend (or any object with the same methods). Outcomes are
plain strings so a caller can print them as they are.
"""

import datetime as dtm
from collections.abc import Callable

from .extraction_model import (
    CommitPlan,
    PlannedNote,
    PlannedReview,
    PlannedSupersession,
)
from .identifiers import Decision, NoteKind, Origin
from .ports import NoteRecord, NoteSummary, StatusCounts
from .reconcile import note_id_for
from .secrets import CleanText

# kinds that wait for the user before they steer the agent (mirrors NEEDS_REVIEW in the recall read)
STEERING = frozenset({NoteKind.USER_PREFERENCE, NoteKind.ARCHITECTURAL_RULE})


def _utc_now() -> dtm.datetime:
    return dtm.datetime.now(dtm.UTC)


class ReviewService:
    def __init__(self, store, *, clock: Callable[[], dtm.datetime] = _utc_now) -> None:
        self._store = store
        self._clock = clock

    def pending(self) -> list[NoteSummary]:
        return self._store.list_notes(pending_only=True)

    def notes(self, *, pending_only: bool = False) -> list[NoteSummary]:
        return self._store.list_notes(pending_only=pending_only)

    def show(self, note_id: str) -> NoteRecord | None:
        return self._store.note_record(note_id)

    def _decide(self, note_id: str, decision: Decision, decided_by: str) -> str:
        rec = self._store.note_record(note_id)
        if rec is None:
            return "unknown note"
        if rec.summary.status != "candidate":
            return "already decided" if rec.review is not None else "not a candidate"
        if not self._store.record_review(note_id, decision, decided_by=decided_by):
            return "already decided"  # first decision wins
        return decision.value

    def accept(self, note_id: str, *, decided_by: str) -> str:
        return self._decide(note_id, Decision.ACCEPTED, decided_by)

    def reject(self, note_id: str, *, decided_by: str) -> str:
        return self._decide(note_id, Decision.REJECTED, decided_by)

    def edit(
        self, note_id: str, text: CleanText, *, project: str, embedder, decided_by: str
    ) -> tuple[str, str | None]:
        """Correct a note by superseding it (D-18): a new note of the same kind, accepted at once when steering.

        shortcut: the new note carries no concept mentions (the vector leg still finds it); add them when
        edits should join the concept graph.
        """
        rec = self._store.note_record(note_id)
        if rec is None:
            return "unknown note", None
        if rec.summary.status == "retracted":
            return "retracted", None
        kind = NoteKind(rec.summary.kind)
        new_id = note_id_for(project, kind, text)
        if new_id == note_id:
            return "unchanged", None
        at = self._clock()
        self._store.commit(
            CommitPlan(
                origin=Origin.CLI,
                at=at,
                notes=(
                    PlannedNote(
                        new_id,
                        kind,
                        text,
                        at,
                        Origin.CLI,
                        embedding=tuple(embedder.embed_documents([text])[0]),
                    ),
                ),
                supersessions=(PlannedSupersession(new_id, note_id),),
                reviews=(
                    (PlannedReview(new_id, Decision.ACCEPTED, decided_by),)
                    if kind in STEERING
                    else ()
                ),
            )
        )
        return "edited", new_id

    def retract(
        self, note_id: str, *, retracted_by: str, reason: CleanText | None = None
    ) -> str:
        """Redact content and vector, keep node, links and history (STOR-07, D-19)."""
        if self._store.note_record(note_id) is None:
            return "unknown note"
        done = self._store.retract(note_id, retracted_by=retracted_by, reason=reason)
        return "retracted" if done else "already retracted"

    def status(self) -> StatusCounts:
        return self._store.status_counts()
