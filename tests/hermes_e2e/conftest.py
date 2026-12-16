"""E2E tier: a real Hermes AIAgent in the .hermes-ref venv against a fixture LLM, a test_ database and the cached model.

Nothing here downloads a model, controls a container or touches the user's ~/.hermes: the agent runs with
HOME and HERMES_HOME under tmp_path and a minimal environment.
"""

import datetime as dtm
import json
import os
import queue
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import TEST_DB_PREFIX, TEST_NAMING, Scratch
from hermes_ref import ref_dir, ref_python
from tcp_forwarder import Forwarder

from hermes_e2e.fixture_llm import FixtureLLM
from typedb_brain.adapters.embedder import default_model_dir, select_embedder
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.identifiers import NoteKind, Origin
from typedb_brain.core.project import DEFAULT_EMBEDDING
from typedb_brain.core.secrets import SecretFilter

_SRC = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"
_DRIVER = Path(__file__).resolve().parent / "drive_agent.py"
NOTE_A = "Deploy the brain database with scripts/brain-up; it starts the TypeDB server on 127.0.0.1:1760."
NOTE_B = "The brain embeds notes with the google/embeddinggemma-300m model cached under ~/.local/share/typedb_brain/models."
_EPISODES = (
    "match $e isa episode, has episode_id $i, has transcript $t; "
    "$s isa session, has session_id $sid; session_episode (session: $s, episode: $e); "
    "select $i, $t, $sid;"
)


def pytest_collection_modifyitems(items):
    for item in items:
        if Path(item.fspath).parent == Path(__file__).resolve().parent:
            item.add_marker(pytest.mark.hermes_e2e)


@pytest.fixture(scope="session")
def hermes_venv_python() -> Path:
    py = ref_python(ref_dir())
    if not py.exists():
        pytest.fail(f"{py} is missing: run scripts/hermes-ref-up --venv", pytrace=False)
    return py


@pytest.fixture(scope="session")
def model_dir() -> Path:
    return Path(os.environ.get("TYPEDB_BRAIN_MODEL_DIR") or default_model_dir())


@pytest.fixture(scope="session")
def gemma(model_dir):
    """The cached embedding model; loading never downloads, so a missing model fails the run."""
    embedder = select_embedder(DEFAULT_EMBEDDING, cache_dir=model_dir)
    if not embedder.load():
        pytest.fail(
            f"embedding model not cached in {model_dir}: fetch it once with: uv run python -m eval.models fetch",
            pytrace=False,
        )
    return embedder


@pytest.fixture
def e2e_project(driver, fresh_slug, gemma):
    """A test_ project database with two embedded notes; note A answers the deploy question."""
    create_project_db(driver, TEST_NAMING, fresh_slug, DEFAULT_EMBEDDING)
    db_name = TEST_NAMING.db_name(fresh_slug)
    assert db_name.startswith(TEST_DB_PREFIX)
    repo = Repository(
        driver,
        open_project(driver, TEST_NAMING, fresh_slug, embedding=DEFAULT_EMBEDDING),
    )
    clean = SecretFilter(exact_values=tuple)
    when = dtm.datetime(2026, 12, 1, tzinfo=dtm.UTC)
    for note_id, text in (("e2e-deploy", NOTE_A), ("e2e-model", NOTE_B)):
        c = clean.clean(text)
        repo.add_note(
            note_id,
            NoteKind.PROJECT_FACT,
            c,
            valid_from=when,
            origin=Origin.USER,
            embedding=gemma.embed_documents([c])[0],
        )
    return SimpleNamespace(
        slug=fresh_slug,
        db_name=db_name,
        deploy_id="e2e-deploy",
        model_id="e2e-model",
        db=Scratch(driver, db_name),
    )


@pytest.fixture(autouse=True)
def _drop_scratch_env(tmp_path):
    """pytest keeps the last tmp_path trees: no .env with the brain password may outlive its test (H-2)."""
    yield
    for env in tmp_path.rglob(".env"):
        env.unlink(missing_ok=True)


@pytest.fixture
def llm():
    server = FixtureLLM()
    yield server
    server.stop()


@pytest.fixture
def forwarder(settings):
    host, _, port = settings.address.rpartition(":")
    fwd = Forwarder(host, int(port))
    fwd.start()
    yield fwd
    fwd.stop()


def make_home(
    tmp_path: Path,
    *,
    project: str | None,
    settings,
    address: str,
    model_dir: Path,
    extraction: dict | None = None,
) -> Path:
    """A scratch HERMES_HOME: the plugin symlinked in, memory.provider set, credentials in a 0600 .env.

    extraction None switches memory.extraction off, so no earlier E2E test ever asks a model for anything;
    a dict ({"base_url": ...}) switches it on and routes auxiliary.typedb_brain_extraction to that server.
    Calling it again for the same tmp_path reuses the home (its plugin-data and spool survive).
    """
    # the password written below belongs to the local brain server and goes only to loopback (H-2)
    assert settings.address == "127.0.0.1:1760", settings.address
    assert address.startswith("127.0.0.1:"), address
    home = tmp_path / "hermes-home"
    (home / "plugins").mkdir(parents=True, exist_ok=True)
    if not (home / "plugins" / "typedb_brain").is_symlink():
        (home / "plugins" / "typedb_brain").symlink_to(_SRC)
    memory = {"provider": "typedb_brain", "extraction": extraction is not None}
    if project is not None:
        memory["project"] = project
    config = {"memory": memory}
    if extraction is not None:
        config["auxiliary"] = {
            "typedb_brain_extraction": {
                "provider": "custom",
                "base_url": extraction["base_url"],
                "api_key": "fixture",
                "model": "fixture-extraction",
            }
        }
    (home / "config.yaml").write_text(json.dumps(config))  # JSON is YAML
    env = home / ".env"
    env.touch(mode=0o600)
    env.write_text(
        f"TYPEDB_BRAIN_ADDRESS={address}\n"
        f"TYPEDB_BRAIN_USERNAME={settings.username}\n"
        f"TYPEDB_BRAIN_PASSWORD={settings.password}\n"
        f"TYPEDB_BRAIN_MODEL_DIR={model_dir}\n"
    )
    return home


class AgentRun:
    """One drive_agent.py subprocess; say() and quit() return the parsed event lines."""

    def __init__(
        self,
        python: Path,
        tmp_path: Path,
        home: Path,
        llm_url: str,
        *,
        platform: str = "cli",
        cooloff_s: float = 2.0,
        session_end: bool = False,
    ):
        (tmp_path / "home").mkdir(exist_ok=True)
        config = tmp_path / "agent.json"
        config.write_text(
            json.dumps(
                {
                    "base_url": llm_url,
                    "platform": platform,
                    "db_prefix": TEST_DB_PREFIX,
                    "cooloff_s": cooloff_s,
                    "session_end": session_end,
                    "ready_timeout_s": 120,
                }
            )
        )
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path / "home"),
            "HERMES_HOME": str(home),
        }
        assert Path(env["HERMES_HOME"]).resolve().is_relative_to(tmp_path.resolve())
        self._proc = subprocess.Popen(
            [str(python), "-I", str(_DRIVER), str(config)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            cwd=tmp_path,
        )
        self.output: list[str] = []
        self._events: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self._proc.stdout:
            self.output.append(line)
            if line.startswith('{"event"'):
                self._events.put(json.loads(line))
        self._events.put(None)

    @property
    def text(self) -> str:
        return "".join(self.output)

    def _next(self, kind: str, timeout: float) -> dict:
        try:
            event = self._events.get(timeout=timeout)
        except queue.Empty:
            pytest.fail(
                f"no {kind} event in {timeout}s; output:\n{self.text}", pytrace=False
            )
        if event is None or event["event"] != kind:
            pytest.fail(
                f"expected a {kind} event, got {event}; output:\n{self.text}",
                pytrace=False,
            )
        return event

    def ready(self, timeout: float = 180) -> dict:
        return self._next("ready", timeout)

    def say(self, text: str, timeout: float = 60) -> dict:
        self._proc.stdin.write(json.dumps({"say": text}) + "\n")
        self._proc.stdin.flush()
        return self._next("turn", timeout)

    def quit(self, timeout: float = 60) -> dict:
        self._proc.stdin.write(json.dumps({"quit": True}) + "\n")
        self._proc.stdin.flush()
        done = self._next("done", timeout)
        self._proc.wait(timeout=30)
        return done

    def kill(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait()


@pytest.fixture
def agent_run(hermes_venv_python, tmp_path, settings, model_dir, llm):
    """start(project, forwarder, platform=..., extraction=False, session_end=False) -> AgentRun; killed on teardown.

    extraction=True turns memory.extraction on and routes the extraction task to the fixture LLM;
    session_end=True ends the session with agent.shutdown_memory_provider (on_session_end, then shutdown).
    """
    runs: list[AgentRun] = []

    def start(
        project,
        fwd,
        *,
        platform: str = "cli",
        cooloff_s: float = 2.0,
        extraction: bool = False,
        session_end: bool = False,
    ) -> AgentRun:
        home = make_home(
            tmp_path,
            project=project,
            settings=settings,
            address=f"127.0.0.1:{fwd.port}",
            model_dir=model_dir,
            extraction={"base_url": llm.url} if extraction else None,
        )
        run = AgentRun(
            hermes_venv_python,
            tmp_path,
            home,
            llm.url,
            platform=platform,
            cooloff_s=cooloff_s,
            session_end=session_end,
        )
        runs.append(run)
        return run

    yield start
    for run in runs:
        run.kill()


def episodes(db: Scratch) -> list[dict]:
    """Every stored episode: id, transcript, session id."""
    return db.read(_EPISODES)
