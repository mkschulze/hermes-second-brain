import pytest

from typedb_brain.adapters.typedb.queries import (
    SCHEMA_VERSION,
    Migration,
    load_migrations,
)


def _dir(tmp_path, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    return tmp_path


@pytest.mark.parametrize(
    "files",
    [
        {"0001_a.tql": "define", "0003_c.tql": "define"},
        {"0001_a.tql": "define", "0002_a.tql": "define", "0002_b.tql": "define"},
        {"2_x.tql": "define"},
        {"0001_a.tql": "define", "0002-x.tql": "define"},
        {"0001_a.tql": "define", "0002_x.tql": "define __EMBEDDING_DIM__"},
        {"0002_x.tql": "define"},
    ],
)
def test_malformed_sets_are_refused(tmp_path, files):
    with pytest.raises(ValueError):
        load_migrations(_dir(tmp_path, files))


def test_slot_is_allowed_in_migration_one(tmp_path):
    got = load_migrations(_dir(tmp_path, {"0001_a.tql": "__EMBEDDING_DIM__"}))
    assert got == [Migration(1, "a", "__EMBEDDING_DIM__")]


def test_package_ships_migrations_one_to_three():
    got = load_migrations()
    assert [(m.version, m.name) for m in got] == [
        (1, "initial"),
        (2, "recall_policy"),
        (3, "extraction"),
    ]
    assert SCHEMA_VERSION == 3
