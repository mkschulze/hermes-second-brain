"""Export of a project database: a native snapshot plus a checksummed manifest.

An export is a PLAINTEXT copy of the whole memory (notes, transcripts, vectors). Directories are
0700 and files 0600, outside the repo by default, and an export is in the purge scope of Phase 6.
"""

import datetime as dtm
import hashlib
import json
import os
import shutil
from dataclasses import asdict
from importlib.metadata import version as dist_version
from pathlib import Path

from typedb.driver import FileCompression, TransactionType

from ...core.identifiers import (
    Decision,
    EvidenceRole,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)
from ...core.project import EmbeddingConfig
from ...core.secrets import FilterRefused
from ...infra import pins
from . import queries
from .connection import inspect_project
from .errors import ExportFailed, RestoreFailed, error_code
from .repository import RETRACTED_CONTENT
from .values import parse_server_datetime

# src/typedb_brain/adapters/typedb/export.py -> the repository root; never the current directory
DEFAULT_PIN_FILE = Path(__file__).resolve().parents[4] / "versions.toml"
DEFAULT_EXPORT_ROOT = Path.home() / ".local" / "share" / "typedb-brain" / "exports"
MANIFEST_FORMAT = "typedb-brain-export/1"
JSONL_FORMAT = "typedb-brain-jsonl/1"
NATIVE_FILES = ("schema.typeql", "data.typedb")


def _total(tx, query: str) -> int:
    rows = list(tx.query(query).resolve().as_concept_rows())
    return rows[0].get("total").try_get_value() if rows else 0


def _count_keys(attribute: str) -> list[str]:
    return [
        *queries.COUNTED_TYPES,
        *(f"note.{a}" for a in (attribute, "external_ref", "last_used_at")),
    ]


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


def _server_pin(pin_file: Path) -> dict:
    """image and digest from versions.toml, checked before anything is written."""
    try:
        server = pins.load(pin_file)["server"]
        pin = {k: server[k] for k in ("image", "digest")}
        if not all(isinstance(v, str) and v for v in pin.values()):
            raise ValueError
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ):  # tomllib.TOMLDecodeError is a ValueError
        raise ExportFailed(
            f"{pin_file} is missing or has no [server] image and digest; "
            "the export manifest records what built the snapshot"
        ) from None
    return pin


def export_project(
    driver,
    naming,
    slug: str,
    *,
    root: Path | None = None,
    pin_file: Path | None = None,
) -> Path:
    """Write a fresh 0700 directory holding schema.typeql, data.typedb and manifest.json; return it.

    Never overwrites: the directory name carries a UTC timestamp with microseconds and is created
    exclusively. The JSONL copy and the manifest counts come from one READ transaction taken right
    after the native export, so run it while the project is idle. versions.toml (default: the one
    next to the package's repository root, not the current directory) is validated before anything
    is written. If the export fails, the directory this call created is removed again; if that fails
    too, the error names it, because it holds plaintext.
    """
    meta = inspect_project(
        driver, naming, slug
    )  # missing or uninitialised raises; never creates
    server_pin = _server_pin(pin_file if pin_file is not None else DEFAULT_PIN_FILE)
    base = Path(root) if root is not None else DEFAULT_EXPORT_ROOT
    # shortcut: umask is process-wide; fine for the CLI, the plugin must never call export
    old = os.umask(0o077)
    try:
        base.mkdir(parents=True, exist_ok=True)
        stamp = dtm.datetime.now(dtm.UTC).strftime("%Y%m%dT%H%M%S%fZ")
        out = base / f"{meta.db_name}-{stamp}"
        out.mkdir(mode=0o700)  # exist_ok False: a directory is never reused
        try:
            _export_into(driver, meta, slug, out, server_pin)
        except Exception as e:  # noqa: BLE001 - any failure leaves a partial plaintext directory
            code = error_code(e)
            try:
                shutil.rmtree(out)
            except OSError:
                raise ExportFailed(
                    f"export of {meta.db_name} failed ({code}); partial plaintext output "
                    f"remains in {out}: delete it"
                ) from None
            raise ExportFailed(
                f"export of {meta.db_name} failed ({code}); the partial output was removed"
            ) from None
    finally:
        os.umask(old)
    return out


def _export_into(driver, meta, slug: str, out: Path, server_pin: dict) -> None:
    driver.databases.get(meta.db_name).export_to_file(
        str(out / "schema.typeql"), str(out / "data.typedb"), FileCompression.ZSTD
    )
    sv = driver.server_version()
    header = {
        "rec": "header",
        "format": JSONL_FORMAT,
        "project": slug,
        "schema_version": meta.schema_version,
        "server": sv.version,
        "driver": dist_version("typedb-driver"),
        "embedding": asdict(meta.embedding),
    }
    with driver.transaction(meta.db_name, TransactionType.READ) as tx:
        counts = _write_jsonl(tx, out / "data.jsonl", header, meta.embedding.attribute)
    files = {name: _sha256(out / name) for name in (*NATIVE_FILES, "data.jsonl")}
    manifest = {
        "format": MANIFEST_FORMAT,
        "project": slug,
        "db_name": meta.db_name,
        "created_at": dtm.datetime.now(dtm.UTC).isoformat(),
        "server": {"distribution": sv.distribution, "version": sv.version},
        "driver_version": dist_version("typedb-driver"),
        "image": server_pin["image"],
        "digest": server_pin["digest"],
        "schema_version": meta.schema_version,
        "embedding": asdict(meta.embedding),
        "counts": counts,
        "files": files,
    }
    with (out / "manifest.json").open("x", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)


def _docs(tx, query: str) -> list[dict]:
    docs = list(tx.query(query).resolve().as_concept_documents())
    # sorted, so the same data gives the same file
    return sorted(docs, key=lambda d: json.dumps(d, sort_keys=True))


def _records(tx, attribute: str):
    """Records in dependency order: every record only refers to ones written before it."""
    for doc in _docs(tx, queries.EXPORT_NOTES):
        attrs = doc["attrs"]
        if attribute in attrs:
            attrs["embedding"] = attrs.pop(
                attribute
            )  # the file format has one fixed key
        yield {"rec": "note", "kind": doc["kind"], "attrs": attrs}
    for doc in _docs(tx, queries.EXPORT_CONCEPTS):
        yield {"rec": "concept", **doc["attrs"]}
    for doc in _docs(tx, queries.EXPORT_MENTIONS):
        yield {"rec": "mention", **doc}
    for doc in _docs(tx, queries.EXPORT_SESSIONS):
        yield {"rec": "session", **doc["attrs"]}
    for doc in _docs(tx, queries.EXPORT_EPISODES):
        yield {"rec": "episode", **doc["attrs"], "session_id": doc["session_id"]}
    for source_kind in SourceKind:
        for doc in _docs(tx, queries.export_derivations(source_kind)):
            yield {
                "rec": "derivation",
                "source_kind": source_kind.value,
                "note": doc["note"],
                "source_id": doc["source_id"],
                **doc["attrs"],
            }
    for kind in LinkKind:
        for doc in _docs(tx, queries.export_links(kind)):
            yield {
                "rec": "link",
                "kind": kind.value,
                "source": doc["source"],
                "target": doc["target"],
                **doc["attrs"],
            }
    for doc in _docs(tx, queries.EXPORT_SUPERSESSIONS):
        yield {
            "rec": "supersession",
            "newer": doc["newer"],
            "older": doc["older"],
            **doc["attrs"],
        }
    for doc in _docs(tx, queries.EXPORT_REVIEWS):
        yield {"rec": "review", "note": doc["note"], **doc["attrs"]}
    for doc in _docs(tx, queries.EXPORT_RETRACTIONS):
        attrs = dict(doc["attrs"])
        if "retraction_reason" in attrs:
            attrs["reason"] = attrs.pop("retraction_reason")
        yield {"rec": "retraction", "note": doc["note"], **attrs}


def _write_jsonl(tx, path: Path, header: dict, attribute: str) -> dict[str, int]:
    """header, records, footer; the footer counts come from the same transaction as the records."""
    with path.open("x", encoding="utf-8") as f:
        f.write(json.dumps(header, sort_keys=True) + "\n")
        for record in _records(tx, attribute):
            f.write(json.dumps(record, sort_keys=True) + "\n")
        counts = _count_all(tx, attribute)
        footer = {"rec": "footer", "counts": counts}
        f.write(json.dumps(footer, sort_keys=True) + "\n")
    return counts


def _check_manifest_shape(manifest: dict) -> None:
    """Types, required keys and known count names; ValueError/KeyError/TypeError on any deviation."""
    if manifest["format"] != MANIFEST_FORMAT:
        raise ValueError
    files = manifest["files"]
    if not isinstance(files, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in files.items()
    ):
        raise ValueError
    if not all(isinstance(manifest[k], str) for k in ("project", "db_name")):
        raise ValueError
    if type(manifest["schema_version"]) is not int:
        raise ValueError
    config = EmbeddingConfig(
        **manifest["embedding"]
    )  # TypeError/ValueError when malformed
    counts = manifest["counts"]
    if not isinstance(counts, dict) or counts.keys() != set(
        _count_keys(config.attribute)
    ):
        raise ValueError
    if not all(type(v) is int and v >= 0 for v in counts.values()):
        raise ValueError


def read_manifest(export_dir: Path) -> dict:
    """Parse manifest.json, check its whole shape, then the sha256 of every listed file.

    Names the file, never contents. Runs before restore creates anything, so a malformed
    manifest leaves no database behind.
    """
    export_dir = Path(export_dir)
    try:
        manifest = json.loads((export_dir / "manifest.json").read_text("utf-8"))
        _check_manifest_shape(manifest)
    except (OSError, ValueError, KeyError, TypeError):
        raise RestoreFailed(
            "manifest.json is missing or not a valid export manifest"
        ) from None
    for name, digest in manifest["files"].items():
        if Path(name).name != name or not (export_dir / name).is_file():
            raise RestoreFailed(
                f"export file {name!r} is missing or has an invalid name"
            )
        if _sha256(export_dir / name) != digest:
            raise RestoreFailed(f"export file {name} fails its sha256 check")
    return manifest


def read_jsonl_header(path: Path) -> dict:
    """The first line of data.jsonl, checked for format, schema_version and embedding."""
    try:
        with Path(path).open(encoding="utf-8") as f:
            header = json.loads(f.readline())
        if (
            header["rec"] != "header"
            or header["format"] != JSONL_FORMAT
            or type(header["schema_version"]) is not int
            or not isinstance(header["embedding"], dict)
        ):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise RestoreFailed("data.jsonl has no valid header") from None
    return header


# extraction_batch and batch_session are deliberately not exported: they are progress markers, a
# restored database re-extracts idempotently by note id, and they are not in COUNTED_TYPES.


def _dt(text):
    return parse_server_datetime(text)


def _note(repo, clean, r):
    attrs = r["attrs"]
    nid = attrs["note_id"]
    repo.add_note(
        nid,
        NoteKind(r["kind"]),
        clean(attrs["content"]),
        valid_from=_dt(attrs["valid_from"]),
        origin=Origin(attrs["origin"]),
        embedding=attrs.get("embedding"),
        external_refs=attrs.get("external_ref", ()),
        recorded_at=_dt(attrs["recorded_at"]),
        # only a retracted note's hash differs from its stored text (D-19); any other hash is
        # recomputed from the filtered text, so a masked secret never leaves an unmasked digest
        content_hash=attrs.get("content_hash")
        if attrs["content"] == RETRACTED_CONTENT
        else None,
    )
    if "last_used_at" in attrs:
        repo.touch_last_used(nid, _dt(attrs["last_used_at"]))


_HANDLERS = {
    "note": _note,
    "concept": lambda repo, clean, r: repo.add_concept(clean(r["concept_name"])),
    "mention": lambda repo, clean, r: repo.add_mention(r["note"], clean(r["concept"])),
    "session": lambda repo, clean, r: repo.add_session(
        r["session_id"], recorded_at=_dt(r["recorded_at"])
    ),
    "episode": lambda repo, clean, r: repo.add_episode(
        r["episode_id"],
        r["session_id"],
        clean(r["transcript"]),
        recorded_at=_dt(r["recorded_at"]),
    ),
    "derivation": lambda repo, clean, r: repo.add_derivation(
        r["note"],
        source_kind=SourceKind(r["source_kind"]),
        source_id=r["source_id"],
        extraction_version=r.get("extraction_version"),
        model_id=r.get("model_id"),
        evidence_role=EvidenceRole(r["evidence_role"])
        if "evidence_role" in r
        else None,
    ),
    "link": lambda repo, clean, r: repo.add_link(
        LinkKind(r["kind"]),
        r["source"],
        r["target"],
        origin=Origin(r["origin"]),
        recorded_at=_dt(r["recorded_at"]),
    ),
    "supersession": lambda repo, clean, r: repo.supersede(
        r["newer"],
        r["older"],
        origin=Origin(r["origin"]),
        recorded_at=_dt(r["recorded_at"]),
    ),
    "review": lambda repo, clean, r: repo.record_review(
        r["note"],
        Decision(r["decision"]),
        decided_by=r["decided_by"],
        decided_at=_dt(r["decided_at"]),
    ),
    "retraction": lambda repo, clean, r: repo.restore_retraction(
        r["note"],
        retracted_at=_dt(r["retracted_at"]),
        retracted_by=r["retracted_by"],
        reason=clean(r["reason"]) if "reason" in r else None,
    ),
}


def load_jsonl(repo, path: Path, secret_filter) -> dict[str, int]:
    """Replay data.jsonl through the repository (bound values, every text through the filter).

    Returns the footer counts. Every write is idempotent, so replaying the same file changes nothing.
    shortcut: one transaction per record; batch when exports reach 10^4 notes (EVAL-07).
    """
    footer = None
    with Path(path).open(encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if footer is not None:
                raise RestoreFailed(f"line {n}: records after the footer")
            try:
                record = json.loads(line)
                rec = record["rec"]
                if n == 1:
                    if rec != "header" or record["format"] != JSONL_FORMAT:
                        raise ValueError
                elif rec == "footer":
                    footer = dict(record["counts"])
                else:
                    _HANDLERS[rec](repo, secret_filter.clean, record)
            except (ValueError, KeyError, TypeError, FilterRefused):
                raise RestoreFailed(f"line {n}: invalid or unknown record") from None
    if footer is None:
        raise RestoreFailed("export is truncated: no footer")
    return footer
