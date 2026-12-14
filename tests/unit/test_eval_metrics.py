"""EVAL-01 metric definitions, the pinned line keys, the floor rule and the paired comparison."""

import dataclasses
import json
import random

import pytest

from eval import compare as cmp
from eval.fixtures import CATEGORIES
from eval.metrics import METRIC_LINES, STAGES, QueryOutcome, choose_floor, metrics


def out(
    qid,
    category="direct",
    injected=(),
    gold=("g",),
    acceptable=(),
    forbidden=(),
    cluster="c1",
    negative_kind=None,
    chars=0,
    timings=None,
):
    return QueryOutcome(
        qid,
        cluster,
        category,
        negative_kind,
        tuple(gold),
        tuple(acceptable),
        tuple(forbidden),
        tuple(injected),
        chars,
        timings or {},
    )


def neg(qid, injected=(), kind="offdomain", **kw):
    return out(qid, "negative", injected, gold=(), negative_kind=kind, **kw)


def test_hit_at_k_boundaries():
    at5 = out("q", injected=("a", "b", "c", "d", "g"))
    at6 = out("q", injected=("a", "b", "c", "d", "e", "g"))
    m5, m6 = metrics([at5])["direct"], metrics([at6])["direct"]
    assert m5["hit@5"]["k"] == 1 and m5["hit@3"]["k"] == 0 and m5["hit@1"]["k"] == 0
    assert m6["hit@5"]["k"] == 0
    assert metrics([at6])["direct"]["mrr"]["value"] == pytest.approx(1 / 6, abs=1e-4)


def test_mrr():
    assert metrics([out("q", injected=("x", "g"))])["direct"]["mrr"]["value"] == 0.5
    assert metrics([out("q", injected=("x",))])["direct"]["mrr"]["value"] == 0.0


def test_empty_category_reports_null():
    line = metrics([out("q", injected=("g",))])["paraphrase"]
    for name in ("hit@1", "hit@3", "hit@5"):
        assert line[name] == {"value": None, "interval": None, "k": 0, "n": 0}
    assert line["mrr"]["value"] is None and line["mrr"]["interval"] is None
    assert line["chars"] == {"mean": None, "p95": None, "n": 0}
    assert line["latency_ms"]["total"] == {"p50": None, "p95": None, "max": None}
    assert metrics([])["overall"]["hit@5"]["value"] is None


def test_negative_lines_split_by_kind():
    m = metrics(
        [
            neg("a"),
            neg("b", ("x",)),
            neg("c", kind="near"),
            neg("d", ("y",), kind="near"),
        ]
    )
    assert (
        m["negative"]["empty_correct"]["k"] == 2
        and m["negative"]["empty_correct"]["n"] == 4
    )
    assert m["negative-offdomain"]["empty_correct"]["n"] == 2
    assert m["negative-near"]["empty_correct"]["k"] == 1
    assert m["overall"]["empty_correct"]["n"] == 4
    assert m["overall"]["hit@5"]["n"] == 0


def test_stale_leak_and_irrelevant():
    m = metrics(
        [
            out("a", injected=("g", "old"), forbidden=("old",), acceptable=("ok",)),
            out("b", injected=("g", "ok", "junk")),
            out("c", injected=()),
        ]
    )["direct"]
    assert (m["stale_leak"]["k"], m["stale_leak"]["n"]) == (1, 3)
    # irrelevant ids: old (a), ok and junk (b) of 5 injected; two of three queries have one
    assert (m["injected_irrelevant"]["k"], m["injected_irrelevant"]["n"]) == (3, 5)
    assert (
        m["injected_irrelevant_queries"]["k"],
        m["injected_irrelevant_queries"]["n"],
    ) == (2, 3)


def test_chars_and_latency():
    outs = [
        out(
            f"q{i}",
            injected=("g",),
            chars=i * 100,
            timings={"total": float(i), "embed": 1.0},
        )
        for i in range(1, 21)
    ]
    m = metrics(outs)["direct"]
    assert m["chars"] == {"mean": 1050.0, "p95": 1900.0, "n": 20}
    assert m["latency_ms"]["total"] == {"p50": 10.0, "p95": 19.0, "max": 20.0}
    assert m["latency_ms"]["embed"]["p50"] == 1.0
    assert m["latency_ms"]["vector"]["max"] is None


def test_values_are_rounded_and_order_does_not_matter():
    rng = random.Random(3)
    outs = [
        out(
            f"q{i:02d}",
            cluster=f"c{i % 4}",
            category=CATEGORIES[i % 7],
            injected=tuple(rng.sample("abcdefg", rng.randint(0, 6))),
            gold=("a", "b"),
            chars=rng.randint(0, 3000),
            timings={"total": rng.random() * 10},
        )
        for i in range(40)
    ]
    forward = metrics(outs)
    assert forward == metrics(reversed(outs))

    def floats(node):
        if isinstance(node, float):
            yield node
        elif isinstance(node, dict):
            for v in node.values():
                yield from floats(v)
        elif isinstance(node, list):
            for v in node:
                yield from floats(v)

    assert all(round(x, 4) == x for x in floats(forward))


def test_metric_keys_are_pinned():
    outs = [
        out("a", injected=("g",)),
        out("b", "gated", injected=("g",), forbidden=("x",)),
        neg("c"),
        neg("d", kind="near"),
    ]
    m = metrics(outs)
    assert set(m) == {*CATEGORIES, "negative-offdomain", "negative-near", "overall"}
    assert len(m) == 11
    for key, names in METRIC_LINES.items():
        assert set(m[key]) == set(names), key
    assert set(m["direct"]) == {
        "hit@1",
        "hit@3",
        "hit@5",
        "mrr",
        "injected_irrelevant",
        "injected_irrelevant_queries",
        "stale_leak",
        "chars",
        "latency_ms",
    }
    assert set(m["negative"]) == {
        "empty_correct",
        "injected_irrelevant",
        "injected_irrelevant_queries",
        "stale_leak",
        "chars",
        "latency_ms",
    }
    assert set(m["overall"]) == set(m["direct"]) | {"empty_correct"}
    assert set(m["direct"]["latency_ms"]) == set(STAGES)
    assert "bootstrap_interval" in m["overall"]["hit@5"]
    assert "bootstrap_interval" not in m["direct"]["hit@5"]


@pytest.mark.parametrize(
    ("n", "hits", "expected"),
    [
        (112, {0.40: 100, 0.42: 98, 0.44: 97, 0.46: 96}, 0.42),
        (112, {0.40: 100, 0.42: 100}, 0.42),  # tie on hits: the larger floor
        (100, {0.40: 50, 0.42: 48}, 0.42),  # exactly 2 points short qualifies
        (100, {0.40: 50, 0.42: 47}, 0.40),
    ],
)
def test_choose_floor(n, hits, expected):
    rows = [{"floor": f, "hits": h, "n": n} for f, h in hits.items()]
    assert choose_floor(rows) == expected


def test_choose_floor_row_shapes():
    sweep = [
        {
            "floor": 0.30,
            "floor_low": 0.25,
            "metrics": {"overall": {"hit@5": {"k": 9, "n": 10}}},
        },
        {
            "floor": 0.40,
            "floor_low": 0.25,
            "metrics": {"overall": {"hit@5": {"k": 10, "n": 10}}},
        },
    ]
    assert choose_floor(sweep) == 0.40
    assert choose_floor(sweep, tolerance=0.1) == 0.40
    assert choose_floor([(0.3, 10, 10), (0.4, 9, 10)], tolerance=0.1) == 0.4
    with pytest.raises(ValueError):
        choose_floor([])


def result(hit_ids, all_ids, sweep_hits=None):
    def rows(hits):
        return [
            dataclasses.asdict(out(i, injected=("g",) if i in hits else ("x",)))
            for i in all_ids
        ]

    r = {"per_query": rows(hit_ids)}
    if sweep_hits is not None:
        r["sweep"] = {"chosen": {"per_query": rows(sweep_hits)}}
    return r


IDS = [f"q{i:02d}" for i in range(20)]


def test_compare_verdicts():
    a = result(set(IDS), IDS)
    b = result(set(IDS[:10]), IDS)
    r = cmp.compare(a, b)
    assert (r["mcnemar"]["b"], r["mcnemar"]["c"]) == (10, 0)
    assert r["verdict"] == "A better" and r["mcnemar"]["p"] < 0.05
    assert cmp.compare(b, a)["verdict"] == "B better"
    assert (r["a"]["k"], r["a"]["n"], r["b"]["k"]) == (20, 20, 10)
    assert r["a"]["interval"][1] == 1.0
    assert cmp.compare(a, a)["verdict"] == "tie"
    near = result(set(IDS[:17]), IDS)
    assert cmp.compare(a, near)["verdict"] == "tie"  # 3 vs 0: p = 0.25


def test_compare_at_chosen():
    a = result(set(), IDS, sweep_hits=set(IDS))
    b = result(set(IDS), IDS, sweep_hits=set(IDS[:5]))
    assert cmp.compare(a, b)["verdict"] == "B better"
    assert cmp.compare(a, b, at="chosen")["verdict"] == "A better"


def test_compare_errors():
    a = result(set(IDS), IDS)
    with pytest.raises(ValueError):
        cmp.compare(a, result(set(IDS), IDS[:5]))
    with pytest.raises(ValueError):
        cmp.compare(a, a, at="chosen")


def test_compare_cli(tmp_path, capsys):
    pa, pb = tmp_path / "a.json", tmp_path / "b.json"
    pa.write_text(json.dumps(result(set(IDS), IDS)))
    pb.write_text(json.dumps(result(set(IDS[:10]), IDS)))
    assert cmp.main([str(pa), str(pb)]) == 0
    printed = capsys.readouterr().out
    assert "| hit@5 |" in printed and "A better" in printed
    target = tmp_path / "t.md"
    assert cmp.main([str(pa), str(pb), "--out", str(target)]) == 0
    assert target.read_text() == printed
