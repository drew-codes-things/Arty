import threading
import time
from collections import deque
from typing import NamedTuple

SECONDS_A_READING_LASTS = 300
MOST_NUMBERS_KEPT = 200


class Reading(NamedTuple):
    number: int
    app: tuple[str, ...]
    shows_an_amount: bool
    kept_at: float


class Readings:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.newest: Reading | None = None
        self.numbers_seen: deque[int] = deque(maxlen=MOST_NUMBERS_KEPT)

    def keep(self, number: int, app: tuple[str, ...], shows_an_amount: bool):
        with self.lock:
            if number not in self.numbers_seen:
                self.numbers_seen.append(number)
                self.newest = Reading(number, app, shows_an_amount, self.clock())

    def forget(self):
        with self.lock:
            self.newest = None

    def latest(self) -> Reading | None:
        with self.lock:
            is_fresh = self.newest is not None and self.clock() - self.newest.kept_at < SECONDS_A_READING_LASTS
            return self.newest if is_fresh else None
