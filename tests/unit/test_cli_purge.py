"""brain purge without a server: input refusal, masking, file scan, error printing (D-01, A-3)."""

import json
from types import SimpleNamespace

import pytest
from past_filter import write_foreign_export, write_spool_fixture
from secret_corpus import ANT, leaked

from typedb_brain import cli
from typedb_brain.cli import purge
from typedb_brain.core.project import PRODUCTION_NAMING
from typedb_brain.infra.settings import Settings

SETTINGS = Settings("127.0.0.1:1", "u", "p")


class DummyDriver:
    def close(self):
        pass


@pytest.fixture
def no_connect(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("connect must not be called")

    monkeypatch.setattr(cli, "connect", boom)


def test_the_parser_accepts_no_value_argument(no_connect):
    with pytest.raises(SystemExit) as exc:
        cli.main(["purge", "ok", ANT], settings=SETTINGS)
    assert exc.value.code == 2


def test_a_short_value_is_refused_before_connecting(no_connect, capsys):
    code = cli.main(["purge", "ok"], settings=SETTINGS, secret_fn=lambda p: "short")
    err = capsys.readouterr().err
    assert code == 1
    assert "8 characters" in err and "brain notes retract" in err
    assert "short" not in err.replace("shorter", "")


def test_the_prompt_hides_input_and_the_value_is_stripped():
    prompts = []

    def secret_fn(prompt):
        prompts.append(prompt)
        return "  \x00" + ANT + " \n"

    assert purge.read_value(secret_fn) == ANT
    assert "hidden" in prompts[0]


def test_purge_help_lists_options_and_no_positional_value(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["purge", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--export-root" in out and "--rebuild" in out and "--spool-root" in out
    usage = " ".join(out.split("\n\n")[0].split())
    assert (
        usage.endswith("slug") and "value" not in usage
    )  # the value is never an argument


FILLER = "filler " * 430


@pytest.mark.parametrize(
    "text",
    [
        ANT + " is at the start",
        "in the " + ANT + " middle",
        "ends with " + ANT,
        "upper " + ANT.upper() + " case",
        "mixed " + ANT.swapcase() + " case",
        FILLER + ANT + " " + FILLER,
        FILLER + ANT,
        ANT[:12] + ANT[12:] + "\n\n" + ANT,
    ],
)
def test_mask_preview_never_shows_the_value(text):
    result = purge.mask_preview(text, ANT)
    assert not leaked(result, ANT, text)
    assert len(result) <= 64
    assert ANT.casefold() not in result.casefold()


def test_mask_preview_marks_a_kept_occurrence():
    assert "[value]" in purge.mask_preview("user said " + ANT, ANT)
    assert "[value]" in purge.mask_preview(FILLER + ANT, ANT)
    assert purge.mask_preview("nothing here", ANT) == "nothing here"


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("Straße-secret-1", "x STRASSE-SECRET-1 y"),
        ("strasse-geheim", "x STRAßE-GEHEIM y"),
        ("strasse-geheim", "Straße-Geheim"),
    ],
)
def test_mask_preview_hides_a_casefold_only_match(value, text):
    # casefold folds the sharp s to ss, re.IGNORECASE does not: the regex leaves the value in place
    assert purge.mask_preview(text, value) == "[hidden]"


def _windows(value, n=8):
    return {value[i : i + n] for i in range(len(value) - n + 1)}


@pytest.mark.parametrize("head", [20, 25, 26, 27, 28])
def test_mask_preview_checks_before_truncating(head):
    # the unmasked (casefold-only) value straddles the 28-character head cut
    value = "Straße-geheim-Kp7"
    text = "x" * head + "STRASSE-GEHEIM-KP7" + "y" * 40
    result = purge.mask_preview(text, value)
    assert result == "[hidden]"
    folded = result.casefold()
    assert not any(w.casefold() in folded for w in _windows(value))
    assert not any(w.casefold() in folded for w in _windows("STRASSE-GEHEIM-KP7"))


def test_value_forms_cover_both_json_escapings():
    value = 'a"b\\c-ü-secret'
    forms = purge.value_forms(value)
    assert value in forms
    assert json.dumps(value)[1:-1] in forms
    assert json.dumps(value, ensure_ascii=False)[1:-1] in forms


@pytest.mark.parametrize("ensure_ascii", [True, False])
def test_file_contains_finds_an_escaped_value_in_either_encoding(
    tmp_path, ensure_ascii
):
    value = 'Zq"83\\Pä-Secret'
    path = tmp_path / "data.jsonl"
    line = json.dumps({"c": "x " + value.upper() + " y"}, ensure_ascii=ensure_ascii)
    path.write_text(line + "\n", encoding="utf-8")
    assert purge.file_contains(path, value)
    path.write_text(json.dumps({"c": "clean"}) + "\n", encoding="utf-8")
    assert not purge.file_contains(path, value)


def test_a_failing_find_carries_no_value(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect", lambda s, **k: DummyDriver())
    monkeypatch.setattr(
        purge,
        "inspect_project",
        lambda *a: SimpleNamespace(embedding=None, db_name="x"),
    )
    monkeypatch.setattr(purge, "open_project", lambda *a, **k: None)

    def boom(*a, **k):
        raise RuntimeError("driver echoed " + ANT)

    monkeypatch.setattr(purge, "find_matches", boom)
    code = cli.main(
        ["purge", "ok"],
        naming=PRODUCTION_NAMING,
        settings=SETTINGS,
        secret_fn=lambda p: ANT,
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "failed (RuntimeError)" in captured.err
    assert not leaked(captured.out + captured.err, ANT)


def test_default_spool_roots_follow_hermes_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "h"))
    assert purge.default_spool_roots() == [
        tmp_path / "h" / "plugin-data" / "typedb_brain"
    ]
    monkeypatch.delenv("HERMES_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert purge.default_spool_roots() == [
        tmp_path / ".hermes" / "plugin-data" / "typedb_brain"
    ]


def test_export_hits_split_this_projects_exports_from_other_projects(tmp_path):
    def export(name, text):
        d = tmp_path / name
        d.mkdir()
        (d / "data.jsonl").write_text(json.dumps({"c": text}) + "\n")

    export("test_foo-20261201T000000000000Z", "has " + ANT)
    export("test_foo-bar-20261201T000000000001Z", "has " + ANT)  # project foo-bar
    export("test_foo-20261202T000000000000Z", "clean")
    (tmp_path / "stray.txt").write_text(ANT)
    ours, others = purge._export_hits([tmp_path], "test_foo", ANT, print)
    assert [d.name for d in ours] == ["test_foo-20261201T000000000000Z"]
    assert [d.name for d in others] == ["test_foo-bar-20261201T000000000001Z"]
    assert purge._export_hits([tmp_path / "missing"], "test_foo", ANT, print) == (
        [],
        [],
    )


def test_a_spool_only_purge_leaves_the_database_alone(monkeypatch, tmp_path, capsys):
    """The value is only in the spool: files are cleaned, nothing is exported or rebuilt."""
    monkeypatch.setattr(
        purge,
        "inspect_project",
        lambda *a: SimpleNamespace(embedding=None, db_name="test_p"),
    )
    monkeypatch.setattr(purge, "open_project", lambda *a, **k: None)
    monkeypatch.setattr(
        purge,
        "find_matches",
        lambda *a: SimpleNamespace(blocked=[], empty=True, hits=[], resurrected=[]),
    )

    def boom(*a, **k):
        raise AssertionError("the database must not be touched")

    for name in ("export_project", "drop_project_db", "restore_project_db"):
        monkeypatch.setattr(purge, name, boom)
    spool = tmp_path / "spool"
    files = write_spool_fixture(spool, "p", ANT)
    clean = files["clean"].read_bytes()
    foreign = write_foreign_export(tmp_path / "exports", ANT)

    code = purge.run(
        DummyDriver(),
        PRODUCTION_NAMING,
        "p",
        ANT,
        input_fn=lambda prompt: "p",
        export_roots=[tmp_path / "exports"],
        spool_roots=[spool],
    )

    out = capsys.readouterr()
    assert code == 0, out.err
    assert not leaked(out.out + out.err, ANT)
    assert str(files["job"]) in out.out and str(foreign) in out.out
    assert "2 spool jobs rewritten, 2 spool files deleted" in out.out
    assert not files["failed"].exists() and not files["tmp"].exists()
    assert foreign.exists() and files["clean"].read_bytes() == clean
    for key in ("job", "other"):
        assert "[purged]" in files[key].read_text()
        assert not purge.file_contains(files[key], ANT)


def test_an_existing_default_root_that_is_not_scanned_is_warned_about(
    tmp_path, monkeypatch
):
    home, exports = tmp_path / "home", tmp_path / "exports"
    spool_default = home / "plugin-data" / "typedb_brain"
    spool_default.mkdir(parents=True)
    exports.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(purge, "DEFAULT_EXPORT_ROOT", exports)
    other = tmp_path / "other"
    warnings = []
    purge._warn_unscanned_defaults([other], [other], warnings.append)
    assert len(warnings) == 2
    assert str(spool_default) in warnings[0] and "--spool-root" in warnings[0]
    assert str(exports) in warnings[1] and "--export-root" in warnings[1]
    warnings.clear()
    purge._warn_unscanned_defaults([spool_default], [exports], warnings.append)
    assert warnings == []
    exports.rmdir()  # a default that does not exist is nothing to warn about
    purge._warn_unscanned_defaults([spool_default], [other], warnings.append)
    assert warnings == []
