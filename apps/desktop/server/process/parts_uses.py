import contextlib
import math
import threading
import time

from process.allowed import NotAllowed
from process.parts_session import KINDS, ONCE

ONE_USE_SECONDS = 60.0


class Use:
    def __init__(self, kind, mode, number):
        self.kind = kind
        self.is_once = mode == ONCE
        self.number = number
        self.over = threading.Event()
        self.holders = 0
        self.is_taken = False
        self.is_stop_asked = False
        self.timer = None
        self.ends_at = math.inf

    def seconds_left(self):
        return self.ends_at - time.monotonic()


class Uses:
    def __init__(self, say, begin, when_over, seconds=ONE_USE_SECONDS):
        self._say = say
        self._begin = begin
        self._when_over = when_over
        self._seconds = seconds
        self._changed = threading.Condition(threading.RLock())
        self._open = {}
        self._last = dict.fromkeys(KINDS, 0)
        self._here = threading.local()

    def allow(self, kind, mode, number):
        with self._changed:
            if number <= self._last[kind] or kind in self._open:
                return
            self._last[kind] = number
            use = self._open[kind] = Use(kind, mode, number)
            if use.is_once:
                use.ends_at = time.monotonic() + self._seconds
                use.timer = threading.Timer(self._seconds, self.end, (use,))
                use.timer.daemon = True
                use.timer.start()
        self._begin(use)

    def stop(self, kind, number):
        with self._changed:
            if number > self._last[kind]:
                return
            use = self._open.get(kind)
            if use is None or use.number != number:
                self._say({"type": "stopped", "use": kind, "id": number})
                return
            use.is_stop_asked = True
        self.end(use)

    def end(self, use):
        with self._changed:
            if use.over.is_set():
                return
            use.over.set()
            if use.timer is not None:
                use.timer.cancel()
            use.holders += 1
        try:
            self._when_over(use)
        finally:
            self._let_go(use)

    def end_all(self, seconds):
        with self._changed:
            uses = list(self._open.values())
        for use in uses:
            self.end(use)
        with self._changed:
            return self._changed.wait_for(lambda: not self._open, seconds)

    def were_ever_allowed(self):
        with self._changed:
            return any(self._last.values())

    def is_open(self, kind):
        with self._changed:
            return kind in self._open

    @contextlib.contextmanager
    def held(self, use):
        with self._changed:
            if use.over.is_set():
                raise NotAllowed(f"the {use.kind} use is over")
            use.holders += 1
        try:
            yield
        finally:
            self._let_go(use)

    def _let_go(self, use):
        with self._changed:
            use.holders -= 1
            if use.holders or not use.over.is_set():
                return
            del self._open[use.kind]
            self._changed.notify_all()
            kind_of_end = "used" if use.is_once and not use.is_stop_asked else "stopped"
            self._say({"type": kind_of_end, "use": use.kind, "id": use.number})

    @contextlib.contextmanager
    def working_with(self, uses):
        earlier = getattr(self._here, "uses", {})
        self._here.uses = {**earlier, **{use.kind: use for use in uses}}
        try:
            yield
        finally:
            self._here.uses = earlier

    def gate(self, kind):
        use = getattr(self._here, "uses", {}).get(kind)
        if use is None:
            raise NotAllowed(f"no {kind} use is allowed here")
        return self.held(use)

    @contextlib.contextmanager
    def step(self, kinds, lasting=None):
        with self._changed:
            uses = [self._open.get(kind) for kind in kinds]
            free = [use for use in uses if use and not use.over.is_set() and not use.is_taken]
            if len(free) != len(kinds):
                raise NotAllowed("not allowed now")
            for use in free:
                use.is_taken = use.is_once
        try:
            with self.working_with(free):
                yield free
        finally:
            for use in free:
                if use.is_once and use is not lasting:
                    self.end(use)
