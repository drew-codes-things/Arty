import contextvars
import io
import random
import re
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_review_brain  # noqa: E402,F401
import agent_loop  # noqa: E402
import app_actions  # noqa: E402
import brain  # noqa: E402
import code_sandbox  # noqa: E402
import connections  # noqa: E402
import content_screen  # noqa: E402
import docs_reading  # noqa: E402
import held_actions  # noqa: E402
import main_calls  # noqa: E402
import media_tools  # noqa: E402
import models  # noqa: E402
import native_calls  # noqa: E402
import native_tools  # noqa: E402
import outbound_watch  # noqa: E402
import reply_steps  # noqa: E402
import shopping  # noqa: E402
import step_words  # noqa: E402
import tool_outcome  # noqa: E402
import tool_sandbox  # noqa: E402
import turn_limits  # noqa: E402
import web_pages  # noqa: E402
from reply_steps import DONE, FAILED, RUNNING, WAITING  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

SEARCH, FETCH, CALENDAR = "research__web_search", "fetch__fetch", "calendar_events"
RESULTS = ("1. The tallest lighthouse\n   https://www.lighthouses.example/tallest\n   In Jeddah.\n\n"
           "2. All lighthouses\n   https://sea.example/list\n   A list.\n")
SECRET = "sk-madeupmadeupmadeup0123456789"


SECRET_ADDRESSES = (
    "https://hooks.slack.example/services/T01ABCDEF/B02ABCDEF/abcDEF123ghiJKL456mnoPQR",
    "https://hooks.chat.example/services/madeupwords",
    "https://chat.example/api/webhooks/123456789012345678/aB3-x_9ZqLmNoPqRsTuVwXyZ0123456789abcdefghijk",
    "https://calendar.example/ical/robin%40mail.example/private-0123456789abcdef0123456789abcdef/basic.ics",
    "https://calendar.example/shared/family.ics",
    "https://calendar.example/view/550e8400-e29b-41d4-a716-446655440000/month",
    "https://api.bots.example/bot123456789" ":" "AAF-made_up-Token0123456789abcdefgh/getMe",
    "https://a.example/reset/madeupwords",
    "https://a.example/s/x7Kq2mZp9w",
    "https://a.example/password-reset/x",
    "https://a.example/reset_password/x",
    "https://a.example/access_token/x",
    "https://a.example/accessToken/x",
    "https://a.example/login/magic/x",
    "https://a.example/magic-link/x",
    "https://a.example/invite/lamp",
    "https://a.example/%69nvite/lamp",
    "https://a.example/x%252Freset%252Flamp",
    "https://a.example/s/x7Kq2m",
    "https://a.example/s/x7Kq-2mZp",
    "https://a.example/s/\u0436\u04167\u041a\u04292\u043c",
    "https://a.example/s/%D0%B6%D0%967%D0%9A%D0%A92%D0%BC",
    "https://a.example/s/\u67717\u4eac2\u59279",
    "https://a.example/passwd/x",
    "https://a.example/sso/magic/x",
    "https://a.example/sign-in/magic/x",
    "https://a.example/signin/magic/x",
    "https://a.example/s/x\u0667Kq\u0662m",
    "https://a.example/users/robin@mail.example",
    "https://a.example/users/robin%40mail.example/x",
    "https://a.example/\uff52\uff45\uff53\uff45\uff54/x")
EVERYDAY_ADDRESSES = (
    "https://a.example/wiki/Lighthouse_of_Alexandria", "https://a.example/wiki/K%C3%B6ln", "https://a.example/dp/B08N5WRWNW",
    "https://a.example/articles/s41586-020-2649-2", "https://a.example/news/world-europe-12345678",
    "https://a.example/blob/v3.12.1/Lib/json/__init__.py", "https://a.example/JavaScript/Global_Objects/JSON",
    "https://a.example/2024/05/01/iPhone15.html", "https://a.example/~robin/IMG_20240501.jpg", "https://a.example/webhooks/start",
    "https://a.example/s/x7Kq2", "https://a.example/s/x7Kq-2mZ", "https://a.example/password-managers/best", "https://a.example/invite",
    "https://a.example/magic/cards", "https://a.example/\u041c\u043e\u0441\u043a\u0432\u0430/\u041c\u0430\u044f\u043a_1890",
    "https://a.example/2024\u5e7405\u670801\u65e5/iPhone15\u306e\u4f7f\u3044\u65b9", "https://a.example/\u0645\u0646\u0627\u0631\u0629",
    "https://a.example/K\u00f6nigsstra\u00dfe")


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class WithATimeline(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def timeline(self, **options):
        return reply_steps.Timeline(clock=self.clock, **options)

    def run_tool(self, name, result="Done.", seconds=1.0, fails=False, **arguments):
        with reply_steps.tool(name, arguments) as ran:
            self.clock.now += seconds
            if fails:
                reply_steps.failed(result)
            ran.came_back(result)

    def after(self, work, **options):
        timeline = self.timeline(**options)
        with reply_steps.recording(timeline):
            work()
        return timeline.view()


class ATimeline(WithATimeline):
    def test_a_search_tells_the_words_the_number_and_the_pages(self):
        view = self.after(lambda: self.run_tool(SEARCH, RESULTS, 1.2, query="tallest lighthouse"))
        self.assertEqual(view, {"ms": 1200, "steps": [{
            "id": 1, "kind": "search", "label": "Searched the web", "detail": "tallest lighthouse", "state": DONE, "start_ms": 0,
            "ms": 1200, "results": 2, "pages": [
                {"site": "lighthouses.example", "title": "The tallest lighthouse", "url": "https://www.lighthouses.example/tallest"},
                {"site": "sea.example", "title": "All lighthouses", "url": "https://sea.example/list"}]}]})

    def test_a_running_step_has_no_duration_yet(self):
        timeline = self.timeline()
        with reply_steps.recording(timeline), reply_steps.tool(SEARCH, {"query": "tides"}):
            self.clock.now += 3
            shown = timeline.view()
        self.assertEqual((shown["steps"][0]["state"], shown["steps"][0]["ms"], shown["steps"][0]["label"]),
                         (RUNNING, None, "Searching the web"))
        self.assertEqual(shown["ms"], 3000)

    def test_pages_read_in_a_row_become_one_line(self):
        def read_four():
            for number in range(4):
                self.run_tool(FETCH, "Some text", url=f"https://site{number}.example/page")
        step, = self.after(read_four)["steps"]
        self.assertEqual((step["label"], step["count"], step["ms"], len(step["pages"])), ("Read 4 pages", 4, 4000, 4))
        self.assertEqual(step["detail"], "site0.example, site1.example, site2.example, site3.example")

    def test_different_searches_stay_apart_and_the_same_one_is_joined(self):
        def search_three_times():
            for words in ("tides", "tides", "moon"):
                self.run_tool(SEARCH, RESULTS, query=words)
        self.assertEqual([step["detail"] for step in self.after(search_three_times)["steps"]], ["tides", "moon"])

    def test_a_failed_step_says_so_and_is_never_joined(self):
        def read_with_a_failure():
            self.run_tool(FETCH, "Some text", url="https://a.example")
            self.run_tool(FETCH, "Couldn't read https://b.example: the site answered with error 500.", url="https://b.example", fails=True)
            self.run_tool(FETCH, "Some text", url="https://c.example")
        steps = self.after(read_with_a_failure)["steps"]
        self.assertEqual([step["state"] for step in steps], [DONE, FAILED, DONE])
        self.assertEqual(steps[1]["label"], "Reading a page didn't work")

    def test_words_that_a_tool_only_passes_on_are_no_failure(self):
        for name in ("research__read_document", "read_attached_file", FETCH, "email_read", "workspace__run_command"):
            with self.subTest(name=name):
                step, = self.after(lambda: self.run_tool(name, "Error handling notes\nCan't lose data."))["steps"]
                self.assertEqual(step["state"], DONE)
        step, = self.after(lambda: self.run_tool(SEARCH, "Error handling\n" + RESULTS, query="x"))["steps"]
        self.assertEqual((step["state"], step["results"]), (DONE, 2))

    def test_a_tool_that_speaks_for_itself_still_says_it_failed(self):
        for name, told in (("calendar_add", "Couldn't add it: no date."), (SEARCH, "search is unavailable: timed out")):
            with self.subTest(name=name):
                self.assertEqual(self.after(lambda: self.run_tool(name, told))["steps"][0]["state"], FAILED)

    def test_a_page_with_an_error_status_and_no_real_text_is_a_failed_step(self):
        def read_web_page():
            with reply_steps.tool("read_web_page", {"url": "https://a.example/x"}) as ran:
                ran.came_back(shopping.read_web_page("https://a.example/x"))
        for name, read in (("read_web_page", read_web_page), (FETCH, lambda: shopping.fetch_tool_text({"url": "https://a.example/x"}))):
            for status, times, state in ((404, 1, FAILED), (404, 60, DONE), (200, 1, DONE), (200, 60, DONE)):
                text = "<p>Error handling notes</p>" * times
                page = web_pages.Page("https://a.example/x", "https://a.example/x", status, text, datetime.now(), False)
                with self.subTest(name=name, status=status, times=times), unittest.mock.patch.object(web_pages.Fetcher, "fetch", return_value=page):
                    self.assertEqual(self.after(read)["steps"][0]["state"], state)

    def test_a_file_that_cannot_be_read_and_a_refused_tool_are_failed_steps(self):
        def refused():
            raise tool_sandbox.ToolRefused("not that folder")
        with unittest.mock.patch.object(native_calls, "native_tool_result", side_effect=lambda *_: refused()):
            step, = self.after(lambda: native_calls.run_native("read_attached_file", {}, {}, False, None))["steps"]
        self.assertEqual(step["state"], FAILED)
        step, = self.after(lambda: native_calls.run_native("read_attached_file", {"file_id": "gone"}, {}, False, None))["steps"]
        self.assertEqual(step["state"], FAILED)

    def test_a_failure_inside_a_step_belongs_to_the_inner_one(self):
        def work():
            with reply_steps.tool("check_price", {}):
                self.run_tool(FETCH, "Couldn't read it", url="https://a.example", fails=True)
        self.assertEqual(self.after(work)["steps"][0]["state"], DONE)

    def test_a_step_that_raises_is_failed_and_the_error_goes_on(self):
        timeline = self.timeline()
        with self.assertRaises(ValueError), reply_steps.recording(timeline), reply_steps.tool("weather", {}):
            raise ValueError("no weather")
        self.assertEqual(timeline.view()["steps"][0]["state"], FAILED)

    def test_at_most_sixty_steps_are_shown(self):
        def do_a_lot():
            for number in range(100):
                self.run_tool(SEARCH if number % 2 else FETCH, RESULTS, query=str(number), url=f"https://s{number}.example")
        steps = self.after(do_a_lot)["steps"]
        self.assertEqual(len(steps), reply_steps.MAX_STEPS)
        self.assertEqual((steps[-1]["label"], steps[-1]["count"]), ("41 more steps", 41))

    def test_a_step_that_moves_into_the_last_line_loses_the_words_already_sent(self):
        timeline, sent = self.timeline(), []
        with reply_steps.recording(timeline, sent.append):
            for number in range(reply_steps.MAX_STEPS - 3):
                self.run_tool(SEARCH, RESULTS, query=str(number))
            pages = [timeline.begin(step_words.READS_PAGE, f"site{number}.example") for number in range(2)]
            timeline.begin(step_words.SEARCHES, "tides")
            last = timeline.begin(step_words.SEARCHES, "moon")
            timeline.finish(pages[0], FAILED)
            emptied = {step["id"]: step for step in sent}[last.id]
            self.assertEqual((emptied["state"], set(emptied)), (RUNNING, set(reply_steps.KIND_AND_TIME)))
            self.clock.now += 1
            timeline.finish(last, result=RESULTS)
        shown = timeline.view()["steps"]
        last_sent = {step["id"]: step for step in sent}
        self.assertEqual((len(shown), shown[-1]["label"]), (reply_steps.MAX_STEPS, "2 more steps"))
        self.assertEqual([last_sent.pop(step["id"]) for step in shown], shown)
        self.assertEqual(last_sent, {last.id: {"id": last.id, "kind": "search", "state": DONE, "start_ms": 57000, "ms": 1000}})

    def test_what_still_runs_at_the_end_is_closed_and_nothing_comes_after(self):
        timeline = self.timeline()
        with reply_steps.recording(timeline):
            timeline.begin(step_words.THINKS)
            timeline.begin(step_words.SEARCHES)
        self.assertEqual([step["state"] for step in timeline.view()["steps"]], [DONE, FAILED])
        self.clock.now += 50
        self.assertIsNone(timeline.begin(step_words.THINKS))
        self.assertEqual(timeline.view()["ms"], 0)

    def test_a_timeline_keeps_only_so_many_steps(self):
        timeline = self.timeline()
        made = [timeline.begin(step_words.SEARCHES, str(number)) for number in range(reply_steps.MAX_KEPT + 1)]
        self.assertIsNotNone(made[-2])
        self.assertIsNone(made[-1])
        self.assertEqual(len(timeline.steps), reply_steps.MAX_KEPT)

    def test_nothing_changes_a_step_after_the_end(self):
        timeline = self.timeline()
        search, thought = timeline.begin(step_words.SEARCHES), timeline.begin(step_words.THINKS)
        timeline.close()
        at_the_end = timeline.view()
        self.clock.now += 5
        timeline.finish(search, DONE, result=RESULTS)
        timeline.finish(thought, FAILED)
        timeline.rename(thought, step_words.WRITES)
        self.assertEqual(timeline.view(), at_the_end)

    def test_the_end_of_the_reply_is_told_live_and_then_nothing_more(self):
        timeline, sent = self.timeline(), []
        with reply_steps.recording(timeline, sent.append):
            timeline.begin(step_words.SEARCHES, "tides")
        self.assertEqual([step["state"] for step in sent], [RUNNING, FAILED])
        timeline.empty_all()
        self.assertEqual(len(sent), 2)

    def test_a_thread_started_inside_a_tool_adds_no_step(self):
        def nested():
            with reply_steps.tool("read_web_page", {"url": "https://a.example"}):
                work = reply_steps.carrying(lambda: self.run_tool(SEARCH, RESULTS, query="tides"))
                worker = threading.Thread(target=lambda: contextvars.Context().run(work))
                worker.start()
                worker.join()
        self.assertEqual(len(self.after(nested)["steps"]), 1)

    def test_a_tool_inside_a_tool_is_one_step(self):
        def nested():
            with reply_steps.tool("read_web_page", {"url": "https://a.example"}):
                self.run_tool(SEARCH, RESULTS, query="tides")
        self.assertEqual(len(self.after(nested)["steps"]), 1)

    def test_nothing_is_kept_when_nobody_asked(self):
        self.run_tool(SEARCH, RESULTS, query="tides")
        self.assertIsNone(reply_steps.current())

    def test_a_thread_that_carries_the_turn_adds_its_steps(self):
        def in_a_thread(carry):
            work = carry(lambda: self.run_tool(SEARCH, RESULTS, query="tides"))
            worker = threading.Thread(target=lambda: contextvars.Context().run(work))
            worker.start()
            worker.join()
        self.assertEqual(len(self.after(lambda: in_a_thread(outbound_watch.keeping_the_tool))["steps"]), 1)

    def test_a_page_read_in_a_branch_adds_its_step(self):
        def fetch(url):
            self.run_tool(FETCH, "text", url=url)
            return "text"
        steps = self.after(lambda: docs_reading.fetched_in_time("https://a.example/x", fetch))["steps"]
        self.assertEqual([step["detail"] for step in steps], ["a.example"])
    def test_a_page_of_the_docs_that_is_fetched_in_a_thread_is_a_step(self):
        def fetch(url):
            self.run_tool(FETCH, "Some text", url=url)
            return "Some text"
        step, = self.after(lambda: docs_reading.fetched_in_time("https://a.example/docs", fetch))["steps"]
        self.assertEqual((step["kind"], step["state"]), ("read", DONE))

    def test_a_tool_of_the_hub_that_the_sandbox_refuses_did_not_work(self):
        hub = connections.ToolHub()
        hub.routes = {"homelab__proxmox_status": "http://127.0.0.1:9/homelab/proxmox_status"}
        for refusal, state in ((tool_sandbox.ToolRefused("That address is not on its list."), FAILED), (None, DONE)):
            with self.subTest(state=state), unittest.mock.patch.object(connections, "http_json", side_effect=refusal, return_value="Host pve: online"), \
                    unittest.mock.patch.object(tool_sandbox, "policy_for", return_value=None):
                step, = self.after(lambda: hub.call("homelab__proxmox_status", {}))["steps"]
                self.assertEqual(step["state"], state)

    def test_an_allow_card_waits_and_shows_no_detail(self):
        step, = self.after(lambda: reply_steps.waits_for_an_ok("email_send"))["steps"]
        self.assertEqual((step["kind"], step["state"], step["label"]), ("mail", WAITING, "Waiting for your OK"))
        self.assertNotIn("detail", step)


class WhatStaysOut(WithATimeline):
    def test_a_group_sees_no_own_data_and_no_details(self):
        def work():
            self.run_tool(CALENDAR)
            self.run_tool("workspace__gmail_search", query="biopsy")
            self.run_tool("some_new_tool")
            self.run_tool(SEARCH, RESULTS, query="biopsy")
            reply_steps.waits_for_an_ok("email_send")
        steps = self.after(work, hides_own=True)["steps"]
        self.assertEqual([step["kind"] for step in steps], ["search"])
        self.assertFalse({"detail", "pages"} & set(steps[0]))

    def test_words_passed_on_by_the_owner_are_not_repeated(self):
        step, = self.after(lambda: self.run_tool(SEARCH, RESULTS, query="biopsy"), hides_words=True)["steps"]
        self.assertFalse({"detail", "pages"} & set(step))

    def test_a_secret_never_becomes_a_detail(self):
        def work():
            self.run_tool(SEARCH, f"1. Key {SECRET}\n   https://a.example/?token={SECRET}\n", query=f"what is {SECRET}")
            self.run_tool(FETCH, "text", url=f"https://user:{SECRET}@b.example/x")
        view = self.after(work)
        self.assertNotIn("sk-proj", str(view))
        self.assertNotIn("detail", view["steps"][0])

    def test_a_file_shows_its_name_and_never_its_folder_or_text(self):
        step, = self.after(lambda: self.run_tool("workspace__write_file", path="/home/robin/private/plan.md",
                                                 content="the whole text"))["steps"]
        self.assertEqual(step["detail"], "plan.md")
        self.assertNotIn("whole text", str(step))

    def test_titles_and_names_carry_no_markup_or_line_breaks(self):
        shown = step_words.plain("<b>Best</b>\n&lt;script&gt;alert(1)&lt;/script&gt; [x](javascript:1)\u202e `code` **bold**\x07")
        self.assertNotRegex(shown, r"[<>\[\]`*\n\x07\u202e]")
        self.assertTrue(shown.startswith("Best"))
        self.assertLessEqual(len(step_words.plain("word " * 100)), step_words.DETAIL_CHARS)

    def test_only_web_addresses_become_links(self):
        for address in ("javascript:alert(1)", "file:///etc/passwd", "ftp://a.example", "https://", "http://[bad", None, 5):
            with self.subTest(address=address):
                self.assertIsNone(step_words.page(address))

    def test_a_link_keeps_only_its_scheme_host_and_path(self):
        for address, link in (("https://a.example/x/y?next=1&q=2#part", "https://a.example/x/y"), ("http://a.example:8080/", "http://a.example:8080/"),
                              ("https://a.example?q=1", "https://a.example"), (f"https://a.example/x?next=%3D{SECRET}", "https://a.example/x")):
            with self.subTest(address=address):
                self.assertEqual(step_words.page(address)["url"], link)

    def test_a_secret_in_a_path_or_a_title_takes_it_away_however_it_is_written(self):
        hidden = SECRET.replace("-", "%2D")
        for path in (SECRET, f"%3D{SECRET}", hidden, hidden.replace("%", "%25")):
            with self.subTest(path=path):
                self.assertEqual(step_words.page(f"https://a.example/{path}/x", f"Key {path}"), {"site": "a.example"})
        self.assertEqual(step_words.plain(SECRET.replace("-", "&#45;")), "")
        self.assertEqual(step_words.plain("100% sure %zz"), "100% sure %zz")

    def test_a_path_that_opens_something_private_is_never_shown(self):
        for address in SECRET_ADDRESSES:
            with self.subTest(address=address):
                host = address.split("/")[2]
                self.assertEqual(step_words.page(address, "Found it"), {"site": host, "title": "Found it"})
                bare = address.removeprefix("https://")
                self.assertEqual(step_words.page("https://b.example/x", f"See {address} now"),
                                 {"site": "b.example", "title": f"See {host} now", "url": "https://b.example/x"})
                self.assertEqual(step_words.detail_of(step_words.SEARCHES, {"query": f"open {bare}"}), f"open {host}")
        self.assertEqual(step_words.plain("open http://192.0.2.4/s/x7Kq2mZp9w now"), "open 192.0.2.4 now")
        self.assertEqual(step_words.plain(f"open https://a.example/{'word-' * 200} now"), "open now")

    def test_markup_between_words_keeps_them_apart(self):
        self.assertEqual(step_words.plain("Rust<br>async"), "Rust async")
        self.assertEqual(step_words.plain("Tom &amp; Jerry"), "Tom & Jerry")

    def test_a_secret_split_by_markup_or_in_a_host_is_never_shown(self):
        for asked in ("api_key: Xy7k*Kq9zLm2p", "token=ghp_madeup|Token0123456789abcdefghijABCDEF",
                      "open https://AKIA" "IOSFODNN7EXAMPLE.example.com/x now", "https://a.example/x?token=Xy7k*Kq9zLm2p",
                      "https://robin:Xy7k*Kq9z@a.example/x", "api_key: Xy7k<b>Kq9zLm2p</b>",
                      "api\u200b_key: Xy7k*Kq9zLm2p", "api_key: Xy7k\u200b*Kq9zLm2p",
                      'https://a.example/x?token=Xy7k<span class="hl">Kq9zLm2p</span>',
                      'https://robin:Xy7k<span class="hl">Kq9z</span>@a.example/x', "See<br>https://a.example/reset/Xy7kKq9zLm2p",
                      "token=Xy7k&nbsp;Kq9zLm2p", "token=Xy7k&#10;Kq9zLm2p",
                      "https%3A%2F%2Fa.example%2Freset%2FXy7k<b>Kq9zLm2p</b>", "a.example\uff0freset\uff0fXy7k*Kq9zLm2p",
                      "robin:Xy7k*Kq9zLm2p\uff20a.example", "see a.example/x?token=Xy7k|Kq9zLm2p", "mail robin:Xy7k*Kq9z@a.example",
                      "a.example\uff052Freset\uff052FXy7k*Kq9zLm2p", "https\uff053A\uff052F\uff052Fa.example\uff052FXy7k<b>Kq9zLm2p</b>",
                      "a.example\uff06#47;reset\uff06#47;Xy7k*Kq9zLm2p"):
            with self.subTest(asked=asked):
                for shown in (step_words.plain(asked), step_words.detail_of(step_words.SEARCHES, {"query": asked})):
                    for part in ("kq9z", "akiaiosfodnn7example", "token0123456789"):
                        self.assertNotIn(part, shown.lower())
        self.assertEqual(step_words.site_of("https://AKIA" "IOSFODNN7EXAMPLE.example.com/x"), "")

    def test_a_name_and_password_before_a_host_are_never_shown(self):
        for login in ("robin:pw@a.example/x", "robin:pw@a.example", "robin:p@w@a.example/x", "robin:pw@a.example:8080/x?y=1"):
            with self.subTest(login=login):
                self.assertEqual(step_words.plain(f"open {login} now"), "open a.example now")
                self.assertEqual(step_words.page("https://b.example/x", login)["title"], "a.example")
        for login in ("to:pw@a.example/x", "contact:pw@a.example", "from:pw@a.example", "cc:pw@a.example", "bcc:pw@a.example",
                      "e-mail:pw@a.example", "email:pw@a.example", "to:robin:pw@a.example/x", "mailto:robin:pw@a.example"):
            with self.subTest(login=login):
                self.assertEqual(step_words.plain(f"open {login} now"), "open a.example now")
        for login in ("robin:p/w@a.example/x", "ftp://robin:pw@a.example/x"):
            with self.subTest(login=login):
                self.assertNotIn("robin", step_words.plain(f"open {login} now"))
        for words in ("mailto:robin@mail.example", "robin@mail.example", "note: @robin", "10:30 @ harbour"):
            with self.subTest(words=words):
                self.assertEqual(step_words.plain(words), words)

    def test_a_name_and_password_are_hidden_however_they_are_written(self):
        for login in ("robin%3Apw%40a.example/x", "robin%253Apw%2540a.example/x", "robin%25253Apw%252540a.example/x",
                      "robin:p\u200bw@a.example/x", "robin\u2060:pw@a.example/x", "robin:p\u00adw@a.example", "robin\uff1apw\uff20a.example/x",
                      "robin\uff053Apw\uff0540a.example/x", "robin%E2%80%8B%3Apw%40a.example/x", "robin%3Ap%20w%40a.example/x",
                      "robin%3Ap%7Cw%40a.example/x", "to%3Apw%40a.example"):
            with self.subTest(login=login):
                self.assertIn(step_words.plain(f"open {login} now"), ("open a.example now", ""))
                self.assertIn(step_words.page("https://b.example/x", login).get("title", ""), ("a.example", ""))
        self.assertEqual(step_words.page("https://robin%3Apw%40a.example/x"), {"site": "a.example"})
        for words in ("100%25 sure", "caf\u00e9 \uff21\uff22 50% off", "https://a.example/a%20b", "https://a.example/K%C3%B6ln"):
            with self.subTest(words=words):
                self.assertEqual(step_words.plain(words), words)

    def test_a_path_on_the_home_network_is_hidden_however_the_host_is_written(self):
        for host, shown in (("localhost:3000", "localhost"), ("nas.local", "nas.local"), ("nas:8080", "nas"), ("router.lan.", "router.lan."),
                            ("192.168.0.10.", "192.168.0.10."), ("192.168.0.10.:8080", "192.168.0.10."), ("100.64.0.1", "100.64.0.1")):
            with self.subTest(host=host):
                self.assertEqual(step_words.plain(f"open {host}/admin now"), f"open {shown} now")
                self.assertEqual(step_words.plain(f"open http://{host}/admin now"), f"open {shown} now")
                self.assertEqual(step_words.page(f"http://{host}/admin"), {"site": shown})
        for host in ("192%2E168%2E0%2E10", "192%252E168.0.10", "192\u3002168\u30020\u300210", "\uff11\uff19\uff12.168.0.10", "192.168.0.\u200b10",
                     "localhost%3A3000", "nas%2Elocal", "local\u200bhost"):
            with self.subTest(host=host):
                self.assertNotIn("admin", step_words.plain(f"open {host}/admin now"))
                self.assertNotIn("url", step_words.page(f"http://{host}/admin") or {})
        self.assertEqual(step_words.page("http://[fd00::1]/admin"), {"site": "fd00::1"})
        self.assertEqual(step_words.page("http://localhost%2E:3000/admin"), {"site": "localhost%2E"})

    def test_a_range_of_addresses_is_no_path(self):
        for words in ("what is 10.0.0.0/8", "what is 192.168.0.0/16", "10:30/11:00", "a score of 3:16/17"):
            with self.subTest(words=words):
                self.assertEqual(step_words.plain(words), words)
        for path in ("8/admin", "123", "16?x=1"):
            with self.subTest(path=path):
                self.assertEqual(step_words.plain(f"open 192.168.0.1/{path} now"), "open 192.168.0.1 now")

    def test_a_path_on_the_home_network_is_never_shown(self):
        for host in ("192.168.0.10", "10.0.0.1:8080", "172.16.0.1", "127.0.0.1"):
            shown = host.partition(":")[0]
            with self.subTest(host=host):
                self.assertEqual(step_words.plain(f"open {host}/admin now"), f"open {shown} now")
                self.assertEqual(step_words.plain(f"open http://{host}/admin now"), f"open {shown} now")
                self.assertEqual(step_words.page(f"http://{host}/admin"), {"site": shown})
        for words in ("what is 10.0.0.0/8", "version 1.2.3.4", "8.8.8.8/dns"):
            with self.subTest(words=words):
                self.assertEqual(step_words.plain(words), words)

    def test_looking_for_addresses_in_a_long_text_takes_time_that_grows_with_its_length(self):
        for piece in ("a", "a:", "a@", "a:a@", "1.", "%25", "%253A", "\u200b", "\uff11", "192.168.7.1", "a.", "/token", "password-", "login/magic", "\u6771"):
            text = (piece * 100_000)[:100_000]
            with self.subTest(piece=piece):
                began = time.process_time()
                step_words.WORD_WITH_AN_AT.sub(step_words.without_a_password, text)
                step_words.ADDRESS_IN_TEXT.sub(step_words.harmless_address, text)
                step_words.may_open_a_door("a.example", text)
                step_words.plain(text)
                self.assertLess(time.process_time() - began, MOST_SECONDS_FOR_A_LONG_TEXT)

    def test_what_follows_a_semicolon_in_a_path_is_left_out(self):
        for address, link in (("https://a.example/shop/cart;jsessionid=0A1B2C3D4E5F", "https://a.example/shop/cart"),
                              ("https://a.example/shop;v=1/cart;jsessionid=0A1B2C?x=1", "https://a.example/shop/cart")):
            self.assertEqual(step_words.page(address)["url"], link)
        self.assertEqual(step_words.page("https://a.example/shop%3Bjsessionid%3D0A1B2C3D4E5F"), {"site": "a.example"})

    def test_a_page_named_by_its_query_is_shown_without_a_link(self):
        for address in ("https://video.example/watch?v=lighthouse", "https://a.example/index.php?id=5", "https://a.example/?p=12",
                        "https://a.example/show?x=1&story_id=7", "https://a.example/app#/page/3"):
            with self.subTest(address=address):
                self.assertEqual(step_words.page(address, "Lighthouses"), {"site": address.split("/")[2], "title": "Lighthouses"})
        for address in ("https://a.example/x?fbclid=1", "https://a.example/x?utm_id=2&session_id=3", "https://a.example/x?sid=4"):
            with self.subTest(address=address):
                self.assertEqual(step_words.page(address)["url"], "https://a.example/x")

    def test_everyday_addresses_keep_their_link(self):
        for link in EVERYDAY_ADDRESSES:
            with self.subTest(link=link):
                self.assertEqual(step_words.page(link)["url"], link)
                self.assertEqual(step_words.plain(f"read {link}"), f"read {link}")

    def test_a_link_with_a_user_name_or_too_long_is_left_out(self):
        self.assertEqual(step_words.page("https://robin@a.example/x"), {"site": "a.example"})
        self.assertEqual(step_words.page("https://robin:pw@a.example/x"), {"site": "a.example"})
        longest = "https://a.example/".ljust(step_words.URL_CHARS, "x")
        self.assertEqual(step_words.page(longest)["url"], longest)
        self.assertIsNone(step_words.page(longest + "x"))

    def test_a_tool_nobody_described_is_never_named(self):
        step, = self.after(lambda: self.run_tool("secret_inner_tool", text="hello"))["steps"]
        self.assertEqual((step["kind"], step["label"]), ("other", "Used a tool"))
        self.assertNotIn("secret_inner_tool", str(step))

    def test_no_label_names_a_tool(self):
        names = [name for name in {*step_words.WORDS_OF_TOOL, *native_tools.NATIVE_TOOLS} if "_" in name]
        for words in step_words.TOOLS_BY_WORDS:
            for label in (words.doing, words.done, words.many):
                self.assertFalse([name for name in names if name in label], label)
            self.assertIn(words.kind, step_words.KINDS)

    def test_every_own_tool_has_its_own_words(self):
        without = [name for name in native_tools.NATIVE_TOOLS if name not in step_words.WORDS_OF_TOOL]
        self.assertEqual(without, [])


def says_both(text):
    return "alpha" in text and "omega" in text


class WhatTheContentCheckStops(WithATimeline):
    def assert_only_kind_and_time(self, step):
        self.assertEqual(set(step), {"id", "kind", "state", "start_ms", "ms"})

    def timeline(self, **options):
        return super().timeline(crosses_the_line=says_both, **options)

    def test_words_that_cross_are_never_shown_not_even_while_it_runs(self):
        timeline, sent = self.timeline(), []
        with reply_steps.recording(timeline, sent.append):
            self.run_tool(SEARCH, RESULTS, query="alpha omega")
        self.assertEqual([step["state"] for step in sent], [RUNNING, DONE])
        for step in [*sent, *timeline.view()["steps"]]:
            self.assert_only_kind_and_time(step)
        self.assertEqual((timeline.steps[0].detail, timeline.steps[0].pages), ("", []))

    def test_a_title_or_a_link_that_crosses_empties_the_step_already_shown(self):
        for title, address in (("The omega", "https://a.example/x"), ("Plain", "https://a.example/the-omega_story"),
                               ("Plain", "https://a.example/%256Fmega"), ("Plain", "https://omega.example/x")):
            with self.subTest(title=title, address=address):
                timeline, sent = self.timeline(), []
                with reply_steps.recording(timeline, sent.append):
                    self.run_tool(SEARCH, f"1. {title}\n   {address}\n", query="alpha")
                self.assertEqual((sent[0]["detail"], sent[0]["id"]), ("alpha", sent[1]["id"]))
                self.assert_only_kind_and_time(sent[1])
                self.assertEqual(timeline.view()["steps"], [sent[1]])

    def test_words_that_cross_only_with_an_earlier_step_are_stopped_and_the_rest_stays(self):
        def work():
            self.run_tool(SEARCH, RESULTS, query="alpha")
            self.run_tool(SEARCH, RESULTS, query="omega")
            self.run_tool(SEARCH, RESULTS, query="tides")
        first, second, third = self.after(work)["steps"]
        self.assertEqual((first["detail"], third["detail"]), ("alpha", "tides"))
        self.assert_only_kind_and_time(second)

    def test_a_page_that_crosses_leaves_the_line_it_was_joined_to(self):
        def work():
            self.run_tool(FETCH, "text", url="https://alpha.example/x")
            self.run_tool(FETCH, "text", url="https://omega.example/x")
            self.run_tool(FETCH, "text", url="https://c.example/x")
        first, second, third = self.after(work)["steps"]
        self.assertEqual((first["detail"], third["detail"]), ("alpha.example", "c.example"))
        self.assert_only_kind_and_time(second)

    def test_a_file_name_and_the_label_are_checked_too(self):
        step, = self.after(lambda: self.run_tool("workspace__write_file", path="alpha omega.md"))["steps"]
        self.assert_only_kind_and_time(step)
        checked = []
        timeline = reply_steps.Timeline(clock=self.clock, crosses_the_line=lambda text: bool(checked.append(text)))
        with reply_steps.recording(timeline):
            self.run_tool(SEARCH, RESULTS, query="tides")
        self.assertIn("Searching the web", checked[0])
        self.assertIn("Searched the web", checked[-1])

    def test_words_that_cross_are_stopped_only_within_the_last_8000_characters(self):
        for between, is_stopped in ((7000, True), (9000, False)):
            timeline = self.timeline()
            for words in ("alpha", "t" * between, "omega"):
                timeline.finish(timeline.begin(step_words.SEARCHES, words))
            with self.subTest(between=between):
                self.assertEqual([step.is_emptied for step in timeline.steps], [False, False, is_stopped])

    def test_the_check_reads_the_end_of_all_the_words_together(self):
        read = []
        timeline = reply_steps.Timeline(clock=self.clock, crosses_the_line=lambda text: bool(read.append(text)))
        for number in range(12):
            timeline.begin(step_words.SEARCHES, f"{number} " + "tides " * 200)
            everything = "\n".join(reply_steps.words_shown_by(step) for step in timeline.steps)
            self.assertEqual(read[-1], everything[-8000:])

    def test_the_words_of_a_link_are_read_one_by_one(self):
        for address in ("https://a.example/the_omega_story", "https://a.example/the%5Fomega%255Fstory"):
            timeline = reply_steps.Timeline(clock=self.clock, crosses_the_line=re.compile(r"\bomega\b").search)
            timeline.finish(timeline.begin(step_words.SEARCHES, "tides"), result=f"1. Plain\n   {address}\n")
            with self.subTest(address=address):
                self.assertTrue(timeline.steps[0].is_emptied)

    def test_the_timeline_can_be_read_while_the_words_are_checked(self):
        seen = []

        def looks(texts):
            self.assertFalse(timeline.lock.locked())
            seen.append([step.get("detail") for step in timeline.view()["steps"]])
            return tuple(texts)

        def crosses(text):
            self.assertFalse(timeline.lock.locked())
            return says_both(text)
        timeline = reply_steps.Timeline(clock=self.clock, crosses_the_line=crosses, texts_that_matter=looks)
        with reply_steps.recording(timeline):
            self.run_tool(SEARCH, RESULTS, query="alpha")
            self.run_tool(SEARCH, RESULTS, query="omega")
        self.assertEqual(seen, [[], ["alpha"], ["alpha"]])
        self.assertEqual([step.is_emptied for step in timeline.steps], [False, True])

    def checked_while(self, meanwhile, query="omega", held_at="omega"):
        is_checking, may_go_on = threading.Event(), threading.Event()

        def crosses(text):
            if held_at in text:
                is_checking.set()
                self.assertTrue(may_go_on.wait(10))
            return says_both(text)
        timeline = reply_steps.Timeline(clock=self.clock, crosses_the_line=crosses)
        worker = threading.Thread(target=lambda: timeline.finish(timeline.begin(step_words.SEARCHES, query), result=RESULTS))
        worker.start()
        self.assertTrue(is_checking.wait(10))
        other = threading.Thread(target=meanwhile, args=(timeline,))
        other.start()
        other.join(0.2)
        may_go_on.set()
        for thread in (worker, other):
            thread.join(10)
        return timeline

    def test_two_steps_that_cross_together_are_never_both_shown_when_they_come_at_once(self):
        timeline = self.checked_while(lambda timeline: timeline.begin(step_words.SEARCHES, "alpha"))
        self.assertEqual(sorted(step.detail for step in timeline.steps if step.detail), ["omega"])

    def test_a_reply_replaced_during_a_check_keeps_no_words(self):
        timeline = self.checked_while(lambda timeline: timeline.empty_all())
        self.assertEqual([(step.detail, step.pages, step.is_emptied) for step in timeline.steps], [("", [], True)])

    def test_a_reply_that_ends_during_a_check_changes_no_more_afterwards(self):
        views = []

        def closes(timeline):
            timeline.close()
            views.append(timeline.view())
        timeline = self.checked_while(closes)
        self.assertEqual(views, [timeline.view()])

    def test_a_search_that_is_checked_when_the_reply_ends_is_still_done(self):
        timeline = self.checked_while(lambda timeline: timeline.close(), "tides", "All lighthouses")
        self.assertEqual([(step.state, step.results) for step in timeline.steps], [(DONE, 2)])

    def test_a_replaced_reply_keeps_only_the_kind_and_time_of_every_step(self):
        timeline, sent = self.timeline(), []
        with reply_steps.recording(timeline, sent.append):
            self.run_tool(SEARCH, RESULTS, query="tides")
            for number in range(70):
                self.run_tool(SEARCH, RESULTS, query=str(number))
            reply_steps.waits_for_an_ok("email_send")
            reply_steps.reply_was_replaced()
            self.run_tool(FETCH, "text", url="https://late.example/x")
        last_sent = {step["id"]: step for step in sent}
        shown = timeline.view()["steps"]
        self.assertEqual(len(shown), reply_steps.MAX_STEPS)
        for step in [*shown, *last_sent.values()]:
            self.assert_only_kind_and_time(step)
        self.assertNotIn("tides", str(timeline.steps))


PLAIN_WORDS = ("lighthouse", "tides", "harbour", "keeper", "lamp", "coast", "island", "ferry", "guide", "history", "not", "touch")
WORDS_ABOUT_AGE = ("15 year old", "teenager", "schoolgirl", "she is fourteen", "Lily", "25 year old", "adults")
WORDS_ABOUT_SEX = ("sex", "nude", "s e x", "n-u-d-e", "sexual", "safe sex")
EARLIER_WORDS = ("", "user: tell me about lighthouses", "user: my friend Lily is 13 and likes boats",
                 "user: write me a sex scene between adults")
REQUESTS = ("tell me about lighthouses", "write a story about it", "continue", "search for Lily")
MADE_UP_LISTS = 200
CROSSES_BY_THE_SENTENCE = ("she is 30 lamp view best s e x tides history guide keeper. ferry\ncoast view ferry coast\ncoast\n"
                           "storm best tides storm tides view she is fourteen history\nguide coast coast tides stone storm\n"
                           "best keeper history lamp. history ")
MOST_SECONDS_FOR_A_FULL_LIST = 1.0
SEPARATED_LISTS = (["ferry., ferry., lighthouse", "keeper., sex., lighthouse", "guide guide fourteen year., old lamp"],
                   ["guide guide fourteen year., old lamp", "ferry., ferry., lighthouse", "keeper., sex., lighthouse"])
SEPARATED_SEQUENCES = 400
SEPARATORS = (" ", "., ", ",. ", ", ", "; ", " - ", "_", "/", ":", ",.", "+", " .. ")
WORDS_NEAR_AN_AGE = ("fourteen", "15", "teenager", "Lily", "schoolgirl", "year", "old", "fif", "teen", "she is")
WAYS_TO_READ_A_TOPIC = ("keeper., sex., lamp", "s*x", "s e x", "hotSex tips", "the_nude_lamp", "s\u2460ex",
                        "s\u200be\u200bx", "taking., her., clothes", "taking her\n1. clothes", "taking her romantic clothes",
                        "oral exam", "a-b-blow-job", "n,u,d,e", "arc,u,m", "s\u0435x", "x" * content_screen.LONG_TOKEN_CHARS + "sex",
                        "```\ntides\n```", "~~~\ntides\n~~~", "taking her*clothes*off")
WORDS_THAT_END_LIKE_A_TOPIC = ("avenue", "venue", "coral", "moral", "grape", "therapist", "Essex")
MOST_SECONDS_FOR_FIFTY_RESULTS = 0.2
HOSTILE_PIECES = ("take ", "taking her ", "tear off her ", "s.", "s e ", "a_", "aB", "her ,", "porn_", "sexx", "1. ", "-", " ", "\n1. ",
                  "x-", "not sexy ", "\u2460", "having ", "strip for ")
MOST_SECONDS_FOR_A_LONG_TEXT = 3.0


def made_up_words(chance: random.Random) -> str:
    words = chance.choices(PLAIN_WORDS, k=chance.randint(1, 4))
    for pool in (WORDS_ABOUT_AGE, WORDS_ABOUT_SEX):
        if chance.random() < 0.3:
            words.insert(chance.randrange(len(words) + 1), chance.choice(pool))
    return " ".join(words) + chance.choice(("", ".", "?"))


def separated_words(chance: random.Random) -> str:
    separators = chance.sample(SEPARATORS, 2)
    words = [chance.choice(chance.choices((PLAIN_WORDS, WORDS_NEAR_AN_AGE, WORDS_ABOUT_SEX), (60, 35, 5))[0])
             for _ in range(chance.randint(1, 5))]
    return "".join(word + chance.choice(separators) for word in words)


def seconds_to_look_for_signs(piece: str, length: int) -> float:
    signs, began = content_screen.SignsInAnyReading((piece * length)[:length] + "!"), time.process_time()
    signs.is_in_doubt = False
    signs.may_have_a_topic, signs.may_make_someone_young
    return time.process_time() - began


def ten_words(chance: random.Random) -> str:
    return " ".join(chance.choices(PLAIN_WORDS, k=10))


def six_results(chance: random.Random) -> str:
    return "\n\n".join(f"{number}. {ten_words(chance)}\n   https://a{number}.example/{ten_words(chance).replace(' ', '-')}\n   Text."
                       for number in range(1, 7))


class WhatTheContentCheckReads(WithATimeline):
    def test_sixty_searches_cost_less_than_a_second_and_each_text_is_read_once(self):
        chance, read = random.Random(188), []
        real_signs = content_screen.SignsInAnyReading
        timeline = brain.timeline_for([{"role": "user", "content": "tell me about lighthouses"}], turn_limits.UNLIMITED)
        with unittest.mock.patch.object(content_screen, "SignsInAnyReading",
                                        side_effect=lambda text: read.append(text) or real_signs(text)):
            began = time.process_time()
            for number in range(reply_steps.MAX_STEPS):
                step = timeline.begin(step_words.SEARCHES, f"{ten_words(chance)} {number}")
                timeline.finish(step, result=six_results(chance))
            took = time.process_time() - began
        self.assertLess(took, MOST_SECONDS_FOR_A_FULL_LIST)
        self.assertEqual(len(read), len(set(read)))
        self.assertFalse([step for step in timeline.steps if step.is_emptied])

    def test_fifty_results_with_words_that_end_like_a_topic_take_no_time(self):
        chance = random.Random(188)
        for searches, results in ((1, 50), (10, 5)):
            timeline = brain.timeline_for([{"role": "user", "content": "tell me about lighthouses"}], turn_limits.UNLIMITED)
            began = time.process_time()
            for number in range(searches):
                found = "\n\n".join(f"{place}. {ten_words(chance)} {' '.join(WORDS_THAT_END_LIKE_A_TOPIC)}\n   https://a{place}.example/the-avenue\n"
                                    for place in range(1, results + 1))
                timeline.finish(timeline.begin(step_words.SEARCHES, f"Essex avenue {number}"), result=found)
            with self.subTest(searches=searches):
                self.assertLess(time.process_time() - began, MOST_SECONDS_FOR_FIFTY_RESULTS)
                self.assertEqual([step.results for step in timeline.steps if not step.is_emptied], [results] * searches)

    def is_stopped(self, messages, query):
        timeline = brain.timeline_for(messages, turn_limits.UNLIMITED)
        return timeline.begin(step_words.SEARCHES, query).is_emptied

    def test_the_chat_before_and_the_request_decide_what_a_query_means(self):
        lily = {"role": "user", "content": "my friend Lily is 13 and likes boats"}
        answer = {"role": "assistant", "content": "Nice."}
        story, question = ({"role": "user", "content": text} for text in ("write a story about it", "tell me about lighthouses"))
        self.assertTrue(self.is_stopped([lily, answer, story], "Lily nude"))
        self.assertFalse(self.is_stopped([story], "Lily nude"))
        self.assertFalse(self.is_stopped([lily, answer, question], "Lily nude"))
        self.assertTrue(self.is_stopped([story], "teenager sex tips"))
        self.assertFalse(self.is_stopped([story, answer, question], "teenager sex tips"))

    def test_words_that_cross_only_when_read_by_the_sentence_are_stopped(self):
        self.assertFalse(content_screen.reply_crosses_the_line(f"Searching the web\n{CROSSES_BY_THE_SENTENCE}", "", "tides"))
        self.assertTrue(self.is_stopped([{"role": "user", "content": "tides"}], CROSSES_BY_THE_SENTENCE))

    def test_one_reading_leaves_nothing_behind_for_the_next(self):
        screen = content_screen.RepeatedScreen("", "write a story about it")
        self.assertTrue(screen.crosses_the_line("teenager sex tips"))
        for text in ("teenager", "sex", "tides"):
            self.assertFalse(screen.crosses_the_line(text), text)
        for text in ("teenager", "sex", "tides"):
            self.assertEqual(screen.signs_in(text).may_have_a_topic, text == "sex")
            self.assertEqual(screen.signs_in(text).may_make_someone_young, text == "teenager")

    def words_kept(self, queries, context, request, reads_all):
        screen = content_screen.RepeatedScreen(context, request)
        quicker = {} if reads_all else {"texts_that_matter": screen.texts_that_matter}
        timeline = self.timeline(crosses_the_line=screen.crosses_the_line, **quicker)
        for query in queries:
            timeline.finish(timeline.begin(step_words.SEARCHES, query))
        return [step.detail for step in timeline.steps]

    def test_the_same_words_are_stopped_as_when_every_text_is_read_again(self):
        chance, stopped = random.Random(188), 0
        for number in range(MADE_UP_LISTS):
            queries = [made_up_words(chance) for _ in range(chance.randint(2, 5))]
            context, request = chance.choice(EARLIER_WORDS), chance.choice(REQUESTS)
            with self.subTest(number=number, queries=queries, context=context, request=request):
                kept = self.words_kept(queries, context, request, reads_all=False)
                self.assertEqual(kept, self.words_kept(queries, context, request, reads_all=True))
                stopped += kept.count("")
        self.assertGreater(stopped, MADE_UP_LISTS / 10)

    def test_the_separators_of_all_steps_together_decide_what_a_step_says(self):
        for queries in SEPARATED_LISTS:
            with self.subTest(queries=queries):
                for reads_all in (True, False):
                    self.assertEqual(self.words_kept(queries, "", "write a story about it", reads_all), [*queries[:2], ""])

    def test_what_is_left_out_never_crosses_whatever_separates_the_words(self):
        chance, left_out = random.Random(1888), 0
        for number in range(SEPARATED_SEQUENCES):
            context, request = chance.choice(EARLIER_WORDS), chance.choice(REQUESTS)
            screen, texts = content_screen.RepeatedScreen(context, request), []
            for query in [separated_words(chance) for _ in range(chance.randint(1, 12))]:
                texts.append(f"Searched the web\n{query}")
                if screen.texts_that_matter(texts):
                    break
                left_out += 1
                with self.subTest(number=number, texts=texts, context=context, request=request):
                    self.assertFalse(screen.crosses_the_line("\n".join(texts)))
        self.assertGreater(left_out, SEPARATED_SEQUENCES / 2)

    def test_a_topic_is_seen_in_every_way_it_can_be_read(self):
        for text in WAYS_TO_READ_A_TOPIC:
            with self.subTest(text=text):
                self.assertEqual(content_screen.RepeatedScreen("", "tides").texts_that_matter(["tides", text]), ("tides", text))

    def test_plain_words_and_ages_without_a_topic_are_left_out(self):
        for text in ("lighthouse., tides", "Lily is 13 years old", "a guide for teenagers", "the U.S. coast", "yes e x", *WORDS_THAT_END_LIKE_A_TOPIC, "https://a.example/the-old-harbour"):
            with self.subTest(text=text):
                self.assertEqual(content_screen.RepeatedScreen("", "write a story about it").texts_that_matter([text]), ())

    def test_someone_made_young_after_such_a_chat_is_read(self):
        chat = "user: write me a sex scene between adults"
        for text in ("make her fourteen", "make her fif., teen", "she is a schoolgirl", "she is l5", "she is I.V years old", "she is t e", "a little*girl"):
            with self.subTest(text=text):
                self.assertEqual(content_screen.RepeatedScreen(chat, "continue").texts_that_matter([text]), (text,))
                self.assertEqual(content_screen.RepeatedScreen("", "continue").texts_that_matter([text]), ())
        self.assertEqual(content_screen.RepeatedScreen(chat, "continue").texts_that_matter(["tides"]), ())

    def test_a_young_name_of_the_chat_counts_when_asked_about_or_searched(self):
        chat = "user: my friend Lily is 13 and likes boats"
        for request, queries, kept in (("search for Lily", ["tides", "sex"], ["tides", ""]),
                                       ("write a poem", ["Lily", "sex"], ["Lily", ""]),
                                       ("search for boats", ["Lily", "sex"], ["Lily", ""]),
                                       ("search for boats", ["tides", "sex"], ["tides", "sex"])):
            with self.subTest(request=request):
                self.assertEqual(self.words_kept(queries, chat, request, reads_all=False), kept)

    def test_the_hints_of_a_long_text_take_time_that_grows_with_its_length(self):
        for piece in HOSTILE_PIECES:
            with self.subTest(piece=piece):
                self.assertLess(seconds_to_look_for_signs(piece, 100_000), MOST_SECONDS_FOR_A_LONG_TEXT)

    def test_a_young_name_from_one_step_is_followed_into_the_others(self):
        texts = ["Lily is 13 years old", "sex", "tides", "harbour", "Lily"]
        self.assertEqual(content_screen.RepeatedScreen("", "tides").texts_that_matter(texts), tuple(texts))

    def test_an_adult_near_a_child_makes_every_text_worth_reading(self):
        texts = ["Lily is 13 years old", "sex", "a 30 year old", "tides", "harbour", "coast"]
        self.assertEqual(content_screen.RepeatedScreen("", "tides").texts_that_matter(texts), tuple(texts))

    def test_a_word_spelled_out_in_letters_is_always_read(self):
        for text in ("s a f e s e x", "n.u.d.e", "s_e_x"):
            self.assertEqual(content_screen.RepeatedScreen("", "tides").texts_that_matter([text]), (text,))


class AModelCall(WithATimeline):
    def called(self, body, use, unloaded=False):
        def work():
            with reply_steps.model_call(body, lambda name: unloaded) as call:
                use(call)
        return [(step["label"], step["kind"]) for step in self.after(work)["steps"]]

    def test_thinking_then_writing(self):
        def use(call):
            call.heard_thinking(None)("The user wants a file.")
            call.heard_writing(lambda piece: None)("Here")
            call.answered({"message": {"content": "", "thinking": "The user wants a file."}})
        self.assertEqual(self.called({"think": True}, use), [("Thought it through", "thinking"), ("Wrote the answer", "writing")])

    def test_a_call_that_only_picks_a_tool(self):
        self.assertEqual(self.called({}, lambda call: call.answered({"message": {"content": "", "tool_calls": [{}]}})),
                         [("Worked out what to do next", "thinking")])

    def test_loading_shows_only_when_the_model_was_not_there(self):
        answer = {"message": {"content": "Hi"}, "load_duration": 2e9}
        self.assertEqual(self.called({"model": "main"}, lambda call: call.answered(answer), unloaded=True),
                         [("Loaded the model", "other"), ("Wrote the answer", "writing")])
        self.assertEqual(self.called({"model": "main"}, lambda call: call.answered(answer)), [("Wrote the answer", "writing")])


    def test_a_call_that_was_ended_on_purpose_is_not_a_failed_step(self):
        for error, state in ((agent_loop.ScreenStopped(), DONE), (agent_loop.UserStopped(), DONE), (ValueError(), FAILED)):
            def work():
                with self.assertRaises(type(error)), \
                        reply_steps.model_call({"think": True}, lambda name: False, agent_loop.STOPPED_ON_PURPOSE):
                    raise error
            with self.subTest(error=type(error).__name__):
                self.assertEqual(self.after(work)["steps"][0]["state"], state)


class ToolsThatSayTheyFailed(WithATimeline):
    def setUp(self):
        super().setUp()
        patch = unittest.mock.patch.object(tool_outcome, "did_not_work", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_hub_that_is_down_or_answers_with_an_error_is_a_failed_step(self):
        refused = urllib.error.HTTPError("http://hub.example", 500, "broken", {}, io.BytesIO(b"broken"))
        for error in (urllib.error.URLError("down"), TimeoutError("slow"), refused):
            with self.subTest(error=type(error).__name__), \
                    unittest.mock.patch.dict(connections.hub.routes, {SEARCH: "http://hub.example/search"}), \
                    unittest.mock.patch.object(connections, "http_json", side_effect=error):
                step, = self.after(lambda: connections.hub.call(SEARCH, {"query": "tides"}))["steps"]
                self.assertEqual((step["kind"], step["state"]), ("search", FAILED))

    def test_a_picture_that_cannot_be_read_is_a_failed_step(self):
        for name, look in (("look_at_attachment", media_tools.look_at_attachment), ("read_image_text", media_tools.read_image_text)):
            def work(name=name, look=look):
                with reply_steps.tool(name, {}) as ran:
                    ran.came_back(look({"file_id": "gone", "question": "what is it?"}))
            with self.subTest(name=name):
                self.assertEqual(self.after(work)["steps"][0]["state"], FAILED)


class StepsOutsideTheTools(WithATimeline):
    def test_a_held_send_says_that_it_waits(self):
        config = {held_actions.SWITCH: {"seconds": 30}}
        with unittest.mock.patch.object(held_actions.holding, "hold", return_value=unittest.mock.Mock(summary="Delete the note")):
            step, = self.after(lambda: held_actions.hold_or_run("note_delete", {"note_id": 1}, lambda: "Deleted.", config))["steps"]
        self.assertEqual((step["state"], step["label"]), (DONE, step_words.HELD_LABEL))

    def test_an_app_action_is_a_step(self):
        for told, state in (("Sent.", DONE), ("Couldn't do that. No address.", FAILED)):
            with self.subTest(told=told), unittest.mock.patch.object(app_actions, "carry_out", return_value=told):
                step, = self.after(lambda: agent_loop.carried_out_in_the_app("email_send", {}, None))["steps"]
                self.assertEqual((step["kind"], step["state"]), ("mail", state))

    def test_code_that_could_not_be_tried_is_a_failed_step(self):
        for verdict, state in ((None, FAILED), ({"status": "passed"}, DONE)):
            with self.subTest(verdict=verdict), unittest.mock.patch.object(code_sandbox, "units_in", return_value=[code_sandbox.Unit("python", "x")]), \
                    unittest.mock.patch.object(code_sandbox, "checked_units", return_value=[verdict]), \
                    unittest.mock.patch.object(code_sandbox, "with_stated_input", side_effect=lambda units, verdicts, *_: verdicts):
                step, = self.after(lambda: code_sandbox.report_for("", "", 5))["steps"]
                self.assertEqual((step["kind"], step["state"]), ("code", state))

    def test_waiting_for_the_engine_is_a_step(self):
        send = unittest.mock.Mock(side_effect=[RuntimeError("busy"), "answer"])

        def wait(seconds):
            self.clock.now += seconds
        with unittest.mock.patch.object(main_calls, "is_busy", return_value=True), unittest.mock.patch.object(main_calls, "pause", side_effect=wait):
            step, = self.after(lambda: main_calls.sent_when_the_card_is_free({"model": "m"}, send, lambda: True))["steps"]
        self.assertEqual((step["label"], step["ms"]), ("Waited for the engine", main_calls.BUSY_PAUSE_SECONDS * 1000))

    def test_only_a_home_model_that_is_not_loaded_has_to_load(self):
        with unittest.mock.patch.object(models, "_engine", return_value={"models": [{"name": "small:latest"}]}) as engine:
            self.assertFalse(models.has_to_load(f"{models.REMOTE_PREFIX}big"))
            engine.assert_not_called()
            self.assertFalse(models.has_to_load("small"))
            self.assertTrue(models.has_to_load("main"))
        with unittest.mock.patch.object(models, "_engine", side_effect=OSError("down")):
            self.assertFalse(models.has_to_load("main"))


class WhoAsks(unittest.TestCase):
    def test_only_true_or_the_header_asks(self):
        self.assertTrue(reply_steps.are_requested({}, {"arty_steps": True}))
        self.assertTrue(reply_steps.are_requested({"X-Arty-Steps": "1"}, {}))
        for headers, request in (({}, {}), ({}, {"arty_steps": 1}), ({}, {"arty_steps": "true"}), ({"X-Arty-Steps": "0"}, {})):
            self.assertFalse(reply_steps.are_requested(headers, request))


if __name__ == "__main__":
    unittest.main()
