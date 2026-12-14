"""Closed allow-lists and strict id shapes: nothing else may reach query text (SAFE-02)."""

import pytest
from secret_corpus import ANT

from typedb_brain.core.identifiers import (
    Decision,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
    label,
    parse_external_ref,
    parse_id,
)


def values(enum_cls):
    return [m.value for m in enum_cls]


def test_enum_values_are_exactly_the_schema_labels():
    assert values(NoteKind) == [
        "user_preference",
        "project_fact",
        "architectural_rule",
        "learned_workflow",
    ]
    assert values(LinkKind) == ["supports", "refines", "contradicts", "related"]
    assert values(Origin) == [
        "extraction",
        "memory_write",
        "agent_tool",
        "user",
        "cli",
        "import",
    ]
    assert values(Decision) == ["accepted", "rejected"]
    assert values(SourceKind) == ["session", "episode"]


def test_label_returns_the_value_of_a_member():
    assert label(LinkKind.SUPPORTS, LinkKind) == "supports"
    assert label(NoteKind.PROJECT_FACT, NoteKind) == "project_fact"


@pytest.mark.parametrize(
    "bad",
    ["supports", "supports; delete $n isa note;", NoteKind.PROJECT_FACT, None, 1],
)
def test_label_rejects_anything_but_a_member_of_the_expected_enum(bad):
    with pytest.raises(TypeError):
        label(bad, LinkKind)


@pytest.mark.parametrize("ok", ["n1", "20261214_123456_abc", "note:abc-1.2"])
def test_parse_id_accepts_strict_shapes(ok):
    assert parse_id(ok) == ok


@pytest.mark.parametrize(
    "bad", ["", "a b", "taxon\n", "x\x00y", "a" * 129, "-leading", ANT]
)
def test_parse_id_rejects_and_never_echoes(bad):
    with pytest.raises(ValueError) as ei:
        parse_id(bad)
    assert bad not in str(ei.value) or bad == ""


def test_parse_id_rejects_non_str():
    with pytest.raises(TypeError):
        parse_id(5)


@pytest.mark.parametrize("ok", ["taxkg:node/123#a", "taxkg:abc"])
def test_parse_external_ref_accepts_strict_shapes(ok):
    assert parse_external_ref(ok) == ok


@pytest.mark.parametrize(
    "bad",
    [
        "nocolon",
        "Tax:abc",
        "taxkg:",
        "taxkg:a b",
        "taxkg:" + "a" * 227,
        "taxkg:" + ANT,
        "taxkg:abc\n",
    ],
)
def test_parse_external_ref_rejects_and_never_echoes(bad):
    with pytest.raises(ValueError) as ei:
        parse_external_ref(bad)
    assert bad not in str(ei.value)


def test_parse_external_ref_rejects_non_str():
    with pytest.raises(TypeError):
        parse_external_ref(None)
