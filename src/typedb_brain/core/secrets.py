"""The one choke point for free text (D-12): nothing reaches TypeDB, an embedder or an LLM unless it
passed SecretFilter.clean. Local layer first and primary, optional Hermes egress layer second (D-11).
Fails closed: any error means FilterRefused and no text. Nothing in here logs, prints or puts input
text into an exception.

Phase 3's embedder and Phase 5's extractor must call ensure_clean on their text arguments too.
"""

import os
import re
from collections.abc import Callable, Iterable
from typing import Self

from .boundary import bindable_text

REDACTED = "[REDACTED]"
# Hermes' redact_for_egress returns exactly this when its redactor raised (fail closed).
EGRESS_UNAVAILABLE = "[redaction-unavailable]"

_CLEAN_TOKEN = object()


class FilterRefused(Exception):
    """The filter could not guarantee clean text; the text is dropped, never stored."""

    def __init__(self) -> None:
        super().__init__("secret filter refused the text")


class CleanText(str):
    """Text that went through SecretFilter. Guard against mistakes, not malice (ASVS L1)."""

    __slots__ = ()

    def __new__(cls, value: str, *, _token: object = None) -> Self:
        if _token is not _CLEAN_TOKEN:
            raise TypeError("use SecretFilter.clean()")
        return super().__new__(cls, value)


def ensure_clean(value: object) -> CleanText:
    if type(value) is not CleanText:
        raise TypeError("free text must come from SecretFilter.clean()")
    return value


_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASS|CREDENTIAL", re.IGNORECASE)


def env_secret_values(environ: "os._Environ[str] | dict[str, str]" = os.environ):
    """Values of secret-named variables, 8+ characters (shorter ones would mask ordinary words)."""
    return tuple(
        v for k, v in environ.items() if _SECRET_NAME.search(k) and len(v) >= 8
    )


_ANTHROPIC = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _spans(text: str, exact: Iterable[str]) -> list[tuple[int, int]]:
    spans = [m.span() for m in _ANTHROPIC.finditer(text)]
    for value in exact:
        if len(value) >= 8:
            spans += [m.span() for m in re.finditer(re.escape(value), text)]
    return spans


def redact(text: str, exact: Iterable[str] = ()) -> str:
    out, pos = [], 0
    for s, e in _merge(_spans(text, tuple(exact))):
        out += [text[pos:s], REDACTED]
        pos = e
    return "".join(out) + text[pos:]


class SecretFilter:
    def __init__(
        self,
        *,
        exact_values: Callable[[], Iterable[str]] = env_secret_values,
        egress: Callable[[str], str] | None = None,
    ) -> None:
        self._exact_values = exact_values
        self._egress = egress

    def clean(self, text: str) -> CleanText:
        try:
            # NUL is stripped before matching so a NUL-split key re-forms and is caught.
            result = redact(bindable_text(text), tuple(self._exact_values()))
            if self._egress is not None:
                result = self._egress(result)
            if EGRESS_UNAVAILABLE in result:
                raise FilterRefused
            return CleanText(result, _token=_CLEAN_TOKEN)
        except Exception:  # noqa: BLE001 - fail closed: every failure is a refusal
            raise FilterRefused from None
