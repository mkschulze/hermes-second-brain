"""is_available() / unavailable_reason() from memory.project and the TypeDB credentials; config and secrets only (D-14)."""

import json
import socket
import sys

import pytest

pytestmark = pytest.mark.hermes

FIX = "hermes config set memory.project"
GOOD_ENV = {
    "TYPEDB_BRAIN_ADDRESS": "127.0.0.1:1760",
    "TYPEDB_BRAIN_USERNAME": "brain-user",
    "TYPEDB_BRAIN_PASSWORD": "s3cret-test-pass",
}


def _write_config(home, memory) -> None:
    # JSON is YAML; this way every odd value (123, a list, "taxon\n") reaches Hermes' loader verbatim
    (home / "config.yaml").write_text(json.dumps({"memory": memory}))


def _provider(home, monkeypatch, *, project="my_proj", env=GOOD_ENV):
    if project is not ...:
        _write_config(home, {"provider": "typedb_brain", "project": project})
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from typedb_brain.hermes_plugin import TypeDBBrainProvider

    return TypeDBBrainProvider()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("is_available opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)


def test_valid_slug_and_credentials_are_available(
    hermes_src, scratch_home, monkeypatch
):
    p = _provider(scratch_home, monkeypatch)
    assert p.is_available() is True
    assert p.unavailable_reason() == ""


@pytest.mark.parametrize(
    "project",
    [None, "", "   ", "Taxon", "taxon\n", " taxon", "1abc", "a" * 49, 123, ["a"]],
    ids=repr,
)
def test_missing_or_invalid_project_turns_memory_off(
    hermes_src, scratch_home, monkeypatch, project
):
    p = _provider(scratch_home, monkeypatch, project=project)
    assert p.is_available() is False
    reason = p.unavailable_reason()
    assert "memory.project" in reason and FIX in reason
    if isinstance(project, str) and project.strip():
        assert project not in reason


def test_absent_project_key_turns_memory_off(hermes_src, scratch_home, monkeypatch):
    _write_config(scratch_home, {"provider": "typedb_brain"})
    p = _provider(scratch_home, monkeypatch, project=...)
    assert p.is_available() is False
    assert "memory.project" in p.unavailable_reason()


def test_no_config_file_turns_memory_off(hermes_src, scratch_home, monkeypatch):
    p = _provider(scratch_home, monkeypatch, project=...)
    assert p.is_available() is False
    assert FIX in p.unavailable_reason()


@pytest.mark.parametrize("missing", sorted(GOOD_ENV))
def test_each_missing_credential_turns_memory_off_and_is_named(
    hermes_src, scratch_home, monkeypatch, missing
):
    env = {k: v for k, v in GOOD_ENV.items() if k != missing}
    p = _provider(scratch_home, monkeypatch, env=env)
    assert p.is_available() is False
    reason = p.unavailable_reason()
    assert missing in reason
    assert not any(v in reason for v in env.values())


def test_non_loopback_address_turns_memory_off_without_echoing_it(
    hermes_src, scratch_home, monkeypatch
):
    env = {**GOOD_ENV, "TYPEDB_BRAIN_ADDRESS": "db.example.com:1729"}
    p = _provider(scratch_home, monkeypatch, env=env)
    assert p.is_available() is False
    reason = p.unavailable_reason()
    assert reason
    assert "db.example.com" not in reason and "s3cret-test-pass" not in reason


def test_unreadable_secrets_turn_memory_off_without_raising(
    hermes_src, scratch_home, monkeypatch
):
    p = _provider(scratch_home, monkeypatch)

    def boom(name, default=None):
        raise RuntimeError("multiplexing without a scope " + GOOD_ENV[name])

    monkeypatch.setattr("agent.secret_scope.get_secret", boom)
    assert p.is_available() is False
    reason = p.unavailable_reason()
    assert reason
    assert "s3cret-test-pass" not in reason and "127.0.0.1" not in reason


def test_initialize_disables_the_provider_when_unavailable(
    hermes_src, scratch_home, monkeypatch
):
    p = _provider(scratch_home, monkeypatch, project="Taxon")
    p.initialize("s", hermes_home=str(scratch_home), agent_context="primary")
    assert p._disabled is True and p._slug is None and p._settings is None


def test_initialize_binds_slug_and_settings_when_available(
    hermes_src, scratch_home, monkeypatch
):
    p = _provider(scratch_home, monkeypatch)
    p.initialize("s", hermes_home=str(scratch_home), agent_context="primary")
    assert p._disabled is False and p._slug == "my_proj"
    assert p._settings.address == "127.0.0.1:1760"


def test_memory_project_survives_hermes_own_config_rewrite(
    hermes_src, scratch_home, monkeypatch
):
    """Assumption-delta invariant: red if a Hermes bump starts dropping unknown memory.* keys."""
    from hermes_cli.config import (
        cfg_get,
        load_config,
        load_config_readonly,
        save_config,
    )

    _write_config(scratch_home, {"provider": "typedb_brain", "project": "my_proj"})
    save_config(load_config())
    assert cfg_get(load_config_readonly(), "memory", "project") == "my_proj"


@pytest.mark.parametrize("module", ["hermes_cli.config", "agent.secret_scope"])
def test_a_moved_hermes_module_turns_memory_off_without_raising(
    hermes_src, scratch_home, monkeypatch, module
):
    p = _provider(scratch_home, monkeypatch)
    monkeypatch.setitem(sys.modules, module, None)  # the import now raises ImportError
    assert p.is_available() is False
    assert p.unavailable_reason() == "Hermes config is not readable; memory is off"
    p.initialize("s1", hermes_home=str(scratch_home), agent_context="primary")
    assert p._disabled and p._writer is None
