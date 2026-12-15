"""The read side of recall: one READ transaction per snapshot, no write, no commit (D-15).

Implements core.ports.NoteReader / NoteSnapshot. Every TypeQL text comes from queries.py and every
value is bound through given rows. A driver error becomes ReadFailed carrying the [CODE] only (D-13).
"""

import contextlib
import logging
import math
from collections.abc import Iterator, Sequence

from typedb.driver import TransactionType, TypeDBDriverException

from ...core.boundary import bindable_key, bindable_text
from ...core.ports import NoteDetails, NoteRecord, NoteSummary
from . import queries
from .connection import OpenProject
from .errors import ReadFailed, error_code
from .values import parse_server_datetime

log = logging.getLogger(__name__)

# kinds that recall only after an accepted review (mirrors is_approved)
NEEDS_REVIEW = frozenset({"user_preference", "architectural_rule"})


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

    def _rows(self, query: str, given: list[dict] | None = None) -> list:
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
        roles = self._by_id(queries.NOTE_EVIDENCE, ids, "i", "er")
        for row in self._rows(queries.NOTE_DETAILS, given):
            note_id = _value(row, "i")
            out[note_id] = NoteDetails(
                note_id=note_id,
                kind=row.get("t").get_label(),
                content=_value(row, "c"),
                valid_from=_datetime(row, "vf"),
                last_used_at=_datetime(row, "lu"),
                link_count=links[note_id],
                evidence_roles=frozenset(roles.get(note_id, ())),
            )
        return out

    def _by_id(self, query: str, ids: Sequence[str], key: str, column: str):
        """Rows of a one-id query as {id: sorted distinct values of column}; no query for no ids."""
        wanted = sorted({bindable_key(i) for i in ids})
        out: dict[str, set] = {}
        if wanted:
            for row in self._rows(query, [{"i": i} for i in wanted]):
                out.setdefault(_value(row, key), set()).add(_value(row, column))
        return out

    def present(self, note_ids: Sequence[str]) -> set[str]:
        """Which ids exist; retracted and rejected notes count (R-2)."""
        return set(self._by_id(queries.NOTE_IDS_PRESENT, note_ids, "i", "i"))

    def origins(self, note_ids: Sequence[str]) -> dict[str, str]:
        found = self._by_id(queries.NOTE_ORIGINS, note_ids, "i", "o")
        return {k: min(v) for k, v in found.items()}

    def batch_state(self, batch_key: str) -> tuple[str, int] | None:
        rows = self._rows(queries.BATCH_STATE_OF, [{"b": bindable_key(batch_key)}])
        return (_value(rows[0], "st"), _value(rows[0], "at")) if rows else None

    def covered_keys(self, session_id: str) -> frozenset[str]:
        rows = self._rows(queries.SESSION_COVERAGE, [{"s": bindable_key(session_id)}])
        return frozenset(_value(r, "k") for r in rows)

    def all_notes(self) -> list[tuple[str, str]]:
        """(id, kind) of every note, retracted and rejected included."""
        rows = self._rows(queries.ALL_NOTES)
        return sorted((_value(r, "i"), r.get("t").get_label()) for r in rows)

    def batch_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self._rows(queries.BATCH_STATES):
            state = _value(row, "st")
            counts[state] = counts.get(state, 0) + 1
        return counts

    def summaries(self, note_ids: Sequence[str]) -> list[NoteSummary]:
        """One summary per existing note id, by id; status is the exclusion reason or "live"."""
        ids = sorted({bindable_key(i) for i in note_ids})
        details, reasons = self.details(ids), self.exclusion_reasons(ids)
        return [
            NoteSummary(
                i,
                details[i].kind,
                reasons[i][0] if i in reasons else "live",
                details[i].valid_from,
                details[i].content,
            )
            for i in ids
            if i in details
        ]

    def record(self, note_id: str) -> NoteRecord | None:
        nid = bindable_key(note_id)
        found = self.summaries([nid])
        if not found:
            return None
        given = [{"i": nid}]
        meta = self._rows(queries.NOTE_RECORD, given)[0]
        review = self._rows(queries.REVIEW_OF, given)
        retraction = self._rows(queries.RETRACTION_OF, given)
        links = {
            (r.get("lt").get_label(), _value(r, "j"))
            for r in self._rows(queries.NOTE_LINKS, given)
            if r.get("lt").get_label() != "supersession" and _value(r, "j") != nid
        }
        derivations = {
            (_value(r, "sid"), _value(r, "er"), _value(r, "ev"))
            for r in self._rows(queries.DERIVATIONS_OF, given)
        }
        return NoteRecord(
            summary=found[0],
            origin=_value(meta, "o"),
            recorded_at=_datetime(meta, "ra"),
            content_hash=_value(meta, "h"),
            review=(
                (
                    _value(review[0], "d"),
                    _value(review[0], "by"),
                    _datetime(review[0], "da"),
                )
                if review
                else None
            ),
            retraction=(
                (
                    _value(retraction[0], "by"),
                    _datetime(retraction[0], "at"),
                    _value(retraction[0], "re"),
                )
                if retraction
                else None
            ),
            supersedes=tuple(
                sorted(
                    {_value(r, "j") for r in self._rows(queries.SUPERSEDES_OF, given)}
                )
            ),
            superseded_by=tuple(
                sorted(
                    {
                        _value(r, "j")
                        for r in self._rows(queries.SUPERSEDED_BY_OF, given)
                    }
                )
            ),
            links=tuple(sorted(links)),
            derivations=tuple(sorted(derivations, key=lambda d: tuple(map(str, d)))),
        )

    def concepts_in(self, text: str) -> list[str]:
        rows = self._rows(queries.CONCEPTS_IN_TEXT, [{"q": bindable_text(text)}])
        return sorted({_value(r, "cn") for r in rows})

    def mention_counts(self, names: Sequence[str]) -> dict[str, int]:
        wanted = sorted({bindable_key(n) for n in names})
        counts = dict.fromkeys(wanted, 0)
        if wanted:
            for row in self._rows(
                queries.CONCEPT_MENTION_COUNTS, [{"cn": n} for n in wanted]
            ):
                counts[_value(row, "cn")] += 1
        return counts

    def concept_notes(self, names: Sequence[str]) -> dict[str, list[str]]:
        wanted = sorted({bindable_key(n) for n in names})
        out: dict[str, set[str]] = {}
        if wanted:
            for row in self._rows(queries.CONCEPT_NOTES, [{"cn": n} for n in wanted]):
                out.setdefault(_value(row, "cn"), set()).add(_value(row, "i"))
        return {k: sorted(v) for k, v in out.items()}

    def note_concepts(self, note_ids: Sequence[str]) -> dict[str, list[str]]:
        found = self._by_id(queries.NOTE_CONCEPTS, note_ids, "i", "cn")
        return {k: sorted(v) for k, v in found.items()}

    def neighbours(self, note_ids: Sequence[str]) -> dict[str, list[str]]:
        wanted = sorted({bindable_key(i) for i in note_ids})
        out: dict[str, set[str]] = {}
        if wanted:
            for row in self._rows(queries.NEIGHBOURS, [{"i": i} for i in wanted]):
                seed, other = _value(row, "i"), _value(row, "j")
                if other != seed and row.get("lt").get_label() != "supersession":
                    out.setdefault(seed, set()).add(other)
        return {k: sorted(v) for k, v in out.items()}

    def exclusion_reasons(
        self, note_ids: Sequence[str]
    ) -> dict[str, tuple[str, str | None]]:
        """Trace only (D-17). Precedence: retracted, rejected, superseded (by the smallest newer id), candidate."""
        ids = sorted({bindable_key(i) for i in note_ids})
        if not ids:
            return {}
        retracted = self._by_id(queries.EXCLUDED_RETRACTED, ids, "i", "i")
        decisions = self._by_id(queries.EXCLUDED_REVIEW, ids, "i", "d")
        newer = self._by_id(queries.EXCLUDED_SUPERSEDED_BY, ids, "i", "by")
        kinds = self.details(ids)
        out: dict[str, tuple[str, str | None]] = {}
        for i in ids:
            if i in retracted:
                out[i] = ("retracted", None)
            elif "rejected" in decisions.get(i, ()):
                out[i] = ("rejected", None)
            elif i in newer:
                out[i] = ("superseded", min(newer[i]))
            elif (
                i in kinds
                and kinds[i].kind in NEEDS_REVIEW
                and "accepted" not in decisions.get(i, ())
            ):
                out[i] = ("candidate", None)
        return out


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
