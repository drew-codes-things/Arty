import contextlib
import unittest
import unittest.mock
from datetime import datetime, timedelta

import isolated_state

isolated_state.isolate()

from job_fakes import SCRATCH, FakeTools, clean_database, services  # noqa: E402

import announcements  # noqa: E402
import calendar_feed  # noqa: E402
import check_in_apps  # noqa: E402
import check_in_run  # noqa: E402
import check_ins  # noqa: E402
import jobs  # noqa: E402
import notify  # noqa: E402
import quiet_hours  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402
import web_app_tools  # noqa: E402
from job_gate import GpuGate  # noqa: E402

MONDAY = datetime(2026, 11, 23, 20, 0)
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
WAIT = timedelta(minutes=30)
THEME = "my knee exercises"
WRITTEN = "How did your knee exercises go today?"
GPU_LOCK = SCRATCH / "check-in-gpu-lock"
QUIET_FILE = SCRATCH / "check-in-quiet-hours.json"
ALL_DAYS = list(quiet_hours.DAYS)


class CheckInCase(unittest.TestCase):
    def setUp(self):
        clean_database()
        with store.connect() as connection:
            for table in ("list_items", "deadlines"):
                connection.execute(f"DELETE FROM {table}")
        for path in (GPU_LOCK, QUIET_FILE):
            path.unlink(missing_ok=True)
        self.events, self.prompts, self.written = {"events": [], "problems": []}, [], WRITTEN
        self.enterContext(unittest.mock.patch.object(calendar_feed, "event_list", side_effect=lambda days: self.events))
        self.enterContext(unittest.mock.patch.object(web_app_tools, "is_set_up", return_value=False))
        self.enterContext(unittest.mock.patch.object(quiet_hours, "STATE_FILE", QUIET_FILE))
        self.enterContext(unittest.mock.patch.object(check_in_apps, "apps", check_in_apps.Apps()))
        self.enterContext(unittest.mock.patch.object(notify, "listeners", [announcements.record_announcement]))
        self.before = store.latest_announcement_id()

    def make(self, about="", own=(), way="message", when="daily 20:00", now=MONDAY - timedelta(hours=1), wait=30):
        return check_ins.create({"about": about, "own": list(own), "way": way, "when": when, "wait_minutes": wait}, {}, now)

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.written

    def tick(self, now=MONDAY, complete=None):
        given = services(FakeTools(), sent=notify.send, complete=complete or self.complete, gate=GpuGate(GPU_LOCK, (9, 17)))
        with unittest.mock.patch.object(scheduler, "job_services", return_value=given), \
                unittest.mock.patch.object(scheduler, "start_background", side_effect=lambda work, name, *rest: work(*rest)):
            for row in store.due_schedules(now.timestamp()):
                scheduler.run_schedule(row, now)
            check_in_run.sweep(now)

    def run_until(self, end, start=MONDAY, step=MINUTE):
        now = start
        while now <= end:
            self.tick(now)
            now += step

    def feed(self):
        return [item for item in store.list_announcements(0, 500) if item["id"] > self.before]

    def titles(self):
        return [item["title"] for item in self.feed()]

    def state(self, check_in_id):
        return jobs.find(check_in_id)[1]["state"]

    def waiting(self, check_in_id):
        return self.state(check_in_id).get("waiting")

    def next_run(self, check_in_id):
        return datetime.fromtimestamp(store.get_schedule(check_in_id)["next_run"])

    def quiet(self, start="19:00", end="23:00"):
        quiet_hours.replace({"enabled": True, "timezone": "Europe/London", "windows": [{"days": ALL_DAYS, "start": start, "end": end}]})

    def event(self, start, minutes=60, title="Dentist with Dr Quill", all_day=False):
        begins = start.astimezone()
        self.events["events"].append({"title": title, "start": begins.isoformat(), "end": (begins + timedelta(minutes=minutes)).isoformat(),
                                      "all_day": all_day, "uid": title})

    @contextlib.contextmanager
    def busy_gpu(self):
        GPU_LOCK.write_text("other-work")
        try:
            yield
        finally:
            GPU_LOCK.unlink()
