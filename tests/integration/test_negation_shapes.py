"""Driver facts F12-F15: not{} exclusion shapes at 64-300 supersession links, plus the #8061 canary.

The #8063 shape (kills the server process, F16) is documented in docs/driver-facts.md only.
It must never appear under tests/ or src/; an xfail would still execute it.
"""

import time

import pytest
from typedb.driver import TransactionType

from typedb_brain.core.boundary import threshold_literal

pytestmark = pytest.mark.integration

SHAPE_SCHEMA = """define
  attribute note_id, value string;
  attribute decision, value string @values("accepted", "rejected");
  attribute embedding, value vector(4, "float32") @index(hnsw:cosine);
  entity note @abstract, owns note_id @key, owns embedding @card(0..1),
    plays supersession:newer, plays supersession:older, plays review:note;
  entity project_fact sub note;
  entity user_preference sub note;
  relation note_link @abstract, relates source, relates target;
  relation supersession sub note_link, relates newer as source, relates older as target;
  relation review, relates note @card(1), owns decision @card(1);

  fun is_approved($n: note) -> { note }:
    match { $n isa project_fact; } or { review (note: $n) has decision "accepted"; };
    return { $n };

  fun is_recallable($n: note) -> { note }:
    match
      let $a in is_approved($n);
      not { supersession (older: $n, newer: $m); let $b in is_approved($m); };
      not { review (note: $n) has decision "rejected"; };
    return { $n };

  fun sim($v: vector(4, "float32")) -> { note, double }:
    match
      let $e, $s in cosine_similarity_search(embedding, $v, -1.0);
      $n isa note, has embedding $e;
    return { $n, $s };
"""

BASE = (
    'given $q: vector(4,"float32"); '
    "match let $e,$s in cosine_similarity_search(embedding,$q,THR); "
    "$n isa note, has embedding $e, has note_id $i; "
)
SHAPES = {
    "plain": BASE + "not { supersession (older: $n); }; select $i;",
    "recl03": BASE + "not { supersession (older: $n, newer: $m); "
    '{ $m isa project_fact; } or { review (note: $m) has decision "accepted"; }; }; select $i;',
    "positive_or": BASE
    + '{ $n isa project_fact; } or { review (note: $n) has decision "accepted"; }; select $i;',
    "fn_call": (
        'given $q: vector(4,"float32"); '
        "match let $n, $s in sim($q); let $r in is_recallable($n); $r has note_id $i; select $i;"
    ),
    "fn_join": BASE + "let $r in is_recallable($n); $r is $n; select $i;",
}

OLD_VEC = [1.0, 0.0, 0.0, 0.0]
NEW_VEC = [0.0, 1.0, 0.0, 0.0]
ROWS_TWO = "given $a: string, $b: string; "


def rec(i):
    """Is the newer note m_i recallable (approved)?"""
    return i % 2 == 0 or i % 4 == 1


def expected(shape, links):
    olds = {f"o{i}" for i in range(links)}
    newers = {f"m{i}" for i in range(links)}
    old_not_rec = {f"o{i}" for i in range(links) if not rec(i)}
    new_rec = {f"m{i}" for i in range(links) if rec(i)}
    return {
        "plain": newers,
        "recl03": old_not_rec | newers,
        "positive_or": olds | new_rec,
        "fn_call": old_not_rec | new_rec,
        "fn_join": old_not_rec | new_rec,
    }[shape]


def seed(db, links):
    ins = (
        'given $i: string, $v: vector(4,"float32"); '
        "insert $n isa {kind}, has note_id == $i, has embedding == $v;"
    )
    groups = [
        ("project_fact", [{"i": f"o{i}", "v": OLD_VEC} for i in range(links)]),
        ("project_fact", [{"i": f"m{i}", "v": NEW_VEC} for i in range(0, links, 2)]),
        ("user_preference", [{"i": f"m{i}", "v": NEW_VEC} for i in range(1, links, 2)]),
    ]
    with db.driver.transaction(db.name, TransactionType.WRITE) as tx:
        for kind, rows in groups:
            tx.query(ins.format(kind=kind), given_rows=rows).resolve()
        tx.commit()
    pairs = [{"a": f"m{i}", "b": f"o{i}"} for i in range(links)]
    db.write(
        ROWS_TWO
        + "match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
        "insert supersession (newer: $x, older: $y);",
        pairs,
    )
    db.write(
        "given $a: string; match $x isa note, has note_id == $a; "
        'insert review (note: $x) has decision "accepted";',
        [{"a": f"m{i}"} for i in range(links) if i % 4 == 1],
    )


@pytest.mark.parametrize("links", [64, 100, 200, 300])
def test_exclusion_shapes_after_stats_wait(scratch, links):
    """F12-F14: every exclusion shape Phases 2-3 use is exact at 64-300 links, before and after
    the statistics update. If this fails, the exclusion moves to Python set logic
    (see docs/driver-facts.md, Open questions)."""
    scratch.define(SHAPE_SCHEMA)
    seed(scratch, links)
    thr = threshold_literal(-1.0)
    problems = []
    slowest = 0.0
    for wait in ("after_commit", "after_1.5s"):
        if wait == "after_1.5s":
            time.sleep(1.5)
        for shape, query in SHAPES.items():
            start = time.perf_counter()
            rows = scratch.read(query.replace("THR", thr), [{"q": OLD_VEC}])
            slowest = max(slowest, time.perf_counter() - start)
            got = [r["i"] for r in rows]
            want = expected(shape, links)
            if len(got) != len(set(got)) or set(got) != want:
                problems.append(
                    f"{shape}/{wait}: got {len(got)} ({len(set(got))} distinct), expected {len(want)}"
                )
    print(f"links={links} slowest query {slowest * 1000:.0f} ms")
    assert problems == []


CANARY_SCHEMA = """define
  attribute name, value string;
  entity technique, owns name @key, plays coverage:technique;
  entity source, owns name @key, plays coverage:source, plays emission:source;
  entity rule, owns name @key, plays coverage:rule;
  entity asset, owns name @key, plays emission:emitter;
  relation emission, relates emitter, relates source;
  relation coverage, relates rule, relates technique, relates source;
"""
CANARY_QUERY = (
    "match $t isa technique, has name $n; "
    "not { coverage (technique: $t, source: $s); emission (source: $s); }; select $n;"
)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="typedb/typedb#8061 open on 3.16.0-rc1: negation over 65+ instances returns empty after the statistics update",
)
def test_8061_canary_negation_over_65_instances(scratch):
    """F15: XPASS means upstream fixed #8061; re-evaluate the not{} policy in docs/driver-facts.md."""
    scratch.define(CANARY_SCHEMA)
    assets = " ".join(
        f'$e{i} isa asset, has name "e{i}"; emission (emitter: $e{i}, source: $lit);'
        for i in range(65)
    )
    scratch.write(
        'insert $dark isa source, has name "s-dark"; $lit isa source, has name "s-lit"; '
        '$r isa rule, has name "r"; '
        '$t1 isa technique, has name "t1-ok"; $t2 isa technique, has name "t2-gap"; '
        "coverage (rule: $r, technique: $t1, source: $lit); "
        "coverage (rule: $r, technique: $t2, source: $dark); " + assets
    )
    first = [r["n"] for r in scratch.read(CANARY_QUERY)]
    if first != ["t2-gap"]:
        raise RuntimeError(
            f"canary setup broken, first answer was {first}"
        )  # not AssertionError
    time.sleep(1.5)
    assert [r["n"] for r in scratch.read(CANARY_QUERY)] == ["t2-gap"]
