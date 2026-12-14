import dataclasses

import pytest

from typedb_brain.adapters.typedb.queries import initial_schema
from typedb_brain.core.project import (
    PRODUCTION_NAMING,
    EmbeddingConfig,
    NamePolicy,
    parse_slug,
)

CFG = {"model_id": "m", "doc_prefix": "", "query_prefix": ""}


@pytest.mark.parametrize("slug", ["a", "taxon", "tax_on_2", "a" * 48])
def test_valid_slugs(slug):
    assert parse_slug(slug) == slug


@pytest.mark.parametrize(
    "slug",
    ["", "Taxon", "1abc", "_abc", "tax-on", "taxon\n", "tax on", "a" * 49, "täxon"],
)
def test_invalid_slugs_are_refused_without_echoing_the_input(slug):
    with pytest.raises(ValueError) as e:
        parse_slug(slug)
    assert slug not in str(e.value) or slug == ""


def test_non_str_slug_is_a_type_error():
    with pytest.raises(TypeError):
        parse_slug(5)


def test_naming():
    assert PRODUCTION_NAMING.db_name("taxon") == "hermes_memory_taxon"
    assert NamePolicy("test_").db_name("x") == "test_x"
    for bad in ("Bad_", "x", "", "a-b_"):
        with pytest.raises(ValueError):
            NamePolicy(bad)
    with pytest.raises(ValueError):
        PRODUCTION_NAMING.db_name("../x")


@pytest.mark.parametrize(
    "override",
    [
        {"dim": True},
        {"dim": 0},
        {"dim": 65536},
        {"dim": "768"},
        {"attribute": "emb"},
        {"attribute": "embedding_v2"},  # schema v1 defines only "embedding" (WR-02)
        {"attribute": ["embedding"]},
        {"attribute": "embedding; delete"},
        {"model_id": ""},
        {"model_id": "a\x00b"},
        {"doc_prefix": "a\x00"},
        {"model_id": "x" * 201},
    ],
)
def test_embedding_config_refuses(override):
    with pytest.raises(ValueError):
        EmbeddingConfig(**{"dim": 8, **CFG, **override})


@pytest.mark.parametrize("override", [{"dim": 1}, {"dim": 65535}])
def test_embedding_config_accepts(override):
    assert EmbeddingConfig(**{"dim": 8, **CFG, **override})


def test_initial_schema_fills_the_dimension():
    cfg = EmbeddingConfig(dim=8, **CFG)
    text = initial_schema(cfg)
    assert 'vector(8, "float32")' in text
    assert "__EMBEDDING_DIM__" not in text
    assert dataclasses.replace(cfg, dim=9) != cfg
