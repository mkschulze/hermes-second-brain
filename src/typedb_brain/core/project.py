"""Project slug, database naming and the embedding configuration a database was initialised with."""

import re
from dataclasses import dataclass

from .boundary import bindable_key

SLUG_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,47}")
_PREFIX = re.compile(r"[a-z][a-z0-9_]*_")
# The vector attributes the applied schema defines. v1 defines exactly "embedding"; a later migration
# that adds one (say embedding_v2) must add its name here in the same change.
SCHEMA_EMBEDDING_ATTRIBUTES = frozenset({"embedding"})


def parse_slug(value: str) -> str:
    """The slug becomes part of a database name, so anything outside the pattern is refused (D-08)."""
    if not isinstance(value, str):
        raise TypeError(f"project slug must be str, got {type(value).__name__}")
    # fullmatch, not match with $: "taxon\n" must fail
    if not SLUG_PATTERN.fullmatch(value):
        raise ValueError("project slug must match ^[a-z][a-z0-9_]{0,47}$")
    return value


@dataclass(frozen=True)
class NamePolicy:
    """Database name prefix. Injected by Python callers (tests use "test_"); never a CLI option."""

    prefix: str

    def __post_init__(self) -> None:
        if not isinstance(self.prefix, str) or not _PREFIX.fullmatch(self.prefix):
            raise ValueError("database prefix must match [a-z][a-z0-9_]*_")

    def db_name(self, slug: str) -> str:
        return self.prefix + parse_slug(slug)


PRODUCTION_NAMING = NamePolicy("hermes_memory_")


@dataclass(frozen=True)
class EmbeddingConfig:
    """What brain_meta records; attribute and dim end up in query and schema text, so they are validated."""

    model_id: str
    dim: int
    doc_prefix: str
    query_prefix: str
    attribute: str = "embedding"

    def __post_init__(self) -> None:
        if (
            not isinstance(self.attribute, str)
            or self.attribute not in SCHEMA_EMBEDDING_ATTRIBUTES
        ):
            raise ValueError(
                "embedding attribute must be one the schema defines: "
                + ", ".join(sorted(SCHEMA_EMBEDDING_ATTRIBUTES))
            )
        # exact int (bool is a subclass); the server accepts 1..65535 (P2-F18)
        if type(self.dim) is not int or not 1 <= self.dim <= 65535:
            raise ValueError("embedding dim must be an int in 1..65535")
        if (
            not isinstance(self.model_id, str)
            or not self.model_id
            or len(self.model_id) > 200
        ):
            raise ValueError(
                "embedding model_id must be a non-empty str of at most 200 chars"
            )
        for name in ("model_id", "doc_prefix", "query_prefix"):
            try:
                bindable_key(getattr(self, name))
            except (TypeError, ValueError):
                raise ValueError(f"embedding {name} is not a bindable string") from None


DEFAULT_EMBEDDING = EmbeddingConfig(
    model_id="google/embeddinggemma-300m",
    dim=768,
    doc_prefix="title: none | text: ",
    query_prefix="task: search result | query: ",
)
