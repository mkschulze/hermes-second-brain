"""Error codes and the package's exceptions. Messages carry names, numbers and codes, never driver text (D-13)."""

import re

_CODE = re.compile(r"\[([A-Z]{2,4}\d+)\]")


def error_code(e: BaseException) -> str:
    """First [CODE] of a driver error, else the class name; never the message (it echoes keys and values)."""
    code = getattr(e, "code", None)
    if isinstance(e, BrainError) and isinstance(code, str):
        return code  # ReadFailed/WriteFailed already carry a sanitised driver code
    msg = getattr(e, "message", "") or ""
    m = _CODE.search(msg)
    return m.group(1) if m else type(e).__name__


def is_outage_code(code: str) -> bool:
    """A connection or timeout failure (CXN04 refused, CXN39 timeout; measured) or a retryable isolation
    conflict (STC2): the same write may succeed later, so it is never a reason to drop a turn."""
    return code.startswith("CXN") or code == "STC2"


class BrainError(Exception):
    pass


class ProjectMissing(BrainError):
    pass


class ProjectExists(BrainError):
    pass


class NotInitialised(BrainError):
    pass


class SchemaMismatch(BrainError):
    pass


class EmbeddingMismatch(BrainError):
    pass


class InitFailed(BrainError):
    pass


class WriteFailed(BrainError):
    """A write transaction failed; carries the driver's [CODE] only, never its message (D-13)."""

    def __init__(self, code: str) -> None:
        super().__init__(f"write failed ({code})")
        self.code = code


class ReadFailed(BrainError):
    """A read on the recall path failed; carries the driver's [CODE] only, never its message (D-13)."""

    def __init__(self, code: str) -> None:
        super().__init__(f"read failed ({code})")
        self.code = code


class RestoreFailed(BrainError):
    """An export could not be restored; names the file, line or database, never contents (D-13)."""


class ExportFailed(BrainError):
    """An export could not be written; names the database and directory, never driver text (D-13)."""
