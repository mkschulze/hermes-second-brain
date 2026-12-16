"""brain CLI without a server: input refusal before connecting, settings sources, error printing (D-13)."""

import pytest

from typedb_brain import cli
from typedb_brain.infra.settings import Settings

SECRET = "sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE"
VARS = ("TYPEDB_BRAIN_ADDRESS", "TYPEDB_BRAIN_USERNAME", "TYPEDB_BRAIN_PASSWORD")
ENV_FILE = (
    "TYPEDB_BRAIN_ADDRESS=127.0.0.1:9\n"
    "TYPEDB_BRAIN_USERNAME=fileuser\n"
    "TYPEDB_BRAIN_PASSWORD=filepw\n"
)


class DummyDriver:
    closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def no_connect(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("connect must not be called")

    monkeypatch.setattr(cli, "connect", boom)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    "argv",
    [
        ["init", "Bad Slug"],
        ["init", "ok\n"],
        ["init", "ok", "--dim", "0"],
        ["init", "ok", "--dim", "70000"],
        ["init", "ok", "--embedding-model", ""],
        ["migrate", "Bad Slug"],
        ["audit-secrets", "Bad Slug"],
        ["recall", "Bad Slug", "q"],
        ["recall", "ok"],
        [],
    ],
)
def test_bad_input_exits_2_before_connecting(argv, no_connect):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv, settings=Settings("127.0.0.1:1", "u", "p"))
    assert exc.value.code == 2


def test_help_exits_0_and_lists_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "init" in out and "migrate" in out and "recall" in out
    assert "audit-secrets" in out


def test_recall_help_lists_trace(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["recall", "--help"])
    assert exc.value.code == 0
    assert "--trace" in capsys.readouterr().out


def test_recall_dispatches_before_restore_and_closes_driver(monkeypatch):
    driver, calls = DummyDriver(), []
    monkeypatch.setattr(cli, "connect", lambda s, **k: driver)
    monkeypatch.setattr(cli, "_recall", lambda *a: calls.append(a))
    monkeypatch.setattr(
        cli, "_restore", lambda *a: pytest.fail("recall must not run restore")
    )
    assert (
        cli.main(["recall", "ok", "q"], settings=Settings("127.0.0.1:1", "u", "p")) == 0
    )
    assert len(calls) == 1 and calls[0][1].query == "q" and calls[0][1].trace is False
    assert driver.closed


def test_missing_settings_returns_1(clean_env, no_connect, capsys):
    assert cli.main(["init", "ok"]) == 1
    assert "missing settings" in capsys.readouterr().err


def _capture_connect(monkeypatch):
    seen = {}

    def fake_connect(settings, **kw):
        seen["settings"] = settings
        return DummyDriver()

    def fake_create(driver, naming, slug, embedding):
        raise RuntimeError("stop here")

    monkeypatch.setattr(cli, "connect", fake_connect)
    monkeypatch.setattr(cli, "create_project_db", fake_create)
    return seen


def _private_env(path):
    path.write_text(ENV_FILE)
    path.chmod(0o600)
    return path


def test_env_file_in_cwd_is_used(clean_env, monkeypatch):
    _private_env(clean_env / ".env")
    seen = _capture_connect(monkeypatch)
    assert cli.main(["init", "ok"]) == 1
    assert seen["settings"] == Settings("127.0.0.1:9", "fileuser", "filepw")


def test_explicit_env_file_is_used(clean_env, monkeypatch):
    path = _private_env(clean_env / "brain.conf")
    seen = _capture_connect(monkeypatch)
    cli.main(["--env-file", str(path), "init", "ok"])
    assert seen["settings"] == Settings("127.0.0.1:9", "fileuser", "filepw")


def test_sources_are_never_mixed(clean_env, monkeypatch, no_connect, capsys):
    # the file names an address; the environment sets only a username: refuse, never combine
    _private_env(clean_env / ".env")
    monkeypatch.setenv("TYPEDB_BRAIN_USERNAME", "envuser")
    assert cli.main(["init", "ok"]) == 1
    err = capsys.readouterr().err
    assert "TYPEDB_BRAIN_ADDRESS" in err and "TYPEDB_BRAIN_PASSWORD" in err


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604])
def test_env_file_readable_by_others_is_refused(clean_env, no_connect, capsys, mode):
    path = clean_env / ".env"
    path.write_text(ENV_FILE)
    path.chmod(mode)
    assert cli.main(["init", "ok"]) == 1
    err = capsys.readouterr().err
    assert "mode 600" in err and "filepw" not in err


def test_foreign_exception_prints_code_only_and_closes_driver(monkeypatch, capsys):
    driver = DummyDriver()

    class Leaky(Exception):
        message = f"[CNT9] key {SECRET} violated"

    def fake_create(*a, **k):
        raise Leaky(Leaky.message)

    monkeypatch.setattr(cli, "connect", lambda s, **k: driver)
    monkeypatch.setattr(cli, "create_project_db", fake_create)
    assert cli.main(["init", "ok"], settings=Settings("127.0.0.1:1", "u", "p")) == 1
    err = capsys.readouterr().err
    assert "CNT9" in err and SECRET not in err
    assert driver.closed


def test_missing_explicit_env_file_is_named(clean_env, no_connect, capsys):
    missing = clean_env / "typo.env"
    assert cli.main(["--env-file", str(missing), "init", "ok"]) == 1
    err = capsys.readouterr().err
    assert f"env file not found: {missing}" in err
    assert "missing settings" not in err


@pytest.mark.parametrize(
    "argv",
    [
        ["notes"],
        ["notes", "list"],
        ["notes", "show", "ok"],
        ["notes", "show", "ok", "bad id"],
        ["notes", "edit", "ok", "n_a"],
        ["review"],
        ["status", "Bad Slug"],
    ],
)
def test_curation_bad_input_exits_2_before_connecting(argv, no_connect):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv, settings=Settings("127.0.0.1:1", "u", "p"))
    assert exc.value.code == 2


def test_notes_help_lists_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["notes", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert all(w in out for w in ("list", "show", "edit", "retract"))


def test_review_dispatch_passes_input_fn_and_closes_driver(monkeypatch):
    driver, seen = DummyDriver(), {}
    monkeypatch.setattr(cli, "connect", lambda s, **k: driver)

    def fake_curate(drv, args, naming, embedder, input_fn):
        seen.update(command=args.command, slug=args.slug, input_fn=input_fn)
        return 0

    monkeypatch.setattr(cli, "_curate", fake_curate)

    def reader(prompt):
        return "q"

    settings = Settings("127.0.0.1:1", "u", "p")
    assert cli.main(["review", "ok"], settings=settings, input_fn=reader) == 0
    assert seen == {"command": "review", "slug": "ok", "input_fn": reader}
    assert driver.closed


def test_curation_driver_failure_prints_a_code_only(monkeypatch, capsys):
    monkeypatch.setattr(cli, "connect", lambda s, **k: DummyDriver())

    def boom(*a):
        raise RuntimeError(f"[XYZ9] echoes {SECRET}")

    monkeypatch.setattr(cli, "_curate", boom)
    assert cli.main(["status", "ok"], settings=Settings("127.0.0.1:1", "u", "p")) == 1
    err = capsys.readouterr().err
    assert SECRET not in err and "RuntimeError" in err
