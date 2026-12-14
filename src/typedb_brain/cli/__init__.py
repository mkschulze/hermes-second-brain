"""The brain command (D-06): init, migrate (export and restore join in Plan 02-05)."""

import argparse
import os
import sys
from pathlib import Path

from ..adapters.typedb.connection import inspect_project
from ..adapters.typedb.errors import BrainError, error_code
from ..adapters.typedb.lifecycle import create_project_db
from ..adapters.typedb.migrate import migrate
from ..core.project import (
    DEFAULT_EMBEDDING,
    PRODUCTION_NAMING,
    EmbeddingConfig,
    NamePolicy,
    parse_slug,
)
from ..infra.provision import ProvisionError, read_env_file
from ..infra.settings import Settings, SettingsError, connect

_ENV_FILE = Path(".env")
_ENV_PREFIX = "TYPEDB_BRAIN_"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="brain", description="Hermes second brain")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="create the database of a project")
    init.add_argument("slug", type=parse_slug)
    init.add_argument("--embedding-model", default=DEFAULT_EMBEDDING.model_id)
    init.add_argument("--dim", type=int, default=DEFAULT_EMBEDDING.dim)
    init.add_argument("--doc-prefix", default=DEFAULT_EMBEDDING.doc_prefix)
    init.add_argument("--query-prefix", default=DEFAULT_EMBEDDING.query_prefix)
    migrate_cmd = sub.add_parser("migrate", help="apply pending schema migrations")
    migrate_cmd.add_argument("slug", type=parse_slug)
    return parser


def _settings() -> Settings:
    """TYPEDB_BRAIN_* from the env file in the cwd (same source as scripts/brain-up); the process environment wins."""
    env = read_env_file(_ENV_FILE) if _ENV_FILE.exists() else {}
    env.update({k: v for k, v in os.environ.items() if k.startswith(_ENV_PREFIX)})
    return Settings.from_env(env)


def _init(driver, args, naming: NamePolicy, embedding: EmbeddingConfig) -> None:
    name = create_project_db(driver, naming, args.slug, embedding)
    meta = inspect_project(driver, naming, args.slug)
    print(
        f"initialised {name}: schema_version {meta.schema_version}, "
        f"embedding {meta.embedding.model_id} dim {meta.embedding.dim}"
    )


def _migrate(driver, args, naming: NamePolicy) -> None:
    meta = inspect_project(driver, naming, args.slug)
    applied = migrate(driver, meta.db_name)
    after = applied[-1] if applied else meta.schema_version
    note = "" if applied else " (nothing to apply)"
    print(f"{meta.db_name}: schema_version {meta.schema_version} -> {after}{note}")


def main(
    argv: list[str] | None = None,
    *,
    naming: NamePolicy = PRODUCTION_NAMING,
    settings: Settings | None = None,
) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    embedding = None
    if args.command == "init":  # validate before any connection (D-08)
        try:
            embedding = EmbeddingConfig(
                model_id=args.embedding_model,
                dim=args.dim,
                doc_prefix=args.doc_prefix,
                query_prefix=args.query_prefix,
            )
        except ValueError as e:
            parser.error(str(e))
    driver = None
    try:
        driver = connect(settings if settings is not None else _settings())
        if args.command == "init":
            _init(driver, args, naming, embedding)
        else:
            _migrate(driver, args, naming)
        return 0
    except (BrainError, SettingsError, ProvisionError) as e:
        print(f"brain: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 - driver messages echo keys, values and queries (D-13): print the code only
        print(f"brain: failed ({error_code(e)})", file=sys.stderr)
        return 1
    finally:
        if driver is not None:
            driver.close()
