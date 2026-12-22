import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime

import calendar_feed
from digest_spec import SpecProblem

log = logging.getLogger("brain.check_ins")

CALLS_COUNT_SECONDS = 24 * 3600
IN_CALL_SECONDS = 5 * 60
MOST_APPS = 20
MEETING_LOOKAHEAD_DAYS = 1
APP_NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")
FIELDS = ("app", "calls", "in_call")
BODY_IS = ("send app (1 to 40 letters, digits, dots, - or _), calls (true when it can ring and hold a voice call) and, while the owner is "
           "in a call, in_call true")


@dataclass(frozen=True)
class Report:
    calls: bool
    in_call: bool
    at: float


class Apps:
    def __init__(self):
        self.reports: dict[str, Report] = {}
        self.talked_at = 0.0
        self.lock = threading.Lock()

    def report(self, app: str, calls: bool, in_call: bool, now: datetime) -> None:
        with self.lock:
            self.reports.pop(app, None)
            self.reports[app] = Report(calls, in_call, now.timestamp())
            for oldest in list(self.reports)[:-MOST_APPS]:
                del self.reports[oldest]

    def heard_on_a_call(self, now: datetime) -> None:
        self.talked_at = now.timestamp()

    def can_ring(self, now: datetime) -> bool:
        with self.lock:
            return any(report.calls and 0 <= now.timestamp() - report.at < CALLS_COUNT_SECONDS for report in self.reports.values())

    def is_in_a_call(self, now: datetime) -> bool:
        with self.lock:
            moments = [self.talked_at, *(report.at for report in self.reports.values() if report.in_call)]
        return any(0 <= now.timestamp() - moment < IN_CALL_SECONDS for moment in moments)


apps = Apps()


def reported(body, now: datetime) -> dict:
    if not isinstance(body, dict) or set(body) - set(FIELDS):
        raise SpecProblem(BODY_IS)
    app, calls, in_call = body.get("app"), body.get("calls"), body.get("in_call", False)
    if not isinstance(app, str) or not APP_NAME.fullmatch(app) or not isinstance(calls, bool) or not isinstance(in_call, bool):
        raise SpecProblem(BODY_IS)
    apps.report(app, calls, in_call, now)
    return {"calls": apps.can_ring(now)}


def is_going_on(event: dict, now: datetime) -> bool:
    return not event["all_day"] and datetime.fromisoformat(event["start"]) <= now.astimezone() < datetime.fromisoformat(event["end"])


def is_in_a_meeting(now: datetime) -> bool:
    try:
        return any(is_going_on(event, now) for event in calendar_feed.event_list(MEETING_LOOKAHEAD_DAYS)["events"])
    except (OSError, ValueError, KeyError) as error:
        log.warning("couldn't see whether a meeting is going on (%s)", type(error).__name__)
        return False


def is_busy(now: datetime) -> bool:
    return apps.is_in_a_call(now) or is_in_a_meeting(now)
