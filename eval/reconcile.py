"""Reconcile mini-eval (D-07): judged synthetic pairs, recorded LLM replies, offline threshold calibration.

Fixture-only: no LLM call, no network, no real session text, no Phase 3 heldout material. `score` runs the
recorded replies through parse_reconcile and gate_supersede exactly as the pipeline will; `calibrate`
additionally embeds both texts of every pair with the cached local model (never downloads) and writes
eval/results/reconcile-v1.json.

    uv run python -m eval.reconcile score
    uv run python -m eval.reconcile calibrate --model google/embeddinggemma-300m [--model-dir DIR]
"""

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from typedb_brain.core.identifiers import NoteKind
from typedb_brain.core.reconcile import (
    RECONCILE_VERSION,
    ReconcileConfig,
    band,
    gate_supersede,
    parse_reconcile,
    token_guard,
)
from typedb_brain.core.secrets import FilterRefused, SecretFilter

HERE = Path(__file__).parent
PAIRS_PATH = HERE / "fixtures" / "reconcile" / "pairs-v1.jsonl"
RESPONSES_PATH = HERE / "fixtures" / "reconcile" / "responses-v1.jsonl"
RESULT_PATH = HERE / "results" / "reconcile-v1.json"
FORMAT = "typedb-brain-reconcile/1"

GOLDS = ("duplicate", "related", "refines", "contradicts", "supersedes", "new")
LANGS = ("en", "de", "de-en")
STATUSES = ("live", "candidate", "rejected")
BANDS = ("duplicate", "reconcile", "add")
EXPECTED = {**{g: g for g in GOLDS}, "new": "add"}
MIN_PER_CLASS = 15
NOTE_ID = re.compile(r"n_[0-9a-f]{12}")
T_DUP_GRID = [round(0.80 + 0.005 * i, 3) for i in range(39)]  # 0.80 .. 0.99
T_REL_GRID = [round(0.40 + 0.01 * i, 2) for i in range(51)]  # 0.40 .. 0.90
DUP_PRECISION_TARGET = 0.99
REL_RECALL_TARGET = 0.95


@dataclass(frozen=True)
class Side:
    text: str
    category: str
    valid_from: datetime
    status: str


@dataclass(frozen=True)
class Pair:
    id: str
    lang: str
    gold: str
    new: Side
    existing: Side
    window: tuple[tuple[str, str], ...]
    near_miss: bool

    @property
    def user_turns(self) -> list[str]:
        return [text for role, text in self.window if role == "user"]


@dataclass(frozen=True)
class Response:
    id: str
    decision: str
    target: int
    evidence_quote: str
    second: dict | None


def _side(raw: dict, *, status: bool) -> Side:
    valid_from = datetime.fromisoformat(raw["valid_from"])
    if valid_from.tzinfo is None:
        raise ValueError("valid_from must be timezone-aware")
    NoteKind(raw["category"])
    return Side(
        raw["text"], raw["category"], valid_from, raw["status"] if status else ""
    )


def _rows(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text("utf-8").splitlines()
        if line.strip()
    ]


def load_pairs(path: Path = PAIRS_PATH) -> list[Pair]:
    pairs = []
    for n, raw in enumerate(_rows(path), 1):
        try:
            pairs.append(
                Pair(
                    raw["id"],
                    raw["lang"],
                    raw["gold"],
                    _side(raw["new"], status=False),
                    _side(raw["existing"], status=True),
                    tuple((w["role"], w["text"]) for w in raw["window"]),
                    bool(raw.get("near_miss", False)),
                )
            )
        except (KeyError, ValueError, TypeError) as e:
            raise ValueError(
                f"{path.name}:{n}: bad record ({type(e).__name__})"
            ) from None
    return pairs


def load_responses(path: Path = RESPONSES_PATH) -> dict[str, Response]:
    out: dict[str, Response] = {}
    for n, raw in enumerate(_rows(path), 1):
        try:
            r = Response(
                raw["id"],
                raw["decision"],
                raw["target"],
                raw["evidence_quote"],
                raw["second"],
            )
        except KeyError:
            raise ValueError(f"{path.name}:{n}: bad record") from None
        if r.id in out:
            raise ValueError(f"{path.name}:{n}: duplicate id")
        out[r.id] = r
    return out


def validate(pairs: list[Pair], responses: dict[str, Response]) -> list[str]:
    """Structural rules of the fixture; every problem names an id and a rule, never a text."""
    bad: list[str] = []
    ids = [p.id for p in pairs]
    if len(set(ids)) != len(ids):
        bad.append("duplicate pair id")
    if set(responses) != set(ids):
        bad.append("responses do not cover the pairs one to one")
    counts = Counter(p.gold for p in pairs)
    for g in GOLDS:
        if counts[g] < MIN_PER_CLASS:
            bad.append(f"class {g}: fewer than {MIN_PER_CLASS} pairs")
    for p in pairs:
        if p.gold not in GOLDS or p.lang not in LANGS:
            bad.append(f"{p.id}: unknown gold or lang")
        if p.existing.status not in STATUSES:
            bad.append(f"{p.id}: unknown status")
        if any(role not in ("user", "assistant") for role, _ in p.window):
            bad.append(f"{p.id}: unknown window role")
        for text in (p.new.text, p.existing.text, *(t for _, t in p.window)):
            if NOTE_ID.search(text):
                bad.append(f"{p.id}: contains a note id")
        if p.gold == "duplicate" and not token_guard(p.new.text, p.existing.text):
            bad.append(f"{p.id}: duplicate pair fails the token guard")
        if p.near_miss and (
            p.gold == "duplicate" or token_guard(p.new.text, p.existing.text)
        ):
            bad.append(
                f"{p.id}: near_miss pair must fail the token guard and not be a duplicate"
            )
        r = responses.get(p.id)
        if r is None:
            continue
        quote = r.evidence_quote
        if (
            p.gold == "supersedes"
            and r.decision == "supersedes"
            and not any(quote in t for t in p.user_turns)
        ):
            bad.append(f"{p.id}: supersedes quote is not in a user turn")
        if r.decision == "supersedes" and r.second is None:
            bad.append(f"{p.id}: supersedes reply lacks a second opinion")
    n = len(pairs) or 1
    if sum(p.lang != "en" for p in pairs) / n < 0.30:
        bad.append("fewer than 30% German or cross-lingual pairs")
    if sum(p.gold == "duplicate" and p.lang == "de-en" for p in pairs) < 5:
        bad.append("fewer than 5 cross-lingual duplicates")
    if sum(p.near_miss for p in pairs) < 10:
        bad.append("fewer than 10 near-miss pairs")
    gold_by_id = {p.id: p.gold for p in pairs}
    wrong_sup = sum(
        r.decision == "supersedes" and gold_by_id.get(i) != "supersedes"
        for i, r in responses.items()
    )
    wrong_other = sum(
        r.decision != "supersedes"
        and r.decision != EXPECTED.get(gold_by_id.get(i, ""), "")
        for i, r in responses.items()
    )
    if wrong_sup < 8:
        bad.append("fewer than 8 deliberately wrong supersedes")
    if wrong_other < 3:
        bad.append("fewer than 3 other wrong decisions")
    return bad


def _final(
    pair: Pair, resp: Response, cfg: ReconcileConfig, second_opinion: bool
) -> tuple[str, str]:
    """(model label, label after the gates) with the pipeline's own functions.

    The second opinion is measured here only: the pipeline does not run it (05-REVIEW WR-09), so a
    supersede it would not confirm is downgraded to contradicts after the gates, as the old gate did.
    """
    obj = {
        "decisions": [
            {
                "item": 0,
                "decision": resp.decision,
                "target": resp.target,
                "evidence_quote": resp.evidence_quote,
            }
        ]
    }
    got = parse_reconcile(obj, shown=[1])[0]
    if got.decision != "supersedes":
        return got.decision, got.decision
    confirmed = (
        resp.second is not None
        and resp.second.get("decision") == "supersedes"
        and resp.second.get("target") == got.target
    )
    final = gate_supersede(
        draft_category=pair.new.category,
        target_category=pair.existing.category,
        draft_valid_from=pair.new.valid_from,
        target_valid_from=pair.existing.valid_from,
        evidence_quote=got.evidence_quote,
        user_turns=pair.user_turns,
        applied=0,  # counted per pair here, so the per-window cap never binds
        cfg=cfg,
    )
    if second_opinion and not confirmed and final == "supersedes":
        final = "contradicts"
    return got.decision, final


def _llm_stage(pairs, responses, cfg, second_opinion: bool) -> dict:
    labels = [*(g for g in GOLDS if g != "new"), "add"]
    confusion = {g: dict.fromkeys(labels, 0) for g in GOLDS}
    raw_fp = fp = tp = missed = 0
    for p in pairs:
        model, final = _final(p, responses[p.id], cfg, second_opinion)
        confusion[p.gold][final] += 1
        if p.gold == "supersedes":
            tp += final == "supersedes"
            missed += final != "supersedes"
        else:
            raw_fp += model == "supersedes"
            fp += final == "supersedes"
    n_sup = sum(p.gold == "supersedes" for p in pairs)
    n_other = len(pairs) - n_sup
    return {
        "second_opinion": second_opinion,
        "confusion": confusion,
        "raw_false_supersede_rate": round(raw_fp / n_other, 4),
        "false_supersede_rate": round(fp / n_other, 4),
        "supersede_precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "missed_supersede_rate": round(missed / n_sup, 4),
        "counts": {
            "raw_false_supersedes": raw_fp,
            "false_supersedes": fp,
            "true_supersedes": tp,
            "missed": missed,
        },
    }


def _bands(pairs, scores: dict[str, float], cfg: ReconcileConfig) -> dict:
    table = {b: dict.fromkeys(GOLDS, 0) for b in BANDS}
    for p in pairs:
        table[band(scores[p.id], p.new.text, p.existing.text, cfg)][p.gold] += 1
    dup = table["duplicate"]
    n_dup_band = sum(dup.values())
    non_new = [p for p in pairs if p.gold != "new"]
    gold_dup = [p for p in pairs if p.gold == "duplicate"]
    gold_new = [p for p in pairs if p.gold == "new"]
    in_band = lambda p, wanted: (
        band(scores[p.id], p.new.text, p.existing.text, cfg) in wanted
    )
    return {
        "t_dup": cfg.t_dup,
        "t_rel": cfg.t_rel,
        "table": table,
        "duplicate_precision": round(dup["duplicate"] / n_dup_band, 4)
        if n_dup_band
        else None,
        "duplicate_recall": round(
            sum(in_band(p, ("duplicate",)) for p in gold_dup) / len(gold_dup), 4
        ),
        "non_new_reach_reconcile": round(
            sum(in_band(p, ("duplicate", "reconcile")) for p in non_new) / len(non_new),
            4,
        ),
        "new_stay_add": round(
            sum(in_band(p, ("add",)) for p in gold_new) / len(gold_new), 4
        ),
    }


def score(
    pairs, responses, cfg: ReconcileConfig, scores: dict[str, float] | None = None
) -> dict:
    out = {
        "reconcile_version": RECONCILE_VERSION,
        "n_pairs": len(pairs),
        "second_opinion_off": _llm_stage(pairs, responses, cfg, False),
        "second_opinion_on": _llm_stage(pairs, responses, cfg, True),
    }
    if scores is not None:
        out["bands"] = _bands(pairs, scores, cfg)
    return out


def second_opinion_verdict(result: dict) -> dict:
    off, on = (
        result["second_opinion_off"]["counts"],
        result["second_opinion_on"]["counts"],
    )
    removed = off["false_supersedes"] - on["false_supersedes"]
    added_missed = on["missed"] - off["missed"]
    earns = removed >= 1 and added_missed <= 0
    reason = (
        f"on the fixture the second opinion removes {removed} false supersede(s) after the code gates and "
        f"adds {added_missed} missed supersede(s); "
        + (
            "it earns its extra call."
            if earns
            else "it does not earn its extra call; revisit with real-model data in Phase 6."
        )
    )
    return {
        "default": earns,
        "removed_false_supersedes": removed,
        "added_missed_supersedes": added_missed,
        "reason": reason,
    }


def choose_thresholds(pairs, scores: dict[str, float]) -> dict:
    """D-07 rules: t_dup = smallest grid value whose duplicate band (score and token guard) has precision
    >= 0.99; t_rel = largest grid value with >= 95% of the non-"new" pairs at or above it."""
    guarded = [
        (scores[p.id], p.gold == "duplicate")
        for p in pairs
        if token_guard(p.new.text, p.existing.text)
    ]
    t_dup, unmet = 0.99, True
    for t in T_DUP_GRID:
        hit = [is_dup for s, is_dup in guarded if s >= t]
        if hit and sum(hit) / len(hit) >= DUP_PRECISION_TARGET:
            t_dup, unmet = t, False
            break
    non_new = [scores[p.id] for p in pairs if p.gold != "new"]
    t_rel, rel_unmet = T_REL_GRID[0], True
    for t in T_REL_GRID:
        if sum(s >= t for s in non_new) / len(non_new) >= REL_RECALL_TARGET:
            t_rel, rel_unmet = t, False
    out = {"t_dup": t_dup, "t_rel": t_rel}
    if unmet:
        out["precision_target_unmet"] = True
    if rel_unmet:
        out["recall_target_unmet"] = True
    return out


def _histogram(values: list[float]) -> dict:
    bins = [0] * 20
    for v in values:
        bins[min(19, max(0, int(v / 0.05)))] += 1
    return {
        "bin_width": 0.05,
        "counts": bins,
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "mean": round(sum(values) / len(values), 4),
    }


def _cosines(pairs, embedder, cache) -> dict[str, float]:
    secret_filter = SecretFilter(exact_values=tuple)
    texts = []
    for p in pairs:
        texts += [p.new.text, p.existing.text]
    try:
        clean = [secret_filter.clean(t) for t in texts]
    except FilterRefused:
        raise SystemExit("a fixture text was refused by the secret filter") from None
    vectors = cache.embed_documents(embedder, clean)
    out = {}
    for i, p in enumerate(pairs):
        a, b = vectors[2 * i], vectors[2 * i + 1]
        na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
        out[p.id] = sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)
    return out


def calibrate(args: argparse.Namespace) -> int:
    from eval.cache import EmbeddingCache
    from eval.models import MODELS
    from eval.runner import _onnx_hashes
    from typedb_brain.adapters.embedder import select_embedder

    embedding = MODELS[args.model]
    embedder = select_embedder(embedding, cache_dir=args.model_dir)
    if not embedder.load():
        print(
            f"embedding model {args.model} is not in {args.model_dir}; the eval never downloads. "
            f"Fetch it once with: uv run python -m eval.models fetch --model {args.model} "
            f"--model-dir {args.model_dir}",
            file=sys.stderr,
        )
        return 1
    pairs, responses = load_pairs(), load_responses()
    problems = validate(pairs, responses)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    cache = EmbeddingCache(
        model_id=embedder.model_id, prefix_fp=embedder.prefix_fingerprint
    )
    scores = _cosines(pairs, embedder, cache)
    chosen = choose_thresholds(pairs, scores)
    cfg = ReconcileConfig(t_dup=chosen["t_dup"], t_rel=chosen["t_rel"])
    result = score(pairs, responses, cfg, scores)
    verdict = second_opinion_verdict(result)
    out = {
        "format": FORMAT,
        "set": "reconcile-mini",
        "date": datetime.now(UTC).date().isoformat(),
        "embedder": {
            "model_id": embedder.model_id,
            "dim": embedder.dim,
            "prefix_fingerprint": embedder.prefix_fingerprint,
            "onnx_sha256": _onnx_hashes(args.model_dir),
        },
        "versions": {
            "fastembed": version("fastembed"),
            "onnxruntime": version("onnxruntime"),
        },
        "fixtures": {
            "pairs_sha256": hashlib.sha256(PAIRS_PATH.read_bytes()).hexdigest(),
            "responses_sha256": hashlib.sha256(RESPONSES_PATH.read_bytes()).hexdigest(),
            "n_pairs": len(pairs),
        },
        "rules": {
            "t_dup": f"smallest grid value in [0.80, 0.99] step 0.005 with duplicate-band precision >= {DUP_PRECISION_TARGET} (score and token guard)",
            "t_rel": f"largest grid value in [0.40, 0.90] step 0.01 with >= {REL_RECALL_TARGET} of the non-new pairs at or above it",
        },
        **chosen,
        "histograms": {
            g: _histogram([scores[p.id] for p in pairs if p.gold == g]) for g in GOLDS
        },
        "bands": result["bands"],
        "llm_stage": {
            "reconcile_version": RECONCILE_VERSION,
            "second_opinion_off": result["second_opinion_off"],
            "second_opinion_on": result["second_opinion_on"],
        },
        "second_opinion": verdict,
    }
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    print(
        json.dumps({k: out[k] for k in ("t_dup", "t_rel", "second_opinion")}, indent=2)
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    from typedb_brain.adapters.embedder import default_model_dir

    parser = argparse.ArgumentParser(prog="python -m eval.reconcile")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "score",
        help="gated LLM-stage metrics on the recorded replies (no model needed)",
    )
    cal = sub.add_parser(
        "calibrate", help="calibrate T_dup/T_rel with the cached local embedder"
    )
    cal.add_argument("--model", default="google/embeddinggemma-300m")
    cal.add_argument("--model-dir", type=Path, default=default_model_dir())
    args = parser.parse_args(argv)
    if args.command == "calibrate":
        from eval.models import MODELS

        if args.model not in MODELS:
            parser.error(f"unknown model; choose one of {sorted(MODELS)}")
        return calibrate(args)
    pairs, responses = load_pairs(), load_responses()
    problems = validate(pairs, responses)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    result = score(
        pairs, responses, ReconcileConfig.for_model("google/embeddinggemma-300m")
    )
    result["second_opinion"] = second_opinion_verdict(result)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
