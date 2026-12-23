"""Asking them before she does something risky on their computer.

The reply loop opens a request, the app shows it with Allow and Deny, and
POST /confirm answers it. No answer within the time limit counts as no.
Interrupting Arty withdraws every open request: it is not run, and a late
answer to it is refused as withdrawn.
"""
import threading
import uuid
from collections import OrderedDict

TIMEOUT = 120.0
WITHDRAWN_KEPT = 200
WITHDRAWN_MESSAGE = "That request was withdrawn when you interrupted Arty, so nothing was done."

_lock = threading.Lock()
_pending = {}
_withdrawn = OrderedDict()


class Ask:
    def __init__(self, text):
        self.id = uuid.uuid4().hex[:10]
        self.text = text
        self.ok = False
        self.withdrawn = False
        self._answered = threading.Event()


def request(text):
    ask = Ask(text)
    with _lock:
        _pending[ask.id] = ask
    return ask


def answer(ask_id, ok):
    with _lock:
        ask = _pending.pop(ask_id, None)
        if ask is None:
            return False
        ask.ok = bool(ok)
        ask._answered.set()
    return True


def wait(ask, timeout=TIMEOUT):
    """True only if they said yes in time."""
    ask._answered.wait(timeout)
    return withdraw(ask)


def answered_within(ask, seconds):
    return ask._answered.wait(seconds)


def withdraw(ask):
    with _lock:
        _pending.pop(ask.id, None)
        return ask._answered.is_set() and ask.ok


def was_answered(ask):
    return ask._answered.is_set() and not ask.withdrawn


def was_withdrawn(ask):
    return ask.withdrawn


def is_withdrawn_id(ask_id):
    with _lock:
        return ask_id in _withdrawn


def withdraw_all():
    with _lock:
        asks = list(_pending.values())
        _pending.clear()
        for ask in asks:
            ask.withdrawn = True
            ask.ok = False
            _withdrawn[ask.id] = None
            ask._answered.set()
        while len(_withdrawn) > WITHDRAWN_KEPT:
            _withdrawn.popitem(last=False)
    return len(asks)
