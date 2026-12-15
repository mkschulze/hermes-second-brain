"""Seed one project database from a Dataset through Repository (D-19, D-16).

Every text is cleaned by the secret filter first and the run is refused when cleaning would change any
of them: fixtures are authored clean, so a change means a secret got into a fixture. Nothing here is the
recall path, so touch_last_used (fixture last_used_at values) is allowed.
"""

from datetime import datetime

from eval.cache import EmbeddingCache
from eval.fixtures import Dataset
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.canon import canon_concept
from typedb_brain.core.identifiers import Origin
from typedb_brain.core.ports import Embedder
from typedb_brain.core.secrets import CleanText, FilterRefused, SecretFilter

DECIDED_BY = "eval"


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)  # "...Z" parses to an aware UTC datetime


def check_clean(ds: Dataset, secret_filter: SecretFilter) -> dict[str, CleanText]:
    """Original text -> CleanText for every note text and concept; ValueError naming ids only.

    Call it before creating a database so a dirty fixture costs nothing.
    """
    out: dict[str, CleanText] = {}
    dirty: list[str] = []
    items = [(n.id, n.text) for n in ds.notes]
    items += [(n.id, c) for n in ds.notes for c in n.concepts]
    for owner, text in items:
        try:
            cleaned = secret_filter.clean(text)
        except FilterRefused:
            cleaned = None
        if cleaned is None or cleaned != text:
            dirty.append(owner)
        else:
            out[text] = cleaned
    # the repository refuses non-canonical concept names (D-15), so a fixture must not carry one
    dirty += [n.id for n in ds.notes for c in n.concepts if c != canon_concept(c)]
    if dirty:
        raise ValueError(
            "the secret filter or concept canon would change text of: "
            + ", ".join(sorted(set(dirty)))
        )
    return out


def seed(
    repo: Repository,
    ds: Dataset,
    embedder: Embedder,
    secret_filter: SecretFilter,
    cache: EmbeddingCache,
) -> dict[str, int]:
    """Write notes, mentions, links, supersessions, reviews, retractions in that order; counts written."""
    clean = check_clean(ds, secret_filter)
    vectors = cache.embed_documents(embedder, [clean[n.text] for n in ds.notes])
    counts = dict.fromkeys(
        (
            "notes",
            "mentions",
            "links",
            "supersessions",
            "reviews",
            "retractions",
            "last_used",
        ),
        0,
    )
    for n, vec in zip(ds.notes, vectors, strict=True):
        counts["notes"] += repo.add_note(
            n.id,
            n.kind,
            clean[n.text],
            valid_from=_when(n.valid_from),
            recorded_at=_when(n.recorded_at),
            origin=Origin.IMPORT,
            embedding=vec,
        )
    for n in ds.notes:
        for concept in n.concepts:
            counts["mentions"] += repo.add_mention(n.id, clean[concept])
        if n.last_used_at is not None:
            counts["last_used"] += repo.touch_last_used(n.id, _when(n.last_used_at))
    for link in ds.links:
        counts["links"] += repo.add_link(
            link.kind, link.source, link.target, origin=Origin.IMPORT
        )
    for s in ds.supersessions:
        counts["supersessions"] += repo.supersede(
            s.newer, s.older, origin=Origin.IMPORT
        )
    for r in ds.reviews:
        counts["reviews"] += repo.record_review(
            r.note,
            r.decision,
            decided_by=DECIDED_BY,
            decided_at=_when(ds.note(r.note).recorded_at),
        )
    for r in ds.retractions:
        counts["retractions"] += repo.restore_retraction(
            r.note,
            retracted_at=_when(ds.note(r.note).recorded_at),
            retracted_by=DECIDED_BY,
        )
    return counts
