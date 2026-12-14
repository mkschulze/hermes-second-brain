"""EVAL-01 metrics from per-query outcomes: hit@k, MRR, injected-irrelevant, empty-correct, stale-leak,
injected chars and latency, each with an interval; plus the floor-choice rule (D-11).

Rates come from integer counts with Wilson intervals; MRR and the overall hit@k also get a cluster
bootstrap interval. Every float is rounded to 4 decimals. A line with n = 0 reports value and
interval None. Outcomes are sorted by query id first, so input order never changes a number.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from statistics import fmean

from eval.fixtures import CATEGORIES
from eval.stats import cluster_bootstrap, percentile, wilson

STAGES = ("embed", "vector", "concept", "expand", "rank", "total")
_COMMON = (
    "injected_irrelevant",
    "injected_irrelevant_queries",
    "stale_leak",
    "chars",
    "latency_ms",
)
_POSITIVE = ("hit@1", "hit@3", "hit@5", "mrr")
# line key -> metric names, in output order; plans 03-10 to 03-13 read these verbatim
METRIC_LINES: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(CATEGORIES[:-1], (*_POSITIVE, *_COMMON)),
    "negative": ("empty_correct", *_COMMON),
    "negative-offdomain": ("empty_correct", *_COMMON),
    "negative-near": ("empty_correct", *_COMMON),
    "overall": (*_POSITIVE, "empty_correct", *_COMMON),
}


@dataclass(frozen=True)
class QueryOutcome:
    query_id: str
    cluster: str
    category: str
    negative_kind: str | None
    gold: tuple[str, ...]
    acceptable: tuple[str, ...]
    forbidden: tuple[str, ...]
    injected: tuple[str, ...]
    chars: int
    timings_ms: Mapping[str, float]
    empty_reason: str | None = None


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def _interval(pair: tuple[float, float] | None) -> list[float] | None:
    return None if pair is None else [_r(pair[0]), _r(pair[1])]


def _rate(k: int, n: int) -> dict:
    if n == 0:
        return {"value": None, "interval": None, "k": 0, "n": 0}
    return {
        "value": _r(k / n),
        "interval": _interval(wilson(k, n)),
        "k": k,
        "n": n,
    }


def _rank(o: QueryOutcome) -> int | None:
    gold = set(o.gold)
    return next((i for i, x in enumerate(o.injected, 1) if x in gold), None)


def _bootstrap(outs: Sequence[QueryOutcome], values: Sequence[float]) -> list | None:
    by_cluster: dict[str, list[float]] = defaultdict(list)
    for o, v in zip(outs, values, strict=True):
        by_cluster[o.cluster].append(v)
    return _interval(cluster_bootstrap(by_cluster, fmean))


def _line(outs: Sequence[QueryOutcome], kind: str, ks: Sequence[int]) -> dict:
    out: dict = {}
    pos = [o for o in outs if o.category != "negative"]
    neg = [o for o in outs if o.category == "negative"]
    if kind != "negative":
        ranks = [_rank(o) for o in pos]
        for k in ks:
            hits = [r is not None and r <= k for r in ranks]
            entry = _rate(sum(hits), len(hits))
            if kind == "overall":
                entry["bootstrap_interval"] = _bootstrap(pos, [float(h) for h in hits])
            out[f"hit@{k}"] = entry
        rr = [1 / r if r else 0.0 for r in ranks]
        out["mrr"] = {
            "value": _r(fmean(rr)) if rr else None,
            "interval": _bootstrap(pos, rr),
            "n": len(rr),
        }
    if kind != "positive":
        out["empty_correct"] = _rate(sum(not o.injected for o in neg), len(neg))
    irrelevant = [
        sum(i not in {*o.gold, *o.acceptable} for i in o.injected) for o in outs
    ]
    out["injected_irrelevant"] = _rate(
        sum(irrelevant), sum(len(o.injected) for o in outs)
    )
    out["injected_irrelevant_queries"] = _rate(
        sum(x > 0 for x in irrelevant), len(outs)
    )
    out["stale_leak"] = _rate(
        sum(bool(set(o.forbidden) & set(o.injected)) for o in outs), len(outs)
    )
    chars = [o.chars for o in outs]
    out["chars"] = {
        "mean": _r(fmean(chars)) if chars else None,
        "p95": _r(percentile(chars, 95)),
        "n": len(chars),
    }
    out["latency_ms"] = {}
    for stage in STAGES:
        t = [o.timings_ms[stage] for o in outs if stage in o.timings_ms]
        out["latency_ms"][stage] = {
            "p50": _r(percentile(t, 50)),
            "p95": _r(percentile(t, 95)),
            "max": _r(max(t)) if t else None,
        }
    return out


def metrics(outcomes: Iterable[QueryOutcome], ks: Sequence[int] = (1, 3, 5)) -> dict:
    """Per category, per negative sub-line and overall; keys are METRIC_LINES.

    Overall: hit@k and MRR over the positive queries, empty_correct over the negatives, everything
    else over all queries.
    """
    outs = sorted(outcomes, key=lambda o: o.query_id)
    lines = {
        **{c: [o for o in outs if o.category == c] for c in CATEGORIES},
        "negative-offdomain": [
            o
            for o in outs
            if o.category == "negative" and o.negative_kind == "offdomain"
        ],
        "negative-near": [
            o for o in outs if o.category == "negative" and o.negative_kind == "near"
        ],
        "overall": outs,
    }
    return {
        key: _line(
            group,
            "overall"
            if key == "overall"
            else "negative"
            if key.startswith("negative")
            else "positive",
            ks,
        )
        for key, group in lines.items()
    }


def _counts(row, key: str) -> tuple[float, int, int]:
    """(swept value, hit@5 count, n) from a (value, hits, n) tuple, a {key, hits, n} dict or a sweep row."""
    if not isinstance(row, Mapping):
        return row
    if "metrics" in row:
        h = row["metrics"]["overall"]["hit@5"]
        return row[key], h["k"], h["n"]
    return row[key], row["hits"], row["n"]


def choose_floor(rows: Iterable, tolerance: float = 0.02, key: str = "floor") -> float:
    """Largest floor whose hit@5 is within `tolerance` of the sweep maximum, on integer counts (D-11).

    (max_hits - hits) / n <= tolerance qualifies inclusively. `key` names the swept field of a
    dict row ("floor", or "floor_low" for the second sweep).
    """
    counts = [_counts(r, key) for r in rows]
    if not counts:
        raise ValueError("choose_floor needs at least one row")
    best = max(h for _, h, _ in counts)
    limit = Fraction(str(tolerance))
    return max(f for f, h, n in counts if Fraction(best - h, n) <= limit)
