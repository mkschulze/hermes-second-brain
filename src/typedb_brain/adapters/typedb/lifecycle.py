"""The only module that creates databases (D-07); tests/unit/test_structural.py enforces it."""

from collections.abc import Callable
from contextlib import suppress
from datetime import datetime

from typedb.driver import TransactionType

from ...core.project import EmbeddingConfig, NamePolicy
from . import migrate, queries
from .connection import read_meta
from .errors import InitFailed, NotInitialised, ProjectExists, error_code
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
