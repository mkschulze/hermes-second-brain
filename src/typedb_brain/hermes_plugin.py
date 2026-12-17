"""The Hermes MemoryProvider; the only module that imports Hermes (D-13)."""

import hashlib
import json
import logging
import queue
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from agent.memory_provider import MemoryProvider, RecallStatus, spawn_context_thread

from .adapters.typedb.errors import (
    BrainError,
    EmbeddingMismatch,
    ProjectMissing,
    ReadFailed,
    SchemaMismatch,
    WriteFailed,
    error_code,
    is_outage_code,
)
from .backend import EXTRACT_TIMEOUT_MS, RECALL_TIMEOUT_MS, WRITE_TIMEOUT_MS, Backend
from .core.breaker import Breaker
from .core.canon import actor_id
from .core.extraction_model import (
    CommitPlan,
    PlannedDerivation,
    PlannedLink,
    PlannedNote,
    PlannedReview,
)
from .core.identifiers import (
    Decision,
    EvidenceRole,
    LinkKind,
    NoteKind,
    Origin,
    parse_id,
)
from .core.project import PRODUCTION_NAMING, NamePolicy, parse_slug
from .core.recall import RecallRequest
from .core.reconcile import ReconcileConfig, band, category_ids
from .core.render import (
    inert_line,
    pending_nudge,
    render_recall,
    short_id,
    strip_fences,
)
from .core.review import STEERING, ReviewService
from .core.secrets import FilterRefused, SecretFilter, env_secret_values
from .core.tools import (
    TOOL_NAMES,
    is_masked,
    names_decision,
    parse_short_id,
    supported_by,
    tool_schemas,
)
from .extraction.schema import EXTRACTION_VERSION
from .extraction.spool import Job, MirrorOp, Spool, mirror_job_id
from .extraction.window import (
    RAW_CUT_KEY,
    TOOL_MARGIN,
    TOOL_RAW,
    eligible_turns,
    job_id_for,
    split_windows,
    worth_extracting,
)
from .extraction.worker import ExtractionWorker
from .infra.settings import _VARS, Settings, SettingsError

log = logging.getLogger(__name__)

_FIX = "run: hermes config set memory.project <slug> --force"
_BAD_SLUG = (
    "memory.project is not a valid project slug (a lowercase letter first, then "
    f"a-z, 0-9 or _, at most 48 characters); {_FIX}"
)
_CONFIG_UNREADABLE = "Hermes config is not readable; memory is off"
_SECRETS_UNREADABLE = "TypeDB credentials are not readable in this Hermes profile"

_MAX_CHAIN = 8  # compression switches followed when looking for covered keys
_MAX_SESSIONS = 64  # injected-id sets kept; the oldest session is dropped first (R-2)
_WARM_NAME = "typedb-brain-warmup"
_WRITER_NAME = "typedb-brain-writer"
_EXTRACT_NAME = "typedb-brain-extract"
_RETRY_FIRST_S = 0.5  # the writer's first retry delay; it doubles up to retry_max_s and resets on success
_MAX_POISON_ATTEMPTS = (
    5  # a deterministic write failure is dropped after this many tries (WR-03)
)
_FINAL_DRAIN_S = (
    1.5  # shutdown: one last best-effort attempt at queued turns, within this budget
)
_MAX_TIMEOUTS = 3  # a write that times out (CXN39) on an opened Backend is dropped after this many tries (H-1)
_CAPTURE_DRAIN_S = 2.0  # shutdown spools queued captures for at most this long (IN-13)
_MAX_USED = 10_000  # recalled note ids waiting for their last_used_at write; the oldest goes first (T-06-02)
_RESCAN_S = 30.0  # the extraction thread looks for spooled jobs it has not handled this often when idle
_JOIN_S = 2.0  # shutdown waits at most this long for the writer
_XJOIN_S = 1.0  # ... and this long for the extraction thread, so a hung LLM call costs shutdown 1 s (D-21)
# clean_window refuses more than 1 MiB: a capture takes the newest messages up to this many characters
_CAPTURE_CAP = 512 * 1024
_TOOL_RAW, _TOOL_MARGIN = TOOL_RAW, TOOL_MARGIN  # see extraction/window.py
_TAIL_CHARS = 256  # previous turn's end, filtered with the next turn so a key split across turns is caught
_DOWN, _PROJECT = "typedb_brain.down", "typedb_brain.project"
_DROPPED = "typedb_brain.dropped"
_SWITCH = "typedb_brain.restart"
_SWITCH_TEXT = (
    "typedb_brain: memory.project changed while Hermes was running; memory is off for this session. "
    "Restart Hermes to switch projects."
)
_EXTRACTION_OFF = "typedb_brain.extraction_off"
_EXTRACTION_OFF_TEXT = (
    "typedb_brain: extraction is off for this session: Hermes refused, or has no model route for, the "
    "typedb_brain_extraction task. Nothing was sent to a model. Configure auxiliary.typedb_brain_extraction "
    "or set memory.extraction to false."
)
_OFF_VALUES = ("false", "off", "no", "0")
_MODEL, _MODEL_FAILED = "typedb_brain.model", "typedb_brain.model_failed"
_DOWN_TEXT = (
    "typedb_brain: memory recall paused, TypeDB or the embedding model is not "
    "responding; retrying in the background"
)
# a configuration problem, not an outage: the breaker opens at once (one retry per cool-off window)
_PROJECT_ERRORS = (ProjectMissing, SchemaMismatch, EmbeddingMismatch)

_UNAVAILABLE = "memory unavailable"
_MAX_SEEN = 512  # short ids remembered per session for the tools (R-11)
_MAX_LISTED = 20  # candidates one memory_review_list shows
_USER_TURNS = 3  # recent user turns that may back a steering note (D-04)

# the host auxiliary task extraction runs under (D-01). No model default: an empty task model means the main
# model on the main route, so extraction works on any provider (Codex refuses claude-*); the user repoints it
# in auxiliary.<task>
EXTRACTION_TASK = "typedb_brain_extraction"
EXTRACTION_TITLE = "typedb_brain extraction"
EXTRACTION_DESCRIPTION = "Turns finished conversation windows into memory notes for the typedb_brain memory plugin."


def _default_make_embedder(config, model_dir: Path):
    # fastembed costs ~0.3 s to import: only ever inside a worker thread
    from .adapters.embedder import select_embedder

    return select_embedder(config, cache_dir=model_dir)


def _default_fetch_model(model_id: str, cache_dir: Path) -> Path:
    # the only download path; lazy for the same reason as above, and only the warm-up thread calls it
    from .adapters.embedder import fetch_model

    return fetch_model(model_id, cache_dir)


class _HostLlm:
    """Structured completions through Hermes' host-owned PluginLlm: no key, no SDK, the user's own route (D-01)."""

    def __init__(self, llm) -> None:
        self._llm = llm

    def complete(
        self,
        *,
        instructions: str,
        text: str,
        schema: dict,
        schema_name: str,
        task: str = EXTRACTION_TASK,
        timeout: float = 120.0,
    ) -> tuple[dict, str] | None:
        """(parsed object, model id), or None for any unusable reply: the job then stays pending (D-01).

        PermissionError (the host trust gate refused the task) propagates so the caller can disable extraction.
        """
        try:
            result = self._llm.complete_structured(
                instructions=instructions,
                input=[{"type": "text", "text": text}],
                json_schema=schema,
                schema_name=schema_name,
                task=task,
                purpose="typedb_brain extraction",
                timeout=timeout,
            )
        except PermissionError:
            raise
        except Exception as e:  # noqa: BLE001 - transport, schema mismatch, refusal: all mean retry later
            log.warning("typedb_brain extraction llm failed code=%s", error_code(e))
            return None
        return (
            (result.parsed, result.model) if isinstance(result.parsed, dict) else None
        )


class _NoLlm:
    """Stands in while extraction is off: a window job meets a refusal, a mirror job never calls it."""

    def complete(self, **kwargs):
        raise PermissionError("extraction is off")


def _default_make_llm() -> _HostLlm:
    # agent.plugin_llm imports on the thread that calls it, never at module import
    from agent.plugin_llm import PluginLlm

    return _HostLlm(PluginLlm(plugin_id="typedb_brain"))


class _Capture:
    """A copied conversation handed to the extraction thread to filter and spool (WR-07)."""

    __slots__ = ("reason", "rows", "sid")

    def __init__(self, rows: list[dict], sid: str, reason: str) -> None:
        self.rows, self.sid, self.reason = rows, sid, reason


class _Refuse(Exception):
    """A tool call that is refused with a fixed text (never a driver or user string)."""


class _ToolState:
    """What the tools remember about one session: ids shown, the last review list, recent user turns."""

    __slots__ = ("listed", "listed_at", "seen", "turns", "used")

    def __init__(self) -> None:
        self.seen: dict[str, str] = {}  # short id -> note id
        self.listed: set[str] = (
            set()
        )  # note ids of the last memory_review_list, until decided
        self.listed_at = -1  # the turn counter when it was made
        self.turns: deque[tuple[int, str]] = deque(
            maxlen=_USER_TURNS
        )  # (turn number, text)
        # (turn number, note id) pairs a user reply has already authorised: one reply, one decision per id
        self.used: set[tuple[int, str]] = set()

    def see(self, note_ids) -> None:
        for nid in note_ids:
            self.seen.pop(short_id(nid), None)
            self.seen[short_id(nid)] = nid
        while len(self.seen) > _MAX_SEEN:
            del self.seen[next(iter(self.seen))]


class TypeDBBrainProvider(MemoryProvider):
    """One instance per register(); all state is bound in initialize() and lives on self."""

    def __init__(
        self,
        *,
        naming: NamePolicy = PRODUCTION_NAMING,
        open_backend: Callable = Backend.open,
        make_embedder: Callable = _default_make_embedder,
        fetch_model: Callable = _default_fetch_model,
        make_llm: Callable = _default_make_llm,
        deadline_s: float = 1.5,
        cooloff_s: float = 30.0,
        retry_max_s: float = 30.0,
        queue_max: int = 256,
        spool_root: Path | None = None,
        window_turns: int = 30,
        window_chars: int = 40_000,
        max_attempts: int = 5,
        xqueue_max: int = 64,
        flush_s: float = 600.0,
    ) -> None:
        super().__init__()
        self._session_id = ""
        self._hermes_home = None
        self._ctx = None
        self._notice = None
        self._slug = None
        self._settings = None
        self._disabled = False
        # set once when initialize() meets a different or lost memory.project; never cleared (WR-05, WR-06)
        self._latched = False
        self._naming = naming
        self._open_backend = open_backend
        self._make_embedder = make_embedder
        self._fetch_model = fetch_model
        self._make_llm = make_llm
        self._fetched = (
            False  # one download attempt per instance (D-03: never a tight loop)
        )
        self._download_failed = False
        self._deadline_s = deadline_s
        self._retry_max_s = (
            retry_max_s  # the writer's own backoff cap, not the breaker's cool-off
        )
        self._breaker = Breaker(cooloff_s=cooloff_s)
        # one Backend (one driver) per role, so a failure in one role never closes the other's connection:
        # "read" is shared by recall and warm-up, "write" belongs to the writer thread (CR-01)
        self._backends: dict[str, Backend] = {}
        self._backend_lock = threading.Lock()
        self._closed = False
        self._embedder = None
        # held while a recall thread runs; a Lock's non-blocking acquire is an atomic test-and-set
        self._inflight = threading.Lock()
        self._warm_lock = threading.Lock()
        self._warm_thread = None
        self._status = None
        # candidates waiting for review, for the once-per-session nudge: filled by the warm-up and extract
        # threads, only read on the recall path (WR-05)
        self._pending = 0
        self._injected: dict[str, set[str]] = {}
        self._noticed: set[str] = set()
        self._nudged: dict[
            str, bool
        ] = {}  # sessions whose first rendered block went out (D-20)
        self._tools_state: dict[str, _ToolState] = {}
        self._state_lock = threading.Lock()
        self._tool_lock = (
            threading.Lock()
        )  # one tool call at a time: they share the read Backend
        self._turn = 0  # user turns seen by on_turn_start
        self._initialized = False
        self._filter = None
        self._model_dir = None
        self._queue: queue.Queue = queue.Queue(maxsize=queue_max)
        self._writer = None
        self._stop = threading.Event()
        self._final_by = 0.0  # monotonic time at which the writer stops its final drain
        # note id -> latest recall time, flushed by the writer once per flush_s and at shutdown (D-12);
        # insertion order is recency. Recall only records here and never writes (EVAL-09).
        self._flush_s = flush_s
        self._used: dict[str, datetime] = {}
        self._used_lock = threading.Lock()
        self._next_flush = 0.0
        self._counts_lock = threading.Lock()  # dropped, refused and _noticed
        self._tail = ""
        # guards _spooled, _periodic and _tail: the sync worker, the host's hook threads and the extract
        # thread all reach them; held for dictionary work only, never around the filter or file writes
        self._cap_lock = threading.Lock()
        self._parents: dict[
            str, str
        ] = {}  # child session key -> parent key, set by a compression switch
        self._spool_root = spool_root
        self._window_turns = window_turns
        self._window_chars = window_chars
        self._max_attempts = max_attempts
        self._spool = None
        self._xqueue: queue.Queue = queue.Queue(maxsize=xqueue_max)
        self._cqueue: queue.Queue = queue.Queue(
            maxsize=8
        )  # copied conversations to filter and spool
        self._extractor = None
        self._worker = None
        self._llm = None
        self._extract_on = (
            False  # the memory.extraction switch, cleared by a host refusal (R-7, R-10)
        )
        self._spooled: dict[
            str, set[str]
        ] = {}  # message keys already spooled this instance, per session
        self._periodic: dict[
            str, list[int]
        ] = {}  # per session: [turns, chars] since the last window
        self.dropped = 0  # turns lost: queue full, malformed or a failing write (D-12)
        self.refused = 0  # turns the secret filter refused (D-11, fail closed)

    @property
    def name(self) -> str:
        return "typedb_brain"

    def _resolve(self) -> tuple[str | None, Settings | None, str | None]:
        """(slug, settings, None) or (None, None, problem). Config and secrets only, no network (D-14).

        Problems are fixed texts or SettingsError messages (variable names only), never a value.
        """
        try:
            # imported here: module import must not need a Hermes config or secret scope; a Hermes upgrade
            # that moves these modules turns memory off instead of raising into the host (WR-06)
            from agent.secret_scope import get_secret
            from hermes_cli.config import cfg_get, load_config_readonly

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

    def _latch(self) -> None:
        """A slug change after a project was bound turns memory off for the life of this instance.

        Queued and in-flight work carries the old project's text and identity: it is dropped, not
        written anywhere, and nothing is ever opened for the new project (WR-05, WR-06).
        """
        with self._backend_lock:
            self._latched = self._disabled = True
            stale = list(self._backends.values())
            self._backends.clear()
            self._worker = None
        for backend in stale:
            backend.close()
        with self._used_lock:
            self._used = {}
        for q in (self._queue, self._xqueue, self._cqueue):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
                q.task_done()
        self._post_notice(_SWITCH, _SWITCH_TEXT)

    def initialize(self, session_id: str, **kwargs) -> None:
        if self._latched:
            return  # a new instance is the only way to a new project
        self._initialized = True
        self._session_id = session_id
        self._hermes_home = kwargs.get("hermes_home")
        # exactly as passed: None when absent, so a missing context never counts as "primary" (R-4)
        self._ctx = kwargs.get("agent_context")
        self._notice = kwargs.get("notice_callback")
        previous = (self._slug, self._settings)
        slug, settings, problem = self._resolve()
        if self._slug is not None and slug != self._slug:
            self._latch()
            return
        self._slug, self._settings = slug, settings
        self._disabled = problem is not None
        if previous != (self._slug, self._settings):
            # a cached Backend is bound to the previous project's database: never reuse it (WR-03)
            with self._backend_lock:
                stale = list(self._backends.values())
                self._backends.clear()
            for backend in stale:
                backend.close()
        if self._disabled:
            return
        try:
            # imported here: these need a Hermes profile (secret scope), which exists once initialised
            from agent.redact import redact_for_egress
            from agent.secret_scope import get_secret

            password = self._settings.password
            self._filter = SecretFilter(
                exact_values=lambda: (*env_secret_values(), password),
                egress=lambda text: redact_for_egress(
                    text, urls=True, keep_phone_numbers=True
                ),
            )
            self._model_dir = get_secret("TYPEDB_BRAIN_MODEL_DIR") or None
        except Exception as e:  # noqa: BLE001 - no egress filter means no memory, never an unfiltered one
            log.warning("typedb_brain disabled code=%s", error_code(e))
            self._disabled = True
            return
        # D-12, R-4: only the exact string writes; D-21: initialize may run again, never a second writer
        if self._ctx == "primary" and not (self._writer and self._writer.is_alive()):
            try:
                writer = spawn_context_thread(self._drain, name=_WRITER_NAME)
                writer.start()
                self._writer = writer
            except (
                RuntimeError
            ):  # no thread to be had: memory is read-only rather than a crash
                log.warning("typedb_brain writer not started code=RuntimeError")
        if self._ctx == "primary" and self._writer is not None:
            self._start_extract()
        if self._ctx in (
            "primary",
            "cron",
        ):  # R-4: unknown or missing contexts start nothing
            self._start_warm()

    def get_tool_schemas(self) -> list[dict]:
        # the host routes tool names from this before initialize() (R-9); afterwards only primary has tools
        if self._initialized and (self._disabled or self._ctx != "primary"):
            return []
        return tool_schemas()

    # -- Backend lifecycle ---------------------------------------------------------------------

    def _get_backend(self, role: str):
        with self._backend_lock:
            if self._closed or self._latched:
                raise ReadFailed(
                    "CLOSED"
                )  # never reopen after shutdown (WR-01) or a project switch
            backend = self._backends.get(role)
        if backend is not None:
            return backend
        timeout = {"read": RECALL_TIMEOUT_MS, "extract": EXTRACT_TIMEOUT_MS}.get(
            role, WRITE_TIMEOUT_MS
        )
        opened = self._open_backend(
            self._settings, self._naming, self._slug, timeout_ms=timeout
        )  # network: no lock held
        with self._backend_lock:
            winner = (
                None
                if self._closed or self._latched
                else self._backends.setdefault(role, opened)
            )
        if winner is opened:
            return opened
        opened.close()  # lost the race, or shutdown ran while it opened
        if winner is None:
            raise ReadFailed("CLOSED")
        return winner

    def _drop_backend(self, role: str, backend) -> None:
        """Discard this role's Backend, if it is still the current one; the other role is untouched."""
        if backend is None:
            return
        with self._backend_lock:
            if self._backends.get(role) is backend:
                del self._backends[role]
        backend.close()

    # -- failures and notices ------------------------------------------------------------------

    def _post_notice(self, key: str, text: str) -> None:
        """At most once per degradation episode; fixed texts only (no query, address, password, exception)."""
        if self._notice is None or (self._latched and key != _SWITCH):
            return
        with self._counts_lock:
            if key in self._noticed:
                return
            self._noticed.add(key)
        try:
            from agent.credits_tracker import AgentNotice

            self._notice(AgentNotice(text=text, level="warn", key=key))
        except Exception as e:  # noqa: BLE001 - a broken UI callback must not break recall
            log.warning("notice callback failed code=%s", error_code(e))

    def _backend_error(
        self, code: str, kind: type, role: str, backend, *, drop: bool = True
    ) -> None:
        """Discard this role's Backend (unless the failure is not TypeDB's), log the code, tell the user once."""
        if drop:
            self._drop_backend(role, backend)
        log.warning("typedb_brain backend error code=%s", code)
        if issubclass(kind, ProjectMissing):
            self._post_notice(
                _PROJECT,
                "typedb_brain: memory is off until the project database exists; create it with "
                f"'brain init {self._slug}'. The plugin retries in the background and never creates it.",
            )
        elif issubclass(kind, _PROJECT_ERRORS):
            self._post_notice(
                _PROJECT,
                "typedb_brain: the project database does not match this plugin's schema or "
                f"embedding model; run 'brain migrate {self._slug}'. Memory stays off until then.",
            )
        else:
            self._post_notice(_DOWN, _DOWN_TEXT)

    def _count_failure(self, kind: type) -> None:
        if issubclass(kind, _PROJECT_ERRORS):
            self._breaker.trip()
        else:
            self._breaker.fail()

    def _recovered(self) -> None:
        self._breaker.ok()
        with self._counts_lock:
            self._noticed.difference_update((_DOWN, _PROJECT))

    # -- warm-up -------------------------------------------------------------------------------

    def _start_warm(self) -> None:
        with self._warm_lock:
            if self._warm_thread is not None and self._warm_thread.is_alive():
                return
            thread = spawn_context_thread(self._warm, name=_WARM_NAME)
            try:
                thread.start()
            except RuntimeError:
                return
            self._warm_thread = thread

    def _warm(self) -> None:
        """Open the Backend and load (never download) the cached model; failures are absorbed."""
        backend = None
        try:
            from .adapters.embedder import default_model_dir

            try:
                backend = self._get_backend("read")
            except ReadFailed as e:
                if e.code == "CLOSED":
                    raise
                # the first connection can pay for loading the database and exceed the short request
                # timeout, which the load survives: one retry before the failure counts (WR-02)
                backend = self._get_backend("read")
            model_dir = (
                Path(self._model_dir) if self._model_dir else default_model_dir()
            )
            embedder = self._make_embedder(backend.embedding, model_dir)
            # D-03, R-4: only the exact string "primary" downloads, and once per instance
            if not embedder.load() and self._ctx == "primary" and not self._fetched:
                self._fetched = True
                self._post_notice(
                    _MODEL,
                    f"typedb_brain: downloading the embedding model {backend.embedding.model_id} "
                    f"(about 1.2 GB) to {model_dir}; recall starts when the download finishes.",
                )
                try:
                    self._fetch_model(backend.embedding.model_id, model_dir)
                except Exception as e:  # noqa: BLE001 - reported once; a later session's new instance retries
                    self._download_failed = True
                    log.warning(
                        "typedb_brain model download failed code=%s", error_code(e)
                    )
                    self._post_notice(
                        _MODEL_FAILED,
                        f"typedb_brain: the embedding model download to {model_dir} failed; "
                        "memory recall stays off and the next session will retry.",
                    )
                    self._count_failure(type(e))
                    return
                embedder.load()
            if embedder.ready:
                self._refresh_pending(backend)  # before the first recall can ask for it
                self._embedder = embedder
                self._recovered()
            else:  # no model yet: one retry per cool-off window, never a thread per prompt (WR-05)
                self._breaker.trip()
        except Exception as e:  # noqa: BLE001 - nothing may escape a worker thread
            # a model-load failure says nothing about TypeDB: keep the healthy connection (CR-01)
            self._backend_error(
                error_code(e), type(e), "read", backend, drop=isinstance(e, BrainError)
            )
            self._count_failure(type(e))

    def _refresh_pending(self, backend) -> None:
        """Never raises and never touches the breaker: a missing nudge is not a failure (D-20)."""
        try:
            self._pending = backend.pending_count()
        except Exception as e:  # noqa: BLE001
            log.warning("typedb_brain nudge skipped code=%s", error_code(e))

    # -- recall --------------------------------------------------------------------------------

    def _injected_for(self, session_id: str) -> set[str]:
        ids = self._injected.get(session_id)
        if ids is None:
            if len(self._injected) >= _MAX_SESSIONS:
                del self._injected[next(iter(self._injected))]
            ids = self._injected[session_id] = set()
        return ids

    def prefetch(self, query: str, *, session_id: str = "", **kwargs) -> str:
        self._status = None  # D-10: reflects only this call
        if self._disabled or self._filter is None or not query.strip():
            return ""
        if self._embedder is None or not self._embedder.ready:  # D-06
            warm = self._warm_thread
            # R-4: other contexts never warm up, here as in initialize()
            if (
                self._ctx in ("primary", "cron")
                and not (warm and warm.is_alive())
                and self._breaker.allow()
            ):
                self._start_warm()  # also the once-per-cool-off retry of an absent database (R-1)
            return ""
        try:
            clean = self._filter.clean(query)
        except FilterRefused:
            return ""
        # in-flight before allow(): a pending probe must not be consumed by a call that cannot run
        if not self._inflight.acquire(blocking=False):
            return ""
        if not self._breaker.allow():
            self._inflight.release()
            return ""
        sid = session_id or self._session_id
        injected = self._injected_for(sid)
        first = sid not in self._nudged
        request = RecallRequest(
            query=clean, already_injected=frozenset(injected), now=datetime.now(UTC)
        )
        box: dict = {}

        def run() -> None:
            backend = None
            try:
                backend = self._get_backend("read")
                box["result"] = backend.recall(self._embedder, request)
            except Exception as e:  # noqa: BLE001 - absorbed; an abandoned thread still drops its Backend
                box["kind"] = type(e)
                # a ValueError is the caller's input (Backend.recall re-raises it): the connection is fine
                self._backend_error(
                    error_code(e),
                    type(e),
                    "read",
                    backend,
                    drop=not isinstance(e, ValueError),
                )
            finally:
                self._inflight.release()

        thread = spawn_context_thread(run, name="typedb-brain-recall")
        try:
            thread.start()
        except RuntimeError:
            self._inflight.release()
            return ""
        thread.join(self._deadline_s)
        if thread.is_alive():  # abandoned: it releases the guard itself when it ends
            self._breaker.trip()
            log.warning("typedb_brain recall deadline missed")
            self._post_notice(_DOWN, _DOWN_TEXT)
            return ""
        if "kind" in box:
            self._count_failure(box["kind"])
            return ""
        self._recovered()
        notes = box["result"].notes
        pending = self._pending if first and notes else 0  # D-20: once per session
        text = render_recall(
            notes, nudge=pending_nudge(pending, self._slug) if pending > 0 else ""
        )
        if text:
            injected.update(n.note_id for n in notes)
            self._note_used(n.note_id for n in notes)
            self._status = RecallStatus("typedb_brain", len(notes))
            self._mark(self._nudged, sid, True)
        return text

    def _note_used(self, note_ids) -> None:
        """Remember when these notes were recalled; no backend call (the writer flushes, D-12)."""
        if self._ctx != "primary" or self._writer is None:
            return
        now = datetime.now(UTC)
        with self._used_lock:
            for nid in note_ids:
                self._used.pop(nid, None)
                self._used[nid] = now
            self._cap_used()

    def _cap_used(self) -> None:
        # caller holds _used_lock
        while len(self._used) > _MAX_USED:
            del self._used[next(iter(self._used))]

    def _flush_used(self, *, force: bool = False) -> None:
        """Write the recall times, one multi-row write; the writer thread only, never raises (EVAL-09).

        A failed flush keeps its entries for the next interval; a newer recall time wins.
        """
        now = time.monotonic()
        if not force and now < self._next_flush:
            return
        self._next_flush = now + self._flush_s
        with self._used_lock:
            items, self._used = self._used, {}
        if not items:
            return
        backend = None
        try:
            backend = self._get_backend("write")
            backend.touch_last_used_many(items)
        except (
            TypeError,
            ValueError,
        ) as e:  # a bad batch must not come back every interval
            log.warning(
                "typedb_brain last_used flush dropped code=%s", type(e).__name__
            )
        except Exception as e:  # noqa: BLE001 - outage or absent database: try again next interval
            log.warning("typedb_brain last_used flush failed code=%s", error_code(e))
            self._drop_backend("write", backend)
            with self._used_lock:
                merged = dict(items)
                for (
                    nid,
                    at,
                ) in (
                    self._used.items()
                ):  # re-inserted last: insertion order stays recency
                    merged.pop(nid, None)
                    merged[nid] = max(at, items.get(nid, at))
                self._used = merged
                self._cap_used()

    def _flush_final(self) -> None:
        if time.monotonic() < self._final_by:
            self._flush_used(force=True)

    def recall_status(self):
        return self._status

    def queue_prefetch(self, query: str, *, session_id: str = "", **kwargs) -> None:
        """Deliberate no-op: the host passes the finished turn's text here, not the next query (D-07)."""
        return

    def on_session_switch(
        self,
        new_session_id: str,
        *,
        parent_session_id: str = "",
        reset: bool = False,
        rewound: bool = False,
        **kwargs,
    ) -> None:
        self._session_id = new_session_id
        if parent_session_id and not reset:
            self._inherit_coverage(parent_session_id, new_session_id)
        if reset:
            with self._cap_lock:
                self._tail = ""  # a new conversation: its first turn must not borrow the old one's end
        if reset or rewound:  # earlier injections are gone from this conversation
            self._injected.pop(new_session_id, None)
        if reset:
            self._nudged.pop(new_session_id, None)
            with self._state_lock:
                self._tools_state.pop(new_session_id, None)

    def _inherit_coverage(self, parent: str, child: str) -> None:
        """Compression rotates the session id but keeps the preserved messages (EXTR-02).

        Only the link is recorded here: the parent's captures may still be queued, so its keys are
        resolved when the child's own capture runs (_covered), after the queue has drained in order.
        """
        try:
            p, c = self._session_key(parent), self._session_key(child)
            if p != c:
                with self._cap_lock:
                    if c not in self._parents and len(self._parents) >= _MAX_SESSIONS:
                        del self._parents[next(iter(self._parents))]
                    self._parents[c] = p
        except Exception as e:  # noqa: BLE001 - a hook never raises into the host
            log.warning("typedb_brain session switch failed code=%s", error_code(e))

    def _covered(self, sid: str) -> set[str]:
        """Message keys already spooled or extracted for this session and, through compression
        switches, for its ancestors (a few levels: compression can chain)."""
        keys: set[str] = set()
        cur: str | None = sid
        for _ in range(_MAX_CHAIN):
            if cur is None:
                break
            with self._cap_lock:
                keys |= self._spooled.get(cur, set())
                parent = self._parents.get(cur)
            keys |= self._spool.covered(cur)
            cur = parent
        return keys

    # -- write path ----------------------------------------------------------------------------

    @staticmethod
    def _session_key(sid: str) -> str:
        try:
            return parse_id(sid)
        except (
            TypeError,
            ValueError,
        ):  # empty, odd or credential-shaped: store only a digest
            return (
                "h-"
                + hashlib.sha256(str(sid).encode("utf-8", "replace")).hexdigest()[:40]
            )

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages=None,
        turn_author=None,
        **kwargs,
    ) -> None:
        # turn_author is never read; messages only feed the periodic capture, which copies role and
        # content alone (api_content carries the previous recall block, D-11)
        # D-21: gated on the context bound by the latest initialize(), not on a writer from an earlier one
        if (
            self._closed
            or self._disabled
            or self._ctx != "primary"
            or self._writer is None
            or self._filter is None
        ):
            return
        try:
            self._store_turn(user_content, assistant_content, session_id, messages)
        except Exception as e:  # noqa: BLE001 - a hook never raises into the host (H-7)
            log.warning("typedb_brain sync_turn failed code=%s", error_code(e))

    def _store_turn(
        self, user_content, assistant_content, session_id, messages
    ) -> None:
        u, a = strip_fences(user_content or ""), strip_fences(assistant_content or "")
        if not u.strip() and not a.strip():
            return
        # the window is built from the bare texts, without the "user: " label: a label between two key
        # halves would hide a key split across turns from the matcher
        body = f"{u}\n\n{a}"
        with self._cap_lock:
            tail, self._tail = self._tail, body[-_TAIL_CHARS:]
        try:
            _, cu, ca = self._filter.clean_window(
                [tail, u, a]
            )  # the tail part is never stored
            clean = self._filter.clean(f"user: {cu}\n\nassistant: {ca}")
        except FilterRefused:
            self._count("refused", "filter")
            return
        eid, sid, at = (
            "ep-" + uuid.uuid4().hex,
            self._session_key(session_id or self._session_id),
            datetime.now(UTC),
        )
        self._enqueue_write(
            "episode", lambda b: b.add_episode(eid, sid, clean, recorded_at=at)
        )
        if messages is not None and self._extract_on:
            self._count_turn(sid, len(u) + len(a), messages)

    def _enqueue_write(self, label: str, fn: Callable) -> bool:
        """Every graph write is a labelled item for the single writer thread (R-5); never raises.

        False when the queue was full and the item was dropped.
        """
        try:
            self._queue.put_nowait((label, fn))
            return True
        except queue.Full:
            self._count("dropped", "queue_full")
            self._post_notice(
                _DROPPED,
                "typedb_brain: turns are being dropped, not stored: the write queue is full "
                "because TypeDB is unreachable or too slow",
            )
            return False

    def _drain(self) -> None:
        """The single writer: FIFO, retries each turn through outages, never raises."""
        try:
            self._write_loop()
        finally:  # the writer opened its own Backend, so it closes it
            with self._backend_lock:
                backend = self._backends.pop("write", None)
            if backend is not None:
                backend.close()

    def _pause(self, delay: float) -> bool:
        """Wait before a retry; True when the writer must give up (shutdown and its final drain is over)."""
        if not self._stop.is_set() and not self._stop.wait(delay):
            return False
        # shutting down: no long waits, but keep trying until the budget set by shutdown() is spent
        if time.monotonic() >= self._final_by:
            return True
        time.sleep(min(delay, 0.1))
        return False

    def _write_loop(self) -> None:
        delay = min(_RETRY_FIRST_S, self._retry_max_s)
        self._next_flush = time.monotonic() + self._flush_s
        while True:
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                if self._stop.is_set():
                    self._flush_final()
                    return
                self._flush_used()
                continue
            if item is None:
                self._queue.task_done()
                self._flush_final()
                return
            _label, write = item
            poison = timeouts = (
                0  # failures that are not an outage; timeouts on an opened Backend
            )
            while True:
                if (
                    self._latched
                ):  # an attempt for the old project must not reach another one
                    self._count("dropped", "project_switch")
                    break
                backend, opened = None, False
                try:
                    backend = self._get_backend("write")
                    opened = True
                    write(backend)
                    delay = min(_RETRY_FIRST_S, self._retry_max_s)
                    break
                except (
                    TypeError,
                    ValueError,
                ) as e:  # a malformed turn must not block the queue
                    log.warning("typedb_brain turn dropped code=%s", type(e).__name__)
                    self._count("dropped", "malformed")
                    break
                except Exception as e:  # noqa: BLE001 - outage or absent database: wait, retry the same turn
                    if self._latched:
                        continue  # the loop top drops the item
                    self._backend_error(error_code(e), type(e), "write", backend)
                    # Outages (open and read failures, and connection or timeout codes on a write) are
                    # retried for as long as they last. A failed write on an open connection may be
                    # deterministic (schema, size, permission): bounded, so it cannot block every later
                    # turn (WR-03). `poison` counts consecutive deterministic failures only.
                    code = error_code(e)
                    if opened and code == "CXN39":
                        # a healthy connection whose write keeps timing out would block every later turn;
                        # open failures never reach this count, so an outage stays unbounded (H-1)
                        timeouts += 1
                        if timeouts >= _MAX_TIMEOUTS:
                            log.warning(
                                "typedb_brain turn dropped code=CXN39 attempts=%d",
                                timeouts,
                            )
                            self._count("dropped", "write_timeout")
                            delay = min(_RETRY_FIRST_S, self._retry_max_s)
                            break
                    if is_outage_code(code):
                        poison = 0
                    elif isinstance(e, WriteFailed) or not isinstance(e, BrainError):
                        poison += 1
                        if poison >= _MAX_POISON_ATTEMPTS:
                            log.warning(
                                "typedb_brain turn dropped code=%s attempts=%d",
                                code,
                                poison,
                            )
                            self._count("dropped", "write_failed")
                            delay = min(_RETRY_FIRST_S, self._retry_max_s)
                            break
                    if self._pause(delay):
                        return  # the turn stays counted as unstored
                    delay = min(delay * 2, self._retry_max_s)
            self._queue.task_done()
            self._flush_used()

    def _count(self, which: str, why: str) -> None:
        """Count a lost turn and log (never the text) on the 1st, 2nd, 4th, 8th ... occurrence."""
        with self._counts_lock:
            n = getattr(self, which) + 1
            setattr(self, which, n)
        if n & (n - 1) == 0:
            log.warning("typedb_brain turns %s reason=%s total=%d", which, why, n)

    # -- agent tools (D-04, D-16, R-5, R-9, R-11) ------------------------------------------------

    def _mark(self, table: dict, key: str, value) -> None:
        """Set table[key], keeping at most _MAX_SESSIONS keys (the oldest goes first)."""
        with self._state_lock:
            if key not in table and len(table) >= _MAX_SESSIONS:
                del table[next(iter(table))]
            table[key] = value

    def _session_tools(self) -> _ToolState:
        with self._state_lock:
            st = self._tools_state.get(self._session_id)
        if st is None:
            st = _ToolState()
            self._mark(self._tools_state, self._session_id, st)
        return st

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """Counts user turns and keeps the last few, in memory only: they back steering notes, nothing more."""
        if (
            self._closed
            or self._ctx != "primary"
            or self._disabled
            or kwargs.get("author_is_bot")
            or not isinstance(message, str)
        ):
            return
        try:
            self._turn += 1
            self._session_tools().turns.append(
                (self._turn, strip_fences(message)[:4000])
            )
        except Exception as e:  # noqa: BLE001 - a hook never raises into the host
            log.warning("typedb_brain turn hook failed code=%s", error_code(e))

    def handle_tool_call(self, tool_name: str, args, **kwargs) -> str:
        """Always a JSON string, never an exception; refuses outside the primary context (R-9)."""
        try:
            if (
                self._ctx != "primary"
                or self._disabled
                or self._closed
                or self._filter is None
            ):
                raise _Refuse("memory tools are not available here")
            if tool_name not in TOOL_NAMES or not isinstance(args, Mapping):
                raise _Refuse("unknown tool")
            with self._tool_lock:
                return json.dumps(
                    getattr(self, "_" + tool_name)(args), ensure_ascii=False
                )
        except _Refuse as e:
            return json.dumps({"error": str(e)})
        except Exception as e:  # noqa: BLE001 - nothing may escape into the host
            code = error_code(e)
            log.warning("typedb_brain tool failed code=%s", code)
            return json.dumps({"error": code})

    def _read(self, fn):
        """fn(read Backend) with the breaker and failure accounting prefetch uses (04-REVIEW CR-01)."""
        if not self._breaker.allow():
            raise _Refuse(_UNAVAILABLE)
        backend = None
        try:
            backend = self._get_backend("read")
            out = fn(backend)
        except Exception as e:  # noqa: BLE001 - the agent gets a fixed text, never driver text
            self._backend_error(
                error_code(e),
                type(e),
                "read",
                backend,
                drop=not isinstance(e, ValueError),
            )
            self._count_failure(type(e))
            raise _Refuse(_UNAVAILABLE) from None
        self._recovered()
        return out

    def _queue_write(self, label: str, fn: Callable) -> None:
        if self._writer is None:
            raise _Refuse("memory is read-only in this session")
        if not self._enqueue_write(label, fn):
            raise _Refuse("write queue is full; try again later")

    def _need_embedder(self) -> None:
        if self._embedder is None or not self._embedder.ready:
            raise _Refuse(_UNAVAILABLE)

    def _resolve_id(self, value) -> str:
        """The note id behind a #short id this session has shown; unseen ids are refused (R-11)."""
        short = parse_short_id(value)
        note_id = None if short is None else self._session_tools().seen.get(short)
        if note_id is None:
            raise _Refuse(
                "unknown id: use an id shown in this session's recall or review output"
            )
        return note_id

    def _memory_recall(self, args) -> dict:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise _Refuse("query must be a non-empty string")
        try:
            clean = self._filter.clean(query)
        except FilterRefused:
            raise _Refuse("query refused") from None
        self._need_embedder()
        request = RecallRequest(query=clean, now=datetime.now(UTC))
        notes = self._read(lambda b: b.recall(self._embedder, request)).notes
        self._session_tools().see(n.note_id for n in notes)
        return {"ok": True, "count": len(notes), "recall": render_recall(notes)}

    def _memory_remember(self, args) -> dict:
        text, category = args.get("text"), args.get("category")
        try:
            kind = NoteKind(category)
        except (ValueError, TypeError):
            raise _Refuse("unknown category") from None
        try:
            clean = self._filter.clean(strip_fences(text).strip())
        except (FilterRefused, TypeError, AttributeError):
            raise _Refuse("text refused") from None
        if is_masked(clean) or not 15 <= len(clean) <= 400:
            raise _Refuse("text refused: 15 to 400 characters and no secrets")
        self._need_embedder()
        if self._writer is None:
            raise _Refuse("memory is read-only in this session")
        ids = category_ids(self._slug, clean)
        (vector,) = self._embedder.embed_documents([clean])

        def known(b) -> bool:  # the exact tier, then a near duplicate (R-2)
            if b.existing_ids(list(ids.values())):
                return True
            cfg = ReconcileConfig.for_model(b.embedding.model_id)
            near = b.neighbours(vector, limit=1, floor=cfg.t_dup)
            return (
                bool(near)
                and band(near[0].score, clean, near[0].content, cfg) == "duplicate"
            )

        if self._read(known):
            return {"ok": True, "status": "already known"}
        st, note_id = self._session_tools(), ids[kind]
        backed = supported_by(clean, tuple(t for _, t in st.turns))
        sid, at = self._session_key(self._session_id), datetime.now(UTC)
        plan = CommitPlan(
            Origin.AGENT_TOOL,
            at,
            notes=(
                PlannedNote(note_id, kind, clean, at, Origin.AGENT_TOOL, tuple(vector)),
            ),
            derivations=(
                PlannedDerivation(
                    note_id,
                    sid,
                    EvidenceRole.USER if backed else EvidenceRole.ASSISTANT,
                ),
            ),
            reviews=(
                (PlannedReview(note_id, Decision.ACCEPTED, actor_id("remember", sid)),)
                if backed and kind in STEERING
                else ()
            ),
        )
        self._queue_write("remember", lambda b: b.commit(plan))
        st.see([note_id])
        out = {"ok": True, "queued": True, "id": "#" + short_id(note_id)}
        if backed or kind not in STEERING:
            return {**out, "status": "live"}
        return {
            **out,
            "status": "candidate",
            "message": "Stored as a candidate: it is not recalled until the user accepts it.",
        }

    def _memory_review_list(self, args) -> dict:
        found = self._read(lambda b: ReviewService(b).pending())
        shown = found[:_MAX_LISTED]
        st = self._session_tools()
        st.see(n.note_id for n in shown)
        st.listed, st.listed_at = {n.note_id for n in shown}, self._turn
        st.used.clear()
        out = {
            "ok": True,
            "count": len(shown),
            "pending": [
                {
                    "id": "#" + short_id(n.note_id),
                    "kind": n.kind,
                    "date": n.valid_from.astimezone(UTC).strftime("%Y-%m-%d"),
                    "text": inert_line(n.content)[:300],
                }
                for n in shown
            ],
        }
        if len(found) > len(shown):
            out["more"] = len(found) - len(shown)
        return out

    def _decide(self, args, decision: Decision) -> dict:
        note_id, st = self._resolve_id(args.get("id")), self._session_tools()
        if note_id not in st.listed:
            raise _Refuse("not a listed candidate: call memory_review_list first")
        # the user's own latest reply, made after the list, must name this note and not say the opposite
        # (D-04, SAFE-04): a later unrelated turn, a stale reply, or an instruction injected into the
        # agent's context is not intent. One reply authorises each named id once.
        turn_no, reply = st.turns[-1] if st.turns else (-1, "")
        if turn_no <= st.listed_at:
            raise _Refuse(
                "the user must reply to the list first: ask them, then call again after their next message"
            )
        if (turn_no, note_id) in st.used or not names_decision(
            reply, short_id(note_id), accept=decision is Decision.ACCEPTED
        ):
            raise _Refuse(
                f"ask the user to reply naming the id, for example '#{short_id(note_id)} "
                f"{'accept' if decision is Decision.ACCEPTED else 'reject'}', then call again"
            )
        rec = self._read(lambda b: b.note_record(note_id))
        if rec is None or rec.summary.status != "candidate":
            raise _Refuse("not a pending candidate")
        by = actor_id("chat", self._session_key(self._session_id))

        def write(b) -> None:
            service = ReviewService(b)
            (service.accept if decision is Decision.ACCEPTED else service.reject)(
                note_id, decided_by=by
            )

        self._queue_write("review", write)
        st.listed.discard(note_id)
        st.used.add((turn_no, note_id))
        return {"ok": True, "queued": True, "decision": decision.value}

    def _memory_review_accept(self, args) -> dict:
        return self._decide(args, Decision.ACCEPTED)

    def _memory_review_reject(self, args) -> dict:
        return self._decide(args, Decision.REJECTED)

    def _memory_link(self, args) -> dict:
        try:
            link = LinkKind(args.get("kind").strip().lower())
        except (ValueError, AttributeError):
            raise _Refuse(
                "kind must be supports, refines, contradicts or related"
            ) from None
        a, b = self._resolve_id(args.get("a")), self._resolve_id(args.get("b"))
        if a == b:
            raise _Refuse("a note cannot be linked to itself")

        def both_live(backend) -> bool:
            recs = [backend.note_record(i) for i in (a, b)]
            return all(r is not None and r.summary.status == "live" for r in recs)

        if not self._read(both_live):
            raise _Refuse("both notes must be live")
        plan = CommitPlan(
            Origin.AGENT_TOOL, datetime.now(UTC), links=(PlannedLink(link, a, b),)
        )
        self._queue_write("link", lambda backend: backend.commit(plan))
        return {"ok": True, "queued": True, "link": link.value}

    # -- extraction: capture hooks (synchronous, fast, never raise) ----------------------------

    @staticmethod
    def _extraction_enabled() -> bool:
        """memory.extraction in config.yaml; on by default, false/off/no/0 switch it off (R-10).

        Unreadable config fails closed: nothing may leave for a model when the user's choice is unknown.
        """
        try:
            from hermes_cli.config import cfg_get, load_config_readonly

            raw = cfg_get(load_config_readonly(), "memory", "extraction")
        except Exception:  # noqa: BLE001
            return False
        if isinstance(raw, str):
            return raw.strip().lower() not in _OFF_VALUES
        return raw not in (False, 0)

    def _start_extract(self) -> None:
        """Resolve the spool and start the extraction thread once (D-21); without a spool nothing is captured."""
        self._extract_on = self._extraction_enabled()
        if self._spool is None:
            try:
                root = self._spool_root
                if root is None:
                    from plugins.plugin_storage import plugin_data_dir

                    root = plugin_data_dir("typedb_brain")
                self._spool = Spool(root)
            except Exception as e:  # noqa: BLE001 - no spool means no extraction, never a crash
                log.warning("typedb_brain spool unavailable code=%s", error_code(e))
                return
        if self._extractor and self._extractor.is_alive():
            return
        try:
            thread = spawn_context_thread(self._extract_loop, name=_EXTRACT_NAME)
            thread.start()
            self._extractor = thread
        except RuntimeError:
            log.warning("typedb_brain extraction not started code=RuntimeError")

    def _hooks_ready(self) -> bool:
        return (
            not self._closed
            and not self._disabled
            and self._ctx == "primary"
            and self._writer is not None
            and self._extractor is not None
            and self._spool is not None
            and self._filter is not None
        )

    def _remember(self, sid: str, keys) -> None:
        with self._cap_lock:
            if sid not in self._spooled and len(self._spooled) >= _MAX_SESSIONS:
                del self._spooled[next(iter(self._spooled))]
            self._spooled.setdefault(sid, set()).update(keys)

    def _submit(self, job: Job) -> None:
        self._spool.write(job)
        try:
            self._xqueue.put_nowait(job.job_id)
        except queue.Full:  # stays spooled: the next session's catch-up takes it
            pass

    @staticmethod
    def _rows(messages) -> list[dict]:
        """role, content, the summary marker and the raw-cut flag of each message, copied; api_content and
        the rest stay behind (T-05-32).

        A tool message longer than _TOOL_RAW is cut to _TOOL_RAW - _TOOL_MARGIN, back to its last line
        break within that margin when there is one, and flagged: eligible_turns drops a flagged row whose
        filtered text is short, so no text next to the cut is ever stored (WR-06).
        """
        rows = []
        for m in messages:
            if not isinstance(m, Mapping):
                continue
            c, cut = m.get("content"), bool(m.get(RAW_CUT_KEY))
            if m.get("role") == "tool" and isinstance(c, str) and len(c) > _TOOL_RAW:
                c, cut = c[: _TOOL_RAW - _TOOL_MARGIN], True
                nl = c.rfind("\n", len(c) - _TOOL_MARGIN)
                c = c[:nl] if nl >= 0 else c
            rows.append(
                {
                    "role": m.get("role"),
                    "content": c,
                    "_compressed_summary": m.get("_compressed_summary"),
                    RAW_CUT_KEY: cut,
                }
            )
        return rows

    @staticmethod
    def _newest(messages) -> tuple[list[dict], str, int]:
        """(copies of the newest messages within _CAPTURE_CAP, the end of the message before them, skipped).

        Only role, content and the compressed-summary marker are copied: api_content and every other key stay
        behind (T-05-32). clean_window refuses more than 1 MiB, so older messages are left out and counted.
        """
        rows = TypeDBBrainProvider._rows(messages)
        picked, total, cut = [], 0, len(rows)
        for i in range(len(rows) - 1, -1, -1):
            c = rows[i]["content"]
            size = len(c) if isinstance(c, str) else len(str(c))
            if size > _CAPTURE_CAP:
                continue  # one message that alone cannot be vouched for is skipped, not the session
            if total + size > _CAPTURE_CAP:
                break
            total += size
            picked.append(rows[i])
            cut = i
        picked.reverse()
        before = rows[cut - 1]["content"] if cut > 0 else ""
        lead = strip_fences(before)[-_TAIL_CHARS:] if isinstance(before, str) else ""
        return picked, lead, len(rows) - len(picked)

    def _capture(self, messages, session_id: str, reason: str) -> None:
        """Hook side: copy the messages and hand them to the extraction thread, then return at once (WR-07).

        The filter, the ledger read and the spool writes happen in _capture_now. A full queue runs it here,
        so a capture is never lost. Never raises.
        """
        if not self._hooks_ready() or not self._extract_on:
            return
        try:
            job = _Capture(
                self._rows(messages or []),
                self._session_key(session_id or self._session_id),
                reason,
            )
            try:
                self._cqueue.put_nowait(job)
            except queue.Full:
                self._capture_now(job)
        except Exception as e:  # noqa: BLE001 - a hook never raises into the host
            log.warning(
                "typedb_brain capture failed reason=%s code=%s", reason, error_code(e)
            )

    def _capture_now(self, job: _Capture) -> None:
        """Filter and spool the uncovered part of a conversation as window jobs (D-08, D-09).

        A key split across two windows is caught because every capture filters the newest messages as one
        list and only then subtracts what is covered; the one cut that remains (the cap) gets a lead.
        """
        sid, reason = job.sid, job.reason
        if not self._hooks_ready() or not self._extract_on:
            return
        try:
            picked, lead, skipped = self._newest(job.rows)
            if skipped:
                log.warning(
                    "typedb_brain capture left out messages=%d reason=%s",
                    skipped,
                    reason,
                )
            done = self._covered(sid)
            turns = [
                t
                for t in eligible_turns(picked, self._filter, lead=lead)
                if t.key not in done
            ]
            now = datetime.now(UTC)
            for window in split_windows(turns, max_chars=self._window_chars):
                if not worth_extracting(window):
                    continue  # kept for a later, larger window: its keys are not remembered
                keys = [t.key for t in window]
                self._submit(
                    Job(
                        job_id_for(self._slug, EXTRACTION_VERSION, keys),
                        "window",
                        self._slug,
                        sid,
                        EXTRACTION_VERSION,
                        now,
                        window,
                    )
                )
                self._remember(sid, keys)
        except FilterRefused:
            self._count("refused", "filter")
        except Exception as e:  # noqa: BLE001 - a hook never raises into the host
            log.warning(
                "typedb_brain capture failed reason=%s code=%s", reason, error_code(e)
            )

    def _count_turn(self, sid: str, chars: int, messages) -> None:
        """Periodic windows: after window_turns turns or window_chars characters since the last one."""
        with self._cap_lock:
            if sid not in self._periodic and len(self._periodic) >= _MAX_SESSIONS:
                del self._periodic[next(iter(self._periodic))]
            n = self._periodic.setdefault(sid, [0, 0])
            n[0] += 1
            n[1] += chars
            due = n[0] >= self._window_turns or n[1] >= self._window_chars
            if due:
                self._periodic.pop(sid, None)
        if due:
            self._capture(messages, sid, "periodic")

    def on_session_end(self, messages, **kwargs) -> None:
        self._capture(messages, "", "session_end")

    def on_pre_compress(self, messages, **kwargs) -> str:
        self._capture(messages, "", "pre_compress")
        return ""  # nothing is added to the summary prompt

    def on_memory_write(
        self, action: str, target: str, content: str, metadata=None, **kwargs
    ) -> None:
        """MEMORY.md mirror (D-17): target "memory" only; needs no LLM, so the extraction switch is not consulted."""
        if (
            not self._hooks_ready()
            or target != "memory"
            or action not in ("add", "replace", "remove")
            or not isinstance(content, str)
        ):
            return
        try:
            previous = (metadata or {}).get("previous_content")
            previous = (
                previous if isinstance(previous, str) and previous.strip() else None
            )
            if not content.strip() or (action == "remove" and previous is None):
                return
            op = MirrorOp(
                action,
                self._filter.clean(content),
                None if previous is None else self._filter.clean(previous),
            )
            sid, now = self._session_key(self._session_id), datetime.now(UTC)
            self._submit(
                Job(
                    mirror_job_id(sid, op, now),
                    "mirror",
                    self._slug,
                    sid,
                    EXTRACTION_VERSION,
                    now,
                    mirror=op,
                )
            )
        except FilterRefused:
            self._count("refused", "filter")
        except Exception as e:  # noqa: BLE001
            log.warning("typedb_brain mirror failed code=%s", error_code(e))

    # -- extraction thread -----------------------------------------------------------------------

    def _extraction_off(self) -> None:
        """The host refused the extraction task: one fixed notice, nothing more is sent, jobs stay spooled (R-7)."""
        if self._extract_on:
            self._extract_on = False
            self._post_notice(_EXTRACTION_OFF, _EXTRACTION_OFF_TEXT)

    def _wait_embedder(self) -> bool:
        """The warm-up thread loads the model; False when shutdown came first."""
        while not (self._embedder is not None and self._embedder.ready):
            if self._stop.wait(0.25):
                return False
            self._drain_captures()  # a capture never waits for the model download
        return True

    def _enqueue_pending(self) -> None:
        """Queue this project's spooled jobs this instance has not handled; other projects' and unreadable
        files are skipped and stay on disk, so they never use up the queue (WR-02)."""
        if (
            self._ctx != "primary" or self._latched
        ):  # H-6: the context bound by the latest initialize()
            return
        done = self._worker.attempted if self._worker is not None else (lambda _: False)
        try:
            for job_id in self._spool.pending(self._slug):
                if not done(job_id):
                    self._xqueue.put_nowait(job_id)
        except (OSError, queue.Full):
            pass

    def _extract_loop(self) -> None:
        """Runs spooled jobs one at a time: LLM and embedding here, every graph write on the writer (D-12)."""
        try:
            self._enqueue_pending()  # jobs a former session left behind
            scanned = time.monotonic()
            while True:
                self._drain_captures()
                try:
                    job_id = self._xqueue.get(timeout=0.25)
                except queue.Empty:
                    if self._stop.is_set():
                        return
                    if time.monotonic() - scanned >= _RESCAN_S:
                        # a job dropped on a full queue, or left by a graph outage, is found again (WR-02)
                        self._enqueue_pending()
                        scanned = time.monotonic()
                    continue
                if job_id is None or self._stop.is_set() or not self._wait_embedder():
                    return
                self._extract_one(job_id)
        finally:  # the thread opened its own Backend, so it closes it
            with self._backend_lock:
                backend = self._backends.pop("extract", None)
            if backend is not None:
                backend.close()

    def _extract_one(self, job_id: str) -> None:
        if self._ctx != "primary" or self._latched:  # H-6
            return
        backend = None
        try:
            backend = self._get_backend("extract")
            if self._worker is None:
                self._worker = ExtractionWorker(
                    project=self._slug,
                    spool=self._spool,
                    secret_filter=self._filter,
                    cfg=ReconcileConfig.for_model(backend.embedding.model_id),
                    max_attempts=self._max_attempts,
                )
            if not self._extract_on:
                llm = _NoLlm()
            elif self._llm is not None:
                llm = self._llm
            else:
                llm = self._llm = self._make_llm()
            out = self._worker.process(
                job_id,
                graph=backend,
                llm=llm,
                embedder=self._embedder,
                enqueue=self._enqueue_write,
            )
            if out == "disabled":
                self._extraction_off()
            self._refresh_pending(backend)
        except (
            BrainError
        ) as e:  # a graph read failed: the job stays spooled for a later session
            if not self._closed:
                log.warning(
                    "typedb_brain extraction read failed code=%s", error_code(e)
                )
                self._drop_backend("extract", backend)
        except Exception as e:  # noqa: BLE001 - nothing may escape a worker thread
            log.warning("typedb_brain extraction failed code=%s", error_code(e))

    def _drain_captures(self, deadline: float | None = None) -> None:
        """Spool the captures queued by the hooks; runs on the extract thread, and at shutdown (WR-07).

        With a deadline (shutdown) no new capture is taken after it passes; the rest stays queued (IN-13).
        """
        while deadline is None or time.monotonic() < deadline:
            try:
                item = self._cqueue.get_nowait()
            except queue.Empty:
                return
            self._capture_now(item)

    def shutdown(self) -> None:
        # the writer makes one last attempt at what is queued, until this budget is spent (WR-01)
        self._final_by = time.monotonic() + _FINAL_DRAIN_S
        self._stop.set()
        sentinel = 1
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            sentinel = (
                0  # the writer ends on its own once the queue is empty and _stop is set
            )
        if (
            self._extractor is not None
        ):  # first: a hung LLM call must not eat the writer's budget
            try:
                self._xqueue.put_nowait(None)
            except queue.Full:
                pass  # the loop ends on its own: _stop is set
            self._extractor.join(timeout=_XJOIN_S)
            # a capture queued behind a long job is still spooled before we go, within a budget
            self._drain_captures(deadline=time.monotonic() + _CAPTURE_DRAIN_S)
        if self._writer is not None:
            self._writer.join(timeout=_JOIN_S)
        with self._backend_lock:
            self._closed = True  # a late thread can no longer open a Backend
            backends = list(self._backends.values())
            self._backends.clear()
        for backend in backends:
            backend.close()
        # the sentinel is done only once every turn before it is, so a pending one means turns remain
        unstored = max(0, self._queue.unfinished_tasks - sentinel)
        if self._writer is not None and (unstored or self.dropped or self.refused):
            log.warning(
                "typedb_brain shutdown dropped=%d refused=%d unstored=%d",
                self.dropped,
                self.refused,
                unstored,
            )
