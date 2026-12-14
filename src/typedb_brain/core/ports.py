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
