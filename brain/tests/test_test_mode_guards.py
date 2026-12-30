import json
import os
import stat
import sys
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from tryout_harness import TEST_ID, TryoutTurns, calls, in_test  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import app_actions  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import browser_apps  # noqa: E402
import calendar_feed  # noqa: E402
import connections  # noqa: E402
import group_memory  # noqa: E402
import helper_jobs  # noqa: E402
import inbox_tidy  # noqa: E402
import later_queue  # noqa: E402
import mail_box  # noqa: E402
import memory_tidy  # noqa: E402
import native_calls  # noqa: E402
import online_budget  # noqa: E402
import online_doubt  # noqa: E402
import online_sharing  # noqa: E402
import outbound_watch  # noqa: E402
import person_memory  # noqa: E402
import personal  # noqa: E402
import reply_rules  # noqa: E402
import research  # noqa: E402
import server_alerts  # noqa: E402
import shopping  # noqa: E402
import store  # noqa: E402
import tryout_places  # noqa: E402
import tryout_tools  # noqa: E402
import tryouts  # noqa: E402
import turn_limits  # noqa: E402
import turn_records  # noqa: E402
import turn_sources  # noqa: E402
import web_pages  # noqa: E402
from watched_calls import set_up_with_a_proven_model as setUpModule  # noqa: E402, F401

OTHER = "other"
LINK = "https://news.example/story"
READS_THAT_CHANGE_SOMETHING = (
    ("workspace__gmail_read", {"query": "in:inbox", "number": 1}), ("workspace__gmail_message", {"query": "in:inbox", "number": 1}),
    ("research__read_document", {"path_or_url": f"{LINK}.pdf"}), ("research__read_document", {"path_or_url": f" HTTPS://{LINK[8:]}"}),
    ("research__search_library", {"query": "boats"}), ("research__git", {"repo": "myapp"}), ("research__git", {"repo": "x", "action": "status"}),
    ("research__git", {"repo": "x", "action": "diff"}), ("research__git", {"repo": "x", "action": "branch"}),
    ("research__git", {"repo": LINK, "action": "clone"}), ("workspace__youtube_info", {"video": "a talk"}),
    ("workspace__linkedin_posts", {"profile": "me"}), ("workspace__browser_open", {"url": LINK}), ("workspace__browser_back", {}),
    ("workspace__browser_scroll", {}), ("workspace__scroll", {"direction": "down"}), ("sequential_thinking__sequentialthinking", {"thought": "x"}),
    ("make_document", {"title": "Plan", "content": "One", "format": "txt"}), ("ask_other_model", {"model": "x", "prompt": "hi"}),
    ("fetch__fetch", {"url": "https://shop.example/unsubscribe?u=1"}), ("read_web_page", {"url": "https://x.example/account/confirm/ab12"}),
    ("read_web_page", {"url": "https://x.example/list?action=delete&id=4"}), ("fetch__fetch", {"url": "https://x.example/%75nsubscribe/9"}),
    ("send_picture", {"url": "https://x.example/logout"}), ("check_price", {"url": "https://x.example/basket/remove"}))
PLAIN_READS = (
    ("research__read_document", {"path_or_url": "~/Documents/report.pdf"}), ("research__git", {"repo": "x", "action": "log"}),
    ("research__git", {"repo": "x", "action": "show"}), ("fetch__fetch", {"url": LINK}),
    ("read_web_page", {"url": "https://help.example/how-to-delete-a-file?page=2"}), ("workspace__gmail_search", {"query": "in:inbox"}),
    ("workspace__gmail_unread", {}), ("workspace__own_app_request", {"method": "GET", "path": "/api/calendars"}))


class ReadsThatChangeSomething(TryoutTurns):
    def test_each_is_held_back(self):
        for name, arguments in READS_THAT_CHANGE_SOMETHING:
            with self.subTest(tool=name, arguments=arguments), in_test("x~0"):
                self.assertIsNotNone(tryout_tools.held(name, arguments))

    def test_plain_reads_still_run(self):
        for name, arguments in PLAIN_READS:
            with self.subTest(tool=name, arguments=arguments), in_test("x~0"):
                self.assertIsNone(tryout_tools.held(name, arguments))

    def test_a_reply_to_a_gmail_message_never_opens_it(self):
        routes = {name: f"{connections.HUB_URL}/{name.replace('__', '/', 1)}" for name in browser_apps.TOOLS}
        asked = {"query": "from:sam", "number": 1, "body": "See you at noon."}
        with unittest.mock.patch.object(connections.hub, "routes", routes), in_test(tryouts.opened(TEST_ID)):
            told = app_actions.prepare("email_reply", asked, ["reply to Sam"], self.config)
        self.assertEqual(self.sent, [])
        self.assertTrue(str(told).startswith(reply_rules.NOT_SENT_IN_A_TEST), told)
        self.assertIn("See you at noon.", told)

    def test_a_link_that_acts_is_not_opened_whichever_way_it_is_fetched(self):
        acting = "https://shop.example/unsubscribe?u=1"
        fetcher = unittest.mock.Mock()
        fetcher.fetch.side_effect = web_pages.PageRefused("opened")
        with unittest.mock.patch.object(web_pages, "Fetcher", return_value=fetcher), in_test(tryouts.opened(TEST_ID)), \
                unittest.mock.patch.dict(connections.hub.routes, {"fetch__fetch": "x"}):
            for fetch in (shopping.fetch_tool_text, lambda given: connections.hub.call("fetch__fetch", given),
                          lambda given: native_calls.run_native("read_web_page", given, self.config, False, None)[0]):
                self.assertIn(reply_rules.NOT_SENT_IN_A_TEST, fetch({"url": acting}))
            fetcher.fetch.assert_not_called()
            shopping.fetch_tool_text({"url": LINK})
            fetcher.fetch.assert_called_once()

    def test_research_in_a_test_reads_pages_without_the_browser(self):
        used = []

        def call(name, arguments):
            used.append(name)
            return "word " * 200
        with in_test("x~0"):
            self.assertTrue(research.read_page(LINK, call))
        self.assertEqual(used, ["fetch__fetch"])
        research.read_page(LINK, call)
        self.assertEqual(used[1:], ["workspace__browser_open"])


class NothingLeavesByAnotherDoor(TryoutTurns):
    def test_a_native_tool_is_held_before_it_runs(self):
        with in_test(tryouts.opened(TEST_ID)), unittest.mock.patch.object(native_calls, "native_tool_result") as ran:
            told, waiting = native_calls.run_native("wake_pc", {}, self.config, False, None)
        ran.assert_not_called()
        self.assertTrue(told.startswith(reply_rules.NOT_SENT_IN_A_TEST))
        self.assertIsNone(waiting)

    def test_a_desktop_command_is_held(self):
        with unittest.mock.patch.dict(connections.hub.routes, {"workspace__run_command": f"{connections.HUB_URL}/workspace/run_command"}), \
                in_test(tryouts.opened(TEST_ID)):
            told = connections.hub.call("workspace__run_command", {"command": "ls"})
        self.assertTrue(told.startswith(reply_rules.NOT_SENT_IN_A_TEST))
        self.assertEqual(self.sent, [])

    def test_work_kept_with_its_tool_keeps_the_test_on_another_thread(self):
        seen = []
        with in_test("x~0"):
            kept = outbound_watch.keeping_the_tool(lambda: seen.append(turn_limits.test_mark()))
        thread = threading.Thread(target=kept)
        thread.start()
        thread.join(5)
        self.assertEqual(seen, ["x~0"])

    def test_the_inbox_door_is_shut_for_archiving_and_labels(self):
        change = {"message_id": "1", "kind": inbox_tidy.LABEL_KIND, "label": "Bills"}
        mailbox = unittest.mock.Mock()
        settings = unittest.mock.Mock()
        with in_test(tryouts.opened(TEST_ID)):
            for door in (lambda: inbox_tidy.apply_changes(mailbox, [change]), lambda: mail_box.TidyMailbox(settings).archive("1")):
                with self.assertRaises(tryout_places.HeldInTestMode):
                    door()
        mailbox.add_label.assert_not_called()

    def test_the_desktop_is_not_snapshotted_for_a_test(self):
        self.config["background"] = {"snapshot_before_desktop_work": True}
        task = {"id": tryout_places.FIRST_TEST_ROW, "title": "Tidy", "snapshot_taken": 0}
        turn = unittest.mock.Mock(config=self.config, run=unittest.mock.Mock(task=task, background=True))
        with unittest.mock.patch.dict(connections.hub.routes, {"homelab__snapshot_desktop": "x"}), \
                unittest.mock.patch.object(connections.hub, "call") as called:
            with in_test(tryouts.opened(TEST_ID)):
                agent_loop.snapshot_before_desktop_work(turn, "workspace__run_command")
            called.assert_not_called()
            self.assertEqual(task["snapshot_taken"], 0)

    def test_google_is_not_checked_for_a_tests_reminders(self):
        with unittest.mock.patch.object(calendar_feed, "_google_urls", return_value="https://calendar.example/a.ics"), \
                unittest.mock.patch.dict(calendar_feed._last_google_check, {"time": 0.0}), \
                unittest.mock.patch.object(calendar_feed, "google_events", return_value={"events": [], "problems": []}) as asked:
            with in_test(tryouts.opened(TEST_ID)):
                calendar_feed.due_reminders()
            asked.assert_not_called()
            self.assertEqual(calendar_feed._last_google_check["time"], 0.0)
            calendar_feed.due_reminders()
            asked.assert_called_once()


class SharedPlacesStayApart(TryoutTurns):
    def test_what_a_reply_read_is_noted_in_the_test_only(self):
        live = Path(os.environ["TURN_SOURCES_FILE"])
        asked = [{"role": "user", "content": "what does the page say"}]
        with in_test(tryouts.opened(TEST_ID)):
            turn_sources.keep_reply("It is about gardens.", ["read_web_page"], asked)
            history = [*asked, {"role": "assistant", "content": "It is about gardens."}]
            self.assertEqual(turn_sources.names_in_history(history, needs_every_entry=True), ["read_web_page"])
        self.assertEqual(live.read_text(), "{}")
        self.assertEqual(turn_sources.names_in_history(history, needs_every_entry=True), [turn_sources.NO_RECORD])

    def test_a_test_knows_what_live_replies_read_before_and_after_it_was_opened(self):
        asked = [{"role": "user", "content": "what does the page say"}]
        with in_test(tryouts.opened(TEST_ID)):
            turn_sources.keep_reply("Hello.", [], asked)
        for limits, reply in ((turn_limits.UNLIMITED, "Written down."), (turn_limits.Limits(private=True), "Kept in memory.")):
            with self.subTest(reply=reply):
                with turn_limits.for_turn(limits):
                    turn_sources.keep_reply(reply, ["read_web_page"], asked)
                with in_test(self.mark()):
                    self.assertEqual(turn_sources.names_in_history([*asked, {"role": "assistant", "content": reply}]), ["read_web_page"])

    def test_a_private_turn_in_a_test_leaves_nothing_in_the_live_memory(self):
        asked = [{"role": "user", "content": "a private thing"}]
        mark = tryouts.opened(TEST_ID)
        before = self.live_snapshot()
        with unittest.mock.patch.object(turn_sources, "_of_private_turns", {}), unittest.mock.patch.object(turn_sources, "_unsaved", {}), \
                unittest.mock.patch.dict(allow_cards._private_cards, clear=True), \
                unittest.mock.patch.dict(online_sharing._private_replies, clear=True):
            with turn_limits.for_turn(turn_limits.Limits(private=True, test=mark)):
                turn_sources.keep_reply("Fine.", ["read_web_page"], asked)
                allow_cards.raise_chat_card("me", "t1", "send it")
                online_sharing.remember_until_a_restart(("print", "model"))
                self.assertIsNotNone(allow_cards.newest_chat_card("me", "send it"))
                self.assertEqual(online_sharing.private_replies(), [("print", "model")])
            self.assertEqual((turn_sources._of_private_turns, turn_sources._unsaved), ({}, {}))
            self.assertEqual((list(allow_cards._private_cards), list(online_sharing._private_replies)), ([], []))
            self.assertIsNone(allow_cards.newest_chat_card("me", "send it"))
        self.assertEqual(self.live_snapshot(), before)

    def test_clearing_forgets_what_the_test_kept_in_memory(self):
        mark = tryouts.opened(TEST_ID)
        with turn_limits.for_turn(turn_limits.Limits(private=True, test=mark)):
            online_sharing.remember_until_a_restart(("print", "model"))
        self.assertTrue(any(mark in kept.of_tests for kept in tryout_places.kept_in_memory))
        self.clear()
        with turn_limits.for_turn(turn_limits.Limits(private=True, test=mark)):
            online_sharing.remember_until_a_restart(("late", "model"))
        self.assertFalse(any(mark in kept.of_tests for kept in tryout_places.kept_in_memory))

    def test_what_a_test_could_not_save_stays_out_of_the_live_record(self):
        asked = [{"role": "user", "content": "hello"}]
        with unittest.mock.patch.object(turn_sources, "_unsaved", {}):
            with in_test(tryouts.opened(TEST_ID)), \
                    unittest.mock.patch.object(turn_sources.memory_versions, "write_privately", side_effect=OSError("full")):
                turn_sources.keep_reply("Hi.", ["read_web_page"], asked)
            self.assertEqual(turn_sources._unsaved, {})

    def test_a_whole_private_turn_in_a_test_changes_nothing_live(self):
        before = self.live_snapshot()
        self.chat("save a note that the gate is open", script=(calls("note_save", text="gate"),), private=True, test=TEST_ID)
        self.assertEqual(self.live_snapshot(), before)

    def test_the_job_list_on_the_screen_never_shows_a_test(self):
        live = helper_jobs.LiveJobs()
        with unittest.mock.patch.object(helper_jobs, "live", live):
            with in_test(tryouts.opened(TEST_ID)):
                store.create_task("Tidy", "Tidy", "api", shown_title="Tidy the photos")
                with helper_jobs.running_schedule("Briefing", {"id": tryout_places.FIRST_TEST_ROW}), live.listed("Answering a chat"):
                    with tryout_places.outside_the_test():
                        self.assertEqual(helper_jobs.feed(), {"jobs": []})
            with live.listed("Answering a chat"):
                self.assertEqual(len(helper_jobs.feed()["jobs"]), 1)

    def test_a_group_forget_in_a_test_never_drops_a_real_fact(self):
        now = time.time()
        with group_memory._connection() as connection:
            connection.execute("INSERT INTO group_facts (place, person, fact, created, last_used) VALUES ('g', 'p', 'tea', ?, ?)", (now, now))
        with in_test(tryouts.opened(TEST_ID)):
            self.assertEqual(group_memory.forget_recent(10), 0)
        self.assertEqual(group_memory.forget_recent(10), 1)

    def test_what_an_online_model_costs_is_counted_for_real(self):
        choice = unittest.mock.Mock(provider="example", has_prices=True, monthly_cap=None)
        zone = datetime.now().astimezone().tzinfo
        with in_test(tryouts.opened(TEST_ID)), unittest.mock.patch.object(online_budget, "cost", return_value=5_000_000):
            held = online_budget.reserve(choice, unittest.mock.Mock(), zone)
            online_budget.settle(held, 7_000_000)
        with store.connect() as connection:
            self.assertEqual([row["spent"] for row in connection.execute("SELECT spent FROM online_spend")], [7_000_000])
        self.assertGreater(online_budget.spent_this_month("example", zone), 0)

    def test_a_question_kept_home_in_a_test_stays_home_afterwards(self):
        with in_test(tryouts.opened(TEST_ID)):
            online_doubt.keep_home("where does Robin live")
        self.clear()
        self.assertTrue(online_doubt.was_kept_home(["where does Robin live"]))

    def test_a_quiz_in_a_test_is_not_the_persons_quiz(self):
        with unittest.mock.patch.dict(personal._quizzes, clear=True):
            personal._quiz_for("phone")["topic"] = "history"
            with in_test(tryouts.opened(TEST_ID)):
                self.assertEqual(personal._quiz_for("phone")["topic"], "")
            self.assertEqual(personal._quiz_for("phone")["topic"], "history")

    def test_a_yes_to_answering_later_is_answered_now_in_a_test(self):
        said = [{"role": "user", "content": "how do tides work"}, {"role": "assistant", "content": "offer"}, {"role": "user", "content": "yes"}]
        with unittest.mock.patch.object(later_queue, "is_offer", return_value=True), \
                unittest.mock.patch.object(later_queue, "is_switched_on", return_value=True), unittest.mock.patch.object(later_queue, "add") as queued:
            with in_test(tryouts.opened(TEST_ID)):
                self.assertEqual(later_queue.after_offer(self.config, said, "", "yes")[0], later_queue.ANSWER_NOW)
            queued.assert_not_called()

    def test_no_offer_to_answer_later_is_made_in_a_test(self):
        with unittest.mock.patch("brain.later_offer", return_value=("Later?", [], {}, None)):
            self.assertEqual(self.chat("how do tides work", test=TEST_ID), "All right.")
            self.assertEqual(self.chat("how do tides work"), "Later?")

    def test_alerts_kept_in_memory_are_not_used_up_by_a_test(self):
        kept = [{"title": "Disk full", "message": "", "time": time.time(), "shown": False}]
        with unittest.mock.patch.object(server_alerts, "_kept_in_memory", kept):
            with in_test(tryouts.opened(TEST_ID)):
                server_alerts.held_reply(self.config)
                server_alerts.hold("From the test")
            self.assertEqual([(item["title"], item["shown"]) for item in kept], [("Disk full", False)])

    def test_the_tidy_archive_and_state_of_a_test_are_its_own(self):
        with unittest.mock.patch.object(memory_tidy, "ARCHIVE_FILE", self.state / "archived.jsonl"), \
                unittest.mock.patch.object(memory_tidy, "STATE_FILE", self.state / "tidy.json"), in_test(tryouts.opened(TEST_ID)):
            for place in (memory_tidy.archive_place(), memory_tidy.state_place()):
                self.assertTrue(place.is_relative_to(tryout_places.folder_of(self.mark())))

    def test_a_tests_database_is_never_made_anew(self):
        with in_test(tryouts.opened(TEST_ID)):
            gone = Path(tryout_places.database())
            gone.unlink()
            with self.assertRaises(store.sqlite3.OperationalError):
                store.connect()
        self.assertFalse(gone.exists())

    def test_only_the_owner_can_open_a_tests_folders_and_files(self):
        folder = tryout_places.folder_of(tryouts.opened(TEST_ID))
        for path in (folder.parent, folder, *(path for path in folder.iterdir() if path.is_dir())):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700, path)
        for name in (tryout_places.DATABASE, tryout_places.RECORD):
            self.assertEqual(stat.S_IMODE((folder / name).stat().st_mode), 0o600, name)


class DamagedTests(TryoutTurns):
    DAMAGE = (b"{ not json", b"", b"[]", b'{"id": 4}', b'{"id": "check-one", "created": "x", "last_used": null}', b"\xff\xfe\x00", b"[" * 100_000)

    def damage(self, content, test_id=OTHER):
        tryouts.opened(test_id, archive.chat_key("c-other"))
        (tryout_places.folder_of(self.mark(test_id)) / tryout_places.RECORD).write_bytes(content)

    def test_no_other_chat_notices(self):
        for content in self.DAMAGE:
            with self.subTest(content=content[:20]):
                self.damage(content)
                self.assertEqual(self.chat("how do tides work", chat_id="c1"), "All right.")
                self.assertEqual(self.chat("how do tides work", chat_id="c2", test=TEST_ID), "All right.")
                self.assertEqual(self.chat("how do tides work", chat_id="c2", test=False), "All right.")
                self.assertEqual({item["id"] for item in tryouts.listed()}, {TEST_ID, OTHER})
                self.clear(OTHER)
                self.clear(TEST_ID)

    def test_its_own_chat_stays_in_the_test(self):
        self.damage(b"{ not json")
        before = self.live_snapshot()
        self.chat("save a note that the shed is open", script=(calls("note_save", text="shed"),), chat_id="c-other")
        self.assertEqual(self.live_snapshot(), before)
        self.assertEqual(self.titles("note", OTHER), ["shed"])

    def test_the_sweep_clears_it_once_it_was_not_used_for_the_set_time(self):
        for content in (*self.DAMAGE, json.dumps({"id": OTHER, "created": 1, "last_used": time.time() + 10 ** 9}).encode()):
            with self.subTest(content=content[:20]):
                self.damage(content)
                self.tick(datetime.now() + timedelta(hours=tryouts.CLEAR_AFTER_HOURS - 1))
                self.assertEqual(len(tryouts.open_marks()), 1)
                self.tick(datetime.now() + timedelta(hours=tryouts.CLEAR_AFTER_HOURS + 1))
                self.assertEqual(list(tryout_places.root().iterdir()), [])

    def test_a_damaged_database_stops_no_other_test_and_can_be_cleared(self):
        tryouts.opened("aaa")
        with in_test(tryouts.opened(TEST_ID)):
            store.create_schedule("Mine", "", None, "now", time.time() - 5, message="stretch")
            store.create_task("One", "Count", "chat")
        (tryout_places.folder_of(self.mark("aaa")) / tryout_places.DATABASE).write_bytes(b"not a database" * 1000)
        tryouts.at_start()
        self.tick()
        self.work()
        self.assertIn("stretch", str(self.seen()["announcements"]).lower())
        self.assertEqual([task["status"] for task in self.seen()["tasks"]], ["done"])
        self.assertTrue(self.clear("aaa")["ok"])

    def test_a_damaged_list_of_items_still_clears(self):
        folder = tryout_places.folder_of(tryouts.opened(TEST_ID))
        (folder / tryout_places.CONVERSATIONS / "x.jsonl").write_text("[1]\n")
        self.assertTrue(self.clear()["ok"])
        self.assertEqual(tryouts.open_marks(), [])

    def test_only_leftovers_of_tests_are_removed(self):
        tryouts.opened(TEST_ID)
        root, long_ago = tryout_places.root(), time.time() - 2 * tryouts.LEFTOVER_SECONDS
        for name in ("keep-me", f"{tryouts.HALF_BUILT}a~00000000", f"{tryouts.BEING_CLEARED}b~00000000", "c~00000000", self.mark()):
            (root / name).mkdir(exist_ok=True)
            os.utime(root / name, (long_ago, long_ago))
        fresh = root / f"{tryouts.HALF_BUILT}d~00000000"
        fresh.mkdir()
        tryouts.remove_leftovers(time.time())
        self.assertEqual({path.name for path in root.iterdir()}, {"keep-me", self.mark(), fresh.name})


class WhoseChatItIs(TryoutTurns):
    def setUp(self):
        super().setUp()
        self.chat("save a note that the boat is blue", script=(calls("note_save", text="blue boat"),), test=TEST_ID, chat_id="c1")
        self.model.script = []

    def device(self):
        return {"Authorization": f"Bearer {self.post('/v1/devices', {'name': 'a phone'})[1]['api_key']}"}

    def test_a_device_key_neither_joins_nor_ends_the_owners_test(self):
        headers = self.device()
        before = self.seen()["items"]
        for fields in ({}, {"test": False}):
            with self.subTest(fields=fields):
                self.assertIn("test", self.chat("hello there", chat_id="c1", headers=headers, status=403, **fields))
        self.assertEqual(self.seen()["items"], before)
        self.chat("hello there", chat_id="c1")
        self.assertGreater(len(self.seen()["items"]), len(before))

    def test_a_device_key_talks_as_ever_in_its_own_chat(self):
        headers = self.device()
        for fields in ({}, {"test": False}):
            self.assertEqual(self.chat("how do tides work", chat_id="c2", headers=headers, **fields), "All right.")

    def test_a_device_key_cannot_clear_by_sentence(self):
        for said in ("clear the test items", f"clear test {TEST_ID}"):
            self.assertEqual(self.chat(said, chat_id="c2", headers=self.device()), "All right.")
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_no_one_else_can_clear_by_sentence(self):
        said = [{"role": "user", "content": f"clear test {TEST_ID}"}]
        self.assertIsNone(brain.cleared_test_reply(said, "", brain.NO_CALLER))
        self.assertIsNone(brain.cleared_test_reply(said, "", brain.caller_identity("Bearer somebody", {})))
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_the_sentence_does_nothing_in_a_shared_place(self):
        with unittest.mock.patch.object(person_memory, "is_shared_place", return_value=True):
            self.chat(f"clear test {TEST_ID}", chat_id="c2")
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_in_another_chat_the_sentence_names_the_test_and_asks(self):
        for said in ("remove the test data", "clear the test items", "clear the test"):
            with self.subTest(said=said):
                self.assertIn(f"clear test {TEST_ID}", self.chat(said, chat_id="c2"))
                self.assertEqual(len(tryouts.open_marks()), 1)
        self.assertIn("blue boat", self.chat(f"clear test {TEST_ID}", chat_id="c2"))
        self.assertEqual(tryouts.open_marks(), [])

    def test_an_app_with_its_own_tools_may_have_test_data_of_its_own(self):
        tools = [{"type": "function", "function": {"name": "run_command", "parameters": {"type": "object", "properties": {}}}}]
        self.assertEqual(self.chat("remove the test data", headers={"X-Arty-Client-Tools": "1"}, tools=tools), "All right.")
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_in_its_own_chat_the_sentence_clears_it(self):
        self.assertIn("blue boat", self.chat("remove the test data", chat_id="c1"))
        self.assertEqual(tryouts.open_marks(), [])

    def test_a_stop_reaches_the_card_of_a_test_only(self):
        owner, key = "me", "turn-in-a-test"
        mark = self.mark()
        store.add_allow_card(allow_cards.new_card_id(), owner, allow_cards.CHAT_KIND, "real", time.time() + 60, turn=key)
        with in_test(mark):
            store.add_allow_card(allow_cards.new_card_id(), owner, allow_cards.CHAT_KIND, "tested", time.time() + 60, turn=key)
        record = unittest.mock.Mock(test=mark, stopped=False, heard="all of it", answer="", partial=[])
        with unittest.mock.patch.object(turn_records.records, "get", return_value=record), \
                unittest.mock.patch.object(brain, "undo_unheard_question"):
            self.assertEqual(brain.settled_after_a_stop(key), 1)
        self.assertEqual(store.newest_card_for(owner, allow_cards.CHAT_KIND, "real")["state"], allow_cards.PENDING)
        with in_test(mark):
            self.assertNotEqual(store.newest_card_for(owner, allow_cards.CHAT_KIND, "tested")["state"], allow_cards.PENDING)
        with unittest.mock.patch.object(turn_records.records, "get", return_value=unittest.mock.Mock(test="gone~00000000")):
            self.assertEqual(brain.settled_after_a_stop(key), 0)


if __name__ == "__main__":
    unittest.main()
