"""Backend: opens an existing project database only, recalls, stores, survives an outage (PLUG-03)."""

import dataclasses
import datetime as dtm
import socket
import time

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING
from fake_embedder import FakeEmbedder
from tcp_forwarder import Forwarder

from typedb_brain.adapters.typedb.errors import BrainError, ProjectMissing, ReadFailed
from typedb_brain.backend import RECALL_TIMEOUT_MS, Backend
from typedb_brain.core.identifiers import NoteKind, Origin
from typedb_brain.core.recall import RecallRequest
from typedb_brain.core.secrets import SecretFilter

pytestmark = pytest.mark.integration

CLEAN = SecretFilter(exact_values=tuple)
TEXT = "the brain listens on port 1760"
WHEN = dtm.datetime(2026, 1, 1, tzinfo=dtm.UTC)


def at(settings, port):
    return dataclasses.replace(settings, address=f"127.0.0.1:{port}")


@pytest.fixture
def embedder():
    fake = FakeEmbedder(TEST_EMBEDDING)
    assert fake.load()
    return fake


@pytest.fixture
def seeded(repo, embedder):
    repo.add_note(
        "n1",
        NoteKind.PROJECT_FACT,
        CLEAN.clean(TEXT),
        valid_from=WHEN,
        origin=Origin.USER,
        embedding=embedder.embed_documents([CLEAN.clean(TEXT)])[0],
    )


@pytest.fixture
def forwarder(settings):
    host, _, port = settings.address.rpartition(":")
    fwd = Forwarder(host, int(port))
    fwd.start()
    yield fwd
    fwd.stop()


@pytest.fixture
def opened(settings, project_slug):
    backends = []

    def make(s=None, **kw):
        b = Backend.open(s or settings, TEST_NAMING, project_slug, **kw)
        backends.append(b)
        return b

    yield make
    for b in backends:
        b.close()


def request():
    return RecallRequest(query=CLEAN.clean(TEXT))


def test_missing_database_raises_and_creates_nothing(settings, driver, fresh_slug):
    before = sorted(d.name for d in driver.databases.all())
    with pytest.raises(ProjectMissing):
        Backend.open(settings, TEST_NAMING, fresh_slug)
    assert sorted(d.name for d in driver.databases.all()) == before
    assert not driver.databases.contains(TEST_NAMING.db_name(fresh_slug))


def test_open_reports_embedding_and_database_name(opened, project_slug):
    backend = opened()
    assert backend.embedding == TEST_EMBEDDING
    assert backend.db_name == TEST_NAMING.db_name(project_slug)


def test_recall_returns_the_seeded_note(opened, seeded, embedder):
    result = opened().recall(embedder, request())
    assert [(n.note_id, n.status) for n in result.notes] == [("n1", "current")]


def test_add_episode_stores_the_transcript(opened, db):
    assert opened().add_episode(
        "ep-1", "s-1", CLEAN.clean("hello there"), recorded_at=WHEN
    )
    rows = db.read("match $e isa episode, has transcript $t; select $t;")
    assert [r["t"] for r in rows] == ["hello there"]


def test_closed_port_fails_fast_with_a_code(settings, project_slug):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    start = time.monotonic()
    with pytest.raises(ReadFailed):
        Backend.open(at(settings, port), TEST_NAMING, project_slug)
    assert time.monotonic() - start < 0.5


def test_outage_raises_a_brain_error_and_a_fresh_open_recovers(
    settings, forwarder, project_slug, seeded, embedder
):
    via = at(settings, forwarder.port)
    first = Backend.open(via, TEST_NAMING, project_slug)
    try:
        assert first.recall(embedder, request()).notes
        forwarder.stop()
        with pytest.raises(BrainError):
            first.recall(embedder, request())
    finally:
        first.close()
    forwarder.start()
    second = Backend.open(via, TEST_NAMING, project_slug)
    try:
        assert second.recall(embedder, request()).notes
    finally:
        second.close()


def test_hung_server_raises_within_the_deadlines(
    settings, forwarder, project_slug, seeded, embedder
):
    via = at(settings, forwarder.port)
    budget = RECALL_TIMEOUT_MS / 1000
    first = Backend.open(via, TEST_NAMING, project_slug)
    try:
        forwarder.hang()
        start = time.monotonic()
        with pytest.raises(BrainError):
            first.recall(embedder, request())
        # measured: timeout + a fixed ~2 s on an open connection (not twice the timeout)
        assert time.monotonic() - start < budget + 2 + 1
        start = time.monotonic()
        with pytest.raises(ReadFailed):
            Backend.open(via, TEST_NAMING, project_slug)
        assert time.monotonic() - start < budget + 1
    finally:
        first.close()
    forwarder.stop()
    forwarder.start()
    again = Backend.open(via, TEST_NAMING, project_slug)
    try:
        assert again.recall(embedder, request()).notes
    finally:
        again.close()


def test_close_twice_is_harmless(opened):
    backend = opened()
    backend.close()
    backend.close()
