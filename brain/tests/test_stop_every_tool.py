import contextlib
import http.client
import json
import select
import socket
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_quick_first import REPLY, QuickTurns  # noqa: E402
from test_reply_tags_turns import text_of  # noqa: E402

import agent_loop  # noqa: E402
import code_sandbox  # noqa: E402
import connections  # noqa: E402
import docs_reading  # noqa: E402
import fact_check  # noqa: E402
import leak_guard  # noqa: E402
import memory_facts  # noqa: E402
import native_calls  # noqa: E402
import native_tools  # noqa: E402
import outbound_watch  # noqa: E402
import pc_turn  # noqa: E402
import reckon  # noqa: E402
import research  # noqa: E402
import tool_sandbox  # noqa: E402
import turn_records  # noqa: E402
import turn_trace  # noqa: E402
import weather  # noqa: E402
import web_pages  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

AT_ONCE_SECONDS = 0.5
HANG_SECONDS = 4.0
ADDRESS = "http://one.example/lists"
LATE = "LATE WORDS from a tool that was stopped"
FOUND = f"1. Python lists\n   {ADDRESS}\n   python lists"
RUN_NATIVE = native_calls.run_native
ONLY_LOOKS = ("research__web_search", "workspace__browser_open", "workspace__browser_back", "workspace__browser_scroll",
              "workspace__browser_read", "workspace__gmail_read", "homelab__proxmox_status", "memory__search_nodes")
STAYS_ON_THIS_COMPUTER = {"ask_user", "calculate", "clock_maths", "convert_units", "date_facts", "date_maths", "deadlines_show", "keep_search",
                          "list_jobs", "list_scheduled", "list_show", "list_tasks", "note_search", "place_time", "quiz_progress",
                          "read_later_list", "recall_conversations", "tasks_today", "week_recap"}
CLOSES_ITS_OWN_PAGES = {"check_price", "read_web_page"}


class HangingSite:
    def __init__(self):
        self.asked, self.hung_up, self.answers = threading.Event(), threading.Event(), threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.address = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        self.connections = 0
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        with contextlib.suppress(OSError):
            while True:
                line, _ = self.listener.accept()
                self.connections += 1
                threading.Thread(target=self.hang, args=(line,), daemon=True).start()

    def hang(self, line):
        with line, contextlib.suppress(OSError):
            line.recv(65536)
            self.asked.set()
            ends = time.monotonic() + HANG_SECONDS
            while time.monotonic() < ends and not self.answers.is_set():
                if select.select([line], [], [], 0.02)[0] and not line.recv(65536):
                    self.hung_up.set()
                    return
            body = f"<html><title>Lists</title><body>{LATE} {'and more ' * 90}</body></html>".encode()
            line.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(body) + body)

    def close(self):
        self.answers.set()
        self.listener.close()


def through(site):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": site.address}))
    plain = web_pages.Fetcher

    def fetcher():
        return plain(check=lambda url: None, opener=opener, pacing=web_pages.SitePacing(sleep=lambda seconds: None))
    return unittest.mock.patch.object(web_pages, "Fetcher", fetcher)


class WithAHangingSite(unittest.TestCase):
    def setUp(self):
        self.site = HangingSite()
        self.addCleanup(self.site.close)
        self.hub = connections.ToolHub()
        self.hub.routes = {name: f"{self.site.address}/{name}" for name in (*ONLY_LOOKS, "fetch__fetch", "workspace__browser_click")}
        for patch in (through(self.site), unittest.mock.patch.object(connections, "HUB_URL", self.site.address),
                      unittest.mock.patch.object(memory_facts, "HUB_URL", self.site.address),
                      unittest.mock.patch.object(connections, "hub", self.hub),
                      unittest.mock.patch.object(tool_sandbox, "policy_for", return_value=None),
                      unittest.mock.patch.object(reckon, "CURRENCY_URL", self.site.address),
                      unittest.mock.patch.object(weather, "FORECAST_URL", self.site.address)):
            self.enterContext(patch)

    def stopped_while(self, work, hangs=None):
        for event in (self.site.asked, self.site.hung_up):
            event.clear()
        trace, ended = turn_trace.TurnTrace(), {}

        def run():
            with turn_trace.tracing(trace):
                try:
                    ended["result"] = work()
                except turn_trace.StoppedByTheUser:
                    ended["stopped"] = True
        thread = threading.Thread(target=leak_guard.carrying(run), daemon=True)
        thread.start()
        self.assertTrue((hangs or self.site.asked).wait(HANG_SECONDS))
        started = time.monotonic()
        trace.cancel()
        thread.join(HANG_SECONDS * 2)
        self.assertLess(time.monotonic() - started, AT_ONCE_SECONDS)
        self.assertEqual((ended, trace.hang_ups), ({"stopped": True}, []))

    def ends_and_hangs_up(self, work):
        self.stopped_while(work)
        self.assertTrue(self.site.hung_up.wait(AT_ONCE_SECONDS))


class EveryLookUpEndsAtOnce(WithAHangingSite):
    def native(self, name, **arguments):
        return lambda: RUN_NATIVE(name, arguments, {"weather": weather.DEFAULT_PLACE}, False, None)

    def test_a_page_a_price_the_rates_and_the_weather(self):
        for name, arguments in (("read_web_page", {"url": ADDRESS}), ("check_price", {"url": ADDRESS}),
                                ("convert_currency", {"amount": 10, "from_currency": "USD", "to_currency": "GBP"}),
                                ("currency_facts", {"text": "10 dollars in pounds"}), ("weather", {"days": 1})):
            with self.subTest(name=name):
                self.ends_and_hangs_up(self.native(name, **arguments))

    def test_every_tool_of_the_brain_that_waits_on_another_computer(self):
        def asks_the_site(*_args):
            with urllib.request.urlopen(self.site.address, timeout=HANG_SECONDS * 2) as answer:
                return answer.read().decode(), None
        self.assertLessEqual({"weather", "email_inbox", "email_read", "calendar_events", "work_out"}, native_calls.WAITS_ON_ANOTHER_COMPUTER)
        with unittest.mock.patch.object(native_calls, "native_tool_result", side_effect=asks_the_site):
            for name in sorted(native_calls.WAITS_ON_ANOTHER_COMPUTER):
                with self.subTest(name=name):
                    self.ends_and_hangs_up(self.native(name))

    def test_no_look_up_of_the_brain_is_left_out(self):
        looks_up = {name for name in native_tools.NATIVE_TOOLS if not pc_turn.is_an_action(name)}
        self.assertEqual(looks_up - STAYS_ON_THIS_COMPUTER - CLOSES_ITS_OWN_PAGES, native_calls.WAITS_ON_ANOTHER_COMPUTER & looks_up)

    def test_the_tools_of_the_hub_that_only_look_or_open_a_page(self):
        for name in (*ONLY_LOOKS, "fetch__fetch"):
            with self.subTest(name=name):
                self.ends_and_hangs_up(lambda: self.hub.call(name, {"url": ADDRESS}))

    def test_a_click_is_waited_for_because_it_may_have_changed_something(self):
        self.site.answers.set()
        trace = turn_trace.TurnTrace()
        with turn_trace.tracing(trace), unittest.mock.patch.object(connections, "http_json", side_effect=lambda *_a, **_n: trace.cancel() or "Sent."):
            self.assertEqual(self.hub.call("workspace__browser_click", {"target": "Send"}), "Sent.")

    def test_a_page_read_after_a_search_a_researched_page_and_a_fact_search(self):
        with unittest.mock.patch.object(docs_reading.local_docs, "best_sections", return_value=[]):
            self.ends_and_hangs_up(lambda: native_calls.top_page_for(FOUND, "How do python lists work?"))
        self.ends_and_hangs_up(lambda: research.read_page(ADDRESS, self.hub.call, browser=False))
        reader = research.PageReader([ADDRESS], self.hub.call, True)
        self.addCleanup(reader.close)
        self.ends_and_hangs_up(lambda: reader.text(0, False))
        self.ends_and_hangs_up(lambda: fact_check.search("lists", HANG_SECONDS * 2))
        self.ends_and_hangs_up(lambda: fact_check.read_memory({}))

    def test_a_researched_page_that_waits_for_the_browser_of_another_chat(self):
        waits = threading.Event()
        reader = research.PageReader([ADDRESS], self.hub.call, True)
        self.addCleanup(reader.close)
        open_ahead = reader.open_ahead
        with research.BROWSER, unittest.mock.patch.object(reader, "open_ahead", side_effect=lambda index: (open_ahead(index), waits.set())):
            self.stopped_while(lambda: reader.text(0, False), waits)

    def test_code_that_is_run_to_work_something_out(self):
        unit = code_sandbox.Unit("python", "print(1)")
        with unittest.mock.patch.object(code_sandbox, "runner_url", return_value=self.site.address):
            self.ends_and_hangs_up(lambda: turn_trace.ended_by_a_stop(lambda: code_sandbox.checked_units([unit], HANG_SECONDS * 2)))


class TheConnectionIsClosed(WithAHangingSite):
    def test_a_name_that_is_still_being_looked_up_leads_to_no_connection(self):
        looking_up, may_go_on, gone_on = threading.Event(), threading.Event(), threading.Event()
        look_up = socket.getaddrinfo

        def slow(*args, **named):
            looking_up.set()
            may_go_on.wait(HANG_SECONDS)
            try:
                return look_up(*args, **named)
            finally:
                gone_on.set()
        with unittest.mock.patch.object(socket, "getaddrinfo", side_effect=slow):
            for work in (lambda: reckon.convert_currency(10, "USD", "GBP"), lambda: self.hub.call("workspace__browser_open", {"url": ADDRESS})):
                looking_up.clear(), may_go_on.clear(), gone_on.clear()
                self.stopped_while(lambda: turn_trace.ended_by_a_stop(work), looking_up)
                may_go_on.set()
                self.assertTrue(gone_on.wait(HANG_SECONDS))
        time.sleep(0.1)
        self.assertEqual(self.site.connections, 0)

    def test_a_secure_connection_is_closed_while_it_is_being_set_up(self):
        def ask():
            line = http.client.HTTPSConnection("127.0.0.1", int(self.site.address.rpartition(":")[2]), timeout=HANG_SECONDS * 2)
            line.request("GET", "/")
        self.ends_and_hangs_up(lambda: turn_trace.ended_by_a_stop(ask))

    def test_nothing_is_kept_open_after_a_look_up_that_answered(self):
        self.site.answers.set()
        made, plain = [], turn_trace.OpenLines
        with turn_trace.tracing(turn_trace.TurnTrace()) as trace, \
                unittest.mock.patch.object(turn_trace, "OpenLines", side_effect=lambda: made.append(plain()) or made[-1]):
            self.assertIn(LATE, self.hub.call("fetch__fetch", {"url": ADDRESS}))
        self.assertEqual(([lines.kept for lines in made], trace.hang_ups), ([[]], []))

    def test_a_connection_outside_a_look_up_is_left_alone(self):
        self.site.answers.set()
        with turn_trace.tracing(turn_trace.TurnTrace()), urllib.request.urlopen(self.site.address, timeout=HANG_SECONDS) as answer:
            turn_trace.current().cancel()
            self.assertIn(LATE, answer.read().decode())


class TheLateResultIsThrownAway(unittest.TestCase):
    def test_a_result_that_came_with_the_stop_is_not_given(self):
        trace = turn_trace.TurnTrace()
        with turn_trace.tracing(trace), self.assertRaises(turn_trace.StoppedByTheUser):
            turn_trace.ended_by_a_stop(lambda: (trace.cancel(), LATE)[1])

    def test_nothing_starts_after_the_stop(self):
        trace, work = turn_trace.TurnTrace(), unittest.mock.Mock()
        trace.cancel()
        with turn_trace.tracing(trace), self.assertRaises(turn_trace.StoppedByTheUser):
            turn_trace.ended_by_a_stop(work)
        work.assert_not_called()

    def test_a_thread_of_a_turn_hears_its_stop(self):
        trace, heard = turn_trace.TurnTrace(), []
        with turn_trace.tracing(trace):
            carried = turn_trace.carried(lambda word: heard.append((word, turn_trace.current())))
        thread = threading.Thread(target=outbound_watch.keeping_the_tool(carried), args=("hi",))
        thread.start()
        thread.join()
        self.assertEqual(heard, [("hi", trace)])


def call_to(name, **arguments):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


class AStoppedTurn(QuickTurns):
    def setUp(self):
        super().setUp()
        self.site = HangingSite()
        self.addCleanup(self.site.close)
        self.config["lookups"] = []
        self.hub = connections.ToolHub()
        takes = {"workspace__browser_open": "url", "fetch__fetch": "url", "research__web_search": "query"}
        self.hub.tools = [entry for entry in connections.hub.tools if entry["function"]["name"] not in takes]
        self.hub.tools += [{"type": "function", "function": {"name": name, "description": name, "parameters": {
            "type": "object", "properties": {argument: {"type": "string"}}, "required": [argument]}}} for name, argument in takes.items()]
        names = [entry["function"]["name"] for entry in self.hub.tools]
        self.hub.routes, self.hub.loaded_at = {name: f"{self.site.address}/{name}" for name in names}, time.time()
        for patch in (through(self.site), unittest.mock.patch.object(connections, "hub", self.hub),
                      unittest.mock.patch.object(connections, "HUB_URL", self.site.address),
                      unittest.mock.patch.object(connections, "engine_or_plain_json", side_effect=self.engine_or_site),
                      unittest.mock.patch.object(native_calls, "run_native", RUN_NATIVE),
                      unittest.mock.patch.object(tool_sandbox, "policy_for", return_value=None),
                      unittest.mock.patch.object(agent_loop, "was_offered", return_value=True),
                      unittest.mock.patch.object(reckon, "CURRENCY_URL", self.site.address)):
            self.enterContext(patch)

    def engine_or_site(self, url, body=None, headers=None, timeout=600):
        if url.startswith(self.site.address):
            return connections.plain_json(url, body, headers, timeout)
        return self.engine.json(url, body, headers, timeout)

    def test_the_turn_closes_at_once_and_the_late_result_is_nowhere(self):
        cases = (call_to("fetch__fetch", url=ADDRESS), call_to("read_web_page", url=ADDRESS), call_to("workspace__browser_open", url=ADDRESS),
                 call_to("convert_currency", amount=10, from_currency="USD", to_currency="GBP"), call_to("research__web_search", query="python lists"))
        for number, asked in enumerate(cases):
            name = asked["tool_calls"][0]["function"]["name"]
            with self.subTest(name=name):
                self.site.asked.clear(), self.site.hung_up.clear(), self.engine.bodies.clear()
                self.engine.replies, self.learned[:] = [asked, REPLY], []
                turn, ended = {"turn_id": f"turn-stopped-{number:04}", "chat_id": f"chat-stopped-{number:04}"}, {}
                question = f"Read {ADDRESS} and tell me how python lists work"
                thread = threading.Thread(target=lambda: ended.update(text=text_of(self.spoken(question, **turn))), daemon=True)
                thread.start()
                self.assertTrue(self.site.asked.wait(HANG_SECONDS))
                started = time.monotonic()
                self.request("POST", f"/v1/chat/turns/{turn['turn_id']}/stop", body={"chat_id": turn["chat_id"]})
                thread.join(HANG_SECONDS * 2)
                self.assertLess(time.monotonic() - started, AT_ONCE_SECONDS)
                self.assertEqual(ended, {"text": agent_loop.USER_STOPPED_ANSWER})
                self.assertTrue(self.site.hung_up.wait(AT_ONCE_SECONDS))
                self.assertEqual((self.kept(), self.learned), ([], []))
                [record] = turn_records.records.items.values()
                self.assertNotIn(LATE, json.dumps([vars(step) for step in record.steps], default=str))
                self.engine.replies = [REPLY]
                self.spoken("How does a python list work?", chat_id=turn["chat_id"], turn_id=f"turn-after-{number:04}")
                self.assertNotIn(LATE, json.dumps(self.engine.bodies))
                turn_records.records.clear()
                for file in self.folder.glob("*.jsonl"):
                    file.unlink()


if __name__ == "__main__":
    unittest.main()
