"""Recall policy (D-03, RECL-03): is_approved / is_recallable from migration 0002 against a Python mirror.

The mirror below is the test oracle only; the policy itself lives in TypeQL (no Python set logic in src/).
The #8063 shape (docs/driver-facts.md F16) must never appear here.
"""

import datetime as dtm

import pytest
from conftest import TEST_EMBEDDING

from typedb_brain.adapters.typedb.connection import read_meta
from typedb_brain.adapters.typedb.queries import SCHEMA_VERSION
from typedb_brain.core.identifiers import Decision, NoteKind, Origin

pytestmark = pytest.mark.integration

# the fn_join call form (F14); no distinct stage, so the raw rows show any duplicate
RECALLABLE = "match $n isa note, has note_id $i; let $r in is_recallable($n); $r is $n; select $i;"
AUTO_APPROVED = {"project_fact", "learned_workflow"}


def mirror(kinds, reviews, retracted, supersessions):
    """kinds {id: kind}, reviews {id: decision}, retracted {id}, supersessions [(newer, older)]."""

    def approved(n):
        return (
            (kinds[n] in AUTO_APPROVED or reviews.get(n) == "accepted")
            and reviews.get(n) != "rejected"
            and n not in retracted
        )

    return {
        n
        for n in kinds
        if approved(n) and not any(approved(a) for a, b in supersessions if b == n)
    }


def ids_of(rows):
    ids = [r["i"] for r in rows]
    assert len(ids) == len(set(ids)), "duplicate rows"
    return set(ids)


PF, LW, UP, AR = (
    "project_fact",
    "learned_workflow",
    "user_preference",
    "architectural_rule",
)
# name -> (notes {id: kind}, reviews {id: decision}, retracted, supersessions [(newer, older)], expected)
CASES = {
    "project_fact_plain": ({"a": PF}, {}, set(), [], {"a"}),
    "learned_workflow_plain": ({"a": LW}, {}, set(), [], {"a"}),
    "user_preference_without_review": ({"a": UP}, {}, set(), [], set()),
    "architectural_rule_accepted": ({"a": AR}, {"a": "accepted"}, set(), [], {"a"}),
    "user_preference_rejected": ({"a": UP}, {"a": "rejected"}, set(), [], set()),
    "project_fact_rejected": ({"a": PF}, {"a": "rejected"}, set(), [], set()),
    "project_fact_retracted": ({"a": PF}, {}, {"a"}, [], set()),
    "superseded_by_approved_newer": (
        {"old": PF, "new": PF},
        {},
        set(),
        [("new", "old")],
        {"new"},
    ),
    "superseded_by_candidate_newer": (
        {"old": PF, "new": UP},
        {},
        set(),
        [("new", "old")],
        {"old"},
    ),
    "superseded_by_rejected_newer": (
        {"old": PF, "new": PF},
        {"new": "rejected"},
        set(),
        [("new", "old")],
        {"old"},
    ),
    "superseded_by_retracted_newer": (
        {"old": PF, "new": PF},
        {},
        {"new"},
        [("new", "old")],
        {"old"},
    ),
    "chain_a_b_c_only_c": (
        {"a": PF, "b": PF, "c": PF},
        {},
        set(),
        [("b", "a"), ("c", "b")],
        {"c"},
    ),
    "two_branches_returned_once": (
        {"a": PF},
        {"a": "accepted"},
        set(),
        [],
        {"a"},
    ),
}


def seed(repo, secret_filter, kinds, reviews, retracted, supersessions):
    vec = [1.0] + [0.0] * (TEST_EMBEDDING.dim - 1)
    when = dtm.datetime.now(dtm.UTC)
    for n, kind in kinds.items():
        repo.add_note(
            n,
            NoteKind(kind),
            secret_filter.clean(f"{kind} {n}"),
            valid_from=when,
            origin=Origin.USER,
            embedding=vec,
        )
    for n, decision in reviews.items():
        repo.record_review(n, Decision(decision), decided_by="user")
    for n in retracted:
        repo.restore_retraction(n, retracted_at=when, retracted_by="user")
    for newer, older in supersessions:
        repo.supersede(newer, older, origin=Origin.USER)


def test_create_project_db_reaches_schema_2_with_policy(driver, project_slug, db):
    assert SCHEMA_VERSION == 2
    assert read_meta(driver, db.name).schema_version == 2
    assert db.read(RECALLABLE) == []  # the function resolves on an empty database


@pytest.mark.parametrize("case", CASES)
def test_policy_truth_table(repo, db, secret_filter, case):
    kinds, reviews, retracted, supersessions, expected = CASES[case]
    assert mirror(kinds, reviews, retracted, supersessions) == expected
    seed(repo, secret_filter, kinds, reviews, retracted, supersessions)
    assert ids_of(db.read(RECALLABLE)) == expected
