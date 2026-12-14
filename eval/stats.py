"""Stdlib-only statistics for the eval harness (D-18): Wilson interval, exact McNemar, cluster bootstrap."""

import math
import random
from collections.abc import Callable, Mapping, Sequence
from itertools import chain


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score interval for k successes in n trials; None when n is 0."""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - h) / d), min(1.0, (c + h) / d)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p; b = A hit and B miss, c = A miss and B hit."""
    n = b + c
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n)


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(q / 100 * len(ordered))) - 1]


def cluster_bootstrap(
    values_by_cluster: Mapping[str, Sequence[float]],
    stat: Callable[[list[float]], float],
    resamples: int = 2000,
    seed: int = 0,
) -> tuple[float, float] | None:
    """95% percentile interval of stat over resamples of whole clusters; None without values.

    Queries in one cluster are not independent, so the cluster is the resampling unit.
    """
    ids = sorted(k for k, v in values_by_cluster.items() if v)
    if not ids:
        return None
    rng = random.Random(seed)
    stats = sorted(
        stat(
            list(
                chain.from_iterable(
                    values_by_cluster[i] for i in rng.choices(ids, k=len(ids))
                )
            )
        )
        for _ in range(resamples)
    )
    return stats[int(0.025 * resamples)], stats[math.ceil(0.975 * resamples) - 1]
