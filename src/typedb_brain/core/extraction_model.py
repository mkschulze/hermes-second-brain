"""What the extraction worker plans and what the graph must offer it (D-12, R-1).

Plain frozen values and one Protocol: no driver, no Hermes, no network. A CommitPlan is committed by
one write transaction (Repository.commit) together with its batch marker.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from .identifiers import (
    Decision,
    EvidenceRole,
    ExtractionState,
    LinkKind,
    NoteKind,
    Origin,
)
from .secrets import CleanText


@dataclass(frozen=True)
class BatchMark:
    """The extraction job: batch_key is the job id, message_keys are digests of the covered messages."""

    batch_key: str
    session_id: str
    version: str
    message_keys: tuple[str, ...]
    attempts: int = 0


@dataclass(frozen=True)
class PlannedNote:
    note_id: str
    kind: NoteKind
    content: CleanText
    valid_from: datetime
    origin: Origin
    embedding: tuple[float, ...] | None = None
    concepts: tuple[CleanText, ...] = ()


@dataclass(frozen=True)
class PlannedLink:
    kind: LinkKind
    source: str
    target: str


@dataclass(frozen=True)
class PlannedSupersession:
    newer: str
    older: str


@dataclass(frozen=True)
class PlannedDerivation:
    note_id: str
    session_id: str
    evidence_role: EvidenceRole | None = None
    extraction_version: str | None = None
    model_id: str | None = None


@dataclass(frozen=True)
class PlannedReview:
    note_id: str
    decision: Decision
    decided_by: str


@dataclass(frozen=True)
class PlannedRetraction:
    note_id: str
    retracted_by: str
    reason: CleanText | None = None
    redact: bool = True


@dataclass(frozen=True)
class CommitPlan:
    origin: Origin
    at: datetime
    batch: BatchMark | None = None
    notes: tuple[PlannedNote, ...] = ()
    links: tuple[PlannedLink, ...] = ()
    supersessions: tuple[PlannedSupersession, ...] = ()
    derivations: tuple[PlannedDerivation, ...] = ()
    reviews: tuple[PlannedReview, ...] = ()
    retractions: tuple[PlannedRetraction, ...] = ()


@dataclass(frozen=True)
class BatchState:
    state: ExtractionState
    attempts: int


@dataclass(frozen=True)
class Neighbour:
    note_id: str
    kind: str
    content: str
    valid_from: datetime
    status: str  # "live" | "candidate" | "rejected"
    score: float


class GraphPort(Protocol):
    """Reads the extraction worker needs; implemented by the Backend (Plan 05-05)."""

    def covered_keys(self, session_id: str) -> frozenset[str]: ...

    def existing_ids(self, note_ids: Sequence[str]) -> frozenset[str]: ...

    def origins(self, note_ids: Sequence[str]) -> dict[str, str]: ...

    def neighbours(
        self, vector: Sequence[float], *, limit: int, floor: float
    ) -> list[Neighbour]: ...

    def batch_state(self, batch_key: str) -> BatchState | None: ...
