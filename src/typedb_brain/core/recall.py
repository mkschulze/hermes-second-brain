"""The recall engine: candidate legs, seed gate, RRF fusion, ranking factors, budget (RECL-02/04/05).

Pure Python over two ports (core/ports.py). No module or class state (D-14): the reader and embedder
belong to the instance, the caller passes already_injected. The recall path never writes (D-15).
"""

import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

from .boundary import threshold_literal
from .budget import content_key, fill
from .ports import Embedder, NoteDetails, NoteReader, NoteSnapshot
from .rank import clamp, links_factor, rank_key, recency_factor, rrf, staleness_factor
from .secrets import CleanText, ensure_clean

# Start values until the dev sweep (plan 03-13); keyed by embedder model id: (floor, floor_low) (D-11).
CALIBRATED_FLOORS = MappingProxyType({"google/embeddinggemma-300m": (0.42, 0.35)})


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


@dataclass(frozen=True)
class RecallResult:
    notes: tuple[RecalledNote, ...]
    empty_reason: str | None
    timings_ms: dict[str, float]
    trace: Any = None


@dataclass(frozen=True)
class _Scored:
    details: NoteDetails
    final: float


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

        def done(notes: tuple[RecalledNote, ...], reason: str | None) -> RecallResult:
            timings["total"] = _ms(t0)
            return RecallResult(notes, reason, timings)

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
            cos: dict[str, float] = {}
            for note_id, c in rows:
                if c >= cfg.floor_low:
                    cos[note_id] = max(c, cos.get(note_id, c))

            matched: dict[str, list[str]] = {}
            rarity: dict[str, float] = {}
            if cfg.concept and cos:  # without a cosine row no note can become a seed
                t = time.perf_counter()
                matched, rarity, _hub = _concept_matches(snap, text, cfg)
                timings["concept"] = _ms(t)
            concept_rank = sorted(
                (i for i in matched if i in cos),
                key=lambda i: (-len(matched[i]), -rarity[i], i),
            )
            seeds = {i for i, c in cos.items() if c >= cfg.floor} | set(concept_rank)
            if not seeds:
                return done((), "no_seed")
            vector_rank = sorted(seeds, key=lambda i: (-cos[i], i))
            base = rrf(
                {"vector": vector_rank, "concept": concept_rank},
                {"vector": cfg.w_vector, "concept": cfg.w_concept},
                cfg.rrf_k,
            )
            expanded: dict[str, tuple[int, str, list[str], float]] = {}
            if cfg.expansion:
                t = time.perf_counter()
                expanded, _hub2 = _expand(snap, base, cfg)
                timings["expand"] = _ms(t)
            details = snap.details(sorted(set(base) | set(expanded)))

        t = time.perf_counter()
        half_lives = {
            "project_fact": cfg.half_life_project_fact_days,
            "learned_workflow": cfg.half_life_learned_workflow_days,
        }
        scored: dict[str, _Scored] = {}
        for note_id, d in details.items():
            factors = (
                recency_factor(d.kind, d.valid_from, request.now, half_lives),
                staleness_factor(
                    d.last_used_at, request.now, cfg.stale_after_days, cfg.stale_factor
                ),
                links_factor(d.link_count),
            )
            final = base[note_id] if note_id in base else expanded[note_id][3]
            for f in factors:
                final *= clamp(f, cfg.factor_min, cfg.factor_max)
            scored[note_id] = _Scored(d, final)
        ranked = sorted(scored, key=lambda i: rank_key(i, scored[i].final, cos.get(i)))

        survivors: list[tuple[str, int]] = []
        seen: set[str] = set()
        for note_id in ranked:
            if note_id in request.already_injected:
                continue
            content = scored[note_id].details.content
            key = content_key(content)
            if key in seen:
                continue
            seen.add(key)
            survivors.append((note_id, len(content) + cfg.note_overhead))
        injected, _ = fill(survivors, cfg.budget_chars, cfg.max_notes)
        notes = tuple(
            RecalledNote(
                i,
                scored[i].details.kind,
                scored[i].details.content,
                scored[i].details.valid_from,
                scored[i].final,
                len(scored[i].details.content),
            )
            for i in injected
        )
        timings["rank"] = _ms(t)
        return done(notes, None)
