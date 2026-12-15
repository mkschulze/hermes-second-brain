"""The recall engine: candidate legs, seed gate, RRF fusion, ranking factors, budget (RECL-02/04/05).

Pure Python over two ports (core/ports.py). No module or class state (D-14): the reader and embedder
belong to the instance, the caller passes already_injected. The recall path never writes (D-15).
"""

import dataclasses
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType

from .boundary import threshold_literal
from .budget import content_key, fill
from .ports import Embedder, NoteDetails, NoteReader, NoteSnapshot
from .rank import clamp, links_factor, rank_key, recency_factor, rrf, staleness_factor
from .secrets import CleanText, ensure_clean
from .trace import CandidateTrace, RecallTrace

# Calibrated on the dev set on 2026-12-15 by the D-11 rule; keyed by embedder model id: (floor, floor_low).
CALIBRATED_FLOORS = MappingProxyType({"google/embeddinggemma-300m": (0.42, 0.42)})


# Mirrors adapters.typedb.queries.MAX_VECTOR_LIMIT (core cannot import adapters; a unit test pins them equal).
VECTOR_LIMIT_CAP = 1000


@dataclass(frozen=True)
class RecallConfig:
    floor: float = 0.42
    floor_low: float = 0.35
    vector_limit: int = 100
    rrf_k: int = 60
    w_vector: float = 1.0
    w_concept: float = 1.0
    hop_decay: float = 0.6
    max_seeds: int = 8
    hub_cap: int = 20
    budget_chars: int = 3000
    max_notes: int = 8
    note_overhead: int = 80
    factor_min: float = 0.5
    factor_max: float = 1.2
    half_life_project_fact_days: float = 180.0
    half_life_learned_workflow_days: float = 365.0
    stale_after_days: float = 90.0
    stale_factor: float = 0.9
    query_max_chars: int = 2000
    concept: bool = True
    expansion: bool = True

    def __post_init__(self) -> None:
        for name in (
            "floor",
            "floor_low",
            "half_life_project_fact_days",
            "half_life_learned_workflow_days",
            "stale_after_days",
            "stale_factor",
            "w_vector",
            "w_concept",
        ):
            v = getattr(self, name)  # real numbers only: a str would pass float() later
            if type(v) not in (int, float) or not math.isfinite(v):
                raise ValueError(f"{name} must be a finite number")
        for name in (
            "half_life_project_fact_days",
            "half_life_learned_workflow_days",
            "stale_after_days",
            "stale_factor",
        ):
            if getattr(self, name) <= 0:  # a zero half-life divides by zero in rank
                raise ValueError(f"{name} must be > 0")
        threshold_literal(self.floor)
        threshold_literal(self.floor_low)
        if self.floor_low > self.floor:
            raise ValueError("floor_low must not exceed floor")
        for name in (
            "vector_limit",
            "rrf_k",
            "max_seeds",
            "budget_chars",
            "max_notes",
            "query_max_chars",
        ):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError(f"{name} must be an int >= 1")
        if self.vector_limit > VECTOR_LIMIT_CAP:
            raise ValueError(f"vector_limit must be <= {VECTOR_LIMIT_CAP}")
        if type(self.hub_cap) is not int or self.hub_cap < 0:
            raise ValueError("hub_cap must be an int >= 0")
        if type(self.note_overhead) is not int or self.note_overhead < 0:
            raise ValueError("note_overhead must be an int >= 0")
        if not 0 < self.factor_min <= self.factor_max:
            raise ValueError("factors need 0 < factor_min <= factor_max")
        if not 0 < self.hop_decay <= 1:
            raise ValueError("hop_decay must be in (0, 1]")
        if min(self.w_vector, self.w_concept) < 0:
            raise ValueError("leg weights must not be negative")

    @classmethod
    def for_model(cls, model_id: str) -> "RecallConfig":
        floors = CALIBRATED_FLOORS.get(model_id)
        if floors is None:
            return cls()
        return cls(floor=floors[0], floor_low=floors[1])


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class RecallRequest:
    query: CleanText
    context: CleanText | None = None
    already_injected: frozenset[str] = frozenset()
    now: datetime = field(default_factory=_now)
    trace: bool = False

    def __post_init__(self) -> None:
        if self.now.tzinfo is None:
            raise ValueError("now must be timezone-aware")


@dataclass(frozen=True)
class RecalledNote:
    note_id: str
    kind: str
    content: str
    valid_from: datetime
    score: float
    chars: int
    status: (
        str  # "stale" when unused for more than stale_after_days, else "current" (R-3)
    )


@dataclass(frozen=True)
class RecallResult:
    notes: tuple[RecalledNote, ...]
    empty_reason: str | None
    timings_ms: dict[str, float]
    trace: RecallTrace | None = None


@dataclass(frozen=True)
class _Scored:
    details: NoteDetails
    final: float
    factors: dict[str, float]


def _status(s: _Scored) -> str:
    """ "stale" or "current" (R-3); a workflow with evidence roles but none from the user adds " unverified" (D-22)."""
    status = "stale" if s.factors["staleness"] < 1.0 else "current"
    roles = s.details.evidence_roles
    if s.details.kind == "learned_workflow" and roles and "user" not in roles:
        status += " unverified"
    return status


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _concept_matches(
    snap: NoteSnapshot, text: str, cfg: RecallConfig
) -> tuple[dict[str, list[str]], dict[str, float], list[str]]:
    """Notes matched by concept: note -> concept names, note -> rarity sum, hub concepts skipped.

    The server matches by substring, so each name is re-checked at word boundaries here.
    """
    names = [
        n
        for n in dict.fromkeys(snap.concepts_in(text))
        if (norm := _normalise(n))
        and re.search(rf"(?<!\w){re.escape(norm)}(?!\w)", text)
    ]
    if not names:
        return {}, {}, []
    counts = snap.mention_counts(names)
    hub = [n for n in names if counts.get(n, 0) > cfg.hub_cap]
    used = [n for n in names if n not in hub]
    by_note: dict[str, list[str]] = {}
    rarity: dict[str, float] = {}
    for concept, note_ids in snap.concept_notes(used).items() if used else ():
        for note_id in note_ids:
            by_note.setdefault(note_id, []).append(concept)
            rarity[note_id] = rarity.get(note_id, 0.0) + 1 / math.log(
                2 + counts.get(concept, 0)
            )
    return by_note, rarity, hub


def _expand(
    snap: NoteSnapshot, seed_rrf: dict[str, float], cfg: RecallConfig
) -> tuple[dict[str, tuple[int, str, list[str], float]], list[str]]:
    """Expansion-only notes: note -> (hop, via, path, score) on the best path, plus hub concepts skipped.

    Link hops 1 and 2 from the top seeds (hop 2 only from the top 3), shared-concept hop 1; the score
    is hop_decay ** hop times the reaching seed's RRF. A seed is never an expansion entry.
    """
    top = sorted(seed_rrf, key=lambda i: (-seed_rrf[i], i))[: cfg.max_seeds]
    best: dict[str, tuple[int, str, list[str], float]] = {}

    def offer(note_id: str, hop: int, via: str, path: list[str], seed: str) -> None:
        score = cfg.hop_decay**hop * seed_rrf[seed]
        if note_id not in seed_rrf and (
            note_id not in best or score > best[note_id][3]
        ):
            best[note_id] = (hop, via, path, score)

    hop1 = snap.neighbours(top)
    for seed in top:
        for n in sorted(hop1.get(seed, ())):
            offer(n, 1, seed, [seed, n], seed)
    top3 = top[:3]
    mids = sorted({n for s in top3 for n in hop1.get(s, ()) if n not in seed_rrf})
    hop2 = snap.neighbours(mids) if mids else {}
    for seed in top3:
        for mid in sorted(hop1.get(seed, ())):
            for n in sorted(hop2.get(mid, ())):
                offer(n, 2, mid, [seed, mid, n], seed)
    seed_concepts = snap.note_concepts(top)
    names = sorted({c for v in seed_concepts.values() for c in v})
    counts = snap.mention_counts(names) if names else {}
    hub = [n for n in names if counts.get(n, 0) > cfg.hub_cap]
    used = [n for n in names if n not in hub]
    for concept, note_ids in snap.concept_notes(used).items() if used else ():
        for seed in top:
            if concept in seed_concepts.get(seed, ()):
                for n in sorted(note_ids):
                    offer(n, 1, concept, [seed, n], seed)
    return best, hub


@dataclass
class _Run:
    """What one recall found, kept so the trace can explain it; lives for one call only."""

    cos: dict[str, float] = field(default_factory=dict)
    vector_rank: list[str] = field(default_factory=list)
    concept_rank: list[str] = field(default_factory=list)
    matched: dict[str, list[str]] = field(default_factory=dict)
    expanded: dict[str, tuple[int, str, list[str], float]] = field(default_factory=dict)
    base: dict[str, float] = field(default_factory=dict)
    hub: list[str] = field(default_factory=list)
    scored: dict[str, _Scored] = field(default_factory=dict)
    ranked: list[str] = field(default_factory=list)
    injected: list[str] = field(default_factory=list)
    reasons: dict[str, str] = field(default_factory=dict)
    # trace only: (note_id, cosine, reason, by) of rows the recall policy removed
    filtered: list[tuple[str, float, str, str | None]] = field(default_factory=list)


def _legs(run: _Run, note_id: str) -> dict:
    expansion = run.expanded.get(note_id) if note_id not in run.base else None
    vector = None
    if note_id in run.cos:
        rank = (
            run.vector_rank.index(note_id) + 1 if note_id in run.vector_rank else None
        )
        vector = {"rank": rank, "cosine": run.cos[note_id]}
    concept = None
    if note_id in run.matched:
        rank = (
            run.concept_rank.index(note_id) + 1 if note_id in run.concept_rank else None
        )
        concept = {"rank": rank, "concepts": run.matched[note_id]}
    if expansion is not None:
        expansion = {"hop": expansion[0], "via": expansion[1], "path": expansion[2]}
    return {"vector": vector, "concept": concept, "expansion": expansion}


def _candidate_traces(run: _Run, cfg: RecallConfig) -> list[CandidateTrace]:
    """Scored candidates in final rank order, then below-floor ones, then policy-filtered rows."""
    out = []
    for i in run.ranked:
        sc = run.scored[i]
        hop = 0 if i in run.base else run.expanded[i][0]
        out.append(
            CandidateTrace(
                note_id=i,
                category=sc.details.kind,
                legs=_legs(run, i),
                rrf=run.base[i] if i in run.base else run.expanded[i][3],
                factors={**sc.factors, "hop": cfg.hop_decay**hop},
                final=sc.final,
                decision="injected" if i in run.injected else "excluded",
                reason=None if i in run.injected else run.reasons[i],
                by=None,
                chars=len(sc.details.content),
            )
        )
    below = {i for i in run.cos if i not in run.base}
    below |= {i for i in run.matched if i not in run.cos}
    for i in sorted(below, key=lambda i: (i not in run.cos, -run.cos.get(i, 0.0), i)):
        out.append(
            CandidateTrace(
                i,
                None,
                _legs(run, i),
                None,
                None,
                None,
                "excluded",
                "below_floor",
                None,
                None,
            )
        )
    for i, cosine, reason, by in run.filtered:
        legs = {
            "vector": {"rank": None, "cosine": cosine},
            "concept": None,
            "expansion": None,
        }
        out.append(
            CandidateTrace(
                i,
                None,
                legs,
                None,
                None,
                None,
                "excluded",
                f"filtered:{reason}",
                by,
                None,
            )
        )
    return out


class RecallEngine:
    __slots__ = ("_config", "_embedder", "_reader")

    def __init__(
        self, reader: NoteReader, embedder: Embedder, config: RecallConfig
    ) -> None:
        self._reader = reader
        self._embedder = embedder
        self._config = config

    def recall(self, request: RecallRequest) -> RecallResult:
        cfg = self._config
        query = ensure_clean(request.query)
        context = None if request.context is None else ensure_clean(request.context)
        t0 = time.perf_counter()
        timings = dict.fromkeys(("embed", "vector", "concept", "expand", "rank"), 0.0)
        run = _Run()

        def done(notes: tuple[RecalledNote, ...], reason: str | None) -> RecallResult:
            timings["total"] = _ms(t0)
            trace = None
            if request.trace:
                trace = RecallTrace(
                    query=str(query),
                    db=self._reader.db_name,
                    embedder={
                        "model_id": self._embedder.model_id,
                        "dim": self._embedder.dim,
                        "prefix_fp": self._embedder.prefix_fingerprint,
                    },
                    config=dataclasses.asdict(cfg),
                    timings_ms=dict(timings),
                    empty_reason=reason,
                    candidates=tuple(_candidate_traces(run, cfg)),
                    hub_concepts=tuple(run.hub),
                )
            return RecallResult(notes, reason, timings, trace)

        if not query.strip():
            return done((), "empty_query")
        if not self._embedder.ready:
            return done((), "embedder_not_ready")

        t = time.perf_counter()
        vector = self._embedder.embed_query(query, context)
        timings["embed"] = _ms(t)
        text = _normalise(query if context is None else f"{context}\n{query}")
        text = text[-cfg.query_max_chars :]

        with self._reader.snapshot() as snap:
            t = time.perf_counter()
            rows = snap.vector_candidates(vector, cfg.floor_low, cfg.vector_limit)
            timings["vector"] = _ms(t)
            for note_id, c in rows:
                if c >= cfg.floor_low:
                    run.cos[note_id] = max(c, run.cos.get(note_id, c))
            if (
                request.trace
            ):  # diagnostic lookups never run on the production path (D-17)
                unfiltered: dict[str, float] = {}
                for note_id, c in snap.vector_unfiltered(
                    vector, cfg.floor_low, cfg.vector_limit
                ):
                    unfiltered[note_id] = max(c, unfiltered.get(note_id, c))
                removed = sorted(set(unfiltered) - {i for i, _ in rows})
                why = snap.exclusion_reasons(removed) if removed else {}
                run.filtered = sorted(
                    ((i, unfiltered[i], *why[i]) for i in removed if i in why),
                    key=lambda r: (-r[1], r[0]),
                )

            if (
                cfg.concept and run.cos
            ):  # without a cosine row no note can become a seed
                t = time.perf_counter()
                run.matched, rarity, run.hub = _concept_matches(snap, text, cfg)
                timings["concept"] = _ms(t)
                run.concept_rank = sorted(
                    (i for i in run.matched if i in run.cos),
                    key=lambda i: (-len(run.matched[i]), -rarity[i], i),
                )
            seeds = {i for i, c in run.cos.items() if c >= cfg.floor}
            seeds |= set(run.concept_rank)
            if not seeds:
                return done((), "no_seed")
            run.vector_rank = sorted(seeds, key=lambda i: (-run.cos[i], i))
            run.base = rrf(
                {"vector": run.vector_rank, "concept": run.concept_rank},
                {"vector": cfg.w_vector, "concept": cfg.w_concept},
                cfg.rrf_k,
            )
            if cfg.expansion:
                t = time.perf_counter()
                run.expanded, hub = _expand(snap, run.base, cfg)
                run.hub += [h for h in hub if h not in run.hub]
                timings["expand"] = _ms(t)
            details = snap.details(sorted(set(run.base) | set(run.expanded)))

        t = time.perf_counter()
        half_lives = {
            "project_fact": cfg.half_life_project_fact_days,
            "learned_workflow": cfg.half_life_learned_workflow_days,
        }
        for note_id, d in details.items():
            raw = {
                "recency": recency_factor(
                    d.kind, d.valid_from, request.now, half_lives
                ),
                "staleness": staleness_factor(
                    d.last_used_at, request.now, cfg.stale_after_days, cfg.stale_factor
                ),
                "links": links_factor(d.link_count),
            }
            factors = {
                k: clamp(v, cfg.factor_min, cfg.factor_max) for k, v in raw.items()
            }
            final = (
                run.base[note_id] if note_id in run.base else run.expanded[note_id][3]
            )
            for f in factors.values():
                final *= f
            run.scored[note_id] = _Scored(d, final, factors)
        run.ranked = sorted(
            run.scored, key=lambda i: rank_key(i, run.scored[i].final, run.cos.get(i))
        )

        survivors: list[tuple[str, int]] = []
        seen: set[str] = set()
        for note_id in run.ranked:
            if note_id in request.already_injected:
                run.reasons[note_id] = "already_injected"
                continue
            content = run.scored[note_id].details.content
            key = content_key(content)
            if key in seen:
                run.reasons[note_id] = "duplicate"
                continue
            seen.add(key)
            survivors.append((note_id, len(content) + cfg.note_overhead))
        run.injected, skipped = fill(survivors, cfg.budget_chars, cfg.max_notes)
        run.reasons.update(skipped)
        notes = tuple(
            RecalledNote(
                i,
                run.scored[i].details.kind,
                run.scored[i].details.content,
                run.scored[i].details.valid_from,
                run.scored[i].final,
                len(run.scored[i].details.content),
                _status(run.scored[i]),
            )
            for i in run.injected
        )
        timings["rank"] = _ms(t)
        return done(notes, None)
