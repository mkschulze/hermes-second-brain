"""The brain command (D-06): init, migrate, export, restore, recall, status, review, notes, audit-secrets, purge, spool.

purge reads the value only from a no-echo prompt (secret_fn, default getpass.getpass), before any connection.
"""

import argparse
import getpass
import json
import os
import stat
import sys
from pathlib import Path

from ..adapters.typedb.connection import inspect_project, open_project
from ..adapters.typedb.errors import BrainError, error_code
from ..adapters.typedb.export import DEFAULT_EXPORT_ROOT, export_project
from ..adapters.typedb.incident import read_texts, safe_ref
from ..adapters.typedb.lifecycle import create_project_db, restore_project_db
from ..adapters.typedb.migrate import migrate
from ..adapters.typedb.recall_read import RecallReader
from ..adapters.typedb.values import utc_now
from ..backend import Backend
from ..core.identifiers import parse_id
from ..core.project import (
    DEFAULT_EMBEDDING,
    PRODUCTION_NAMING,
    SLUG_PATTERN,
    EmbeddingConfig,
    NamePolicy,
    parse_slug,
)
from ..core.recall import RecallConfig, RecallEngine, RecallRequest
from ..core.review import ReviewService
from ..core.secrets import SecretFilter, detect, env_secret_values
from ..infra.provision import ProvisionError, read_env_file
from ..infra.settings import Settings, SettingsError, connect
from . import notes as _notes
from . import purge as _purge
from . import spool as _spool

_ENV_FILE = Path(".env")
_ENV_PREFIX = "TYPEDB_BRAIN_"
_MODEL_DIR_HELP = "embedding model cache (default: ~/.local/share/typedb_brain/models)"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="brain", description="Hermes second brain")
    parser.add_argument(
        "--env-file",
        type=Path,
        help="private env file with TYPEDB_BRAIN_* (default: ./.env; ignored if the environment sets any)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="create the database of a project")
    init.add_argument("slug", type=parse_slug)
    init.add_argument("--embedding-model", default=DEFAULT_EMBEDDING.model_id)
    init.add_argument("--dim", type=int, default=DEFAULT_EMBEDDING.dim)
    init.add_argument("--doc-prefix", default=DEFAULT_EMBEDDING.doc_prefix)
    init.add_argument("--query-prefix", default=DEFAULT_EMBEDDING.query_prefix)
    migrate_cmd = sub.add_parser("migrate", help="apply pending schema migrations")
    migrate_cmd.add_argument("slug", type=parse_slug)
    export = sub.add_parser(
        "export", help="write a private, checksummed export of a project database"
    )
    which = export.add_mutually_exclusive_group(required=True)
    which.add_argument("slug", nargs="?", type=parse_slug)
    which.add_argument("--all", action="store_true", help="every project database")
    export.add_argument(
        "--out",
        type=Path,
        help="export root (default: ~/.local/share/typedb-brain/exports)",
    )
    restore = sub.add_parser("restore", help="create a project database from an export")
    restore.add_argument("slug", type=parse_slug)
    restore.add_argument("--from", dest="source", type=Path, required=True)
    restore.add_argument("--format", choices=("native", "jsonl"), default="native")
    recall = sub.add_parser(
        "recall", help="print the notes recalled for a query as JSON (never writes)"
    )
    recall.add_argument("slug", type=parse_slug)
    recall.add_argument("query")
    recall.add_argument(
        "--trace", action="store_true", help="add the per-candidate recall trace"
    )
    recall.add_argument("--model-dir", type=Path, help=_MODEL_DIR_HELP)
    status = sub.add_parser(
        "status", help="note counts, review and extraction backlog (never writes)"
    )
    status.add_argument("slug", type=parse_slug)
    audit = sub.add_parser(
        "audit-secrets",
        help="scan every text attribute of a project database for secrets that slipped past the filter (never writes)",
    )
    audit.add_argument("slug", type=parse_slug)
    purge = sub.add_parser(
        "purge",
        help="remove a secret or personal value from a project database and rebuild it; "
        "the only command that deletes knowledge (the value is asked for with no echo)",
    )
    purge.add_argument("slug", type=parse_slug)
    purge.add_argument(
        "--export-root",
        type=Path,
        action="append",
        help="export directory to scan and clean; the first one receives the clean export (repeatable). "
        "Replaces the default ~/.local/share/typedb-brain/exports",
    )
    purge.add_argument(
        "--spool-root",
        type=Path,
        action="append",
        metavar="DIR",
        help="extraction spool to scan and clean (repeatable). "
        "Replaces the default HERMES_HOME/plugin-data/typedb_brain",
    )
    purge.add_argument(
        "--rebuild",
        action="store_true",
        help="export, drop and restore even if nothing is found (an earlier purge stopped before its rebuild)",
    )
    spool = sub.add_parser(
        "spool",
        help="extraction spool counts; --retry re-queues this project's failed jobs (never deletes)",
    )
    spool.add_argument("slug", type=parse_slug)
    spool.add_argument(
        "--spool-root",
        type=Path,
        action="append",
        metavar="DIR",
        help="spool to inspect (repeatable; default: HERMES_HOME/plugin-data/typedb_brain)",
    )
    spool.add_argument(
        "--retry",
        action="store_true",
        help="re-queue this project's failed jobs (resets a window job's batch to pending)",
    )
    review = sub.add_parser(
        "review", help="walk the pending candidates: accept, reject, skip, quit"
    )
    review.add_argument("slug", type=parse_slug)
    notes = sub.add_parser("notes", help="list, show, edit or retract notes")
    nsub = notes.add_subparsers(dest="notes_command", required=True)
    nlist = nsub.add_parser("list", help="one line per note")
    nlist.add_argument("slug", type=parse_slug)
    nlist.add_argument("--pending", action="store_true", help="only the candidates")
    nshow = nsub.add_parser("show", help="everything about one note")
    nshow.add_argument("slug", type=parse_slug)
    nshow.add_argument("note_id", type=parse_id)
    nedit = nsub.add_parser("edit", help="correct a note: a new note supersedes it")
    nedit.add_argument("slug", type=parse_slug)
    nedit.add_argument("note_id", type=parse_id)
    nedit.add_argument("text")
    nedit.add_argument("--model-dir", type=Path, help=_MODEL_DIR_HELP)
    nretract = nsub.add_parser(
        "retract", help="redact a note's content and vector, keep its history"
    )
    nretract.add_argument("slug", type=parse_slug)
    nretract.add_argument("note_id", type=parse_id)
    nretract.add_argument("--reason")
    return parser


def _settings(env_file: Path | None) -> Settings:
    """All TYPEDB_BRAIN_* from ONE source: the process environment if it sets any, else a private env file.

    Never mixed: an address from one source with credentials from another could send the
    password to a host the user did not choose.
    """
    process = {k: v for k, v in os.environ.items() if k.startswith(_ENV_PREFIX)}
    if process:
        return Settings.from_env(process)
    path = env_file or _ENV_FILE
    if env_file is not None and not path.exists():
        raise SettingsError(f"env file not found: {path}")
    if not path.exists():
        return Settings.from_env({})  # names the missing variables
    st = path.stat()
    if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
        raise SettingsError(
            f"{path} must be owned by you with mode 600 (chmod 600 {path})"
        )
    return Settings.from_env(read_env_file(path))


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


def _export(driver, args, naming: NamePolicy) -> None:
    if args.slug is not None:
        slugs = [args.slug]
    else:
        prefix = naming.prefix
        slugs = sorted(
            n.removeprefix(prefix)
            for n in (d.name for d in driver.databases.all())
            if n.startswith(prefix) and SLUG_PATTERN.fullmatch(n.removeprefix(prefix))
        )
    if not slugs:
        print("no projects found")
    for slug in slugs:
        out = export_project(driver, naming, slug, root=args.out)
        print(f"exported {naming.db_name(slug)} to {out}")


def _restore(driver, args, naming: NamePolicy) -> None:
    name = restore_project_db(driver, naming, args.slug, args.source, fmt=args.format)
    print(
        f"restored {name} from {args.source} ({args.format}): counts match the manifest"
    )


def _load_embedder(embedding: EmbeddingConfig, model_dir, embedder=None):
    """The local embedder, loaded from the cache only; never downloads."""
    # fastembed is heavy to import and only recall and edit need it
    from ..adapters.embedder import default_model_dir, select_embedder

    model_dir = model_dir or default_model_dir()
    embedder = embedder or select_embedder(embedding, cache_dir=model_dir)
    if not embedder.load():
        raise BrainError(
            f"embedding model {embedding.model_id} is not in {model_dir}; this command never downloads. "
            f"Fetch it once with: uv run python -m eval.models fetch --model {embedding.model_id}"
        )
    return embedder


def _recall(driver, args, naming: NamePolicy, embedder=None) -> None:
    meta = inspect_project(driver, naming, args.slug)
    project = open_project(
        driver, naming, args.slug, embedding=meta.embedding
    )  # the version gate
    embedder = _load_embedder(meta.embedding, args.model_dir, embedder)
    engine = RecallEngine(
        RecallReader(driver, project),
        embedder,
        RecallConfig.for_model(meta.embedding.model_id),
    )
    result = engine.recall(
        RecallRequest(
            query=SecretFilter().clean(args.query), now=utc_now(), trace=args.trace
        )
    )
    out = {
        "db": project.db_name,
        "notes": [
            {
                "note_id": n.note_id,
                "kind": n.kind,
                "valid_from": n.valid_from.isoformat(),
                "score": n.score,
                "chars": n.chars,
                "content": n.content,
            }
            for n in result.notes
        ],
        "empty_reason": result.empty_reason,
        "timings_ms": result.timings_ms,
    }
    if result.trace is not None:
        out["trace"] = result.trace.to_json()
    print(json.dumps(out, ensure_ascii=False))


def _curate(driver, args, naming: NamePolicy, embedder, input_fn) -> int:
    """status, review and notes: an existing project only (the version gate), one Backend on main's driver."""
    meta = inspect_project(driver, naming, args.slug)
    backend = Backend(
        driver, open_project(driver, naming, args.slug, embedding=meta.embedding)
    )
    svc = ReviewService(backend)
    if args.command == "status":
        return _notes.status(svc)
    if args.command == "review":
        return _notes.review(svc, input_fn=input_fn)
    cmd = args.notes_command
    if cmd == "list":
        return _notes.notes_list(svc, pending=args.pending)
    if cmd == "show":
        return _notes.notes_show(svc, args.note_id)
    if cmd == "retract":
        return _notes.notes_retract(svc, args.note_id, args.reason)
    return _notes.notes_edit(
        svc,
        args.note_id,
        args.text,
        project=args.slug,
        embedder=_load_embedder(meta.embedding, args.model_dir, embedder),
    )


def _spool_retry(driver, args, naming: NamePolicy) -> int:
    """spool --retry: an existing project only (the version gate); resets batches through a Backend."""
    meta = inspect_project(driver, naming, args.slug)
    backend = Backend(
        driver, open_project(driver, naming, args.slug, embedding=meta.embedding)
    )
    return _spool.run(
        args.slug,
        args.spool_root or _purge.default_spool_roots(),
        retry=True,
        backend=backend,
        out=sys.stdout,
    )


def _audit(driver, args, naming: NamePolicy) -> int:
    """One line per finding: field, record id, pattern kinds. Never the value (D-13)."""
    meta = inspect_project(driver, naming, args.slug)
    open_project(
        driver, naming, args.slug, embedding=meta.embedding
    )  # the version gate
    exact = tuple(env_secret_values())
    findings = 0
    texts = read_texts(driver, meta)
    for record in texts:
        kinds = detect(record.text, exact)
        if kinds:
            findings += 1
            ref = safe_ref(record.field.split(".")[0], record.record_id, exact)
            print(f"{record.field}\t{ref}\t{','.join(kinds)}")
    print(
        f"{meta.db_name}: {findings} findings in {len(texts)} texts; "
        f"environment values checked: {len(exact)}"
    )
    return 1 if findings else 0


def main(
    argv: list[str] | None = None,
    *,
    naming: NamePolicy = PRODUCTION_NAMING,
    settings: Settings | None = None,
    embedder=None,
    input_fn=input,
    secret_fn=getpass.getpass,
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
        if args.command == "spool" and not args.retry:  # no settings, no connection
            return _spool.run(
                args.slug,
                args.spool_root or _purge.default_spool_roots(),
                retry=False,
                backend=None,
                out=sys.stdout,
            )
        value = _purge.read_value(secret_fn) if args.command == "purge" else None
        driver = connect(settings if settings is not None else _settings(args.env_file))
        if args.command == "purge":
            return _purge.run(
                driver,
                naming,
                args.slug,
                value,
                input_fn=input_fn,
                export_roots=args.export_root or [DEFAULT_EXPORT_ROOT],
                spool_roots=args.spool_root or _purge.default_spool_roots(),
                rebuild=args.rebuild,
                out=sys.stdout,
                err=sys.stderr,
            )
        if args.command == "spool":  # --retry
            return _spool_retry(driver, args, naming)
        if args.command in ("status", "review", "notes"):
            return _curate(driver, args, naming, embedder, input_fn)
        if args.command == "audit-secrets":
            return _audit(driver, args, naming)
        if args.command == "init":
            _init(driver, args, naming, embedding)
        elif args.command == "migrate":
            _migrate(driver, args, naming)
        elif args.command == "export":
            _export(driver, args, naming)
        elif args.command == "recall":
            _recall(driver, args, naming, embedder)
        else:
            _restore(driver, args, naming)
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
