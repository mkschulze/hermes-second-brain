"""Driver facts F4-F11: vector binding, similarity search, threshold and limit handling."""

import random
import struct

import pytest
from typedb.driver import TypeDBDriverException

from typedb_brain.core.boundary import threshold_literal

pytestmark = pytest.mark.integration

SCHEMA = (
    "define attribute note_id, value string; "
    'attribute embedding, value vector(4, "float32") @index(hnsw:cosine); '
    "entity note, owns note_id @key, owns embedding @card(0..1);"
)
INSERT = (
    'given $i: string, $v: vector(4,"float32"); '
    "insert $n isa note, has note_id == $i, has embedding == $v;"
)
SEARCH = (
    'given $q: vector(4,"float32"); '
    "match let $e,$s in cosine_similarity_search(embedding,$q,{thr}); "
    "$n isa note, has embedding $e, has note_id $i; select $i,$s; sort $s desc;"
)
NOTES = {
    "a": [1.0, 0.0, 0.0, 0.0],
    "b": [0.9, 0.1, 0.0, 0.0],
    "c": [0.0, 1.0, 0.0, 0.0],
    "d": [-1.0, 0.0, 0.0, 0.0],
}
QUERY = [1.0, 0.0, 0.0, 0.0]


@pytest.fixture
def vec(scratch):
    scratch.define(SCHEMA)
    scratch.write(INSERT, [{"i": k, "v": v} for k, v in NOTES.items()])
    return scratch


def search(db, thr_text, q=QUERY):
    return db.read(SEARCH.format(thr=thr_text), [{"q": q}])


def ids(rows):
    return [r["i"] for r in rows]


def test_vector_param_binds_and_search_orders_by_similarity(vec):
    """F4: identical vectors score 0.9999999999019027, not 1.0."""
    rows = search(vec, threshold_literal(0.5))
    assert ids(rows) == ["a", "b"]
    assert abs(rows[0]["s"] - 1.0) < 1e-6


def test_threshold_is_a_floor_without_k(vec):
    """F7: no k; the server accepts any finite literal, threshold_literal restricts to [-1, 1]."""
    assert set(ids(search(vec, threshold_literal(0.0)))) == {"a", "b", "c"}
    assert set(ids(search(vec, "-2.0"))) == {"a", "b", "c", "d"}
    assert search(vec, "1.5") == []
    assert search(vec, "1e+300") == []


_TAIL = "$n isa note, has embedding $e, has note_id $i; select $i,$s;"
UNBINDABLE = {
    "given-double": (
        'given $q: vector(4,"float32"), $t: double; '
        "match let $e,$s in cosine_similarity_search(embedding,$q,$t); " + _TAIL,
        {"q": QUERY, "t": 0.5},
    ),
    "let-variable": (
        'given $q: vector(4,"float32"); match let $t = 0.5; '
        "let $e,$s in cosine_similarity_search(embedding,$q,$t); " + _TAIL,
        {"q": QUERY},
    ),
}


@pytest.mark.parametrize("shape", UNBINDABLE.values(), ids=UNBINDABLE.keys())
def test_threshold_cannot_be_bound(vec, shape):
    """F5, open question 1. If a later RC accepts either shape, revisit docs/driver-facts.md."""
    query, row = shape
    with pytest.raises(TypeDBDriverException, match="REP257"):
        vec.read(query, [row])


@pytest.mark.parametrize("x", [0.5, 1e-05, 5e-324, 0.0, -0.0, 1.0, 0.30000000000000004])
def test_threshold_literal_forms_accepted(vec, x):
    """F6"""
    search(vec, threshold_literal(x))


@pytest.mark.parametrize("raw", ["inf", "nan", "-inf"])
def test_non_finite_threshold_literals_rejected_by_server(vec, raw):
    """F6: the reason threshold_literal rejects them before they reach a query."""
    with pytest.raises(TypeDBDriverException, match="REP257|TQL03"):
        search(vec, raw)


def test_limit_cannot_be_bound(vec):
    """F8: limit stays a fixed int literal."""
    query = SEARCH.format(thr="0.5").replace("given $q:", "given $l: integer, $q:")
    with pytest.raises(TypeDBDriverException, match="TQL03"):
        vec.read(query + " limit $l;", [{"q": QUERY, "l": 1}])


def test_vector_read_back_is_exact_float32(scratch):
    """F9: compare with the float32-rounded input, not the original double."""
    scratch.define(
        "define attribute note_id, value string; "
        'attribute embedding, value vector(768, "float32") @index(hnsw:cosine); '
        "entity note, owns note_id @key, owns embedding @card(0..1);"
    )
    rng = random.Random(7)
    raw = [rng.gauss(0, 1) for _ in range(768)]
    norm = sum(x * x for x in raw) ** 0.5
    vector = [x / norm for x in raw]
    scratch.write(
        'given $i: string, $v: vector(768,"float32"); '
        "insert $n isa note, has note_id == $i, has embedding == $v;",
        [{"i": "v", "v": vector}],
    )
    rows = scratch.read(
        'match $n isa note, has note_id "v", has embedding $e; select $e;'
    )
    back = rows[0]["e"]
    assert isinstance(back, list) and len(back) == 768
    assert all(isinstance(x, float) for x in back)
    for got, sent in zip(back, vector, strict=True):
        assert got == struct.unpack("f", struct.pack("f", sent))[0]


def test_invalid_vectors_rejected(vec):
    """F10: Phase 3 must catch these; an all-zero embedding is an error, not 'no result'."""
    nan = float("nan")
    with pytest.raises(TypeDBDriverException, match="DVL23"):
        vec.write(INSERT, [{"i": "bad", "v": [nan, 0.0, 0.0, 0.0]}])
    with pytest.raises(TypeDBDriverException, match="COR33"):
        search(vec, "0.5", q=[nan, 0.0, 0.0, 0.0])
    with pytest.raises(TypeDBDriverException, match="COR33"):
        search(vec, "0.5", q=[0.0, 0.0, 0.0, 0.0])
    with pytest.raises(TypeDBDriverException, match="GVN7"):
        search(vec, "0.5", q=[1.0, 0.0])


def test_search_wrapped_in_function_with_literal_threshold(vec):
    """F11: the vector may be a function parameter, the threshold must be literal in the body."""
    vec.define(
        'define fun sim_notes($v: vector(4, "float32")) -> { note, double }: '
        "match let $e, $s in cosine_similarity_search(embedding, $v, 0.5); "
        "$n isa note, has embedding $e; return { $n, $s };"
    )
    rows = vec.read(
        'given $q: vector(4,"float32"); '
        "match let $n, $s in sim_notes($q); $n has note_id $i; select $i, $s;",
        [{"q": QUERY}],
    )
    assert set(ids(rows)) == {"a", "b"}
    with pytest.raises(TypeDBDriverException, match="REP257"):
        vec.define(
            'define fun sim_param($v: vector(4, "float32"), $t: double) '
            "-> { note, double }: "
            "match let $e, $s in cosine_similarity_search(embedding, $v, $t); "
            "$n isa note, has embedding $e; return { $n, $s };"
        )
