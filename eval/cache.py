"""Document-embedding cache for eval runs (D-19): vectors keyed by sha256(model_id|prefix_fp|text).

One JSON-lines file per (model_id, prefix_fp) under the cache root (gitignored .eval-cache/). A second
run with the same model computes no document embedding. Query embeddings are never cached: the engine
embeds queries itself and they are cheap.
"""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

from typedb_brain.core.ports import Embedder
from typedb_brain.core.secrets import CleanText


class EmbeddingCache:
    def __init__(
        self, root: Path = Path(".eval-cache"), *, model_id: str, prefix_fp: str
    ) -> None:
        self.model_id = model_id
        self.prefix_fp = prefix_fp
        safe = model_id.replace("/", "--")
        self.path = Path(root) / f"{safe}-{prefix_fp}.jsonl"
        self._vectors: dict[str, list[float]] = {}
        if self.path.exists():
            for line in self.path.read_text("utf-8").splitlines():
                try:
                    row = json.loads(line)
                    self._vectors[row["key"]] = row["vector"]
                except (ValueError, KeyError, TypeError):
                    continue  # shortcut: a torn last line from an interrupted run is a miss, not an error

    def key(self, text: str) -> str:
        return hashlib.sha256(
            f"{self.model_id}|{self.prefix_fp}|{text}".encode()
        ).hexdigest()

    def embed_documents(
        self, embedder: Embedder, texts: Sequence[CleanText]
    ) -> list[list[float]]:
        """Vectors in input order; only texts missing from the cache reach the embedder."""
        misses = list(
            dict.fromkeys(t for t in texts if self.key(t) not in self._vectors)
        )
        if misses:
            vectors = embedder.embed_documents(misses)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                for text, vector in zip(misses, vectors, strict=True):
                    key = self.key(text)
                    self._vectors[key] = vector
                    f.write(json.dumps({"key": key, "vector": vector}) + "\n")
        return [self._vectors[self.key(t)] for t in texts]
