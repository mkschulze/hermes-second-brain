"""Export of a project database: a native snapshot plus a checksummed manifest.

An export is a PLAINTEXT copy of the whole memory (notes, transcripts, vectors). Directories are
0700 and files 0600, outside the repo by default, and an export is in the purge scope of Phase 6.
"""

import datetime as dtm
import hashlib
import json
import os
from dataclasses import asdict
from importlib.metadata import version as dist_version
from pathlib import Path

from typedb.driver import FileCompression, TransactionType

from ...infra import pins
from . import queries
from .connection import inspect_project
from .errors import RestoreFailed

DEFAULT_EXPORT_ROOT = Path.home() / ".local" / "share" / "typedb-brain" / "exports"
MANIFEST_FORMAT = "typedb-brain-export/1"
NATIVE_FILES = ("schema.typeql", "data.typedb")


def _total(tx, query: str) -> int:
    rows = list(tx.query(query).resolve().as_concept_rows())
    return rows[0].get("total").try_get_value() if rows else 0


def _count_all(tx, attribute: str) -> dict[str, int]:
    counts = {t: _total(tx, queries.count_query(t)) for t in queries.COUNTED_TYPES}
    for attr in (attribute, "external_ref", "last_used_at"):
        counts[f"note.{attr}"] = _total(tx, queries.count_owned(attr))
    return counts


def count_instances(
    driver, db_name: str, attribute: str = "embedding"
) -> dict[str, int]:
    """Instances per type plus note-attribute pairs, from one READ transaction."""
    with driver.transaction(db_name, TransactionType.READ) as tx:
        return _count_all(tx, attribute)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def export_project(driver, naming, slug: str, *, root: Path | None = None) -> Path:
    """Write a fresh 0700 directory holding schema.typeql, data.typedb and manifest.json; return it.

    Never overwrites: the directory name carries a UTC timestamp with microseconds and is created
    exclusively. Counts are read right after the export, so run it while the project is idle.
    """
    meta = inspect_project(
        driver, naming, slug
    )  # missing or uninitialised raises; never creates
    base = Path(root) if root is not None else DEFAULT_EXPORT_ROOT
    # shortcut: umask is process-wide; fine for the CLI, the plugin must never call export
    old = os.umask(0o077)
    try:
        base.mkdir(parents=True, exist_ok=True)
        stamp = dtm.datetime.now(dtm.UTC).strftime("%Y%m%dT%H%M%S%fZ")
        out = base / f"{meta.db_name}-{stamp}"
        out.mkdir(mode=0o700)  # exist_ok False: a directory is never reused
        driver.databases.get(meta.db_name).export_to_file(
            str(out / "schema.typeql"), str(out / "data.typedb"), FileCompression.ZSTD
        )
        counts = count_instances(driver, meta.db_name, meta.embedding.attribute)
        files = {name: _sha256(out / name) for name in NATIVE_FILES}
        sv = driver.server_version()
        pin_file = Path("versions.toml")
        server_pin = pins.load(pin_file)["server"] if pin_file.exists() else {}
        manifest = {
            "format": MANIFEST_FORMAT,
            "project": slug,
            "db_name": meta.db_name,
            "created_at": dtm.datetime.now(dtm.UTC).isoformat(),
            "server": {"distribution": sv.distribution, "version": sv.version},
            "driver_version": dist_version("typedb-driver"),
            "image": server_pin.get("image"),
            "digest": server_pin.get("digest"),
            "schema_version": meta.schema_version,
            "embedding": asdict(meta.embedding),
            "counts": counts,
            "files": files,
        }
        with (out / "manifest.json").open("x", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
    finally:
        os.umask(old)
    return out


def read_manifest(export_dir: Path) -> dict:
    """Parse manifest.json and verify the sha256 of every listed file; names the file, never contents."""
    export_dir = Path(export_dir)
    try:
        manifest = json.loads((export_dir / "manifest.json").read_text("utf-8"))
        files = manifest["files"]
        if manifest["format"] != MANIFEST_FORMAT or not isinstance(files, dict):
            raise ValueError
        for key in ("project", "schema_version", "embedding", "counts"):
            manifest[key]
    except (OSError, ValueError, KeyError, TypeError):
        raise RestoreFailed(
            "manifest.json is missing or not a valid export manifest"
        ) from None
    for name, digest in files.items():
        if Path(name).name != name or not (export_dir / name).is_file():
            raise RestoreFailed(
                f"export file {name!r} is missing or has an invalid name"
            )
        if _sha256(export_dir / name) != digest:
            raise RestoreFailed(f"export file {name} fails its sha256 check")
    return manifest
