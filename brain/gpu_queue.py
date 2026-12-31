import contextlib
import logging
import statistics
import threading
import time
from dataclasses import dataclass, field

import connections
import gpu_wait
import store

log = logging.getLogger("brain")

TASK, LATER, LECTURE = "task", "later", "lecture"
PRIORITIES = {store.ASKED: "asked", store.SCHEDULED: "scheduled", store.UPKEEP: "upkeep"}
SCHEDULED_KIND = "scheduled task"
OWN_KINDS = {store.SCHEDULED_SOURCE: SCHEDULED_KIND, store.SELF_HEAL_SOURCE: "server fix"}
RESUMED = " carried on"
CANT_TELL = "can't tell yet"
MOST_WAITING = 50
MOST_INSTRUCTION_CHARS = 20_000
FULL = f"{MOST_WAITING} background tasks are already waiting, the most I keep. Cancel one or wait for some to finish."
TOO_LONG = f"Those instructions are too long for a background task: {MOST_INSTRUCTION_CHARS} characters is the most."
UPKEEP_WAITS_AT_MOST_SECONDS = 30 * 60
WITHDRAWN_CHECK_SECONDS = 1
SOURCES = {
    "tasks": f"SELECT '{TASK}' AS job, id, source, history IS NOT NULL AS resumed, {store.TASK_CLASS} AS class, front, {store.TASK_TURN} AS turn "
             f"FROM tasks WHERE status = 'queued' AND source NOT IN ('{store.VOICE_NOTE}', '{store.PRIVATE_VOICE_NOTE}', '{store.PC_JOB}', '{store.ARTY_CODE}')",
    "later": f"SELECT '{LATER}', id, '{LATER}', 0, {store.ASKED}, front, created FROM later WHERE status = 'waiting'",
    "lectures": f"SELECT '{LECTURE}', id, '{LECTURE}', 0, {store.ASKED}, front, created FROM lectures "
                "WHERE status = 'queued' AND transcript IS NOT NULL",
}
IN_ORDER = "SELECT * FROM ({}) ORDER BY front IS NULL, front DESC, turn, id"


class NotQueued(Exception):
    pass


@dataclass(frozen=True)
class Waiting:
    job: str
    id: int
    kind: str
    priority: str


@dataclass(frozen=True)
class Place:
    place: int
    priority: str
    estimate_seconds: int | None

    def public(self) -> dict:
        words = CANT_TELL if self.estimate_seconds is None else gpu_wait.in_words(self.estimate_seconds)
        return {"place": self.place, "priority": self.priority, "estimate_seconds": self.estimate_seconds, "estimate": words}


def kind_of_task(source: str, is_resumed: bool) -> str:
    return OWN_KINDS.get(source, TASK) + (RESUMED if is_resumed else "")


def line() -> list[Waiting]:
    with store.connect() as connection:
        tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        queries = [query for table, query in SOURCES.items() if table in tables]
        rows = connection.execute(IN_ORDER.format(" UNION ALL ".join(queries))).fetchall() if queries else []
    return [Waiting(row["job"], row["id"], kind_of_task(row["source"], row["resumed"]) if row["job"] == TASK else row["job"],
                    PRIORITIES[row["class"]]) for row in rows]


@dataclass
class Running:
    kind: str
    started: float


class Worker:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.running: Running | None = None

    @contextlib.contextmanager
    def busy_with(self, kind: str, is_done):
        self.running = Running(kind, self.clock())
        try:
            yield
        finally:
            seconds, self.running = self.clock() - self.running.started, None
            self.keep_time(kind, seconds, is_done)

    def keep_time(self, kind: str, seconds: float, is_done) -> None:
        try:
            if is_done():
                store.note_job_time(kind, seconds)
        except Exception:
            log.exception("couldn't keep how long a %s took", kind)

    def seconds_left(self, times: dict[str, list[float]]) -> float | None:
        running = self.running
        if running is None:
            return 0
        so_far = self.clock() - running.started
        longer = [seconds - so_far for seconds in times.get(running.kind, ()) if seconds > so_far]
        return statistics.median(longer) if longer and typical(running.kind, times) is not None else None


worker = Worker()


def typical(kind: str, times: dict[str, list[float]]) -> float | None:
    measured = times.get(kind, ())
    return statistics.median(measured) if len(measured) >= gpu_wait.FEWEST_SAMPLES else None


def added(first: float | None, second: float | None) -> float | None:
    return None if first is None or second is None else first + second


def are_estimates_wanted(config: dict | None) -> bool:
    try:
        return gpu_wait.is_switched_on(connections.load_config() if config is None else config)
    except (OSError, ValueError) as error:
        log.warning("couldn't read the settings, so no waits are estimated: %s", error)
        return False


def held_reason() -> str | None:
    busy = gpu_wait.busy_check.known()
    return busy.reason if busy is not None and busy.reason != gpu_wait.LONG_JOB else None


def places(config: dict | None = None) -> dict[tuple[str, int], Place]:
    waiting = line()
    if not waiting:
        return {}
    times = store.job_times()
    held = held_reason()
    ahead = worker.seconds_left(times) if are_estimates_wanted(config) and held != gpu_wait.PC_MODEL else None
    found = {}
    for place, entry in enumerate(waiting, 1):
        is_held = entry.job == LATER and held is not None
        found[entry.job, entry.id] = Place(place, entry.priority, None if ahead is None or is_held else round(ahead))
        if not is_held:
            ahead = added(ahead, typical(entry.kind, times))
    return found


def with_places(job: str, items: list[dict], config: dict | None = None) -> list[dict]:
    found = places(config)
    return [{**item, **found[job, item["id"]].public()} if (job, item["id"]) in found else item for item in items]


def with_place(job: str, item: dict) -> dict:
    return with_places(job, [item])[0]


def add_task(title: str, instructions: str, source: str, **details) -> dict:
    if len(instructions) > MOST_INSTRUCTION_CHARS:
        raise NotQueued(TOO_LONG)
    try:
        return store.create_task(title, instructions, source, most_waiting=MOST_WAITING, **details)
    except store.LineIsFull:
        raise NotQueued(FULL) from None


def is_quiet(held: tuple[str, ...] = ()) -> bool:
    return worker.running is None and all(entry.job in held for entry in line())


@dataclass
class Hold:
    since: float
    last_asked: float


class Upkeep:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.holds: dict[str, Hold] = {}

    def may_start(self, name: str) -> bool:
        now = self.clock()
        hold = self.holds.get(name)
        if hold is None or now - hold.last_asked > UPKEEP_WAITS_AT_MOST_SECONDS:
            hold = self.holds[name] = Hold(now, now)
        hold.last_asked = now
        if not is_quiet() and now - hold.since < UPKEEP_WAITS_AT_MOST_SECONDS:
            return False
        del self.holds[name]
        return True


upkeep = Upkeep()


@dataclass(eq=False)
class Borrower:
    kind: str
    granted: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread = field(default_factory=threading.current_thread)
    is_done: bool = False


class SharedTurn:
    def __init__(self):
        self.lock = threading.Lock()
        self.is_open = False
        self.borrower: Borrower | None = None

    @contextlib.contextmanager
    def borrowed(self, kind: str, is_called_off):
        borrower = Borrower(kind)
        try:
            if self.is_open:
                self.borrower = borrower
                self.wait_until_granted(borrower, is_called_off)
            yield borrower
        finally:
            self.withdraw(borrower)
            borrower.finished.set()

    def withdraw(self, borrower: Borrower) -> bool:
        with self.lock:
            is_still_waiting = self.borrower is borrower
            if is_still_waiting:
                self.borrower = None
        return is_still_waiting

    def wait_until_granted(self, borrower: Borrower, is_called_off) -> None:
        while not borrower.granted.wait(WITHDRAWN_CHECK_SECONDS):
            if is_called_off() and self.withdraw(borrower):
                return

    def lend(self) -> bool:
        with self.lock:
            borrower, self.borrower = self.borrower, None
        if borrower is None or not borrower.thread.is_alive():
            return False
        with worker.busy_with(borrower.kind, lambda: borrower.is_done):
            borrower.granted.set()
            while not borrower.finished.wait(WITHDRAWN_CHECK_SECONDS) and borrower.thread.is_alive():
                continue
        return True


shared_turn = SharedTurn()
