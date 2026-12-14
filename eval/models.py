"""Dev-only model table and the explicit model download step (D-13): never shipped, never on the recall path.

uv run python -m eval.models fetch [--model ID] [--model-dir PATH]
"""

import argparse
import sys
from pathlib import Path

from typedb_brain.adapters.embedder import default_model_dir, fetch_model
from typedb_brain.core.project import EmbeddingConfig

GEMMA = "google/embeddinggemma-300m"
# spelled out, not DEFAULT_EMBEDDING, so a later default switch cannot change what "gemma" means here
MODELS = {
    GEMMA: EmbeddingConfig(
        GEMMA, 768, "title: none | text: ", "task: search result | query: "
    ),
    "jinaai/jina-embeddings-v2-base-de": EmbeddingConfig(
        "jinaai/jina-embeddings-v2-base-de", 768, "", ""
    ),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.models")
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser(
        "fetch", help="download a model into the cache (the only download step)"
    )
    fetch.add_argument("--model", choices=sorted(MODELS), default=GEMMA)
    fetch.add_argument("--model-dir", type=Path, default=default_model_dir())
    args = parser.parse_args(argv)
    print(fetch_model(args.model, args.model_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
