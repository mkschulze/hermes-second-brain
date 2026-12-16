"""The only module that creates databases (D-07), in exactly two ways: init and restore. It also holds
the only database delete besides init's own cleanup: drop_project_db, for brain purge's rebuild (D-03).

tests/unit/test_structural.py enforces both.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from typedb.driver import TransactionOptions, TransactionType, TypeDBDriverException

from ...core.project import EmbeddingConfig, NamePolicy
from ...core.secrets import SecretFilter
from . import export, migrate, queries
from .connection import inspect_project, open_project
from .errors import (
    InitFailed,
    ProjectExists,
    ProjectMissing,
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
    lock_timeout_ms: int = 30_000,
) -> str:
    """Create hermes_memory_<slug> with schema v1 and brain_meta in one schema transaction.

    create() cannot tell a new database from an existing one (F21), so two concurrent inits can
    both reach the schema transaction. That transaction is the arbiter: it holds the exclusive
    schema lock, and a database that already has brain_meta belongs to the other caller
    (ProjectExists, nothing removed). Only a caller that held the lock on an empty database may
    delete it again, and a failed delete is reported with the database name.
    """
    name = naming.db_name(slug)  # ValueError before any driver call
    if driver.databases.contains(name):
        raise ProjectExists(f"project database {name} already exists")
    driver.databases.create(name)
    options = TransactionOptions(schema_lock_acquire_timeout_millis=lock_timeout_ms)
    proven_empty = (
        False  # True once this call holds the schema lock and saw no brain_meta
    )
    try:
        with driver.transaction(name, TransactionType.SCHEMA, options) as tx:
            if _has_brain_meta(tx):
                raise ProjectExists(f"project database {name} already exists")
            proven_empty = True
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
    except ProjectExists:
        raise
    except Exception as e:  # noqa: BLE001 - any failure after create must be reported
        code = error_code(e)
        if not proven_empty:
            # this call cannot prove it created the database (a concurrent init may own it): leave it
            raise InitFailed(
                f"brain init of {name} failed ({code}); database {name} was not removed because "
                "it may belong to a concurrent init; check it and delete it only if it is empty"
            ) from None
        try:
            # re-check: releasing our lock let a waiting concurrent init commit into this database
            with driver.transaction(name, TransactionType.READ) as rtx:
                if _has_brain_meta(rtx):
                    raise InitFailed(
                        f"brain init of {name} failed ({code}); a concurrent init completed it, "
                        "so it was left in place"
                    ) from None
            driver.databases.get(name).delete()
        except InitFailed:
            raise
        except Exception as cleanup:  # noqa: BLE001 - reported by name below
            raise InitFailed(
                f"brain init of {name} failed ({code}) and removing it failed "
                f"({error_code(cleanup)}); an uninitialised database {name} remains: "
                "delete it before running brain init again"
            ) from None
        raise InitFailed(f"brain init of {name} failed ({code})") from None
    # a database that is valid at v1 stays if this fails; brain migrate retries
    migrate.migrate(driver, name)
    return name


def _has_brain_meta(tx) -> bool:
    try:
        docs = tx.query(queries.READ_BRAIN_META).resolve().as_concept_documents()
        return any(True for _ in docs)
    except TypeDBDriverException as e:
        if error_code(e) == "INF2":  # no brain_meta type yet: an empty database
            return False
        raise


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
        return _restore_jsonl(
            driver, naming, slug, export_dir, secret_filter, manifest["counts"]
        )
    attribute = manifest["embedding"]["attribute"]  # shape checked by read_manifest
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


def _restore_jsonl(
    driver, naming, slug, export_dir, secret_filter, manifest_counts: dict
) -> str:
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
    _check_counts(name, counts, manifest_counts)  # the independent counts of the export
    return name


def drop_project_db(driver, naming: NamePolicy, slug: str) -> str:
    """Delete hermes_memory_<slug> and return its name.

    Used only by brain purge's rebuild, after a clean export was written and verified (D-03): the
    export is the way back. Besides create_project_db's cleanup of its own empty database, this is
    the only database delete.
    """
    name = naming.db_name(slug)  # ValueError before any driver call
    if not driver.databases.contains(name):
        raise ProjectMissing(f"project database {name} does not exist")
    driver.databases.get(name).delete()
    return name


def _check_counts(name: str, got: dict, expected: dict) -> None:
    differing = sorted(
        k for k in got.keys() | expected.keys() if got.get(k) != expected.get(k)
    )
    if differing:
        raise RestoreFailed(
            f"restored {name} differs from the export in: {', '.join(differing)}"
        )
