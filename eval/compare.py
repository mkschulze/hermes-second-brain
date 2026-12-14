"""Paired comparison of two eval result files on per-query hit@k (D-02, the gemma vs jina table).

    uv run python -m eval.compare A.json B.json [--at default|chosen] [--out PATH]

`at="default"` reads each file's top-level per_query; `at="chosen"` reads sweep.chosen.per_query, so each
model is compared at its own rule-chosen floors. The McNemar test is exact on the discordant pairs.
"""

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from eval.stats import mcnemar_exact, wilson

ALPHA = 0.05


def _hits(result: Mapping, at: str, k: int) -> dict[str, bool]:
    if at == "chosen":
        try:
            rows = result["sweep"]["chosen"]["per_query"]
        except KeyError:
            raise ValueError(
                "at='chosen' needs a result file recorded with --sweep-floors"
            ) from None
    elif at == "default":
        rows = result["per_query"]
    else:
        raise ValueError("at must be 'default' or 'chosen'")
    return {
        r["query_id"]: any(g in r["injected"][:k] for g in r["gold"])
        for r in rows
        if r["gold"]  # positive queries only
    }


def _side(hits: Sequence[bool]) -> dict:
    k, n = sum(hits), len(hits)
    ci = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "value": None if ci is None else round(k / n, 4),
        "interval": None if ci is None else [round(ci[0], 4), round(ci[1], 4)],
    }


def compare(a: Mapping, b: Mapping, metric: str = "hit@5", at: str = "default") -> dict:
    name, _, k = metric.partition("@")
    if name != "hit" or not k.isdigit():
        raise ValueError("metric must look like hit@5")
    ha, hb = _hits(a, at, int(k)), _hits(b, at, int(k))
    if ha.keys() != hb.keys():
        raise ValueError("the two result files do not hold the same query ids")
    ids = sorted(ha)
    only_a = sum(ha[i] and not hb[i] for i in ids)
    only_b = sum(hb[i] and not ha[i] for i in ids)
    p = mcnemar_exact(only_a, only_b)
    return {
        "metric": metric,
        "at": at,
        "n": len(ids),
        "a": _side([ha[i] for i in ids]),
        "b": _side([hb[i] for i in ids]),
        "mcnemar": {"b": only_a, "c": only_b, "p": round(p, 4)},
        "verdict": "tie"
        if p >= ALPHA
        else ("A better" if only_a > only_b else "B better"),
    }


def _cell(s: dict) -> str:
    if s["value"] is None:
        return "n/a"
    lo, hi = s["interval"]
    return f"{s['value']} [{lo}, {hi}] {s['k']}/{s['n']}"


def table(
    a: Mapping,
    b: Mapping,
    at: str = "default",
    metrics: Sequence[str] = ("hit@1", "hit@3", "hit@5"),
) -> str:
    lines = [
        "| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in metrics:
        r = compare(a, b, m, at)
        lines.append(
            f"| {m} | {_cell(r['a'])} | {_cell(r['b'])} | {r['mcnemar']['b']} | {r['mcnemar']['c']} "
            f"| {r['mcnemar']['p']} | {r['verdict']} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.compare")
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--at", choices=("default", "chosen"), default="default")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        text = table(
            *(json.loads(p.read_text("utf-8")) for p in (args.a, args.b)), at=args.at
        )
    except ValueError as e:
        parser.error(str(e))
    if args.out:
        args.out.write_text(text, "utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
