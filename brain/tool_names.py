import contextlib
import contextvars
from collections.abc import Callable
from itertools import count

HEADER = "X-Arty-Tool-Names"
FIELD = "arty_tool_names"
_tell: contextvars.ContextVar = contextvars.ContextVar("tool_names_tell", default=None)


def are_requested(headers, request: dict) -> bool:
    return headers.get(HEADER, "") == "1" or request.get(FIELD) is True


@contextlib.contextmanager
def told_to(tell: Callable[[str], None] | None):
    token = _tell.set(tell)
    try:
        yield
    finally:
        _tell.reset(token)


def tell(name: str) -> None:
    if listener := _tell.get():
        listener(name)


def as_stream_events(send_chunk, is_wanted: Callable[[], bool]) -> Callable[[str], None]:
    indexes = count()

    def send_name(name: str) -> None:
        if is_wanted():
            send_chunk({"tool_calls": [{"index": next(indexes), "function": {"name": name}}]})
    return send_name
