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
from typedb_brain.adapters.typedb.errors import RestoreFailed
from typedb_brain.adapters.typedb.export import read_manifest
from typedb_brain.adapters.typedb.incident import find_matches, read_texts
from typedb_brain.cli import purge as purge_cmd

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


def test_a_copy_purge_cannot_rewrite_stops_before_the_prompt(
    settings, db, repo, seeded, tmp_path, capsys
):
    assert repo.add_session("s-" + VALUE)
    before, contents = counts(db), note_contents(db)
    root = tmp_path / "exports"

    code, _, err, asked = purge(settings, seeded, root, capsys)

    assert code == 1
    assert asked == []  # never asked for the slug
    assert "session.session_id" in err and "nothing was changed" in err
    assert counts(db) == before and note_contents(db) == contents
    assert exports_in(root) == []


def test_a_wrong_slug_cancels_and_changes_nothing(
    settings, db, seeded, tmp_path, capsys
):
    before, contents = counts(db), note_contents(db)
    root = tmp_path / "exports"

    code, _, err, asked = purge(settings, seeded, root, capsys, answer="wrong")

    assert code == 1 and len(asked) == 1
    assert "purge cancelled" in err
    assert counts(db) == before and note_contents(db) == contents
    assert exports_in(root) == []


def test_a_second_purge_finds_nothing_and_rebuild_forces_the_cycle(
    driver, settings, db, seeded, tmp_path, capsys
):
    root = tmp_path / "exports"
    assert purge(settings, seeded, root, capsys)[0] == 0
    after = counts(db)

    code, out, _, asked = purge(settings, seeded, root, capsys)
    assert code == 0 and asked == []
    assert "nothing found" in out
    assert len(exports_in(root)) == 1 and counts(db) == after

    code, _, err, asked = purge(settings, seeded, root, capsys, extra=("--rebuild",))
    assert code == 0, err
    assert len(asked) == 1  # still asks for the slug
    assert len(exports_in(root)) == 2 and counts(db) == after
    inspect_project(driver, TEST_NAMING, seeded)  # the database opens


def test_a_clean_export_that_still_holds_the_value_is_removed_and_nothing_dropped(
    settings, db, seeded, tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(purge_cmd, "purge_in_place", lambda *a, **k: None)
    contents = note_contents(db)
    root = tmp_path / "exports"

    code, _, err, _ = purge(settings, seeded, root, capsys)

    assert code == 1
    assert "still in the export" in err
    assert exports_in(root) == []
    assert note_contents(db) == contents  # the database was not dropped


def test_a_failed_restore_keeps_the_clean_export_and_the_printed_command_restores(
    settings, db, seeded, tmp_path, capsys, monkeypatch
):
    expected = len(note_contents(db)) - len(GONE)
    root = tmp_path / "exports"

    def fail(*a, **k):
        raise RestoreFailed("import failed (test)")

    monkeypatch.setattr(purge_cmd, "restore_project_db", fail)
    code, _, err, _ = purge(settings, seeded, root, capsys)

    assert code == 1
    (export_dir,) = exports_in(root)
    assert f"brain restore {seeded} --from {export_dir}" in err
    read_manifest(export_dir)
    monkeypatch.undo()

    restored = cli.main(
        ["restore", seeded, "--from", str(export_dir)],
        naming=TEST_NAMING,
        settings=settings,
    )
    capsys.readouterr()
    assert restored == 0
    assert len(note_contents(db)) == expected


def test_a_failed_drop_keeps_the_database_and_names_the_way_on(
    driver, settings, db, seeded, tmp_path, capsys, monkeypatch
):
    def boom(*a, **k):
        raise RuntimeError("driver echoed " + VALUE)

    monkeypatch.setattr(purge_cmd, "drop_project_db", boom)
    root = tmp_path / "exports"

    code, _, err, _ = purge(settings, seeded, root, capsys)

    assert code == 1
    assert "failed (RuntimeError)" in err
    assert f"brain purge {seeded} --rebuild" in err
    (export_dir,) = exports_in(root)
    assert str(export_dir) in err
    meta = inspect_project(driver, TEST_NAMING, seeded)
    assert find_matches(driver, meta, VALUE).empty  # the in-place delete is done
