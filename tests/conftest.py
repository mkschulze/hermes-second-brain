"""Shared fixtures: settings, driver, scratch database. Integration tests error, never skip."""

import subprocess
import uuid
from pathlib import Path

import pytest
from typedb.driver import TransactionType

from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.project import EmbeddingConfig, NamePolicy
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.infra.provision import read_env_file
from typedb_brain.infra.settings import Settings, SettingsError, connect

TEST_DB_PREFIX = "test_"
TEST_NAMING = NamePolicy(TEST_DB_PREFIX)
TEST_EMBEDDING = EmbeddingConfig(
    model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)
_ROOT = Path(__file__).resolve().parents[1]
_START_HINT = "start the server with scripts/brain-up and run: uv run --env-file .env pytest -m integration"


def _env_file() -> Path:
    """The repo-root env file; a git worktree (parallel executors) has none, so use the main checkout's."""
    local = _ROOT / ".env"
    if local.exists():
        return local
    out = subprocess.run(
        [
            "git",
            "-C",
            str(_ROOT),
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    common = (
        Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None
    )
    return common.parent / ".env" if common and common.name == ".git" else local


def pytest_addoption(parser):
    parser.addoption(
        "--load-brain-env",
        action="store_true",
        help="read TYPEDB_BRAIN_* from the repo-root env file (same as uv run --env-file)",
    )


class Scratch:
    """One throwaway database; every helper opens its own short transaction."""

    def __init__(self, driver, name: str):
        self.driver = driver
        self.name = name

    def define(self, schema: str) -> None:
        with self.driver.transaction(self.name, TransactionType.SCHEMA) as tx:
            tx.query(schema).resolve()
            tx.commit()

    def write(self, query: str, rows=None) -> None:
        with self.driver.transaction(self.name, TransactionType.WRITE) as tx:
            tx.query(query, given_rows=rows).resolve()
            tx.commit()

    def read(self, query: str, rows=None) -> list[dict]:
        with self.driver.transaction(self.name, TransactionType.READ) as tx:
            answer = tx.query(query, given_rows=rows).resolve()
            out = []
            for row in answer.as_concept_rows():
                item = {}
                for col in row.column_names():
                    concept = row.get(col)
                    if concept is None:
                        item[col] = None
                    elif concept.is_attribute():
                        item[col] = concept.as_attribute().get_value()
                    else:
                        item[col] = concept.try_get_value()
                out.append(item)
            return out


@pytest.fixture(scope="session")
def settings(request) -> Settings:
    try:
        if request.config.getoption("--load-brain-env"):
            return Settings.from_env(read_env_file(_env_file()))
        return Settings.from_env()
    except SettingsError as e:
        pytest.fail(f"{e}; {_START_HINT}", pytrace=False)


@pytest.fixture(scope="session")
def driver(settings):
    try:
        d = connect(settings, timeout_ms=20_000)
        d.server_version()  # force a round trip
    except Exception as e:  # noqa: BLE001 - any failure here means "server unusable"
        pytest.fail(
            f"cannot use TypeDB at {settings.address} as {settings.username}: "
            f"{type(e).__name__}: {e}; {_START_HINT}",
            pytrace=False,
        )
    yield d
    d.close()


@pytest.fixture
def scratch(driver):
    # No sweep of existing databases: it would delete a concurrent run's live ones.
    name = TEST_DB_PREFIX + uuid.uuid4().hex
    assert name.startswith(TEST_DB_PREFIX)
    driver.databases.create(name)
    try:
        yield Scratch(driver, name)
    finally:
        if name.startswith(TEST_DB_PREFIX) and driver.databases.contains(name):
            driver.databases.get(name).delete()


@pytest.fixture
def fresh_slug(driver):
    """A new project slug; its test_ database is deleted afterwards if it exists."""
    slug = "t" + uuid.uuid4().hex
    yield slug
    name = TEST_NAMING.db_name(slug)
    assert name.startswith(TEST_DB_PREFIX)
    if driver.databases.contains(name):
        driver.databases.get(name).delete()


@pytest.fixture
def project_slug(driver, fresh_slug):
    """A slug whose project database exists with schema v1 and TEST_EMBEDDING."""
    create_project_db(driver, TEST_NAMING, fresh_slug, TEST_EMBEDDING)
    return fresh_slug


@pytest.fixture
def secret_filter():
    """Local layer only and no environment values, so the test machine's environment changes nothing."""
    return SecretFilter(exact_values=tuple)


@pytest.fixture
def repo(driver, project_slug):
    return Repository(
        driver,
        open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING),
    )


@pytest.fixture
def db(driver, project_slug):
    """Raw read/write access to the project database of the repo fixture."""
    return Scratch(driver, TEST_NAMING.db_name(project_slug))
