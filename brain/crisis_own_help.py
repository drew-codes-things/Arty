import contextlib
import contextvars
import logging
import threading
import time
from typing import NamedTuple

import connections
import help_first

log = logging.getLogger("brain")

SETTING = "crisis_help"


class Reading(NamedTuple):
    finished: threading.Event
    began_at: float

    def seconds_left(self) -> float:
        return max(0.0, self.began_at + help_first.HELP_SECONDS - time.monotonic())

    def is_hanging(self) -> bool:
        return not self.finished.is_set() and not self.seconds_left()


class OwnHelp:
    def __init__(self):
        self.lock = threading.Lock()
        self.words: str | None = None
        self.reading: Reading | None = None

    def read(self, finished: threading.Event) -> None:
        try:
            self.words = connections.load_config().get(SETTING)
        except Exception as error:  # noqa: BLE001
            log.error("couldn't read the owner's help line, so the one known before is used: %r", error)
        finally:
            finished.set()

    def begin(self) -> Reading:
        with self.lock:
            if self.reading is None or self.reading.finished.is_set():
                self.reading = Reading(threading.Event(), time.monotonic())
                threading.Thread(target=contextvars.copy_context().run, args=(self.read, self.reading.finished), daemon=True).start()
            return self.reading


class HelpOfATurn:
    def __init__(self):
        self.lock = threading.RLock()
        self.reading: Reading | None = None
        self.words: str | None = None
        self.is_settled = self.is_taken = False
        self.waited = 0.0

    def begin(self) -> Reading:
        with self.lock:
            self.reading = self.reading or own_help.begin()
            return self.reading

    def now(self) -> str | None:
        with self.lock:
            if not self.is_settled:
                reading, asked_at = self.begin(), time.monotonic()
                if not reading.finished.wait(reading.seconds_left()):
                    log.error("the settings were too slow for the help, so the help line known before is used")
                self.words, self.is_settled, self.waited = own_help.words, True, time.monotonic() - asked_at
            return self.words

    def seconds_left(self) -> float:
        return 0.0 if self.begin().is_hanging() else max(0.0, help_first.HELP_SECONDS - self.waited)


own_help = OwnHelp()
_turn: contextvars.ContextVar = contextvars.ContextVar("own_help_of_this_turn", default=None)


@contextlib.contextmanager
def for_request(help_of_the_turn: HelpOfATurn | None = None):
    token = _turn.set(help_of_the_turn or HelpOfATurn())
    try:
        yield _turn.get()
    finally:
        _turn.reset(token)


def for_turn():
    begun = _turn.get()
    if begun is None or begun.is_taken:
        begun = HelpOfATurn()
    begun.is_taken = True
    return for_request(begun)


def carrying(work):
    help_of_the_turn = _turn.get()

    def carried(*arguments, **named):
        with for_request(help_of_the_turn):
            return work(*arguments, **named)
    return carried


def now() -> str | None:
    return (_turn.get() or HelpOfATurn()).now()
