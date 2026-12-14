"""The only module that creates databases (D-07), in exactly two ways: init and restore.

tests/unit/test_structural.py enforces it.
"""

from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.project import EmbeddingConfig, NamePolicy
from ...core.secrets import SecretFilter
from . import export, migrate, queries
from .connection import inspect_project, open_project, read_meta
from .errors import (
    InitFailed,
    NotInitialised,
    ProjectExists,
    RestoreFailed,
    error_code,
)
from .repository import Repository
from .values import UtcDatetime, utc_now


def create_project_db(
    driver,
    naming: NamePolicy,
    slug: str,
    embedding: EmbeddingConfig,
    *,
    clock: Callable[[], datetime] = utc_now,
) -> str:
    """Create hermes_memory_<slug> with schema v1 and brain_meta in one schema transaction."""
    name = naming.db_name(slug)  # ValueError before any driver call
    # create() on an existing name returns None silently (F21), so check first
    if driver.databases.contains(name):
        raise ProjectExists(f"project database {name} already exists")
    driver.databases.create(name)
    try:
        with driver.transaction(name, TransactionType.SCHEMA) as tx:
            tx.query(queries.initial_schema(embedding)).resolve()
            tx.query(
                queries.INSERT_BRAIN_META,
                given_rows=[
                    {
                        "k": queries.META_KEY,
                        "v": 1,
                        "a": embedding.attribute,
                        "m": embedding.model_id,
                        "d": embedding.dim,
                        "dp": embedding.doc_prefix,
                        "qp": embedding.query_prefix,
                        "ra": UtcDatetime(clock()),
                    }
                ],
            ).resolve()
            tx.commit()
    except Exception as e:  # noqa: BLE001 - any failure after create must clean up
        _drop_if_uninitialised(driver, name)
        raise InitFailed(f"brain init of {name} failed ({error_code(e)})") from None
    # a database that is valid at v1 stays if this fails; brain migrate retries
    migrate.migrate(driver, name)
    return name


def _drop_if_uninitialised(driver, name: str) -> None:
    """Delete only a database this call created and that never got brain_meta (a concurrent winner keeps its own)."""
    with suppress(
        Exception
    ):  # best effort; the InitFailed raised by the caller is the signal
        if driver.databases.contains(name):
            try:
                read_meta(driver, name)
            except NotInitialised:
                driver.databases.get(name).delete()


def restore_project_db(
    driver,
    naming: NamePolicy,
    slug: str,
    export_dir: Path,
    *,
    fmt: str = "native",
    secret_filter: SecretFilter | None = None,
) -> str:
    """Create hermes_memory_<slug> from an export directory; never overwrites, never deletes.

    native imports data.typedb; jsonl creates the project through create_project_db and replays
    data.jsonl through the repository. A restored database whose counts differ stays in place
    for a person to inspect.
    """
    if fmt not in ("native", "jsonl"):
        raise ValueError("fmt must be 'native' or 'jsonl'")
    name = naming.db_name(slug)  # ValueError before any driver call
    export_dir = Path(export_dir)
    if driver.databases.contains(name):
        raise ProjectExists(f"project database {name} already exists")
    manifest = export.read_manifest(
        export_dir
    )  # every sha256, before anything is created
    needed = export.NATIVE_FILES if fmt == "native" else ("data.jsonl",)
    missing = [f for f in needed if f not in manifest["files"]]
    if missing:
        raise RestoreFailed(f"manifest does not list {', '.join(missing)}")
    if fmt == "jsonl":
        return _restore_jsonl(driver, naming, slug, export_dir, secret_filter)
    try:
        attribute = manifest["embedding"]["attribute"]
        queries.count_owned(attribute)  # shape check before a database exists
    except (KeyError, TypeError, ValueError):
        raise RestoreFailed("manifest has an invalid embedding config") from None
    try:
        # schema as a string, not a path (P2 Pitfall 10); [SYR8] leaves no partial database
        driver.databases.import_from_file(
            name,
            (export_dir / "schema.typeql").read_text(encoding="utf-8"),
            str(export_dir / "data.typedb"),
        )
    except TypeDBDriverException as e:
        raise RestoreFailed(f"import of {name} failed ({error_code(e)})") from None
    _check_counts(
        name, export.count_instances(driver, name, attribute), manifest["counts"]
    )
    inspect_project(driver, naming, slug)  # brain_meta is there and readable
    return name


def _restore_jsonl(driver, naming, slug, export_dir, secret_filter) -> str:
    path = export_dir / "data.jsonl"
    header = export.read_jsonl_header(path)
    if header["schema_version"] != queries.SCHEMA_VERSION:
        raise RestoreFailed(
            f"export has schema_version {header['schema_version']}; "
            f"this code expects {queries.SCHEMA_VERSION}"
        )
    try:
        embedding = EmbeddingConfig(**header["embedding"])
    except (TypeError, ValueError):
        raise RestoreFailed(
            "data.jsonl header has an invalid embedding config"
        ) from None
    name = create_project_db(driver, naming, slug, embedding)  # the one creator (D-07)
    repo = Repository(driver, open_project(driver, naming, slug, embedding=embedding))
    footer = export.load_jsonl(repo, path, secret_filter or SecretFilter())
    counts = export.count_instances(driver, name, embedding.attribute)
    _check_counts(name, counts, footer)
    return name


def _check_counts(name: str, got: dict, expected: dict) -> None:
    differing = sorted(
        k for k in got.keys() | expected.keys() if got.get(k) != expected.get(k)
    )
    if differing:
        raise RestoreFailed(
            f"restored {name} differs from the export in: {', '.join(differing)}"
        )
