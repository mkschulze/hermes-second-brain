"""Hermes messages -> filtered, fence-free, summary-free, content-keyed turns (D-02, D-03, D-08).

Only role, content and the compressed-summary marker of a message are ever read: api_content carries
the previous recall block and tool_calls carry arguments, so neither can reach a Turn.
"""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from ..core.reconcile import norm_text
from ..core.render import strip_fences
from ..core.secrets import FilterRefused, SecretFilter

__all__ = [
    "COMPACTION_PREFIX",
    "CONTINUATION_TEXTS",
    "LEGACY_SUMMARY_PREFIX",
    "MERGED_PRIOR_CONTEXT_HEADER",
    "RAW_CUT_KEY",
    "SUMMARY_END_MARKER",
    "SUMMARY_MARKER_KEY",
    "TOOL_CAP",
    "TOOL_MARGIN",
    "TOOL_RAW",
    "FilterRefused",
    "Turn",
    "eligible_turns",
    "is_summary_row",
    "job_id_for",
    "message_key",
    "split_windows",
    "worth_extracting",
]

# Verbatim from Hermes 750c82d; pinned by tests/hermes_contract/test_extraction_markers.py.
COMPACTION_PREFIX = "[CONTEXT COMPACTION — REFERENCE ONLY]"
LEGACY_SUMMARY_PREFIX = "[CONTEXT SUMMARY]:"
SUMMARY_MARKER_KEY = "_compressed_summary"
CONTINUATION_TEXTS = (
    (
        "Continue from the compressed conversation context above. "
        "This marker exists because no human user turn was available."
    ),
    (
        "Continue from the compressed conversation context above. This marker exists because the compacted "
        "transcript contained no preserved user turn."
    ),
)
SUMMARY_END_MARKER = "--- END OF CONTEXT SUMMARY — respond to the message below, not the summary above ---"
MERGED_PRIOR_CONTEXT_HEADER = "[PRIOR CONTEXT — for reference only; not a new message]"

TOOL_CAP = 2000
# A tool message longer than TOOL_RAW is cut by the capture before it is filtered, and TOOL_MARGIN of what is
# left is dropped too (WR-06). Text next to such a cut must never be stored: a key split by it leaves a fragment
# no pattern matches. Normally the cut lies ~28 KB beyond the 2 KB kept; if filtering or fence stripping shrinks
# the message so far that it does not, the whole tool row is dropped.
TOOL_RAW = TOOL_CAP * 16
TOOL_MARGIN = 4096  # longer than any key or PEM block pattern
RAW_CUT_KEY = "_raw_cut"
_ROLES = ("user", "assistant", "tool")


@dataclass(frozen=True)
class Turn:
    """text is a CleanText from eligible_turns and a plain str after a spool reload (the file only
    ever holds cleaned text). index is the position in its window, the number shown to the model."""

    index: int
    role: str
    text: str
    key: str
    untrusted: bool


def _text(content: object) -> str:
    """str content as is; list content from its text blocks only (images and the rest are not text)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b["text"]
            for b in content
            if isinstance(b, Mapping)
            and b.get("type") == "text"
            and isinstance(b.get("text"), str)
        )
    return ""


def is_summary_row(message: Mapping) -> bool:
    """A host-synthesised compaction row: summary handoff (any wording), merged carrier or continuation."""
    if message.get(SUMMARY_MARKER_KEY):
        return True
    text = _text(message.get("content")).strip()
    return text.startswith(
        (COMPACTION_PREFIX, LEGACY_SUMMARY_PREFIX, MERGED_PRIOR_CONTEXT_HEADER)
    ) or (message.get("role") == "user" and text in CONTINUATION_TEXTS)


def message_key(role: str, text: str, nth: int) -> str:
    """Content digest of one message; nth separates the same text said twice in one role."""
    return hashlib.sha256(f"{role}|{norm_text(text)}|{nth}".encode()).hexdigest()[:32]


def job_id_for(project: str, version: str, keys: Iterable[str]) -> str:
    """The same window under the same prompt version gives the same job id (R-1)."""
    blob = "|".join([project, version, *sorted(keys)])
    return "xb-" + hashlib.sha256(blob.encode()).hexdigest()[:40]


def eligible_turns(
    messages: Sequence[Mapping],
    secret_filter: SecretFilter,
    *,
    tool_cap: int = TOOL_CAP,
    lead: str = "",
) -> list[Turn]:
    """Raises FilterRefused when the filter cannot vouch for the window: nothing may be spooled then.

    lead is the end of the message just before `messages` (a caller that cut the list): it is matched
    together with the first message so a key split across the cut is masked, and never stored.
    """
    rows: list[tuple[str, str, bool]] = []
    for m in messages:
        if not isinstance(m, Mapping) or (role := m.get("role")) not in _ROLES:
            continue
        text = _text(m.get("content"))
        if (
            SUMMARY_END_MARKER in text
        ):  # a carrier: only the live text after the last marker
            text = text.rsplit(SUMMARY_END_MARKER, 1)[1]
        elif is_summary_row(m):
            continue
        text = strip_fences(text).strip()
        if not text:
            continue
        rows.append((role, text, bool(m.get(RAW_CUT_KEY))))
    if not rows:
        return []
    cleaned = secret_filter.clean_window(
        [lead, *(t for _, t, _ in rows)] if lead else [t for _, t, _ in rows]
    )  # one window: split keys are masked
    if lead:
        cleaned = cleaned[1:]
    seen: dict[tuple[str, str], int] = {}
    turns = []
    for (role, _, raw_cut), text in zip(rows, cleaned, strict=True):
        if role == "tool" and raw_cut and len(text) <= tool_cap + TOOL_MARGIN:
            continue  # shrunk by filtering: the raw cut may sit inside what would be kept (WR-06)
        i = len(turns)
        if role == "tool" and len(text) > tool_cap:
            # cap only after filtering: a cut through a key leaves a fragment no pattern matches
            text = secret_filter.clean(text[: tool_cap - 2] + " …")
        ident = (role, norm_text(text))
        nth = seen[ident] = seen.get(ident, -1) + 1
        turns.append(Turn(i, role, text, message_key(role, text, nth), role == "tool"))
    return turns


def split_windows(
    turns: Sequence[Turn], *, max_chars: int = 40_000
) -> list[tuple[Turn, ...]]:
    """Greedy windows of at most max_chars (a single longer turn is its own), each renumbered from 0."""
    out: list[list[Turn]] = []
    size = 0
    for t in turns:
        if not out or size + len(t.text) > max_chars:
            out.append([])
            size = 0
        out[-1].append(replace(t, index=len(out[-1])))
        size += len(t.text)
    return [tuple(w) for w in out]


def worth_extracting(turns: Sequence[Turn], *, min_chars: int = 400) -> bool:
    if not any(t.role == "user" for t in turns):
        return False
    return sum(len(t.text) for t in turns if t.role != "tool") >= min_chars
