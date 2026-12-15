"""The Hermes MemoryProvider; the only module that imports Hermes (D-13)."""

import logging

from agent.memory_provider import MemoryProvider

log = logging.getLogger(__name__)


class TypeDBBrainProvider(MemoryProvider):
    """One instance per register(); all state is bound in initialize() and lives on self."""

    @property
    def name(self) -> str:
        return "typedb_brain"

    def _config_problem(self) -> str | None:
        return None  # Task 3 fills the real check

    def is_available(self) -> bool:
        return self._config_problem() is None

    def initialize(self, session_id: str, **kwargs) -> None:
        self._session_id = session_id
        self._hermes_home = kwargs.get("hermes_home")
        # exactly as passed: None when absent, so a missing context never counts as "primary" (R-4)
        self._ctx = kwargs.get("agent_context")
        self._notice = kwargs.get("notice_callback")

    def get_tool_schemas(self) -> list[dict]:
        return []  # agent tools are PLUG-06 (Phase 5)
