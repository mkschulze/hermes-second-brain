"""brain init against the live server, with test_ naming (never production names)."""

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING

from typedb_brain import cli
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.queries import SCHEMA_VERSION

pytestmark = pytest.mark.integration


def init_argv(slug):
    return [
        "init",
        slug,
        "--dim",
        "8",
        "--embedding-model",
        "test/fake-8",
        "--doc-prefix",
        "d: ",
        "--query-prefix",
        "q: ",
    ]


def test_brain_init_creates_project_and_gate_opens_it(
    driver, settings, fresh_slug, capsys
):
    assert cli.main(init_argv(fresh_slug), naming=TEST_NAMING, settings=settings) == 0
    assert capsys.readouterr().out.startswith("initialised test_")
    opened = open_project(driver, TEST_NAMING, fresh_slug, embedding=TEST_EMBEDDING)
    assert opened.schema_version == SCHEMA_VERSION


def test_second_init_is_refused_with_already_exists(settings, fresh_slug, capsys):
    argv = init_argv(fresh_slug)
    assert cli.main(argv, naming=TEST_NAMING, settings=settings) == 0
    capsys.readouterr()
    assert cli.main(argv, naming=TEST_NAMING, settings=settings) == 1
    assert "already exists" in capsys.readouterr().err
