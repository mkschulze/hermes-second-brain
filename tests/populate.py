"""A deterministic project that holds every record type of schema v1, written through the repository only."""

import datetime as dtm
import math
import random

from typedb_brain.core.identifiers import (
    Decision,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)

BASE = dtm.datetime(2026, 11, 1, 8, 30, 15, 123456, tzinfo=dtm.UTC)
RETRACTED_ID = "n-retracted"


def _at(minutes: int) -> dtm.datetime:
    return BASE + dtm.timedelta(minutes=minutes, microseconds=minutes * 7)


def _unit(rng: random.Random, dim: int) -> list[float]:
    vec = [rng.uniform(-1.0, 1.0) for _ in range(dim)]
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def populate(repo, secret_filter, *, seed: int = 11) -> dict[str, list[str]]:
    """Fill the project behind repo; returns the note ids per kind label (and the retracted one)."""
    rng = random.Random(seed)
    dim = repo._project.embedding.dim
    clean = secret_filter.clean
    kinds = list(NoteKind)
    ids: dict[str, list[str]] = {k.value: [] for k in kinds}
    ordered: list[str] = []
    for i in range(24):
        kind = kinds[i % len(kinds)]
        nid = f"n{i:02d}"
        refs = [f"taxon-kg:ref{i}-{j}" for j in range(1 + i % 2)] if i % 3 == 0 else []
        repo.add_note(
            nid,
            kind,
            clean(f"{kind.value} number {i}: prefer small atomic notes (äöü {i})"),
            valid_from=_at(i),
            origin=Origin.USER if i % 2 else Origin.EXTRACTION,
            embedding=_unit(rng, dim),
            external_refs=refs,
            recorded_at=_at(100 + i),
        )
        ids[kind.value].append(nid)
        ordered.append(nid)
    repo.add_note(
        RETRACTED_ID,
        NoteKind.USER_PREFERENCE,
        clean("[retracted]"),
        valid_from=_at(30),
        origin=Origin.CLI,
        recorded_at=_at(130),
    )
    ids["retracted"] = [RETRACTED_ID]

    for sid, ep_ids in (("s1", ("e1", "e2")), ("s2", ("e3", "e4"))):
        repo.add_session(sid, recorded_at=_at(200))
        for eid in ep_ids:
            repo.add_episode(
                eid,
                sid,
                clean(f"user: question for {eid}\nassistant: answer for {eid}"),
                recorded_at=_at(210),
            )

    for i, nid in enumerate(ordered[:12]):
        from_session = i < 6
        repo.add_derivation(
            nid,
            source_kind=SourceKind.SESSION if from_session else SourceKind.EPISODE,
            source_id=("s1", "s2")[i % 2] if from_session else f"e{1 + i % 4}",
            extraction_version="v1" if i % 3 == 0 else None,
            model_id="claude-sonnet-5-5" if i % 4 == 0 else None,
        )

    concepts = [f"concept {c}" for c in range(5)]
    for name in concepts:
        repo.add_concept(clean(name))
    for i in range(10):
        repo.add_mention(ordered[i], clean(concepts[i % 5]))

    for k, kind in enumerate(LinkKind):
        repo.add_link(
            kind,
            ordered[k],
            ordered[k + 4],
            origin=Origin.EXTRACTION,
            recorded_at=_at(300 + k),
        )
    for k in range(3):
        repo.supersede(
            ordered[10 + k],
            ordered[14 + k],
            origin=Origin.USER,
            recorded_at=_at(310 + k),
        )

    repo.record_review(
        ordered[0], Decision.ACCEPTED, decided_by="user", decided_at=_at(320)
    )
    repo.record_review(
        ordered[1], Decision.REJECTED, decided_by="user", decided_at=_at(321)
    )
    repo.restore_retraction(
        RETRACTED_ID,
        retracted_at=_at(330),
        retracted_by="user",
        reason=clean("asked to forget"),
    )
    for k in range(5):
        repo.touch_last_used(ordered[k * 4], _at(400 + k))
    return ids
