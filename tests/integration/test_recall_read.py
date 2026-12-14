"""The recall read path: READ only, no write, code-only errors (D-15, D-13, Phase 2 follow-up)."""

import datetime as dtm
import logging

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING
from fake_embedder import FakeEmbedder

from typedb_brain.adapters.typedb.connection import OpenProject, open_project
from typedb_brain.adapters.typedb.errors import ReadFailed
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.core.identifiers import NoteKind, Origin
from typedb_brain.core.recall import RecallConfig, RecallEngine, RecallRequest
from typedb_brain.core.secrets import SecretFilter

pytestmark = pytest.mark.integration

PROBE = (
    "given $i: string; insert $n isa project_fact, has note_id == $i, has content 'c', "
    "has content_hash 'h', has valid_from 2026-01-01T00:00:00, "
    "has recorded_at 2026-01-01T00:00:00, has origin 'user';"
)
LAST_USED = "match $n isa note, has note_id $i, has last_used_at $t; select $i, $t;"


@pytest.fixture
def reader(driver, project_slug):
    project = open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING)
    return RecallReader(driver, project)


def test_recall_snapshot_is_read_only(reader, db):
    with pytest.raises(ReadFailed) as exc, reader.snapshot() as snap:
        snap._tx.query(PROBE, given_rows=[{"i": "probe"}]).resolve()
    assert exc.value.code == "TSV9"
    assert db.read("match $n isa note, has note_id $i; select $i;") == []


def test_recall_never_touches_last_used_at(reader, repo, db):
    clean = SecretFilter(exact_values=tuple)
    fake = FakeEmbedder(TEST_EMBEDDING)
    fake.load()
    when = dtm.datetime(2026, 1, 1, tzinfo=dtm.UTC)
    for note_id, text in (("a", "alpha topic"), ("b", "beta topic")):
        repo.add_note(
            note_id,
            NoteKind.PROJECT_FACT,
            clean.clean(text),
            valid_from=when,
            origin=Origin.USER,
            embedding=fake.embed_documents([clean.clean(text)])[0],
        )
    repo.touch_last_used("a", when)
    before = db.read(LAST_USED)
    assert len(before) == 1
    engine = RecallEngine(reader, fake, RecallConfig())
    for text in ("alpha topic", "beta topic", "alpha topic"):
        result = engine.recall(RecallRequest(query=clean.clean(text)))
        assert result.notes  # the recall really ran over the notes
    assert db.read(LAST_USED) == before


def test_read_errors_carry_the_code_only(driver, caplog):
    name = TEST_NAMING.db_name("never_created_probe")
    assert not driver.databases.contains(name)
    reader = RecallReader(driver, OpenProject(name, 2, TEST_EMBEDDING))
    with (
        caplog.at_level(logging.WARNING, logger="typedb_brain"),
        pytest.raises(ReadFailed) as exc,
        reader.snapshot(),
    ):
        pytest.fail("snapshot must not open")
    assert "read failed code=" in caplog.text
    assert name not in caplog.text and name not in str(exc.value)
    assert str(exc.value) == f"read failed ({exc.value.code})"
