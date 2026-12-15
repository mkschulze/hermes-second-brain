"""A recorded stand-in for the host LLM adapter (ExtractionLlm): fixed replies, no network."""

from collections.abc import Callable, Sequence

MODEL_ID = "fixture-model"


class RecordedLlm:
    """replies: items consumed in order, each a JSON object, None (retry later) or an Exception to raise.

    A callable is called with the keyword arguments of the call and returns one such item.
    """

    def __init__(self, replies: Sequence[object] | Callable[..., object] = ()) -> None:
        self._replies = replies if callable(replies) else list(replies)
        self.calls: list[dict] = []

    def complete(self, **kw) -> tuple[dict, str] | None:
        self.calls.append(kw)
        if callable(self._replies):
            reply = self._replies(**kw)
        else:
            if not self._replies:
                raise AssertionError("RecordedLlm has no reply left for this call")
            reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return None if reply is None else (reply, MODEL_ID)
