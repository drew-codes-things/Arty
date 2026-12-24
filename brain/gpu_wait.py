import functools
import http.client
import json
import logging
import re
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import content_rules
import engine_guard
import job_gate
import models

log = logging.getLogger("brain")

SWITCH = "wait_estimates"
BUSY_SETTINGS = "busy_gpu"
TRAINER_URL_SETTING = "trainer_url"
TRAINER_STATUS_SECONDS = 1
REFRESH_SECONDS = 15
STALE_SECONDS = 3 * REFRESH_SECONDS
SAMPLES_KEPT = 20
FEWEST_SAMPLES = 3
WINDOW = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")
MINUTE = 60
LOCKED, TRAINING, PC_MODEL, LONG_JOB = "gpu_lock", "training", "pc_model", "long_job"
WORDS = {LOCKED: "the GPU is reserved for other work", TRAINING: "the GPU is training my own model",
         PC_MODEL: "a model that needs the PC is running", LONG_JOB: "a background task is using the model"}
queue_counters: list = []


@dataclass(frozen=True)
class Busy:
    reason: str
    free_at: float | None = None

    @property
    def words(self) -> str:
        return WORDS[self.reason]


def busy_settings(config: dict) -> dict:
    settings = config.get(BUSY_SETTINGS)
    return settings if isinstance(settings, dict) else {}


def parsed_windows(texts) -> list[tuple[int, int]]:
    windows = []
    for text in texts if isinstance(texts, list) else []:
        found = WINDOW.match(str(text).strip())
        if not found:
            continue
        start_hour, start_minute, end_hour, end_minute = (int(part) for part in found.groups())
        start, end = start_hour * MINUTE + start_minute, end_hour * MINUTE + end_minute
        if start != end and max(start, end) <= 24 * MINUTE:
            windows.append((start, end))
    return windows


def window_end(windows: list[tuple[int, int]], now: datetime) -> datetime | None:
    minute = now.hour * MINUTE + now.minute
    for start, end in windows:
        inside = start <= minute < end if start < end else minute >= start or minute < end
        if inside:
            ends_today = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=end)
            return ends_today if ends_today > now else ends_today + timedelta(days=1)
    return None


def trainer_status(url: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/status", timeout=TRAINER_STATUS_SECONDS) as response:
            status = json.loads(response.read() or b"{}")
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as error:
        log.info("the training controller didn't answer its status (%s); using the training hours in brain.json", error)
        return None
    return status if isinstance(status, dict) else None


def training(config: dict, now: datetime) -> Busy | None:
    url = str((config.get("jobs") or {}).get(TRAINER_URL_SETTING) or "")
    status = trainer_status(url) if url else None
    if status is not None:
        if status.get("training") is not True:
            return None
        end = window_end(parsed_windows(status.get("training_hours")), now)
        return Busy(TRAINING, end.timestamp() if end else None)
    end = window_end(parsed_windows(busy_settings(config).get("training_hours")), now)
    return Busy(TRAINING, end.timestamp()) if end else None


@functools.lru_cache(maxsize=8)
def tell_unreadable_lock(path: Path, error: str) -> None:
    log.warning("can't see whether %s exists (%s), so the GPU lock doesn't count as busy for wait estimates", path, error)


def lock_is_known_held(path: Path) -> bool:
    try:
        path.stat()
    except FileNotFoundError:
        return False
    except OSError as error:
        tell_unreadable_lock(path, type(error).__name__)
        return False
    try:
        return not job_gate.clear_stale_own_ai_lock(path)
    except (OSError, UnicodeDecodeError):
        return True


def checked_busy(config: dict, now: float) -> Busy | None:
    if lock_is_known_held(Path(str((config.get("jobs") or {}).get("gpu_lock") or job_gate.DEFAULT_LOCK_FILE))):
        return Busy(LOCKED)
    if found := training(config, datetime.fromtimestamp(now)):
        return found
    if models.manual_rpc_in_use():
        return Busy(PC_MODEL)
    return Busy(LONG_JOB) if engine_guard.task_model_calls.in_flight() else None


class BusyCheck:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.cached: tuple[float, Busy | None] | None = None

    def refresh(self, config: dict) -> Busy | None:
        moment = self.clock()
        found = checked_busy(config, moment)
        with self.lock:
            self.cached = (moment, found)
        return found

    def known(self) -> Busy | None:
        with self.lock:
            cached = self.cached
        if cached is None or self.clock() - cached[0] > STALE_SECONDS:
            return None
        return cached[1]


def refresh_loop(load_config, stop: threading.Event | None = None):
    stop = stop or threading.Event()
    while True:
        try:
            busy_check.refresh(load_config())
        except Exception:  # noqa: BLE001
            log.exception("couldn't check how busy the GPU is; trying again in %d s", REFRESH_SECONDS)
        if stop.wait(REFRESH_SECONDS):
            return


def is_timed(raw, alone: bool, agent: bool) -> bool:
    model = str(raw.get("model") or "") if isinstance(raw, dict) else ""
    return used_the_model(raw) and alone and not agent and not content_rules.is_remote(model)


def used_the_model(raw) -> bool:
    return isinstance(raw, dict) and bool(raw.get("eval_count"))


class ReplyTimes:
    def __init__(self):
        self.lock = threading.Lock()
        self.samples: deque = deque(maxlen=SAMPLES_KEPT)

    def record(self, seconds: float, busy: Busy | None, raw) -> None:
        if not used_the_model(raw) or seconds <= 0:
            return
        with self.lock:
            self.samples.append((seconds, busy.reason if busy else ""))

    def typical(self, busy: Busy | None) -> tuple[float | None, int]:
        wanted = busy.reason if busy else ""
        with self.lock:
            matching = [seconds for seconds, reason in self.samples if reason == wanted]
        return (statistics.median(matching) if len(matching) >= FEWEST_SAMPLES else None), len(matching)


def in_words(seconds: float) -> str:
    if seconds < 45:
        return "under a minute"
    minutes = max(1, round(seconds / MINUTE))
    return "about a minute" if minutes == 1 else f"about {minutes} minutes"


def ahead_now() -> int:
    return sum(max(0, int(count())) for count in queue_counters)


def is_switched_on(config: dict) -> bool:
    return config.get(SWITCH, True) is not False


def slow_words(busy: Busy | None, in_words_now: str | None) -> str:
    why = f"{busy.words[0].upper()}{busy.words[1:]}, so replies are slow." if busy else "Arty is answering another chat first."
    return f"{why} A reply would take {in_words_now}." if in_words_now else f"{why} Can't tell yet how long a reply would take."


def estimate(config: dict, ahead: int | None = None) -> dict:
    busy = busy_check.known()
    waiting = ahead_now() if ahead is None else ahead
    per_reply, samples = reply_times.typical(busy)
    seconds = round(per_reply * (waiting + 1)) if per_reply and is_switched_on(config) else None
    delayed, said = busy is not None or waiting > 0, in_words(seconds) if seconds is not None else None
    return {"busy": busy is not None, "reason": busy.reason if busy else None, "message": busy.words if busy else None,
            "free_at": busy.free_at if busy else None, "ahead": waiting, "delayed": delayed,
            "estimate_seconds": seconds, "estimate": said, "samples": samples,
            **({"words": slow_words(busy, said)} if delayed else {})}


busy_check = BusyCheck()
reply_times = ReplyTimes()
