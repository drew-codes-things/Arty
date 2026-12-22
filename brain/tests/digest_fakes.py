import contextlib
import unittest
import unittest.mock
from datetime import datetime, timedelta

import isolated_state

isolated_state.isolate()

from job_fakes import SCRATCH, FakeTools, Sent, clean_database, services  # noqa: E402

import calendar_feed  # noqa: E402
import digests  # noqa: E402
import digest_issue  # noqa: E402
import jobs  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402
import web_app_tools  # noqa: E402
from job_gate import GpuGate  # noqa: E402

SEARCH, FETCH, MAIL = "research__web_search", "fetch__fetch", "workspace__gmail_search"
SUNDAY = datetime(2026, 11, 22, 9, 0)
SATURDAY = SUNDAY - timedelta(days=1)
PADDING = "The rest of this page is ordinary text about many other matters of the day. " * 8
CARS, RUGBY = "electric cars", "Welsh rugby"
CARS_URL, SECOND_URL, RUGBY_URL = "https://cars.example.org/battery", "https://motor.example.net/charging", "https://rugby.example.com/final"
CARS_FACT = "Northwind Motors will open a battery factory in Swansea with 450 jobs."
SECOND_FACT = "Britain passed 90,000 public charging points in November."
RUGBY_FACT = "Cardiff beat Llanelli 24 to 17 in the regional final."
GPU_LOCK = SCRATCH / "digest-gpu-lock"


class FakeWeb:
    def __init__(self):
        self.results = {CARS: [(CARS_URL, "2026-11-20"), (SECOND_URL, "2026-11-19")], RUGBY: [(RUGBY_URL, "2026-11-21")]}
        self.pages = {CARS_URL: CARS_FACT, SECOND_URL: SECOND_FACT, RUGBY_URL: RUGBY_FACT}
        self.points = {CARS_FACT: f"- {CARS_FACT}", SECOND_FACT: f"- {SECOND_FACT}", RUGBY_FACT: f"- {RUGBY_FACT}"}
        self.tools = FakeTools(**{SEARCH: self.search, FETCH: self.fetch, MAIL: "No messages found"})
        self.prompts = []

    def search(self, arguments):
        found = self.results.get(arguments["query"], [])
        if isinstance(found, str):
            return found
        if not found:
            return f"No results for: {arguments['query']}"
        return "\n".join(f"{number}. A page{f' ({dated})' if dated else ''}\n   {url}\n   snippet"
                         for number, (url, dated) in enumerate(found, 1))

    def fetch(self, arguments):
        page = self.pages.get(arguments["url"])
        return f"Contents of {arguments['url']}:\n{page}\n\n{PADDING}" if page else f"Couldn't read {arguments['url']}: it didn't answer."

    def complete(self, prompt):
        self.prompts.append(prompt)
        return next((points for fact, points in self.points.items() if fact in prompt), "NOTHING")

    def add(self, topic, url, fact, dated="2026-11-28", points=None):
        self.results[topic] = [*self.results.get(topic, []), (url, dated)]
        self.pages[url] = fact
        self.points[fact] = points or f"- {fact}"

    def called(self, tool):
        return [arguments for name, arguments in self.tools.calls if name == tool]


class DigestCase(unittest.TestCase):
    def setUp(self):
        clean_database()
        with store.connect() as connection:
            for table in ("digest_issues", "notes", "list_items", "deadlines"):
                connection.execute(f"DELETE FROM {table}")
        GPU_LOCK.unlink(missing_ok=True)
        self.web, self.sent = FakeWeb(), Sent()
        self.events = {"events": [], "problems": []}
        self.enterContext(unittest.mock.patch.object(calendar_feed, "event_list", side_effect=lambda days: self.events))
        self.enterContext(unittest.mock.patch.object(web_app_tools, "is_set_up", return_value=False))
        self.enterContext(unittest.mock.patch.object(digest_issue, "PAUSE_SECONDS", 0.01))

    def make(self, topics=(CARS, RUGBY), own=(), length="short", when="sundays 09:00", now=SATURDAY):
        return digests.create(list(topics), list(own), length, when, {}, now=now)

    def services(self, complete=None):
        return services(self.web.tools, sent=self.sent, complete=complete or self.web.complete, gate=GpuGate(GPU_LOCK, (9, 17)))

    def tick(self, now=SUNDAY, complete=None):
        given = self.services(complete)
        with unittest.mock.patch.object(scheduler, "job_services", return_value=given), \
                unittest.mock.patch.object(scheduler, "start_background", side_effect=lambda work, name, *rest: work(*rest)):
            for row in store.due_schedules(now.timestamp()):
                scheduler.run_schedule(row, now)

    def next_run(self, digest_id):
        return datetime.fromtimestamp(store.get_schedule(digest_id)["next_run"])

    def state(self, digest_id):
        return jobs.job_of(store.get_schedule(digest_id))["state"]

    def only_message(self):
        self.assertEqual(len(self.sent.items), 1, self.sent.titles())
        return self.sent.items[0]["message"]

    @contextlib.contextmanager
    def busy_gpu(self):
        GPU_LOCK.write_text("other-work")
        try:
            yield
        finally:
            GPU_LOCK.unlink()
