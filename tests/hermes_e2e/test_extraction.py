"""ROADMAP SC1 end to end: a real AIAgent session's knowledge becomes a note through the host LLM route (D-01, D-08, D-12).

The extraction call goes through Hermes' own auxiliary route (auxiliary.typedb_brain_extraction) to the fixture
LLM; the commit lands in a test_ database. The session ends with shutdown_memory_provider, which spools the
window and stops the extraction thread at once, so the note appears when a later session's catch-up runs.
"""

import time
from types import SimpleNamespace

import pytest
from conftest import TEST_NAMING, Scratch

from hermes_e2e.fixture_llm import FixtureLLM
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.core.project import DEFAULT_EMBEDDING
from typedb_brain.core.reconcile import note_id_for

pytestmark = pytest.mark.hermes_e2e

FACT = "We decided the brain's gRPC port is 1760 and its HTTP port is 1761."
SAY = (
    f"{FACT} Every client of the brain database in this project must use exactly these two ports from now on, "
    "because the compose file binds them on the loopback interface only and nothing else on this machine may "
    "take them. When a script needs the brain it reads the ports from this decision, never from a guess, and "
    "any later change to them is announced here first so that nobody has to hunt for a stale port number."
)
NOTE_TEXT = "The brain's gRPC port is 1760 and its HTTP port is 1761."
REPLY = {
    "notes": [
        {
            "category": "project_fact",
            "text": NOTE_TEXT,
            "evidence_turn": 0,
            "evidence_quote": FACT,
            "concepts": [],
            "valid_from": "",
        }
    ],
    "links": [],
}

ALL_NOTES = "match $n isa note, has note_id $i; select $i;"
NOTE_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i, has content $c, has origin $o; select $i, $c, $o;"
)
DERIVATION_OF = (
    "given $i: string; "
    "match $n isa note, has note_id == $i; $d isa derivation, links (note: $n), has extraction_version $v; "
    "select $i, $v;"
)
BATCHES = "match $x isa extraction_batch, has batch_key $b, has extraction_state $st; select $b, $st;"


@pytest.fixture
def llm():
    """Plain chat replies for the agent, the extraction object for every request that asks for JSON."""
    server = FixtureLLM(structured=REPLY)
    yield server
    server.stop()


@pytest.fixture
def empty_project(driver, fresh_slug):
    create_project_db(driver, TEST_NAMING, fresh_slug, DEFAULT_EMBEDDING)
    return SimpleNamespace(
        slug=fresh_slug, db=Scratch(driver, TEST_NAMING.db_name(fresh_slug))
    )


def wait_for(pred, what, timeout=90.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.5)


def structured_requests(llm):
    return [r for r in llm.requests if "response_format" in r]


def test_a_session_end_becomes_a_note_and_the_same_conversation_adds_nothing(
    agent_run, empty_project, llm, forwarder, tmp_path
):
    db, slug = empty_project.db, empty_project.slug
    jobs = tmp_path / "hermes-home" / "plugin-data" / "typedb_brain" / "jobs"
    note_id = note_id_for(slug, "project_fact", NOTE_TEXT)

    def spooled():
        return sorted(jobs.glob("*.jsonl")) if jobs.is_dir() else []

    # run 1: the session ends, the window is spooled and the process goes away
    one = agent_run(slug, forwarder, extraction=True, session_end=True)
    one.ready()
    one.say(SAY)
    one.quit()

    # run 2: its catch-up extracts the spooled window
    two = agent_run(slug, forwarder, extraction=True)
    two.ready()
    wait_for(lambda: db.read(NOTE_OF, [{"i": note_id}]), "the extracted note")
    wait_for(lambda: not spooled(), "the spool file to go")
    [note] = db.read(NOTE_OF, [{"i": note_id}])
    assert note["c"] == NOTE_TEXT and note["o"] == "extraction"
    assert db.read(DERIVATION_OF, [{"i": note_id}]) == [
        {"i": note_id, "v": "extract_v1"}
    ]
    assert [b["st"] for b in db.read(BATCHES)] == ["done"]
    two.quit()
    notes, calls = db.read(ALL_NOTES), len(structured_requests(llm))
    assert len(notes) == 1

    # runs 3 and 4: the same conversation in a new session changes nothing
    three = agent_run(slug, forwarder, extraction=True, session_end=True)
    three.ready()
    three.say(SAY)
    three.quit()
    four = agent_run(slug, forwarder, extraction=True)
    four.ready()
    wait_for(lambda: not spooled(), "the repeated window to be settled")
    four.quit()
    assert db.read(ALL_NOTES) == notes
    assert (
        len(structured_requests(llm)) == calls
    )  # the done batch is skipped without a model call
