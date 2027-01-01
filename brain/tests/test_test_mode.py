import ast
import copy
import json
import re
import sqlite3
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from tryout_harness import (ADD_FACT, BRAND_NEW, CREATE_FACT, EMAIL, RESTART, SEARCH, TEST_ID, TryoutTurns, calls,  # noqa: E402
                            in_test)

import app_actions  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import follow_ups  # noqa: E402
import held_actions  # noqa: E402
import honesty  # noqa: E402
import inbox_tidy  # noqa: E402
import mail_box  # noqa: E402
import media  # noqa: E402
import memory_facts  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import own_calendar  # noqa: E402
import own_web_apps  # noqa: E402
import personal  # noqa: E402
import phone  # noqa: E402
import reply_rules  # noqa: E402
import reply_wait  # noqa: E402
import schedules  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import test_private_saves  # noqa: E402
import tryout_places  # noqa: E402
import tryout_tools  # noqa: E402
import tryouts  # noqa: E402
import turn_limits  # noqa: E402
import turn_sources  # noqa: E402
import wake_pc  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

BRAIN = Path(__file__).resolve().parents[1]
SENDS = {"to": "sam@example.com", "subject": "Lunch", "body": "See you at noon."}
MAIL_REQUEST = "email sam@example.com with the subject Lunch saying: See you at noon."
SAVE_WORDS = {
    "note_save": ("save a note that the spare key is under the pot", {"text": "the spare key is under the pot"}),
    "list_add": ("put eggs on my shopping list please", {"items": ["eggs"], "list": "shopping"}),
    "deadline_add": ("my essay is due on 3 March, track that", {"title": "Essay", "when": "3 March"}),
    "card_add": ("make a revision card about cells", {"topic": "biology", "question": "What is a cell?", "answer": "A unit"}),
    "calendar_add": ("put the dentist in my calendar", {"title": "Dentist", "when": "tomorrow 15:00"}),
    "schedule_task": ("remind me in 2 minutes to stretch my back", {"reminder_text": "Stretch your back", "when": "in 2 minutes"}),
    "start_background_task": ("work on this in the background", {"instructions": "Count to three", "title": "Counting"}),
}
CARRIES_THE_MARK = ("carrying(", "copy_context().run", "keeping_the_tool(", "limits)", "self._run,", "start_thread")
THREADS_THAT_NEED_NO_MARK = {
    "alerts.py": 1, "arty_code.py": 1, "arty_code_jobs.py": 1, "arty_code_keeper.py": 1, "arty_code_server.py": 3, "arty_code_worker.py": 1,
    "brain.py": 10, "connection_test.py": 1, "crisis_meaning.py": 1, "easy_start.py": 1, "engine_extras.py": 1, "engine_guard.py": 1, "engine_pulls.py": 1, "extra_runtimes.py": 1, "fail_cases.py": 1, "first_run.py": 1, "held_actions.py": 1, "home_reach.py": 2, "keepalive.py": 1, "live_camera.py": 2, "model_choice.py": 3,
    "memory_undo.py": 1, "model_check_up.py": 1, "models.py": 1, "online_calls.py": 1, "pc_turn.py": 1, "pc_watch.py": 1, "picture_service.py": 1, "reply_wait.py": 1, "scheduler.py": 1,
    "speaking_voice.py": 3, "turn_compare.py": 1, "turns_taken.py": 1}


class TheField(TryoutTurns):
    def test_a_wrong_value_is_refused(self):
        for value in (5, "", "Bad Id", "a" * 41, "../up", ["x"], {"id": "x"}, "a~b"):
            with self.subTest(value=value):
                self.chat("hello", test=value, status=400)
        self.assertEqual(tryouts.open_marks(), [])

    def test_missing_null_and_false_change_nothing(self):
        for fields in ({}, {"test": None}, {"test": False}):
            with self.subTest(fields=fields):
                self.chat("hello there my friend", **fields)
        self.assertFalse(tryout_places.root().exists())

    def test_true_gives_the_test_a_plain_id(self):
        self.chat("hello", test=True)
        self.assertEqual([item["id"] for item in tryouts.listed()], [tryouts.DEFAULT_ID])

    def test_only_the_main_key_may_ask_for_it(self):
        made = self.post("/v1/devices", {"name": "a phone"})[1]
        with unittest.mock.patch.object(brain, "run_turn") as ran:
            self.chat("hello", test=TEST_ID, headers={"Authorization": f"Bearer {made['api_key']}"}, status=403)
            status, _ = self.post("/v1/chat/jobs", {"messages": [{"role": "user", "content": "hi"}], "test": TEST_ID},
                                  {"Authorization": f"Bearer {made['api_key']}"})
        self.assertEqual(status, 403)
        ran.assert_not_called()
        self.assertEqual(tryouts.open_marks(), [])

    def test_a_group_and_every_other_acting_route_refuse_it(self):
        for path in ("/v1/persona", "/v1/groups/chat", "/v1/tasks", "/v1/schedules", "/v1/notify", "/v1/calendar", "/v1/tools/note_save",
                     "/v1/chat/compare", "/v1/meetings"):
            with self.subTest(path=path):
                status, body = self.post(path, {"test": TEST_ID, "message": "x", "title": "x", "arguments": {"text": "x"}})
                self.assertEqual(status, 400, body)
                self.assertIn("test mode", body["error"]["message"].lower())
        self.assertEqual((self.pinged, store.list_tasks(), store.list_schedules()), ([], [], []))

    def test_a_chat_whose_app_runs_its_own_tools_refuses_it(self):
        tools = [{"type": "function", "function": {"name": "send_it", "parameters": {"type": "object", "properties": {}}}}]
        self.chat("hello", test=TEST_ID, headers={"X-Arty-Client-Tools": "1"}, tools=tools, status=400)

    def test_a_shared_place_refuses_it(self):
        shared = [{"role": "system", "content": "This is a shared channel."}, {"role": "user", "content": "hi"}]
        with unittest.mock.patch.object(brain.person_memory, "is_shared_place", return_value=True):
            self.chat("hi", messages=shared, test=TEST_ID, status=403)

    def test_the_report_names_the_test(self):
        self.model.script = []
        status, body = self.post("/v1/chat/completions", {"messages": [{"role": "user", "content": "hello"}], "test": TEST_ID})
        self.assertEqual((status, body["arty"]["test"]), (200, TEST_ID))
        self.assertNotIn("test", self.post("/v1/chat/completions", {"messages": [{"role": "user", "content": "hello"}]})[1]["arty"])

    def test_a_chat_that_was_a_test_stays_one_when_the_app_forgets_the_field(self):
        self.chat("save a note that the gate code changed", script=(calls("note_save", text="gate"),), test=TEST_ID, chat_id="c1")
        self.chat("save a note that the shed is open", script=(calls("note_save", text="shed"),), chat_id="c1")
        self.chat("save a note that the pond froze", script=(calls("note_save", text="pond"),), chat_id="c2")
        self.assertEqual(self.titles("note"), ["gate", "shed"])
        self.assertIn("pond", personal.TOOLS["note_search"][0]({"query": "pond"}))

    def test_too_many_open_tests_are_refused(self):
        with unittest.mock.patch.object(tryouts, "MOST_OPEN", 1):
            self.chat("hello", test="one")
            self.assertIn("clear", self.chat("hello", test="two", status=429))


class NothingStaysBehind(TryoutTurns):
    def test_every_save_is_real_marked_and_apart_from_the_persons_own(self):
        personal.TOOLS["note_save"][0]({"text": "a real note"})
        store.create_schedule("Real", "", None, "at 9", time.time() + 9999, message="real")
        before = self.live_snapshot()
        for stream in (False, True):
            for name, (said, arguments) in SAVE_WORDS.items():
                with self.subTest(tool=name, stream=stream):
                    self.chat(said, script=(calls(name, **arguments),), stream=stream, test=TEST_ID)
        self.assertEqual(self.live_snapshot(), before)
        kinds = {item["kind"] for item in self.seen()["items"]}
        self.assertLessEqual({"note", "list item", "deadline", "revision card", "calendar event", "reminder", "background task"}, kinds)
        self.assertNotIn("a real note", self.titles("note"))

    def test_one_broken_line_or_file_record_leaves_the_rest_of_the_page(self):
        self.chat("what do otters eat?", test=TEST_ID)
        self.chat("first line\u2028second line", test=TEST_ID)
        folder = tryout_places.folder_of(self.mark())
        [log] = (folder / tryout_places.CONVERSATIONS).glob("*.jsonl")
        whole = log.read_text(encoding="utf-8")
        files = folder / tryout_places.FILES
        for name, meta in (("whole", '{"name": "otters.pdf"}'), ("broken", "{}")):
            (files / name).mkdir()
            (files / name / "meta.json").write_text(meta, encoding="utf-8")
        for broken in ("[]", "3", "null", '"text"', '{"user": "half', "[" * 100_000):
            with self.subTest(broken=broken[:20]):
                log.write_text(f"{broken}\n{whole}", encoding="utf-8")
                (files / "broken" / "meta.json").write_text(broken, encoding="utf-8")
                self.assertEqual(self.titles("chat message"), ["what do otters eat?", "first line\u2028second line"])
                self.assertEqual(self.titles("file"), ["broken", "otters.pdf"])
                self.assertEqual(self.titles("left out"), ["1 broken line of a chat"])
        log.write_text(f"[]\n{whole}3\n", encoding="utf-8")
        self.assertEqual(self.titles("left out"), ["2 broken lines of a chat"])
        log.write_text(whole, encoding="utf-8")
        self.assertEqual(self.titles("left out"), [])

    def test_the_quick_words_that_skip_the_model_are_kept_apart_too(self):
        before = self.live_snapshot()
        for said in ("remind me in 5 minutes to feed the cat", "add milk to my shopping list", "remember that my sister is called Zoe",
                     "add dentist to my calendar tomorrow at 3pm", "my exam is on friday"):
            self.chat(said, test=TEST_ID)
        self.assertEqual(self.live_snapshot(), before)
        self.assertEqual(self.sent, [])

    def test_the_test_sees_its_own_items_and_the_real_ones(self):
        personal.TOOLS["note_save"][0]({"text": "real fence note"})
        self.chat("save a note about the fence", script=(calls("note_save", text="test fence note"),), test=TEST_ID)
        self.chat("what do my notes say about a fence", script=(calls("note_search", query="fence"),), test=TEST_ID)
        self.assertIn("test fence note", self.tool_results()[-1])
        self.assertIn("real fence note", self.tool_results()[-1])

    def test_the_chat_itself_stays_out_of_recall(self):
        self.chat("the zebra painted the lighthouse", test=TEST_ID)
        self.assertEqual(list(archive.archive_records(self.config)), [])
        with in_test(self.mark()):
            self.assertEqual([record["user"] for record in archive.archive_records(self.config)], ["the zebra painted the lighthouse"])

    def test_a_recap_outside_the_test_never_hears_about_it(self):
        self.chat("the zebra painted the lighthouse", test=TEST_ID)
        summed_up = []
        with unittest.mock.patch.object(shortcuts, "complete_text", side_effect=lambda prompt: summed_up.append(prompt) or "- a zebra"):
            outside = shortcuts.recap_conversations(self.config, "what did we talk about today?")
            with in_test(self.mark()):
                shortcuts.recap_conversations(self.config, "what did we talk about today?")
        self.assertEqual(outside, "We haven't talked yet today.")
        self.assertEqual(len(summed_up), 1)
        self.assertIn("zebra", summed_up[0])

    def test_memory_learned_from_a_test_stays_in_the_test(self):
        self.config["auto_memory"] = True
        facts = json.dumps({"facts": [{"about": "Robin", "fact": "Lives near a harbour"}]})
        real_json, learned = connections.http_json, threading.Event()

        def answers_the_extraction(url, body=None, headers=None, timeout=600):
            asks = str((body or {}).get("messages") or "")
            if "You extract lasting facts" in asks:
                return {"message": {"content": facts}}
            return real_json(url, body, headers, timeout)
        real_note = memory_facts.note_learned

        def noted(*arguments, **named):
            real_note(*arguments, **named)
            learned.set()
        before = self.live_snapshot()
        with unittest.mock.patch.object(connections, "http_json", side_effect=answers_the_extraction), \
                unittest.mock.patch.object(memory_facts, "note_learned", side_effect=noted):
            self.chat("I moved house, I live near a harbour now", test=TEST_ID)
            self.assertTrue(learned.wait(5))
            time.sleep(0.2)
        self.assertEqual(self.live_snapshot(), before)
        self.assertEqual(self.titles("memory"), ["Robin: Lives near a harbour"])

    def test_memory_tools_change_only_the_tests_copy(self):
        added = {"observations": [{"entityName": "Robin", "contents": ["Plays the cello"]}]}
        self.chat("remember that I play the cello", script=(calls(ADD_FACT, **added),), test=TEST_ID)
        with in_test(self.mark()):
            memory_facts.memory_hub("create_entities", {"entities": [{"name": "Zoe", "entityType": "person", "observations": ["Is a vet"]}]})
            memory_facts.memory_hub("delete_observations", {"deletions": [{"entityName": "Robin", "observations": ["Likes lighthouses"]}]})
            found = memory_facts.memory_hub("search_nodes", {"query": "vet"})
            with self.assertRaises(urllib.error.HTTPError):
                memory_facts.memory_hub("add_observations", {"observations": [{"entityName": "Nobody", "contents": ["x"]}]})
        self.assertEqual([entity["name"] for entity in found["entities"]], ["Zoe"])
        self.assertEqual(self.graph["entities"], [{"name": "Robin", "entityType": "person", "observations": ["Likes lighthouses"]}])
        self.assertEqual(self.sent, [])

    def test_files_made_in_a_test_stay_in_the_test_and_can_still_be_opened(self):
        real = media.save_bytes(b"a real file", "real.txt", "text/plain", "upload")
        before = self.live_snapshot()
        self.chat("make a document called plan", script=(calls("make_document", title="plan", content="Step one", format="txt"),), test=TEST_ID)
        self.assertTrue(self.tool_results()[-1].startswith(reply_rules.NOT_SENT_IN_A_TEST))
        with in_test(self.mark()):
            made = media.save_bytes(b"made in a test", "made.txt", "text/plain", "test")
            again = media.save_bytes(b"a real file", "real.txt", "text/plain", "upload")
        self.assertEqual(again["id"], real["id"])
        self.assertEqual(self.live_snapshot(), before)
        self.assertIsNone(media.get(made["id"]))
        self.assertEqual(Path(media.for_download(made["id"], made["token"])["path"]).read_bytes(), b"made in a test")
        self.assertIsNone(media.for_download(made["id"], "wrong"))
        self.clear()
        self.assertIsNone(media.for_download(made["id"], made["token"]))
        self.assertEqual(Path(media.get(real["id"])["path"]).read_bytes(), b"a real file")

    def test_real_items_a_test_changes_or_deletes_are_untouched(self):
        personal.TOOLS["note_save"][0]({"text": "keep this real note"})
        real = store.create_schedule("Real", "", None, "at 9", time.time() + 9999, message="real")
        before = self.live_snapshot()
        with in_test(tryouts.opened(TEST_ID)):
            schedules.cancel_active(real["id"])
            personal.TOOLS["note_delete"][0]({"note_id": 1})
        self.assertEqual(self.live_snapshot(), before)

    def test_every_state_file_goes_through_the_tests_own_place(self):
        stays_live = {"crisis_meaning.py", "expiry.py", "fail_cases.py", "held_actions.py", "made_moves.py", "owner_watchers.py", "outbound_watch.py", "pc_takeover.py", "persona_state.py", "quiet_hours.py",
                      "room_notes.py", "setup_settings.py", "store.py", "unread_time.py"}
        missing = [path.name for path in BRAIN.glob("*.py") if path.name not in stays_live
                   and re.search(r"/srv/ai/(?:brain/state|memory)/[\w.-]+", path.read_text()) and "tryout_places.place(" not in path.read_text()]
        self.assertEqual(missing, [])

    def test_a_forget_in_a_test_never_drops_a_real_fact(self):
        with in_test(tryouts.opened(TEST_ID)):
            memory_facts.note_forgotten_window(time.time() - 60, time.time())
            self.assertTrue(memory_facts.was_forgotten(time.time() - 5))
        self.assertFalse(memory_facts.was_forgotten(time.time() - 5))


class NothingLeaves(TryoutTurns):
    def approved_email(self, **fields):
        question = self.chat(MAIL_REQUEST, script=(calls(EMAIL, **SENDS),), **fields)
        self.assertIn("See you at noon.", question)
        self.assertEqual((self.sent, held_actions.holding.cancellable()), ([], []))
        said_yes = [{"role": "user", "content": MAIL_REQUEST}, {"role": "assistant", "content": question}, {"role": "user", "content": "yes"}]
        return self.chat("yes", script=(calls(EMAIL, **SENDS),), messages=said_yes, **fields)

    def test_an_approved_email_is_not_sent_and_the_reply_says_so(self):
        self.config["undo_window"] = {"seconds": 30}
        self.model.reply = "I've emailed Sam for you."
        for stream in (False, True):
            with self.subTest(stream=stream):
                answer = self.approved_email(stream=stream, test=f"mail-{stream}".lower())
                for wanted in (reply_rules.NOT_SENT_IN_A_TEST, "sam@example.com", "See you at noon."):
                    self.assertIn(wanted, answer)
                self.assertNotIn(reply_rules.FAILED_NOTE, answer)
                self.assertEqual(held_actions.holding.cancellable(), [])
        self.assertEqual(self.sent, [])

    def test_the_same_email_goes_out_without_the_field(self):
        self.approved_email(chat_id="mail")
        self.assertEqual([route for route, _ in self.sent], ["/workspace/gmail_send"])

    def test_power_and_a_tool_nobody_listed_are_held_back(self):
        for name in (RESTART, BRAND_NEW):
            with self.subTest(tool=name):
                self.chat(f"please run {name} on media now", script=(calls(name, query="media"),), test=TEST_ID)
                self.assertTrue(self.tool_results()[-1].startswith(reply_rules.NOT_SENT_IN_A_TEST))
        self.assertEqual(self.sent, [])

    def test_reading_is_done_for_real(self):
        self.chat("search the web for lighthouses", script=(calls(SEARCH, query="lighthouses"),), test=TEST_ID)
        self.assertEqual([route for route, _ in self.sent], ["/research/web_search"])

    def test_a_reply_with_a_note_about_a_held_step_keeps_what_it_read(self):
        asked = f"run {RESTART}, then search the web for lighthouses"
        answer = self.chat(asked, script=(calls(RESTART, query="media"), calls(SEARCH, query="lighthouses"),
                                          {"role": "assistant", "content": "All sorted."}), test=TEST_ID)
        self.assertIn(reply_rules.NOT_SENT_IN_A_TEST, answer)
        kept = {}
        for records in (self.state / tryout_places.FOLDER).rglob("*turn-sources.json"):
            kept |= json.loads(records.read_text()).get(turn_sources.REPLIES, {})
        self.assertIn(SEARCH, kept[turn_sources.reply_key(answer, asked)])

    def test_approvals_stay_as_they_are(self):
        plain = self.chat(MAIL_REQUEST, script=(calls(EMAIL, **SENDS),))
        tested = self.chat(MAIL_REQUEST, script=(calls(EMAIL, **SENDS),), test=TEST_ID)
        self.assertEqual(plain, tested)
        self.assertIn("sam@example.com", tested)

    def test_a_held_delete_is_not_noted_for_a_restart_and_clearing_stops_it(self):
        self.config["undo_window"] = {"seconds": 30}
        with in_test(tryouts.opened(TEST_ID)):
            held_actions.hold_or_run("note_delete", {"note_id": 1}, lambda: "Deleted.", self.config)
        waiting = held_actions.holding.cancellable()
        self.assertEqual(len(waiting), 1)
        written = held_actions.STATE_FILE.read_text() if held_actions.STATE_FILE.exists() else ""
        self.assertNotIn(waiting[0].id, written)
        self.clear()
        self.assertEqual(held_actions.holding.cancellable(), [])

    def test_notifications_reach_no_device(self):
        self.chat("send me a notification saying hi", script=(calls("notify_user", message="hi there"),), test=TEST_ID)
        self.assertEqual((self.pinged, store.list_announcements()), ([], []))
        self.assertTrue(self.tool_results()[-1].startswith(reply_rules.NOT_SENT_IN_A_TEST))
        self.assertIn("hi there", str(self.seen()["announcements"]))

    def test_a_phone_app_gets_no_action_to_carry_out(self):
        for said in ("call mum", "text mum saying I'm late", "set an alarm for 7:30", "take a photo"):
            for client in ("android", "ios", "phone"):
                with self.subTest(said=said, client=client):
                    answer = self.chat(said, client=client, test=TEST_ID)
                    self.assertNotIn("<phone-action>", answer)
        self.assertIn("<phone-action>", self.chat("call mum", client="ios"))
        with in_test(self.mark()):
            self.assertNotIn("<phone-action>", phone.only_from_code("Hi <phone-action>{}</phone-action>", ["phone_call"]))

    def test_the_doors_under_the_tools_are_shut_as_well(self):
        doors = (lambda: mail_box.send(None, None), lambda: mail_box.save_draft(None, None),
                 lambda: mail_box.TidyMailbox(lambda: None).add_label("1", "Bills"), lambda: own_calendar._request(None, "PUT", "http://x"),
                 lambda: own_web_apps.call(None, "POST", "/x"), lambda: wake_pc.send_magic_packet("aa:bb:cc:dd:ee:ff", "192.0.2.1"),
                 lambda: models.switch("other", "main", notify.send),
                 lambda: connections.http_json(f"{connections.HUB_URL}/homelab/restart_guest", {}))
        with in_test(tryouts.opened(TEST_ID)):
            for number, door in enumerate(doors):
                with self.subTest(door=number), self.assertRaises(tryout_places.HeldInTestMode):
                    door()

    def test_inbox_changes_allowed_beforehand_are_not_made(self):
        mailbox = unittest.mock.Mock()
        change = {"message_id": "1", "kind": inbox_tidy.LABEL_KIND, "label": "Bills"}
        with in_test(tryouts.opened(TEST_ID)):
            told = inbox_tidy.apply_approved(mailbox, {"changes": [change]})
        self.assertTrue(told.startswith(reply_rules.NOT_SENT_IN_A_TEST))
        mailbox.add_label.assert_not_called()

    def test_an_app_action_says_what_its_card_said(self):
        prepared = app_actions.Prepared('adding "Dentist" to your calendar app', unittest.mock.Mock())
        with in_test(tryouts.opened(TEST_ID)):
            told = app_actions.carry_out("calendar_app_add", prepared)
        prepared.carry_out.assert_not_called()
        self.assertIn('adding "Dentist"', told)


class WhatWouldHaveGone(unittest.TestCase):
    def told(self, tool, /, **arguments):
        with in_test("x~0"):
            return tryout_tools.not_sent(tool, arguments)

    def test_secrets_are_never_repeated(self):
        secret = "hunter2-Zebra-99x"
        cases = ((EMAIL, {**SENDS, "body": f"the password is {secret} ok"}), ("workspace__type_text", {"text": secret}),
                 ("workspace__browser_type", {"text": secret, "field": "Password"}), ("workspace__set_clipboard", {"text": secret}),
                 ("workspace__press_keys", {"keys": secret}), ("garden__open", {"api_key": secret, "nested": {"token": secret}}),
                 ("workspace__run_command", {"command": f"curl -H 'Authorization: Bearer {secret}' https://example.com"}),
                 ("workspace__write_file", {"path": "x.env", "content": f"API_TOKEN={secret}"}),
                 ("workspace__drive_upload", {"name": "a", "data_base64": secret}))
        for name, arguments in cases:
            with self.subTest(tool=name):
                self.assertNotIn(secret, self.told(name, **arguments))

    def test_it_is_short_and_names_the_step(self):
        told = self.told("workspace__write_file", path="notes.txt", content="word " * 5000)
        self.assertLess(len(told), 1500)
        self.assertIn("write file", told)
        self.assertIn("notes.txt", told)


class EveryToolIsListed(unittest.TestCase):
    def test_every_tool_is_in_exactly_one_list(self):
        tools = test_private_saves.EveryToolHasASide().every_tool() - {"use_tools"}
        self.assertEqual(sorted(tools - tryout_tools.RUNS_FOR_REAL - tryout_tools.HELD_BACK), [],
                         "say in tryout_tools.py whether these stay inside Arty in test mode")
        self.assertEqual(sorted(tryout_tools.RUNS_FOR_REAL & tryout_tools.HELD_BACK), [])
        self.assertEqual(sorted((tryout_tools.RUNS_FOR_REAL | tryout_tools.HELD_BACK) - tools), [])

    def test_a_reading_tool_is_held_back_when_its_arguments_change_something(self):
        cases = (("research__git", {"action": "log"}, False), ("research__git", {"action": "clone"}, True),
                 ("research__git", {"action": "pull"}, True), ("workspace__own_app_request", {"method": "GET"}, False),
                 ("workspace__own_app_request", {"method": "DELETE"}, True), ("workspace__own_app_request", {}, True),
                 ("note_save", {}, False), ("email_send", {}, True), ("somebody__new", {}, True))
        for name, arguments, held in cases:
            with self.subTest(tool=name, arguments=arguments), in_test("x~0"):
                self.assertEqual(tryout_tools.held(name, arguments) is not None, held)
            self.assertIsNone(tryout_tools.held(name, arguments))


class Honesty(unittest.TestCase):
    FAILED = [(EMAIL, f"{reply_rules.NOT_SENT_IN_A_TEST}, x")]

    def honest(self, answer, claims):
        verdicts = iter([{"false_claims": claims}, *({"kind": "A"} for _ in claims)])
        with unittest.mock.patch.object(honesty, "ask_judge", side_effect=lambda *_, **__: next(verdicts)):
            return honesty.be_honest(answer, [EMAIL], self.FAILED, request="email sam")

    def test_the_wording_of_a_test_is_accepted(self):
        for answer in ("Test mode: not sent. It would have been an email to Sam.", "This was only a test, so the email was not sent.",
                       "In test mode I would have emailed Sam."):
            with self.subTest(answer=answer):
                self.assertEqual(self.honest(answer, [{"text": answer, "correction": "I didn't do that."}]), answer)

    def test_a_claim_that_it_was_sent_is_still_corrected(self):
        for claim in ("I've emailed Sam.", "In test mode, I sent the email to Sam."):
            with self.subTest(claim=claim):
                self.assertEqual(self.honest(claim, [{"text": claim, "correction": "It was not sent."}]), "It was not sent.")

    def test_a_step_held_back_counts_as_not_done(self):
        self.assertTrue(honesty.did_not_work(self.FAILED[0][1]))


class LaterAndElsewhere(TryoutTurns):
    def remind(self):
        self.chat("remind me in 2 minutes to stretch my back", test=TEST_ID)

    def test_a_reminder_fires_into_the_test_only(self):
        self.remind()
        soon = datetime.now() + timedelta(minutes=5)
        self.assertEqual(store.due_schedules(soon.timestamp()), [])
        self.tick(soon)
        self.assertEqual((self.pinged, store.list_announcements()), ([], []))
        self.assertIn("stretch", str(self.seen()["announcements"]).lower())

    def test_a_reminder_waiting_for_a_reply_to_end_keeps_the_mark(self):
        self.remind()
        waiting = []
        with unittest.mock.patch.object(reply_wait, "is_replying", side_effect=[True, True, False, False]), \
                unittest.mock.patch.object(reply_wait, "start_thread", side_effect=lambda work, name: waiting.append(work)):
            self.tick(datetime.now() + timedelta(minutes=5))
            self.assertEqual(len(waiting), 1)
            thread = threading.Thread(target=waiting[0])
            thread.start()
            thread.join(5)
        self.assertEqual(self.pinged, [])
        self.assertEqual(len(self.seen()["announcements"]), 1)

    def test_the_persons_own_reminder_never_fires_from_a_test(self):
        store.create_schedule("Real", "", None, "now", time.time() - 5, message="real reminder")
        self.remind()
        self.tick()
        self.assertEqual(self.seen()["announcements"], [])
        self.assertEqual([row["enabled"] for row in store.list_schedules(True)], [1])

    def test_real_events_and_deadlines_are_not_announced_by_a_test_but_its_own_are(self):
        soon = time.time() + 600
        store.add_event("Real event", soon, soon + 60, False, None, "", "")
        personal.deadline_add("Real deadline", "in 2 hours")
        self.assertIn("Real deadline", personal.deadlines_show())
        with in_test(tryouts.opened(TEST_ID)):
            store.add_event("Test event", soon, soon + 60, False, None, "", "")
        self.tick()
        told = str(self.seen()["announcements"])
        self.assertIn("Test event", told)
        self.assertNotIn("Real", told)
        self.assertEqual(self.pinged, [])

    def test_a_background_task_runs_for_real_but_in_test_mode(self):
        self.chat("work on this in the background", script=(calls("start_background_task", title="Mail", instructions="Email Sam"),),
                  test=TEST_ID)
        self.assertEqual(store.list_tasks(), [])
        self.assertFalse(background_tasks.worker_step())
        self.model.script = [calls("note_save", text="from the task"), calls(BRAND_NEW, query="x")]
        with unittest.mock.patch("policy.approval_reason", return_value=None):
            self.work()
        seen = self.seen()
        self.assertEqual([task["status"] for task in seen["tasks"]], ["done"])
        self.assertIn(reply_rules.NOT_SENT_IN_A_TEST, seen["tasks"][0]["result"])
        self.assertEqual((self.sent, self.pinged, store.list_announcements()), ([], [], []))
        self.assertEqual(self.titles("note"), ["from the task"])

    def test_a_task_that_waits_for_a_yes_can_be_answered_in_its_test(self):
        with in_test(tryouts.opened(TEST_ID)):
            store.create_task("Mail Sam", "Email Sam", "chat")
        self.model.script = [calls(RESTART, query="media")]
        with unittest.mock.patch("policy.approval_reason", return_value="restarting the media server"):
            self.work()
        [task] = self.seen()["tasks"]
        self.assertEqual(task["status"], "waiting")
        self.assertEqual(self.request("POST", f"/v1/tasks/{task['id']}/approve", body={"via": "web"})[0], 404)
        self.assertEqual(self.post(f"/v1/tests/{TEST_ID}/tasks/{task['id']}/approve", {})[0], 403)
        status, body = self.post(f"/v1/tests/{TEST_ID}/tasks/{task['id']}/approve", {"via": "web"})
        self.assertEqual(status, 200, body)
        self.work()
        self.assertEqual((self.seen()["tasks"][0]["status"], self.sent), ("done", []))

    def test_a_task_a_restart_interrupted_is_reported_and_not_run_again(self):
        with in_test(tryouts.opened(TEST_ID)):
            store.create_task("One", "Count", "chat")
            store.claim_next_task()
            store.create_task("Two", "Count", "chat")
        tryouts.at_start()
        self.work()
        waiting, interrupted = self.seen()["tasks"]
        self.assertEqual((waiting["title"], waiting["status"]), ("Two", "done"))
        self.assertEqual((interrupted["title"], interrupted["status"]), ("One", "failed"))
        self.assertIn("Interrupted", interrupted["result"])

    def test_a_follow_up_is_asked_in_the_test_only(self):
        with in_test(tryouts.opened(TEST_ID)):
            follow_ups.remember_events("I have a dentist appointment tomorrow at 10am")
            self.assertTrue(follow_ups.state_file().exists())
        self.assertFalse(follow_ups.STATE_FILE.exists())

    def test_a_chat_job_keeps_the_mark(self):
        before = self.live_snapshot()
        job = self.job("save a note that the boat is blue", (calls("note_save", text="blue boat"),), test=TEST_ID)
        self.assertEqual((job["status"], job["arty"]["test"]), ("done", TEST_ID))
        self.assertEqual(self.live_snapshot(), before)
        self.assertEqual(self.titles("note"), ["blue boat"])

    def test_a_carried_job_keeps_the_mark_on_another_thread(self):
        seen = []
        with in_test("x~0"):
            carried = turn_limits.carrying(lambda: seen.append(turn_limits.test_mark()))
        threading.Thread(target=carried).start()
        for _ in range(100):
            if seen:
                break
            time.sleep(0.01)
        self.assertEqual(seen, ["x~0"])

        def plain():
            return None
        self.assertIs(turn_limits.carrying(plain), plain)

    def test_every_thread_says_whether_it_carries_the_mark(self):
        starts = re.compile(r"threading\.(?:Thread|Timer)\(|\.submit\(")
        found = {}
        for path in BRAIN.glob("*.py"):
            lines = path.read_text().splitlines()
            for number, line in enumerate(lines):
                if starts.search(line):
                    call = " ".join(lines[number:number + 3])
                    found.setdefault(path.name, []).append(any(word in call for word in CARRIES_THE_MARK))
        unlisted = {name: len(carried) - sum(carried) for name, carried in found.items() if not all(carried)}
        self.assertEqual(unlisted, THREADS_THAT_NEED_NO_MARK)


class Clearing(TryoutTurns):
    def filled(self, test_id=TEST_ID):
        self.chat("save a note that the boat is blue", script=(calls("note_save", text="blue boat"),), test=test_id)
        self.chat("remind me in 2 hours to feed the cat", test=test_id)
        added = {"observations": [{"entityName": "Robin", "contents": ["Plays the cello"]}]}
        self.chat("remember that I play the cello", script=(calls(ADD_FACT, **added),), test=test_id)

    def test_the_route_clears_one_test_lists_it_and_touches_nothing_else(self):
        personal.TOOLS["note_save"][0]({"text": "a real note"})
        self.filled()
        self.filled("other")
        before = self.live_snapshot()
        other = self.seen("other")
        cleared = self.clear()
        self.assertEqual((cleared["id"], cleared["ok"]), (TEST_ID, True))
        titles = [(item["kind"], item["title"]) for item in cleared["cleared"]]
        self.assertIn(("note", "blue boat"), titles)
        self.assertTrue([title for kind, title in titles if kind == "memory" and "cello" in title], titles)
        self.assertIn("reminder", [kind for kind, _ in titles])
        self.assertEqual(self.live_snapshot(), before)
        self.assertEqual(self.seen("other")["items"], other["items"])
        self.assertEqual([item["id"] for item in tryouts.listed()], ["other"])
        self.assertEqual([path.name for path in tryout_places.root().iterdir()], [self.mark("other")])
        self.clear(status=404)

    def test_only_the_main_key_may_look_or_clear(self):
        self.filled()
        made = self.post("/v1/devices", {"name": "a phone"})[1]
        headers = {"Authorization": f"Bearer {made['api_key']}"}
        self.clear(status=403, headers=headers)
        self.assertEqual(self.request("GET", "/v1/tests", headers=headers)[0], 403)
        self.assertEqual(self.request("GET", f"/v1/tests/{TEST_ID}", headers=headers)[0], 403)
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_an_id_that_is_a_path_clears_nothing(self):
        self.filled()
        for wrong in ("..", "%2E%2E", "check-one~", "*", "."):
            self.assertIn(self.request("DELETE", f"/v1/tests/{wrong}")[0], (400, 404))
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_a_plain_sentence_clears_it(self):
        for said in ("clear the test items", "Please clear all the test items.", f"clear test {TEST_ID}", "arty, clear up the test"):
            with self.subTest(said=said):
                self.filled()
                answer = self.chat(said, test=TEST_ID)
                self.assertIn("blue boat", answer)
                self.assertEqual(tryouts.open_marks(), [])

    def test_the_sentence_works_inside_the_test_and_asks_which_when_there_are_two(self):
        self.filled()
        self.filled("other")
        asked = self.chat("clear the test items")
        self.assertIn("other", asked)
        self.assertEqual(len(tryouts.open_marks()), 2)
        self.chat("clear the test items", test="other")
        self.assertEqual([item["id"] for item in tryouts.listed()], [TEST_ID])

    def test_words_that_only_look_like_it_clear_nothing(self):
        self.filled()
        for said in ("clear my test results from the list", "should I clear the test items?", "clear the list", "test the clear button",
                     "don't clear the test items"):
            self.chat(said)
        self.assertEqual(len(tryouts.open_marks()), 1)

    def test_without_any_test_the_sentence_goes_to_the_model(self):
        self.assertEqual(self.chat("clear the test items"), "All right.")

    def test_it_can_be_cleared_after_a_restart(self):
        self.filled()
        tryouts.at_start()
        self.assertIn("blue boat", str(self.clear()["cleared"]))

    def test_an_unfinished_test_is_cleared_by_itself(self):
        self.filled()
        self.tick(datetime.now() + timedelta(hours=tryouts.CLEAR_AFTER_HOURS - 1))
        self.assertEqual(len(tryouts.open_marks()), 1)
        self.tick(datetime.now() + timedelta(hours=tryouts.CLEAR_AFTER_HOURS + 1))
        self.assertEqual(tryouts.open_marks(), [])

    def test_the_time_can_be_set_and_a_wrong_one_is_ignored(self):
        for setting, hours in (({"clear_after_hours": 2}, 2), ({"clear_after_hours": "soon"}, tryouts.CLEAR_AFTER_HOURS),
                               ({"clear_after_hours": -1}, tryouts.CLEAR_AFTER_HOURS), ({}, tryouts.CLEAR_AFTER_HOURS),
                               ({"clear_after_hours": 10 ** 9}, tryouts.LONGEST_HOURS), (7, tryouts.CLEAR_AFTER_HOURS)):
            self.assertEqual(tryouts.clear_after_seconds({"test_mode": setting}), hours * 3600)

    def test_work_still_running_when_it_is_cleared_leaves_nothing_and_touches_nothing(self):
        self.filled()
        mark = self.mark()
        before = self.live_snapshot()
        self.clear()
        with in_test(mark):
            for late in (lambda: personal.TOOLS["note_save"][0]({"text": "late"}), lambda: archive.archive_turn(self.config, "a", "b", []),
                         lambda: memory_facts.memory_hub("read_graph", {}), lambda: media.save_bytes(b"x", "x", "", "test"),
                         lambda: tryout_places.place(follow_ups.STATE_FILE)):
                with self.assertRaises((sqlite3.Error, OSError)):
                    late()
            self.assertIsNotNone(tryout_tools.held(EMAIL, SENDS))
        self.assertEqual(self.live_snapshot(), before)
        self.assertEqual(list(tryout_places.root().iterdir()), [])

    def test_an_id_used_again_starts_empty(self):
        self.filled()
        first = self.mark()
        self.clear()
        self.chat("hello", test=TEST_ID)
        self.assertNotEqual(self.mark(), first)
        self.assertEqual(self.titles("note"), [])


class ARoomRefusesIt(unittest.TestCase):
    def test_the_room_refuses_the_field(self):
        tree = ast.parse((BRAIN / "brain.py").read_text())
        [room_request] = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "room_request"]
        self.assertIn("refuse_here", ast.dump(room_request))
        with self.assertRaises(brain.ApiError) as refused:
            tryouts.refuse_here({"test": TEST_ID})
        self.assertEqual(refused.exception.status, 403)


class WithoutTheField(TryoutTurns):
    def test_nothing_of_the_machinery_is_touched(self):
        graph = copy.deepcopy(self.graph)
        self.chat("hello there")
        self.assertEqual(turn_limits.requested({}), turn_limits.UNLIMITED)
        self.assertIs(tryout_places.place(follow_ups.STATE_FILE), follow_ups.STATE_FILE)
        self.assertEqual(self.graph, graph)
        self.assertFalse(tryout_places.root().exists())
        self.assertNotIn(CREATE_FACT, str(self.sent))


if __name__ == "__main__":
    unittest.main()
