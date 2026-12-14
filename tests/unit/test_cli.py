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
    assert "init" in out and "migrate" in out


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


def test_env_file_in_cwd_is_used(clean_env, monkeypatch):
    (clean_env / ".env").write_text(ENV_FILE)
    seen = _capture_connect(monkeypatch)
    assert cli.main(["init", "ok"]) == 1
    assert seen["settings"] == Settings("127.0.0.1:9", "fileuser", "filepw")


def test_process_environment_beats_env_file(clean_env, monkeypatch):
    (clean_env / ".env").write_text(ENV_FILE)
    monkeypatch.setenv("TYPEDB_BRAIN_USERNAME", "envuser")
    seen = _capture_connect(monkeypatch)
    cli.main(["init", "ok"])
    assert seen["settings"].username == "envuser"
    assert seen["settings"].address == "127.0.0.1:9"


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
