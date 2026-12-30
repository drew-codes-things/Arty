import contextlib
import threading

import plugin_names
import turn_trace

_lock = threading.Lock()
_running: list[tuple[str, turn_trace.TurnTrace]] = []


class SwitchedOff(Exception):
    pass


def end(plugin: str | None = None) -> None:
    owner = plugin_names.owner_prefix(plugin) if plugin else plugin_names.PREFIX
    with _lock:
        ended = [call for name, call in _running if name.startswith(owner)]
    for call in ended:
        call.cancel()


@contextlib.contextmanager
def listed(name: str):
    turn = turn_trace.current()
    call = turn_trace.TurnTrace(turn.request_id if turn else "")
    entry = name, call
    with _lock:
        _running.append(entry)
    try:
        yield call
    finally:
        with _lock:
            _running.remove(entry)


def until_switched_off(call: turn_trace.TurnTrace, work):
    turn = turn_trace.current()
    if turn:
        turn.hang_up_on_cancel(call.cancel)
    try:
        with turn_trace.tracing(call):
            return turn_trace.ended_by_a_stop(work)
    except turn_trace.StoppedByTheUser:
        turn_trace.end_if_stopped(turn)
        raise SwitchedOff from None
    finally:
        if turn:
            turn.forget_hang_up(call.cancel)
