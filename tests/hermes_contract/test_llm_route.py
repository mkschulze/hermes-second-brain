"""Spike leg 1 (D-01): the real loader registers typedb_brain_extraction and PluginLlm routes it, plus the Hermes API pins."""

import inspect
import logging
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.hermes

SCHEMA = {"type": "object", "properties": {"notes": {"type": "array"}}}


def _reply(content):
    msg = SimpleNamespace(content=content)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg)], model="fixture-model", usage=None
    )


def _adapter(content=None, *, raises=None, calls=None):
    from agent.plugin_llm import PluginLlm

    from typedb_brain.hermes_plugin import _HostLlm

    def caller(**kw):
        if calls is not None:
            calls.append(kw)
        if raises is not None:
            raise raises
        return "fixture", "fixture-model", _reply(content)

    return _HostLlm(PluginLlm(plugin_id="typedb_brain", sync_caller=caller))


def _complete(llm, **kw):
    return llm.complete(
        instructions="x", text="hello", schema=SCHEMA, schema_name="spike", **kw
    )


def test_the_real_loader_registers_the_extraction_task(hermes_src, plugin_home):
    from hermes_cli.plugins import get_plugin_auxiliary_tasks
    from plugins.memory import load_memory_provider

    p = load_memory_provider("typedb_brain")
    assert type(p).__name__ == "TypeDBBrainProvider"
    entries = [
        e
        for e in get_plugin_auxiliary_tasks()
        if e.get("key") == "typedb_brain_extraction"
    ]
    assert len(entries) == 1
    assert entries[0]["plugin"] == "typedb_brain"
    # no forced model: the main route's model applies, so Codex accounts work too
    assert not (entries[0].get("defaults") or {}).get("model")


def test_a_structured_reply_comes_back_parsed_with_the_model(hermes_src, plugin_home):
    from plugins.memory import load_memory_provider

    load_memory_provider("typedb_brain")
    calls = []
    llm = _adapter('{"notes": []}', calls=calls)
    assert _complete(llm) == ({"notes": []}, "fixture-model")
    assert calls[0]["task"] == "typedb_brain_extraction"
    assert calls[0]["extra_body"]["response_format"]["type"] == "json_schema"


def test_a_reply_without_json_is_none(hermes_src, plugin_home):
    from plugins.memory import load_memory_provider

    load_memory_provider("typedb_brain")
    assert _complete(_adapter("not json")) is None


def test_a_failing_call_is_none_and_the_log_carries_a_code_only(
    hermes_src, plugin_home, caplog
):
    from plugins.memory import load_memory_provider

    load_memory_provider("typedb_brain")
    with caplog.at_level(logging.WARNING):
        got = _complete(_adapter(raises=RuntimeError("secret-text-in-error")))
    assert got is None
    assert "extraction llm failed code=" in caplog.text
    assert "secret-text-in-error" not in caplog.text


def test_a_task_the_plugin_did_not_register_raises_permission_error(
    hermes_src, plugin_home
):
    from plugins.memory import load_memory_provider

    load_memory_provider("typedb_brain")
    with pytest.raises(PermissionError):
        _complete(_adapter('{"notes": []}'), task="someone_elses_task")


def test_the_hermes_signatures_we_rely_on_are_pinned(hermes_src, scratch_home):
    from agent.plugin_llm import PluginLlm
    from plugins.plugin_storage import plugin_data_dir

    init = inspect.signature(PluginLlm.__init__).parameters
    assert init["plugin_id"].kind is inspect.Parameter.KEYWORD_ONLY
    assert init["sync_caller"].kind is inspect.Parameter.KEYWORD_ONLY
    structured = inspect.signature(PluginLlm.complete_structured).parameters
    for name in (
        "instructions",
        "input",
        "json_schema",
        "schema_name",
        "task",
        "purpose",
        "timeout",
    ):
        assert name in structured
    assert list(inspect.signature(plugin_data_dir).parameters) == ["name"]
    got = plugin_data_dir("typedb_brain")
    assert got == scratch_home / "plugin-data" / "typedb_brain" and got.is_dir()


def test_register_still_registers_the_provider_without_auxiliary_tasks(hermes_src):
    import typedb_brain

    class NoAux:
        def __init__(self):
            self.got = []

        def register_memory_provider(self, provider):
            self.got.append(provider)

    class RaisingAux(NoAux):
        def register_auxiliary_task(self, *a, **k):
            raise ValueError("reserved")

    for ctx in (NoAux(), RaisingAux()):
        typedb_brain.register(ctx)
        assert len(ctx.got) == 1
