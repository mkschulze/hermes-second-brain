"""The Hermes MemoryProvider; the only module that imports Hermes (D-13)."""

import logging

from agent.memory_provider import MemoryProvider

from .core.project import parse_slug
from .infra.settings import _VARS, Settings, SettingsError

log = logging.getLogger(__name__)

_FIX = "run: hermes config set memory.project <slug> --force"
_BAD_SLUG = (
    "memory.project is not a valid project slug (a lowercase letter first, then "
    f"a-z, 0-9 or _, at most 48 characters); {_FIX}"
)
_CONFIG_UNREADABLE = "Hermes config is not readable; memory is off"
_SECRETS_UNREADABLE = "TypeDB credentials are not readable in this Hermes profile"


class TypeDBBrainProvider(MemoryProvider):
    """One instance per register(); all state is bound in initialize() and lives on self."""

    def __init__(self) -> None:
        super().__init__()
        self._session_id = ""
        self._hermes_home = None
        self._ctx = None
        self._notice = None
        self._slug = None
        self._settings = None
        self._disabled = False

    @property
    def name(self) -> str:
        return "typedb_brain"

    def _resolve(self) -> tuple[str | None, Settings | None, str | None]:
        """(slug, settings, None) or (None, None, problem). Config and secrets only, no network (D-14).

        Problems are fixed texts or SettingsError messages (variable names only), never a value.
        """
        # imported here: module import must not need a Hermes config or secret scope
        from agent.secret_scope import get_secret
        from hermes_cli.config import cfg_get, load_config_readonly

        try:
            raw = cfg_get(load_config_readonly(), "memory", "project")
        except Exception:  # noqa: BLE001 - a broken config means memory off, never a crash in agent init
            return None, None, _CONFIG_UNREADABLE
        if raw is None:
            return None, None, f"memory.project is not set; {_FIX}"
        try:
            slug = parse_slug(raw)  # raw value: no strip, no lower
        except (TypeError, ValueError):
            return None, None, _BAD_SLUG
        try:
            env = {name: get_secret(name) or "" for name in _VARS}
        except Exception:  # noqa: BLE001 - e.g. multiplexing without a secret scope
            return None, None, _SECRETS_UNREADABLE
        try:
            return slug, Settings.from_env(env), None
        except SettingsError as exc:
            return None, None, str(exc)

    def _config_problem(self) -> str | None:
        return self._resolve()[2]

    def is_available(self) -> bool:
        return self._config_problem() is None

    def unavailable_reason(self) -> str:
        return self._config_problem() or ""

    def initialize(self, session_id: str, **kwargs) -> None:
        self._session_id = session_id
        self._hermes_home = kwargs.get("hermes_home")
        # exactly as passed: None when absent, so a missing context never counts as "primary" (R-4)
        self._ctx = kwargs.get("agent_context")
        self._notice = kwargs.get("notice_callback")
        self._slug, self._settings, problem = self._resolve()
        self._disabled = problem is not None

    def get_tool_schemas(self) -> list[dict]:
        return []  # agent tools are PLUG-06 (Phase 5)
