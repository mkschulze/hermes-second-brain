"""Budget fill and duplicate-content key (D-12). Pure, stdlib only."""

import hashlib
import unicodedata
from collections.abc import Sequence


def content_key(text: str) -> str:
    """Equal for texts that differ only in Unicode form, case or whitespace."""
    norm = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return hashlib.sha256(norm.encode()).hexdigest()


def fill(
    ordered: Sequence[tuple[str, int]], budget_chars: int, max_notes: int
) -> tuple[list[str], dict[str, str]]:
    """Greedy in rank order: a note that does not fit is skipped ("budget") and filling continues;
    a fitting note beyond max_notes is skipped ("max_notes"). A cost equal to the remainder fits."""
    injected: list[str] = []
    skipped: dict[str, str] = {}
    remaining = budget_chars
    for note_id, cost in ordered:
        if cost > remaining:
            skipped[note_id] = "budget"
        elif len(injected) >= max_notes:
            skipped[note_id] = "max_notes"
        else:
            injected.append(note_id)
            remaining -= cost
    return injected, skipped
