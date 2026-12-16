"""Seeding helper for incident tests: lets raw text and credential-shaped ids reach the database.

For seeding only, never in production code: the repository's three guards (ensure_clean, parse_id,
parse_external_ref) are replaced by identity functions, so a test can store what the filter would
have masked and then prove that audit-secrets and purge find it.
"""

import datetime as dtm

from typedb_brain.adapters.typedb import repository
from typedb_brain.core.canon import canon_concept
from typedb_brain.core.identifiers import (
    Decision,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)

_T = dtm.datetime(2026, 12, 13, 12, 30, tzinfo=dtm.UTC)


def past_the_filter(monkeypatch) -> None:
    for name in ("ensure_clean", "parse_id", "parse_external_ref"):
        monkeypatch.setattr(repository, name, lambda value: value)


def seed_incident(repo, value: str) -> dict[str, str]:
    """One copy of value in each purgeable field, plus clean records around it (call under past_the_filter).

    Returns the ids of every seeded record, keyed by the names the purge tests use.
    """
    dim = repo._project.embedding.dim

    def note(note_id, content="a clean note", **kw):
        assert repo.add_note(
            note_id,
            NoteKind.PROJECT_FACT,
            content,
            valid_from=_T,
            origin=Origin.USER,
            **kw,
        )

    for clean in ("n_keep1", "n_keep2", "n_old"):
        note(clean, f"{clean} stays")
    note("n_head", value + " is at the start")
    note("n_long", "filler " * 415 + value)  # about 2,900 characters, value at the end
    note("n_mid", "before " + value + " after", embedding=[1.0] + [0.0] * (dim - 1))
    note("n_ref", "clean content", external_refs=["ref:" + value])
    note("n_rev", "n_rev stays")
    note("n_ret", "n_ret stays")
    assert repo.add_session("s1")
    assert repo.add_episode("e_val", "s1", "user said " + value)
    assert repo.add_episode("e_clean", "s1", "nothing to see")
    concept = canon_concept("key " + value)
    assert repo.add_concept(concept)
    assert repo.add_mention("n_mid", "deploy")
    assert repo.add_derivation("n_mid", source_kind=SourceKind.SESSION, source_id="s1")
    assert repo.add_link(LinkKind.RELATED, "n_mid", "n_keep1", origin=Origin.USER)
    assert repo.supersede("n_mid", "n_old", origin=Origin.USER)
    assert repo.record_review("n_mid", Decision.ACCEPTED, decided_by="user")
    assert repo.record_review("n_rev", Decision.ACCEPTED, decided_by="cli:" + value)
    assert repo.retract("n_head", retracted_by="user", redact=False)
    assert repo.retract(
        "n_ret", retracted_by="cli:" + value, reason="because " + value, redact=False
    )
    ids = {
        n: n
        for n in (
            "n_head",
            "n_long",
            "n_mid",
            "n_ref",
            "n_rev",
            "n_ret",
            "n_keep1",
            "n_keep2",
            "n_old",
            "s1",
        )
    }
    return ids | {"episode": "e_val", "episode_clean": "e_clean", "concept": concept}
