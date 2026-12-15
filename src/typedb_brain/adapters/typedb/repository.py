"""The only write path into a project database.

Every value is bound through given rows; labels come from enums via identifiers.label(); ids pass
parse_id; free text must be CleanText (D-12). Every write is an idempotent insert that never
overwrites (D-09). One Repository instance serves one database, obtained from the open_project gate.
"""

import datetime as dtm
import hashlib
import logging
import math
import time
import unicodedata
from collections.abc import Callable, Sequence
from typing import Any

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.identifiers import (
    Decision,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
    label,
    parse_external_ref,
    parse_id,
)
from ...core.secrets import CleanText, ensure_clean
from . import queries
from .connection import OpenProject
from .errors import WriteFailed, error_code
from .values import UtcDatetime, utc_now

log = logging.getLogger(__name__)

Query = Callable[..., int]


def run_write(
    driver,
    db_name: str,
    work: Callable[[Query], Any],
    *,
    attempts: int = 3,
    backoff_s: float = 0.05,
) -> Any:
    """One WRITE transaction per attempt; only an isolation conflict (STC2, F18-F20) is retried.

    work receives q(query, rows=None) -> number of answer rows. Failures surface as WriteFailed
    carrying the [CODE] only: driver messages echo keys, values and whole queries (D-13).
    """

    def q(tx, query: str, rows=None) -> int:
        answer = tx.query(query, given_rows=rows).resolve()
        return sum(1 for _ in answer.as_concept_rows())

    for attempt in range(attempts):
        try:
            with driver.transaction(db_name, TransactionType.WRITE) as tx:
                result = work(lambda query, rows=None: q(tx, query, rows))
                tx.commit()
            return result
        except TypeDBDriverException as e:
            code = error_code(e)
        if code == "STC2" and attempt + 1 < attempts:
            log.warning("write conflict code=STC2 attempt=%d", attempt + 1)
            time.sleep(backoff_s * 2**attempt)
            continue
        log.warning("write failed code=%s", code)
        raise WriteFailed(code)
    raise AssertionError("attempts must be at least 1")


def _utc(value: object) -> UtcDatetime:
    if not isinstance(value, dtm.datetime):
        raise TypeError("expected a datetime")
    return UtcDatetime(value)  # ValueError when naive (D-10)


def _vector(value: object, dim: int) -> list[float]:
    if isinstance(value, str | bytes) or not isinstance(value, Sequence):
        raise TypeError("embedding must be a sequence of floats")
    if len(value) != dim:
        raise ValueError(f"embedding must have {dim} elements")
    vec = []
    for x in value:
        if isinstance(x, bool) or not isinstance(x, int | float):
            raise TypeError("embedding elements must be numbers")
        if not math.isfinite(x):
            raise ValueError("embedding elements must be finite")
        vec.append(float(x))
    if not any(vec):
        raise ValueError("embedding must not be all zero")
    return vec


def _canon(text: CleanText) -> str:
    """Concept names are stored lower-case NFKC and stripped, the form recall searches for (WR-02)."""
    canon = unicodedata.normalize("NFKC", str(text)).lower().strip()
    if not canon:
        raise ValueError("concept name must not be empty")
    return canon


class Repository:
    def __init__(
        self,
        driver,
        project: OpenProject,
        *,
        clock: Callable[[], dtm.datetime] = utc_now,
    ) -> None:
        if not isinstance(project, OpenProject):
            raise TypeError("project must come from open_project()")
        self._driver = driver
        self._project = project
        self._clock = clock

    def _write(self, work):
        return run_write(self._driver, self._project.db_name, work)

    def add_note(
        self,
        note_id: str,
        kind: NoteKind,
        content: str,
        *,
        valid_from: dtm.datetime,
        origin: Origin,
        embedding: Sequence[float] | None = None,
        external_refs: Sequence[str] = (),
        recorded_at: dtm.datetime | None = None,
    ) -> bool:
        """Insert a note unless note_id exists; True when written. Notes are immutable afterwards."""
        note_id = parse_id(note_id)
        text = ensure_clean(content)
        origin_label = label(origin, Origin)
        vf = _utc(valid_from)
        ra = _utc(recorded_at if recorded_at is not None else self._clock())
        cfg = self._project.embedding
        vec = None if embedding is None else _vector(embedding, cfg.dim)
        if isinstance(external_refs, str):
            raise TypeError("external_refs must be a sequence of strings")
        refs = sorted({parse_external_ref(r) for r in external_refs})
        query = queries.insert_note(kind, None if vec is None else cfg, len(refs))
        row = {
            "i": note_id,
            "c": str(text),
            "h": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "vf": vf,
            "ra": ra,
            "o": origin_label,
        }
        if vec is not None:
            row["v"] = vec
        row.update({f"r{k}": r for k, r in enumerate(refs)})
        return self._write(lambda q: q(query, [row])) > 0

    def _stamp(self, recorded_at: dtm.datetime | None) -> UtcDatetime:
        return _utc(recorded_at if recorded_at is not None else self._clock())

    def add_concept(self, name: str) -> bool:
        """Insert a concept unless it exists; True when written. The name is folded (_canon)."""
        row = [{"n": _canon(ensure_clean(name))}]

        def work(q):
            return 0 if q(queries.CONCEPT_EXISTS, row) else q(queries.PUT_CONCEPT, row)

        return self._write(work) > 0

    def add_mention(self, note_id: str, concept_name: str) -> bool:
        """Link a note to a concept, creating the concept; True when the mention was written.

        False for a replay and for a note that does not exist.
        """
        note_id = parse_id(note_id)
        name = _canon(ensure_clean(concept_name))

        def work(q):
            if not q(queries.NOTE_EXISTS, [{"i": note_id}]):
                return 0
            q(queries.PUT_CONCEPT, [{"n": name}])
            row = [{"i": note_id, "n": name}]
            return 0 if q(queries.MENTION_EXISTS, row) else q(queries.PUT_MENTION, row)

        return self._write(work) > 0

    def add_link(
        self,
        kind: LinkKind,
        source_id: str,
        target_id: str,
        *,
        origin: Origin,
        recorded_at: dtm.datetime | None = None,
    ) -> bool:
        query = queries.insert_link(kind)
        return self._pair(query, source_id, target_id, origin, recorded_at)

    def supersede(
        self,
        newer_id: str,
        older_id: str,
        *,
        origin: Origin,
        recorded_at: dtm.datetime | None = None,
    ) -> bool:
        """Record that newer replaces older. The older note is not touched; its end of validity is derived."""
        return self._pair(
            queries.INSERT_SUPERSESSION, newer_id, older_id, origin, recorded_at
        )

    def _pair(self, query, a, b, origin, recorded_at) -> bool:
        a, b = parse_id(a), parse_id(b)
        if a == b:
            raise ValueError("a note cannot link to itself")
        row = [
            {"a": a, "b": b, "ra": self._stamp(recorded_at), "o": label(origin, Origin)}
        ]
        return self._write(lambda q: q(query, row)) > 0

    def add_session(
        self, session_id: str, *, recorded_at: dtm.datetime | None = None
    ) -> bool:
        row = [{"s": parse_id(session_id), "ra": self._stamp(recorded_at)}]
        return self._write(lambda q: q(queries.INSERT_SESSION, row)) > 0

    def add_episode(
        self,
        episode_id: str,
        session_id: str,
        transcript: str,
        *,
        recorded_at: dtm.datetime | None = None,
    ) -> bool:
        """Store an episode, creating its session when absent (one transaction)."""
        episode_id, session_id = parse_id(episode_id), parse_id(session_id)
        text = ensure_clean(transcript)
        ra = self._stamp(recorded_at)

        def work(q):
            q(queries.INSERT_SESSION, [{"s": session_id, "ra": ra}])
            row = {"e": episode_id, "s": session_id, "t": str(text), "ra": ra}
            return q(queries.INSERT_EPISODE, [row])

        return self._write(work) > 0

    def add_derivation(
        self,
        note_id: str,
        *,
        source_kind: SourceKind,
        source_id: str,
        extraction_version: str | None = None,
        model_id: str | None = None,
    ) -> bool:
        query = queries.insert_derivation(
            source_kind, extraction_version is not None, model_id is not None
        )
        row = {"i": parse_id(note_id), "src": parse_id(source_id)}
        if extraction_version is not None:
            row["ev"] = parse_id(extraction_version)
        if model_id is not None:
            row["mi"] = parse_id(model_id)
        return self._write(lambda q: q(query, [row])) > 0

    def record_review(
        self,
        note_id: str,
        decision: Decision,
        *,
        decided_by: str,
        decided_at: dtm.datetime | None = None,
    ) -> bool:
        """First decision wins (D-01: a second review is refused by the schema, so it is skipped here)."""
        row = [
            {
                "i": parse_id(note_id),
                "d": label(decision, Decision),
                "da": self._stamp(decided_at),
                "by": parse_id(decided_by),
            }
        ]
        return self._write(lambda q: q(queries.INSERT_REVIEW, row)) > 0

    def restore_retraction(
        self,
        note_id: str,
        *,
        retracted_at: dtm.datetime,
        retracted_by: str,
        reason: str | None = None,
    ) -> bool:
        """Import only: records an existing retraction. It does not redact content or embedding
        (Phase 5's retract() does)."""
        row = {
            "i": parse_id(note_id),
            "ra": _utc(retracted_at),
            "by": parse_id(retracted_by),
        }
        if reason is not None:
            row["re"] = str(ensure_clean(reason))
        query = queries.insert_retraction_record(reason is not None)
        return self._write(lambda q: q(query, [row])) > 0

    def touch_last_used(self, note_id: str, at: dtm.datetime) -> bool:
        """The only change a note ever sees; replaces the previous value. False for a missing note."""
        row = [{"i": parse_id(note_id), "t": _utc(at)}]
        return self._write(lambda q: q(queries.TOUCH_LAST_USED, row)) > 0
