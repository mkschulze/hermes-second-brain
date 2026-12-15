"""Extraction orchestration: a spooled job, an LLM, an embedder and a read port become one CommitPlan.

Pure steps over ports (no driver, no network, no Hermes), like core.recall. Every model problem is a
Retry, a host refusal is Disabled, and nothing here writes: the caller hands the plan to the single
writer (D-10, D-12, R-5).
"""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from typing import Protocol

from ..core.canon import canon_concept
from ..core.extraction_model import (
    BatchMark,
    CommitPlan,
    GraphPort,
    PlannedDerivation,
    PlannedLink,
    PlannedNote,
)
from ..core.identifiers import EvidenceRole, LinkKind, Origin, parse_id
from ..core.ports import Embedder
from ..core.reconcile import ReconcileConfig, note_id_for
from ..core.secrets import REDACTED, CleanText, FilterRefused, SecretFilter
from .schema import (
    EXTRACT_INSTRUCTIONS,
    EXTRACT_SCHEMA,
    EXTRACTION_VERSION,
    Draft,
    InvalidOutput,
    render_transcript,
    validate_extraction,
)
from .spool import Job
from .window import worth_extracting

EXTRACT_SCHEMA_NAME = "typedb_brain_extract_v1"


class ExtractionLlm(Protocol):
    """None means retry later; PermissionError means the host refused the task (extraction off)."""

    def complete(
        self, *, instructions: str, text: str, schema: dict, schema_name: str
    ) -> tuple[dict, str] | None: ...


@dataclass(frozen=True)
class Ok:
    plan: CommitPlan
    added: int


@dataclass(frozen=True)
class Retry:
    reason: str


@dataclass(frozen=True)
class Disabled:
    reason: str


def _clean(secret_filter: SecretFilter, text: str) -> CleanText | None:
    """None when the text cannot be vouched for or held a secret: such a draft is dropped, not masked."""
    try:
        cleaned = secret_filter.clean(text)
    except FilterRefused:
        return None
    return None if REDACTED in cleaned else cleaned


def _concepts(secret_filter: SecretFilter, names: tuple[str, ...]) -> tuple[str, ...]:
    """canon_concept before the filter (D-15); a name the filter touched, or that is not canonical
    afterwards, is dropped so Repository's canonical-name assertion can never fail a commit."""
    out: dict[str, None] = {}
    for name in names:
        try:
            cleaned = _clean(secret_filter, canon_concept(name))
            if cleaned is not None and canon_concept(cleaned) == cleaned:
                out[str(cleaned)] = None
        except ValueError:
            continue
    return tuple(out)


def _valid_from(draft: Draft, job: Job) -> datetime:
    if draft.valid_from is None:
        return job.captured_at
    d: date = draft.valid_from
    return datetime.combine(d, time.min, tzinfo=UTC)


def _model_id(model_id: str) -> str | None:
    try:
        return parse_id(model_id)
    except (TypeError, ValueError):
        return None


def run_job(
    job: Job,
    *,
    llm: ExtractionLlm,
    embedder: Embedder | None,
    graph: GraphPort,
    secret_filter: SecretFilter,
    cfg: ReconcileConfig,
    attempts: int = 0,
    now: datetime | None = None,
) -> Ok | Retry | Disabled:
    now = now or datetime.now(UTC)
    covered = graph.covered_keys(job.session_id)
    turns = [
        replace(t, index=i)
        for i, t in enumerate(t for t in job.turns if t.key not in covered)
    ]
    batch = BatchMark(
        job.job_id,
        job.session_id,
        EXTRACTION_VERSION,
        tuple(t.key for t in job.turns),
        attempts,
    )
    empty = Ok(CommitPlan(Origin.EXTRACTION, now, batch), 0)
    if not worth_extracting(turns):
        return empty
    if embedder is None or not embedder.ready:
        return Retry("embedder")
    try:
        reply = llm.complete(
            instructions=EXTRACT_INSTRUCTIONS,
            text=render_transcript(turns),
            schema=EXTRACT_SCHEMA,
            schema_name=EXTRACT_SCHEMA_NAME,
        )
    except PermissionError:
        return Disabled("host_refused")
    except Exception:  # noqa: BLE001 - an adapter failure is a retry, never a crash (D-10)
        return Retry("llm")
    if reply is None:
        return Retry("llm")
    obj, model_id = reply
    try:
        drafts, draft_links = validate_extraction(obj, turns)
    except InvalidOutput:
        return Retry("invalid")

    kept: list[tuple[Draft, CleanText, str]] = []  # (draft, cleaned text, note id)
    position: dict[int, int] = {}  # index in drafts -> index in kept
    for i, draft in enumerate(drafts):
        text = _clean(secret_filter, draft.text)
        if text is None:
            continue
        position[i] = len(kept)
        kept.append((draft, text, note_id_for(job.project, draft.category, text)))
    if not kept:
        return empty
    try:
        vectors = embedder.embed_documents([text for _, text, _ in kept])
    except Exception:  # noqa: BLE001 - model not loaded or failed: retry on a later session
        return Retry("embedder")

    notes, derivations = {}, []
    for (draft, text, note_id), vector in zip(kept, vectors, strict=True):
        if note_id in notes:
            continue
        notes[note_id] = PlannedNote(
            note_id,
            draft.category,
            text,
            _valid_from(draft, job),
            Origin.EXTRACTION,
            tuple(vector),
            _concepts(secret_filter, draft.concepts),
        )
        derivations.append(
            PlannedDerivation(
                note_id,
                job.session_id,
                EvidenceRole(draft.evidence_role),
                EXTRACTION_VERSION,
                _model_id(model_id),
            )
        )
    links = []
    for link in draft_links:
        src, dst = position.get(link.source), position.get(link.target)
        if src is None or dst is None:
            continue
        item = PlannedLink(LinkKind(link.kind), kept[src][2], kept[dst][2])
        if item.source != item.target and item not in links:
            links.append(item)
    plan = CommitPlan(
        Origin.EXTRACTION,
        now,
        batch,
        tuple(notes.values()),
        tuple(links),
        (),
        tuple(derivations),
    )
    return Ok(plan, len(notes))
