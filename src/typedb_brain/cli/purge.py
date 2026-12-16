"""brain purge (STOR-08, D-01..D-03): remove a secret or personal value from a project database.

The only command that deletes knowledge. Order, fixed: no-echo prompt, find, preview, typed-slug
confirmation, in-place delete, fresh export (verified: manifest checksums and no copy of the value in
data.jsonl), drop, native restore from that export (counts checked against the manifest), search again.
The rebuild is what makes the delete real on disk: an in-place delete leaves the plaintext in the WAL.
Nothing here prints, logs or raises with the value: every printed text goes through mask_preview.
"""

import json
import re
import shlex
import shutil
import sys
from pathlib import Path

from ..adapters.typedb.connection import inspect_project, open_project
from ..adapters.typedb.errors import BrainError, error_code
from ..adapters.typedb.export import export_project, read_manifest
from ..adapters.typedb.incident import find_matches, purge_in_place
from ..adapters.typedb.lifecycle import drop_project_db, restore_project_db
from ..core.boundary import bindable_text
from ..core.project import NamePolicy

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


def run(
    driver,
    naming: NamePolicy,
    slug: str,
    value: str,
    *,
    input_fn=input,
    export_roots: list[Path],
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
    if matches.empty and not rebuild:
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
    if matches.empty:
        say("nothing found; --rebuild exports, drops and restores the database anyway")
    if input_fn(f"type {slug} to purge these items from {meta.db_name}: ") != slug:
        warn("purge cancelled; nothing was changed")
        return 1

    done = purge_in_place(driver, meta.db_name, matches) if not matches.empty else None
    export_dir, why = _try(export_project, driver, naming, slug, root=export_roots[0])
    if why is None:
        say(f"clean export: {export_dir}")
        _, why = _try(read_manifest, export_dir)
    if why is not None:
        warn(
            f"export failed ({why}); nothing was dropped; run brain purge {slug} --rebuild"
        )
        return 1
    if file_contains(export_dir / "data.jsonl", value):
        try:
            shutil.rmtree(export_dir)
            gone = "the export was removed"
        except OSError:
            gone = f"delete the export {export_dir} by hand: it holds plaintext"
        warn(f"the value is still in the export; nothing was dropped; {gone}")
        return 1

    restore_cmd = f"brain restore {slug} --from {shlex.quote(str(export_dir))}"
    say(f"dropping {meta.db_name} and restoring it from {export_dir}")
    _, why = _try(drop_project_db, driver, naming, slug)
    if why is not None:  # the clean export is the way back
        warn(
            f"drop of {meta.db_name} failed ({why}); the clean export is kept at {export_dir}; "
            f"if the database is gone restore it with: {restore_cmd}; otherwise run: "
            f"brain purge {slug} --rebuild"
        )
        return 1
    _, why = _try(restore_project_db, driver, naming, slug, export_dir)
    if why is not None:
        warn(
            f"restore failed ({why}); the clean export is kept at {export_dir}; "
            f"restore with: {restore_cmd}"
        )
        return 1
    meta = inspect_project(driver, naming, slug)
    if not find_matches(driver, meta, value).empty:
        warn(f"the value is still in {meta.db_name} after the rebuild; see {_RUNBOOK}")
        return 1

    done = done or {"notes": 0, "episodes": 0, "concepts": 0, "fields": 0}
    say(
        f"purged from {meta.db_name}: {_plural(done['notes'], 'note')}, "
        f"{_plural(done['episodes'], 'transcript')}, {_plural(done['concepts'], 'concept')}, "
        f"{_plural(done['fields'], 'field')}; database rebuilt from {export_dir}"
    )
    say(
        "still to do by hand: clear Hermes' own copies of the conversation under HERMES_HOME "
        "(state.db, sessions/), rotate the secret itself, and delete older exports and "
        f"backups that hold it; see {_RUNBOOK}"
    )
    return 0
