import contextlib
import fcntl
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

log = logging.getLogger("brain")

DEFAULT_LOCK_FILE = os.environ.get("BRAIN_GPU_LOCK", "/root/gpu-lock")
OWN_AI_OWNER = "own-ai-synth"
GUARD_SUFFIX = ".guard"
DEFAULT_GPU_HOURS = (9, 17)
DEFAULT_QUIET_HOURS = (22, 8)
HOURS_IN_DAY = 24


def hour_pair(value, default: tuple[int, int]) -> tuple[int, int]:
    valid = (isinstance(value, (list, tuple)) and len(value) == 2
             and all(isinstance(hour, int) and not isinstance(hour, bool) and 0 <= hour <= HOURS_IN_DAY for hour in value))
    return (value[0], value[1]) if valid else default


def within_hours(hours: tuple[int, int], now: datetime) -> bool:
    start, end = hours
    if start <= end:
        return start <= now.hour < end
    return now.hour >= start or now.hour < end


def process_exists(pid: int) -> bool:
    return Path(f"/proc/{pid}").exists()


def dead_own_ai_holder(text: str, pid_alive=process_exists) -> bool:
    parts = text.split()
    if not parts or parts[0] != OWN_AI_OWNER:
        return False
    pids = [int(part[4:]) for part in parts if part.startswith("pid=") and part[4:].isdigit()]
    return bool(pids) and not pid_alive(pids[0])


@contextlib.contextmanager
def lock_guard(path: Path):
    with open(path.with_name(path.name + GUARD_SUFFIX), "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def read_dead_own_ai_holder(path: Path, pid_alive) -> str | None:
    try:
        seen = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return seen if dead_own_ai_holder(seen, pid_alive) else None


def clear_stale_own_ai_lock(path: Path, pid_alive=process_exists) -> bool:
    if read_dead_own_ai_holder(path, pid_alive) is None:
        return False
    with lock_guard(path):
        seen = read_dead_own_ai_holder(path, pid_alive)
        if seen is None:
            return False
        path.unlink()
    log.info("cleared the stale GPU lock %s: %s", path, seen.strip())
    return True


def lock_is_held(path: Path, pid_alive=process_exists) -> bool:
    try:
        os.stat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        return not clear_stale_own_ai_lock(path, pid_alive)
    except (OSError, UnicodeDecodeError):
        return True


@dataclass(frozen=True)
class GpuGate:
    lock_file: Path = Path(DEFAULT_LOCK_FILE)
    hours: tuple[int, int] = DEFAULT_GPU_HOURS

    @classmethod
    def from_settings(cls, settings: dict) -> "GpuGate":
        return cls(Path(str(settings.get("gpu_lock") or DEFAULT_LOCK_FILE)), hour_pair(settings.get("gpu_hours"), DEFAULT_GPU_HOURS))

    def refusal(self, now: datetime, explicit_timed: bool) -> str | None:
        if lock_is_held(self.lock_file):
            return "the GPU is reserved for other work right now"
        if not explicit_timed and not within_hours(self.hours, now):
            return f"the GPU is left asleep outside {self.hours[0]:02d}:00 to {self.hours[1]:02d}:00 unless you asked for this at a set time"
        return None


def quiet_now(settings: dict, now: datetime) -> bool:
    return within_hours(hour_pair(settings.get("quiet_hours"), DEFAULT_QUIET_HOURS), now)
