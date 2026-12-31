import contextlib
import contextvars
import functools
from typing import NamedTuple

import data_shape

from api_support import ApiError

TOOL_CHOICE_FIELD = "tool_choice"
PRIVATE_FIELDS = ("private", "incognito")
NO_TOOLS = "none"
MODEL_DECIDES = (None, "", "auto", "required", "any")
TYPES_THAT_LEAVE_IT_TO_THE_MODEL = ("auto", "required", "any", "function", "tool", "custom")
UNKNOWN_TOOL_CHOICE = 'tool_choice must be "none", "auto", "required", "any" or a named tool'
PRIVATE_WORDS = "(private)"
PRIVATE_MARK = "came_from_a_private_turn"


class Limits(NamedTuple):
    answers_only: bool = False
    private: bool = False
    test: str = ""
    shows_pictures: bool = False
    heard: bool = False
    from_owner: bool = False
    wants_data: bool = False
    fields_for_words: tuple[str, ...] = ()
    phone_apps: tuple[str, ...] | None = None


UNLIMITED = Limits()
_limits: contextvars.ContextVar = contextvars.ContextVar("turn_limits", default=UNLIMITED)


def wants_no_tools(choice) -> bool:
    kind, model_decides = (choice.get("type"), TYPES_THAT_LEAVE_IT_TO_THE_MODEL) if isinstance(choice, dict) else (choice, MODEL_DECIDES)
    if kind != NO_TOOLS and kind not in model_decides:
        raise ApiError(400, UNKNOWN_TOOL_CHOICE)
    return kind == NO_TOOLS


def requested(request: dict) -> Limits:
    return Limits(wants_no_tools(request.get(TOOL_CHOICE_FIELD)), asks_for_privacy(request),
                  fields_for_words=data_shape.fields_for_words(request))


def asks_for_privacy(request: dict) -> bool:
    return any(request.get(name) is True for name in PRIVATE_FIELDS)


@contextlib.contextmanager
def for_turn(limits: Limits):
    token = _limits.set(limits)
    try:
        yield limits
    except BaseException as error:
        if limits.private:
            setattr(error, PRIVATE_MARK, True)
        raise
    finally:
        _limits.reset(token)


def current() -> Limits:
    return _limits.get()


def answers_only() -> bool:
    return _limits.get().answers_only


def is_private() -> bool:
    return _limits.get().private


def test_mark() -> str:
    return _limits.get().test


def wants_data() -> bool:
    return _limits.get().wants_data


def fields_for_words() -> tuple[str, ...]:
    return _limits.get().fields_for_words


def was_heard() -> bool:
    return _limits.get().heard


def carrying(work):
    limits = _limits.get()
    if not limits.test:
        return work

    @functools.wraps(work)
    def carried(*arguments, **named):
        with for_turn(limits):
            return work(*arguments, **named)
    return carried


def learns_nothing() -> bool:
    return answers_only() or is_private()


def came_from_a_private_turn(error: BaseException | None) -> bool:
    return getattr(error, PRIVATE_MARK, False)


def for_the_log(words):
    return PRIVATE_WORDS if is_private() else words
