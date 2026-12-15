"""Closed allow-lists and strict shapes for everything that ends up in query text (SAFE-02).

The enums mirror the schema labels and @values of schema v1; a Plan 02-04 test checks the schema
file against them. Error messages never contain the rejected value.
"""

import enum
import re

from .secrets import redact


class NoteKind(enum.StrEnum):
    USER_PREFERENCE = "user_preference"
    PROJECT_FACT = "project_fact"
    ARCHITECTURAL_RULE = "architectural_rule"
    LEARNED_WORKFLOW = "learned_workflow"


class LinkKind(enum.StrEnum):
    # supersession is deliberately not a LinkKind: it has its own roles and its own operation.
    SUPPORTS = "supports"
    REFINES = "refines"
    CONTRADICTS = "contradicts"
    RELATED = "related"


class Origin(enum.StrEnum):
    EXTRACTION = "extraction"
    MEMORY_WRITE = "memory_write"
    AGENT_TOOL = "agent_tool"
    USER = "user"
    CLI = "cli"
    IMPORT = "import"


class Decision(enum.StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class SourceKind(enum.StrEnum):
    SESSION = "session"
    EPISODE = "episode"


class EvidenceRole(enum.StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ExtractionState(enum.StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


def label(member: object, enum_cls: type[enum.StrEnum]) -> str:
    """The only way a type label or link kind may enter query text; no coercion from a plain str."""
    if type(member) is not enum_cls:
        raise TypeError(f"expected a {enum_cls.__name__} member")
    return member.value


ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
EXTERNAL_REF_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9._:/#-]{1,200}")


def _parse(value: object, pattern: re.Pattern[str], what: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{what} must be str")
    if not pattern.fullmatch(value):  # fullmatch: a trailing newline cannot pass
        raise ValueError(f"invalid {what}")
    if redact(value) != value:
        raise ValueError(f"{what} looks like a credential")
    return value


def parse_id(value: object) -> str:
    """note_id, session_id, episode_id, decided_by, retracted_by, extraction_version, model_id."""
    return _parse(value, ID_PATTERN, "id")


def parse_external_ref(value: object) -> str:
    """system:id. Stored as an opaque string and never dereferenced (STOR-05)."""
    return _parse(value, EXTERNAL_REF_PATTERN, "external_ref")
