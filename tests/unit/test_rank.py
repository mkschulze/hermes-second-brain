"""Pure ranking functions: fusion, clamp, factors, tie order."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from typedb_brain.core.rank import (
    clamp,
    links_factor,
    rank_key,
    recency_factor,
    rrf,
    staleness_factor,
)

NOW = datetime(2026, 12, 15, tzinfo=UTC)
HALF = {"project_fact": 180.0, "learned_workflow": 365.0}


def test_rrf_sums_weight_over_k_plus_rank():
    score = rrf({"v": ["a", "b"], "c": ["a"]}, {"v": 1.0, "c": 1.0}, 60)
    assert score["a"] == pytest.approx(2 / 61)
    assert score["b"] == pytest.approx(1 / 62)


def test_rrf_applies_leg_weights():
    assert rrf({"v": ["a"]}, {"v": 0.5}, 60)["a"] == pytest.approx(0.5 / 61)


def test_recency_halves_the_decaying_part_per_half_life():
    assert recency_factor("project_fact", NOW - timedelta(days=180), NOW, HALF) == 0.75
    assert recency_factor("project_fact", NOW, NOW, HALF) == 1.0
    assert recency_factor(
        "learned_workflow", NOW - timedelta(days=365), NOW, HALF
    ) == pytest.approx(0.75)


@pytest.mark.parametrize("kind", ["user_preference", "architectural_rule"])
def test_steering_kinds_never_age(kind):
    assert recency_factor(kind, NOW - timedelta(days=5000), NOW, HALF) == 1.0


def test_future_valid_from_counts_as_age_zero():
    assert recency_factor("project_fact", NOW + timedelta(days=30), NOW, HALF) == 1.0


def test_staleness_is_strictly_after_the_threshold():
    assert staleness_factor(None, NOW, 90.0, 0.9) == 1.0
    assert staleness_factor(NOW - timedelta(days=90), NOW, 90.0, 0.9) == 1.0
    assert staleness_factor(NOW - timedelta(days=90, seconds=1), NOW, 90.0, 0.9) == 0.9


def test_links_factor_grows_logarithmically_and_caps():
    assert links_factor(0) == 1.0
    assert links_factor(1) == pytest.approx(1 + 0.1 * math.log(2))
    assert links_factor(10**6) == 1.2


@pytest.mark.parametrize(
    ("raw", "clamped"), [(0.49, 0.5), (1.21, 1.2), (0.5, 0.5), (1.2, 1.2), (1.0, 1.0)]
)
def test_clamp_is_inclusive_at_both_bounds(raw, clamped):
    assert clamp(raw, 0.5, 1.2) == clamped


def test_rank_key_orders_by_score_then_cosine_then_id():
    keys = {
        "z": rank_key("z", 1.0, 0.9),
        "a": rank_key("a", 1.0, 0.8),
        "b": rank_key("b", 1.0, 0.8),
        "none": rank_key("none", 1.0, None),
        "top": rank_key("top", 2.0, None),
    }
    assert sorted(keys, key=keys.get) == ["top", "z", "a", "b", "none"]
