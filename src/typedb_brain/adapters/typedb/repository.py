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
from collections.abc import Callable, Sequence
from typing import Any

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.identifiers import NoteKind, Origin, label, parse_external_ref, parse_id
from ...core.secrets import ensure_clean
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
