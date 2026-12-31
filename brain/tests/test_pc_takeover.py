import contextlib
import contextvars
import http.client
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from pc_world import KEY, SCREEN, WAIT_SECONDS, PcWorld, in_the_background, patched  # noqa: E402
from watched_calls import setUpModule  # noqa: E402, F401

import agent_loop  # noqa: E402
import app_actions  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import pc_pause  # noqa: E402
import pc_screen  # noqa: E402
import pc_takeover  # noqa: E402
import pc_watch  # noqa: E402
import sharing  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import turn_trace  # noqa: E402
from api_support import ApiError  # noqa: E402

TYPED = "correct horse battery staple"
ARGUMENTS = {"path": "~/Pictures/cat.jpg", "title": "t", "content": "c", "format": "pdf", "seconds": 5}
BRAIN = Path(brain.__file__).resolve().parent
ASKS_FOR_REAL = connections.http_json
IDLE_LIMIT, MOST_OVER_THE_LIMIT = 1, 2
DEEPER_THAN_PYTHON_READS = 200_000


class WhoMayWatch(PcWorld):
    def test_it_is_off_until_the_owner_switches_it_on(self):
        self.assertEqual(json.loads((BRAIN / "brain.json").read_text(encoding="utf-8"))["pc_takeover"], {"enabled": False})
        for setting in (None, {}, {"enabled": "yes"}, {"enabled": 1}, True, {"enabled": False}):
            with self.subTest(setting=setting):
                self.config = {"pc_takeover": setting}
                self.assertEqual(self.call(self.phone, "POST", "/tickets", {})[0], 403)
                self.assertFalse(self.state()["enabled"])
        self.assertEqual(self.desktop.commands, [])

    def test_a_device_without_remote_control_sees_who_holds_it_and_nothing_else(self):
        reader, _ = self.linked("Old tablet", may_control=False)
        self.holding()
        for method, path in (("POST", "/tickets"), ("POST", "/sessions"), ("GET", "/frame"), ("POST", "/take"), ("POST", "/input"),
                             ("POST", "/hand-back")):
            with self.subTest(path=path):
                self.assertEqual(self.call(reader, method, path, {} if method == "POST" else None)[0], 403)
        seen = self.state(reader)
        self.assertEqual((seen["state"], seen["holder"], seen["here"]), ("held", "Pixel 9", False))

    def test_the_room_and_strangers_get_nothing(self):
        with unittest.mock.patch.object(brain, "is_room_key", side_effect=lambda sent: sent == "Bearer room"), \
                unittest.mock.patch.object(brain.room, "admit"):
            self.assertEqual(self.call("room", "GET", "")[0], 403)
            self.assertEqual(self.call("room", "POST", "/tickets", {})[0], 403)
        self.assertEqual(self.call("nobody", "GET", "")[0], 401)

    def test_the_main_key_has_to_say_which_device_it_is(self):
        self.assertEqual(self.call(KEY, "POST", "/tickets", {})[0], 400)
        self.assertEqual(self.call(KEY, "POST", "/tickets", {"via": "toaster"})[0], 400)
        self.assertEqual(self.call(KEY, "POST", "/tickets", {"via": "iphone"})[0], 201)

    def test_another_website_is_refused_everywhere(self):
        session = self.opened()
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Sec-Fetch-Site": "same-site"}):
            for method, path in (("GET", ""), ("GET", "/frame"), ("POST", "/tickets"), ("POST", "/take"), ("POST", "/hand-back")):
                with self.subTest(headers=headers, path=path):
                    self.assertEqual(self.call(self.phone, method, path, {} if method == "POST" else None, session, headers)[0], 403)
        self.assertTrue(self.desk.is_free())
        host, port = self.server.server_address
        own = {"Origin": f"http://{host}:{port}", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.call(self.phone, "GET", "", headers=own)[0], 200)

    def test_a_ticket_works_once_for_one_device_and_not_for_long(self):
        used = self.ticket()
        self.assertEqual(self.call(self.phone, "POST", "/sessions", {"ticket": used})[0], 201)
        self.assertEqual(self.call(self.phone, "POST", "/sessions", {"ticket": used})[0], 403)
        stolen = self.ticket()
        self.assertEqual(self.call(self.tablet, "POST", "/sessions", {"ticket": stolen})[0], 403)
        late = self.ticket()
        self.clock.now += pc_watch.TICKET_SECONDS + 1
        self.assertEqual(self.call(self.phone, "POST", "/sessions", {"ticket": late})[0], 403)
        for wrong in (None, "", 5, ["x"], "x" * 43):
            self.assertEqual(self.call(self.phone, "POST", "/sessions", {"ticket": wrong})[0], 403)

    def test_a_ticket_is_no_use_to_another_device_with_the_same_key(self):
        made = self.call(KEY, "POST", "/tickets", {"via": "iphone"})[1]["ticket"]
        self.assertEqual(self.call(KEY, "POST", "/sessions", {"ticket": made, "via": "web"})[0], 403)

    def test_a_ticket_is_no_use_to_the_same_device_with_another_key(self):
        device = pc_watch.device_presence.Device(f"device:{self.phone_id}", "Pixel 9")
        made = self.watch.ticket(device, pc_watch.hashed("one"))["ticket"]
        with self.assertRaises(ApiError) as refused:
            self.watch.open(made, device, pc_watch.hashed("another"))
        self.assertEqual(refused.exception.status, 403)

    def test_only_so_many_tickets_and_views_at_once(self):
        with unittest.mock.patch.object(pc_watch, "MOST_TICKETS", 1):
            made = self.ticket()
            self.assertEqual(self.call(self.tablet, "POST", "/tickets", {})[0], 429)
        with unittest.mock.patch.object(pc_watch, "MOST_SESSIONS", 1):
            self.assertEqual(self.call(self.phone, "POST", "/sessions", {"ticket": made})[0], 201)
            self.assertEqual(self.call(self.tablet, "POST", "/sessions", {"ticket": self.ticket(self.tablet)})[0], 429)

    def test_a_session_is_no_use_to_another_device(self):
        session = self.holding()
        for method, path in (("GET", "/frame"), ("POST", "/input"), ("POST", "/release"), ("POST", "/leave")):
            with self.subTest(path=path):
                self.assertEqual(self.call(self.tablet, method, path, {} if method == "POST" else None, session)[0], 410)
        self.assertEqual(self.state()["state"], "held")

    def test_a_removed_device_loses_the_pc_at_once(self):
        session = self.holding()
        self.act(session, 1, {"type": "key_down", "key": "shift"})
        brain.remove_device(self.phone_id)
        self.assertEqual(self.raw(self.phone, "GET", "/frame", session=session)[0], 401)
        self.assertEqual((self.state(self.tablet)["state"], self.desktop.held), ("paused", set()))

    def test_a_device_removed_while_it_asks_for_the_pc_does_not_get_it(self):
        session = self.opened()
        with unittest.mock.patch.object(self.desk, "is_held_by", side_effect=lambda _: brain.remove_device(self.phone_id) is None):
            self.call(self.phone, "POST", "/take", {}, session)
        self.assertEqual(self.desk.now()[:2], ("free", None))
        self.assertEqual(self.call(self.tablet, "POST", "/take", {}, self.opened(self.tablet))[1]["state"], "held")

    def test_a_picture_is_not_sent_to_a_device_removed_while_it_was_made(self):
        session = self.opened()
        with unittest.mock.patch.object(pc_screen, "picture", side_effect=lambda *_: brain.remove_device(self.phone_id) and b"\xff\xd8"):
            self.assertEqual(self.raw(self.phone, "GET", "/frame", session=session)[0], 401)


class Watching(PcWorld):
    def test_a_picture_comes_back_and_only_when_it_changed(self):
        session = self.opened()
        self.assertEqual(self.raw(self.phone, "GET", "/frame", session=session), (200, self.desktop.shown))
        mark = self.watch.picture(self.watch.sessions[session], "").mark
        self.assertEqual(self.raw(self.phone, "GET", f"/frame?after={mark}", session=session), (204, b""))
        self.desktop.shown = b"\xff\xd8 second picture"
        self.assertEqual(self.raw(self.phone, "GET", f"/frame?after={mark}", session=session), (200, self.desktop.shown))

    def seconds_for(self, pictures):
        session = self.watch.sessions[self.opened()]
        began = self.clock.now
        for _ in range(pictures):
            self.watch.picture(session, "")
        return self.clock.now - began

    def test_no_more_than_a_few_pictures_a_second(self):
        self.assertGreaterEqual(self.seconds_for(10), 9 / pc_screen.FRAMES_PER_SECOND - 0.001)

    def test_big_pictures_come_slower_so_the_line_stays_free(self):
        self.desktop.shown = b"\xff\xd8" + bytes(1_000_000)
        self.assertLessEqual(4 * len(self.desktop.shown) / self.seconds_for(5), pc_watch.MOST_BYTES_PER_SECOND * 1.01)

    def test_a_picture_that_is_far_too_big_is_not_passed_on(self):
        self.desktop.shown = b"\xff\xd8" + bytes(pc_screen.MOST_FRAME_BYTES)
        self.assertEqual(self.raw(self.phone, "GET", "/frame", session=self.opened())[0], 502)

    def test_a_picture_is_never_a_file_on_the_pc(self):
        self.raw(self.phone, "GET", "/frame", session=self.opened())
        self.assertNotIn(sharing.SCREENSHOT_FILE, " ".join(self.desktop.commands))
        self.assertTrue(self.desktop.commands[-1].endswith("mjpeg -"))

    def test_a_view_nobody_looks_at_ends(self):
        session = self.opened()
        self.clock.now += pc_watch.WATCHING_SECONDS + 1
        self.assertEqual(self.raw(self.phone, "GET", "/frame", session=session)[0], 410)

    def test_a_pc_that_does_not_answer_is_said_plainly(self):
        session = self.opened()
        self.desktop.is_reached = False
        self.assertEqual(self.call(self.phone, "GET", "/frame", session=session)[0], 502)

    def test_watching_leaves_arty_free_to_work(self):
        self.raw(self.phone, "GET", "/frame", session=self.opened())
        self.assertTrue(self.desk.is_free())


class TakingOver(PcWorld):
    def test_every_device_sees_who_has_it(self):
        before, waiting = self.state(self.tablet)["seen"], []
        thread = in_the_background(lambda: waiting.append(self.call(self.tablet, "GET", f"?seen={before}&wait=5")[1]))
        self.holding()
        thread.join(WAIT_SECONDS)
        self.assertIn(waiting[0]["state"], ("taking", "held"))
        self.assertEqual(waiting[0]["holder"], "Pixel 9")
        self.assertEqual((self.state()["here"], self.state(self.tablet)["here"]), (True, False))
        self.assertEqual(self.titles(), [pc_watch.HAS_IT_TITLE])

    def refused_elsewhere(self):
        refused = []

        def reach():
            with pc_takeover.scope():
                try:
                    pc_takeover.touch()
                except pc_takeover.PcNotFree as error:
                    refused.append(str(error))
        in_the_background(reach).join(WAIT_SECONDS)
        return refused

    def test_it_waits_for_the_step_that_is_running(self):
        session = self.opened()
        with pc_takeover.scope():
            pc_takeover.touch()
            self.assertEqual(self.call(self.phone, "POST", "/take", {}, session)[1]["state"], "taking")
            self.assertEqual(self.act(session, 1, {"type": "click"})[0], 409)
            self.assertEqual(self.refused_elsewhere(), [pc_takeover.HELD_NOW])
            self.assertFalse(self.desk.grant(session))
        self.assertEqual(self.call(self.phone, "POST", "/take", {}, session)[1]["state"], "held")

    def test_one_holder_at_a_time(self):
        self.holding()
        other = self.opened(self.tablet)
        status, answer = self.call(self.tablet, "POST", "/take", {}, other)
        self.assertEqual(status, 409)
        self.assertIn("Pixel 9", answer["error"]["message"])
        self.assertEqual(self.call(self.tablet, "POST", "/hand-back", {})[0], 409)
        self.assertEqual(self.act(other, 1, {"type": "click"}, key=self.tablet)[0], 409)
        self.assertEqual(self.state()["holder"], "Pixel 9")

    def test_nobody_types_without_taking_over(self):
        session = self.opened()
        self.assertEqual(self.act(session, 1, {"type": "text", "text": TYPED})[0], 409)
        self.assertEqual(self.desktop.typed, "")

    def test_the_owner_moves_clicks_and_types(self):
        session = self.holding()
        self.desktop.fed.clear()
        events = [{"type": "move", "x": 0.5, "y": 0.5}, {"type": "click", "x": 1, "y": 1, "double": True},
                  {"type": "text", "text": TYPED}, {"type": "key", "keys": ["ctrl", "s"]}, {"type": "scroll", "direction": "down", "amount": 3}]
        self.assertEqual(self.act(session, 1, *events), (200, {"done": True}))
        self.assertEqual(self.desktop.fed, ["mousemove 1000 500\nmousemove 1999 999\nclick --repeat 2 --delay 80 1\n", TYPED,
                                            "key --delay 20 Control_L+s\nclick --repeat 3 --delay 20 5\n"])

    def test_nothing_the_owner_does_is_a_step_that_a_take_over_ends(self):
        session = self.holding()
        self.raw(self.phone, "GET", "/frame", session=session)
        self.act(session, 1, {"type": "click"})
        for part in ("x11grab", "xdotool -", pc_screen.END_WHAT_ARTY_RUNS):
            with self.subTest(part=part[:20]):
                self.assertTrue([command for command in self.desktop.commands if part in command])
                self.assertEqual([command for command in self.desktop.steps if part in command], [])

    def test_a_batch_sent_twice_is_done_once(self):
        session = self.holding()
        self.act(session, 2, {"type": "text", "text": "a"})
        self.assertEqual(self.act(session, 2, {"type": "text", "text": "a"}), (200, {"done": False}))
        self.assertEqual(self.act(session, 1, {"type": "text", "text": "b"}), (200, {"done": False}))
        self.assertEqual(self.desktop.typed, "a")

    def test_steps_that_make_no_sense_are_refused_whole(self):
        session = self.holding()
        self.desktop.fed.clear()
        wrong = ([], "x", [5], [{"type": "exec"}], [{"type": "key", "keys": ["a\nkeydown b"]}], [{"type": "key", "keys": []}],
                 [{"type": "move", "x": 2, "y": 0}], [{"type": "move", "x": float("nan"), "y": 0}], [{"type": "move", "x": 0.5}],
                 [{"type": "move", "x": 10 ** 400, "y": 0}], [{"type": "move", "x": 0, "y": -10 ** 400}], [{"type": "move", "x": float("inf"), "y": 0}],
                 [{"type": "click", "button": "4; rm"}], [{"type": "text", "text": ""}], [{"type": "text", "text": "a\x1b[0m"}],
                 [{"type": "text", "text": "x" * 501}], [{"type": "scroll", "direction": "down", "amount": 99}],
                 [{"type": "click"}] * 65, [{"type": "text", "text": "ok"}, {"type": "exec"}])
        for events in wrong:
            with self.subTest(events=str(events)[:60]):
                self.assertEqual(self.call(self.phone, "POST", "/input", {"n": 1, "events": events}, session)[0], 400)
        for number in (0, -1, True, "1", None):
            self.assertEqual(self.act(session, number, {"type": "click"})[0], 400)
        self.assertEqual(self.desktop.fed, [])

    def test_a_send_that_was_still_waiting_is_dropped_and_named(self):
        held = unittest.mock.Mock(summary="email to Sam", limits=turn_limits.UNLIMITED)
        with unittest.mock.patch.object(held_actions.holding, "undo", return_value=([held], [])):
            self.holding()
        self.assertIn("email to Sam", self.sent.call_args_list[0].args[1])

    def assert_dropped_without_its_name(self, limits, is_mentioned):
        held = unittest.mock.Mock(summary="email to Sam", limits=limits)
        with unittest.mock.patch.object(held_actions.holding, "undo", return_value=([held], [])) as undone:
            self.holding()
        undone.assert_called_once_with()
        told = self.sent.call_args_list[0].args[1]
        self.assertNotIn("Sam", told)
        self.assertEqual(pc_watch.STOPPED_UNNAMED in told, is_mentioned)

    def test_what_waited_in_a_private_chat_is_dropped_and_told_without_its_name(self):
        self.assert_dropped_without_its_name(turn_limits.Limits(private=True), True)

    def test_what_waited_in_a_practice_chat_is_dropped_and_not_told(self):
        self.assert_dropped_without_its_name(turn_limits.Limits(test="practice"), False)

    def test_what_arty_left_running_stops_before_the_owner_starts(self):
        self.holding()
        self.assertIn(pc_screen.STOP_WHAT_ARTY_LEFT, self.desktop.commands)
        self.assertIn("keyup Control_L\n", "".join(self.desktop.fed))
        self.assertIn("mouseup 1\n", "".join(self.desktop.fed))

    def test_a_pc_that_cannot_be_tidied_is_not_handed_over(self):
        session = self.opened()
        self.desktop.is_reached = False
        self.assertEqual(self.call(self.phone, "POST", "/take", {}, session)[0], 502)
        self.assertEqual(self.act(session, 1, {"type": "click"})[0], 409)
        self.assertFalse(self.desk.is_free())


class AStepThatOutlivesItsTurn(PcWorld):
    def setUp(self):
        super().setUp()
        self.is_step_over, self.began = threading.Event(), threading.Event()
        self.addCleanup(self.is_step_over.set)
        self.ask_the_hub.side_effect = self.hub_answer
        self.hub = connections.ToolHub()
        self.hub.routes = {"workspace__browser_open": "open", "workspace__click": "click"}

    def hub_answer(self, url, **named):
        if url == connections.ASKS_THE_DESKTOP_SERVER:
            if not self.is_step_over.is_set():
                raise TimeoutError("busy")
            return "2000 1000"
        self.began.set()
        self.is_step_over.wait(WAIT_SECONDS)
        return "done"

    def asked_to_take(self, session):
        status, answer = self.call(self.phone, "POST", "/take", {}, session)
        self.assertEqual(status, 200, answer)
        return answer["state"]

    def times_ended(self):
        return self.desktop.commands.count(pc_screen.END_WHAT_ARTY_RUNS)

    def stopped_in_mid_step(self):
        trace, ended = turn_trace.TurnTrace(), []

        def turn():
            with turn_trace.tracing(trace):
                try:
                    self.hub.call("workspace__browser_open", {"url": "https://one.example/"})
                except turn_trace.StoppedByTheUser:
                    ended.append("stopped")
        thread = in_the_background(leak_guard.carrying(turn))
        self.assertTrue(self.began.wait(WAIT_SECONDS))
        trace.cancel()
        thread.join(WAIT_SECONDS)
        self.assertEqual(ended, ["stopped"])

    def test_after_a_stop_the_owner_waits_for_the_step_that_goes_on(self):
        self.desk.may_run_on = False
        session = self.opened()
        self.stopped_in_mid_step()
        self.assertEqual(self.asked_to_take(session), "taking")
        self.assertEqual(self.act(session, 1, {"type": "click"})[0], 409)
        self.is_step_over.set()
        self.assertEqual((self.asked_to_take(session), self.times_ended()), ("held", 1))

    def test_a_step_whose_answer_was_lost_may_go_on_too(self):
        for error, is_lost in ((TimeoutError("slow"), True), (urllib.error.URLError("gone"), True), (ConnectionResetError(), True),
                               (urllib.error.HTTPError("u", 504, "slow", {}, None), True),
                               (urllib.error.HTTPError("u", 422, "wrong", {}, None), False)):
            with self.subTest(error=repr(error)):
                self.desk.may_run_on = False
                self.ask_the_hub.side_effect = error
                with contextlib.suppress(OSError):
                    self.hub.call("workspace__click", {"x": 1, "y": 1})
                self.assertEqual(self.desk.may_run_on, is_lost)

    def test_a_restart_in_mid_step_waits_for_it_as_well(self):
        session = self.opened()
        self.assertEqual(self.asked_to_take(session), "taking")
        self.assertEqual(self.asked_to_take(session), "taking")
        self.assertEqual(self.times_ended(), 0)
        self.is_step_over.set()
        self.assertEqual(self.asked_to_take(session), "held")
        self.assertFalse(self.desk.may_run_on)

    def test_a_step_that_takes_too_long_is_ended_on_the_pc(self):
        session = self.opened()
        for may_run_on, place in ((False, pc_takeover.Scope()), (True, None)):
            with self.subTest(may_run_on=may_run_on):
                self.desktop.commands.clear()
                self.is_step_over.clear()
                self.desk.may_run_on = may_run_on
                if place:
                    self.desk.enter(place)
                self.assertEqual((self.asked_to_take(session), self.times_ended()), ("taking", 0))
                self.watch.sessions[session].heard = self.clock.now = self.clock.now + pc_watch.LONGEST_STEP_SECONDS
                self.assertEqual((self.asked_to_take(session), self.times_ended()), ("taking", 1))
                self.is_step_over.set()
                if place:
                    self.desk.leave(place)
                self.assertEqual(self.asked_to_take(session), "held")
                self.call(self.phone, "POST", "/hand-back", {})

    def test_what_is_still_running_is_ended_before_anyone_gets_the_pc(self):
        self.is_step_over.set()
        session, plain = self.opened(), self.desktop.ssh
        with unittest.mock.patch.object(sharing.remote, "ssh", side_effect=lambda command, *rest, **named: (
                (1, b"") if command == pc_screen.END_WHAT_ARTY_RUNS else plain(command, *rest, **named))):
            self.assertEqual(self.call(self.phone, "POST", "/take", {}, session)[0], 502)
        self.assertEqual(self.state()["state"], "taking")

    def test_when_the_desktop_server_counts_as_idle(self):
        for error, is_idle in ((None, True), (urllib.error.HTTPError("u", 503, "not running", {}, None), True),
                               (urllib.error.URLError(ConnectionRefusedError()), True), (urllib.error.URLError(TimeoutError()), False),
                               (TimeoutError(), False), (ConnectionResetError(), False), (http.client.IncompleteRead(b""), False)):
            with self.subTest(error=repr(error)):
                self.ask_the_hub.side_effect = error
                self.assertEqual(connections.busy_desktop_server(1) is None, is_idle)

    def test_the_server_that_fetches_files_is_asked_as_well(self):
        def busy_fetching(url, **named):
            if url.endswith("/homelab/nextcloud_get"):
                raise TimeoutError("busy")
            return SCREEN
        self.ask_the_hub.side_effect = busy_fetching
        self.assertEqual(self.asked_to_take(self.opened()), "taking")
        self.assertEqual(self.ask_the_hub.call_args.kwargs["body"], {})

    def test_the_question_carries_the_mark_of_a_test(self):
        marks = []
        self.ask_the_hub.side_effect = lambda *_, **named: marks.append(turn_limits.test_mark())
        with turn_limits.for_turn(turn_limits.Limits(test="x~0")):
            self.assertIsNone(connections.busy_desktop_server(WAIT_SECONDS))
        self.assertEqual(marks, ["x~0", "x~0"])

    def test_a_mistake_in_asking_is_not_taken_for_a_busy_server(self):
        self.ask_the_hub.side_effect = AttributeError("a mistake")
        self.assertRaises(AttributeError, connections.busy_desktop_server, WAIT_SECONDS)

    def test_nobody_is_asked_when_no_step_can_be_running(self):
        self.desk.may_run_on = False
        self.ask_the_hub.side_effect = AssertionError("nothing to ask")
        self.assertEqual(self.asked_to_take(self.opened()), "held")

    def test_only_a_lost_step_there_counts_and_a_garbled_answer_is_a_lost_one(self):
        self.hub.routes["research__web_search"] = "search"
        for name, error, is_lost in (("research__web_search", TimeoutError("slow"), False),
                                     ("workspace__click", http.client.IncompleteRead(b""), True)):
            with self.subTest(name=name):
                self.desk.may_run_on = False
                self.ask_the_hub.side_effect = error
                with contextlib.suppress(OSError, http.client.HTTPException):
                    self.hub.call(name, {})
                self.assertEqual(self.desk.may_run_on, is_lost)

    def meanwhile(self, happens, is_idle):
        def answer(url, **named):
            if not is_first.acquire(blocking=False):
                return SCREEN
            happens()
            if not is_idle:
                raise TimeoutError("busy")
            return SCREEN
        is_first = threading.Lock()
        self.ask_the_hub.side_effect = answer

    def handed_back_and_a_new_step(self):
        self.assertEqual(self.call(self.phone, "POST", "/hand-back", {})[1]["state"], "free")
        self.desk.enter(pc_takeover.Scope())
        self.desktop.commands.clear()

    def test_a_hand_back_meanwhile_leaves_the_new_step_alone(self):
        for is_idle in (True, False):
            with self.subTest(is_idle=is_idle):
                self.desk.may_run_on, self.desk.running, self.ask_the_hub.side_effect = True, 0, self.hub_answer
                session = self.opened()
                if not is_idle:
                    self.asked_to_take(session)
                    self.watch.sessions[session].heard = self.clock.now = self.clock.now + pc_watch.LONGEST_STEP_SECONDS
                self.meanwhile(self.handed_back_and_a_new_step, is_idle)
                self.assertEqual(self.asked_to_take(session), "free")
                self.assertEqual(self.desktop.commands, [])

    def test_a_take_from_before_a_hand_back_does_not_count_for_the_next_one(self):
        session = self.opened()

        def handed_back_and_asked_again():
            self.handed_back_and_a_new_step()
            self.watch.ask_for(self.watch.sessions[session])
        self.meanwhile(handed_back_and_asked_again, is_idle=True)
        self.assertEqual((self.asked_to_take(session), self.desktop.commands), ("taking", []))

    def test_a_device_that_left_meanwhile_ends_nothing(self):
        session = self.opened()
        self.meanwhile(lambda: self.call(self.phone, "POST", "/leave", {}, session), is_idle=True)
        self.assertEqual((self.asked_to_take(session), self.times_ended()), ("paused", 0))

    def test_another_device_that_took_over_meanwhile_keeps_its_keys(self):
        session, other = self.opened(), self.opened(self.tablet)

        def the_tablet_takes_over():
            self.call(self.phone, "POST", "/hand-back", {})
            self.assertEqual(self.call(self.tablet, "POST", "/take", {}, other)[1]["state"], "held")
            self.act(other, 1, {"type": "key_down", "key": "shift"}, key=self.tablet)
        self.meanwhile(the_tablet_takes_over, is_idle=True)
        self.assertEqual(self.asked_to_take(session), "held")
        self.assertEqual((self.desktop.held, self.state()["holder"], self.times_ended()), ({"Shift_L"}, "Tablet", 1))

    def test_nobody_hands_it_back_while_what_waited_is_being_dropped(self):
        self.desk.may_run_on, states = False, []

        def undone():
            in_the_background(lambda: self.call(self.phone, "POST", "/hand-back", {})).join(0.3)
            states.append(self.desk.now()[0])
            return [], []
        with unittest.mock.patch.object(held_actions.holding, "undo", side_effect=undone):
            self.asked_to_take(self.opened())
        self.assertEqual(states, ["held"])

    def test_a_device_that_was_refused_waits_as_long_as_any_other(self):
        self.is_step_over.set()
        first, other = self.holding(), self.opened(self.tablet)
        self.assertEqual(self.call(self.tablet, "POST", "/take", {}, other)[0], 409)
        self.call(self.phone, "POST", "/leave", {}, first)
        self.watch.sessions[other].heard = self.clock.now = self.clock.now + pc_watch.LONGEST_STEP_SECONDS
        self.is_step_over.clear()
        self.desk.may_run_on = True
        self.desktop.commands.clear()
        self.assertEqual(self.call(self.tablet, "POST", "/take", {}, other)[1]["state"], "taking")
        self.assertEqual(self.times_ended(), 0)


class AHomelabServerThatDoesNotAnswer(PcWorld):
    def setUp(self):
        super().setUp()
        self.is_over = threading.Event()
        self.ask_the_hub.side_effect = ASKS_FOR_REAL
        patched(self, pc_watch, "SERVER_WAIT_SECONDS", IDLE_LIMIT)
        self.answers("ASKS_THE_DESKTOP_SERVER", self.at_once)

    def answers(self, question, way):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(handler):
                handler.rfile.read(int(handler.headers["Content-Length"]))
                with contextlib.suppress(OSError):
                    way(handler)

            def log_message(handler, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        in_the_background(server.serve_forever)
        for cleanup in (server.server_close, server.shutdown, self.is_over.set):
            self.addCleanup(cleanup)
        patched(self, connections, question, f"http://127.0.0.1:{server.server_address[1]}/x")
        return server

    def at_once(self, handler):
        handler.send_response(200)
        handler.end_headers()
        handler.wfile.write(b"{}")

    def without_sense(self, handler):
        handler.send_response(200)
        handler.end_headers()
        handler.wfile.write(b"<html>")

    def too_deep(self, handler):
        handler.send_response(200)
        handler.end_headers()
        handler.wfile.write(b"[" * DEEPER_THAN_PYTHON_READS)

    def never(self, handler):
        self.is_over.wait(WAIT_SECONDS)

    def after(self, seconds):
        def way(handler):
            self.is_over.wait(seconds)
            self.at_once(handler)
        return way

    def drop_by_drop(self, handler):
        handler.send_response(200)
        handler.end_headers()
        while not self.is_over.wait(IDLE_LIMIT / 6):
            handler.wfile.write(b" ")
            handler.wfile.flush()

    def times_ended(self):
        return self.desktop.commands.count(pc_screen.END_WHAT_ARTY_RUNS)

    def asked_to_take(self, session):
        began = time.monotonic()
        in_time = threading.Timer(WAIT_SECONDS, self.is_over.set)
        in_time.start()
        status, answer = self.call(self.phone, "POST", "/take", {}, session)
        in_time.cancel()
        self.assertEqual(status, 200, answer)
        self.assertLess(time.monotonic() - began, IDLE_LIMIT + MOST_OVER_THE_LIMIT)
        return answer["state"]

    def wait_until_the_limit(self, session):
        self.watch.sessions[session].heard = self.clock.now = self.clock.now + pc_watch.LONGEST_STEP_SECONDS

    def test_at_the_limit_what_runs_is_ended_and_the_owner_gets_the_pc_and_is_told(self):
        for way in (self.never, self.drop_by_drop, self.without_sense, self.too_deep):
            with self.subTest(way=way.__name__):
                self.desktop.commands.clear()
                self.answers("ASKS_THE_SERVER_THAT_FETCHES_FILES", way)
                session = self.opened()
                self.assertEqual((self.asked_to_take(session), self.times_ended()), ("taking", 0))
                self.wait_until_the_limit(session)
                self.assertEqual((self.asked_to_take(session), self.times_ended()), ("held", 1))
                self.assertIn(pc_watch.HOMELAB_WAS_SILENT, self.sent.call_args.args[1])
                self.call(self.phone, "POST", "/hand-back", {})
                self.assertEqual(self.asked_to_take(session), "taking")
                self.call(self.phone, "POST", "/hand-back", {})

    def test_one_that_answers_slowly_but_in_time_is_idle(self):
        self.answers("ASKS_THE_SERVER_THAT_FETCHES_FILES", self.after(IDLE_LIMIT / 3))
        self.assertEqual(self.asked_to_take(self.opened()), "held")
        self.assertNotIn(pc_watch.HOMELAB_WAS_SILENT, self.sent.call_args.args[1])

    def test_one_that_is_gone_is_not_waited_for(self):
        server = self.answers("ASKS_THE_SERVER_THAT_FETCHES_FILES", self.never)
        server.shutdown()
        server.server_close()
        self.assertEqual(self.asked_to_take(self.opened()), "held")
        self.assertNotIn(pc_watch.HOMELAB_WAS_SILENT, self.sent.call_args.args[1])

    def test_a_slow_desktop_server_takes_no_time_from_the_other_one(self):
        self.answers("ASKS_THE_DESKTOP_SERVER", self.after(IDLE_LIMIT * 0.6))
        self.answers("ASKS_THE_SERVER_THAT_FETCHES_FILES", self.after(IDLE_LIMIT * 0.6))
        self.assertEqual(self.asked_to_take(self.opened()), "held")
        self.assertNotIn(pc_watch.HOMELAB_WAS_SILENT, self.sent.call_args.args[1])

    def test_two_servers_that_never_finish_share_one_limit(self):
        for way in (self.never, self.drop_by_drop):
            with self.subTest(way=way.__name__):
                for question in ("ASKS_THE_DESKTOP_SERVER", "ASKS_THE_SERVER_THAT_FETCHES_FILES"):
                    self.answers(question, way)
                began = time.monotonic()
                in_time = threading.Timer(WAIT_SECONDS, self.is_over.set)
                in_time.start()
                self.assertEqual(connections.busy_desktop_server(IDLE_LIMIT), connections.ASKS_THE_DESKTOP_SERVER)
                in_time.cancel()
                self.assertLess(time.monotonic() - began, IDLE_LIMIT * 1.9)

    def test_a_step_that_still_runs_in_the_brain_is_not_passed_over(self):
        self.answers("ASKS_THE_SERVER_THAT_FETCHES_FILES", self.never)
        session, place = self.opened(), pc_takeover.Scope()
        self.desk.enter(place)
        self.asked_to_take(session)
        self.wait_until_the_limit(session)
        self.assertEqual((self.asked_to_take(session), self.times_ended()), ("taking", 1))
        self.desk.leave(place)
        self.assertEqual(self.asked_to_take(session), "held")


STAND_IN_SUDO = '#!/bin/sh\necho "$*" >> "$HOME/through-sudo"\nshift\nexec "$@"\n'
WAITS = "sleep 60"
HAND_THAT_DOES_NOT_LISTEN = """import pathlib, signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
(pathlib.Path.home() / "hand-began").touch()
time.sleep(60)
"""
IN_ITS_OWN_SESSION = 'setsid sh -c "$1" >/dev/null 2>&1 </dev/null & echo $!; wait'


def is_alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rpartition(") ")[2][0] != "Z"
    except FileNotFoundError:
        return False


def until(is_so):
    deadline = time.monotonic() + WAIT_SECONDS
    while not is_so() and time.monotonic() < deadline:
        time.sleep(0.02)
    return is_so()


@unittest.skipUnless(Path("/proc/self/stat").exists() and shutil.which("setsid") and shutil.which("pkill"), "needs Linux")
class WhatEndsAStepOnThePc(unittest.TestCase):
    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.home = Path(kept.name)
        self.agent = self.home / ".local" / "browser-agent"
        (self.agent / "venv" / "bin").mkdir(parents=True)
        (self.agent / "venv" / "bin" / "python").symlink_to(sys.executable)
        (self.agent / "browser_agent.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
        self.stand_in("sudo", STAND_IN_SUDO)
        self.settings = {**os.environ, "PATH": f"{self.home / 'bin'}{os.pathsep}{os.environ['PATH']}", "HOME": str(self.home)}

    def stand_in(self, name, script):
        (self.home / "bin").mkdir(exist_ok=True)
        (self.home / "bin" / name).write_text(script, encoding="utf-8")
        (self.home / "bin" / name).chmod(0o755)

    def waits_under_the_name(self, name):
        shutil.copy(shutil.which("bash"), self.home / "bin" / name)
        self.stand_in("60", f"{WAITS}\ntrue\n")

    def owners(self, command):
        door = subprocess.Popen(["sshd: ai@notty", "-c", IN_ITS_OWN_SESSION, "sshd", command], executable=shutil.which("sh"),
                                env=self.settings, stdout=subprocess.PIPE, text=True)
        session = int(door.stdout.readline())
        self.addCleanup(door.stdout.close)
        self.addCleanup(door.wait)
        self.addCleanup(subprocess.run, ["pkill", "-KILL", "-s", str(session)])
        return session

    def steps(self, command=WAITS, first="true"):
        session = self.owners(sharing.remote.marked(f"{first}; touch ~/began; {command}"))
        self.assertTrue(until((self.home / "began").exists))
        (self.home / "began").unlink()
        return session

    def run_it(self, script=pc_screen.END_WHAT_ARTY_RUNS):
        return subprocess.run([shutil.which("sh"), "-c", script], env=self.settings, timeout=30, start_new_session=True).returncode

    def test_only_the_step_and_the_hand_of_the_browser_are_ended(self):
        agent = f"{self.agent}/browser_agent.py"
        hand, editor = self.owners(f"exec {self.agent}/venv/bin/python {agent}"), self.owners(f"exec tail -f {agent}")
        owners, step = self.owners(WAITS), self.steps(f"sh -c '{WAITS}; true'; true")
        self.assertTrue(until(lambda: b"venv" in Path(f"/proc/{hand}/cmdline").read_bytes()))
        self.assertEqual(self.run_it(), 0)
        self.assertEqual([is_alive(pid) for pid in (step, hand, editor, owners)], [False, False, True, True])
        self.assertNotEqual(subprocess.run(["pgrep", "-s", str(step), "sleep"], stdout=subprocess.DEVNULL).returncode, 0)

    def test_nothing_is_touched_when_no_step_runs(self):
        self.steps("true")
        hand, owners = self.owners(f"exec {self.agent}/venv/bin/python {self.agent}/browser_agent.py"), self.owners(WAITS)
        self.assertEqual((self.run_it(), is_alive(hand), is_alive(owners)), (0, True, True))
        self.assertFalse((self.home / "through-sudo").exists())

    def test_a_mark_does_not_pass_to_who_gets_the_same_number_later(self):
        owners = self.owners(WAITS)
        self.steps()
        (self.home / ".local/state/arty-steps" / f"{owners}.1").touch()
        self.assertEqual((self.run_it(), self.run_it(pc_screen.STOP_WHAT_ARTY_LEFT), is_alive(owners)), (0, 0, True))

    def test_only_a_full_mark_counts(self):
        folder, script = self.home / ".local/state/arty-steps", pc_screen.STOP_WHAT_ARTY_LEFT.replace("/tmp/", f"{self.home}/")
        self.waits_under_the_name("xdotool")
        owners = self.owners("xdotool 60 & wait")
        self.steps("true")
        half = ("0.", "0.0", f"{owners}.", f"{owners},999999.", f"{owners},999999.5", f"0{owners}.5", f"{owners}.5.", str(owners))
        for name in half:
            with self.subTest(name=name):
                (folder / name).touch()
                codes = self.run_it(), self.run_it(script)
                (folder / name).unlink()
                self.assertEqual(codes, (0, 0))
                self.assertEqual(subprocess.run(["pgrep", "-s", str(owners), "xdotool"], stdout=subprocess.DEVNULL).returncode, 0)
        for name in half:
            (folder / name).touch()
        self.steps("true")
        self.assertEqual([name for name in half if (folder / name).exists()], list(half))

    def test_what_a_finished_step_left_running_goes_on(self):
        left = self.steps(f"{WAITS} & true")
        step = self.steps()
        self.assertTrue(until(lambda: not is_alive(left)))
        self.assertEqual((self.run_it(), is_alive(step)), (0, False))
        self.assertEqual(subprocess.run(["pgrep", "-s", str(left), "sleep"], stdout=subprocess.DEVNULL).returncode, 0)

    def unnoticed(self, command):
        step = subprocess.Popen([shutil.which("sh"), "-c", sharing.remote.marked(command)], env=self.settings, start_new_session=True)
        self.addCleanup(step.wait)
        self.addCleanup(subprocess.run, ["pkill", "-KILL", "-s", str(step.pid)])
        return step

    def test_a_step_is_over_before_its_end_is_noticed(self):
        step = self.unnoticed(f"touch ~/began; exec {WAITS}")
        self.assertTrue(until((self.home / "began").exists))
        self.assertEqual((self.run_it(), is_alive(step.pid)), (0, False))
        self.assertFalse([line for line in (self.home / "through-sudo").read_text(encoding="utf-8").splitlines() if "-KILL" in line])

    def test_what_a_step_left_running_goes_on_before_its_end_is_noticed(self):
        step = self.unnoticed(f"{WAITS} & true")
        self.assertTrue(until(lambda: not is_alive(step.pid)))
        self.assertTrue((self.home / ".local/state/arty-steps").exists())
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(subprocess.run(["pgrep", "-s", str(step.pid), "sleep"], stdout=subprocess.DEVNULL).returncode, 0)

    def test_what_the_owner_types_goes_on_when_its_session_has_the_number_of_an_old_step(self):
        self.waits_under_the_name("xdotool")
        owners = self.owners("xdotool 60 & wait")
        self.steps("true")
        (self.home / ".local/state/arty-steps" / f"{owners}.1").touch()
        self.assertEqual(self.run_it(pc_screen.STOP_WHAT_ARTY_LEFT.replace("/tmp/", f"{self.home}/")), 0)
        self.assertEqual(subprocess.run(["pgrep", "-s", str(owners), "xdotool"], stdout=subprocess.DEVNULL).returncode, 0)

    def test_a_step_gets_a_moment_to_finish(self):
        self.steps(f"{WAITS} & wait", first="trap 'sleep 0.7; touch ~/has-finished; exit' TERM")
        self.assertEqual((self.run_it(), (self.home / "has-finished").exists()), (0, True))

    def test_only_the_hand_itself_is_ended_and_not_what_names_it(self):
        reader = self.owners(f"exec tail -f {self.agent}/venv/bin/python {self.agent}/browser_agent.py")
        self.steps()
        self.assertEqual((self.run_it(), is_alive(reader)), (0, True))

    def test_a_hand_that_does_not_listen_is_waited_for_and_killed(self):
        (self.agent / "browser_agent.py").write_text(HAND_THAT_DOES_NOT_LISTEN, encoding="utf-8")
        hand = self.owners(f"exec {self.agent}/venv/bin/python {self.agent}/browser_agent.py")
        self.assertTrue(until((self.home / "hand-began").exists))
        self.steps()
        self.assertEqual((self.run_it(), is_alive(hand)), (0, False))

    def test_a_step_is_asked_first(self):
        self.steps(f"{WAITS} & wait", first="trap 'touch ~/was-asked; exit' TERM")
        self.assertEqual((self.run_it(), (self.home / "was-asked").exists()), (0, True))

    def test_a_step_that_does_not_listen_is_killed_with_the_rights_it_may_have(self):
        step = self.steps(f"{WAITS}; true", first="trap '' TERM")
        self.assertEqual((self.run_it(), is_alive(step)), (0, False))
        self.assertEqual((self.home / "through-sudo").read_text(encoding="utf-8").splitlines(),
                         [f"-n pkill -TERM -s {step}", f"-n pkill -KILL -s {step}"])

    def test_a_step_that_cannot_be_ended_is_said(self):
        self.steps()
        for name in ("pkill", "sudo"):
            self.stand_in(name, "#!/bin/sh\nexit 1\n")
        self.assertNotEqual(self.run_it(), 0)

    def test_what_types_and_records_is_stopped_only_when_arty_started_it(self):
        recording = str(self.home / "arty-live-recording.mp4")
        script = pc_screen.STOP_WHAT_ARTY_LEFT.replace("/tmp/", f"{self.home}/")
        self.waits_under_the_name("xdotool")
        self.waits_under_the_name("ffmpeg")
        types = "xdotool 60"
        records = f"bash -c 'exec -a ffmpeg sh -c \"{WAITS}; true\" {recording}'"
        converts = "ffmpeg 60"
        owners = self.owners(f"{types} & {records} & wait")
        left = self.steps(f"{types} & {records} & {converts} & true")

        def running(session):
            found = subprocess.run(["ps", "-o", "args=", "-s", str(session)], capture_output=True, text=True).stdout
            return ["xdotool 60" in found.splitlines(), f"60; true {recording}" in found, "ffmpeg 60" in found.splitlines()]
        self.assertTrue(until(lambda: running(left) == [True] * 3 and running(owners) == [True, True, False]))
        self.assertEqual(self.run_it(script), 0)
        self.assertTrue(until(lambda: running(left) == [False, False, True]))
        self.assertEqual(running(owners), [True, True, False])


class NothingReachesThePcMeanwhile(PcWorld):
    def test_arty_uses_no_tool_there_while_the_owner_has_it(self):
        names = ("workspace__click", "workspace__type_text", "workspace__run_command", "workspace__look_at_desktop",
                 "homelab__snapshot_desktop", "homelab__nextcloud_upload", "research__git")
        hub, ran = connections.ToolHub(), []
        hub.routes = dict.fromkeys((*names, "research__web_search"), "x")
        hub.answer_of_the_tool = lambda route, name, arguments, limit, home_address: ran.append(name) or "done"
        self.assertEqual(hub.answer_to("workspace__click", {}, 1000, ""), "done")
        self.holding()
        for name in names:
            with self.subTest(name=name):
                self.assertIn("taken over", hub.answer_to(name, {}, 1000, ""))
        self.assertEqual(hub.answer_to("research__web_search", {}, 1000, ""), "done")
        self.assertEqual(ran, ["workspace__click", "research__web_search"])

    def test_nor_any_of_its_own_tools_that_reach_it(self):
        self.holding()
        self.desktop.commands.clear()
        for name in sorted(sharing.DESKTOP_TOOLS):
            with self.subTest(name=name):
                self.assertIn("taken over", native_calls.run_native(name, dict(ARGUMENTS), self.config, True, None)[0])
        self.assertRaises(pc_takeover.PcNotFree, sharing.desktop_file, "~/notes.pdf")
        self.assertEqual(self.desktop.commands, [])

    def test_an_action_in_an_app_keeps_its_place_between_its_steps(self):
        def two_steps():
            for _ in range(2):
                with pc_takeover.scope():
                    pc_takeover.touch()
                self.assertEqual(self.desk.running, 1)
            return "done"
        prepared = app_actions.Prepared("saving a file", two_steps)
        self.assertEqual(agent_loop.carried_out_in_the_app("drive_save", {}, prepared), "done")
        self.assertEqual(self.desk.running, 0)

    def test_a_step_counts_until_it_is_over_even_when_it_fails(self):
        for failure in (None, ZeroDivisionError()):
            with self.subTest(failure=failure):
                try:
                    with pc_takeover.scope():
                        pc_takeover.touch()
                        with pc_takeover.scope():
                            pc_takeover.touch()
                        self.assertEqual(self.desk.running, 1)
                        if failure:
                            raise failure
                except ZeroDivisionError:
                    self.assertIsNotNone(failure)
                self.assertEqual(self.desk.running, 0)

    def test_a_thread_that_outlives_its_step_does_not_borrow_its_place(self):
        with pc_takeover.scope():
            pc_takeover.touch()
            left = contextvars.copy_context()
        self.assertRaises(RuntimeError, left.run, pc_takeover.touch)
        self.assertEqual(self.desk.running, 0)


class LettingGo(PcWorld):
    def test_a_dropped_link_lets_go_and_keeps_arty_waiting(self):
        session = self.holding()
        self.act(session, 1, {"type": "key_down", "key": "ctrl"}, {"type": "down", "x": 0.1, "y": 0.1})
        self.assertEqual(self.desktop.held, {"Control_L", "1"})
        self.clock.now += pc_watch.LINK_SECONDS + 1
        self.watch.sweep()
        self.assertEqual((self.desktop.held, self.state()["state"]), (set(), "paused"))
        self.assertEqual(self.titles()[-1], pc_watch.LOST_TITLE)
        self.assertEqual(self.act(session, 2, {"type": "click"})[0], 410)
        self.clock.now += 10 * 60 * 60
        self.watch.sweep()
        self.assertEqual(self.state()["state"], "paused")

    def test_a_link_that_is_in_use_is_not_dropped(self):
        session = self.holding()
        for _ in range(5):
            self.clock.now += pc_watch.LINK_SECONDS - 1
            self.raw(self.phone, "GET", "/frame", session=session)
            self.watch.sweep()
        self.assertEqual(self.state()["state"], "held")

    def test_keys_that_could_not_be_let_go_are_tried_again(self):
        session = self.holding()
        self.act(session, 1, {"type": "key_down", "key": "alt"})
        self.desktop.is_reached = False
        self.clock.now += pc_watch.LINK_SECONDS + 1
        self.assertTrue(self.watch.sweep())
        self.assertEqual(self.call(self.phone, "POST", "/hand-back", {})[0], 502)
        self.assertEqual(self.state()["state"], "paused")
        tried = len(self.desktop.commands)
        self.watch.sweep()
        self.assertEqual(len(self.desktop.commands), tried)
        self.desktop.is_reached = True
        self.clock.now += pc_watch.LONGEST_RETRY_SECONDS
        self.watch.sweep()
        self.assertEqual(self.desktop.held, set())

    def test_letting_go_without_giving_it_back(self):
        session = self.holding()
        self.act(session, 1, {"type": "key_down", "key": "shift"})
        self.assertEqual(self.call(self.phone, "POST", "/release", {}, session)[1]["state"], "held")
        self.assertEqual(self.desktop.held, set())

    def test_leaving_the_page_keeps_arty_waiting(self):
        self.assertEqual(self.call(self.phone, "POST", "/leave", {}, self.holding())[1]["state"], "paused")

    def test_a_restart_keeps_arty_waiting_and_lets_go(self):
        self.act(self.holding(), 1, {"type": "key_down", "key": "ctrl"})
        after = pc_takeover.Desk(self.desk.file())
        self.assertEqual((after.now()[0], after.now()[1].name, after.now()[2]), ("paused", "Pixel 9", self.desk.epoch))
        pc_watch.Watch(desk=after, clock=self.clock, sleep=self.clock.sleep, keeps_watch=False).sweep()
        self.assertEqual(self.desktop.held, set())

    def test_a_hand_back_that_is_refused_lets_nothing_go(self):
        self.act(self.holding(), 1, {"type": "key_down", "key": "ctrl"})
        self.assertEqual(self.call(self.tablet, "POST", "/hand-back", {})[0], 409)
        self.assertEqual(self.desktop.held, {"Control_L"})

    def test_a_start_after_a_restart_lets_go_by_itself(self):
        real = pc_watch.Watch(clock=self.clock, sleep=lambda seconds: time.sleep(0.01))
        real.look_after_the_last_holder()
        self.assertIsNone(real.sweeper)
        self.act(self.holding(), 1, {"type": "key_down", "key": "ctrl"})
        real.desk = pc_takeover.Desk(self.desk.file())
        real.look_after_the_last_holder()
        self.assertTrue(real.sweeper is None or real.sweeper.join(WAIT_SECONDS) is None)
        self.assertEqual((self.desktop.held, real.desk.is_free()), (set(), False))

    def test_the_brain_looks_after_the_last_holder_when_it_starts(self):
        with unittest.mock.patch.object(self.watch, "look_after_the_last_holder") as looked_after, \
                unittest.mock.patch.object(brain.personal, "init"), unittest.mock.patch.object(brain.lectures, "init"), \
                unittest.mock.patch.object(brain.media, "init"):
            brain.init_storage({})
        looked_after.assert_called_once_with()

    def test_the_worker_carries_on_what_a_hand_back_missed(self):
        with unittest.mock.patch.object(pc_pause, "carry_on_tasks") as carried_on, \
                unittest.mock.patch.object(background_tasks, "CARD_SWEEP_SECONDS", 0), \
                unittest.mock.patch.object(background_tasks, "line_step", return_value=False), \
                unittest.mock.patch.object(background_tasks.time, "sleep", side_effect=SystemExit), self.assertRaises(SystemExit):
            background_tasks.worker_loop()
        carried_on.assert_called_once_with()

    def test_a_hand_back_does_not_undo_what_another_device_just_asked_for(self):
        self.call(self.phone, "POST", "/leave", {}, self.holding())
        tablet = pc_takeover.Holder("t", "device:other", "Tablet", 1.0)
        with unittest.mock.patch.object(pc_screen, "let_go", side_effect=lambda pressed: self.desk.ask_for(tablet)):
            self.assertEqual(self.call(self.phone, "POST", "/hand-back", {})[0], 409)
        self.assertEqual(self.desk.now()[:2], ("taking", tablet))

    def test_a_note_that_cannot_be_read_means_waiting(self):
        for kept in ("", "{", "[]", '{"paused": false}', '{"paused": "no", "epoch": 1, "name": "x"}'):
            with self.subTest(kept=kept):
                self.desk.file().write_text(kept, encoding="utf-8")
                self.assertFalse(pc_takeover.Desk(self.desk.file()).is_free())

    def test_nothing_is_taken_when_it_cannot_be_noted(self):
        session = self.opened()
        with unittest.mock.patch.object(pc_takeover.Desk, "save", side_effect=OSError("full")):
            self.assertEqual(self.call(self.phone, "POST", "/take", {}, session)[0], 503)
        self.assertTrue(self.desk.is_free())

    def test_any_own_device_gives_it_back_after_a_dropped_link_even_when_switched_off(self):
        self.call(self.phone, "POST", "/leave", {}, self.holding())
        self.config = {}
        self.assertEqual(self.call(self.tablet, "POST", "/hand-back", {})[1]["state"], "free")
        self.assertTrue(pc_takeover.Desk(self.desk.file()).is_free())
        self.assertEqual(self.titles()[-1], pc_watch.BACK_TITLE)

    def test_a_real_watcher_notices_a_dropped_link_and_then_ends(self):
        real = pc_watch.Watch(clock=self.clock, sleep=lambda seconds: time.sleep(0.01))
        with unittest.mock.patch.object(pc_watch, "watch", real):
            self.holding()
            thread = real.sweeper
            self.assertTrue(thread.is_alive())
            self.clock.now += pc_watch.LINK_SECONDS + 1
            thread.join(WAIT_SECONDS)
        self.assertEqual((thread.is_alive(), self.desk.now()[0]), (False, "paused"))


class WhatIsTypedIsKeptNowhere(PcWorld):
    def test_not_in_a_log_a_file_the_database_or_a_command(self):
        lines = []
        listener = logging.Handler(level=logging.DEBUG)
        listener.emit = lambda record: lines.append(record.getMessage())
        logging.getLogger().addHandler(listener)
        self.addCleanup(logging.getLogger().removeHandler, listener)
        with self.assertLogs("brain", "DEBUG") as logged:
            session = self.holding()
            self.act(session, 1, {"type": "text", "text": TYPED})
            self.assertEqual(self.act(session, 2, {"type": "text", "text": TYPED + "\x1b"})[0], 400)
            self.desktop.is_reached = False
            self.assertEqual(self.act(session, 3, {"type": "text", "text": TYPED})[0], 502)
            self.desktop.is_reached = True
            self.raw(self.phone, "GET", "/frame", session=session)
            self.call(self.phone, "POST", "/hand-back", {})
        self.assertEqual(self.desktop.typed, TYPED)
        with store.connect() as connection:
            stored = "\n".join(connection.iterdump())
        kept = [*lines, *logged.output, stored, *self.desktop.commands, str(self.sent.call_args_list),
                *(path.read_text(encoding="utf-8") for path in self.desk.file().parent.iterdir())]
        self.assertNotIn(TYPED, "\n".join(kept))
        self.assertFalse([line for line in logged.output if '/own-pc/frame' in line or ('/own-pc/input' in line and '" 200' in line)])


class ManyAtOnce(PcWorld):
    def test_no_step_of_arty_ever_overlaps_with_the_owner(self):
        overlaps, is_over = [], threading.Event()

        def work():
            while not is_over.is_set():
                with pc_takeover.scope():
                    try:
                        pc_takeover.touch()
                    except pc_takeover.PcNotFree:
                        time.sleep(0.001)
                        continue
                    overlaps.extend("began" for _ in range(self.desk.state == pc_takeover.HELD))
                    time.sleep(0.001)
                    overlaps.extend("was cut into" for _ in range(self.desk.state == pc_takeover.HELD))
        workers = [in_the_background(work) for _ in range(4)]
        for number in range(30):
            self.desk.ask_for(pc_takeover.Holder(str(number), "device:1", "Pixel 9", float(number)))
            self.assertTrue(self.desk.wait_for_the_step(str(number), WAIT_SECONDS))
            self.assertTrue(self.desk.grant(str(number)))
            time.sleep(0.002)
            self.desk.hand_back()
        is_over.set()
        for worker in workers:
            worker.join(WAIT_SECONDS)
        self.assertEqual((overlaps, self.desk.running), ([], 0))


class TheNames(unittest.TestCase):
    def test_the_quiet_paths_and_looks_are_real(self):
        self.assertEqual(pc_watch.QUIET_PATHS, {"/v1/own-pc/frame", "/v1/own-pc/input"})
        servers = "".join((BRAIN.parent / "mcp" / f"{name}_server.py").read_text(encoding="utf-8")
                          for name in ("workspace", "homelab", "research"))
        for name in (*pc_pause.LOOKS, *pc_takeover.ALSO_ON_THE_PC):
            with self.subTest(name=name):
                self.assertIn(f"def {name.split('__')[1]}(", servers)


if __name__ == "__main__":
    unittest.main()
