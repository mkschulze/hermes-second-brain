"""Criteria 3 and 4 end to end: turn latency, a stopped TypeDB and a hung TypeDB in a real Hermes agent loop (04-08).

Outages are simulated only by the in-process TCP forwarder; no container is touched.
"""

import datetime as dtm
import statistics
import time

import pytest
from conftest import TEST_NAMING

from hermes_e2e.conftest import AgentRun, episodes, make_home
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.identifiers import NoteKind, Origin
from typedb_brain.core.project import DEFAULT_EMBEDDING
from typedb_brain.core.secrets import SecretFilter

pytestmark = pytest.mark.hermes_e2e

REPLY = "FIXTURE REPLY"
DEPLOY = "How do we deploy the brain database?"
# The deploy question recalls BOTH seeded notes (A and B), and R-2 then suppresses them for the rest of
# the session, so recovery is proven with a third note that only the billing question reaches.
BILLING = "In which region does the billing cluster run?"
NOTE_C = "The billing service runs on a Kubernetes cluster in the eu-central-1 region."
UNRELATED = ("What is two plus two?", "Name a primary colour.", "Say hello twice.")
MARGIN_S = 0.5  # allowed extra seconds per turn over the memory-on baseline
DEADLINE_S = 1.5  # production recall deadline (D-05); the driver does not override it


@pytest.fixture
def recovery_note(driver, e2e_project, gemma):
    """Note C, embedded in the test's own database; returns the question that recalls it."""
    clean = SecretFilter(exact_values=tuple).clean(NOTE_C)
    Repository(
        driver,
        open_project(
            driver, TEST_NAMING, e2e_project.slug, embedding=DEFAULT_EMBEDDING
        ),
    ).add_note(
        "e2e-billing",
        NoteKind.PROJECT_FACT,
        clean,
        valid_from=dtm.datetime(2026, 12, 1, tzinfo=dtm.UTC),
        origin=Origin.USER,
        embedding=gemma.embed_documents([clean])[0],
    )
    return BILLING


@pytest.fixture
def start(hermes_venv_python, tmp_path, settings, model_dir, llm):
    """start(name, project, fwd, cooloff_s) -> AgentRun in its own scratch dir; killed on teardown."""
    runs: list[AgentRun] = []

    def go(name, project, fwd, *, cooloff_s: float = 2.0) -> AgentRun:
        base = tmp_path / name
        base.mkdir()
        home = make_home(
            base,
            project=project,
            settings=settings,
            address=f"127.0.0.1:{fwd.port}",
            model_dir=model_dir,
        )
        run = AgentRun(hermes_venv_python, base, home, llm.url, cooloff_s=cooloff_s)
        runs.append(run)
        return run

    yield go
    for run in runs:
        run.kill()


def _wait_episodes(db, session_id: str, want: int, timeout: float = 10.0) -> list:
    """Episodes of one session once there are `want` of them (the writer retries with a capped backoff)."""
    deadline = time.monotonic() + timeout
    while True:
        mine = [e for e in episodes(db) if e["sid"] == session_id]
        if len(mine) >= want or time.monotonic() > deadline:
            return mine
        time.sleep(0.5)


def _turns(run: AgentRun, questions) -> list[dict]:
    turns = [run.say(q) for q in questions]
    assert [t["final"] for t in turns] == [REPLY] * len(turns)
    return turns


def test_memory_adds_no_turn_latency(start, e2e_project, forwarder):
    off = start("off", None, forwarder)
    off.ready()
    off_s = [t["seconds"] for t in _turns(off, UNRELATED)]
    off.quit()

    on = start("on", e2e_project.slug, forwarder)
    assert on.ready()["manager"] is True
    on_s = [t["seconds"] for t in _turns(on, UNRELATED)]
    on.quit()

    assert statistics.median(on_s) <= statistics.median(off_s) + MARGIN_S, (on_s, off_s)


def test_stopped_typedb_costs_nothing_and_everything_resumes(
    start, e2e_project, forwarder, recovery_note
):
    cooloff_s = 1.0
    run = start("stopped", e2e_project.slug, forwarder, cooloff_s=cooloff_s)
    session_id = run.ready()["session_id"]

    first = run.say(DEPLOY)
    assert first["final"] == REPLY and first["recall_count"] >= 1
    baseline = first["seconds"]
    # Let turn 1's write commit first, so the connection is cut while the writer is idle.
    assert len(_wait_episodes(e2e_project.db, session_id, 1, timeout=10)) == 1

    forwarder.stop()
    down = [run.say("While it is down: " + q) for q in UNRELATED[:2]]
    for turn in down:
        assert turn["final"] == REPLY
        assert turn["recall_count"] == 0
    # Measured (driver 3.16.0rc0, in-process probe): a call on an already-open connection after the
    # server went away waits the full 2.0 s request timeout, while a new connection is refused in 1 ms.
    # So the first turn after stop() can stall until the 1.5 s recall deadline (seen in 2 of 3 runs,
    # 1.53 s against a 0.25 s baseline), which is the R-5 bounded stall; the breaker and in-flight
    # guard keep every later down turn at baseline.
    assert down[0]["seconds"] <= baseline + DEADLINE_S + MARGIN_S, down[0]
    assert down[1]["seconds"] <= baseline + MARGIN_S, (down[1]["seconds"], baseline)

    forwarder.start()
    time.sleep(cooloff_s + 0.5)
    back = run.say(recovery_note)
    assert back["final"] == REPLY and back["recall_count"] >= 1

    # Turns 2 and 3 were queued while TypeDB was down: all four must land (PLUG-02). The writer retries
    # with a backoff capped at cooloff_s (the harness sets it), so it resumes about a second after the
    # restart (the 10 s poll fails a regression to the 30 s cap). The write Backend's request timeout bounds the one
    # call still in flight on the dead connection.
    assert len(_wait_episodes(e2e_project.db, session_id, 4)) == 4
    assert run.quit()["event"] == "done"


def test_hung_typedb_stalls_once_per_cooloff_window_then_recovers(
    start, e2e_project, forwarder, recovery_note
):
    cooloff_s = 5.0
    run = start("hung", e2e_project.slug, forwarder, cooloff_s=cooloff_s)
    run.ready()

    first = run.say(DEPLOY)
    assert first["final"] == REPLY and first["recall_count"] >= 1
    baseline = first["seconds"]

    forwarder.hang()
    stalled = run.say("While it hangs: " + UNRELATED[0])
    assert stalled["final"] == REPLY and stalled["recall_count"] == 0
    # the deadline really elapsed (not vacuous), and only once
    assert stalled["seconds"] >= 1.4, stalled["seconds"]
    assert stalled["seconds"] <= baseline + DEADLINE_S + MARGIN_S, (
        stalled["seconds"],
        baseline,
    )

    for q in UNRELATED[
        1:
    ]:  # inside the cool-off window: breaker open, no added latency
        turn = run.say(q)
        assert turn["final"] == REPLY and turn["recall_count"] == 0
        assert turn["seconds"] <= baseline + MARGIN_S, (turn["seconds"], baseline)

    forwarder.stop()  # turns the hung calls into immediate errors
    forwarder.start()
    time.sleep(cooloff_s + 0.5)
    back = run.say(recovery_note)
    assert back["final"] == REPLY and back["recall_count"] >= 1
    assert run.quit()["event"] == "done"
