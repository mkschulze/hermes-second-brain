"""The read side of recall: one READ transaction per snapshot, no write, no commit (D-15).

Implements core.ports.NoteReader / NoteSnapshot. Every TypeQL text comes from queries.py and every
value is bound through given rows. A driver error becomes ReadFailed carrying the [CODE] only (D-13).
"""

import contextlib
import logging
import math
from collections.abc import Iterator, Sequence

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.boundary import bindable_key
from ...core.ports import NoteDetails
from . import queries
from .connection import OpenProject
from .errors import ReadFailed, error_code
from .values import parse_server_datetime

log = logging.getLogger(__name__)


def _value(row, column: str):
    """Python value of a column that is either an attribute or a bound given variable; None when absent."""
    concept = row.get(column)
    if concept is None:
        return None
    return (
        concept.as_attribute().get_value()
        if concept.is_attribute()
        else concept.try_get_value()
    )


def _datetime(row, column: str):
    value = _value(row, column)
    return None if value is None else parse_server_datetime(value.isoformat())


class _Snapshot:
    def __init__(self, tx, project: OpenProject) -> None:
        self._tx = tx
        self._project = project

    def _rows(self, query: str, given: list[dict]) -> list:
        return list(self._tx.query(query, given_rows=given).resolve().as_concept_rows())

    def _vector_rows(
        self, query: str, vector: Sequence[float], floor: float
    ) -> list[tuple[str, float]]:
        dim = self._project.embedding.dim
        if len(vector) != dim:
            raise ValueError(f"query vector must have {dim} elements")
        vec = [float(x) for x in vector]
        if not all(math.isfinite(x) for x in vec) or not any(vec):
            raise ValueError("query vector must be finite and not all zero")
        best: dict[str, float] = {}
        for row in self._rows(query, [{"q": vec}]):
            score = _value(row, "s")
            if score is not None and score >= floor:
                note_id = _value(row, "i")
                best[note_id] = max(score, best.get(note_id, score))
        return sorted(best.items(), key=lambda r: (-r[1], r[0]))

    def vector_candidates(
        self, vector: Sequence[float], floor: float, limit: int
    ) -> list[tuple[str, float]]:
        query = queries.vector_candidates(self._project.embedding, floor, limit)
        return self._vector_rows(query, vector, floor)

    def vector_unfiltered(
        self, vector: Sequence[float], floor: float, limit: int
    ) -> list[tuple[str, float]]:
        query = queries.vector_unfiltered(self._project.embedding, floor, limit)
        return self._vector_rows(query, vector, floor)

    def details(self, note_ids: Sequence[str]) -> dict[str, NoteDetails]:
        ids = sorted({bindable_key(i) for i in note_ids})
        if not ids:
            return {}
        given = [{"i": i} for i in ids]
        links = dict.fromkeys(ids, 0)
        for row in self._rows(queries.LINK_COUNTS, given):
            links[_value(row, "i")] += 1
        out: dict[str, NoteDetails] = {}
        for row in self._rows(queries.NOTE_DETAILS, given):
            note_id = _value(row, "i")
            out[note_id] = NoteDetails(
                note_id=note_id,
                kind=row.get("t").get_label(),
                content=_value(row, "c"),
                valid_from=_datetime(row, "vf"),
                last_used_at=_datetime(row, "lu"),
                link_count=links[note_id],
            )
        return out

    # Concept leg, expansion and exclusion reasons arrive in plan 03-08; the engine treats
    # an empty answer as "no candidates from this leg".
    def concepts_in(self, text: str) -> list[str]:
        return []

    def mention_counts(self, names: Sequence[str]) -> dict[str, int]:
        return {}

    def concept_notes(self, names: Sequence[str]) -> dict[str, list[str]]:
        return {}

    def note_concepts(self, note_ids: Sequence[str]) -> dict[str, list[str]]:
        return {}

    def neighbours(self, note_ids: Sequence[str]) -> dict[str, list[str]]:
        return {}

    def exclusion_reasons(
        self, note_ids: Sequence[str]
    ) -> dict[str, tuple[str, str | None]]:
        return {}


class RecallReader:
    def __init__(self, driver, project: OpenProject) -> None:
        if not isinstance(project, OpenProject):
            raise TypeError("project must come from open_project()")
        self._driver = driver
        self._project = project
        self.db_name = project.db_name

    @contextlib.contextmanager
    def snapshot(self) -> Iterator[_Snapshot]:
        """One READ transaction; it is closed, never committed."""
        try:
            with self._driver.transaction(self.db_name, TransactionType.READ) as tx:
                yield _Snapshot(tx, self._project)
        except TypeDBDriverException as e:
            code = error_code(e)
            log.warning("read failed code=%s", code)
            raise ReadFailed(code) from None
