"""Curation commands over ReviewService: status, review, notes list/show/edit/retract (D-06, D-18).

Each handler returns the exit code. Printed text drops terminal control characters: note text started
as conversation text (T-05-39). Hermes-free and driver-free.
"""

import getpass
import re
import sys
from collections.abc import Callable

from ..adapters.typedb.errors import BrainError
from ..core.canon import actor_id
from ..core.review import ReviewService
from ..core.secrets import REDACTED, FilterRefused, SecretFilter

# C0 and C1 controls, DEL; newline and tab stay
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_PROMPT = "accept (a), reject (r), skip (s), quit (q)? "


def _safe(text: str) -> str:
    return _CONTROL.sub("", text)


def _actor() -> str:
    try:
        who = getpass.getuser()
    except Exception:  # noqa: BLE001 - no passwd entry or env: still a stable, valid actor
        who = "unknown"
    return actor_id("cli", who)


def _day(when) -> str:
    return when.date().isoformat()


def _excerpt(text: str) -> str:
    return " ".join(text.split())[:100]


def _fail(message: str) -> int:
    print(f"brain: {_safe(message)}", file=sys.stderr)
    return 1


def status(svc: ReviewService, *, out: Callable[[str], None] = print) -> int:
    emit = lambda s: out(_safe(s))
    counts = svc.status()
    for kind in sorted(counts.notes):
        emit(f"{kind}: {counts.notes[kind]}")
    emit(
        f"live {counts.live}, pending review {counts.pending}, rejected {counts.rejected}, "
        f"retracted {counts.retracted}, superseded {counts.superseded}"
    )
    b = counts.batches
    emit(
        f"extraction: done {b.get('done', 0)}, pending {b.get('pending', 0)}, failed {b.get('failed', 0)}"
    )
    return 0


def review(
    svc: ReviewService, *, input_fn=input, out: Callable[[str], None] = print
) -> int:
    emit = lambda s: out(_safe(s))
    pending = svc.pending()
    if not pending:
        emit("no pending candidates")
        return 0
    by = _actor()
    done = {"accepted": 0, "rejected": 0, "skipped": 0}
    quit_ = False
    for n, note in enumerate(pending, 1):
        rec = svc.show(note.note_id)
        roles = sorted({r for _, r, _ in rec.derivations if r}) if rec else []
        emit(
            f"[{n}/{len(pending)}] {note.kind} {_day(note.valid_from)} id {note.note_id}"
        )
        emit(note.content)
        emit(
            f"origin {rec.origin if rec else '?'}, evidence {', '.join(roles) or 'none'}"
        )
        while True:
            try:
                key = input_fn(_PROMPT).strip().lower()
            except EOFError:  # end of input is quit
                key = "q"
            if key == "a":
                result = svc.accept(note.note_id, decided_by=by)
                emit(result)
                done["accepted"] += result == "accepted"
            elif key == "r":
                result = svc.reject(note.note_id, decided_by=by)
                emit(result)
                done["rejected"] += result == "rejected"
            elif key == "s":
                done["skipped"] += 1
            elif key == "q":
                quit_ = True
            else:
                emit("unknown key")
                continue
            break
        if quit_:
            break
    emit(
        f"accepted {done['accepted']}, rejected {done['rejected']}, skipped {done['skipped']}"
    )
    return 0


def notes_list(
    svc: ReviewService, *, pending: bool, out: Callable[[str], None] = print
) -> int:
    notes = svc.notes(pending_only=pending)
    if not notes:
        out("no notes")
    for n in sorted(notes, key=lambda n: (n.valid_from, n.note_id)):
        out(
            _safe(
                f"{n.note_id} | {n.kind} | {n.status} | {_day(n.valid_from)} | {_excerpt(n.content)}"
            )
        )
    return 0


def notes_show(
    svc: ReviewService, note_id: str, *, out: Callable[[str], None] = print
) -> int:
    emit = lambda s: out(_safe(s))
    rec = svc.show(note_id)
    if rec is None:
        return _fail("unknown note")
    s = rec.summary
    emit(f"kind: {s.kind}")
    emit(f"status: {s.status}")
    emit(f"content: {s.content}")
    emit(f"origin: {rec.origin}")
    emit(f"valid_from: {s.valid_from.isoformat()}")
    emit(f"recorded_at: {rec.recorded_at.isoformat()}")
    if rec.review:
        d, by, at = rec.review
        emit(f"review: {d} by {by} at {at.isoformat()}")
    if rec.retraction:
        by, at, reason = rec.retraction
        emit(f"retraction: by {by} at {at.isoformat()} reason {reason or '-'}")
    emit(f"supersedes: {', '.join(rec.supersedes) or '-'}")
    emit(f"superseded by: {', '.join(rec.superseded_by) or '-'}")
    for kind, other in rec.links:
        emit(f"link: {kind} -> {other}")
    for session, role, version in rec.derivations:
        emit(
            f"derivation: session {session}, evidence {role or '-'}, version {version or '-'}"
        )
    return 0


def notes_edit(
    svc: ReviewService,
    note_id: str,
    text: str,
    *,
    project: str,
    embedder,
    out: Callable[[str], None] = print,
) -> int:
    try:
        clean = SecretFilter().clean(text)
    except FilterRefused:
        raise BrainError("the secret filter refused the text") from None
    if not clean.replace(REDACTED, "").strip():
        return _fail("nothing left to store after secret filtering")
    result, new_id = svc.edit(
        note_id, clean, project=project, embedder=embedder, decided_by=_actor()
    )
    if result == "edited":
        out(f"edited: {note_id} -> {new_id}")
        return 0
    if result == "unchanged":
        out("unchanged")
        return 0
    return _fail("unknown note" if result == "unknown note" else f"note is {result}")


def notes_retract(
    svc: ReviewService,
    note_id: str,
    reason: str | None,
    *,
    out: Callable[[str], None] = print,
) -> int:
    try:
        clean = None if reason is None else SecretFilter().clean(reason)
    except FilterRefused:
        raise BrainError("the secret filter refused the reason") from None
    result = svc.retract(note_id, retracted_by=_actor(), reason=clean)
    if result == "unknown note":
        return _fail(result)
    out(result)
    return 0
