"""brain export and brain restore against the live server, with test_ naming only; exports go to tmp_path."""

import datetime as dtm
import hashlib
import json
import stat
import uuid

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch
from populate import populate
from secret_corpus import ANT, leaked

from typedb_brain import cli
from typedb_brain.adapters.typedb import export
from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.errors import ExportFailed, RestoreFailed
from typedb_brain.adapters.typedb.export import (
    count_instances,
    export_project,
    load_jsonl,
)
from typedb_brain.adapters.typedb.lifecycle import (
    create_project_db,
    restore_project_db,
)
from typedb_brain.adapters.typedb.queries import COUNTED_TYPES, SCHEMA_VERSION
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.adapters.typedb.values import parse_server_datetime
from typedb_brain.core.boundary import threshold_literal
from typedb_brain.core.identifiers import EvidenceRole, NoteKind, Origin, SourceKind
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


RECALLABLE = "match $n isa note, has note_id $i; let $r in is_recallable($n); $r is $n; select $i;"


def recallable_ids(driver, slug):
    db = Scratch(driver, TEST_NAMING.db_name(slug))
    return {r["i"] for r in db.read(RECALLABLE)}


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
    assert names == ["data.jsonl", "data.typedb", "manifest.json", "schema.typeql"]
    for p in out.iterdir():
        assert stat.S_IMODE(p.stat().st_mode) == 0o600, p.name
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["counts"] == counts_of(driver, populated)
    assert all(manifest["counts"][t] > 0 for t in COUNTED_TYPES)
    assert manifest["server"]["version"] == "3.16.0-rc1"
    assert manifest["image"].startswith("typedb/typedb:3.16.0-rc1")
    assert manifest["digest"].startswith("sha256:")
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["embedding"]["dim"] == 8
    assert sorted(manifest["files"]) == ["data.jsonl", "data.typedb", "schema.typeql"]


def test_manifest_provenance_does_not_depend_on_the_current_directory(
    settings, populated, tmp_path, monkeypatch
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(
        elsewhere
    )  # WR-05: versions.toml is found relative to the package
    root = tmp_path / "exports"
    assert run(settings, "export", populated, "--out", str(root)) == 0
    manifest = json.loads((export_dir_of(root) / "manifest.json").read_text())
    assert manifest["image"].startswith("typedb/typedb:3.16.0-rc1")
    assert manifest["digest"].startswith("sha256:")


@pytest.mark.parametrize(
    "text",
    [None, "[driver]\nversion = '1'\n", "[server]\nimage = 'x'\n", "not = toml ["],
)
def test_unusable_pin_file_fails_before_anything_is_written(
    driver, populated, tmp_path, text
):
    pin_file = tmp_path / "versions.toml"
    if text is not None:
        pin_file.write_text(text)
    root = tmp_path / "exports"
    with pytest.raises(ExportFailed, match="versions.toml"):
        export_project(driver, TEST_NAMING, populated, root=root, pin_file=pin_file)
    assert not root.exists() or list(root.iterdir()) == []


def test_failed_export_removes_its_partial_directory(
    driver, populated, tmp_path, monkeypatch
):
    def boom(*a, **k):
        raise RuntimeError("secret-looking driver text")

    monkeypatch.setattr(export, "_write_jsonl", boom)
    with pytest.raises(ExportFailed, match=r"failed \(RuntimeError\)") as e:
        export_project(driver, TEST_NAMING, populated, root=tmp_path)
    assert "secret-looking" not in str(e.value)
    assert (
        list(tmp_path.iterdir()) == []
    )  # the native files written before the failure are gone


def test_failed_export_names_the_directory_when_it_cannot_remove_it(
    driver, populated, tmp_path, monkeypatch
):
    monkeypatch.setattr(export, "_write_jsonl", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(
        export.shutil, "rmtree", lambda p: (_ for _ in ()).throw(OSError)
    )
    with pytest.raises(ExportFailed) as e:
        export_project(driver, TEST_NAMING, populated, root=tmp_path)
    [leftover] = tmp_path.iterdir()
    assert str(leftover) in str(e.value)
    assert "plaintext" in str(e.value)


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
    assert (
        recallable_ids(driver, target_slug)
        == recallable_ids(driver, populated)
        != set()
    )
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


def test_malformed_manifest_is_refused_before_anything_is_created(
    driver, settings, populated, target_slug, tmp_path, capsys
):
    assert run(settings, "export", populated, "--out", str(tmp_path)) == 0
    out = export_dir_of(tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    # file hashes stay valid: the manifest itself is unhashed
    manifest["counts"] = [1, 2]
    (out / "manifest.json").write_text(json.dumps(manifest))
    capsys.readouterr()
    assert run(settings, "restore", target_slug, "--from", str(out)) == 1
    assert "not a valid export manifest" in capsys.readouterr().err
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


# --- JSONL (Task 2) ---


def test_parse_server_datetime():
    assert parse_server_datetime("2026-12-13T12:30:45.123456000") == dtm.datetime(
        2026, 12, 13, 12, 30, 45, 123456, tzinfo=dtm.UTC
    )
    assert parse_server_datetime("2026-12-13T12:30:45.123456789").microsecond == 123456
    assert parse_server_datetime("2026-12-13T12:30:45").microsecond == 0
    for bad in (
        "garbage",
        "2026-12-13",
        "2026-12-13T12:30:45Z",
        "2026-13-13T12:30:45",
        None,
    ):
        with pytest.raises(ValueError):
            parse_server_datetime(bad)


def export_of(settings, slug, root):
    assert run(settings, "export", slug, "--out", str(root)) == 0
    return export_dir_of(root)


def jsonl_lines(export_dir):
    return (export_dir / "data.jsonl").read_text().splitlines()


def test_jsonl_has_header_records_and_footer(driver, settings, populated, tmp_path):
    out = export_of(settings, populated, tmp_path)
    records = [json.loads(line) for line in jsonl_lines(out)]
    assert records[0]["rec"] == "header"
    assert records[0]["format"] == "typedb-brain-jsonl/1"
    assert records[0]["schema_version"] == SCHEMA_VERSION
    assert records[0]["embedding"]["dim"] == 8
    assert records[-1] == {"rec": "footer", "counts": counts_of(driver, populated)}
    assert {r["rec"] for r in records} == {
        "header",
        "note",
        "concept",
        "mention",
        "session",
        "episode",
        "derivation",
        "link",
        "supersession",
        "review",
        "retraction",
        "footer",
    }
    manifest = json.loads((out / "manifest.json").read_text())
    assert sorted(manifest["files"]) == ["data.jsonl", "data.typedb", "schema.typeql"]
    assert manifest["counts"] == records[-1]["counts"]
    assert stat.S_IMODE((out / "data.jsonl").stat().st_mode) == 0o600


def test_jsonl_round_trip_is_identical(
    driver, settings, populated, target_slug, tmp_path
):
    src = export_of(settings, populated, tmp_path / "a")
    argv = ["restore", target_slug, "--from", str(src), "--format", "jsonl"]
    assert run(settings, *argv) == 0
    assert counts_of(driver, target_slug) == counts_of(driver, populated)
    assert_same_search(driver, populated, target_slug)
    again = export_of(settings, target_slug, tmp_path / "b")
    # every record equal: content, bitemporal stamps, refs, last_used_at, review and retraction survive
    assert jsonl_lines(again)[1:] == jsonl_lines(src)[1:]
    assert json.loads(jsonl_lines(again)[0])["project"] == target_slug


def test_jsonl_replay_changes_nothing(
    driver, settings, populated, target_slug, tmp_path, secret_filter
):
    src = export_of(settings, populated, tmp_path)
    argv = ["restore", target_slug, "--from", str(src), "--format", "jsonl"]
    assert run(settings, *argv) == 0
    before = counts_of(driver, target_slug)
    opened = open_project(driver, TEST_NAMING, target_slug, embedding=TEST_EMBEDDING)
    footer = load_jsonl(Repository(driver, opened), src / "data.jsonl", secret_filter)
    assert footer == before == counts_of(driver, target_slug)


HEADER = {
    "rec": "header",
    "format": "typedb-brain-jsonl/1",
    "schema_version": SCHEMA_VERSION,
    "embedding": {},
}
NOTE = {
    "rec": "note",
    "kind": "project_fact",
    "attrs": {
        "note_id": "x1",
        "content": "plain",
        "valid_from": "2026-12-01T10:00:00.000000000",
        "recorded_at": "2026-12-01T10:00:01.000000000",
        "origin": "import",
    },
}
FOOTER = {"rec": "footer", "counts": {}}


def crafted(tmp_path, *records, raw=()):
    path = tmp_path / "crafted.jsonl"
    path.write_text("\n".join([*map(json.dumps, records), *raw]) + "\n")
    return path


def note_with(**changes):
    note = json.loads(json.dumps(NOTE))
    for key, value in changes.items():
        (note["attrs"] if key in note["attrs"] else note)[key] = value
    return note


@pytest.mark.parametrize(
    "records",
    [
        [HEADER, note_with(kind="admin; delete"), FOOTER],
        [HEADER, note_with(origin="root"), FOOTER],
        [HEADER, {"rec": "drop_database"}, FOOTER],
        [HEADER, note_with(note_id="bad id!"), FOOTER],
        [HEADER, note_with(valid_from="yesterday"), FOOTER],
        [HEADER, NOTE],
        [HEADER, FOOTER, NOTE],
        [{**HEADER, "format": "other/9"}, FOOTER],
    ],
    ids=[
        "kind",
        "origin",
        "unknown-rec",
        "id",
        "datetime",
        "no-footer",
        "after-footer",
        "format",
    ],
)
def test_crafted_files_are_refused(repo, secret_filter, tmp_path, records):
    with pytest.raises(RestoreFailed):
        load_jsonl(repo, crafted(tmp_path, *records), secret_filter)


def test_invalid_json_line_is_refused(repo, secret_filter, tmp_path):
    path = crafted(tmp_path, HEADER, raw=["{not json"])
    with pytest.raises(RestoreFailed, match="line 2"):
        load_jsonl(repo, path, secret_filter)


def test_a_secret_in_an_imported_note_is_masked(repo, db, secret_filter, tmp_path):
    path = crafted(tmp_path, HEADER, note_with(content=f"key {ANT} here"), FOOTER)
    load_jsonl(repo, path, secret_filter)
    rows = db.read(
        "given $i: string; match $n isa note, has note_id == $i, has content $c; select $c;",
        [{"i": "x1"}],
    )
    assert len(rows) == 1
    assert not leaked(rows[0]["c"], ANT)
    assert "key" in rows[0]["c"]


def test_other_schema_version_is_refused_and_creates_nothing(
    driver, settings, populated, target_slug, tmp_path
):
    out = export_of(settings, populated, tmp_path)
    lines = jsonl_lines(out)
    header = json.loads(lines[0])
    header["schema_version"] = 99
    lines[0] = json.dumps(header)
    (out / "data.jsonl").write_text("\n".join(lines) + "\n")
    manifest = json.loads((out / "manifest.json").read_text())
    sha = hashlib.sha256((out / "data.jsonl").read_bytes()).hexdigest()
    manifest["files"]["data.jsonl"] = sha
    (out / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(RestoreFailed, match="schema_version 99"):
        restore_project_db(driver, TEST_NAMING, target_slug, out, fmt="jsonl")
    assert not driver.databases.contains(TEST_NAMING.db_name(target_slug))


def test_jsonl_restore_compares_against_the_manifest_counts(
    driver, settings, populated, target_slug, tmp_path
):
    out = export_of(settings, populated, tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    manifest["counts"]["concept"] += (
        1  # the footer of data.jsonl still agrees with the data
    )
    (out / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(RestoreFailed, match="differs from the export in: concept"):
        restore_project_db(driver, TEST_NAMING, target_slug, out, fmt="jsonl")


def test_unknown_restore_format_is_refused(driver, target_slug, tmp_path):
    with pytest.raises(ValueError):
        restore_project_db(driver, TEST_NAMING, target_slug, tmp_path, fmt="zip")


@pytest.mark.parametrize("fmt", [[], ["--format", "jsonl"]], ids=["native", "jsonl"])
def test_retracted_note_and_evidence_role_survive_restore(
    driver, settings, repo, db, project_slug, target_slug, secret_filter, tmp_path, fmt
):
    original = secret_filter.clean("original text before the retraction")
    at = dtm.datetime(2026, 12, 14, 9, 0, tzinfo=dtm.UTC)
    repo.add_session("s1", recorded_at=at)
    repo.add_note(
        "r1",
        NoteKind.PROJECT_FACT,
        original,
        valid_from=at,
        origin=Origin.USER,
        embedding=QUERY_VECTOR,
        recorded_at=at,
    )
    repo.add_derivation(
        "r1",
        source_kind=SourceKind.SESSION,
        source_id="s1",
        evidence_role=EvidenceRole.USER,
    )
    assert repo.retract("r1", retracted_by="u1", reason=secret_filter.clean("wrong"))
    src = export_of(settings, project_slug, tmp_path)
    assert run(settings, "restore", target_slug, "--from", str(src), *fmt) == 0
    assert counts_of(driver, target_slug) == counts_of(driver, project_slug)
    got = Scratch(driver, TEST_NAMING.db_name(target_slug))
    [row] = got.read(
        "match $n isa note, has note_id 'r1', has content $c, has content_hash $h; select $c,$h;"
    )
    assert row["c"] == "[retracted]"
    assert row["h"] == hashlib.sha256(original.encode("utf-8")).hexdigest()
    assert got.read(
        "match $n isa note, has note_id 'r1'; not { $n has embedding $e; }; select $n;"
    )
    assert (
        len(
            got.read(
                "match $r isa retraction, links (note: $n); $n has note_id 'r1'; select $r;"
            )
        )
        == 1
    )
    [row] = got.read(
        "match $d isa derivation, has evidence_role $e, links (note: $n); "
        "$n has note_id 'r1'; select $e;"
    )
    assert row["e"] == "user"
    # the retraction still blocks resurrection: the id exists, so a re-add writes nothing
    restored = Repository(
        driver, open_project(driver, TEST_NAMING, target_slug, embedding=TEST_EMBEDDING)
    )
    assert not restored.add_note(
        "r1",
        NoteKind.PROJECT_FACT,
        original,
        valid_from=at,
        origin=Origin.USER,
        recorded_at=at,
    )
