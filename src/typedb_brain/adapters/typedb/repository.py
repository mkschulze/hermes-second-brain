"""The only write path into a project database.

Every value is bound through given rows; labels come from enums via identifiers.label(); ids pass
parse_id; free text must be CleanText (D-12). Every write is an idempotent insert that never
overwrites (D-09). One Repository instance serves one database, obtained from the open_project gate.
"""

import datetime as dtm
import hashlib
import logging
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.canon import canon_concept
from ...core.extraction_model import CommitPlan
from ...core.identifiers import (
    Decision,
    EvidenceRole,
    ExtractionState,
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

_TOUCH_CHUNK = 200  # rows per TOUCH_LAST_USED query in touch_last_used_many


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


def _attempts(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("attempts must be a non-negative int")
    return value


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


def _canonical_name(name: CleanText) -> str:
    """The clean concept name, which must already be canon_concept form (D-15, AR-04).

    Callers fold first, then filter: a masked name ("[REDACTED]") is not canonical and is refused,
    so a folded credential can never be stored. The message never echoes the name.
    """
    text = str(name)
    if text != canon_concept(text):
        raise ValueError(
            "concept name must be canonical: apply canon_concept before SecretFilter.clean"
        )
    return text


RETRACTED_CONTENT = "[retracted]"


_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def _note_stmt(
    cfg,
    note_id,
    kind,
    text,
    valid_from,
    origin,
    embedding,
    external_refs,
    ra,
    content_hash=None,
) -> tuple[str, dict]:
    """Validated query and row of one note insert; add_note and commit share it."""
    note_id = parse_id(note_id)
    origin_label = label(origin, Origin)
    vf = _utc(valid_from)
    vec = None if embedding is None else _vector(embedding, cfg.dim)
    if isinstance(external_refs, str):
        raise TypeError("external_refs must be a sequence of strings")
    refs = sorted({parse_external_ref(r) for r in external_refs})
    if content_hash is None:
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    elif not isinstance(content_hash, str) or not _SHA256_HEX.fullmatch(content_hash):
        raise ValueError("content_hash must be 64 lowercase hex characters")
    query = queries.insert_note(kind, None if vec is None else cfg, len(refs))
    row = {
        "i": note_id,
        "c": str(text),
        "h": content_hash,
        "vf": vf,
        "ra": ra,
        "o": origin_label,
    }
    if vec is not None:
        row["v"] = vec
    row.update({f"r{k}": r for k, r in enumerate(refs)})
    return query, row


def _mention_work(q: Query, note_id: str, name: str) -> int:
    """The mention rows written (0 for a replay or an absent note); the concept is created on the way."""
    if not q(queries.NOTE_EXISTS, [{"i": note_id}]):
        return 0
    q(queries.PUT_CONCEPT, [{"n": name}])
    row = [{"i": note_id, "n": name}]
    return 0 if q(queries.MENTION_EXISTS, row) else q(queries.PUT_MENTION, row)


def _pair_stmt(a, b, origin, ra) -> dict:
    a, b = parse_id(a), parse_id(b)
    if a == b:
        raise ValueError("a note cannot link to itself")
    return {"a": a, "b": b, "ra": ra, "o": label(origin, Origin)}


def _derivation_stmt(
    note_id, source_kind, source_id, evidence_role, extraction_version, model_id
) -> tuple[str, dict]:
    query = queries.insert_derivation(
        source_kind,
        extraction_version is not None,
        model_id is not None,
        evidence_role is not None,
    )
    row = {"i": parse_id(note_id), "src": parse_id(source_id)}
    if evidence_role is not None:
        row["er"] = label(evidence_role, EvidenceRole)
    if extraction_version is not None:
        row["ev"] = parse_id(extraction_version)
    if model_id is not None:
        row["mi"] = parse_id(model_id)
    return query, row


def _review_stmt(note_id, decision, decided_by, decided_at) -> dict:
    return {
        "i": parse_id(note_id),
        "d": label(decision, Decision),
        "da": decided_at,
        "by": parse_id(decided_by),
    }


def _retraction_row(note_id, retracted_by, retracted_at, reason) -> dict:
    row = {
        "i": parse_id(note_id),
        "ra": retracted_at,
        "by": parse_id(retracted_by),
    }
    if reason is not None:
        row["re"] = str(reason)
    return row


def _retract_work(q: Query, row: dict, redact: bool) -> int:
    """Record the retraction; when redact, also replace the content and drop the embedding (one transaction).

    0 when the note is absent or already retracted. content_hash, mentions, links and derivations stay.
    """
    key = [{"i": row["i"]}]
    if q(queries.EXCLUDED_RETRACTED, key) or not q(queries.NOTE_EXISTS, key):
        return 0
    q(queries.insert_retraction_record("re" in row), [row])
    if redact:
        q(queries.RETRACT_CONTENT, [{"i": row["i"], "p": RETRACTED_CONTENT}])
        q(queries.DROP_EMBEDDING, key)
    return 1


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
        content_hash: str | None = None,
    ) -> bool:
        """Insert a note unless note_id exists; True when written.

        Notes are immutable afterwards, except retract() (content, embedding; STOR-07) and touch_last_used().
        content_hash is for JSONL restore only: a retracted note keeps the hash of its original text
        (D-19, R-2); everywhere else the default is sha256 of the stored text.
        """
        text = ensure_clean(content)
        ra = _utc(recorded_at if recorded_at is not None else self._clock())
        query, row = _note_stmt(
            self._project.embedding,
            note_id,
            kind,
            text,
            valid_from,
            origin,
            embedding,
            external_refs,
            ra,
            content_hash,
        )
        return self._write(lambda q: q(query, [row])) > 0

    def _stamp(self, recorded_at: dtm.datetime | None) -> UtcDatetime:
        return _utc(recorded_at if recorded_at is not None else self._clock())

    def add_concept(self, name: str) -> bool:
        """Insert a concept unless it exists; True when written. The name must be canonical (canon_concept)."""
        row = [{"n": _canonical_name(ensure_clean(name))}]

        def work(q):
            return 0 if q(queries.CONCEPT_EXISTS, row) else q(queries.PUT_CONCEPT, row)

        return self._write(work) > 0

    def add_mention(self, note_id: str, concept_name: str) -> bool:
        """Link a note to a concept, creating the concept; True when the mention was written.

        False for a replay and for a note that does not exist.
        """
        note_id = parse_id(note_id)
        name = _canonical_name(ensure_clean(concept_name))
        return self._write(lambda q: _mention_work(q, note_id, name)) > 0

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
        row = [_pair_stmt(a, b, origin, self._stamp(recorded_at))]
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
        evidence_role: EvidenceRole | None = None,
    ) -> bool:
        query, row = _derivation_stmt(
            note_id, source_kind, source_id, evidence_role, extraction_version, model_id
        )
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
        row = [_review_stmt(note_id, decision, decided_by, self._stamp(decided_at))]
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
        """Replaces last_used_at, the one routine change a note sees. False for a missing note."""
        row = [{"i": parse_id(note_id), "t": _utc(at)}]
        return self._write(lambda q: q(queries.TOUCH_LAST_USED, row)) > 0

    def touch_last_used_many(self, items: Mapping[str, dtm.datetime]) -> int:
        """touch_last_used for many notes in one transaction; the number of notes updated (EVAL-09).

        An absent note updates nothing. An empty mapping sends nothing: no zero-row given list (QEX23).
        """
        rows = [{"i": parse_id(nid), "t": _utc(at)} for nid, at in items.items()]
        if not rows:
            return 0
        chunks = [rows[i : i + _TOUCH_CHUNK] for i in range(0, len(rows), _TOUCH_CHUNK)]
        return self._write(
            lambda q: sum(q(queries.TOUCH_LAST_USED, chunk) for chunk in chunks)
        )

    def retract(
        self,
        note_id: str,
        *,
        retracted_by: str,
        reason: str | None = None,
        redact: bool = True,
        retracted_at: dtm.datetime | None = None,
    ) -> bool:
        """Retract a note in one transaction (STOR-07, D-19); False when absent or already retracted.

        redact=True (users): content becomes RETRACTED_CONTENT and the embedding is removed.
        redact=False (MEMORY.md removals, R-4): the record only; the note leaves recall through
        is_recallable but keeps content and vector. content_hash, mentions, links and derivations stay.
        """
        text = None if reason is None else ensure_clean(reason)
        row = _retraction_row(note_id, retracted_by, self._stamp(retracted_at), text)
        return self._write(lambda q: _retract_work(q, row, redact)) > 0

    def mark_batch(
        self,
        batch_key: str,
        session_id: str,
        *,
        state: ExtractionState,
        attempts: int,
        version: str,
        recorded_at: dtm.datetime | None = None,
    ) -> bool:
        """Record pending or failed with an attempt count; False for a batch that is already done (R-1, D-10).

        done is written only by commit(), inside the transaction that writes the notes.
        """
        if label(state, ExtractionState) == ExtractionState.DONE:
            raise ValueError("done is written only by commit()")
        key, sid = parse_id(batch_key), parse_id(session_id)
        row = {"b": key, "st": state.value, "at": _attempts(attempts)}
        insert = {
            **row,
            "s": sid,
            "ev": parse_id(version),
            "ra": self._stamp(recorded_at),
        }

        def work(q):
            if q(queries.BATCH_DONE, [{"b": key}]):
                return 0
            q(queries.INSERT_SESSION, [{"s": sid, "ra": insert["ra"]}])
            if q(queries.BATCH_EXISTS, [{"b": key}]):
                q(queries.SET_BATCH_STATE, [row])
            else:
                q(queries.INSERT_BATCH, [insert])
            return 1

        return self._write(work) > 0

    def commit(self, plan: CommitPlan) -> bool:
        """Write a whole extraction plan in ONE transaction with its batch marker (R-1, D-12, EXTR-02).

        With plan.batch the batch is marked done inside the same transaction; a batch that is already
        done writes nothing and returns False, so a replay is a no-op. Without a batch the result is
        True when any part was new. Everything is validated before the transaction opens.
        """
        ra = _utc(plan.at)
        cfg = self._project.embedding
        notes, mentions = [], []
        for n in plan.notes:
            text = ensure_clean(n.content)
            notes.append(
                _note_stmt(
                    cfg,
                    n.note_id,
                    n.kind,
                    text,
                    n.valid_from,
                    n.origin,
                    n.embedding,
                    (),
                    ra,
                )
            )
            mentions += [
                (parse_id(n.note_id), _canonical_name(ensure_clean(c)))
                for c in n.concepts
            ]
        links = [
            (
                queries.insert_link(k.kind),
                _pair_stmt(k.source, k.target, plan.origin, ra),
            )
            for k in plan.links
        ]
        links += [
            (
                queries.INSERT_SUPERSESSION,
                _pair_stmt(s.newer, s.older, plan.origin, ra),
            )
            for s in plan.supersessions
        ]
        derivations = [
            _derivation_stmt(
                d.note_id,
                SourceKind.SESSION,
                d.session_id,
                d.evidence_role,
                d.extraction_version,
                d.model_id,
            )
            for d in plan.derivations
        ]
        sessions = {parse_id(d.session_id) for d in plan.derivations}
        reviews = [
            _review_stmt(r.note_id, r.decision, r.decided_by, ra) for r in plan.reviews
        ]
        retractions = [
            (
                _retraction_row(
                    r.note_id,
                    r.retracted_by,
                    ra,
                    None if r.reason is None else ensure_clean(r.reason),
                ),
                r.redact,
            )
            for r in plan.retractions
        ]
        batch = plan.batch
        if batch is not None:
            batch_key, batch_sid = parse_id(batch.batch_key), parse_id(batch.session_id)
            sessions.add(batch_sid)
            keys = sorted({parse_id(k) for k in batch.message_keys})
            mark = {
                "b": batch_key,
                "st": ExtractionState.DONE.value,
                "at": _attempts(batch.attempts),
            }
            insert = {**mark, "s": batch_sid, "ev": parse_id(batch.version), "ra": ra}

        def work(q):
            if batch is not None and q(queries.BATCH_DONE, [{"b": batch_key}]):
                return 0
            written = 0
            if sessions:
                q(
                    queries.INSERT_SESSION,
                    [{"s": s, "ra": ra} for s in sorted(sessions)],
                )
            for query, row in notes:
                written += q(query, [row])
            for note_id, name in mentions:
                written += _mention_work(q, note_id, name)
            for query, row in links:
                written += q(query, [row])
            for query, row in derivations:
                written += q(query, [row])
            for row in reviews:
                written += q(queries.INSERT_REVIEW, [row])
            for row, redact in retractions:
                written += _retract_work(q, row, redact)
            if batch is None:
                return written
            if q(queries.BATCH_EXISTS, [{"b": batch_key}]):
                q(queries.SET_BATCH_STATE, [mark])
            else:
                q(queries.INSERT_BATCH, [insert])
            if keys:
                q(queries.ADD_BATCH_KEY, [{"b": batch_key, "k": k} for k in keys])
            return written + 1

        return self._write(work) > 0
