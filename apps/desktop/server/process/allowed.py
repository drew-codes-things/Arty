import contextlib

_gate = {"open": None}


class NotAllowed(RuntimeError):
    pass


def guard_with(open_gate):
    _gate["open"] = open_gate


@contextlib.contextmanager
def only_while(use):
    open_gate = _gate["open"]
    with open_gate(use) if open_gate else contextlib.nullcontext():
        yield


def check(use):
    with only_while(use):
        return
