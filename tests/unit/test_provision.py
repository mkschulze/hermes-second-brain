"""Docker-free checks of .env handling, the provision guards and Settings secrecy."""

import os
import stat

import pytest

from typedb_brain.infra.provision import (
    ProvisionError,
    ensure_env_file,
    provision,
    read_env_file,
)
from typedb_brain.infra.settings import Settings, SettingsError


def test_ensure_env_file_creates_600_with_distinct_secrets(tmp_path):
    path = tmp_path / ".env"
    assert ensure_env_file(path) is True
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    env = read_env_file(path)
    assert env["TYPEDB_BRAIN_ADDRESS"] == "127.0.0.1:1760"
    assert env["TYPEDB_BRAIN_USERNAME"] == "brain"
    pw, admin_pw = env["TYPEDB_BRAIN_PASSWORD"], env["TYPEDB_BRAIN_ADMIN_PASSWORD"]
    assert len(pw) >= 40 and len(admin_pw) >= 40
    assert pw != admin_pw


def test_ensure_env_file_never_overwrites(tmp_path):
    path = tmp_path / ".env"
    ensure_env_file(path)
    before = path.read_bytes()
    assert ensure_env_file(path) is False
    assert path.read_bytes() == before


def test_ensure_env_file_rejects_group_readable(tmp_path):
    path = tmp_path / ".env"
    ensure_env_file(path)
    os.chmod(path, 0o640)
    with pytest.raises(ProvisionError, match="chmod 600"):
        ensure_env_file(path)


def test_read_env_file_skips_comments_and_splits_on_first_equals(tmp_path):
    path = tmp_path / ".env"
    path.write_text("# comment\n\nA=b=c==\nD=e\n")
    assert read_env_file(path) == {"A": "b=c==", "D": "e"}


@pytest.mark.parametrize(
    ("username", "admin_password", "password"),
    [
        ("admin", "x" * 40, "p" * 40),
        ("brain", "password", "p" * 40),
        ("brain", "", "p" * 40),
        ("brain", "x" * 15, "p" * 40),
        ("brain", "x" * 40, ""),
    ],
)
def test_provision_guards_run_before_any_connect(username, admin_password, password):
    # address 127.0.0.1:1 is unreachable: reaching connect would take 30 s of retries
    with pytest.raises(ProvisionError, match="must not be"):
        provision("127.0.0.1:1", admin_password, username, password)


def test_settings_repr_hides_password():
    assert "secret-value" not in repr(Settings("a", "u", "secret-value"))


def test_settings_from_env_names_missing_variables():
    with pytest.raises(SettingsError) as exc:
        Settings.from_env({})
    for name in (
        "TYPEDB_BRAIN_ADDRESS",
        "TYPEDB_BRAIN_USERNAME",
        "TYPEDB_BRAIN_PASSWORD",
    ):
        assert name in str(exc.value)


def _env(address):
    return {
        "TYPEDB_BRAIN_ADDRESS": address,
        "TYPEDB_BRAIN_USERNAME": "brain",
        "TYPEDB_BRAIN_PASSWORD": "p" * 40,
    }


@pytest.mark.parametrize(
    "address", ["127.0.0.1:1760", "localhost:1760", "[::1]:1760", "::1", "localhost"]
)
def test_settings_accepts_loopback_addresses(address):
    assert Settings.from_env(_env(address)).address == address


@pytest.mark.parametrize(
    "address",
    ["10.0.0.5:1760", "example.com:1760", "0.0.0.0:1760", "127.0.0.1.evil.com"],
)
def test_settings_rejects_non_loopback_address(address):
    with pytest.raises(SettingsError, match="not loopback"):
        Settings.from_env(_env(address))
