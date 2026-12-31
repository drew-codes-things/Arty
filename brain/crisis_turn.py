import contextlib
import contextvars

HELP_TOOL = "safety_self_harm"
_look: contextvars.ContextVar = contextvars.ContextVar("crisis_look", default=None)


@contextlib.contextmanager
def for_turn(look):
    token = _look.set(look)
    try:
        yield look
    finally:
        _look.reset(token)


def look_of_this_turn():
    return _look.get()


def with_the_help(answer: str, tools_used: list) -> str:
    look = _look.get()
    return answer if look is None or look.with_help is None or look.saved is not None else look.with_help(answer, tools_used)


def note_what_was_saved(saved) -> None:
    look = _look.get()
    if look is not None and look.saved is None:
        look.saved = saved


def marked(tools_used: list) -> list:
    look = _look.get()
    if look is None or HELP_TOOL in tools_used:
        return tools_used
    look.settle()
    return [*tools_used, HELP_TOOL] if look.needs_only_the_help() else tools_used
