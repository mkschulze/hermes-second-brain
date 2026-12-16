"""brain purge against the live server, test_ databases only; exports go to tmp_path (STOR-08, D-01..D-03).

VALUE is seeded past the filter into every purgeable field. The command is driven through cli.main with
a fake no-echo prompt and a scripted confirmation; stdout and stderr must never show the value.
"""

import pytest
from conftest import TEST_NAMING
from past_filter import past_the_filter, seed_incident
from secret_corpus import ANT, leaked

from typedb_brain import cli
from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import inspect_project
from typedb_brain.adapters.typedb.export import read_manifest
from typedb_brain.adapters.typedb.incident import find_matches, read_texts

pytestmark = pytest.mark.integration

VALUE = ANT
GONE = {"n_head", "n_long", "n_mid", "n_ref"}


@pytest.fixture
def seeded(repo, db, driver, project_slug, monkeypatch):
    past_the_filter(monkeypatch)
    seed_incident(repo, VALUE)
    return project_slug


def counts(db):
    return {
        t: db.read(queries.count_query(t))[0]["total"] for t in queries.COUNTED_TYPES
    }


def note_contents(db):
    rows = db.read("match $n isa note, has note_id $i, has content $c; select $i, $c;")
    return {r["i"]: r["c"] for r in rows}


def purge(settings, slug, root, capsys, *, answer=None, extra=(), value=VALUE):
    """Run brain purge; returns (exit code, stdout + stderr). input_fn defaults to the slug."""
    asked = []

    def input_fn(prompt):
        asked.append(prompt)
        return slug if answer is None else answer

    code = cli.main(
        ["purge", slug, "--export-root", str(root), *extra],
        naming=TEST_NAMING,
        settings=settings,
        secret_fn=lambda p: value,
        input_fn=input_fn,
    )
    captured = capsys.readouterr()
    assert not leaked(captured.out + captured.err, value), (
        "the value reached the terminal"
    )
    return code, captured.out, captured.err, asked


def exports_in(root):
    return sorted(root.iterdir()) if root.exists() else []


def test_purge_removes_the_value_and_rebuilds_the_database(
    driver, settings, db, seeded, tmp_path, capsys
):
    slug = seeded
    before = note_contents(db)
    root = tmp_path / "exports"

    code, out, err, asked = purge(settings, slug, root, capsys)

    assert code == 0, err
    assert len(asked) == 1
    meta = inspect_project(driver, TEST_NAMING, slug)
    assert meta.schema_version == queries.SCHEMA_VERSION
    assert find_matches(driver, meta, VALUE).empty
    assert not any(
        VALUE.casefold() in r.text.casefold() for r in read_texts(driver, meta)
    )
    after = note_contents(db)
    assert set(after) == set(before) - GONE
    assert all(after[i] == before[i] for i in after)  # clean notes keep their text
    assert "4 notes, 1 transcript, 1 concept, 3 fields" in out
    assert "1 older note" in out
    (export_dir,) = exports_in(root)
    read_manifest(export_dir)
    assert str(export_dir) in out
