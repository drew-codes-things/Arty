import contextlib
import contextvars
import hashlib
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass

import engine_guard
import later_queue
import models
import pc_lease
import policy

from reply_rules import LOOK_ONLY_TOOLS, NOT_ACTIONS

log = logging.getLogger("brain")

RENEW_EVERY_SECONDS = 5
PC_QUIET_SECONDS = 180
PC_QUIET_SETTING = "manual_rpc_quiet_seconds"
LOOKS_BEFORE_LOST = 2
PATIENCE_SECONDS = 1800
PATIENCE_SETTING = "manual_rpc_patience_seconds"
CONNECTED_SILENCE_SECONDS = 600
CONNECTED_SILENCE_SETTING = "manual_rpc_connected_silence_seconds"
KEEP_STEPS_SECONDS = 3600
STEP_TEXT_CHARS = 200
TURN_KEY_CHARS = 32
TURN_ID_CHARS = 100
CLIENT_LEFT = "the app was closed before it was finished"
PC_SILENT = "the PC running {model} stopped answering"
INCOMPLETE_NOTE = "(This reply is incomplete: {reason}.)"
STEPS_NOT_REPEATED = "These steps had already run, so I won't repeat them if you send the same message again:\n{steps}"
RAN_BEFORE = ("Not run again: {name} already ran for this same message in an earlier attempt that was cut off. "
              "What ran then:\n{steps}\nDon't do it a second time; tell the user it was already done.")
STARTED_BEFORE = ("Not run again: {name} was already started for this same message in an earlier attempt that was cut off, "
                  "so it may or may not have happened. Don't do it a second time unasked; tell the user to check first.")
NAMED_READS = frozenset({
    "analyse_sound", "ask_other_model", "ask_user", "email_inbox", "email_read", "identify_song", "list_jobs",
    "list_models", "list_tasks", "look_at_attachment", "quiz_progress", "read_attached_file", "read_image_text",
    "spreadsheet", "tasks_today", "keep_search", "read_later_list", "home_devices", "week_recap", "homelab__diagnose", "homelab__list_desktop_snapshots", "homelab__nextcloud_get",
    "homelab__nextcloud_list", "homelab__nextcloud_search", "homelab__proxmox_status", "homelab__pufferpanel_servers", "homelab__service_status",
    "homelab__media_new", "homelab__media_playing", "homelab__media_search",
    "homelab__media_coming_up", "homelab__media_scan_status", "homelab__plan_state",
    "homelab__weekly_report", "workspace__active_window", "workspace__browser_read", "workspace__browser_listed", "workspace__find_on_screen",
    "workspace__get_clipboard", "workspace__gmail_account", "workspace__gmail_message", "workspace__gmail_read", "workspace__gmail_search",
    "workspace__gmail_unread", "workspace__linkedin_posts", "workspace__list_files", "workspace__list_windows",
    "workspace__look_at_desktop", "workspace__read_file", "workspace__read_screen_text", "workspace__read_terminal",
    "workspace__screen_size", "workspace__youtube_info"})
READ_PATTERNS = ["time__*", "sequential_thinking__*"]
READ_ONLY_TOOLS = later_queue.LATER_READ_TOOLS | LOOK_ONLY_TOOLS | NOT_ACTIONS | NAMED_READS
_turn_key: contextvars.ContextVar = contextvars.ContextVar("pc_turn_key", default="")


def is_an_action(name: str) -> bool:
    return name not in READ_ONLY_TOOLS and not policy.matches(name, READ_PATTERNS)


def is_turn_id(value) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= TURN_ID_CHARS


def turn_key(caller: str, chat: str, client: str, turn_id) -> str:
    if not is_turn_id(turn_id):
        return ""
    named = json.dumps([caller, chat, client, turn_id.strip()], ensure_ascii=False)
    return hashlib.sha256(named.encode()).hexdigest()[:TURN_KEY_CHARS]


@contextlib.contextmanager
def turn(key: str):
    token = _turn_key.set(key)
    try:
        yield key
    finally:
        _turn_key.reset(token)


def current_turn_key() -> str:
    return _turn_key.get()


def seconds_setting(config: dict, name: str, default: float) -> float:
    chosen = config.get(name)
    is_a_number = isinstance(chosen, (int, float)) and not isinstance(chosen, bool)
    return float(chosen) if is_a_number and chosen > 0 else default


def patience(config: dict) -> float:
    return seconds_setting(config, PATIENCE_SETTING, PATIENCE_SECONDS)


def connected_silence(config: dict) -> float:
    return seconds_setting(config, CONNECTED_SILENCE_SETTING, CONNECTED_SILENCE_SECONDS)


def quiet_window(config: dict) -> float:
    return seconds_setting(config, PC_QUIET_SETTING, PC_QUIET_SECONDS)


def bytes_moved(before: dict, now: dict) -> bool:
    if now.keys() - before.keys():
        return True
    return any(now[inode].acked > before[inode].acked or now[inode].received > before[inode].received
               for inode in now.keys() & before.keys())


def is_retransmitting(before: dict, now: dict) -> bool:
    return any(now[inode].queued > 0 and now[inode].retransmits > before[inode].retransmits
               and now[inode].acked <= before[inode].acked
               for inode in now.keys() & before.keys())


def first_line(text: str) -> str:
    lines = str(text).strip().splitlines()
    return lines[0][:STEP_TEXT_CHARS] if lines else "no result"


def incomplete_answer(reason: str, ran: list[tuple[str, str]]) -> str:
    note = INCOMPLETE_NOTE.format(reason=reason)
    actions = [(name, result) for name, result in ran if is_an_action(name)]
    if not actions:
        return note
    steps = "\n".join(f"- {name}: {first_line(result)}" for name, result in actions)
    return f"{note}\n\n{STEPS_NOT_REPEATED.format(steps=steps)}"


class PcTurn:
    def __init__(self, model: str, client_is_here=None, lease: pc_lease.PcLease | None = None, activity=None,
                 patience_seconds: float = PATIENCE_SECONDS,
                 connected_silence_seconds: float = CONNECTED_SILENCE_SECONDS,
                 quiet_seconds: float = PC_QUIET_SECONDS):
        self.model = model
        self.alias = models.manual_rpc_alias(model) or model
        self.client_is_here = client_is_here or (lambda: True)
        self.lease = lease or pc_lease.lease
        self.clock = self.lease.clock
        self.activity = activity or (lambda: models.manual_rpc_activity(self.alias))
        self.patience_seconds = patience_seconds
        self.holder = uuid.uuid4().hex
        self.lock = threading.Lock()
        self.calling = False
        self.last_sign = self.last_line = self.clock()
        self.connected_silence_seconds = connected_silence_seconds
        self.quiet_seconds = quiet_seconds
        self.forget_the_runner("")
        self.reason = ""
        self.done = threading.Event()

    def renew(self) -> None:
        self.lease.renew(self.holder, self.alias, pc_lease.LEASE_SECONDS)

    def call_started(self, model: str):
        if model != self.model:
            return None
        with self.lock:
            self.calling = True
            self.last_sign = self.last_line = self.clock()
        if not self.is_stopped():
            self.renew()
        return self.heard

    def heard(self) -> None:
        with self.lock:
            self.last_sign = self.last_line = self.clock()
        if not self.is_stopped():
            self.renew()

    def look_at_the_runner(self) -> None:
        sample = self.activity()
        with self.lock:
            now = self.clock()
            if sample is None or sample.runner != self.runner:
                self.forget_the_runner(sample.runner if sample is not None else "")
            if sample is None:
                return
            if sample.cpu is not None and self.last_cpu is not None and sample.cpu != self.last_cpu:
                self.last_sign = now
            self.last_cpu = sample.cpu
            self.note_the_connection(sample.connected)
            self.note_the_links(sample.links, now)

    def forget_the_runner(self, runner: str) -> None:
        self.runner, self.last_cpu, self.last_links, self.last_readable_at = runner, None, None, None
        self.connection_watched = self.connected = self.links_readable = self.seen_connected = False
        self.lost_looks = self.stuck_looks = 0

    def note_the_connection(self, connected: bool | None) -> None:
        self.connection_watched, self.connected = connected is not None, bool(connected)
        if connected:
            self.seen_connected, self.lost_looks = True, 0
        elif connected is False and self.seen_connected:
            self.lost_looks += 1
        else:
            self.lost_looks = 0

    def note_the_links(self, links: dict | None, now: float) -> None:
        self.links_readable = links is not None
        if links is None:
            return
        before, self.last_links = self.last_links, links
        readable_before, self.last_readable_at = self.last_readable_at, now
        if before is None:
            self.stuck_looks = 0
            return
        if bytes_moved(before, links):
            self.last_sign = max(self.last_sign, self.earliest_proof_of_life(readable_before, now))
        self.stuck_looks = self.stuck_looks + 1 if is_retransmitting(before, links) else 0

    def earliest_proof_of_life(self, readable_before: float, now: float) -> float:
        return min(now, max(readable_before + self.quiet_seconds, now - self.quiet_seconds))

    def allowed_silence(self) -> float:
        if not self.connection_watched:
            return self.patience_seconds
        if self.connected and not self.links_readable:
            return min(self.connected_silence_seconds, self.patience_seconds)
        return min(self.quiet_seconds, self.patience_seconds)

    def pc_is_gone(self) -> bool:
        with self.lock:
            if not self.calling:
                return False
            now = self.clock()
            lost_the_pc = self.lost_looks >= LOOKS_BEFORE_LOST or self.stuck_looks >= LOOKS_BEFORE_LOST
            quiet_too_long = now - self.last_sign > self.allowed_silence()
            return lost_the_pc or quiet_too_long or now - self.last_line > self.patience_seconds

    def call_ended(self, model: str) -> None:
        if model != self.model:
            return
        with self.lock:
            self.calling = False
        self.heard()

    def stop_reason(self) -> str:
        with self.lock:
            if self.reason:
                return self.reason
        if not self.client_is_here():
            found = CLIENT_LEFT
        elif self.pc_is_gone():
            found = PC_SILENT.format(model=self.model)
        else:
            return ""
        with self.lock:
            if not self.reason:
                self.reason = found
                log.warning("cut a reply on %s short: %s", self.model, found)
            return self.reason

    def is_stopped(self) -> bool:
        return bool(self.stop_reason())

    def tick(self) -> None:
        self.look_at_the_runner()
        if not self.is_stopped():
            self.renew()

    def keep_renewing(self) -> None:
        while not self.done.wait(RENEW_EVERY_SECONDS):
            self.tick()

    def guard(self) -> engine_guard.Guard:
        return engine_guard.Guard(float("inf"), self.is_stopped, watch=self, outside=True)

    def start(self) -> None:
        self.renew()

    @contextlib.contextmanager
    def held(self):
        self.start()
        renewer = threading.Thread(target=self.keep_renewing, name="pc-lease", daemon=True)
        renewer.start()
        try:
            with engine_guard.guarded(self.guard()):
                yield self
        finally:
            self.done.set()
            renewer.join()
            self.settle()

    def settle(self) -> None:
        with self.lock:
            cut_off = bool(self.reason)
        if cut_off:
            self.lease.end(self.holder)
        else:
            self.lease.renew(self.holder, self.alias, pc_lease.BETWEEN_REPLIES_SECONDS)


@dataclass
class Step:
    key: str
    name: str
    arguments: dict
    attempt: str
    result: str | None = None


class StepLedger:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.steps: dict[str, list[Step]] = {}
        self.kept_until: dict[str, float] = {}
        self.recording: set[tuple[str, str]] = set()

    def begin(self, key: str, attempt: str) -> None:
        if not key:
            return
        with self.lock:
            self.recording.add((key, attempt))

    def end(self, key: str, attempt: str, cut_off: bool) -> None:
        with self.lock:
            self.recording.discard((key, attempt))
            if not cut_off:
                self.drop(key, lambda step: step.attempt == attempt)
            elif any(step.attempt == attempt for step in self.steps.get(key, [])):
                self.kept_until[key] = self.clock() + KEEP_STEPS_SECONDS

    def forget(self, key: str) -> None:
        with self.lock:
            self.drop(key, lambda step: (key, step.attempt) not in self.recording)

    def drop(self, key: str, is_dropped) -> None:
        kept = [step for step in self.steps.get(key, []) if not is_dropped(step)]
        if kept:
            self.steps[key] = kept
            return
        self.steps.pop(key, None)
        self.kept_until.pop(key, None)

    def started(self, key: str, attempt: str, name: str, arguments: dict) -> Step | None:
        if not is_an_action(name):
            return None
        with self.lock:
            if (key, attempt) not in self.recording:
                return None
            step = Step(key, name, dict(arguments or {}), attempt)
            self.steps.setdefault(key, []).append(step)
            return step

    def finished(self, step: Step | None, result: str | None, acted: bool) -> None:
        if step is None:
            return
        with self.lock:
            if acted:
                step.result = str(result)
                return
            self.drop(step.key, lambda kept: kept is step)

    def earlier(self, key: str, attempt: str, name: str) -> list[Step]:
        if not key or not is_an_action(name):
            return []
        with self.lock:
            self.forget_old()
            return [step for step in self.steps.get(key, []) if step.name == name and step.attempt != attempt]

    def forget_old(self) -> None:
        now = self.clock()
        for key in [key for key, until in self.kept_until.items() if until <= now]:
            del self.kept_until[key]
            self.drop(key, lambda step, key=key: (key, step.attempt) not in self.recording)


def not_repeated(name: str, earlier: list[Step]) -> str:
    done = [step for step in earlier if step.result is not None]
    if not done:
        return STARTED_BEFORE.format(name=name)
    steps = "\n".join(f"- {name}({json.dumps(step.arguments, ensure_ascii=False)[:STEP_TEXT_CHARS]}): "
                      f"{first_line(step.result)}" for step in done)
    return RAN_BEFORE.format(name=name, steps=steps)


steps = StepLedger()
