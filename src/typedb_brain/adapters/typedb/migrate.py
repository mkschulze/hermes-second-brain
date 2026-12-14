"""Versioned migration runner (STOR-06): one schema transaction per migration, the version bump inside it."""

from typedb.driver import TransactionOptions, TransactionType

from . import queries
from .connection import read_meta
from .errors import SchemaMismatch


def migrate(
    driver,
    db_name: str,
    migrations: list[queries.Migration] | None = None,
    *,
    lock_timeout_ms: int = 30_000,
    tx_timeout_ms: int = 120_000,
) -> list[int]:
    """Apply pending migrations in version order; returns the versions this call applied. Never undefines."""
    # looked up at call time so tests can add a migration (D-15)
    migrations = queries.load_migrations() if migrations is None else migrations
    top = migrations[-1].version
    current = read_meta(driver, db_name).schema_version
    if current > top:
        raise SchemaMismatch(
            f"database {db_name} is at schema {current}, newer than this code ({top})"
        )
    options = TransactionOptions(
        schema_lock_acquire_timeout_millis=lock_timeout_ms,
        transaction_timeout_millis=tx_timeout_ms,
    )
    applied = []
    # migration 1 is applied only by create_project_db, with its dim slot filled
    for mig in (m for m in migrations if m.version > max(current, 1)):
        # shortcut: one schema query per migration file; split a migration into steps when it needs a data backfill (A2 untested)
        with driver.transaction(db_name, TransactionType.SCHEMA, options) as tx:
            # the exclusive schema lock is held now: a concurrent runner may have won (A1)
            docs = list(
                tx.query(queries.READ_BRAIN_META).resolve().as_concept_documents()
            )
            if docs[0]["meta"]["schema_version"] >= mig.version:
                continue
            tx.query(mig.text).resolve()
            tx.query(
                queries.SET_SCHEMA_VERSION, given_rows=[{"v": mig.version}]
            ).resolve()
            tx.commit()
        applied.append(mig.version)
    return applied
