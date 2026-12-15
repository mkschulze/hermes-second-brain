"""Canonical forms for concept names and actor ids. Pure, stdlib only."""

import hashlib
import re
import unicodedata

from .identifiers import parse_id

_ACTOR_KINDS = frozenset({"cli", "chat", "remember", "mirror"})
# parse_id lets a letters-only key body through (the filter's accepted false negative, D-04), so a
# provider key prefix alone is enough to store a digest instead
_KEY_PREFIX = re.compile(
    r"(?i)(?:sk|rk|pa|al|hf|npm|glpat|gh[pousr]|github_pat|xox[abprs])[-_]"
)


def canon_concept(text: str) -> str:
    """Concept names are stored lower-case NFKC and stripped, the form recall searches for (WR-02)."""
    canon = unicodedata.normalize("NFKC", str(text)).lower().strip()
    if not canon:
        raise ValueError("concept name must not be empty")
    return canon


def actor_id(kind: str, raw: str) -> str:
    """'kind:raw' when both pass parse_id (so no credential shape is stored), else 'kind:h-' + digest."""
    if kind not in _ACTOR_KINDS:
        raise ValueError("unknown actor kind")
    try:
        if _KEY_PREFIX.match(raw):
            raise ValueError("credential-shaped")
        parse_id(raw)
        return parse_id(f"{kind}:{raw}")
    except (
        TypeError,
        ValueError,
    ):  # empty, odd, too long or credential-shaped: only a digest
        digest = hashlib.sha256(str(raw).encode("utf-8", "replace")).hexdigest()[:40]
        return f"{kind}:h-{digest}"
