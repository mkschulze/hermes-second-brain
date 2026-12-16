"""Recall latency and hit@5 at 1k, 10k and 50k notes on the real embedder (EVAL-07, D-10, D-11).

Slow (15-25 minutes cold) and timing-sensitive: run it alone on the brain server, never next to another
suite:  uv run pytest --load-brain-env -m "integration and slow" -s tests/integration/test_volume.py
Results land in eval/results/volume-<1k|10k|50k>.json. The 50k total p95 must be <= 1,500 ms (the prefetch
deadline); the margin to 1,400 ms (deadline minus a 100 ms plugin allowance) is reported, never asserted.
No recall setting is touched by this test (O-4).
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from eval import runner
from eval.cache import EmbeddingCache
from eval.fixtures import load
from eval.models import GEMMA, MODELS
from typedb_brain.adapters.embedder import default_model_dir, select_embedder
from typedb_brain.core.recall import RecallConfig

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.model]

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "eval" / "results"
DEADLINE_MS = 1500
ALLOWANCE_MS = 100
FORMAT = "typedb-brain-volume/1"


@pytest.fixture(scope="module")
def gemma():
    embedder = select_embedder(MODELS[GEMMA], cache_dir=default_model_dir())
    if not embedder.load():
        pytest.fail(
            f"{GEMMA} is not cached in {default_model_dir()}; fetch it with: uv run python -m eval.models fetch",
            pytrace=False,
        )
    return embedder


@pytest.mark.parametrize("total", [1_000, 10_000, 50_000], ids=["1k", "10k", "50k"])
def test_volume(driver, gemma, total):
    paths = sorted((ROOT / runner.DEV_DIR).glob("*.jsonl"))
    dev = load(paths)
    config = RecallConfig.for_model(GEMMA)
    result = runner.run_eval(
        driver,
        dev,
        gemma,
        embedding=MODELS[GEMMA],
        config=config,
        background=total - len(dev.notes),
        cache=EmbeddingCache(
            ROOT / ".eval-cache",
            model_id=gemma.model_id,
            prefix_fp=gemma.prefix_fingerprint,
        ),
        naming=runner.TEST_NAMING,
        fixture_paths=paths,
    )
    assert result["db_notes"] == total
    overall = result["metrics"]["overall"]
    latency = overall["latency_ms"]
    out = {
        "format": FORMAT,
        "date": datetime.now(UTC).date().isoformat(),
        "notes": total,
        "background": result["background"],
        "embedder": {"model_id": gemma.model_id, "dim": gemma.dim},
        "config": {"floor": config.floor, "vector_limit": config.vector_limit},
        "hit@5": overall["hit@5"],
        "latency_ms": latency,
        "canary": {
            "leaks": result["canary"]["leaks"],
            "control_ok": result["canary"]["control_ok"],
        },
        "typedb": result["typedb"],
        "deadline_ms": DEADLINE_MS,
        "allowance_ms": ALLOWANCE_MS,
    }
    p95 = latency["total"]["p95"]
    if total == 50_000:
        out["eval07"] = {
            "limit_ms": DEADLINE_MS,
            "p95_total_ms": p95,
            "met": p95 <= DEADLINE_MS,
            "margin_to_1400_ms": round(DEADLINE_MS - ALLOWANCE_MS - p95, 4),
        }
    path = RESULTS / f"volume-{total // 1000}k.json"
    path.write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    stages = " ".join(f"{s}={latency[s]['p50']}/{latency[s]['p95']}" for s in latency)
    print(f"\nvolume {total}: hit@5={overall['hit@5']['value']} p50/p95 ms {stages}")
    if total == 50_000:
        assert p95 <= DEADLINE_MS, (
            f"EVAL-07: 50k total p95 {p95} ms > {DEADLINE_MS} ms (see {path.name})"
        )
