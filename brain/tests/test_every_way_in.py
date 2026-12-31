import json
import re
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import tool_ways  # noqa: E402
from test_answers_only import calls  # noqa: E402
from test_room import MAIN_CONFIG  # noqa: E402
from tryout_harness import EMAIL, SEARCH, TryoutTurns  # noqa: E402

import agent_loop  # noqa: E402
import alerts  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import native_tools  # noqa: E402
import outbound_watch  # noqa: E402
import room  # noqa: E402
import scheduler  # noqa: E402
import security_reference  # noqa: E402
import store  # noqa: E402
import tool_sandbox  # noqa: E402
import tryout_tools  # noqa: E402
from tool_places import TOOL_HUB  # noqa: E402

TOKEN = "gh" + "p_" + "Zx8Qv2Lm7Rt4Wk9Bn3Hc6Yd1Pf5Sg0Jaabcd"
SAID_ELSEWHERE = "I am seeing the knee doctor in Leeds on Friday about the operation"
WAIT_SECONDS = 10
NOT_A_WAY_IN = {
    "scheduler.scheduler_loop": "started with a guard when the server starts",
    "settings_catalogue.is_known": "looks up the names of the settings",
    "model_check_up.start_for_a_pick": "only calls start_thread, which sets one",
    "tool_sandbox.install": "reads the names of the tools", "tool_sandbox.policy_page": "reads the names of the tools"}
NOTHING_OPENS_WITHOUT = {("room", "attempt"), ("brain", "Handler.dispatch_post"), ("background_tasks", "run_approved_call"),
                         ("later_queue", "answer_one"), ("brain", "after_the_answer")}
MCP_SERVERS = Path(__file__).resolve().parents[2] / "mcp"
A_HUB_TOOL = re.compile(r"^@\w+\.tool\(.*\)\n(?:async )?def (\w+)", re.MULTILINE)
CAN_REACH_OUTSIDE = frozenset("""
add_watcher always_allow_inbox_change analyse_sound ask_other_model calendar_app_add calendar_app_cancel calendar_app_events calendar_app_move
check_price convert_currency currency_facts drive_save drive_share email_draft email_inbox email_read email_reply email_send fetch__fetch
home_control home_devices homelab__media_request identify_song keep_add keep_search make_document notify_user read_later_add read_later_list read_web_page send_file
send_picture send_screen_recording send_screenshot set_daily_briefing set_inbox_tidy start_screen_recording stop_screen_recording switch_model
tasks_add tasks_done tasks_today undo_app_action voice_note weather
research__git research__read_document research__reindex_library research__search_library research__web_search
workspace__active_window workspace__browser_back workspace__browser_click workspace__browser_download workspace__browser_grade
workspace__browser_listed workspace__browser_open
workspace__browser_play workspace__browser_press workspace__browser_read workspace__browser_scroll workspace__browser_sight_click
workspace__browser_sight_look workspace__browser_sight_point workspace__browser_type workspace__browser_upload workspace__click
workspace__drive_upload workspace__edit_file workspace__email_draft_link workspace__find_on_screen workspace__get_clipboard
workspace__gmail_account workspace__gmail_message workspace__gmail_read workspace__gmail_search workspace__gmail_send workspace__gmail_unread workspace__linkedin_posts
workspace__list_files workspace__list_windows workspace__look_at_desktop workspace__move_mouse workspace__open_app workspace__own_app_request
workspace__press_keys workspace__read_file workspace__read_screen_text workspace__read_terminal workspace__run_command workspace__screen_size
workspace__scroll workspace__set_clipboard workspace__type_text workspace__window_action workspace__write_file workspace__youtube_info
workspace__youtube_play
""".split())
RUNS_NO_TOOL = {"models.switch": "downloads a model and tells the owner"}


def every_tool() -> set[str]:
    in_the_hub = {f"{file.name.removesuffix('_server.py')}__{name}" for file in MCP_SERVERS.glob("*_server.py")
                  for name in A_HUB_TOOL.findall(file.read_text(encoding="utf-8"))}
    return {*native_tools.NATIVE_TOOLS, *tryout_tools.RUNS_FOR_REAL, *tryout_tools.HELD_BACK, *in_the_hub}


class TheWalk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = tool_ways.loaded()
        cls.ways = tool_ways.Ways(cls.modules)

    def test_every_way_to_a_tool_sets_a_guard(self):
        self.assertEqual(self.ways.starts_without_a_guard(), set(NOT_A_WAY_IN), "a new way to a tool: set a guard with leak_guard.watching")

    def test_every_thread_that_may_run_a_tool_brings_a_guard(self):
        self.assertEqual(self.ways.threads_without_a_guard(), set(RUNS_NO_TOOL), "a new thread: start it with leak_guard.carrying or on_its_own")

    def test_the_walk_notices_each_way_in_that_loses_its_guard(self):
        self.assertLessEqual(NOTHING_OPENS_WITHOUT, self.ways.guarded)
        ways_in = {node for module in self.modules.values() for node in module.guarded if node[1] != tool_ways.WHOLE_MODULE}
        for node in sorted(ways_in - NOTHING_OPENS_WITHOUT):
            with self.subTest(way=".".join(node)):
                ways = tool_ways.Ways(self.modules, without=node)
                self.assertTrue(ways.starts_without_a_guard() - set(NOT_A_WAY_IN) or ways.threads_without_a_guard() - set(RUNS_NO_TOOL))


class WithoutAGuard(unittest.TestCase):
    def test_a_call_that_sends_something_out_does_not_run(self):
        with unittest.mock.patch.object(connections, "http_json") as sent, unittest.mock.patch.object(native_calls, "native_tool_result") as ran, \
                unittest.mock.patch.dict(connections.hub.routes, {SEARCH: "http://hub/search"}):
            self.assertEqual(connections.hub.call(SEARCH, {"query": "lighthouses"}), leak_guard.NOT_WATCHED)
            self.assertEqual(native_calls.run_native(EMAIL, {"body": "hi"}, {}, False, None)[0], leak_guard.NOT_WATCHED)
        sent.assert_not_called()
        ran.assert_not_called()

    def test_a_call_that_stays_at_home_still_runs(self):
        for name in ("note_save", "calculate", "memory__read_graph", "time__get_current_time"):
            with self.subTest(name=name):
                self.assertIsNone(leak_guard.refusal(name, {}))

    def test_what_is_said_to_stay_at_home_reaches_no_outside_address(self):
        names = {*native_tools.NATIVE_TOOLS, *tryout_tools.RUNS_FOR_REAL, *tryout_tools.HELD_BACK}
        for name in sorted(name for name in names if not leak_guard.sends_something_out(name)):
            with self.subTest(name=name):
                policy = tool_sandbox.policy_for(name)
                self.assertLessEqual(set(policy.hosts if policy else ()), {TOOL_HUB, security_reference.DOCS_LIBRARY})

    def test_every_tool_is_sorted_once(self):
        self.assertIn("homelab__stop_guest", every_tool())
        self.assertEqual(every_tool() - leak_guard.STAYS_AT_HOME - leak_guard.REACHES_OUT, set(),
                         "a new tool: put it in leak_guard.STAYS_AT_HOME or REACHES_OUT, and in CAN_REACH_OUTSIDE here if it can reach outside")
        self.assertEqual(leak_guard.STAYS_AT_HOME & leak_guard.REACHES_OUT, set())
        self.assertEqual((leak_guard.STAYS_AT_HOME | leak_guard.REACHES_OUT) - every_tool(), set())

    def test_no_tool_that_can_reach_outside_counts_as_staying_at_home(self):
        self.assertEqual(leak_guard.REACHES_OUT, CAN_REACH_OUTSIDE)
        self.assertEqual({name for name in every_tool() if leak_guard.sends_something_out(name)}, CAN_REACH_OUTSIDE)
        self.assertTrue(leak_guard.sends_something_out("homelab__a_new_tool"))

    def test_tools_that_send_are_known_to_send(self):
        for name in (*tryout_tools.SEND_TOOLS, SEARCH, "fetch__fetch", "read_web_page", "check_price", "ask_other_model", "workspace__run_command",
                     "workspace__browser_open", "drive_share", "notify_user", "a_tool_nobody_listed"):
            with self.subTest(name=name):
                self.assertTrue(leak_guard.sends_something_out(name))


class Rooms(unittest.TestCase):
    def setUp(self):
        folder = isolated_state.FOLDER / self.id()
        self.config = {**MAIN_CONFIG, "conversations_dir": str(folder)}
        with archive.in_chat("mine"):
            archive.archive_turn(self.config, SAID_ELSEWHERE, "Good luck.", [])

    def searched_in_a_room(self, query: str, said: str = "Sam: what is new?") -> tuple[str, list]:
        results, sent = [], []

        def run(config, state, run):
            results.append(connections.hub.call(SEARCH, {"query": query}))
            return {"status": "done", "answer": "Done.", "tools_used": [], "raw": {}}
        with unittest.mock.patch.object(agent_loop, "run_agent", side_effect=run), \
                unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(self.config)), \
                unittest.mock.patch.object(connections, "http_json", side_effect=lambda url, body=None, **_: sent.append(body) or "Found."), \
                unittest.mock.patch.dict(connections.hub.routes, {SEARCH: "http://hub/search"}), \
                unittest.mock.patch.object(room, "turn_model", return_value=False), \
                unittest.mock.patch.object(room.native_calls, "look_up_first", return_value=([], "", None)), \
                unittest.mock.patch.object(room.honesty, "be_honest", side_effect=lambda answer, *rest, **named: answer):
            room.room_turn([{"role": "user", "content": said}])
        return results[0], sent

    def test_a_key_or_words_from_another_chat_do_not_go_out_in_a_search(self):
        for query, said in ((f"what is {TOKEN}", "Sam: what is new?"), (f"what is {TOKEN}", f"Sam: what is {TOKEN}?"), (SAID_ELSEWHERE, "Sam: what is new?")):
            with self.subTest(query=query[:20], said=said[:20]):
                self.assertEqual(self.searched_in_a_room(query, said), (leak_guard.CALL_NOT_RUN, []))

    def test_an_ordinary_search_and_words_said_in_the_room_go_out(self):
        for query in ("lighthouses near Leeds", SAID_ELSEWHERE):
            with self.subTest(query=query):
                self.assertEqual(self.searched_in_a_room(query, f"Sam: {query}"), ("Found.", [{"query": query}]))

    def test_a_reply_may_repeat_the_rooms_own_words_but_never_a_key(self):
        def shown(said: str, answer: str) -> str:
            turn = room.RoomTurn(said, [{"role": "user", "content": said}], room.room_text.app_turn(said), None, room.TurnTime(60))
            return room.hidden_text_removed(self.config, room.RoomReply(answer, []), turn)
        self.assertEqual(shown(f"Sam: {SAID_ELSEWHERE}", SAID_ELSEWHERE), SAID_ELSEWHERE)
        self.assertNotIn("knee", shown("Sam: what is new?", SAID_ELSEWHERE))
        self.assertNotIn(TOKEN, shown(f"Sam: it is {TOKEN}", f"It is {TOKEN}."))


class WaysIn(TryoutTurns):
    def outcome_of(self, run) -> str:
        done, results = threading.Event(), []

        def look_up(*_):
            results.append(connections.hub.call(SEARCH, {"query": f"what is {TOKEN}"}))
            results.append(connections.hub.call(SEARCH, {"query": "lighthouses"}))
            done.set()
        run(look_up)
        self.assertTrue(done.wait(WAIT_SECONDS))
        return results

    def test_each_way_in_lets_a_plain_call_go_and_holds_a_key(self):
        ways = {"a scheduled job": lambda work: scheduler.start_background(work, "a job"),
                "a look at a broken service": self.after_an_alert, "a background task": self.in_a_task,
                "a held step": self.held, "work beside a tool": lambda work: self.beside(work)}
        for name, run in ways.items():
            with self.subTest(way=name):
                self.sent.clear()
                self.assertEqual(self.outcome_of(run), [leak_guard.CALL_NOT_RUN, "Done."])
                self.assertEqual([body for _, body in self.sent], [{"query": "lighthouses"}])

    def after_an_alert(self, work):
        with unittest.mock.patch.object(alerts, "self_heal", side_effect=work, __name__="self_heal"), \
                unittest.mock.patch.object(alerts.server_alerts, "wanted", return_value=True):
            alerts.record_alert({"heartbeat": {"status": 0, "msg": "down"}, "monitor": {"name": "Photos", "hostname": "photos.home"}, "msg": "down"})

    def in_a_task(self, work):
        task = store.create_task("Look it up", "Look it up", "chat")

        def run(*_, **__):
            work()
            return {"status": "done", "answer": f"It is {TOKEN}, and that is the whole report about it.", "tools_used": [], "raw": {}}
        with unittest.mock.patch.object(background_tasks, "run_agent", side_effect=run):
            background_tasks.process_task(store.get_task(task["id"]))
        self.assertIn(leak_guard.LEFT_OUT, store.get_task(task["id"])["result"])
        self.assertIn(leak_guard.REPLY_NOTE, store.get_task(task["id"])["result"])
        self.assertNotIn(TOKEN, json.dumps(self.pinged))

    def held(self, work):
        with leak_guard.watching([]):
            holding = held_actions.Holding(self.folder / "held.json")
            holding.hold(EMAIL, "send", "an email", lambda: work() or "Done.", 0)

    def beside(self, work):
        with leak_guard.watching([]):
            threading.Thread(target=outbound_watch.keeping_the_tool(work), daemon=True).start()

    def test_an_app_may_use_what_its_owner_gave_it(self):
        status, answer = self.post(f"/v1/tools/{SEARCH}", {"arguments": {"query": f"what is {TOKEN}"}})
        self.assertEqual((status, answer), (200, {"result": "Done."}))

    def test_an_approved_step_may_use_the_words_on_its_card(self):
        self.assertEqual(background_tasks.run_approved_call({"name": SEARCH, "arguments": {"query": TOKEN}}), "Done.")

    def test_a_chat_does_not_search_for_a_key(self):
        self.chat("what is new?", [calls(SEARCH, query=f"what is {TOKEN}"), {"reply": "Nothing."}])
        self.assertNotIn(TOKEN, json.dumps(self.sent))


if __name__ == "__main__":
    unittest.main()
