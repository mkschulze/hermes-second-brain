"""Dev eval runner (D-08, D-19): seed a throwaway test_ database, recall every dev query, write one JSON file.

    uv run python -m eval.runner --set dev --out PATH [--load-brain-env] [--model ID] [--model-dir PATH]
        [--background N] [--ablation] [--sweep-floors] [--set-config KEY=VALUE ...]

Run from the repository root. Dev only: --set accepts "dev" and nothing else, and this module has no
heldout run path and never imports eval.heldout (D-21). The Phase 6 gate command owns the heldout run
and its --confirm-heldout flag. Databases are named test_eval<12 hex> and removed in a finally block.

Result file, format "typedb-brain-eval/1" (plans 03-11, 03-12 and 03-13 read these names verbatim).
Always present (RESULT_KEYS):
  format, set ("dev"), date (ISO date), clock (EVAL_NOW, ISO), background (notes generated),
  db_notes (notes written to the database), schema_version, mde_note,
  canary {leaks, queries, control_ok, marker_id} (run_eval raises when leaks > 0 or the control fails),
  embedder {model_id, dim, prefix_fingerprint, onnx_sha256: {file: sha256}},
  config (dataclasses.asdict of the run's RecallConfig, incl. floor and floor_low),
  typedb {image, digest, server_version}, versions {typedb_driver, fastembed, onnxruntime},
  fixtures {files, manifest_sha256}, metrics (eval.metrics.metrics(): the eleven line keys),
  jaccard (eval.fixtures.jaccard_report), per_query (QueryOutcome dicts sorted by query_id).
Present only with their flag (OPTIONAL_RESULT_KEYS):
  variants {"full" | "vector" | "vector+concept": {metrics, per_query}}   with --ablation
  sweep {rows: [{floor, floor_low, metrics}], chosen: {floor, floor_low, metrics, per_query}}
                                                                           with --sweep-floors
"""

import argparse
import dataclasses
import hashlib
import json
import subprocess
import sys
import tomllib
import uuid
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from eval.background import generate
from eval.cache import EmbeddingCache
from eval.canary import run_canary
from eval.fixtures import (
    Dataset,
    FixtureError,
    jaccard_report,
    load,
    manifest_sha256,
    validate,
)
from eval.metrics import QueryOutcome, choose_floor, metrics
from eval.models import GEMMA, MODELS
from eval.seed import check_clean, seed
from typedb_brain.adapters.embedder import default_model_dir, select_embedder
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.project import EmbeddingConfig, NamePolicy
from typedb_brain.core.recall import RecallConfig, RecallEngine, RecallRequest
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.infra.provision import ProvisionError, read_env_file
from typedb_brain.infra.settings import Settings, SettingsError, connect

FORMAT = "typedb-brain-eval/1"
EVAL_NOW = datetime(2026, 12, 1, tzinfo=UTC)
TEST_PREFIX = "test_"
TEST_NAMING = NamePolicy(TEST_PREFIX)
DEV_DIR = Path("eval/fixtures/dev")
_ROOT = Path(__file__).resolve().parent.parent
RESULT_KEYS = frozenset(
    {
        "format",
        "set",
        "date",
        "clock",
        "embedder",
        "config",
        "schema_version",
        "typedb",
        "versions",
        "fixtures",
        "background",
        "db_notes",
        "metrics",
        "canary",
        "jaccard",
        "per_query",
        "mde_note",
    }
)
OPTIONAL_RESULT_KEYS = frozenset({"variants", "sweep"})
MDE_NOTE = (
    "With 112 dev queries a change that flips fewer than about 7 queries is not distinguishable from "
    "noise (exact McNemar, zero discordant pairs against: 7 wins give p = 0.0156): the minimum "
    "detectable effect is roughly 6 percentage points at best."
)


def _onnx_hashes(model_dir: Path) -> dict[str, str]:
    """sha256 of every ONNX file under the model directory, hashed once per underlying file.

    shortcut: every model in the directory, not just the run's; upgrade if two models share one cache.
    """
    by_target: dict[Path, str] = {}
    out = {}
    for p in sorted(Path(model_dir).rglob("*.onnx*")):
        target = p.resolve()
        if target not in by_target:
            h = hashlib.sha256()
            with target.open("rb") as f:
                while chunk := f.read(1 << 20):
                    h.update(chunk)
            by_target[target] = h.hexdigest()
        out[p.relative_to(model_dir).as_posix()] = by_target[target]
    return out


FLOORS = [round(0.30 + i * 0.01, 2) for i in range(26)]  # 0.30 .. 0.55
LOW_FLOORS = [round(0.25 + i * 0.01, 2) for i in range(31)]  # 0.25 .. 0.55
ABLATION = {
    "vector": {"concept": False, "expansion": False},
    "vector+concept": {"expansion": False},
}


def parse_set_config(items, base: RecallConfig | None = None) -> RecallConfig:
    """KEY=VALUE overrides of one RecallConfig; ValueError naming the key for unknown keys and bad values."""
    types = {f.name: f.type for f in dataclasses.fields(RecallConfig)}
    values = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or key not in types:
            raise ValueError(f"--set-config {item!r}: unknown key {key!r}")
        try:
            if types[key] is bool:
                if raw.lower() not in ("true", "false"):
                    raise ValueError("expected true or false")
                values[key] = raw.lower() == "true"
            else:
                values[key] = types[key](raw)
        except ValueError as e:
            raise ValueError(f"--set-config {key}: bad value {raw!r} ({e})") from e
    try:
        return dataclasses.replace(base or RecallConfig(), **values)
    except ValueError as e:
        raise ValueError(f"--set-config {', '.join(values)}: {e}") from e


def _recall_all(engine, prepared, now) -> list[QueryOutcome]:
    outcomes = []
    for q, text, context in prepared:
        res = engine.recall(RecallRequest(query=text, context=context, now=now))
        outcomes.append(
            QueryOutcome(
                query_id=q.id,
                cluster=q.cluster,
                category=q.category,
                negative_kind=q.negative_kind,
                gold=q.gold,
                acceptable=q.acceptable,
                forbidden=q.forbidden,
                injected=tuple(n.note_id for n in res.notes),
                chars=sum(n.chars for n in res.notes),
                timings_ms=dict(res.timings_ms),
                empty_reason=res.empty_reason,
            )
        )
    return outcomes


def _variant(outcomes) -> dict:
    return {
        "metrics": metrics(outcomes),
        "per_query": [dataclasses.asdict(o) for o in outcomes],
    }


def _sweep(reader, embedder, config, prepared, now) -> dict:
    """Floor sweep, then floor_low sweep at the chosen floor, then a full run at both choices (D-11)."""

    def row(floor: float, floor_low: float) -> dict:
        cfg = dataclasses.replace(config, floor=floor, floor_low=floor_low)
        out = _recall_all(RecallEngine(reader, embedder, cfg), prepared, now)
        return {"floor": floor, "floor_low": floor_low, "metrics": metrics(out)}

    rows = [row(f, min(config.floor_low, f)) for f in FLOORS]
    floor = choose_floor(rows)
    low_rows = [row(floor, low) for low in LOW_FLOORS if low <= floor]
    floor_low = choose_floor(low_rows, key="floor_low")
    cfg = dataclasses.replace(config, floor=floor, floor_low=floor_low)
    chosen = _variant(_recall_all(RecallEngine(reader, embedder, cfg), prepared, now))
    return {
        "rows": rows + low_rows,
        "chosen": {"floor": floor, "floor_low": floor_low, **chosen},
    }


def run_eval(
    driver,
    dataset: Dataset,
    embedder,
    *,
    embedding: EmbeddingConfig,
    config: RecallConfig,
    background: int = 2000,
    cache: EmbeddingCache | None = None,
    naming: NamePolicy = TEST_NAMING,
    now: datetime = EVAL_NOW,
    fixture_paths=(),
    model_dir: Path | None = None,
    ablation: bool = False,
    sweep_floors: bool = False,
) -> dict:
    """Seed a throwaway project, recall every query of the dataset at `now`, return the result dict."""
    if naming.prefix != TEST_PREFIX:
        raise ValueError("the eval runner only creates test_ databases")
    if embedding.model_id != embedder.model_id or embedding.dim != embedder.dim:
        raise ValueError("embedding config does not match the embedder")
    if not embedder.ready and not embedder.load():
        raise RuntimeError(f"embedding model {embedder.model_id} is not available")
    secret_filter = SecretFilter(exact_values=tuple)
    full = dataclasses.replace(dataset, notes=(*dataset.notes, *generate(background)))
    check_clean(
        full, secret_filter
    )  # a dirty fixture is refused before any database exists
    prepared = []
    for q in sorted(dataset.queries, key=lambda q: q.id):
        if q.context:
            context, text = secret_filter.clean_window([q.context, q.text])
        else:
            context, text = None, secret_filter.clean(q.text)
        prepared.append((q, text, context))
    if cache is None:
        cache = EmbeddingCache(
            model_id=embedder.model_id, prefix_fp=embedder.prefix_fingerprint
        )
    slug = "eval" + uuid.uuid4().hex[:12]
    name = naming.db_name(slug)
    try:
        create_project_db(driver, naming, slug, embedding)
        project = open_project(driver, naming, slug, embedding=embedding)
        counts = seed(Repository(driver, project), full, embedder, secret_filter, cache)
        reader = RecallReader(driver, project)
        engine = RecallEngine(reader, embedder, config)
        outcomes = _recall_all(engine, prepared, now)
        variants = sweep = None
        if ablation:
            variants = {"full": _variant(outcomes)}
            for label, change in ABLATION.items():
                cfg = dataclasses.replace(config, **change)
                variants[label] = _variant(
                    _recall_all(RecallEngine(reader, embedder, cfg), prepared, now)
                )
        if sweep_floors:
            sweep = _sweep(reader, embedder, config, prepared, now)
        canary = run_canary(
            driver,
            embedder,
            engine,
            [(text, context) for _, text, context in prepared],
            embedding=embedding,
            config=config,
            naming=naming,
            secret_filter=secret_filter,
            now=now,
        )
        if canary.leaks or not canary.control_ok:
            raise RuntimeError(
                f"canary failed: {canary.leaks} cross-project leaks, control_ok={canary.control_ok}"
            )
        server_version = driver.server_version().version
    finally:
        assert name.startswith(TEST_PREFIX)
        if driver.databases.contains(name):
            driver.databases.get(name).delete()
    pins = tomllib.loads((_ROOT / "versions.toml").read_text("utf-8"))["server"]
    paths = [Path(p) for p in fixture_paths]
    result = {
        "format": FORMAT,
        "set": "dev",
        "date": datetime.now(UTC).date().isoformat(),
        "clock": now.isoformat().replace("+00:00", "Z"),
        "embedder": {
            "model_id": embedder.model_id,
            "dim": embedder.dim,
            "prefix_fingerprint": embedder.prefix_fingerprint,
            "onnx_sha256": {} if model_dir is None else _onnx_hashes(model_dir),
        },
        "config": dataclasses.asdict(config),
        "schema_version": project.schema_version,
        "typedb": {
            "image": pins["image"],
            "digest": pins["digest"],
            "server_version": server_version,
        },
        "versions": {
            "typedb_driver": version("typedb-driver"),
            "fastembed": version("fastembed"),
            "onnxruntime": version("onnxruntime"),
        },
        "fixtures": {
            "files": [p.as_posix() for p in sorted(paths)],
            "manifest_sha256": manifest_sha256(paths),
        },
        "background": background,
        "db_notes": counts["notes"],
        "metrics": metrics(outcomes),
        "canary": dataclasses.asdict(canary),
        "jaccard": jaccard_report(dataset),
        "per_query": [dataclasses.asdict(o) for o in outcomes],
        "mde_note": MDE_NOTE,
    }
    if variants is not None:
        result["variants"] = variants
    if sweep is not None:
        result["sweep"] = sweep
    return result


def _env_file() -> Path:
    """The repo-root env file; a git worktree has none, so use the main checkout's (as tests/conftest.py)."""
    local = _ROOT / ".env"
    if local.exists():
        return local
    out = subprocess.run(
        [
            "git",
            "-C",
            str(_ROOT),
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    common = (
        Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None
    )
    return common.parent / ".env" if common and common.name == ".git" else local


def _summary(result: dict) -> list[str]:
    lines = []
    for key, m in result["metrics"].items():
        parts = [
            f"{name}={m[name]['value']}"
            for name in ("hit@5", "mrr", "empty_correct")
            if name in m
        ]
        parts.append(f"stale_leak={m['stale_leak']['k']}")
        lines.append(f"{key:20s} " + " ".join(parts))
    return lines


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m eval.runner", description="Dev-only recall eval (never shipped)"
    )
    parser.add_argument("--set", dest="which", required=True, choices=("dev",))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--load-brain-env",
        action="store_true",
        help="read TYPEDB_BRAIN_* from the repo-root env file instead of the process environment",
    )
    parser.add_argument("--model", choices=sorted(MODELS), default=GEMMA)
    parser.add_argument("--model-dir", type=Path, default=default_model_dir())
    parser.add_argument("--background", type=int, default=2000)
    parser.add_argument(
        "--ablation",
        action="store_true",
        help="also run vector-only and vector+concept variants on the same database",
    )
    parser.add_argument(
        "--sweep-floors",
        action="store_true",
        help="sweep floor 0.30..0.55 then floor_low and record the chosen pair",
    )
    parser.add_argument(
        "--set-config",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override one RecallConfig field (repeatable)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(
        argv
    )  # --set is checked here, before anything is read or opened
    embedding = MODELS[args.model]
    try:
        config = parse_set_config(
            args.set_config, RecallConfig.for_model(embedding.model_id)
        )
    except ValueError as e:
        parser.error(str(e))
    embedder = select_embedder(embedding, cache_dir=args.model_dir)
    if not embedder.load():
        print(
            f"embedding model {args.model} is not in {args.model_dir}; the eval never downloads. "
            f"Fetch it once with: uv run python -m eval.models fetch --model {args.model} "
            f"--model-dir {args.model_dir}",
            file=sys.stderr,
        )
        return 1
    if not DEV_DIR.is_dir():
        print(f"{DEV_DIR} not found: run from the repository root", file=sys.stderr)
        return 1
    paths = sorted(DEV_DIR.glob("*.jsonl"))
    try:
        dataset = load(paths)
        problems = validate(dataset)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        settings = (
            Settings.from_env(read_env_file(_env_file()))
            if args.load_brain_env
            else Settings.from_env()
        )
    except (FixtureError, SettingsError, ProvisionError, OSError) as e:
        print(e, file=sys.stderr)  # names files, lines and variables, never values
        return 1
    driver = connect(settings, timeout_ms=20_000)
    try:
        result = run_eval(
            driver,
            dataset,
            embedder,
            embedding=embedding,
            config=config,
            background=args.background,
            fixture_paths=paths,
            model_dir=args.model_dir,
            ablation=args.ablation,
            sweep_floors=args.sweep_floors,
        )
    finally:
        driver.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    print("\n".join(_summary(result)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
