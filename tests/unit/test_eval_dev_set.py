"""The authored dev set is complete and balanced (EVAL-02, D-05)."""

from pathlib import Path

import pytest

from eval import fixtures as fx

DEV = sorted((Path(__file__).parents[2] / "eval" / "fixtures" / "dev").glob("*.jsonl"))


@pytest.fixture(scope="module")
def dataset():
    return fx.load(DEV)


def test_dev_has_two_parts():
    assert [p.name for p in DEV] == ["part-a.jsonl", "part-b.jsonl"]


def test_dev_set_is_complete_and_balanced(dataset):
    assert len(dataset.queries) == 112
    problems = fx.validate(
        dataset,
        per_category=dict.fromkeys(fx.CATEGORIES, 14),
        offdomain=5,
        near=5,
    )
    assert problems == []


def test_parts_share_no_cluster_note_or_query_id():
    a, b = (fx.load([p]) for p in DEV)
    assert fx.validate(b, disjoint_from=a) == []
    assert fx.validate(a, disjoint_from=b) == []


def test_jaccard_report_covers_every_category(dataset):
    report = fx.jaccard_report(dataset)
    assert set(report["per_category"]) == set(fx.CATEGORIES)
    # negatives have no gold note to overlap with
    assert {c: v["n"] for c, v in report["per_category"].items()} == {
        **dict.fromkeys(fx.CATEGORIES, 14),
        "negative": 0,
    }
