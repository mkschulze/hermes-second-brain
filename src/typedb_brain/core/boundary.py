"""Value boundary for TypeQL: what may reach a bound parameter or the query text.

Facts: docs/driver-facts.md F2 (NUL truncated by the driver), F3 (lone surrogate raises),
F5/F6 (the similarity threshold must be a numeric literal, never bound).
"""

import math


def _check_utf8(s: str) -> None:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError as e:
        raise ValueError("text is not valid UTF-8 (lone surrogate?)") from e


def bindable_text(s: str) -> str:
    """Free text made safe to bind: NUL is stripped (the driver would silently truncate there)."""
    if not isinstance(s, str):
        raise TypeError(f"text must be str, got {type(s).__name__}")
    s = s.replace("\x00", "")
    _check_utf8(s)
    return s


def bindable_key(s: str) -> str:
    """A @key value: NUL is rejected, since two keys differing after a NUL would collide."""
    if not isinstance(s, str):
        raise TypeError(f"key must be str, got {type(s).__name__}")
    if "\x00" in s:
        raise ValueError("key contains NUL")
    _check_utf8(s)
    return s


def threshold_literal(x: float) -> str:
    """Similarity threshold as query text."""
    x = float(x)
    # The server grammar requires a numeric literal here (REP257), so this is the only threshold text allowed into a query.
    if not math.isfinite(x) or not -1.0 <= x <= 1.0:
        raise ValueError(
            f"cosine threshold must be finite and within [-1, 1], got {x!r}"
        )
    return repr(x)
