"""Stdlib statistics: Wilson, exact McNemar, cluster bootstrap, nearest-rank percentile."""

from statistics import fmean

import pytest

from eval.stats import cluster_bootstrap, mcnemar_exact, percentile, wilson


def test_wilson_known_values():
    lo, hi = wilson(8, 10)
    assert (round(lo, 2), round(hi, 2)) == (0.49, 0.94)
    lo, hi = wilson(90, 112)
    assert lo < 90 / 112 < hi
    assert lo < 0.8036 < hi


def test_wilson_edges():
    assert wilson(0, 0) is None
    assert wilson(10, 10)[1] == pytest.approx(1.0, abs=1e-12)
    assert wilson(0, 10)[0] == pytest.approx(0.0, abs=1e-12)


def test_mcnemar_exact():
    assert mcnemar_exact(0, 7) == 0.015625
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(3, 3) == 1.0
    assert mcnemar_exact(7, 0) == mcnemar_exact(0, 7)


def test_cluster_bootstrap_is_deterministic():
    data = {"a": [1.0, 0.0], "b": [1.0], "c": [0.0, 0.0, 1.0]}
    first = cluster_bootstrap(data, fmean, seed=0)
    assert first == cluster_bootstrap(data, fmean, seed=0)
    assert 0.0 <= first[0] <= first[1] <= 1.0
    assert cluster_bootstrap(data, fmean, seed=1) is not None


def test_cluster_bootstrap_without_clusters():
    assert cluster_bootstrap({}, fmean) is None
    assert cluster_bootstrap({"a": []}, fmean) is None


def test_cluster_bootstrap_single_cluster_is_a_point():
    assert cluster_bootstrap({"a": [1.0, 0.0]}, fmean) == (0.5, 0.5)


def test_percentile_nearest_rank():
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([3, 1, 2], 50) == 2
    assert percentile([7], 95) == 7
    assert percentile([], 50) is None
