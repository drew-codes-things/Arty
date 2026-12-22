import contextvars
import sys
import threading
import unittest
import unittest.mock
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
import code_sandbox  # noqa: E402
import connections  # noqa: E402
import docs_reading  # noqa: E402
import held_actions  # noqa: E402
import main_calls  # noqa: E402
import models  # noqa: E402
import native_calls  # noqa: E402
import native_tools  # noqa: E402
import outbound_watch  # noqa: E402
import reply_steps  # noqa: E402
import shopping  # noqa: E402
import step_words  # noqa: E402
import tool_sandbox  # noqa: E402
import web_pages  # noqa: E402
from reply_steps import DONE, FAILED, RUNNING, WAITING  # noqa: E402

SEARCH, FETCH, CALENDAR = "research__web_search", "fetch__fetch", "calendar_events"
RESULTS = ("1. The tallest lighthouse\n   https://www.lighthouses.example/tallest\n   In Jeddah.\n\n"
           "2. All lighthouses\n   https://sea.example/list\n   A list.\n")
SECRET = "sk-madeupmadeupmadeup0123456789"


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
