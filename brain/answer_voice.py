import collections
import threading
import time
from dataclasses import dataclass, field

UNNAMED_SECONDS = 30.0
NAMED_SECONDS = 600.0
MOST_ANSWERS = 200
MAX_NAME_CHARS = 64


@dataclass(eq=False)
class Answer:
    is_named: bool
    used_at: float
    has_begun: bool = False
    is_plain: bool = False
    one_at_a_time: threading.Lock = field(default_factory=threading.Lock)

    def is_over(self, now: float) -> bool:
        return now - self.used_at >= (NAMED_SECONDS if self.is_named else UNNAMED_SECONDS)

    def settle(self, is_plain: bool) -> None:
        self.is_plain = self.is_plain or is_plain
        self.has_begun = True


class Answers:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.items: collections.OrderedDict = collections.OrderedDict()

    def of(self, caller: str, name) -> Answer:
        name = name if isinstance(name, str) and len(name) <= MAX_NAME_CHARS else ""
        with self.lock:
            now = self.clock()
            answer = self.items.pop((caller, name), None)
            if answer is None or answer.is_over(now):
                answer = Answer(bool(name), now)
            answer.used_at = now
            self.items[caller, name] = answer
            while len(self.items) > MOST_ANSWERS:
                self.items.popitem(last=False)
            return answer


answers = Answers()
