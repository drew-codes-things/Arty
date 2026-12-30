import io
import json
import unittest
import unittest.mock
import urllib.error
from datetime import datetime

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from skill_world import ASKED, SAVED, SkillWorld, note  # noqa: E402

import app_actions  # noqa: E402
import calendar_feed  # noqa: E402
import file_reading  # noqa: E402
import native_calls  # noqa: E402
import personal  # noqa: E402
import reading_tools  # noqa: E402
import reckon  # noqa: E402
import shopping  # noqa: E402
import skill_checks  # noqa: E402
import skill_store  # noqa: E402
import store  # noqa: E402
import weather  # noqa: E402
import web_pages  # noqa: E402
import working  # noqa: E402
from watched_calls import set_up_with_a_proven_model as setUpModule  # noqa: E402, F401

PAGE = "https://shop.example.org/lamp"
WORDS = "<html><head><title>Lamps</title></head><body><p>" + "A lamp costs 12 pounds and lasts for years. " * 20 + "</p></body></html>"
DOWN = urllib.error.URLError("no route to 10.0.0.9")
READ_A_PAGE = shopping.fetch_tool_text
RATE = {"rates": {"GBP": 7.5}, "date": "2026-12-21"}
FORECAST = {"current": {"temperature_2m": 8, "weather_code": 3, "wind_speed_10m": 9}, "daily": {}}
REFUSED = "Refused: {}'s own rules don't let it use https://10.0.0.9/a, only 2 addresses."
HUB_ERROR = "tool error 500: 12° at https://a.example.org/b"


class StandInFetcher:
    def __init__(self, html=WORDS, status=200, refused=""):
        self.html, self.status, self.refused = html, status, refused

    def fetch(self, url, budget=None):
        if self.refused:
            raise web_pages.PageRefused(self.refused)
        return web_pages.Page(url, url, self.status, self.html, datetime(2026, 12, 22, 9, 30).astimezone(), False)


def answered_with(data):
    return unittest.mock.patch.object(reckon.urllib.request, "urlopen", side_effect=lambda *_, **__: io.BytesIO(json.dumps(data).encode()))


def unreachable(module):
    return unittest.mock.patch.object(module.urllib.request, "urlopen", side_effect=DOWN)


class Evidence(SkillWorld):
    def assert_failed(self, tool, *results):
        for result in (*results, REFUSED.format(tool), HUB_ERROR):
            with self.subTest(tool=tool, result=result):
                self.assertIsNone(skill_checks.evidence(tool, result))

    def assert_worked(self, tool, *results):
        for result in results:
            with self.subTest(tool=tool, result=result):
                self.assertIsNotNone(skill_checks.evidence(tool, result))

    def test_date_maths(self):
        self.assert_failed("date_maths", reckon.date_maths("99 foo 2026"), reckon.date_maths("today", end="31 June 2026"),
                           reckon.date_maths("2026-12-22", add_days="12 or 13"))
        self.assert_worked("date_maths", reckon.date_maths("2026-12-22"), reckon.date_maths("today", end="2027-01-01", add_days=3))

    def test_clock_maths(self):
        self.assert_failed("clock_maths", reckon.clock_maths("25:99"), reckon.clock_maths("19:50", hours="2 or 3"))
        self.assert_worked("clock_maths", reckon.clock_maths("19:50", hours=2), reckon.clock_maths("00:10", minutes=-30))

    def test_date_facts(self):
        self.assert_failed("date_facts", reckon.date_facts("the 99th of foo 2026"))
        self.assert_worked("date_facts", reckon.date_facts("in 3 weeks"), reckon.date_facts("christmas"))

    def test_place_time(self):
        self.assert_failed("place_time", reckon.place_time("the time in Narnia 2026"))
        self.assert_worked("place_time", reckon.place_time("what time is it in Japan"))

    def test_convert_units(self):
        self.assert_failed("convert_units", reckon.convert_units("12 or 13", "km", "mi"), reckon.convert_units("x = 3", "km", "mi"),
                           reckon.convert_units(12, "km2", "m3"))
        self.assert_worked("convert_units", reckon.convert_units(12, "km", "miles"), reckon.convert_units(-4, "f", "c"),
                           reckon.convert_units(1e20, "m", "km"))

    def test_convert_currency_and_currency_facts(self):
        with answered_with({"rates": {}}):
            no_rate = reckon.convert_currency(10, "USD", "GBP")
        with unreachable(reckon):
            down = reckon.currency_facts("10 dollars in pounds")
        with answered_with(RATE):
            worked = reckon.currency_facts("10 dollars in pounds")
        for tool in ("convert_currency", "currency_facts"):
            self.assert_failed(tool, no_rate, down, reckon.convert_currency("10 or 12", "USD", "GBP"), reckon.convert_currency(10, "U5", "GBP"),
                               reckon.currency_facts("change 10 beans"))
            self.assert_worked(tool, worked)

    def test_calculate(self):
        self.assert_failed("calculate", reckon.calculate("12 / 0"), reckon.calculate("12 +"), reckon.calculate("1+" * 500))
        self.assert_worked("calculate", reckon.calculate("17.5% of 249.99"), reckon.calculate("3 - 12"))

    def test_work_out(self):
        self.assert_failed("work_out", working.NOTHING_TO_WORK_OUT, working.COULD_NOT_WORK_OUT, "It printed 12 lines and no answer")
        self.assert_worked("work_out", working.WORKED_OUT.format(printed="Answer: 12"))

    def test_read_web_page(self):
        refusal = native_calls.run_native("read_web_page", {"url": "file:///srv/a"}, self.config, False, None)[0]
        self.assertTrue(refusal.startswith("Refused:"), refusal)
        self.assert_failed("read_web_page", refusal, shopping.read_web_page(""),
                           shopping.read_web_page(PAGE, fetcher=StandInFetcher(refused="that address isn't on the public web")),
                           shopping.read_web_page(PAGE, fetcher=StandInFetcher("<p>It costs 12 pounds.</p>", status=404)),
                           shopping.PAGE_JAVASCRIPT_NOTE.format(link=PAGE), shopping.PAGE_BLOCKED_NOTE.format(link=PAGE, check="a check"))
        self.assert_worked("read_web_page", *(shopping.read_web_page(PAGE, fetcher=StandInFetcher(status=status)) for status in (200, 404)))

    def test_fetch(self):
        self.assert_failed("fetch__fetch", READ_A_PAGE({}), READ_A_PAGE({"url": PAGE}, StandInFetcher("<p>It costs 12 pounds.</p>", status=500)),
                           READ_A_PAGE({"url": PAGE, "start_index": 99999}, StandInFetcher()))
        self.assert_worked("fetch__fetch", *(READ_A_PAGE({"url": PAGE}, StandInFetcher(status=status)) for status in (200, 500)))

    def test_check_price(self):
        nothing = shopping.check_price("lamp for £20", "argos", fetcher=StandInFetcher(refused="it cost £3 to ask"),
                                       call_tool=lambda *_: "search is unavailable: £4")
        self.assertIn("No prices were found", nothing)
        offer = shopping.prices.Offer(title="Lamp", price=shopping.Decimal("12.00"), currency="GBP", availability="", seller="", url=PAGE,
                                      source="the page", read_at="2026-12-22T09:30:00")
        self.assert_failed("check_price", nothing, shopping.check_price())
        self.assert_worked("check_price", shopping.report(shopping.Check("lamp", offers=[offer], call_tool=lambda *_: ""), datetime(2026, 12, 22)))

    def test_weather(self):
        with unreachable(weather):
            down = weather.forecast()
        with unittest.mock.patch.object(weather, "get_json", return_value=FORECAST):
            worked = weather.forecast()
        self.assert_failed("weather", down, "Couldn't find a place called 12° north, so there's no forecast for it.",
                           "The forecast for 12° north isn't ready.")
        self.assert_worked("weather", worked)

    def test_files(self):
        gone = {"file_id": "0" * 24}
        self.assert_failed("read_attached_file", reading_tools.read_attached_file(gone), file_reading.marked("leaflet.odt has no text."),
                           file_reading.marked("leaflet.pdf has 2 pages, so there is no page 5."),
                           *(file_reading.marked(f"scan.pdf: pages 1 to 1 of 1\n\n--- page 1 ---\n{why}")
                             for why in (file_reading.NO_VISION, file_reading.SCANNED_SKIPPED.format(page=1))))
        self.assert_failed("spreadsheet", reading_tools.spreadsheet(gone), "That sheet has 12 rows, none of which matched what was asked.")
        self.assert_failed("read_image_text", "Couldn't read the text: it is gone and nothing else is known about it",
                           file_reading.marked("The vision model found no text in this picture."))
        self.assert_worked("read_attached_file", file_reading.marked("a.pdf: pages 1 to 1 of 1\n\n--- page 1 ---\nThe meeting is on Tuesday."),
                           file_reading.marked("a.odt: characters 0 to 26 of 26\n\nThe meeting is on Tuesday."),
                           file_reading.marked("Excel workbook with 1 sheet(s):\n1. Costs"))
        for tool in ("spreadsheet", "read_image_text"):
            self.assert_worked(tool, file_reading.marked("The meeting is on Tuesday at ten, in the small room."))

    def test_read_document(self):
        self.assert_failed("research__read_document", "could not download https://a.example.org/b.pdf: exit 22 from the download",
                           "Refused: Arty's signed-in browser profiles and ~/.ssh are off limits to tools.",
                           "no such file: /home/someone/projects/a-long-folder/leaflet.pdf",
                           "unsupported document type: application/x-something-binary, version 12",
                           "realpath: /home/someone/projects/leaflet.pdf: No such file or directory",
                           "The desktop VM isn't set up (WORKSPACE_HOST missing).",
                           "cannot reach the desktop machine (is the ai-desktop VM running?)",
                           "ssh: connect to host 192.0.2.4 port 22: Connection refused by the other machine",
                           "ssh: connect to host 192.0.2.4 port 22: Connection timed out after a while",
                           "Traceback (most recent call last):\n  File \"xlsx2csv.py\", line 1204, in <module>\nKeyError: 'sheet1'")
        self.assert_worked("research__read_document", "Gardens open at nine. Dogs are welcome on a lead, except in the walled garden.",
                           "Note: dogs cannot come into the walled garden, but they are welcome everywhere else.",
                           "Refused planning applications are kept for ten years in the county archive.",
                           "Traceback is a word programmers use for the list of calls behind an error.")

    def test_web_search(self):
        self.assert_failed("research__web_search", "search is unavailable: http://search.example.org/search timed out",
                           "No results for: https://a.example.org/b. Try: gardens")
        self.assert_worked("research__web_search", "1. Gardens\n   https://a.example.org/b\n   Open at nine.",
                           "Quick answer: nine\n\n1. Gardens\n   https://a.example.org/b\n   Open at nine.")

    def test_servers(self):
        self.assert_failed("homelab__proxmox_status", "Proxmox said 500: the cluster has 2 nodes and neither answered",
                           "Proxmox access isn't set up (PVE_URL / PVE_TOKEN missing).")
        self.assert_worked("homelab__proxmox_status", "Host one (192.0.2.4): online, CPU 4% of 8 cores, RAM 9 GB/32 GB, up 90h\nCT 101 web: stopped")
        self.assert_failed("homelab__service_status", "Uptime Kuma has no monitors, so there is nothing to show here at all.",
                           "Uptime Kuma isn't connected yet (it needs an address), so here is the Proxmox server status instead:\nHost one: online",
                           "could not reach Uptime Kuma: timed out after 20 seconds")
        self.assert_worked("homelab__service_status", "Blog: DOWN\nShop: up, 40 ms")

    def test_calendars(self):
        with unittest.mock.patch.object(calendar_feed, "google_events",
                                        return_value={"events": [], "problems": ["the feed at https://a.example.org is down"]}):
            nothing = calendar_feed.events(1)
        self.assert_failed("calendar_events", nothing, "The calendar feed answered with error 500, so its events are not here.")
        self.assert_worked("calendar_events", "Calendar for today. #numbers are Arty's own events:\n#1 Tue 22 Dec 10:00-10:30: Dentist")
        self.assert_failed("calendar_app_events", "Nothing in the Starfire Calendar app for the next 7 days.",
                           "The Starfire Calendar app isn't connected to Arty, so its events can't be shown.")
        self.assert_worked("calendar_app_events", f"{app_actions.CALENDAR_IS_DATA}\n#1 Tue 22 Dec 10:00: Dentist")

    def test_lists_and_deadlines(self):
        self.assert_failed("list_show", personal.list_show("shopping"), personal.list_show(),
                           "The shopping list is somewhere else for now, so ask again.")
        self.assert_failed("deadlines_show", personal.deadlines_show(), "The deadlines are being moved, so they can't be shown today.")
        personal.list_add("shopping", "milk")
        personal.deadline_add("essay", "2030-01-02 10:00")
        self.assert_worked("list_show", personal.list_show("shopping"), personal.list_show())
        self.assert_worked("deadlines_show", personal.deadlines_show())

    def test_changes(self):
        for tool, result in (("note_save", "Say what to note."), ("deadline_add", "Couldn't add it: 99 foo isn't a date"),
                             ("card_add", "A card needs a topic, a question and an answer."), ("schedule_task", "Say when, e.g. 9pm on 22 December."),
                             ("list_add", "Say what to add."), ("calendar_add", "Give the event a title."),
                             ("calendar_app_add", "Couldn't do that. The calendar isn't connected."),
                             ("tasks_add", "Couldn't do that. Say what the task is."), ("read_later_add", "Couldn't do that. That isn't a link."),
                             ("keep_add", "Couldn't do that. Say what to note."), ("make_document", "I can't make a 'xyz' file. I can make: pdf."),
                             ("convert_file", "Couldn't convert it: /arty-files/abc/a.pdf is gone.")):
            self.assert_failed(tool, result)

    def test_only_a_document_has_no_wording_of_its_own(self):
        self.assertEqual({tool for tool, step in skill_checks.STEPS.items() if step.finds is None}, {"research__read_document"})

    def test_a_result_that_says_it_was_blocked_is_no_proof_even_with_a_link(self):
        self.assertIsNone(skill_checks.evidence("research__web_search", "Blocked: sign in at https://a.example.org/b first"))


class Inputs(unittest.TestCase):
    def test_an_input_the_tool_no_longer_takes_is_a_problem(self):
        step = {"tool": "note_save", "inputs": {"text": "request"}, "fixed": {}, "again": False}
        takes = {"properties": {"text": {}}, "required": ["text"]}
        self.assertEqual(skill_checks.problem([step], {"note_save": takes}), "")
        for changed in ({**step, "inputs": {"text": "request", "colour": "request"}}, {**step, "fixed": {"loud": True}}):
            with self.subTest(changed=changed):
                self.assertIn("has changed", skill_checks.problem([changed], {"note_save": takes}))


class NotOffered(SkillWorld):
    def test_a_failed_sum_and_a_note_are_not_offered(self):
        for tool, said, result in (("date_maths", "work out the date of the exam and save a note", reckon.date_maths("99 foo 2026")),
                                   ("clock_maths", "work out the train time and save a note", reckon.clock_maths("25:99")),
                                   ("read_web_page", "read the news page and save a note", REFUSED.format("read_web_page"))):
            with self.subTest(tool=tool):
                self.native_results[tool] = result
                self.assertNotIn("Shall I keep", self.finished_job(said, (tool, {}), note(), SAVED))
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM skill_offers").fetchone()[0], 0)
        self.assertEqual(skill_store.listed(), [])
        self.assertIn("Shall I keep", self.finished_job(ASKED))


if __name__ == "__main__":
    unittest.main()
