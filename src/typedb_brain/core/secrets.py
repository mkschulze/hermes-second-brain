"""The one choke point for free text (D-12): nothing reaches TypeDB, an embedder or an LLM unless it
passed SecretFilter.clean. Local layer first and primary, optional Hermes egress layer second (D-11).
Fails closed: any error means FilterRefused and no text. Nothing in here logs, prints or puts input
text into an exception.

Credentials only (D-05): no personal-identifier patterns. Tighter matching (D-04): a suspected key
body must contain a digit or a symbol (anything but an ASCII letter or hyphen), so hyphenated prose
is not masked; the price is a documented list of accepted false negatives in tests/secret_corpus.py.
The exception (D-04 amendment): an explicit "keyword = value" or "keyword: value" assignment masks
any value of 8+ characters.

Phase 3's embedder and Phase 5's extractor must call ensure_clean on their text arguments too.
"""

import bisect
import itertools
import os
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import NamedTuple, Self

from .boundary import bindable_text

REDACTED = "[REDACTED]"
# Hermes' redact_for_egress returns exactly this when its redactor raised (fail closed).
EGRESS_UNAVAILABLE = "[redaction-unavailable]"

# Input beyond this is refused (fail closed): the matchers are bounded per start, not per text.
MAX_TEXT_CHARS = 1 << 20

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


class _Family(NamedTuple):
    name: str
    regex: re.Pattern[str]
    body_rule: bool  # D-04: the named group "body" must hold a digit or symbol
    squash: (
        re.Pattern[str] | None
    )  # boundary-less twin for the split-key pass, prefix-shaped only
    rescan: bool = (
        False  # keyword families: look for a nested keyword inside the matched value
    )


def _family(
    name: str, pattern: str, *, body_rule: bool, squash: bool, rescan: bool = False
) -> _Family:
    twin = re.compile(pattern.replace(r"\b", "")) if squash else None
    return _Family(name, re.compile(pattern), body_rule, twin, rescan)


# One keyword list for the key=value and the prose form (finding 1). Password-like names accept
# numeric-only values; token-like names need a letter in the value so max_tokens=128000 stays
# untouched (finding 6). PASS must be a whole word (not bypass/compass).
# A bare upper-case PWD is the shell's working directory only when it starts a token (not after ";",
# as in an ODBC string) and its value is a path with no ";" or "=" in it (not "UID=sa;PWD=/x;...").
_SHELL_PWD = r"(?<![A-Za-z0-9_;])PWD\b['\"]?\s*[=:]\s*['\"]?(?:[/~]|[A-Za-z]:[\\/])[^\s;=]{0,512}(?:\s|\Z)"
_KW_SECRET = (
    r"P[A4]SSW[O0]R[DT]|PASSWD|PASSPHRASE|(?<![A-Z])PASS(?![A-Z])|SECRET|CREDENTIAL|KENNWORT"
    rf"|(?-i:(?!{_SHELL_PWD}))(?<![A-Z])PWD(?![A-Z])|(?<![A-Z])PSW(?![A-Z])"
)
_KW_TOKEN = r"API[ _-]?KEY|TOKEN|(?:PRIVATE|ACCESS|ENCRYPTION)[ _-]?KEY"
_EXPLICIT = r"['\"]?\s*[=:]\s*"
_PROSE = r"\s+(?:is|ist)\s+"


def _value(*, letter: bool) -> str:
    """A value of 8+ characters; a quoted one runs to its own closing quote (finding 6).

    An unquoted one is the whole run up to whitespace, trailing punctuation included: a password may
    end in "!" or ")", so nothing is left behind (CR-01); the price is a masked sentence period.
    """

    def alt(cls: str, pre: str = "", post: str = "") -> str:
        look = rf"(?={cls}{{0,512}}[A-Za-z])" if letter else ""
        return rf"{pre}{look}{cls}{{8,512}}{post}"

    # escape-aware: a backslash-escaped delimiter does not end the value
    quoted = [alt(r'(?:\\.|[^"\\\n])', '"', '"'), alt(r"(?:\\.|[^'\\\n])", "'", "'")]
    return "(?P<body>" + "|".join([*quoted, alt(r"\S")]) + ")"


def _keyword_family(
    name: str, keywords: str, *, letter: bool, explicit: bool
) -> _Family:
    """An explicit assignment (= or :) masks any value of 8+ characters (D-04 amendment, WR-01);
    the prose form ("the password is ...") keeps the digit-or-symbol rule."""
    sep = _EXPLICIT if explicit else _PROSE
    return _family(
        name,
        rf"(?i)\b[A-Z0-9_]{{0,128}}(?:{keywords})[A-Z0-9_]{{0,128}}{sep}{_value(letter=letter)}",
        body_rule=not explicit,
        squash=False,
        rescan=True,
    )


_FAMILIES = (
    _family(
        "anthropic",
        r"sk-ant-(?P<body>[A-Za-z0-9_-]{20,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "openai-prefixed",
        r"sk-(?:proj|svcacct|admin)-(?P<body>[A-Za-z0-9_-]{20,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "openai-legacy",
        r"\bsk-(?P<body>[A-Za-z0-9]{32,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "voyage", r"\bpa-(?P<body>[A-Za-z0-9_-]{30,512})", body_rule=True, squash=True
    ),
    _family(
        "atlas",
        r"\bal-(?:[a-z]{2}-)?(?P<body>[A-Za-z0-9_-]{30,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "aws-key-id",
        r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[0-9A-Z]{16}\b",
        body_rule=False,
        squash=True,
    ),
    _family(
        "aws-secret",
        r"(?i)aws_secret_access_key\W{1,5}(?P<body>[A-Za-z0-9/+=]{40})",
        body_rule=True,
        squash=False,
    ),
    _family(
        "github",
        r"gh[pousr]_(?P<body>[A-Za-z0-9]{30,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "github-pat",
        r"github_pat_(?P<body>[A-Za-z0-9_]{40,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "slack",
        r"xox[abprs]-(?P<body>[A-Za-z0-9-]{10,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "google", r"AIza(?P<body>[A-Za-z0-9_-]{30,512})", body_rule=True, squash=True
    ),
    _family(
        "stripe",
        r"\b(?:sk|rk)_(?:live|test)_(?P<body>[A-Za-z0-9]{16,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "huggingface",
        r"\bhf_(?P<body>[A-Za-z0-9]{30,512})",
        body_rule=True,
        squash=True,
    ),
    _family("npm", r"\bnpm_(?P<body>[A-Za-z0-9]{30,512})", body_rule=True, squash=True),
    _family(
        "gitlab",
        r"\bglpat-(?P<body>[A-Za-z0-9_-]{20,512})",
        body_rule=True,
        squash=True,
    ),
    _family(
        "jwt",
        r"eyJ[A-Za-z0-9_-]{10,4096}+\.eyJ[A-Za-z0-9_-]{10,4096}+\.[A-Za-z0-9_-]{5,4096}+",
        body_rule=False,
        squash=False,
    ),
    _family(
        "pem",
        r"-----BEGIN [A-Z ]{0,64}PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z ]{0,64}PRIVATE KEY(?: BLOCK)?-----|\Z)",
        body_rule=False,
        squash=False,
    ),
    _family(
        "uri-credentials",
        r"://[^/\s:@]{0,256}:\S{3,512}@",
        body_rule=False,
        squash=False,
    ),
    _family(
        "bearer",
        r"(?i)\b(?:bearer|token)\s+(?P<body>(?:(?!\b(?:bearer|token)\s)(?:[A-Za-z0-9._~+/=%|-]|:(?!//))){24,512})",
        body_rule=True,
        squash=False,
    ),
    _family(
        "basic-auth",
        r"(?i)\bauthorization['\"]?\s*[=:]\s*['\"]?basic\s+(?P<body>[A-Za-z0-9+/_-]{8,}+={0,2})",
        body_rule=False,
        squash=False,
    ),
    _keyword_family("key-value-secret", _KW_SECRET, letter=False, explicit=True),
    _keyword_family("key-value-token", _KW_TOKEN, letter=True, explicit=True),
    _keyword_family("prose-secret", _KW_SECRET, letter=False, explicit=False),
    _keyword_family("prose-token", _KW_TOKEN, letter=True, explicit=False),
)
_SQUASHABLE = tuple(f for f in _FAMILIES if f.squash)

_NOT_PLAIN = re.compile(
    r"[^A-Za-z-]"
)  # D-04: a digit or symbol, i.e. not letter or hyphen
# a continuation segment that is an ordinary word: single-case letters, optionally capitalised
_WORD = re.compile(r"[A-Za-z][a-z-]*|[A-Z-]+")
# zero-width space/non-joiner/joiner, word joiner, BOM, soft hyphen, quotes and plus (string concatenation)
_INVISIBLE = frozenset(map(chr, (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0xAD)))
_INVISIBLE_RE = re.compile("[" + "".join(sorted(_INVISIBLE)) + "]")
_SEPARATORS = _INVISIBLE | {'"', "'", "+"}
Span = tuple[int, int]


def _is_separator(ch: str) -> bool:
    return ch.isspace() or ch in _SEPARATORS or ord(ch) < 32


# the rest of a token after a capped match: up to whitespace or a quote (possessive, so linear)
_TAIL = re.compile(r"[^\s'\"]*+")
# a bearer token may hold %, : and | (percent-encoding, user:token); it ends at a delimiter
_BEARER_TAIL = re.compile(r"[^\s'\",;]*+")
_CAP = 512  # the cap of the unquoted keyword value; a prefix key may also be longer than its cap
_QUOTES = "'\""


def _plain(body: str) -> str:
    """The value without its quotes, or without trailing sentence punctuation if unquoted."""
    if len(body) > 1 and body[0] in _QUOTES and body[-1] == body[0]:
        return body[1:-1]
    return body.rstrip(".,;:!?)")


def _capped(fam: _Family, body: str | None) -> bool:
    """Whether the match may have stopped at its length cap, with the token running on."""
    if not fam.rescan:
        return fam.squash or fam.name in ("jwt", "bearer")
    # keyword families: only an unquoted value that hit the cap (a quoted one ends at its quote)
    return (
        body is not None
        and len(body) == _CAP
        and not (body[0] in _QUOTES and body[-1] == body[0])
    )


def _scan(text: str) -> list[Span]:
    return [span for _, span in _scan_named(text)]


def _scan_named(text: str) -> Iterator[tuple[str, Span]]:
    for fam in _FAMILIES:
        pos = reach = 0
        while m := fam.regex.search(text, pos):
            # keyword families resume inside the matched value, so a keyword swallowed as the value
            # of an outer keyword ("credentials:" then "password: X") is still matched on its own;
            # every other family resumes after its match, not after the extended mask end, so a second
            # credential inside the same token is still scanned (rescanning inside a match is quadratic)
            body = m.groupdict().get("body")
            start, end = m.span()
            match_end = end
            if _capped(fam, body):
                # mask the rest of the token too, so no tail of a long key survives; reach
                # remembers how far an earlier match already scanned (one forward pass in all)
                end = (
                    reach
                    if end <= reach
                    else (_BEARER_TAIL if fam.name == "bearer" else _TAIL)
                    .match(text, end)
                    .end()
                )
                reach = max(reach, end)
            pos = m.start("body") if fam.rescan else match_end
            # trailing sentence punctuation is no "symbol" ("the secret is everything.")
            if (
                fam.body_rule
                and body is not None
                and not _NOT_PLAIN.search(_plain(body))
            ):
                continue
            yield fam.name, (start, end)


def _direct_spans(text: str) -> list[Span]:
    spans = _scan(text)
    if _INVISIBLE_RE.search(text):
        # a keyword split by a zero-width character ("pass<ZWSP>word"): scan the text without them
        kept = [i for i, ch in enumerate(text) if ch not in _INVISIBLE]
        spans += [
            (kept[s], kept[e - 1] + 1) for s, e in _scan("".join(text[i] for i in kept))
        ]
    return spans


def _strip(text: str) -> tuple[str, list[int]]:
    """Text without separators, and for every kept character its offset in the original."""
    idx = [i for i, ch in enumerate(text) if not _is_separator(ch)]
    return "".join(text[i] for i in idx), idx


def _squashed_spans(sq: str, idx: list[int]) -> list[Span]:
    """Split keys: match the prefix-shaped families on the separator-free text, map back to raw offsets.

    A split key has at most two separator runs, so a match is clipped at the third; a continuation
    segment that looks like a word ends the match for the lowercase-bodied families, but only from
    the body on, so a split inside the prefix cannot stop it. The search resumes one character after
    each match start, so a second key whose prefix lies inside the first match is judged on its own
    (shortcut: a prefix-lookalike inside a key body is judged too; it can only widen a mask).
    """
    spans = []
    # offsets in sq where a separator run was dropped, sorted; found once, bisected per match
    breaks = [k for k in range(1, len(idx)) if idx[k] != idx[k - 1] + 1]
    for fam in _SQUASHABLE:
        assert fam.squash is not None
        pos = 0
        while m := fam.squash.search(sq, pos):
            s, e = m.span()
            pos = s + 1
            body_start = m.start("body") if fam.body_rule else e
            lo = bisect.bisect_right(breaks, s)  # only the first three breaks matter
            starts = [s] + [b for b in breaks[lo : lo + 3] if b < e]
            end = e
            for i in range(1, len(starts)):
                seg = sq[starts[i] : starts[i + 1] if i + 1 < len(starts) else e]
                if i >= 3 or (starts[i] >= body_start and _WORD.fullmatch(seg)):
                    end = starts[i]
                    break
            if end - s < 20:
                continue
            if fam.body_rule and (
                body_start >= end or not _NOT_PLAIN.search(sq, body_start, end)
            ):
                continue
            spans.append((idx[s], idx[end - 1] + 1))
    return spans


def _literal_spans(text: str, exact: Iterable[str]) -> list[Span]:
    """Known secret values as written (8+ characters), however short they are once stripped."""
    return [
        m.span()
        for value in exact
        if len(value) >= 8
        for m in re.finditer(re.escape(value), text)
    ]


def _exact_spans(sq: str, idx: list[int], exact: Iterable[str]) -> list[Span]:
    """Known secret values, found in the separator-free text so a split or interleaved one is caught."""
    spans = []
    for value in exact:
        v = _strip(value)[0]
        if len(v) < 8:
            continue
        pos = sq.find(v)
        while pos != -1:
            spans.append((idx[pos], idx[pos + len(v) - 1] + 1))
            pos = sq.find(v, pos + 1)
    return spans


def _spans(text: str, exact: Iterable[str]) -> list[Span]:
    sq, idx = _strip(text)
    return (
        _direct_spans(text)
        + _squashed_spans(sq, idx)
        + _literal_spans(text, exact)
        + _exact_spans(sq, idx, exact)
    )


def _merge(spans: Iterable[Span]) -> list[Span]:
    out: list[Span] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _mask(text: str, spans: Iterable[Span]) -> str:
    out, pos = [], 0
    for s, e in _merge(spans):
        out += [text[pos:s], REDACTED]
        pos = e
    return "".join(out) + text[pos:]


def redact(text: str, exact: Iterable[str] = ()) -> str:
    return _mask(text, _spans(text, tuple(exact)))


def detect(text: str, exact: Iterable[str] = ()) -> list[str]:
    """Sorted family names of every match in text (plus "split" and "known_value"), never the text.

    bool(detect(t, exact)) == (redact(t, exact) != t): it asks the same matchers as redact.
    """
    exact = tuple(exact)
    found = {name for name, _ in _scan_named(text)}
    if _INVISIBLE_RE.search(text):
        found |= {name for name, _ in _scan_named(_INVISIBLE_RE.sub("", text))}
    sq, idx = _strip(text)
    direct = _merge(_direct_spans(text))
    # "split" only for a key the direct scan did not already see whole
    if any(
        not any(ds <= s and e <= de for ds, de in direct)
        for s, e in _squashed_spans(sq, idx)
    ):
        found.add("split")
    if _literal_spans(text, exact) or _exact_spans(sq, idx, exact):
        found.add("known_value")
    return sorted(found)


def redact_window(parts: Sequence[str], exact: Iterable[str] = ()) -> list[str]:
    """redact over a sequence of chunks as one text, so a key split across chunks is masked in each.

    Phase 4 passes [previous_tail, current] here (02-CONTEXT.md Specific Ideas); Phase 2 provides
    the primitive only.
    """
    exact = tuple(exact)
    joined = "\n\n".join(parts)
    spans = _spans(joined, exact)
    # direct families over the parts glued together, so a JWT cut at a chunk edge still matches;
    # a glued offset maps back to the joined text by the two-character separators before its part
    ends = list(itertools.accumulate(len(p) for p in parts))

    def shift(p: int) -> int:
        return p + 2 * bisect.bisect_right(ends, p)

    glued = "".join(parts)
    spans += [
        (shift(s), shift(e - 1) + 1)
        for s, e in _direct_spans(glued) + _literal_spans(glued, exact)
    ]
    spans = _merge(spans)
    out, offset = [], 0
    for part in parts:
        lo, hi = offset, offset + len(part)
        local = [
            (max(s, lo) - lo, min(e, hi) - lo) for s, e in spans if s < hi and e > lo
        ]
        out.append(_mask(part, local))
        offset = hi + 2
    return out


class SecretFilter:
    # shortcut: the egress layer is optional here; Phase 4 passes Hermes' redact_for_egress.
    def __init__(
        self,
        *,
        exact_values: Callable[[], Iterable[str]] = env_secret_values,
        egress: Callable[[str], str] | None = None,
    ) -> None:
        self._exact_values = exact_values
        self._egress = egress

    def _finish(self, text: str) -> CleanText:
        if self._egress is not None:
            text = self._egress(text)
        if EGRESS_UNAVAILABLE in text:
            raise FilterRefused
        return CleanText(text, _token=_CLEAN_TOKEN)

    def clean(self, text: str) -> CleanText:
        try:
            # NUL is stripped before matching so a NUL-split key re-forms and is caught.
            text = bindable_text(text)
            if len(text) > MAX_TEXT_CHARS:
                raise FilterRefused
            local = redact(text, tuple(self._exact_values()))
            return self._finish(local)
        except Exception:  # noqa: BLE001 - fail closed: every failure is a refusal
            raise FilterRefused from None

    def clean_window(self, parts: Sequence[str]) -> list[CleanText]:
        try:
            clean_parts = [bindable_text(p) for p in parts]
            if sum(map(len, clean_parts)) > MAX_TEXT_CHARS:
                raise FilterRefused
            local = redact_window(clean_parts, tuple(self._exact_values()))
            return [self._finish(p) for p in local]
        except Exception:  # noqa: BLE001 - fail closed: every failure is a refusal
            raise FilterRefused from None
