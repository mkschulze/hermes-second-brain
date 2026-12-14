"""Project database lifecycle: create (one schema transaction), the gate, schema v1 behaviour."""

import uuid

import pytest
from conftest import Scratch

from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.queries import SCHEMA_VERSION
from typedb_brain.core.boundary import threshold_literal
from typedb_brain.core.project import EmbeddingConfig, NamePolicy

pytestmark = pytest.mark.integration

NAMING = NamePolicy("test_")
EMBEDDING = EmbeddingConfig(
    model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)

INSERT_FACT = (
    'given $i: string, $v: vector(8,"float32"); '
    "insert $n isa project_fact, has note_id == $i, has content 'c', has content_hash 'h', "
    "has valid_from 2026-01-01T00:00:00, has recorded_at 2026-01-01T00:00:00, "
    "has origin 'user', has embedding == $v;"
)
SEARCH = (
    'given $q: vector(8,"float32"); '
    "match let $e,$s in cosine_similarity_search(embedding,$q,{thr}); "
    "$n isa note, has embedding $e, has note_id $i; select $i,$s; sort $s desc;"
)


def test_create_project_db_and_gate_opens_it(driver):
    slug = "t" + uuid.uuid4().hex
    name = None
    try:
        name = create_project_db(driver, NAMING, slug, EMBEDDING)
        assert name == "test_" + slug
        assert driver.databases.contains(name)
        opened = open_project(driver, NAMING, slug, embedding=EMBEDDING)
        assert opened.schema_version == SCHEMA_VERSION == 1
        assert opened.embedding == EMBEDDING

        db = Scratch(driver, name)
        vec = [1.0] + [0.0] * 7
        db.write(INSERT_FACT, [{"i": "n1", "v": vec}])
        rows = db.read(SEARCH.format(thr=threshold_literal(0.5)), [{"q": vec}])
        assert [r["i"] for r in rows] == ["n1"]
    finally:
        target = "test_" + slug
        assert target.startswith("test_")
        if driver.databases.contains(target):
            driver.databases.get(target).delete()
