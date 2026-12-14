"""A deterministic stand-in for the local embedder, same port, no model needed.

Vectors are seeded by the raw text and prefixes are ignored on purpose, so a query equal to a
note's text has cosine 1.0 (the canary control and the CLI tracer rely on that).
"""

import hashlib
import math
import random
from collections.abc import Sequence

from typedb_brain.adapters.embedder import EmbedderNotReady, prefix_fingerprint
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.secrets import CleanText, ensure_clean


def _unit(text: str, dim: int) -> list[float]:
    rng = random.Random(hashlib.sha256(text.encode()).digest())
    vec = [rng.uniform(-1.0, 1.0) for _ in range(dim)]
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class FakeEmbedder:
    def __init__(self, config: EmbeddingConfig, *, ready: bool = True) -> None:
        self.model_id = config.model_id
        self.dim = config.dim
        self.prefix_fingerprint = prefix_fingerprint(config)
        self._available = ready
        self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    def load(self) -> bool:
        self._ready = self._available
        return self._ready

    def embed_query(
        self, query: CleanText, context: CleanText | None = None
    ) -> list[float]:
        ensure_clean(query)
        if context is not None:
            ensure_clean(context)
        if not self._ready:
            raise EmbedderNotReady(f"embedding model {self.model_id} is not loaded")
        if not query:
            raise ValueError("cannot embed an empty query")
        return _unit(query if context is None else context + "\n" + query, self.dim)

    def embed_documents(self, texts: Sequence[CleanText]) -> list[list[float]]:
        if len(texts) == 0:
            return []
        for t in texts:
            ensure_clean(t)
        if not self._ready:
            raise EmbedderNotReady(f"embedding model {self.model_id} is not loaded")
        return [_unit(t, self.dim) for t in texts]
