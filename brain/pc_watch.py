import contextlib
import hashlib
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import connections
import device_presence
import held_actions
import notify
import pc_pause
import pc_screen
import pc_takeover
import remote_sessions
from api_support import ApiError
from pc_takeover import FREE, HELD, PAUSED, TAKING

log = logging.getLogger("brain.pc_watch")

ROUTE = ["v1", "own-pc"]
SESSION_HEADER = "X-Arty-Pc-Session"
MARK_HEADER = "X-Arty-Pc-Picture"
FRAME, INPUT = "frame", "input"
QUIET_PATHS = frozenset({f"/{'/'.join(ROUTE)}/{part}" for part in (FRAME, INPUT)})
WEB_SCHEMES = ("http", "https")
SAME_SITE = "same-origin"
TICKET_SECONDS = 30
MOST_TICKETS = 20
WATCHING_SECONDS = 30
LINK_SECONDS = 6
SWEEP_SECONDS = 1
LONGEST_RETRY_SECONDS = 60
MOST_SESSIONS = 4
MAX_BODY_BYTES = 512 * 1024
STEP_WAIT_SECONDS, SERVER_WAIT_SECONDS = 20, 10
LONGEST_STEP_SECONDS = 60
FRAME_GAP_SECONDS = 1 / pc_screen.FRAMES_PER_SECOND
MOST_BYTES_PER_SECOND = 400_000
MARK_CHARS = 16

SWITCHED_OFF = 'Watching Arty\'s PC is switched off. Set "pc_takeover": {"enabled": true} in brain.json to use it.'
OTHER_SITE = "Arty's PC is only shown to Arty's own app, not to another website"
MAY_NOT = "This device may not see or use Arty's PC. Turn on remote control for it under Approved devices first."
BAD_TICKET = "that ticket was used, ran out or is for another device; ask for a new one"
NO_SESSION = "this view of Arty's PC has ended; open it again"
TOO_MANY = "Arty's PC is being watched on enough devices already; close it on one first"
NOT_YOURS = "you don't have Arty's mouse and keyboard; take over first"
HELD_BY = "{name} has Arty's mouse and keyboard. Hand it back there first."
NOT_KEPT = "couldn't note that you are taking over, so nothing was changed"
STILL_HELD_DOWN = "Arty's PC didn't answer, so held keys may still be down there. It stays paused; try again."
BAD_NUMBER = "n must be a whole number that goes up with every batch"
HAS_IT_TITLE, LOST_TITLE, BACK_TITLE = "Arty's PC: you have it", "Arty's PC: still paused", "Arty's PC: handed back"
HAS_IT = "{name} has the mouse and keyboard of Arty's PC. Arty does nothing there until you hand it back."
STOPPED_WITH_IT = " These were already approved but are not done now, so ask again if you still want them:\n{items}"
STOPPED_UNNAMED = " Something you approved in a private chat is not done now either."
HOMELAB_WAS_SILENT = (" The homelab tool server didn't answer, so what Arty still ran on its PC was ended without waiting for that server. "
                      "A file it was fetching from Nextcloud may still arrive there.")
LOST = "The connection to {name} dropped, so its keys and buttons were let go. Arty stays paused until you hand the PC back in the app."
BACK = "Arty has its PC again."


@dataclass(frozen=True)
class Picture:
    data: bytes
    mark: str


@dataclass(frozen=True)
class Ticket:
    device: device_presence.Device
    key: str
    until: float


@dataclass
class Session:
    id: str
    device: device_presence.Device
    key: str
    screen: tuple[int, int]
    heard: float
    at_work: int = 0
    next_picture: float = 0.0
    last_number: int = 0
    holder: pc_takeover.Holder | None = None
    asked: float = 0.0


def hashed(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()


def refuse_another_site(headers) -> None:
    if headers.get("Sec-Fetch-Site") not in (None, SAME_SITE):
        raise ApiError(403, OTHER_SITE)
    if (origin := headers.get("Origin")) is None:
        return
    parts = urlsplit(origin)
    if parts.scheme not in WEB_SCHEMES or not parts.netloc or parts.netloc.lower() != str(headers.get("Host") or "").strip().lower():
        raise ApiError(403, OTHER_SITE)


@dataclass
class Watch:
    desk: pc_takeover.Desk = field(default_factory=lambda: pc_takeover.desk)
    clock: object = time.monotonic
    sleep: object = time.sleep
    keeps_watch: bool = True

    def __post_init__(self):
        self.lock, self.hands = threading.RLock(), threading.RLock()
        self.tickets: dict[str, Ticket] = {}
        self.sessions: dict[str, Session] = {}
        self.pressed = pc_screen.EVERYTHING
        self.sweeper: threading.Thread | None = None
        self.failures, self.next_try = 0, 0.0

    def ticket(self, device: device_presence.Device, key: str) -> dict:
        made, now = secrets.token_urlsafe(32), self.clock()
        with self.lock:
            self.tickets = {name: kept for name, kept in self.tickets.items() if kept.until > now and kept.device.id != device.id}
            if len(self.tickets) >= MOST_TICKETS:
                raise ApiError(429, TOO_MANY)
            self.tickets[hashed(made)] = Ticket(device, key, now + TICKET_SECONDS)
        return {"ticket": made, "expires_in": TICKET_SECONDS}

    def open(self, ticket, device: device_presence.Device, key: str) -> dict:
        with self.lock:
            kept = self.tickets.pop(hashed(ticket), None) if isinstance(ticket, str) else None
        if kept is None or kept.until <= self.clock() or kept.device.id != device.id or not secrets.compare_digest(kept.key, key):
            raise ApiError(403, BAD_TICKET)
        self.end_sessions(lambda session: session.device.id == device.id or self.is_forgotten(session))
        screen = pc_screen.size()
        made = secrets.token_urlsafe(32)
        with self.lock:
            if len(self.sessions) >= MOST_SESSIONS:
                raise ApiError(429, TOO_MANY)
            self.sessions[made] = Session(made, device, key, screen, self.clock())
        return {"session": made, "width": screen[0], "height": screen[1]}

    def is_forgotten(self, session: Session) -> bool:
        return not session.at_work and self.clock() - session.heard > WATCHING_SECONDS

    @contextlib.contextmanager
    def used(self, session_id, key: str):
        with self.lock:
            session = self.sessions.get(session_id) if isinstance(session_id, str) else None
            if session is None or self.is_forgotten(session) or not secrets.compare_digest(session.key, key):
                raise ApiError(410, NO_SESSION)
            session.at_work += 1
            session.heard = self.clock()
        try:
            yield session
        finally:
            with self.lock:
                session.at_work -= 1
                session.heard = self.clock()

    def picture(self, session: Session, mark: str) -> Picture | None:
        with self.lock:
            now = self.clock()
            starts = max(now, session.next_picture)
            session.next_picture = starts + FRAME_GAP_SECONDS
        if starts > now:
            self.sleep(starts - now)
        data = pc_screen.picture(*session.screen)
        found = Picture(data, hashlib.sha256(data).hexdigest()[:MARK_CHARS])
        if found.mark == mark:
            return None
        with self.lock:
            session.next_picture = max(session.next_picture, starts + len(data) / MOST_BYTES_PER_SECOND)
        return found

    def take(self, session: Session) -> None:
        if self.desk.is_held_by(session.id):
            return
        claim = self.ask_for(session)
        self.keep_watch()
        is_step_over = self.desk.wait_for_the_step(session.id, STEP_WAIT_SECONDS)
        busy = connections.busy_desktop_server(SERVER_WAIT_SECONDS) if is_step_over and self.desk.may_run_on else None
        with self.hands:
            if not self.desk.is_claimed_by(claim):
                return
            is_at_the_limit = self.clock() - session.asked >= LONGEST_STEP_SECONDS
            is_homelab_silent = is_at_the_limit and busy == connections.ASKS_THE_SERVER_THAT_FETCHES_FILES
            if is_step_over and (busy is None or is_homelab_silent):
                self.hand_over(session, is_homelab_silent)
            elif is_at_the_limit:
                pc_screen.end_what_arty_runs()

    def hand_over(self, session: Session, is_homelab_silent: bool) -> None:
        pc_screen.end_what_arty_runs()
        pc_screen.stop_what_arty_left()
        self.pressed = pc_screen.EVERYTHING
        self.let_go()
        try:
            self.desk.grant(session.id)
        except OSError:
            raise ApiError(503, NOT_KEPT) from None
        if is_homelab_silent:
            self.desk.lose_sight()
        self.tell_who_has_it(session, is_homelab_silent)

    def ask_for(self, session: Session) -> pc_takeover.Holder:
        with self.lock:
            if self.sessions.get(session.id) is not session:
                raise ApiError(410, NO_SESSION)
            if session.holder is None:
                session.holder = pc_takeover.Holder(session.id, session.device.id, session.device.name, time.time())
                session.asked = self.clock()
            try:
                self.desk.ask_for(session.holder)
            except pc_takeover.HeldElsewhere as error:
                session.holder = None
                raise ApiError(409, HELD_BY.format(name=error)) from None
            except OSError:
                raise ApiError(503, NOT_KEPT) from None
            return session.holder

    def tell_who_has_it(self, session: Session, is_homelab_silent: bool) -> None:
        dropped, _ = held_actions.holding.undo()
        real = [held for held in dropped if not held.limits.test]
        told = [held for held in real if not held.limits.private]
        items = held_actions.listed_summaries([{"summary": held.summary} for held in told])
        notify.send(HAS_IT_TITLE, HAS_IT.format(name=session.device.name) + (HOMELAB_WAS_SILENT if is_homelab_silent else "")
                    + (STOPPED_WITH_IT.format(items=items) if told else "")
                    + (STOPPED_UNNAMED if len(told) < len(real) else ""), category=notify.ARTY)
        log.info("%s took over Arty's PC", session.device.id)

    def act(self, session: Session, number, events) -> bool:
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise ApiError(400, BAD_NUMBER)
        try:
            steps = pc_screen.checked(events, session.screen)
        except pc_screen.BadEvent as error:
            raise ApiError(400, str(error)) from None
        with self.hands:
            if not self.desk.is_held_by(session.id):
                raise ApiError(409, NOT_YOURS)
            if number <= session.last_number:
                return False
            session.last_number = number
            changes = [change for change in map(pc_screen.change_of, events) if change]
            self.pressed = self.pressed | {held for way, held in changes if way == "down"}
            pc_screen.send(steps)
            for way, held in changes:
                self.pressed = self.pressed | {held} if way == "down" else self.pressed - {held}
            return True

    def let_go(self) -> None:
        with self.hands:
            pc_screen.let_go(self.pressed)
            self.pressed, self.failures, self.next_try = frozenset(), 0, 0.0

    def let_go_if_reached(self) -> bool:
        try:
            self.let_go()
            return True
        except pc_screen.ScreenError:
            self.failures += 1
            self.next_try = self.clock() + min(2 ** min(self.failures, 10), LONGEST_RETRY_SECONDS)
            log.warning("held keys on Arty's PC couldn't be let go yet; trying again")
            return False

    def release(self, session: Session) -> None:
        if self.desk.is_held_by(session.id):
            self.let_go()

    def hand_back(self, device: device_presence.Device) -> None:
        try:
            is_handed_back = self.let_go_and_hand_back(device)
        except pc_takeover.HeldElsewhere as error:
            raise ApiError(409, HELD_BY.format(name=error)) from None
        if not is_handed_back:
            return
        notify.send(BACK_TITLE, BACK, category=notify.ARTY)
        log.info("Arty has its PC back")
        pc_pause.carry_on_tasks()

    def let_go_and_hand_back(self, device: device_presence.Device) -> bool:
        with self.hands:
            if self.desk.is_free():
                return False
            self.desk.refuse_another(device.id)
            if not self.let_go_if_reached():
                raise ApiError(502, STILL_HELD_DOWN)
            with self.lock:
                self.desk.hand_back(device.id)
                for session in self.sessions.values():
                    session.holder = None
            return True

    def end_sessions(self, is_over) -> None:
        with self.lock:
            ended = [session for session in self.sessions.values() if is_over(session)]
            for session in ended:
                del self.sessions[session.id]
        for session in ended:
            self.lost(session)

    def lost(self, session: Session) -> None:
        with self.hands:
            if not self.desk.lose(session.id):
                return
            self.let_go_if_reached()
        notify.send(LOST_TITLE, LOST.format(name=session.device.name), urgent=True, category=notify.ARTY)
        log.info("the link of whoever held Arty's PC dropped; it stays paused")

    def forget_device(self, device_id: str) -> None:
        with self.lock:
            self.tickets = {name: kept for name, kept in self.tickets.items() if kept.device.id != device_id}
        self.end_sessions(lambda session: session.device.id == device_id)

    def has_lapsed(self, session: Session) -> bool:
        return session.holder is not None and not session.at_work and self.clock() - session.heard > LINK_SECONDS

    def sweep(self) -> bool:
        self.end_sessions(lambda session: self.is_forgotten(session) or self.has_lapsed(session))
        state, _, _ = self.desk.now()
        if state == PAUSED and self.pressed and self.clock() >= self.next_try:
            self.let_go_if_reached()
        return state in (TAKING, HELD) or bool(state == PAUSED and self.pressed)

    def look_after_the_last_holder(self) -> None:
        if not self.desk.is_free():
            self.keep_watch()

    def keep_watch(self) -> None:
        with self.lock:
            if not self.keeps_watch or (self.sweeper is not None and self.sweeper.is_alive()):
                return
            self.sweeper = threading.Thread(target=self.sweep_until_free, name="pc-watch", daemon=True)
            self.sweeper.start()

    def sweep_until_free(self) -> None:
        while True:
            self.sleep(SWEEP_SECONDS)
            try:
                goes_on = self.sweep()
            except Exception:
                log.exception("couldn't look after who holds Arty's PC; trying again")
                continue
            with self.lock:
                if not goes_on and self.desk.now()[0] in (FREE, PAUSED):
                    self.sweeper = None
                    return


watch = Watch()


def view(config: dict, device: device_presence.Device | None) -> dict:
    state, holder, _ = pc_takeover.desk.now()
    return {"enabled": pc_takeover.is_switched_on(config), "state": state, "holder": holder.name if holder is not None else None,
            "since": holder.since if holder is not None else None,
            "here": holder is not None and device is not None and holder.device == device.id,
            "paused_tasks": pc_pause.paused_tasks(), "seen": pc_takeover.desk.version}


def follow(config: dict, device: device_presence.Device | None, query: dict) -> dict:
    seen, wait = (query.get("seen") or [""])[0], remote_sessions.capped_wait((query.get("wait") or ["0"])[0])
    desk = pc_takeover.desk
    desk.now()
    with desk.changed:
        desk.changed.wait_for(lambda: str(desk.version) != seen, timeout=wait)
    return view(config, device)


def refuse_without_control(caller: remote_sessions.Caller) -> None:
    if not caller.may_control:
        raise ApiError(403, MAY_NOT)


def known_device(caller: remote_sessions.Caller, via) -> device_presence.Device:
    refuse_without_control(caller)
    device = device_presence.device_of(caller, via)
    if device is None:
        raise ApiError(400, device_presence.WHICH_DEVICE)
    return device


def answer(method: str, parts: list[str], query: dict, body: dict, headers, caller: remote_sessions.Caller, config: dict):
    refuse_another_site(headers)
    if method == "GET" and not parts:
        return 200, follow(config, device_presence.device_of(caller, (query.get("via") or [""])[0]), query)
    try:
        return answer_action(method, parts, query, body, headers, caller, config)
    except pc_screen.ScreenError as error:
        raise ApiError(502, str(error)) from None


def answer_action(method: str, parts: list[str], query: dict, body: dict, headers, caller: remote_sessions.Caller, config: dict):
    key = hashed(str(headers.get("Authorization") or ""))
    if (method, parts) == ("POST", ["hand-back"]):
        device = known_device(caller, body.get("via"))
        watch.hand_back(device)
        return 200, view(config, device)
    refuse_without_control(caller)
    if not pc_takeover.is_switched_on(config):
        raise ApiError(403, SWITCHED_OFF)
    if (method, parts) == ("POST", ["tickets"]):
        return 201, watch.ticket(known_device(caller, body.get("via")), key)
    if (method, parts) == ("POST", ["sessions"]):
        return 201, watch.open(body.get("ticket"), known_device(caller, body.get("via")), key)
    if (method, parts) not in (("GET", [FRAME]), ("POST", [INPUT]), ("POST", ["take"]), ("POST", ["release"]), ("POST", ["leave"])):
        raise ApiError(404, "not found")
    with watch.used(headers.get(SESSION_HEADER), key) as session:
        if parts == [FRAME]:
            found = watch.picture(session, (query.get("after") or [""])[0])
            return (200, found) if found is not None else (204, None)
        if parts == [INPUT]:
            return 200, {"done": watch.act(session, body.get("n"), body.get("events"))}
        if parts == ["take"]:
            watch.take(session)
        elif parts == ["release"]:
            watch.release(session)
        else:
            watch.end_sessions(lambda open_session: open_session is session)
        return 200, view(config, session.device)
