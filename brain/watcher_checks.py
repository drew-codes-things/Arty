import json
import logging
import shutil
import statistics
import time
import http.client
from dataclasses import dataclass
from pathlib import Path

import gpu_wait
import jobs
import later_queue
import models
import speed_log
import store
import watch_address
from watchers import plain

log = logging.getLogger("brain.watcher_checks")

DETAIL_CHARS = 200
SERVER_ERROR_FROM = 500
STATUS_CLASS = 100
REFUSED = "refused"
NO_ANSWER = "no answer"
CHECK_REFUSED = "couldn't check: that address isn't allowed"
CI_CONCLUSIONS = frozenset({"success", "failure", "timed_out", "startup_failure", "cancelled", "neutral", "skipped",
                            "action_required", "stale"})
GITHUB_API = "https://api.github.com"
GITHUB_HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "arty-watcher"}
CI_PROBLEM_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
SPEED_WINDOW_SECONDS = 30 * 60
SPEED_SAMPLES_USED = 5
FEWEST_SPEED_SAMPLES = 3
PERCENT = 100


@dataclass(frozen=True)
class Reading:
    ok: bool | None
    detail: str


def fetch(url: str, headers: dict | None = None) -> tuple[int | None, bytes, str]:
    try:
        status, body = watch_address.get(url, headers)
    except watch_address.Refused:
        return None, b"", REFUSED
    except (OSError, TimeoutError, http.client.HTTPException):
        return None, b"", NO_ANSWER
    return status, body, ""


def status_class(status: int) -> str:
    return f"{status // STATUS_CLASS}xx"


def read_model_server(entry: dict, config: dict) -> Reading:
    status, _, problem = fetch(entry["target"])
    if problem == REFUSED:
        return Reading(None, CHECK_REFUSED)
    if status is None:
        return Reading(False, NO_ANSWER)
    if status >= SERVER_ERROR_FROM:
        return Reading(False, f"it answered with a server error ({status_class(status)})")
    return Reading(True, f"answering ({status_class(status)})")


def ci_address(entry: dict) -> str:
    workflow = entry.get("workflow")
    path = f"actions/workflows/{workflow}/runs" if workflow else "actions/runs"
    return f"{GITHUB_API}/repos/{entry['target']}/{path}?per_page=1&status=completed"


def read_ci_run(entry: dict, config: dict) -> Reading:
    status, body, _ = fetch(ci_address(entry), GITHUB_HEADERS)
    if status is None:
        return Reading(None, "couldn't check: GitHub didn't answer")
    if status != 200:
        return Reading(None, f"couldn't check the runs (HTTP {status_class(status)})")
    try:
        runs = json.loads(body)["workflow_runs"]
        latest = runs[0] if runs else None
        conclusion = latest.get("conclusion") if latest is not None else None
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return Reading(None, "couldn't check: the answer about the runs made no sense")
    if latest is None:
        return Reading(True, "no finished runs yet")
    named = conclusion if conclusion in CI_CONCLUSIONS else "unknown"
    return Reading(named not in CI_PROBLEM_CONCLUSIONS, f"the latest finished run: {named.replace('_', ' ')}")


def read_scheduled_jobs(entry: dict, config: dict) -> Reading:
    failing = [f"{row['title']} ({jobs.status_of(row, job)})" for row, job in jobs.job_rows()
               if jobs.status_of(row, job).startswith(("failing", "paused ("))]
    if failing:
        return Reading(False, plain("; ".join(failing), DETAIL_CHARS * 2))
    return Reading(True, "every scheduled job is running")


def read_slow_speed(entry: dict, config: dict, now: float | None = None) -> Reading:
    speeds = speed_log.recent(time.time() if now is None else now, SPEED_WINDOW_SECONDS, SPEED_SAMPLES_USED)
    if len(speeds) < FEWEST_SPEED_SAMPLES:
        return Reading(True, "not enough recent replies to judge the speed")
    typical = statistics.median(speeds)
    return Reading(typical >= entry["threshold"], f"about {typical:.1f} tokens a second (limit {entry['threshold']:g})")


def read_gpu_memory(entry: dict, config: dict) -> Reading:
    try:
        used, budget = models.vram_in_use(), models.vram_budget(config)
    except (OSError, ValueError) as error:
        return Reading(False, f"couldn't read the graphics memory ({plain(error, DETAIL_CHARS)})")
    percent = used * PERCENT / budget
    return Reading(percent < entry["threshold"], f"graphics memory {percent:.0f} percent used (limit {entry['threshold']:g})")


def read_queue_backlog(entry: dict, config: dict) -> Reading:
    waiting = later_queue.waiting_count() + gpu_wait.ahead_now()
    return Reading(waiting < entry["threshold"], f"{waiting} waiting (limit {entry['threshold']:g})")


def read_disk_space(entry: dict, config: dict) -> Reading:
    try:
        usage = shutil.disk_usage(Path(store.DB_FILE).parent)
    except OSError as error:
        return Reading(False, f"couldn't read the disk ({plain(error, DETAIL_CHARS)})")
    percent = usage.used * PERCENT / usage.total
    return Reading(percent < entry["threshold"], f"disk {percent:.0f} percent full (limit {entry['threshold']:g})")


READERS = {"model_server": read_model_server, "ci_run": read_ci_run, "scheduled_jobs": read_scheduled_jobs,
           "slow_speed": read_slow_speed, "gpu_memory": read_gpu_memory, "queue_backlog": read_queue_backlog,
           "disk_space": read_disk_space}
