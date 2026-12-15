"""The Hermes contract gate (S-2): the provider against the real ABC and MemoryManager (PLUG-05, D-13)."""

import ast
import inspect
import threading
from pathlib import Path

import pytest

pytestmark = pytest.mark.hermes

_SRC = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"
_STATE_FILES = ("hermes_plugin.py", "backend.py", "core/render.py", "core/breaker.py")
_NO_KWARGS = {
    "name",
    "is_available",
    "unavailable_reason",
    "get_tool_schemas",
    "recall_status",
    "shutdown",
}
_IMMUTABLE_CALLS = {"getLogger", "compile", "frozenset", "MappingProxyType"}
_MUTABLE_NODES = (
    ast.List,
    ast.Dict,
    ast.Set,
    ast.ListComp,
    ast.DictComp,
    ast.SetComp,
    ast.GeneratorExp,
)


def test_the_provider_is_abstract_complete_and_starts_no_thread(hermes_src):
    from typedb_brain.hermes_plugin import TypeDBBrainProvider

    before = set(threading.enumerate())
    provider = TypeDBBrainProvider()
    assert provider.name == "typedb_brain"
    assert not set(threading.enumerate()) - before


def test_every_overridden_hook_accepts_kwargs(hermes_src):
    from agent.memory_provider import MemoryProvider

    from typedb_brain.hermes_plugin import TypeDBBrainProvider

    missing = [
        name
        for name, fn in vars(TypeDBBrainProvider).items()
        if inspect.isfunction(fn)
        and not name.startswith("__")
        and hasattr(MemoryProvider, name)
        and name not in _NO_KWARGS
        and not any(
            p.kind is inspect.Parameter.VAR_KEYWORD
            for p in inspect.signature(fn).parameters.values()
        )
    ]
    assert missing == []


def _shared_state(path: Path) -> list[str]:
    """Module- and class-level assignments whose value is mutable (D-13)."""
    tree = ast.parse(path.read_text())
    found = []

    def mutable(value) -> bool:
        if isinstance(value, _MUTABLE_NODES):
            return True
        if isinstance(value, ast.Call):
            f = value.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            return name not in _IMMUTABLE_CALLS
        return False

    def scan(body, where):
        for node in body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value:
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                names = [getattr(t, "id", "?") for t in targets]
                if mutable(node.value) and names != ["__slots__"]:
                    found.append(f"{path.name}:{node.lineno} {where}{names}")
            elif isinstance(node, ast.ClassDef):
                scan(node.body, f"{node.name}.")

    scan(tree.body, "")
    return found


def test_no_module_or_class_level_mutable_state():
    assert [s for f in _STATE_FILES for s in _shared_state(_SRC / f)] == []


def test_the_scan_catches_what_it_claims_to(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text(
        "X = []\nclass C:\n    cache = {}\n    __slots__ = ()\nOK = frozenset()\n"
    )
    assert [s.split(" ", 1)[1] for s in _shared_state(bad)] == ["['X']", "C.['cache']"]


def test_a_second_manager_refuses_an_instance_another_home_claimed(make, tmp_path):
    from agent.memory_manager import MemoryManager

    h = make(manager=False, initialize=False, ctx="subagent")
    m1, m2 = MemoryManager(), MemoryManager()
    m1.add_provider(h.provider)
    m1.initialize_all("s1", hermes_home=str(tmp_path / "A"), agent_context="subagent")
    assert m1.providers == [h.provider]
    m2.add_provider(h.provider)
    m2.initialize_all("s1", hermes_home=str(tmp_path / "B"), agent_context="subagent")
    assert m2.providers == []


def test_a_session_boundary_reaches_on_session_switch(make):
    h = make()
    h.manager.commit_session_boundary_async(
        [], new_session_id="n2", reason="new_session"
    )
    assert h.manager.flush_pending(2)
    assert h.provider._session_id == "n2"


def test_initialize_opens_no_backend_on_the_calling_thread(make):
    h = make()
    assert h.factory.opens >= 1
    assert threading.current_thread().name not in h.factory.threads
    assert set(h.factory.threads) <= {"typedb-brain-warmup", "typedb-brain-writer"}
