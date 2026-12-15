"""Stand-ins for the Backend and its opener, so the contract tests need no TypeDB (Phase 4 read path)."""

import threading
import time
from datetime import UTC, datetime

from typedb_brain.adapters.typedb.errors import ReadFailed
from typedb_brain.core.project import EmbeddingConfig
from typedb_brain.core.recall import RecalledNote, RecallResult

EMBEDDING = EmbeddingConfig(
    model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)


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


class FakeBackend:
    """Honours already_injected like the engine does. Knobs: hang (block until set), hang_s (sleep, then
    ReadFailed("TIMEOUT"): a call the driver timed out, or a slow embedder), exc (raise at once)."""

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
        self._lock = threading.Lock()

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
        if self.store_exc is not None:
            raise self.store_exc
        self.episodes.append((episode_id, session_id, str(transcript), recorded_at))
        return True

    def close(self) -> None:
        self.closed += 1


class backend_factory:
    """An open_backend-compatible callable: counts opens, records the opening thread, raises open_exc."""

    def __init__(self, backend: FakeBackend) -> None:
        self.backend = backend
        self.opens = 0
        self.threads: list[str] = []
        self.open_exc: BaseException | None = None

    def __call__(self, settings, naming, slug):
        self.opens += 1
        self.threads.append(threading.current_thread().name)
        if self.open_exc is not None:
            raise self.open_exc
        return self.backend


def join_warmup(timeout: float = 5.0) -> None:
    """Wait for every running warm-up thread, so a test sees the state it left behind."""
    for t in threading.enumerate():
        if t.name == "typedb-brain-warmup":
            t.join(timeout)
            assert not t.is_alive(), "warm-up did not finish"
