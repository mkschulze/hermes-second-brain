"""The gate (D-14): open a project database only if it exists, is initialised and matches. Never creates."""

from dataclasses import dataclass, fields

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.project import EmbeddingConfig, NamePolicy
from . import queries
from .errors import (
    EmbeddingMismatch,
    NotInitialised,
    ProjectMissing,
    SchemaMismatch,
    error_code,
)


@dataclass(frozen=True)
class ProjectMeta:
    db_name: str
    schema_version: int
    embedding: EmbeddingConfig


@dataclass(frozen=True)
class OpenProject:
    db_name: str
    schema_version: int
    embedding: EmbeddingConfig


def read_meta(driver, db_name: str) -> ProjectMeta:
    try:
        with driver.transaction(db_name, TransactionType.READ) as tx:
            docs = list(
                tx.query(queries.READ_BRAIN_META).resolve().as_concept_documents()
            )
    except TypeDBDriverException as e:
        if (
            error_code(e) == "INF2"
        ):  # type label 'brain_meta' not found: empty or foreign schema
            raise NotInitialised(f"database {db_name} is not initialised") from None
        raise
    if len(docs) != 1:
        raise NotInitialised(f"database {db_name} has {len(docs)} brain_meta entries")
    meta = docs[0]["meta"]
    try:
        embedding = EmbeddingConfig(
            model_id=meta["embedding_model_id"],
            dim=meta["embedding_dim"],
            doc_prefix=meta["embedding_doc_prefix"],
            query_prefix=meta["embedding_query_prefix"],
            attribute=meta["embedding_attribute"],
        )
    except ValueError:  # e.g. an attribute this code's schema does not define
        raise SchemaMismatch(
            f"database {db_name} records an embedding config this code cannot use"
        ) from None
    return ProjectMeta(db_name, meta["schema_version"], embedding)


def inspect_project(driver, naming: NamePolicy, slug: str) -> ProjectMeta:
    name = naming.db_name(slug)
    if not driver.databases.contains(name):
        raise ProjectMissing(
            f"project database {name} does not exist; run brain init {slug}"
        )
    return read_meta(driver, name)


def open_project(
    driver,
    naming: NamePolicy,
    slug: str,
    *,
    embedding: EmbeddingConfig,
    expected_version: int | None = None,
) -> OpenProject:
    expected = queries.SCHEMA_VERSION if expected_version is None else expected_version
    meta = inspect_project(driver, naming, slug)
    if meta.schema_version < expected:
        raise SchemaMismatch(
            f"database {meta.db_name} is at schema {meta.schema_version}, "
            f"code needs {expected}; run brain migrate {slug}"
        )
    if meta.schema_version > expected:
        raise SchemaMismatch(
            f"database {meta.db_name} is at schema {meta.schema_version}, "
            f"newer than this code ({expected})"
        )
    differing = [
        f.name
        for f in fields(EmbeddingConfig)
        if getattr(meta.embedding, f.name) != getattr(embedding, f.name)
    ]
    if differing:
        raise EmbeddingMismatch(
            f"database {meta.db_name} embedding config differs in: {', '.join(differing)}"
        )
    return OpenProject(meta.db_name, meta.schema_version, meta.embedding)
