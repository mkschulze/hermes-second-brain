"""Hermes' real loader finds and imports typedb_brain from a scratch HERMES_HOME (PLUG-01, D-01)."""

import pytest

pytestmark = pytest.mark.hermes


def test_loader_loads_the_provider_under_the_synthetic_module_name(
    hermes_src, plugin_home
):
    from plugins.memory import load_memory_provider

    p = load_memory_provider("typedb_brain")
    assert p is not None
    assert type(p).__name__ == "TypeDBBrainProvider"
    assert type(p).__module__.startswith("_hermes_user_memory.")
    assert p.name == "typedb_brain"


def test_install_time_check_accepts_the_plugin_directory(hermes_src, plugin_home):
    from plugins.memory import _defines_memory_provider

    assert _defines_memory_provider(plugin_home / "plugins" / "typedb_brain")


def test_each_register_hands_out_a_new_instance(hermes_src):
    import typedb_brain  # the package itself needs no Hermes; the lazy import inside needs the ref on sys.path

    got = []

    class Ctx:
        def register_memory_provider(self, provider):
            got.append(provider)

    typedb_brain.register(Ctx())
    typedb_brain.register(Ctx())
    assert len(got) == 2 and got[0] is not got[1]


def test_memory_manager_initializes_the_provider(hermes_src, plugin_home):
    from agent.memory_manager import MemoryManager
    from plugins.memory import load_memory_provider

    p = load_memory_provider("typedb_brain")
    manager = MemoryManager()
    manager.add_provider(p)
    manager.initialize_all(
        session_id="s",
        platform="cli",
        hermes_home=str(plugin_home),
        agent_context="primary",
    )
    assert p._ctx == "primary" and p._session_id == "s"


def test_a_missing_agent_context_is_stored_as_none(hermes_src):
    from typedb_brain.hermes_plugin import TypeDBBrainProvider

    p = TypeDBBrainProvider()
    p.initialize("s", hermes_home="x")
    assert p._ctx is None
