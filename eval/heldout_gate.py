"""The single-use heldout gate (EVAL-03, D-14, D-15, O-2). Eval tooling: never shipped, never imported by the runner.

    uv run python -m eval.heldout_gate                      pre-run report; reads no heldout plaintext, writes nothing
    uv run python -m eval.heldout_gate --confirm-heldout    the run itself; only after the user confirmed in conversation

The report compares the dev result with the target, lists the weakest scored categories and predicts the
outcome. The confirmed run appends `started` to runs.jsonl (0600, next to the sealed file) before it loads
the heldout, then a `finished` or `failed` record, and writes eval/results/heldout-<UTC stamp>.json.
A second confirmed run needs --again. The heldout measures; it never trains (no recall setting changes after).
"""

import argparse
import dataclasses
import json
import os
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from eval import fixtures, heldout, runner
from eval.cache import EmbeddingCache
from eval.models import GEMMA, MODELS
from typedb_brain.adapters.embedder import default_model_dir, select_embedder
from typedb_brain.core.recall import RecallConfig
from typedb_brain.infra.provision import ProvisionError, read_env_file
from typedb_brain.infra.settings import Settings, SettingsError, connect

_HERE = Path(__file__).parent
DEV_RESULT = _HERE / "results" / "dev-calibrated.json"
TARGET_FILE = _HERE / "target.toml"
RESULTS_DIR = _HERE / "results"
SCORED = fixtures.CATEGORIES[:-1]  # the seven non-negative categories
PASS_MARGIN_NOTE = (
    "the dev interval's lower bound is the prediction's margin: a lower bound at or above the target "
    "predicts pass, a point value above it with a lower bound below predicts uncertain"
)


def runs_path(heldout_file: Path) -> Path:
    return Path(heldout_file).parent / "runs.jsonl"


def prior_runs(path: Path) -> list[dict]:
    """Every record of the run log; a missing file is zero runs."""
    try:
        text = Path(path).read_text("utf-8")
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def append_run(path: Path, record: dict) -> None:
    """One JSON line, O_APPEND, mode 0600, fsynced before returning."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, (json.dumps(record, sort_keys=True) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def weakest(dev: dict, n: int = 3) -> list[tuple[str, float]]:
    """The n scored categories with the lowest dev hit@5, ascending; ties in category-name order."""
    rows = [(c, dev["metrics"][c]["hit@5"]["value"]) for c in SCORED]
    return sorted(rows, key=lambda r: (r[1], r[0]))[:n]


def predict(dev: dict, target: float) -> str:
    """pass: lower bound >= target; uncertain: point >= target > lower bound; fail: point < target or an invariant broken."""
    overall = dev["metrics"]["overall"]
    if overall["stale_leak"]["value"] != 0 or dev["canary"]["leaks"] != 0:
        return "fail"
    point, (low, _) = overall["hit@5"]["value"], overall["hit@5"]["interval"]
    if point < target:
        return "fail"
    return "pass" if low >= target else "uncertain"


def config_matches(dev: dict, config: RecallConfig) -> bool:
    return dataclasses.asdict(config) == dev["config"]


def report(
    dev: dict, target: float, manifest: dict, runs: list[dict], config: RecallConfig
) -> list[str]:
    overall = dev["metrics"]["overall"]
    low, high = overall["hit@5"]["interval"]
    neg = dev["metrics"]["negative"]
    finished = [r for r in runs if r.get("event") == "finished"]
    lines = [
        f"dev hit@5: {overall['hit@5']['value']} (interval {low}-{high}) against the target {target}",
        "weakest scored categories (dev hit@5):",
        *(f"  {name} {value}" for name, value in weakest(dev)),
        (
            f"negatives (dev): empty_correct {neg['empty_correct']['value']}, "
            f"injected_irrelevant {neg['injected_irrelevant']['value']}"
        ),
        (
            f"invariants (dev): stale_leak {overall['stale_leak']['value']}, "
            f"cross-project leaks {dev['canary']['leaks']} (both must be 0)"
        ),
        (
            f"heldout manifest: {manifest['queries']} queries, per category {manifest['per_category']}, "
            f"negative {manifest['negative']}"
        ),
        "config matches the dev result: "
        + ("yes" if config_matches(dev, config) else "NO"),
        f"prior runs: {len(runs)} ({len(finished)} finished)",
        *(
            f"  finished {r['at']} verdict {r['verdict']} hit@5 {r['hit@5']}"
            for r in finished
        ),
        f"predicted: {predict(dev, target)} ({PASS_MARGIN_NOTE})",
        "not run: pass --confirm-heldout only after the user has confirmed",
    ]
    return lines


def _head() -> str:
    out = subprocess.run(
        ["git", "-C", str(_HERE.parent), "rev-parse", "HEAD"],
        check=False,
        capture_output=True,
        text=True,
    )
    return (
        out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "unknown"
    )


def _dirty() -> bool | None:
    """Whether src/ or eval/ differ from HEAD (what the run measured is not what HEAD says); None when unknown."""
    out = subprocess.run(
        ["git", "-C", str(_HERE.parent), "status", "--porcelain", "--", "src", "eval"],
        check=False,
        capture_output=True,
        text=True,
    )
    return bool(out.stdout.strip()) if out.returncode == 0 else None


def _now() -> datetime:
    return datetime.now(UTC)


def run_gate(
    driver,
    embedder,
    *,
    embedding,
    config: RecallConfig,
    heldout_file: Path,
    manifest_path: Path,
    dev: dict,
    target: float,
    again: bool,
    results_dir: Path,
    background: int = 2000,
    cache: EmbeddingCache | None = None,
) -> int:
    """The confirmed run: log, load, measure, write. Exit 0 only on a pass."""
    log = runs_path(heldout_file)
    if not again and any(r.get("event") == "finished" for r in prior_runs(log)):
        print(
            f"refused: {log} already holds a finished run; pass --again to run once more",
            file=sys.stderr,
        )
        return 1
    if not config_matches(dev, config):
        print(
            "refused: the recall config differs from the dev result's config",
            file=sys.stderr,
        )
        return 1
    try:
        manifest = json.loads(Path(manifest_path).read_text("utf-8"))
    except (OSError, ValueError):
        print(
            f"refused: manifest {manifest_path} is missing or unreadable",
            file=sys.stderr,
        )
        return 1
    if heldout.check_manifest(manifest):
        print(f"refused: manifest {manifest_path} is malformed", file=sys.stderr)
        return 1
    head = _head()
    base = {"head": head, "dirty": _dirty(), "manifest_sha256": manifest["sha256"]}
    append_run(
        log, {"event": "started", "at": _now().isoformat(), "again": again, **base}
    )
    try:
        dataset = heldout.load_heldout(heldout_file, manifest_path, confirm=True)
        result = runner.run_eval(
            driver,
            dataset,
            embedder,
            embedding=embedding,
            config=config,
            background=background,
            cache=cache,
            naming=runner.TEST_NAMING,
        )
    except BaseException as e:
        append_run(
            log,
            {
                "event": "failed",
                "at": _now().isoformat(),
                "error": type(e).__name__,
                **base,
            },
        )
        if not isinstance(e, Exception):
            raise
        print(f"failed: {type(e).__name__}", file=sys.stderr)
        if isinstance(e, heldout.HeldoutRefused):
            print(e, file=sys.stderr)  # content-free by construction
        return 1
    overall = result["metrics"]["overall"]
    hit5 = overall["hit@5"]["value"]
    stale = overall["stale_leak"]["value"]
    cross = result["canary"]["leaks"]
    ok = round(hit5, 4) >= round(target, 4) and stale == 0 and cross == 0
    verdict = "pass" if ok else "fail"
    result["set"] = "heldout"
    result["fixtures"] = {
        "file": manifest["file"],
        "manifest_sha256": manifest["sha256"],
    }
    result["gate"] = {
        "target": target,
        "hit@5": hit5,
        "stale_leak": stale,
        "cross_project_leaks": cross,
        "verdict": verdict,
        "head": head,
        "dirty": base["dirty"],
        "again": again,
    }
    stamp = _now().strftime("%Y%m%dT%H%M%SZ")
    out = Path(results_dir) / f"heldout-{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", "utf-8")
    append_run(
        log,
        {
            "event": "finished",
            "at": _now().isoformat(),
            "hit@5": hit5,
            "target": target,
            "verdict": verdict,
            "result": out.name,
            **base,
        },
    )
    print(f"heldout hit@5 {hit5} against target {target}: {verdict} ({out})")
    return 0 if ok else 1


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m eval.heldout_gate",
        description="Single-use heldout gate (never shipped)",
    )
    p.add_argument("--dev-result", type=Path, default=DEV_RESULT)
    p.add_argument("--heldout", type=Path, default=heldout.heldout_path())
    p.add_argument("--manifest", type=Path, default=heldout.MANIFEST_PATH)
    p.add_argument(
        "--confirm-heldout",
        action="store_true",
        help="run the gate; only after the user confirmed",
    )
    p.add_argument(
        "--again",
        action="store_true",
        help="allow a confirmed run after a finished one",
    )
    p.add_argument("--load-brain-env", action="store_true")
    p.add_argument("--model-dir", type=Path, default=default_model_dir())
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    name = args.dev_result
    try:
        dev = json.loads(name.read_text("utf-8"))
        name = TARGET_FILE
        target = tomllib.loads(name.read_text("utf-8"))["target"]["value"]
        name = args.manifest
        manifest = json.loads(name.read_text("utf-8"))
        name = runs_path(args.heldout)
        runs = prior_runs(name)
    except (OSError, ValueError, KeyError):
        print(f"cannot read {name}", file=sys.stderr)
        return 1
    embedding = MODELS[GEMMA]
    config = RecallConfig.for_model(embedding.model_id)
    print("\n".join(report(dev, target, manifest, runs, config)))
    if not args.confirm_heldout:
        return 0
    embedder = select_embedder(embedding, cache_dir=args.model_dir)
    if not embedder.load():
        print(
            f"embedding model {GEMMA} is not in {args.model_dir}; the gate never downloads",
            file=sys.stderr,
        )
        return 1
    try:
        settings = (
            Settings.from_env(read_env_file(runner._env_file()))
            if args.load_brain_env
            else Settings.from_env()
        )
    except (SettingsError, ProvisionError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    driver = connect(settings, timeout_ms=20_000)
    try:
        return run_gate(
            driver,
            embedder,
            embedding=embedding,
            config=config,
            heldout_file=args.heldout,
            manifest_path=args.manifest,
            dev=dev,
            target=target,
            again=args.again,
            results_dir=RESULTS_DIR,
            background=dev["background"],
        )
    finally:
        driver.close()


if __name__ == "__main__":
    raise SystemExit(main())
