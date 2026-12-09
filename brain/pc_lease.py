import logging
import re
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("brain")

LEASE_SECONDS = 30
READING_SECONDS = 300
BETWEEN_REPLIES_SECONDS = 300
LOOK_FOR_RUNNERS_SECONDS = 5
READING, REPLYING, BETWEEN_REPLIES, ENDED = "reading", "replying", "between_replies", "ended"
STATE_SECONDS = {READING: READING_SECONDS, REPLYING: LEASE_SECONDS, BETWEEN_REPLIES: BETWEEN_REPLIES_SECONDS}
STATES = (*STATE_SECONDS, ENDED)
HOLDER = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
INCOMPLETE_TOOL = "reply_incomplete"
MAIN_KEY = None


@dataclass
class Hold:
    model: str
    until: float
    owner: str | None
    seen: set[str] = field(default_factory=set)
    looked_at: float | None = None

    def note(self, running: dict[str, str], now: float) -> None:
        self.looked_at = now
        if runner := running.get(self.model):
            self.seen.add(runner)


def listed_runners() -> dict[str, str]:
    import models
    return models.manual_rpc_runners()


class PcLease:
    def __init__(self, clock=time.monotonic, runners=None):
        self.clock = clock
        self.runners = runners or listed_runners
        self.lock = threading.Lock()
        self.holds: dict[str, Hold] = {}
        self.released: dict[str, str] = {}

    def renew(self, holder: str, model: str, seconds: float = LEASE_SECONDS, owner: str | None = MAIN_KEY) -> bool:
        running = self.runners() if self.is_time_to_look(holder) else None
        with self.lock:
            self.prune(running)
            hold = self.holds.get(holder)
            if hold is not None and owner is not MAIN_KEY and hold.owner != owner:
                return False
            if hold is None:
                hold = self.holds[holder] = Hold(model, 0, owner)
            hold.model, hold.until = model, self.clock() + seconds
            self.released.pop(model, None)
            if running is not None:
                hold.note(running, self.clock())
            return True

    def is_time_to_look(self, holder: str) -> bool:
        with self.lock:
            hold = self.holds.get(holder)
            looked_at = hold.looked_at if hold is not None else None
        return looked_at is None or self.clock() - looked_at >= LOOK_FOR_RUNNERS_SECONDS

    def end(self, holder: str, owner: str | None = MAIN_KEY) -> bool:
        running = self.runners()
        with self.lock:
            hold = self.holds.get(holder)
            if hold is None:
                return True
            if owner is not MAIN_KEY and hold.owner != owner:
                return False
            hold.note(running, self.clock())
            del self.holds[holder]
            self.release_if_unheld(hold.model, hold.seen, running)
        log.info("PC model session %s ended; its GPU reservation is released", holder[:12])
        return True

    def holds_for(self, holder: str) -> bool:
        with self.lock:
            hold = self.holds.get(holder)
            return hold is not None and hold.until > self.clock()

    def reserves(self, running: dict[str, str]) -> bool:
        with self.lock:
            self.prune(running)
            for model in [model for model in self.released if model not in running]:
                del self.released[model]
            return any(self.reserves_runner(model, runner) for model, runner in running.items())

    def reserves_runner(self, model: str, runner: str) -> bool:
        if any(hold.model == model for hold in self.holds.values()):
            return True
        released = self.released.get(model)
        if released is None:
            return True
        if released != runner:
            del self.released[model]
            return True
        return False

    def prune(self, running: dict[str, str] | None) -> None:
        now = self.clock()
        lapsed = [holder for holder, hold in self.holds.items() if hold.until <= now]
        if not lapsed:
            return
        running = self.runners() if running is None else running
        gone = [self.holds.pop(holder) for holder in lapsed]
        for holder in lapsed:
            log.info("PC model session %s stopped renewing its lease; background work may use the GPU again",
                     holder[:12])
        for model in {hold.model for hold in gone}:
            seen = set().union(*(hold.seen for hold in gone if hold.model == model))
            self.release_if_unheld(model, seen, running)

    def release_if_unheld(self, model: str, seen: set[str], running: dict[str, str]) -> None:
        if any(other.model == model for other in self.holds.values()):
            return
        runner = running.get(model)
        if runner is None or runner not in seen:
            self.released.pop(model, None)
            return
        self.released[model] = runner


def is_holder(value) -> bool:
    return isinstance(value, str) and bool(HOLDER.fullmatch(value))


def apply(lease: PcLease, holder: str, state: str, model: str = "", owner: str | None = MAIN_KEY) -> float | None:
    if state == ENDED:
        return 0 if lease.end(holder, owner) else None
    seconds = STATE_SECONDS[state]
    return seconds if lease.renew(holder, model, seconds, owner) else None


lease = PcLease()
