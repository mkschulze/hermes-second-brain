"""Fusion and ranking factors of the recall engine (RECL-02, RECL-04). Pure, stdlib only."""

import math
from collections.abc import Mapping, Sequence
from datetime import datetime

_DAY = 86400.0


def rrf(
    rank_lists: Mapping[str, Sequence[str]], weights: Mapping[str, float], k: int
) -> dict[str, float]:
    """Reciprocal rank fusion: sum over legs of weight / (k + rank), rank counted from 1."""
    score: dict[str, float] = {}
    for leg, ids in rank_lists.items():
        for rank, note_id in enumerate(ids, 1):
            score[note_id] = score.get(note_id, 0.0) + weights[leg] / (k + rank)
    return score


def clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def rank_key(note_id: str, final: float, best_cosine: float | None) -> tuple:
    """Sort key: final score descending, then best cosine descending (missing last), then id."""
    if best_cosine is None:
        return (-final, True, 0.0, note_id)
    return (-final, False, -best_cosine, note_id)


def _age_days(since: datetime, now: datetime) -> float:
    return max(0.0, (now - since).total_seconds() / _DAY)


def recency_factor(
    kind: str, valid_from: datetime, now: datetime, half_lives: Mapping[str, float]
) -> float:
    """1.0 for kinds without a half-life (steering notes do not age); a future valid_from is age 0."""
    half_life = half_lives.get(kind)
    if half_life is None:
        return 1.0
    return 0.5 + 0.5 * 0.5 ** (_age_days(valid_from, now) / half_life)


def staleness_factor(
    last_used_at: datetime | None,
    now: datetime,
    stale_after_days: float,
    stale_factor: float,
) -> float:
    """Never used counts as fresh; strictly more than stale_after_days unused is stale."""
    if last_used_at is None:
        return 1.0
    return stale_factor if _age_days(last_used_at, now) > stale_after_days else 1.0


def links_factor(count: int) -> float:
    return min(1.2, 1.0 + 0.1 * math.log(1 + count))
