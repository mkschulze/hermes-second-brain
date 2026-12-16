"""brain purge (STOR-08, D-01..D-03): remove a secret or personal value from a project database.

The only command that deletes knowledge. Order, fixed: no-echo prompt, find (database, extraction
spool, export directories), preview, typed-slug confirmation, in-place delete, fresh export (verified: manifest checksums and no copy of the
value in data.jsonl), drop, native restore from that export (counts checked against the manifest), search
again; only then the files: old exports of this project removed, spool files rewritten or deleted, and a
re-scan of both (STOR-08, D-04, A-4). The rebuild is what makes the delete real on disk: an in-place
delete leaves the plaintext in the WAL.
Nothing here prints, logs or raises with the value: every printed text goes through mask_preview.
"""

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from ..adapters.typedb.connection import inspect_project, open_project
from ..adapters.typedb.errors import BrainError, error_code
from ..adapters.typedb.export import DEFAULT_EXPORT_ROOT, export_project, read_manifest
from ..adapters.typedb.incident import PURGED_TEXT, find_matches, purge_in_place
from ..adapters.typedb.lifecycle import drop_project_db, restore_project_db
from ..core.boundary import bindable_text
from ..core.project import NamePolicy
from ..extraction.spool import SpoolFile, scan_files, scrub_job

MIN_VALUE_CHARS = 8
_PREVIEW_MAX = 64
_PREVIEW_SIDE = 28
_RUNBOOK = "docs/runbooks/purge.md"


def read_value(secret_fn) -> str:
    """The value from a no-echo prompt; shorter than MIN_VALUE_CHARS is refused (A-3)."""
    value = bindable_text(secret_fn("value to purge (input hidden): ")).strip()
    if len(value) < MIN_VALUE_CHARS:
        raise BrainError(
            f"the value must be at least {MIN_VALUE_CHARS} characters (a shorter text would match "
            "too much); remove shorter personal data with: brain notes retract <id>; "
            "nothing was changed"
        )
    return value


def mask_preview(text: str, value: str) -> str:
    """text with every case-insensitive copy of value replaced by [value], cut to its head and tail."""
    masked = re.sub(re.escape(value), "[value]", text, flags=re.IGNORECASE)
    masked = " ".join(masked.split())
    # find_matches folds case with casefold, re.IGNORECASE does not (sharp s, ss): a copy the regex
    # missed is still in masked. Check the whole text BEFORE cutting, or a copy straddling the cut
    # shows a partial value that no later check can see.
    if value.casefold() in masked.casefold():
        return "[hidden]"
    if len(masked) > _PREVIEW_MAX:
        masked = f"{masked[:_PREVIEW_SIDE]} ... {masked[-_PREVIEW_SIDE:]}"
        if (
            value.casefold() in masked.casefold()
        ):  # the " ... " join can spell a value that has it
            return "[hidden]"
    return masked


def value_forms(value: str) -> tuple[str, ...]:
    """How the value can appear inside a JSON line: raw, ensure_ascii escaped, UTF-8 escaped."""
    return (
        value,
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
    )


def file_contains(path: Path, value: str) -> bool:
    """True when any line holds the value, case-insensitively, in any of its JSON spellings.

    A line is also re-encoded without ASCII escapes: a stored umlaut is written as a lowercase
    hex escape, so a value typed in another case only matches the decoded text.
    """
    forms = [f.casefold() for f in value_forms(value)]
    with Path(path).open(encoding="utf-8", errors="replace") as f:
        for line in f:
            texts = [line.casefold()]
            try:
                texts.append(
                    json.dumps(json.loads(line), ensure_ascii=False).casefold()
                )
            except ValueError:
                pass
            if any(form in text for form in forms for text in texts):
                return True
    return False


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _try(fn, *args, **kwargs):
    """(result, None), or (None, why): a BrainError names files and databases, anything else may echo values."""
    try:
        return fn(*args, **kwargs), None
    except BrainError as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001 - driver messages echo keys and values: the code only
        return None, f"failed ({error_code(e)})"


def default_spool_roots() -> list[Path]:
    """The extraction spool of the active Hermes home (the CLI never imports Hermes)."""
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()
    return [home / "plugin-data" / "typedb_brain"]


def _uniq(roots) -> list[Path]:
    return list(dict.fromkeys(Path(r).expanduser().resolve() for r in roots))


def _warn_unscanned_defaults(
    spool_roots: list[Path], export_roots: list[Path], warn
) -> None:
    """--spool-root/--export-root replace the defaults: never skip an existing default silently (WR-02)."""
    for label, default, scanned in (
        ("spool", default_spool_roots(), spool_roots),
        ("export", [DEFAULT_EXPORT_ROOT], export_roots),
    ):
        for d in _uniq(default):
            if d.exists() and d not in scanned:
                warn(
                    f"warning: the default {label} directory {d} exists and is NOT scanned; "
                    f"pass it as --{label}-root to include it"
                )


def _spool_hits(roots: list[Path], value: str, warn) -> list[SpoolFile]:
    """Every spool file under roots that holds the value, of any project."""
    hits = []
    for root in roots:
        for f in scan_files(root):
            try:
                if file_contains(f.path, value):
                    hits.append(f)
            except OSError:
                warn(f"cannot read {f.path}: not checked")
    return hits


def _export_hits(
    roots: list[Path], db_name: str, value: str, warn
) -> tuple[list[Path], list[Path]]:
    """Export directories whose data.jsonl holds the value: (this project's, other projects')."""
    # the stamp is part of the name: db_name + "-" alone would also match project foo-bar for foo
    mine = re.compile(re.escape(db_name) + r"-\d{8}T\d{12}Z")
    ours, others = [], []
    for root in roots:
        for d in sorted(root.iterdir()) if root.is_dir() else []:
            data = d / "data.jsonl"
            try:
                if d.is_dir() and data.is_file() and file_contains(data, value):
                    (ours if mine.fullmatch(d.name) else others).append(d)
            except OSError:
                warn(f"cannot read {data}: not checked")
    return ours, others


def _database_part(
    driver, naming, slug, value, meta, matches, root, rebuild_db, say, warn
):
    """In-place delete, then a clean export (verified), then drop and restore when rebuild_db.

    Returns (exit code, or None when it all succeeded; export dir; counts of what was deleted).
    """
    done = purge_in_place(driver, meta.db_name, matches) if not matches.empty else None
    export_dir, why = _try(export_project, driver, naming, slug, root=root)
    if why is None:
        say(f"clean export: {export_dir}")
        _, why = _try(read_manifest, export_dir)
    if why is not None:
        warn(
            f"export failed ({why}); nothing was dropped; run brain purge {slug} --rebuild"
        )
        return 1, None, done
    if file_contains(export_dir / "data.jsonl", value):
        try:
            shutil.rmtree(export_dir)
            gone = "the export was removed"
        except OSError:
            gone = f"delete the export {export_dir} by hand: it holds plaintext"
        warn(f"the value is still in the export; nothing was dropped; {gone}")
        return 1, None, done
    if not rebuild_db:
        say(f"{meta.db_name} holds no copy of the value; it is not rebuilt")
        return None, export_dir, done

    restore_cmd = f"brain restore {slug} --from {shlex.quote(str(export_dir))}"
    say(f"dropping {meta.db_name} and restoring it from {export_dir}")
    _, why = _try(drop_project_db, driver, naming, slug)
    if why is not None:  # the clean export is the way back
        warn(
            f"drop of {meta.db_name} failed ({why}); the clean export is kept at {export_dir}; "
            f"if the database is gone restore it with: {restore_cmd}; otherwise run: "
            f"brain purge {slug} --rebuild"
        )
        return 1, export_dir, done
    _, why = _try(restore_project_db, driver, naming, slug, export_dir)
    if why is not None:
        warn(
            f"restore failed ({why}); the clean export is kept at {export_dir}; "
            f"restore with: {restore_cmd}"
        )
        return 1, export_dir, done
    meta = inspect_project(driver, naming, slug)
    if not find_matches(driver, meta, value).empty:
        warn(f"the value is still in {meta.db_name} after the rebuild; see {_RUNBOOK}")
        return 1, export_dir, done
    return None, export_dir, done


def _clean_files(spool_hits, old_exports, value, say, warn) -> tuple[int, int, int]:
    """Remove this project's old exports, rewrite readable jobs/ files, delete every other spool hit.

    Returns (rewritten, deleted, exports removed). A failure is only warned about: the re-scan decides.
    """
    rewritten = deleted = removed = 0
    for d in old_exports:
        try:
            shutil.rmtree(d)
            removed += 1
            say(f"removed old export: {d}")
        except OSError:
            warn(f"could not remove {d}: delete it by hand, it holds plaintext")
    for f in spool_hits:
        if f.area == "jobs" and f.kind == "job" and f.header is not None:
            try:
                scrub_job(f.path, value, PURGED_TEXT)
                if not file_contains(f.path, value):
                    rewritten += 1
                    continue
            except (OSError, ValueError):
                pass  # cannot be rewritten: deleted below
        try:
            f.path.unlink(missing_ok=True)
            deleted += 1
        except OSError:
            warn(f"could not delete {f.path}: delete it by hand")
    return rewritten, deleted, removed


def run(
    driver,
    naming: NamePolicy,
    slug: str,
    value: str,
    *,
    input_fn=input,
    export_roots: list[Path],
    spool_roots: list[Path] | None = None,
    rebuild: bool = False,
    out=None,
    err=None,
) -> int:
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err

    def say(text: str) -> None:
        print(text, file=out)

    def warn(text: str) -> None:
        print(text, file=err)

    meta = inspect_project(driver, naming, slug)
    open_project(driver, naming, slug, embedding=meta.embedding)  # the version gate
    say(
        f"stop every Hermes session that uses project {slug} first: a running session can "
        "write the value back"
    )
    matches = find_matches(driver, meta, value)
    if matches.blocked:
        for t in matches.blocked:
            warn(
                f"{t.field} {mask_preview(t.record_id, value)}: brain purge cannot rewrite this field"
            )
        warn(f"nothing was changed; see {_RUNBOOK}")
        return 1
    spool_roots = _uniq(default_spool_roots() if spool_roots is None else spool_roots)
    export_scan = _uniq(export_roots)
    _warn_unscanned_defaults(spool_roots, export_scan, warn)
    for r in spool_roots:
        say(f"scanning spool: {r}")
    for r in export_scan:
        say(f"scanning exports: {r}")
    spool_hits = _spool_hits(spool_roots, value, warn)
    old_exports, foreign = _export_hits(export_scan, meta.db_name, value, warn)
    for d in foreign:  # reported, never touched
        say(
            f"export of another project also holds the value: {d}; run brain purge for that project"
        )
    if matches.empty and not (rebuild or old_exports or spool_hits):
        say(
            "nothing found; run again with --rebuild if an earlier purge stopped before its rebuild"
        )
        return 0
    for t in matches.hits:
        say(
            f"{t.field} {mask_preview(t.record_id, value)}: {mask_preview(t.text, value)}"
        )
    if matches.resurrected:
        say(
            f"{_plural(len(matches.resurrected), 'older note')} may become current again "
            "(superseded only by a purged note)"
        )
    for f in spool_hits:
        say(f"spool {f.area} {f.kind}: {f.path}")
    for d in old_exports:
        say(f"export of this project: {d}")
    if matches.empty and (rebuild or old_exports):
        say(
            "nothing found in the database"
            + ("; --rebuild exports, drops and restores it anyway" if rebuild else "")
        )
    if input_fn(f"type {slug} to purge these items from {meta.db_name}: ") != slug:
        warn("purge cancelled; nothing was changed")
        return 1

    rebuilt = not matches.empty or rebuild
    done, export_dir = None, None
    if rebuilt or old_exports:
        # an old export of this project alone needs a clean export, not a rebuild of a clean database
        code, export_dir, done = _database_part(
            driver,
            naming,
            slug,
            value,
            meta,
            matches,
            export_roots[0],
            rebuilt,
            say,
            warn,
        )
        if code is not None:
            return code
    # only now, with the clean export verified and the restore done, do the old copies go
    rewritten, deleted, removed = _clean_files(
        spool_hits, [d for d in old_exports if d != export_dir], value, say, warn
    )
    left = [f.path for f in _spool_hits(spool_roots, value, warn)]
    left += _export_hits(export_scan, meta.db_name, value, warn)[0]
    if left:
        warn("still holding the value after the purge: delete these by hand")
        for p in left:
            warn(f"  {p}")
        return 1

    if rebuilt or old_exports:
        done = done or {"notes": 0, "episodes": 0, "concepts": 0, "fields": 0}
        say(
            f"purged from {meta.db_name}: {_plural(done['notes'], 'note')}, "
            f"{_plural(done['episodes'], 'transcript')}, {_plural(done['concepts'], 'concept')}, "
            f"{_plural(done['fields'], 'field')}; "
            + (
                f"database rebuilt from {export_dir}"
                if rebuilt
                else f"clean export {export_dir}"
            )
        )
    say(
        f"files: {_plural(rewritten, 'spool job')} rewritten, {_plural(deleted, 'spool file')} "
        f"deleted, {_plural(removed, 'old export')} removed"
    )
    say(
        "still to do by hand: clear Hermes' own copies of the conversation under HERMES_HOME "
        "(state.db, sessions/), rotate the secret itself, and clear the copies outside the brain "
        f"(Time Machine, Docker volume snapshots, copies you made); see {_RUNBOOK}"
    )
    return 0
