import contextlib
import contextvars
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("brain.pc_takeover")

SETTING = "pc_takeover"
STATE_FILE = Path(os.environ.get("PC_TAKEOVER_STATE", "/srv/ai/brain/state/pc-takeover.json"))
FREE, TAKING, HELD, PAUSED = "free", "taking", "held", "paused"
ON_THE_PC = "workspace__"
ALSO_ON_THE_PC = frozenset({"homelab__snapshot_desktop", "homelab__nextcloud_get", "homelab__nextcloud_upload", "research__read_document",
                            "research__git", "research__search_library", "research__reindex_library"})
UNKNOWN_DEVICE = "one of your devices"
HELD_NOW = "tool unavailable: not run, because the user has taken over Arty's own PC. Nothing was done there. Wait until they hand it back."
CHANGED_SINCE = ("tool unavailable: not run, because the user took over Arty's own PC after this was decided and has handed it back since. "
                 "Look at the screen first.")
_scope: contextvars.ContextVar = contextvars.ContextVar("pc_takeover_scope", default=None)


class PcNotFree(RuntimeError):
    pass


class HeldElsewhere(RuntimeError):
    pass


@dataclass(frozen=True)
class Holder:
    session: str
    device: str
    name: str
    since: float


@dataclass
class Scope:
    seen: int | None = None
    has_a_slot: bool = False
    was_used: bool = False
    was_refused: bool = False
    is_over: bool = False


def is_switched_on(config: dict) -> bool:
    setting = config.get(SETTING)
    return isinstance(setting, dict) and setting.get("enabled") is True


class Desk:
    def __init__(self, state_file: Path | None = None, clock=time.time):
        self.state_file, self.clock = state_file, clock
        self.changed = threading.Condition()
        self.state, self.holder, self.epoch, self.running, self.version = FREE, None, 0, 0, 0
        self.is_loaded, self.may_run_on = False, True

    def file(self) -> Path:
        return self.state_file or STATE_FILE

    def load(self) -> None:
        if self.is_loaded:
            return
        self.is_loaded = True
        try:
            kept = json.loads(self.file().read_text(encoding="utf-8"))
            self.epoch = int(kept["epoch"])
            is_paused, name = kept["paused"] is not False, str(kept["name"])
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.error("couldn't read who held Arty's PC, so it stays paused until it is handed back: %s", type(error).__name__)
            self.epoch, is_paused, name = int(self.clock()), True, UNKNOWN_DEVICE
        if is_paused:
            self.state, self.holder = PAUSED, Holder("", "", name, self.clock())

    def save(self, is_paused: bool, epoch: int, name: str) -> None:
        path = self.file()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"paused": is_paused, "epoch": epoch, "name": name}), encoding="utf-8")
        temporary.replace(path)

    def move_to(self, state: str, holder: Holder | None) -> None:
        self.state, self.holder = state, holder
        self.version += 1
        self.changed.notify_all()

    def now(self) -> tuple[str, Holder | None, int]:
        with self.changed:
            self.load()
            return self.state, self.holder, self.epoch

    def is_free(self) -> bool:
        return self.now()[0] == FREE

    def is_held_by(self, session: str) -> bool:
        state, holder, _ = self.now()
        return state == HELD and holder.session == session

    def is_claimed_by(self, holder: Holder) -> bool:
        state, claimed_by, _ = self.now()
        return state == TAKING and claimed_by is holder

    def enter(self, scope: Scope) -> None:
        with self.changed:
            self.load()
            if scope.has_a_slot:
                return
            if self.state != FREE or scope.seen not in (None, self.epoch):
                scope.was_refused = True
                raise PcNotFree(HELD_NOW if self.state != FREE else CHANGED_SINCE)
            scope.has_a_slot = scope.was_used = True
            self.running += 1

    def leave(self, scope: Scope) -> None:
        with self.changed:
            if scope.has_a_slot:
                scope.has_a_slot = False
                self.running -= 1
                self.changed.notify_all()

    def lose_sight(self) -> None:
        with self.changed:
            self.may_run_on = True

    def ask_for(self, holder: Holder) -> None:
        with self.changed:
            self.load()
            if self.state in (TAKING, HELD) and self.holder.session != holder.session:
                raise HeldElsewhere(self.holder.name)
            if self.state != HELD and self.holder != holder:
                self.save(True, self.epoch, holder.name)
                self.move_to(TAKING, holder)

    def wait_for_the_step(self, session: str, seconds: float) -> bool:
        with self.changed:
            self.changed.wait_for(lambda: self.running == 0 or self.state != TAKING, timeout=seconds)
            return self.running == 0 and self.state == TAKING and self.holder.session == session

    def grant(self, session: str) -> bool:
        with self.changed:
            if self.state != TAKING or self.holder.session != session or self.running:
                return False
            epoch = max(self.epoch + 1, int(self.clock()))
            self.save(True, epoch, self.holder.name)
            self.epoch, self.may_run_on = epoch, False
            self.move_to(HELD, self.holder)
            return True

    def lose(self, session: str) -> bool:
        with self.changed:
            if self.state not in (TAKING, HELD) or self.holder.session != session:
                return False
            self.move_to(PAUSED, self.holder)
            return True

    def refuse_another(self, device: str) -> None:
        with self.changed:
            self.load()
            if self.state in (TAKING, HELD) and self.holder.device != device:
                raise HeldElsewhere(self.holder.name)

    def hand_back(self, device: str | None = None) -> None:
        with self.changed:
            self.load()
            if self.state == FREE:
                return
            if device is not None:
                self.refuse_another(device)
            self.save(False, self.epoch, "")
            self.move_to(FREE, None)


desk = Desk()


@contextlib.contextmanager
def scope(seen: int | None = None):
    outer = _scope.get()
    if outer is not None and not outer.is_over:
        yield outer
        return
    opened = Scope(seen)
    token = _scope.set(opened)
    try:
        yield opened
    finally:
        _scope.reset(token)
        opened.is_over = True
        desk.leave(opened)


def touch() -> None:
    opened = _scope.get()
    if opened is None or opened.is_over:
        raise RuntimeError("Arty's PC is only reached inside a scope")
    desk.enter(opened)


def is_on_the_pc(name: str) -> bool:
    return name.startswith(ON_THE_PC) or name in ALSO_ON_THE_PC
