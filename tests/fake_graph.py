"""An in-memory GraphPort plus commit/mark_batch with Repository semantics (Plan 05-06).

Also the backend the worker's enqueued functions run against in unit tests. Status rules follow
recall_read.exclusion_reasons: retracted > rejected > superseded > candidate.
"""

import math
from collections.abc import Sequence
from datetime import UTC, datetime

from typedb_brain.core.extraction_model import BatchState, CommitPlan, Neighbour
from typedb_brain.core.identifiers import Decision, ExtractionState
from typedb_brain.core.ports import NoteRecord, NoteSummary
from typedb_brain.core.secrets import ensure_clean

STEERING = frozenset({"user_preference", "architectural_rule"})
RETRACTED_CONTENT = "[retracted]"


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return (
        sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb) if na and nb else 0.0
    )


class FakeGraph:
    def __init__(self) -> None:
        self.notes: dict[str, dict] = {}
        self.links: list[tuple[str, str, str]] = []
        self.supersessions: list[tuple[str, str]] = []
        self.derivations: list = []
        self.decisions: dict[str, set[str]] = {}
        self.decided_by: dict[str, str] = {}
        self.retractions: dict[str, tuple[str, bool]] = {}
        self.batches: dict[str, dict] = {}
        self.read_error: Exception | None = None  # knob: raised by every read
        self.touches: list[
            dict
        ] = []  # one entry per touch_last_used_many call: {note_id: time}
        self.touch_error: Exception | None = (
            None  # knob: raised by touch_last_used_many
        )

    # -- reads (GraphPort) ---------------------------------------------------------------
    def _read(self) -> None:
        if self.read_error is not None:
            raise self.read_error

    def covered_keys(self, session_id: str) -> frozenset[str]:
        self._read()
        return frozenset(
            k
            for b in self.batches.values()
            if b["session"] == session_id and b["state"] == ExtractionState.DONE
            for k in b["keys"]
        )

    def existing_ids(self, note_ids: Sequence[str]) -> frozenset[str]:
        self._read()
        return frozenset(i for i in note_ids if i in self.notes)

    def origins(self, note_ids: Sequence[str]) -> dict[str, str]:
        self._read()
        return {i: self.notes[i]["origin"] for i in note_ids if i in self.notes}

    def _status(self, note_id: str) -> str | None:
        """None when the note must not be shown at all (retracted or superseded)."""
        if note_id in self.retractions or any(
            o == note_id for _, o in self.supersessions
        ):
            return None
        d = self.decisions.get(note_id, set())
        if "rejected" in d:
            return "rejected"
        if self.notes[note_id]["kind"] in STEERING and "accepted" not in d:
            return "candidate"
        return "live"

    def is_recallable(self, note_id: str) -> bool:
        return note_id in self.notes and self._status(note_id) == "live"

    def neighbours(
        self, vector: Sequence[float], *, limit: int, floor: float
    ) -> list[Neighbour]:
        self._read()
        found = []
        for i, n in self.notes.items():
            status = self._status(i)
            if status is None or n["vector"] is None:
                continue
            score = _cos(vector, n["vector"])
            if score >= floor:
                found.append(
                    Neighbour(
                        i, n["kind"], n["content"], n["valid_from"], status, score
                    )
                )
        return sorted(found, key=lambda x: (-x.score, x.note_id))[:limit]

    def _full_status(self, note_id: str) -> str:
        """retracted > rejected > superseded > candidate > live, as recall_read.exclusion_reasons orders them."""
        d = self.decisions.get(note_id, set())
        if note_id in self.retractions:
            return "retracted"
        if "rejected" in d:
            return "rejected"
        if any(o == note_id for _, o in self.supersessions):
            return "superseded"
        if self.notes[note_id]["kind"] in STEERING and "accepted" not in d:
            return "candidate"
        return "live"

    def _summary(self, note_id: str) -> NoteSummary:
        n = self.notes[note_id]
        return NoteSummary(
            note_id,
            n["kind"],
            self._full_status(note_id),
            n["valid_from"],
            n["content"],
        )

    def list_notes(self, *, pending_only: bool = False) -> list[NoteSummary]:
        self._read()
        found = [self._summary(i) for i in self.notes]
        return [s for s in found if not pending_only or s.status == "candidate"]

    def pending_count(self) -> int:
        self._read()
        return sum(
            1
            for i, n in self.notes.items()
            if n["kind"] in STEERING and self._full_status(i) == "candidate"
        )

    def note_record(self, note_id: str) -> NoteRecord | None:
        self._read()
        if note_id not in self.notes:
            return None
        n, d = self.notes[note_id], self.decisions.get(note_id, set())
        decision = next(iter(sorted(d)), None)
        retraction = self.retractions.get(note_id)
        return NoteRecord(
            summary=self._summary(note_id),
            origin=n["origin"],
            recorded_at=n["valid_from"],
            content_hash="",
            review=None
            if decision is None
            else (decision, self.decided_by.get(note_id, ""), datetime.now(UTC)),
            retraction=None
            if retraction is None
            else (retraction[0], datetime.now(UTC), None),
            supersedes=tuple(o for nw, o in self.supersessions if nw == note_id),
            superseded_by=tuple(nw for nw, o in self.supersessions if o == note_id),
            links=tuple(
                (k, t if s == note_id else s)
                for k, s, t in self.links
                if note_id in (s, t)
            ),
            derivations=tuple(
                (x.session_id, x.evidence_role and x.evidence_role.value, None)
                for x in self.derivations
                if x.note_id == note_id
            ),
        )

    def batch_state(self, batch_key: str) -> BatchState | None:
        self._read()
        b = self.batches.get(batch_key)
        return None if b is None else BatchState(b["state"], b["attempts"])

    # -- writes (Repository semantics) ---------------------------------------------------
    def commit(self, plan: CommitPlan) -> bool:
        batch = plan.batch
        if (
            batch is not None
            and self.batches.get(batch.batch_key, {}).get("state")
            == ExtractionState.DONE
        ):
            return False
        changed = False
        for n in plan.notes:
            if n.note_id not in self.notes:
                self.notes[n.note_id] = {
                    "kind": n.kind.value,
                    "content": str(n.content),
                    "valid_from": n.valid_from,
                    "origin": n.origin.value,
                    "vector": None if n.embedding is None else list(n.embedding),
                    # CleanText only, as Repository.commit requires
                    "concepts": tuple(map(ensure_clean, n.concepts)),
                }
                changed = True
        for k in plan.links:
            t = (k.kind.value, k.source, k.target)
            if t not in self.links:
                self.links.append(t)
                changed = True
        for s in plan.supersessions:
            if (s.newer, s.older) not in self.supersessions:
                self.supersessions.append((s.newer, s.older))
                changed = True
        for d in plan.derivations:
            if d not in self.derivations:
                self.derivations.append(d)
                changed = True
        for r in plan.reviews:
            self.decisions.setdefault(r.note_id, set()).add(r.decision.value)
            self.decided_by[r.note_id] = r.decided_by
            changed = True
        for r in plan.retractions:
            if r.note_id in self.notes and r.note_id not in self.retractions:
                self.retractions[r.note_id] = (r.retracted_by, r.redact)
                if r.redact:
                    self.notes[r.note_id]["content"] = RETRACTED_CONTENT
                    self.notes[r.note_id]["vector"] = None
                changed = True
        if batch is not None:
            self.batches[batch.batch_key] = {
                "session": batch.session_id,
                "state": ExtractionState.DONE,
                "attempts": batch.attempts,
                "keys": frozenset(batch.message_keys),
                "version": batch.version,
            }
            changed = True
        return changed

    def record_review(
        self, note_id: str, decision: Decision, *, decided_by: str
    ) -> bool:
        """First decision wins, like the Repository."""
        if note_id not in self.notes or self.decisions.get(note_id, set()) & {
            "accepted",
            "rejected",
        }:
            return False
        self.decisions.setdefault(note_id, set()).add(decision.value)
        self.decided_by[note_id] = decided_by
        return True

    def retract(
        self,
        note_id: str,
        *,
        retracted_by: str,
        reason: str | None = None,
        redact: bool = True,
    ) -> bool:
        if note_id not in self.notes or note_id in self.retractions:
            return False
        self.retractions[note_id] = (retracted_by, redact)
        if redact:
            self.notes[note_id]["content"] = RETRACTED_CONTENT
            self.notes[note_id]["vector"] = None
        return True

    def touch_last_used_many(self, items) -> int:
        if self.touch_error is not None:
            raise self.touch_error
        self.touches.append(dict(items))
        return len(items)

    def mark_batch(
        self,
        batch_key: str,
        session_id: str,
        *,
        state: ExtractionState,
        attempts: int,
        version: str,
        recorded_at: datetime | None = None,
    ) -> bool:
        if state == ExtractionState.DONE:
            raise ValueError("done is written only by commit()")
        if self.batches.get(batch_key, {}).get("state") == ExtractionState.DONE:
            return False
        self.batches[batch_key] = {
            "session": session_id,
            "state": state,
            "attempts": attempts,
            "keys": frozenset(),
            "version": version,
        }
        return True
