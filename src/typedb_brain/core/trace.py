"""Recall trace (RECL-06, D-08): one JSON-serialisable object per recall, trace_version 1."""

from dataclasses import dataclass, field
from typing import Any


def _round(value: Any) -> Any:
    """Display rounding: 4 decimals, applied only here so ranking itself uses unrounded floats."""
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_round(v) for v in value]
    return value


@dataclass(frozen=True)
class CandidateTrace:
    note_id: str
    category: str | None
    legs: dict[str, Any]
    rrf: float | None
    factors: dict[str, float] | None
    final: float | None
    decision: str  # "injected" | "excluded"
    reason: str | None
    by: str | None
    chars: int | None

    def to_json(self) -> dict[str, Any]:
        return _round(
            {
                "note_id": self.note_id,
                "category": self.category,
                "legs": self.legs,
                "rrf": self.rrf,
                "factors": self.factors,
                "final": self.final,
                "decision": self.decision,
                "reason": self.reason,
                "by": self.by,
                "chars": self.chars,
            }
        )


@dataclass(frozen=True)
class RecallTrace:
    query: str
    db: str
    embedder: dict[str, Any]
    config: dict[str, Any]
    timings_ms: dict[str, float]
    empty_reason: str | None
    candidates: tuple[CandidateTrace, ...]
    hub_concepts: tuple[str, ...] = field(default=())
    trace_version: int = 1

    def to_json(self) -> dict[str, Any]:
        return _round(
            {
                "trace_version": self.trace_version,
                "query": self.query,
                "db": self.db,
                "embedder": self.embedder,
                "config": self.config,
                "timings_ms": self.timings_ms,
                "empty_reason": self.empty_reason,
                "candidates": [c.to_json() for c in self.candidates],
                "hub_concepts": list(self.hub_concepts),
            }
        )
