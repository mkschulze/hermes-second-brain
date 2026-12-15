"""Ports of the recall engine: what it needs from an embedder and a note store (D-22).

Adapters implement these structurally (no inheritance): adapters/embedder/ for Embedder,
adapters/typedb/ for NoteReader. Every NoteSnapshot method is read-only (D-15).
"""

import contextlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from .secrets import CleanText


@dataclass(frozen=True)
class NoteDetails:
    note_id: str
    kind: str
    content: str
    valid_from: datetime
    last_used_at: datetime | None
    link_count: int
    evidence_roles: frozenset[str] = frozenset()  # of its derivations (D-22)


@dataclass(frozen=True)
class NoteSummary:
    note_id: str
    kind: str
    status: str  # live | candidate | rejected | retracted | superseded
    valid_from: datetime
    content: str


@dataclass(frozen=True)
class NoteRecord:
    """Everything `brain notes show` prints about one note (REVW-04)."""

    summary: NoteSummary
    origin: str
    recorded_at: datetime
    content_hash: str
    review: tuple[str, str, datetime] | None  # decision, decided_by, decided_at
    retraction: tuple[str, datetime, str | None] | None  # retracted_by, at, reason
    supersedes: tuple[str, ...]
    superseded_by: tuple[str, ...]
    links: tuple[tuple[str, str], ...]  # (link kind, other note id)
    derivations: tuple[
        tuple[str, str | None, str | None], ...
    ]  # (session id, evidence_role, extraction_version)


@dataclass(frozen=True)
class StatusCounts:
    notes: dict[str, int]  # per kind
    live: int
    pending: int
    rejected: int
    retracted: int
    superseded: int
    batches: dict[str, int]  # per extraction state


class Embedder(Protocol):
    model_id: str
    dim: int
    prefix_fingerprint: str

    @property
    def ready(self) -> bool: ...

    def load(self) -> bool: ...

    def embed_query(
        self, query: CleanText, context: CleanText | None = None
    ) -> list[float]: ...

    def embed_documents(self, texts: Sequence[CleanText]) -> list[list[float]]: ...


class NoteSnapshot(Protocol):
    """One READ transaction. Plain Python values in and out; no write operation exists here."""

    def vector_candidates(
        self, vector: Sequence[float], floor: float, limit: int
    ) -> list[tuple[str, float]]:
        """Policy applied, cosine descending."""
        ...

    def vector_unfiltered(
        self, vector: Sequence[float], floor: float, limit: int
    ) -> list[tuple[str, float]]:
        """Trace only: no policy."""
        ...

    def concepts_in(self, text: str) -> list[str]:
        """Concept names contained in text (substring, server side)."""
        ...

    def mention_counts(self, names: Sequence[str]) -> dict[str, int]: ...

    def concept_notes(self, names: Sequence[str]) -> dict[str, list[str]]:
        """Concept -> recallable note ids."""
        ...

    def note_concepts(self, note_ids: Sequence[str]) -> dict[str, list[str]]:
        """Note -> concept names."""
        ...

    def neighbours(self, note_ids: Sequence[str]) -> dict[str, list[str]]:
        """Note -> recallable neighbours over note_link; supersession and self excluded."""
        ...

    def details(self, note_ids: Sequence[str]) -> dict[str, NoteDetails]: ...

    def exclusion_reasons(
        self, note_ids: Sequence[str]
    ) -> dict[str, tuple[str, str | None]]:
        """Trace only: ("retracted" | "rejected" | "superseded" | "candidate", by_note_id_or_None)."""
        ...


class NoteReader(Protocol):
    db_name: str

    def snapshot(self) -> contextlib.AbstractContextManager[NoteSnapshot]: ...
