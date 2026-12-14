"""Embedder adapters. Only the local fastembed provider ships (D-04); hosted ones are refused by name."""

from pathlib import Path

from ...core.project import EmbeddingConfig
from .fastembed_embedder import (
    EmbedderNotReady,
    FastembedEmbedder,
    default_model_dir,
    fetch_model,
    prefix_fingerprint,
)

PROVIDERS = ("fastembed",)

__all__ = [
    "PROVIDERS",
    "EmbedderNotReady",
    "FastembedEmbedder",
    "default_model_dir",
    "fetch_model",
    "prefix_fingerprint",
    "select_embedder",
]


def select_embedder(
    config: EmbeddingConfig,
    *,
    provider: str = "fastembed",
    cache_dir: Path | None = None,
    max_chars: int = 2000,
) -> FastembedEmbedder:
    """An unloaded embedder for the config; the provider switch refuses everything but the local default."""
    if provider not in PROVIDERS:
        raise ValueError(
            f"embedding provider {provider!r} is not available: only the local 'fastembed' "
            "provider ships in this version; hosted embedders are not implemented yet"
        )
    return FastembedEmbedder(
        config,
        cache_dir if cache_dir is not None else default_model_dir(),
        max_chars=max_chars,
    )
