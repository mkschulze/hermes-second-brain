"""Stand-ins for the Backend and its opener, so the contract tests need no TypeDB (Phase 4 read path)."""

import threading
import time
from datetime import UTC, datetime

from fake_graph import FakeGraph

from typedb_brain.adapters.typedb.errors import ReadFailed, WriteFailed
from typedb_brain.backend import EXTRACT_TIMEOUT_MS, RECALL_TIMEOUT_MS
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.recall import RecalledNote, RecallResult

EMBEDDING = EmbeddingConfig(
    model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)


SLUG = "my_proj"
ENV = {
    "TYPEDB_BRAIN_ADDRESS": "127.0.0.1:1760",
    "TYPEDB_BRAIN_USERNAME": "brain-user",
    "TYPEDB_BRAIN_PASSWORD": "s3cret-test-pass",
}
UNSET = object()


def make_note(note_id: str, content: str = "a stored note", kind: str = "fact"):
    return RecalledNote(
        note_id=note_id,
        kind=kind,
        content=content,
        valid_from=datetime(2026, 12, 1, tzinfo=UTC),
        score=1.0,
        chars=len(content),
        status="current",
    )


# what the extraction worker and the writer call on a Backend (GraphPort, commit, mark_batch)
GRAPH_CALLS = frozenset(
    {
        "covered_keys",
        "existing_ids",
        "origins",
        "neighbours",
        "batch_state",
        "commit",
        "mark_batch",
        "list_notes",
        "note_record",
        "pending_count",
        "record_review",
        "retract",
        "touch_last_used_many",
    }
)

N1, N2 = make_note("n1", "first note"), make_note("n2", "second note")


class FakeBackend:
    """Honours already_injected like the engine does. Knobs: hang (block until set), hang_s (sleep, then
    ReadFailed("TIMEOUT"): a call the driver timed out, or a slow embedder), exc (raise at once).
    The graph methods run on a FakeGraph (`graph`); `graph_calls` records (role, method, thread name)."""

    def __init__(self, notes=()) -> None:
        self.embedding = EMBEDDING
        self.notes = tuple(notes)
        self.hang: threading.Event | None = None
        self.hang_s: float | None = None
        self.exc: BaseException | None = None
        self.calls = 0
        self.requests = []
        self.closed = 0
        self.episodes = []
        self.store_block: threading.Event | None = None
        self.store_exc: BaseException | None = None
        self.store_fail_n = 0  # fail this many add_episode calls with WriteFailed(store_fail_code), then work
        self.store_fail_code = "CXN04"  # connection refused, as run_write reports it
        self.write_threads: list[str] = []
        self.write_types: list[type] = []
        self.graph = FakeGraph()
        self.graph_calls: list[tuple[str, str, str]] = []
        self._lock = threading.Lock()

    def graph_call(self, role: str, name: str, *args, **kwargs):
        self.graph_calls.append((role, name, threading.current_thread().name))
        return getattr(self.graph, name)(*args, **kwargs)

    def recall(self, embedder, request):
        with self._lock:
            self.calls += 1
            self.requests.append(request)
        if self.hang is not None:
            self.hang.wait()
        if self.hang_s is not None:
            time.sleep(self.hang_s)
            raise ReadFailed("TIMEOUT")
        if self.exc is not None:
            raise self.exc
        notes = tuple(
            n for n in self.notes if n.note_id not in request.already_injected
        )
        return RecallResult(notes=notes, empty_reason=None, timings_ms={})

    def add_episode(self, episode_id, session_id, transcript, *, recorded_at):
        if self.store_block is not None:
            self.store_block.wait()
        if self.store_fail_n > 0:
            self.store_fail_n -= 1
            raise WriteFailed(self.store_fail_code)
        if self.store_exc is not None:
            raise self.store_exc
        self.write_threads.append(threading.current_thread().name)
        self.write_types.append(type(transcript))
        self.episodes.append((episode_id, session_id, str(transcript), recorded_at))
        return True

    def handle(self, timeout_ms=None) -> "FakeHandle":
        return FakeHandle(self, timeout_ms)


class FakeHandle:
    """One open() of the FakeBackend, like one driver connection: its own close(), and no call works
    on it once it is closed, nor completes if it was closed while the call was in flight (CR-01)."""

    def __init__(self, owner: FakeBackend, timeout_ms) -> None:
        self.owner = owner
        self.embedding = owner.embedding
        self.timeout_ms = timeout_ms
        self.is_closed = False

    @property
    def role(self) -> str:
        return {RECALL_TIMEOUT_MS: "read", EXTRACT_TIMEOUT_MS: "extract"}.get(
            self.timeout_ms, "write"
        )

    def _guard(self) -> None:
        if self.is_closed:
            raise ReadFailed("CLOSED")

    def recall(self, embedder, request):
        self._guard()
        out = self.owner.recall(embedder, request)
        self._guard()
        return out

    def add_episode(self, episode_id, session_id, transcript, *, recorded_at):
        self._guard()
        out = self.owner.add_episode(
            episode_id, session_id, transcript, recorded_at=recorded_at
        )
        self._guard()
        return out

    def __getattr__(self, name):
        if name not in GRAPH_CALLS:
            raise AttributeError(name)

        def call(*args, **kwargs):
            self._guard()
            return self.owner.graph_call(self.role, name, *args, **kwargs)

        return call

    def close(self) -> None:
        self.is_closed = True
        self.owner.closed += 1


class backend_factory:
    """An open_backend-compatible callable: counts opens, records the opening thread and each handle,
    raises open_exc. Every open returns a fresh FakeHandle on the one FakeBackend."""

    def __init__(self, backend: FakeBackend) -> None:
        self.backend = backend
        self.opens = 0
        self.threads: list[str] = []
        self.handles: list[FakeHandle] = []
        self.open_exc: BaseException | None = None

    def __call__(self, settings, naming, slug, *, timeout_ms=None):
        self.opens += 1
        self.threads.append(threading.current_thread().name)
        if self.open_exc is not None:
            raise self.open_exc
        self.handles.append(self.backend.handle(timeout_ms))
        return self.handles[-1]


def fetch_stub(events, *, on_fetch=None, exc=None, block=None):
    """A fetch_model stand-in: records ("fetch", model_id, cache_dir, thread name), then waits on `block`,
    raises `exc`, or calls `on_fetch` (the test makes its embedder available there). Never downloads."""

    def fetch(model_id, cache_dir=None):
        events.append(("fetch", model_id, cache_dir, threading.current_thread().name))
        if block is not None:
            block.wait()
        if exc is not None:
            raise exc
        if on_fetch is not None:
            on_fetch()
        return cache_dir

    return fetch


def join_warmup(timeout: float = 5.0) -> None:
    """Wait for every running warm-up thread, so a test sees the state it left behind."""
    for t in threading.enumerate():
        if t.name == "typedb-brain-warmup":
            t.join(timeout)
            assert not t.is_alive(), "warm-up did not finish"
