"""brain export and brain restore against the live server, with test_ naming only; exports go to tmp_path."""

import json
import stat
import uuid

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch
from populate import populate

from typedb_brain import cli
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.export import count_instances
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.queries import COUNTED_TYPES
from typedb_brain.core.boundary import threshold_literal
from typedb_brain.core.project import NamePolicy

pytestmark = pytest.mark.integration

QUERY_VECTOR = [0.5, -0.25, 0.75, 0.1, -0.6, 0.3, 0.2, -0.4]
SEARCH = (
    'given $q: vector(8,"float32"); '
    f"match let $e,$s in cosine_similarity_search(embedding,$q,{threshold_literal(-1.0)}); "
    "$n isa note, has embedding $e, has note_id $i; select $i,$s; sort $s desc; limit 10;"
)


@pytest.fixture
def populated(repo, secret_filter, project_slug):
    populate(repo, secret_filter)
    return project_slug


@pytest.fixture
def target_slug(driver):
    """A slug for a restore target; its database is deleted afterwards (test_ names only)."""
    slug = "t" + uuid.uuid4().hex
    name = TEST_NAMING.db_name(slug)
    assert name.startswith("test_")
    yield slug
    if driver.databases.contains(name):
        driver.databases.get(name).delete()


def run(settings, *argv):
    return cli.main(list(argv), naming=TEST_NAMING, settings=settings)


def export_dir_of(root):
    (only,) = list(root.iterdir())
    return only


def ranking(driver, slug):
    db = Scratch(driver, TEST_NAMING.db_name(slug))
    return [(r["i"], r["s"]) for r in db.read(SEARCH, [{"q": QUERY_VECTOR}])]


def counts_of(driver, slug):
    return count_instances(driver, TEST_NAMING.db_name(slug))


def assert_same_search(driver, source, restored):
    a, b = ranking(driver, source), ranking(driver, restored)
    assert len(a) == 10
    assert [i for i, _ in a] == [i for i, _ in b]
    assert all(abs(x - y) < 1e-9 for (_, x), (_, y) in zip(a, b, strict=True))


def test_export_writes_a_private_checksummed_directory(
    driver, settings, populated, tmp_path
):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    out = export_dir_of(tmp_path)
    assert out.name.startswith(TEST_NAMING.db_name(populated) + "-")
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    names = sorted(p.name for p in out.iterdir())
    assert names == ["data.typedb", "manifest.json", "schema.typeql"]
    for p in out.iterdir():
        assert stat.S_IMODE(p.stat().st_mode) == 0o600, p.name
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["counts"] == counts_of(driver, populated)
    assert all(manifest["counts"][t] > 0 for t in COUNTED_TYPES)
    assert manifest["server"]["version"] == "3.16.0-rc1"
    assert manifest["image"].startswith("typedb/typedb:3.16.0-rc1")
    assert manifest["digest"].startswith("sha256:")
    assert manifest["schema_version"] == 1
    assert manifest["embedding"]["dim"] == 8
    assert sorted(manifest["files"]) == ["data.typedb", "schema.typeql"]


def test_export_never_reuses_a_directory(settings, populated, tmp_path):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    assert len(list(tmp_path.iterdir())) == 2


def test_native_round_trip_keeps_counts_and_ranking(
    driver, settings, populated, target_slug, tmp_path
):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    out = export_dir_of(tmp_path)
    assert run(settings, "restore", target_slug, "--from", str(out)) == 0
    assert counts_of(driver, target_slug) == counts_of(driver, populated)
    assert_same_search(driver, populated, target_slug)
    open_project(driver, TEST_NAMING, target_slug, embedding=TEST_EMBEDDING)


def test_restore_onto_an_existing_project_is_refused(
    driver, settings, populated, tmp_path, capsys
):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    before = counts_of(driver, populated)
    capsys.readouterr()
    assert (
        run(settings, "restore", populated, "--from", str(export_dir_of(tmp_path))) == 1
    )
    assert "already exists" in capsys.readouterr().err
    assert counts_of(driver, populated) == before


def test_flipped_byte_is_caught_before_anything_is_created(
    driver, settings, populated, target_slug, tmp_path, capsys
):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    data = export_dir_of(tmp_path) / "data.typedb"
    raw = bytearray(data.read_bytes())
    raw[len(raw) // 2] ^= 0x01
    data.write_bytes(raw)
    capsys.readouterr()
    assert run(settings, "restore", target_slug, "--from", str(data.parent)) == 1
    assert "sha256" in capsys.readouterr().err
    assert not driver.databases.contains(TEST_NAMING.db_name(target_slug))


def test_manifest_that_omits_a_needed_file_is_refused(
    driver, settings, populated, target_slug, tmp_path, capsys
):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    out = export_dir_of(tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    del manifest["files"]["data.typedb"]
    (out / "manifest.json").write_text(json.dumps(manifest))
    capsys.readouterr()
    assert run(settings, "restore", target_slug, "--from", str(out)) == 1
    assert "data.typedb" in capsys.readouterr().err
    assert not driver.databases.contains(TEST_NAMING.db_name(target_slug))


def test_export_of_a_missing_project_is_refused(settings, fresh_slug, tmp_path, capsys):
    assert run(settings, "export", fresh_slug, "--out", str(tmp_path)) == 1
    assert "does not exist" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_export_needs_a_slug_or_all(settings, tmp_path):
    with pytest.raises(SystemExit):
        run(settings, "export", "--out", str(tmp_path))
    with pytest.raises(SystemExit):
        run(settings, "export", "some", "--all", "--out", str(tmp_path))


def test_the_brain_user_can_list_databases(driver, project_slug):
    assert TEST_NAMING.db_name(project_slug) in [d.name for d in driver.databases.all()]


def test_export_all_covers_exactly_the_projects_of_the_naming_prefix(
    driver, settings, tmp_path, capsys
):
    naming = NamePolicy("test_" + uuid.uuid4().hex[:10] + "_")
    slugs = ["a" + uuid.uuid4().hex[:8], "b" + uuid.uuid4().hex[:8]]
    try:
        assert (
            cli.main(
                ["export", "--all", "--out", str(tmp_path)],
                naming=naming,
                settings=settings,
            )
            == 0
        )
        assert "no projects found" in capsys.readouterr().out
        for slug in slugs:
            create_project_db(driver, naming, slug, TEST_EMBEDDING)
        assert (
            cli.main(
                ["export", "--all", "--out", str(tmp_path)],
                naming=naming,
                settings=settings,
            )
            == 0
        )
        assert sorted(p.name.split("-")[0] for p in tmp_path.iterdir()) == sorted(
            naming.db_name(s) for s in slugs
        )
    finally:
        for slug in slugs:
            name = naming.db_name(slug)
            assert name.startswith("test_")
            if driver.databases.contains(name):
                driver.databases.get(name).delete()
