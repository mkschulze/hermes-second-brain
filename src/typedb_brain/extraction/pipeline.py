"""Extraction orchestration: a spooled job, an LLM, an embedder and a read port become one CommitPlan.

Pure steps over ports (no driver, no network, no Hermes), like core.recall. Every model problem is a
Retry, a host refusal is Disabled, and nothing here writes: the caller hands the plan to the single
writer (D-10, D-12, R-5).
"""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from typing import Protocol

from ..core.canon import actor_id, canon_concept
from ..core.extraction_model import (
    BatchMark,
    CommitPlan,
    GraphPort,
    Neighbour,
    PlannedDerivation,
    PlannedLink,
    PlannedNote,
    PlannedRetraction,
    PlannedSupersession,
)
from ..core.identifiers import EvidenceRole, LinkKind, NoteKind, Origin, parse_id
from ..core.ports import Embedder
from ..core.reconcile import (
    RECONCILE_INSTRUCTIONS,
    RECONCILE_SCHEMA,
    ReconcileConfig,
    ReconcileItem,
    ShownNeighbour,
    band,
    category_ids,
    gate_supersede,
    note_id_for,
    parse_reconcile,
    render_reconcile_input,
    token_guard,
)
from ..core.secrets import REDACTED, CleanText, FilterRefused, SecretFilter
from .schema import (
    EXTRACT_INSTRUCTIONS,
    EXTRACT_SCHEMA,
    EXTRACTION_VERSION,
    Draft,
    InvalidOutput,
    check_schema,
    render_transcript,
    validate_extraction,
)
from .spool import Job
from .window import worth_extracting

EXTRACT_SCHEMA_NAME = "typedb_brain_extract_v1"
RECONCILE_SCHEMA_NAME = "typedb_brain_reconcile_v1"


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


@dataclass(frozen=True)
class _Cand:
    draft: Draft
    text: CleanText
    note_id: str
    vector: tuple[float, ...]
    near: list[Neighbour]


def _item(c: _Cand, job: Job, *, reverse: bool = False) -> ReconcileItem:
    near = c.near[::-1] if reverse else c.near
    return ReconcileItem(
        c.text,
        c.draft.category.value,
        tuple(
            ShownNeighbour(n.content, n.kind, n.status, n.valid_from.date().isoformat())
            for n in near
        ),
    )


def _reconcile(
    llm: ExtractionLlm, items: list[ReconcileItem]
) -> dict | Retry | Disabled:
    """One reconcile call; the validated reply object or the outcome to return (D-01, D-10)."""
    try:
        reply = llm.complete(
            instructions=RECONCILE_INSTRUCTIONS,
            text=render_reconcile_input(items),
            schema=RECONCILE_SCHEMA,
            schema_name=RECONCILE_SCHEMA_NAME,
        )
    except PermissionError:
        return Disabled("host_refused")
    except Exception:  # noqa: BLE001 - an adapter failure is a retry, never a crash
        return Retry("llm")
    if reply is None:
        return Retry("llm")
    if not check_schema(reply[0], RECONCILE_SCHEMA):
        return Retry("invalid")
    return reply[0]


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
    # Exact tier (D-13, R-2): the text in any category, live, rejected or retracted, is never re-added.
    known = graph.existing_ids(
        [i for _, text, _ in kept for i in category_ids(job.project, text).values()]
    )
    fresh = [
        k
        for k in kept
        if k[2] not in known
        and not known & set(category_ids(job.project, k[1]).values())
    ]
    if not fresh:
        return empty
    try:
        vectors = embedder.embed_documents([text for _, text, _ in fresh])
    except Exception:  # noqa: BLE001 - the model raised: the extraction call is spent, so this counts as an attempt
        return Retry("embed_failed")

    cands: list[_Cand] = []
    seen: set[str] = set()
    for (draft, text, note_id), vector in zip(fresh, vectors, strict=True):
        if note_id not in seen:
            seen.add(note_id)
            near = graph.neighbours(vector, limit=cfg.neighbours, floor=cfg.t_rel)
            cands.append(_Cand(draft, text, note_id, tuple(vector), near))

    notes: dict[str, _Cand] = {}
    derivations: list[PlannedDerivation] = []
    links: list[PlannedLink] = []
    supersessions: list[PlannedSupersession] = []
    model = _model_id(model_id)

    def derive(note_id: str, draft: Draft) -> None:
        derivations.append(
            PlannedDerivation(
                note_id,
                job.session_id,
                EvidenceRole(draft.evidence_role),
                EXTRACTION_VERSION,
                model,
            )
        )

    def restated(c: _Cand, target: Neighbour) -> None:
        """A duplicate adds no note; only a user's own words add evidence, only to a live note (echo loop)."""
        if target.status == "live" and c.draft.evidence_role == "user":
            derive(target.note_id, c.draft)

    middle: list[_Cand] = []
    for c in cands:
        best = c.near[0] if c.near else None
        verdict = "add" if best is None else band(best.score, c.text, best.content, cfg)
        if verdict == "duplicate":
            restated(c, best)
        elif verdict == "reconcile":
            middle.append(c)
        else:
            notes[c.note_id] = c

    if middle:
        items = [_item(c, job) for c in middle]
        first = _reconcile(llm, items)
        if not isinstance(first, dict):
            return first
        decisions = parse_reconcile(first, [len(c.near) for c in middle])
        confirmed = set()
        if cfg.second_opinion:
            asked = [i for i, d in decisions.items() if d.decision == "supersedes"]
            if asked:
                reversed_items = [_item(middle[i], job, reverse=True) for i in asked]
                second = _reconcile(llm, reversed_items)
                if isinstance(second, Disabled):
                    return second
                if isinstance(second, dict):
                    again = parse_reconcile(
                        second, [len(r.neighbours) for r in reversed_items]
                    )
                    for n, i in enumerate(asked):
                        d, rev = again[n], middle[i].near[::-1]
                        if (
                            d.decision == "supersedes"
                            and rev[d.target - 1].note_id
                            == middle[i].near[decisions[i].target - 1].note_id
                        ):
                            confirmed.add(i)
        user_turns = [t.text for t in turns if t.role == "user"]
        applied = 0
        for i, c in enumerate(middle):
            d = decisions[i]
            if d.decision == "add":
                notes[c.note_id] = c
                continue
            target = c.near[d.target - 1]
            kind = d.decision
            if kind == "duplicate":
                # D-14 gates only supersede; a model "duplicate" must still agree on numbers, dates
                # and negations, or it is only related (a near-miss would silently drop a fact)
                if token_guard(c.text, target.content):
                    restated(c, target)
                    continue
                kind = "related"
            elif kind == "supersedes":
                kind = gate_supersede(
                    draft_category=c.draft.category.value,
                    target_category=target.kind,
                    draft_valid_from=_valid_from(c.draft, job),
                    target_valid_from=target.valid_from,
                    evidence_quote=d.evidence_quote,
                    user_turns=user_turns,
                    applied=applied,
                    cfg=cfg,
                    second_opinion=i in confirmed,
                )
                if kind == "supersedes":
                    applied += 1
                    supersessions.append(PlannedSupersession(c.note_id, target.note_id))
            notes[c.note_id] = c
            if kind != "supersedes":
                links.append(PlannedLink(LinkKind(kind), c.note_id, target.note_id))

    for c in notes.values():
        derive(c.note_id, c.draft)
    for link in draft_links:
        src, dst = position.get(link.source), position.get(link.target)
        if src is None or dst is None:
            continue
        item = PlannedLink(LinkKind(link.kind), kept[src][2], kept[dst][2])
        if (
            item.source in notes
            and item.target in notes
            and item.source != item.target
            and item not in links
        ):
            links.append(item)
    planned = tuple(
        PlannedNote(
            c.note_id,
            c.draft.category,
            c.text,
            _valid_from(c.draft, job),
            Origin.EXTRACTION,
            c.vector,
            _concepts(secret_filter, c.draft.concepts),
        )
        for c in notes.values()
    )
    plan = CommitPlan(
        Origin.EXTRACTION,
        now,
        batch,
        planned,
        tuple(links),
        tuple(supersessions),
        tuple(derivations),
    )
    return Ok(plan, len(planned))


def run_mirror(
    job: Job,
    *,
    embedder: Embedder | None,
    graph: GraphPort,
    secret_filter: SecretFilter,
    cfg: ReconcileConfig,
    now: datetime | None = None,
) -> Ok | Retry:
    """Map one MEMORY.md write onto the graph (D-17, R-4). No LLM, no batch marker.

    add: a live project_fact (origin memory_write) unless the text or a duplicate already exists.
    replace: a new note superseding the note the mirror created for previous_content, else an add.
    remove: a soft retraction (redact=False) of a note the mirror itself created; nothing otherwise.
    """
    now = now or datetime.now(UTC)
    op = job.mirror
    empty = Ok(CommitPlan(Origin.MEMORY_WRITE, now), 0)
    if op is None:
        return empty
    text = _clean(secret_filter, op.content)
    previous = (
        None
        if op.previous_content is None
        else _clean(secret_filter, op.previous_content)
    )
    kind = NoteKind.PROJECT_FACT

    def mirrored(note_text: CleanText | None) -> str | None:
        """Id of the note the mirror itself created for this text, else None (T-05-26)."""
        if note_text is None:
            return None
        nid = note_id_for(job.project, kind, note_text)
        return (
            nid if graph.origins([nid]).get(nid) == Origin.MEMORY_WRITE.value else None
        )

    if op.action == "remove":
        old = mirrored(previous)
        if old is None:
            return empty
        retraction = PlannedRetraction(
            old,
            actor_id("mirror", job.session_id),
            secret_filter.clean("memory.md remove"),
            redact=False,
        )
        return Ok(CommitPlan(Origin.MEMORY_WRITE, now, retractions=(retraction,)), 0)
    if op.action not in ("add", "replace") or text is None:
        return empty

    new_id = note_id_for(job.project, kind, text)
    old = mirrored(previous) if op.action == "replace" and previous != text else None
    exists = bool(graph.existing_ids(list(category_ids(job.project, text).values())))
    supersession = (PlannedSupersession(new_id, old),) if old is not None else ()
    if exists:  # exact tier: never re-add (R-2); a replace still retires the old note
        return Ok(CommitPlan(Origin.MEMORY_WRITE, now, supersessions=supersession), 0)
    if embedder is None or not embedder.ready:
        return Retry("embedder")
    try:
        (vector,) = embedder.embed_documents([text])
    except Exception:  # noqa: BLE001 - model not loaded or failed: retry on a later session
        return Retry("embedder")
    if old is None:
        near = graph.neighbours(vector, limit=1, floor=cfg.t_dup)
        if near and band(near[0].score, text, near[0].content, cfg) == "duplicate":
            return empty
    note = PlannedNote(
        new_id, kind, text, job.captured_at, Origin.MEMORY_WRITE, tuple(vector)
    )
    derivation = PlannedDerivation(new_id, job.session_id, EvidenceRole.ASSISTANT)
    plan = CommitPlan(
        Origin.MEMORY_WRITE,
        now,
        notes=(note,),
        supersessions=supersession,
        derivations=(derivation,),
    )
    return Ok(plan, 1)
