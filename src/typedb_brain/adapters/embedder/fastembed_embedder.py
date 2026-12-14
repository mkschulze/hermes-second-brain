"""The local embedder (RECL-07): fastembed with the project's model and prefixes, unit vectors out.

Only CleanText goes in (D-16). load() reads the model from the cache and never downloads (D-13);
fetch_model is the one explicit download step. Fastembed's own query/passage helpers do not add
Gemma's prefixes, so this adapter prepends the ones from the EmbeddingConfig (D-02).
"""

import hashlib
import logging
import math
from collections.abc import Sequence
from pathlib import Path

from fastembed import TextEmbedding

from ...core.project import EmbeddingConfig
from ...core.secrets import CleanText, ensure_clean
from ..typedb.errors import BrainError, EmbeddingMismatch

_log = logging.getLogger(__name__)
_BATCH = 64


class EmbedderNotReady(BrainError):
    """The model is not loaded (cold or missing); the engine returns empty instead (D-13)."""


def default_model_dir() -> Path:
    return Path.home() / ".local/share/typedb_brain/models"


def prefix_fingerprint(config: EmbeddingConfig) -> str:
    raw = config.query_prefix + "\x1f" + config.doc_prefix
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def fetch_model(model_id: str, cache_dir: Path | None = None) -> Path:
    """The only download path: an explicit dev or setup step, never the recall path."""
    target = Path(cache_dir) if cache_dir is not None else default_model_dir()
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    TextEmbedding(model_name=model_id, cache_dir=str(target))
    return target


class FastembedEmbedder:
    def __init__(
        self, config: EmbeddingConfig, cache_dir: Path, *, max_chars: int = 2000
    ) -> None:
        self._config = config
        self._cache_dir = Path(cache_dir)
        self.max_chars = max_chars
        self.model_id = config.model_id
        self.dim = config.dim
        self.prefix_fingerprint = prefix_fingerprint(config)
        self._model: TextEmbedding | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> bool:
        if self._model is not None:
            return True
        try:
            self._model = TextEmbedding(
                model_name=self._config.model_id,
                cache_dir=str(self._cache_dir),
                local_files_only=True,
            )
        except Exception:  # noqa: BLE001 - any load failure means "not available", never a crash
            _log.warning("embedding model %s is not available locally", self.model_id)
            self._model = None
            return False
        return True

    def _vector(self, raw) -> list[float]:
        vec = [float(x) for x in raw]
        if len(vec) != self.dim:
            raise EmbeddingMismatch(
                f"model {self.model_id} returned {len(vec)} values, expected {self.dim}"
            )
        norm = math.sqrt(sum(x * x for x in vec))
        if not math.isfinite(norm) or norm == 0.0:
            raise ValueError(
                f"model {self.model_id} returned a non-finite or zero vector"
            )
        return [x / norm for x in vec]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            raise EmbedderNotReady(f"embedding model {self.model_id} is not loaded")
        return [self._vector(v) for v in self._model.embed(texts, batch_size=_BATCH)]

    def embed_query(
        self, query: CleanText, context: CleanText | None = None
    ) -> list[float]:
        ensure_clean(query)
        if context is not None:
            ensure_clean(context)
        if not self.ready:
            raise EmbedderNotReady(f"embedding model {self.model_id} is not loaded")
        if not query:
            raise ValueError("cannot embed an empty query")
        text = query if context is None else context + "\n" + query
        text = text[-self.max_chars :]  # code points, keeps the end (the question)
        return self._embed([self._config.query_prefix + text])[0]

    def embed_documents(self, texts: Sequence[CleanText]) -> list[list[float]]:
        if len(texts) == 0:
            return []
        for t in texts:
            ensure_clean(t)
        return self._embed([self._config.doc_prefix + t for t in texts])
