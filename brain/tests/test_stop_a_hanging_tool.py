import contextlib
import sys
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import calendar_feed  # noqa: E402
import connections  # noqa: E402
import docs_reading  # noqa: E402
import fact_check  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import reading_tools  # noqa: E402
import research  # noqa: E402
import turn_trace  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

SOON_SECONDS = 3.0
LONG_SECONDS = 6.0
LOOK_UPS = ("research__web_search", "workspace__gmail_search", "workspace__gmail_unread", "workspace__gmail_read",
            "workspace__read_file", "homelab__proxmox_status", "homelab__service_status", "homelab__pufferpanel_servers")


class AHangingHub(unittest.TestCase):
    def setUp(self):
        self.asked, self.may_answer = threading.Event(), threading.Event()
        asked, may_answer = self.asked, self.may_answer

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                asked.set()
                may_answer.wait(LONG_SECONDS)
                body = b'"Found it."'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                with contextlib.suppress(ConnectionError):
                    self.wfile.write(body)

            def log_message(self, *_):
                return None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.may_answer.set)
        self.hub = connections.ToolHub()
        address = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.hub.routes = {name: f"{address}/{name}" for name in (*LOOK_UPS, "workspace__gmail_send", "workspace__write_file")}
        self.enterContext(unittest.mock.patch.object(connections, "HUB_URL", address))
        self.trace = turn_trace.TurnTrace()

    def called(self, name):
        ended = {}

        def work():
            with turn_trace.tracing(self.trace):
                try:
                    ended["result"] = self.hub.call(name, {"query": "lists"})
                except turn_trace.StoppedByTheUser:
                    ended["stopped"] = True
        thread = threading.Thread(target=leak_guard.carrying(work), daemon=True)
        thread.start()
        self.assertTrue(self.asked.wait(SOON_SECONDS))
        return thread, ended

    def test_a_stop_ends_the_wait_for_a_look_up_at_once(self):
        thread, ended = self.called("research__web_search")
        started = time.monotonic()
        self.trace.cancel()
        thread.join(SOON_SECONDS)
        self.assertEqual(ended, {"stopped": True})
        self.assertLess(time.monotonic() - started, SOON_SECONDS)
        self.assertEqual(self.trace.hang_ups, [])

    def test_a_stop_ends_the_wait_for_mail_servers_and_files_too(self):
        for name in LOOK_UPS:
            with self.subTest(name=name):
                self.trace = turn_trace.TurnTrace()
                self.asked.clear()
                thread, ended = self.called(name)
                self.trace.cancel()
                thread.join(SOON_SECONDS / 3)
                self.assertEqual(ended, {"stopped": True})

    def test_a_file_that_is_being_written_is_waited_for(self):
        thread, ended = self.called("workspace__write_file")
        self.trace.cancel()
        thread.join(0.3)
        self.assertEqual(ended, {})

    def test_a_tool_that_changes_something_is_waited_for_so_its_outcome_is_known(self):
        thread, ended = self.called("workspace__gmail_send")
        self.trace.cancel()
        thread.join(0.3)
        self.assertEqual(ended, {})
        self.may_answer.set()
        thread.join(SOON_SECONDS)
        self.assertEqual(ended, {"result": "Found it."})

    def test_a_look_up_that_answers_leaves_nothing_behind(self):
        self.may_answer.set()
        thread, ended = self.called("research__web_search")
        thread.join(SOON_SECONDS)
        self.assertEqual(ended, {"result": "Found it."})
        self.assertEqual(self.trace.hang_ups, [])


ROW = {"lookups": [{"pattern": "servers", "tool": "homelab__proxmox_status"}, {"pattern": "calendar", "tool": "calendar_events"}],
       "model": "nova-27b:latest"}
ASKED = "Check my servers and my calendar"


class AStopEndsTheWholeRow(unittest.TestCase):
    def setUp(self):
        self.trace = turn_trace.TurnTrace()
        self.enterContext(turn_trace.tracing(self.trace))

    def test_a_stopped_look_up_is_not_followed_by_the_next_one(self):
        with unittest.mock.patch.object(connections.hub, "call", side_effect=turn_trace.StoppedByTheUser()), \
                unittest.mock.patch.object(native_calls, "run_native") as next_one:
            with self.assertRaises(turn_trace.StoppedByTheUser):
                native_calls.look_up_first(ROW, ASKED)
        next_one.assert_not_called()

    def test_a_look_up_that_came_back_after_the_stop_is_not_followed_either(self):
        for ends in (lambda: "Host pve: online", lambda: self.fail_with(OSError("down"))):
            self.trace.stopped = False
            with unittest.mock.patch.object(connections.hub, "call", side_effect=lambda *_: (self.trace.cancel(), ends())[1]), \
                    unittest.mock.patch.object(native_calls, "run_native") as next_one:
                with self.assertRaises(turn_trace.StoppedByTheUser):
                    native_calls.look_up_first(ROW, ASKED)
            next_one.assert_not_called()

    def fail_with(self, error):
        raise error

    def test_a_failed_look_up_without_a_stop_is_still_followed_by_the_next(self):
        with unittest.mock.patch.object(connections.hub, "call", side_effect=OSError("down")), \
                unittest.mock.patch.object(native_calls, "run_native", return_value=("Calendar for today. #1", None)) as next_one:
            self.assertEqual(native_calls.look_up_first(ROW, ASKED).used, ["calendar_events"])
        next_one.assert_called_once()

    def test_a_stop_before_the_top_page_leaves_it_unread(self):
        self.trace.cancel()
        with unittest.mock.patch.object(docs_reading, "read_top_page") as read, self.assertRaises(turn_trace.StoppedByTheUser):
            native_calls.top_page_for("1. Lists", "lists")
        read.assert_not_called()

    def test_research_and_the_fact_search_pass_a_stop_on(self):
        def stopped(*_args, **_named):
            raise turn_trace.StoppedByTheUser()
        with self.assertRaises(turn_trace.StoppedByTheUser):
            research.read_page("https://one.example/", stopped)
        with unittest.mock.patch.object(connections.hub, "call", side_effect=stopped), \
                self.assertRaises(turn_trace.StoppedByTheUser):
            fact_check.search("lists", SOON_SECONDS)

    def test_a_hanging_calendar_or_file_of_the_brains_own_ends_with_the_stop(self):
        for place, function, name in ((calendar_feed, "events", "calendar_events"), (reading_tools, "stored_file", "read_attached_file")):
            with self.subTest(name=name):
                self.trace = turn_trace.TurnTrace()
                hangs, may_go_on = threading.Event(), threading.Event()
                self.addCleanup(may_go_on.set)

                def hanging(*_args):
                    hangs.set()
                    may_go_on.wait(LONG_SECONDS)
                    raise ValueError("too late")
                with unittest.mock.patch.object(place, function, side_effect=hanging), turn_trace.tracing(self.trace):
                    threading.Thread(target=lambda: (hangs.wait(SOON_SECONDS), self.trace.cancel()), daemon=True).start()
                    started = time.monotonic()
                    with self.assertRaises(turn_trace.StoppedByTheUser):
                        native_calls.run_native(name, {"file_id": "x"}, {}, False, None)
                self.assertLess(time.monotonic() - started, SOON_SECONDS)
                self.assertEqual(self.trace.hang_ups, [])

    def test_work_that_ends_by_itself_gives_its_result_or_its_error(self):
        self.assertEqual(turn_trace.ended_by_a_stop(lambda: 7), 7)
        with self.assertRaises(OSError):
            turn_trace.ended_by_a_stop(lambda: self.fail_with(OSError("down")))
        self.assertEqual(self.trace.hang_ups, [])


if __name__ == "__main__":
    unittest.main()
