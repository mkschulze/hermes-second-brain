"""Circuit breaker for the recall path (D-05). Pure, stdlib only.

Closed: calls pass. After `threshold` consecutive failures, or one trip() (a missed deadline), it opens:
calls are refused until the cool-off ends, then exactly one probe call is admitted. A failing probe
re-opens at once; a successful one closes the breaker.
"""

import threading
import time
from collections.abc import Callable


class Breaker:
    __slots__ = ("_clock", "_fails", "_lock", "_open_until", "_threshold", "cooloff_s")

    def __init__(
        self,
        *,
        threshold: int = 2,
        cooloff_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if threshold < 1:
            raise ValueError("threshold must be at least 1")
        if cooloff_s <= 0:
            raise ValueError("cooloff_s must be positive")
        self._threshold = threshold
        self.cooloff_s = cooloff_s
        self._clock = clock
        self._lock = threading.Lock()
        self._fails = 0
        self._open_until = 0.0

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._fails >= self._threshold

    def allow(self) -> bool:
        with self._lock:
            if self._fails < self._threshold:
                return True
            now = self._clock()
            if now >= self._open_until:
                self._open_until = now + self.cooloff_s  # the single half-open probe
                return True
            return False

    def ok(self) -> bool:
        """Close the breaker; True when it was open."""
        with self._lock:
            was_open = self._fails >= self._threshold
            self._fails = 0
            return was_open

    def fail(self) -> bool:
        """Count a failure; True only when this call opened a closed breaker."""
        with self._lock:
            was_closed = self._fails < self._threshold
            self._fails += 1
            if self._fails >= self._threshold:
                self._open_until = self._clock() + self.cooloff_s
            return was_closed and self._fails >= self._threshold

    def trip(self) -> bool:
        """Open at once (a deadline miss); True when it was closed."""
        with self._lock:
            was_closed = self._fails < self._threshold
            self._fails = self._threshold
            self._open_until = self._clock() + self.cooloff_s
            return was_closed
