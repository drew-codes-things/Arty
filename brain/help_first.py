import contextvars
import functools
import threading
import time

from reply_rules import NOT_FOR_ME

HELP_SECONDS = 2.0
LINE_SECONDS = 5.0
_turn: contextvars.ContextVar = contextvars.ContextVar("turn_behind_the_help", default=None)
clock = time.monotonic


class StillBusy(Exception):
    pass


class HelpFirst:
    def __init__(self):
        self.lock = threading.RLock()
        self.has_gone_out = False
        self.to_keep = []

    def passing(self, tell):
        def told(*said) -> None:
            with self.lock:
                if not self.has_gone_out:
                    tell(*said)
        return tell and told

    def keeps(self, work) -> bool:
        with self.lock:
            if not self.has_gone_out:
                self.to_keep.append(functools.partial(contextvars.copy_context().run, work))
            return not self.has_gone_out

    def within(self, seconds: float, work):
        outcome, done = {}, threading.Event()

        def run() -> None:
            _turn.set(self)
            try:
                outcome["result"] = work()
            except BaseException as error:  # noqa: BLE001
                outcome["error"] = error
            done.set()
        threading.Thread(target=contextvars.copy_context().run, args=(run,), name="help-first", daemon=True).start()
        if not done.wait(seconds):
            with self.lock:
                self.has_gone_out = True
            raise StillBusy(f"nothing came back within {seconds:.1f} s, so the help goes first")
        if "error" in outcome:
            raise outcome["error"]
        return outcome["result"]


def within(seconds: float, work):
    return HelpFirst().within(seconds, work)


def keep_behind_the_help(work, is_done_when_late: bool = False) -> None:
    turn = _turn.get()
    is_kept = turn is not None and turn.keeps(work)
    if turn is None or not is_kept and is_done_when_late:
        work()


def start_timer(seconds: float, work) -> threading.Timer:
    timer = threading.Timer(seconds, contextvars.copy_context().run, args=(work,))
    timer.daemon = True
    timer.start()
    return timer


class LineFirst:
    def __init__(self, send, words):
        self.send, self.words = send, words
        self.came_at = clock()
        self.lock = threading.RLock()
        self.timer = None
        self.before = self.line = self.said = ""
        self.is_settled = False

    def start(self, words=None) -> None:
        with self.lock:
            if self.is_settled:
                return
            self.words = words or self.words
            seconds_left = self.came_at + LINE_SECONDS - clock()
            if seconds_left <= 0:
                self.say()
            elif self.timer is None:
                self.timer = start_timer(seconds_left, self.say)

    def say(self) -> None:
        with self.lock:
            if not self.is_settled:
                self.settle()
                self.line = self.words()
                self.said = f"{self.before}\n\n{self.line}" if self.before else self.line
                self.send(self.said.removeprefix(self.before))

    def settle(self) -> None:
        with self.lock:
            self.is_settled = True
            if self.timer is not None:
                self.timer.cancel()

    def rest_of(self, answer: str) -> str:
        for shown in (self.said, self.before, self.line):
            answer = answer.lstrip().removeprefix(shown)
        return answer.lstrip()

    def in_front(self, answer: str) -> str:
        self.settle()
        return self.as_shown(answer)

    def as_shown(self, answer: str) -> str:
        if not self.said:
            return answer
        rest = self.rest_of(answer)
        return self.said if rest.strip() in ("", NOT_FOR_ME) else f"{self.said}\n\n{rest}"
