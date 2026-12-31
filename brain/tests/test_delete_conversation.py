import http.client
import json
import os
import sqlite3
import stat
import time
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-delete-chat-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                  ("SERVER_ALERTS_STATE", "server-alerts.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

from test_memory_edits import FakeMemory  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import later_queue  # noqa: E402
import memory_facts  # noqa: E402
import recall_left_out  # noqa: E402
import reminder_replies  # noqa: E402
import personal  # noqa: E402
import ratings  # noqa: E402
import store  # noqa: E402
import turn_records  # noqa: E402
import turns_taken  # noqa: E402

KEY = os.environ["BRAIN_API_KEY"]
FIRST, SECOND = "chat-one", "chat-two"


FIRST, SECOND = "chat-one", "chat-two"
WAIT = 10
REPLY_ENDS_WITHIN = 3


class DeleteConversation(unittest.TestCase):
    def setUp(self):
        store.init()
        personal.init()
        ratings.init()
        later_queue.init()
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM later")
        turn_records.records.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = {"conversations_dir": folder.name}
        patcher = unittest.mock.patch.object(brain.connections, "load_config", return_value=self.config)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.memory = FakeMemory([{"name": "Robin", "entityType": "person", "observations": ["Has a bike", "Lives in Leeds", "Likes tea"]}])
        for target, name, value in ((brain, "memory_hub", self.memory),
                                    (memory_facts, "LEARNED_LOG", Path(folder.name) / "learned.jsonl")):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.reached, self.release = threading.Event(), threading.Event()
        self.addCleanup(self.release.set)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def say(self, chat_id, user, assistant):
        with archive.in_chat(archive.chat_key(chat_id)):
            archive.archive_turn(self.config, user, assistant, [])

    def call(self, method, path, body=None, key=KEY, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT * 2)
        self.addCleanup(connection.close)
        connection.request(method, path, body=json.dumps(body) if body is not None else None,
                           headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", **(headers or {})})
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode() or "{}")

    def learn(self, fact, from_message):
        memory_facts.note_learned("Robin", fact, said_mark=recall_left_out.message_mark(from_message))

    def facts_in_memory(self):
        return self.memory.named("Robin")["observations"]

    def request(self, path, key=KEY, headers=None):
        return self.call("DELETE", path, key=key, headers=headers)

    def request_once_the_reply_has_ended(self, path):
        deadline = time.monotonic() + REPLY_ENDS_WITHIN
        while (answer := self.request(path))[0] == 409 and time.monotonic() < deadline:
            time.sleep(0.05)
        return answer

    def remaining(self):
        return [record["user"] for record in archive.archive_records(self.config)]

    def blocked_turn(self, user="late message"):
        def answer(*args, **kwargs):
            self.reached.set()
            self.release.wait(WAIT)
            archive.archive_turn(self.config, user, "late reply", [])
            return "late reply", [], {}, None

        patcher = unittest.mock.patch.object(brain, "turn_answer", side_effect=answer)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start_job(self, chat_id, headers=None, user="late message"):
        status, body = self.call("POST", "/v1/chat/jobs", {"model": "arty", "messages": [{"role": "user", "content": user}],
                                                          "chat_id": chat_id, "client": "ios"}, headers=headers)
        self.assertEqual(status, 202)
        self.assertTrue(self.reached.wait(WAIT))
        return body["id"]

    def finish_job(self, job_id):
        self.release.set()
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            if self.call("GET", f"/v1/chat/jobs/{job_id}")[1].get("status") != "running":
                return
            time.sleep(0.05)
        self.fail("the chat job did not finish")

    def test_it_deletes_one_chat_and_leaves_the_others(self):
        self.say(FIRST, "test message one", "first reply")
        self.say(FIRST, "test message two", "second reply")
        self.say(SECOND, "keep this", "kept reply")
        archive.archive_turn(self.config, "no chat at all", "older reply", [])
        status, body = self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual(status, 200)
        self.assertEqual(body["exchanges_removed"], 2)
        self.assertCountEqual(self.remaining(), ["keep this", "no chat at all"])

    def test_the_deleted_chat_is_gone_from_recall_and_recent_exchanges(self):
        self.say(FIRST, "pineapple regrets", "noted")
        self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual(archive.recall_records(self.config, "pineapple"), [])
        self.assertNotIn("pineapple", archive.recent_exchanges({**self.config, "recent_exchanges": 6}))

    def test_ratings_made_from_that_chat_go_too(self):
        self.say(FIRST, "rate this one", "rated reply")
        self.say(SECOND, "and this one", "other reply")
        for record in list(archive.archive_records(self.config)):
            ratings.saved(record, "up", "", "test")
        body = self.request(f"/v1/conversations/{FIRST}")[1]
        self.assertEqual(body["ratings_removed"], 1)
        self.assertEqual([row["user"] for row in ratings.exported()[0]], ["and this one"])

    def test_a_failed_rewrite_leaves_no_orphan_ratings_and_a_retry_finishes_the_job(self):
        self.say(FIRST, "rate this one", "rated reply")
        for record in list(archive.archive_records(self.config)):
            ratings.saved(record, "up", "", "test")
        with unittest.mock.patch.object(archive, "write_replacing", side_effect=OSError("disk full")):
            self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 500)
        self.assertEqual(ratings.exported()[0], [])
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        self.assertEqual(self.remaining(), [])

    def test_the_archive_file_keeps_its_mode_when_rewritten(self):
        self.say(FIRST, "gone", "reply")
        self.say(SECOND, "kept", "reply")
        path = next(Path(self.config["conversations_dir"]).glob("*.jsonl"))
        os.chmod(path, 0o640)
        self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        self.assertEqual(self.remaining(), ["kept"])

    def test_the_rewrite_is_flushed_to_disk_before_it_replaces_the_file(self):
        self.say(FIRST, "gone", "reply")
        self.say(SECOND, "kept", "reply")
        with unittest.mock.patch.object(brain.unread_time, "note"), \
                unittest.mock.patch.object(archive.os, "fsync", wraps=os.fsync) as synced:
            self.request(f"/v1/conversations/{FIRST}")
        synced.assert_called_once()

    def test_replay_records_made_through_a_real_turn_are_dropped(self):
        self.blocked_turn()
        self.release.set()
        job_id = self.start_job(FIRST, headers={brain.TURN_ID_HEADER: "turn-1"})
        self.finish_job(job_id)
        self.assertEqual(len(turn_records.records.items), 1)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        self.assertEqual(len(turn_records.records.items), 0)

    def test_the_record_of_which_reminders_a_reply_made_goes_too(self):
        self.say(FIRST, "remind me at six", "Done")
        held = brain.conversation_key([], "", brain.Caller("", archive.chat_key(FIRST), brain.TURN_OWNER))
        turn = reminder_replies.Turn(held, [{"role": "user", "content": "remind me at six"}])
        turn.reminders.append((1, 1.0))
        turn.keep("Done")
        asked = [{"role": "user", "content": "remind me at six"}, {"role": "assistant", "content": "Done"},
                 {"role": "user", "content": "never mind"}]
        self.assertNotEqual(reminder_replies.told_before(held, asked), reminder_replies.NOTHING)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        self.assertEqual(reminder_replies.told_before(held, asked), reminder_replies.NOTHING)
        self.assertIsNone(store.reminder_reply(*reminder_replies.key_of(held, "Done", "remind me at six")))

    def test_a_reminder_record_that_cannot_be_forgotten_still_lets_the_delete_finish(self):
        self.say(FIRST, "remind me at six", "Done")
        self.say(SECOND, "remind me at seven", "Done")
        held = brain.conversation_key([], "", brain.Caller("", archive.chat_key(SECOND), brain.TURN_OWNER))
        store.keep_reminder_reply(held, "kept", {"reminders": [[2, 2.0]]}, reminder_replies.MOST_KEPT)
        with unittest.mock.patch.object(store, "forget_reminder_replies", side_effect=sqlite3.OperationalError("locked")):
            self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        self.assertEqual(self.request(f"/v1/conversations/{SECOND}")[0], 200)
        self.assertIsNone(store.reminder_reply(held, "kept"))

    def test_no_table_or_file_keeps_a_word_of_a_deleted_chat_whose_turn_changed_something(self):
        self.say(FIRST, "send the quinces", "Sent the quinces.")
        chat = archive.chat_key(FIRST)
        turn = turns_taken.Turn(turns_taken.Asked("a turn", "a person", chat, "", may_keep_words=lambda: True))
        turn.step_finished(turn.step_started("workspace__gmail_send"), turns_taken.DONE, "Sent the quinces.")
        self.assertIn("quinces", self.everything_kept())
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        kept = self.everything_kept()
        self.assertIn(turn.id, kept)
        for word in ("quinces", "gmail", "a person", FIRST, chat):
            self.assertNotIn(word, kept)

    def everything_kept(self):
        with store.connect() as connection:
            tables = [row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            rows = [str(tuple(row)) for table in tables for row in connection.execute(f'SELECT * FROM "{table}"')]
        return "\n".join([*rows, *(path.read_text() for path in Path(self.config["conversations_dir"]).rglob("*") if path.is_file())])

    def test_an_unknown_id_is_a_404(self):
        self.say(FIRST, "something", "reply")
        status, body = self.request("/v1/conversations/never-heard-of-it")
        self.assertEqual(status, 404)
        self.assertIn("no such conversation", body["error"]["message"])
        self.assertEqual(self.remaining(), ["something"])

    def test_deleting_twice_is_a_404_the_second_time(self):
        self.say(FIRST, "something", "reply")
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 404)

    def test_a_key_that_is_not_the_owner_is_refused(self):
        self.say(FIRST, "something", "reply")
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}", key="not-a-key")[0], 401)
        self.assertEqual(self.remaining(), ["something"])

    def test_a_request_from_another_account_is_refused(self):
        self.say(FIRST, "something", "reply")
        status, _ = self.request(f"/v1/conversations/{FIRST}", headers={brain.OTHER_ACCOUNT_HEADER: brain.OTHER_ACCOUNT_MARK})
        self.assertEqual(status, 403)
        self.assertEqual(self.remaining(), ["something"])

    def test_a_chat_job_without_a_turn_id_blocks_the_delete_until_it_finishes(self):
        self.say(FIRST, "earlier", "reply")
        self.blocked_turn()
        job_id = self.start_job(FIRST)
        status, body = self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual(status, 409)
        self.assertIn("still replying", body["error"]["message"])
        self.assertEqual(self.remaining(), ["earlier"])
        self.finish_job(job_id)
        self.assertEqual(self.remaining(), ["late message", "earlier"])
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[1]["exchanges_removed"], 2)
        self.assertEqual(self.remaining(), [])

    def test_a_direct_completion_without_a_turn_id_blocks_the_delete_until_it_finishes(self):
        self.say(FIRST, "earlier", "reply")
        self.blocked_turn()
        worker = threading.Thread(target=self.call, args=("POST", "/v1/chat/completions",
                                  {"model": "arty", "messages": [{"role": "user", "content": "late message"}], "chat_id": FIRST}))
        worker.start()
        self.assertTrue(self.reached.wait(WAIT))
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 409)
        self.release.set()
        worker.join(WAIT)
        status, body = self.request_once_the_reply_has_ended(f"/v1/conversations/{FIRST}")
        self.assertEqual((status, body.get("exchanges_removed")), (200, 2))

    def test_a_reply_running_in_another_chat_does_not_block_the_delete(self):
        self.say(FIRST, "something", "reply")
        self.blocked_turn()
        job_id = self.start_job(SECOND)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)
        self.finish_job(job_id)

    def test_while_the_disk_sticks_in_a_delete_only_that_chat_waits(self):
        self.say(FIRST, "gone", "reply")
        write, deleted, begun = archive.write_replacing, [], {FIRST: threading.Event(), SECOND: threading.Event()}

        def stuck(*given):
            self.reached.set()
            self.release.wait(WAIT)
            write(*given)

        def begin(chat_id):
            with archive.in_chat(archive.chat_key(chat_id)):
                begun[chat_id].set()

        with unittest.mock.patch.object(archive, "write_replacing", side_effect=stuck):
            deleting = threading.Thread(target=lambda: deleted.append(self.request(f"/v1/conversations/{FIRST}")[0]))
            deleting.start()
            self.assertTrue(self.reached.wait(WAIT))
            for chat_id in begun:
                threading.Thread(target=begin, args=(chat_id,), daemon=True).start()
            self.assertTrue(begun[SECOND].wait(1))
            self.assertFalse(begun[FIRST].wait(0.2))
            self.release.set()
            deleting.join(WAIT)
        self.assertTrue(begun[FIRST].wait(WAIT))
        self.assertEqual((deleted, self.remaining()), ([200], []))

    def test_a_delete_that_fails_lets_its_chat_reply_again(self):
        self.say(FIRST, "kept", "reply")
        with unittest.mock.patch.object(archive, "write_replacing", side_effect=OSError("disk full")), self.assertRaises(OSError):
            archive.remove_chat(self.config, archive.chat_key(FIRST))
        begun = threading.Event()
        threading.Thread(target=lambda: (archive.begin_chat(archive.chat_key(FIRST)), begun.set()), daemon=True).start()
        self.assertTrue(begun.wait(1))
        archive.end_chat(archive.chat_key(FIRST))

    def test_new_exchanges_in_another_chat_during_a_blocked_delete_attempt_are_never_lost(self):
        self.say(FIRST, "old", "reply")
        self.blocked_turn()
        job_id = self.start_job(FIRST)
        workers = [threading.Thread(target=self.say, args=(SECOND, f"new {number}", "reply")) for number in range(10)]
        for worker in workers:
            worker.start()
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 409)
        for worker in workers:
            worker.join()
        self.finish_job(job_id)
        self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual(sorted(self.remaining()), sorted(f"new {number}" for number in range(10)))

    def test_a_turn_tags_what_it_archives_with_its_chat(self):
        caller = brain.Caller("", archive.chat_key(FIRST), brain.TURN_OWNER)

        def answer(*args, **kwargs):
            archive.archive_turn(self.config, "tagged by the turn", "reply", [])
            return "reply", [], {}, None

        with unittest.mock.patch.object(brain, "turn_answer", side_effect=answer):
            brain.run_turn([{"role": "user", "content": "tagged by the turn"}], caller=caller)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[1]["exchanges_removed"], 1)

    def test_an_undo_reply_is_tagged_with_its_chat(self):
        caller = brain.Caller("", archive.chat_key(FIRST), brain.TURN_OWNER)
        with unittest.mock.patch.object(brain.held_actions, "undo_reply", return_value="Undone."):
            brain.run_turn([{"role": "user", "content": "undo"}], caller=caller)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[1]["exchanges_removed"], 1)

    def test_a_queued_reply_is_tagged_and_so_is_its_later_answer_and_a_delete_cancels_it(self):
        caller = brain.Caller("", archive.chat_key(FIRST), brain.TURN_OWNER)
        messages = [{"role": "user", "content": "a long question"}, {"role": "assistant", "content": "offer"},
                    {"role": "user", "content": "yes"}]
        queued = unittest.mock.patch.object(brain.later_queue, "follows_an_offer", return_value=True), \
            unittest.mock.patch.object(brain.later_queue, "after_offer", side_effect=lambda *a, **k: (
                brain.later_queue.add(self.config, "a long question", [], "ios") and (brain.later_queue.QUEUED_REPLY, "Queued.")))
        with queued[0], queued[1]:
            brain.run_turn(messages, caller=caller)
        self.assertEqual(self.remaining(), ["yes"])
        item = later_queue.claim_next()
        self.assertEqual(item["chat"], caller.chat)

        def later_turn(*args, **kwargs):
            archive.archive_turn(self.config, "a long question", "later answer", [])
            return "later answer", [], {}, None

        with unittest.mock.patch.object(later_queue.notify, "send"):
            later_queue.answer_one(item, later_turn)
        self.assertEqual(sorted(self.remaining()), ["a long question", "yes"])
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[1]["exchanges_removed"], 2)

    def test_a_delete_cancels_an_answer_still_waiting_in_the_later_queue(self):
        with archive.in_chat(archive.chat_key(FIRST)):
            later_queue.add(self.config, "waiting question", [], "ios")
        status, body = self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual((status, body["queued_answers_cancelled"]), (200, 1))
        self.assertIsNone(later_queue.claim_next())

    def test_the_delete_lists_the_facts_learned_from_that_chat_only(self):
        self.say(FIRST, "I bought a new bike today", "nice")
        self.say(SECOND, "I live in Leeds these days", "ok")
        self.say(FIRST, "ok", "short")
        self.learn("Has a bike", "I bought a new bike today")
        self.learn("Lives in Leeds", "I live in Leeds these days")
        self.learn("Likes tea", "ok")
        body = self.request(f"/v1/conversations/{FIRST}")[1]
        self.assertEqual(body["facts_learned"], [{"entity": "Robin", "fact": "Has a bike"}])
        self.assertEqual(self.facts_in_memory(), ["Has a bike", "Lives in Leeds", "Likes tea"])

    def test_a_chat_with_no_linked_facts_lists_none(self):
        self.say(FIRST, "I bought a new bike today", "nice")
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[1]["facts_learned"], [])

    def test_the_forget_call_removes_only_the_chosen_facts(self):
        self.learn("Has a bike", "I bought a new bike today")
        self.learn("Lives in Leeds", "I live in Leeds these days")
        status, body = self.call("POST", "/v1/memory/forget-learned", {"facts": [{"entity": "Robin", "fact": "Has a bike"}]})
        self.assertEqual((status, body["removed"]), (200, 1))
        self.assertEqual(self.facts_in_memory(), ["Lives in Leeds", "Likes tea"])

    def test_the_forget_call_will_not_remove_a_fact_arty_never_learned_itself(self):
        status, body = self.call("POST", "/v1/memory/forget-learned", {"facts": [{"entity": "Robin", "fact": "Likes tea"}]})
        self.assertEqual((status, body["removed"]), (200, 0))
        self.assertIn("Likes tea", self.facts_in_memory())

    def test_the_forget_call_needs_the_owner_key_and_a_valid_list(self):
        self.learn("Has a bike", "I bought a new bike today")
        asked = {"facts": [{"entity": "Robin", "fact": "Has a bike"}]}
        self.assertEqual(self.call("POST", "/v1/memory/forget-learned", asked, key="not-a-key")[0], 401)
        self.assertIn("Has a bike", self.facts_in_memory())
        for bad in ({}, {"facts": []}, {"facts": "Has a bike"}, {"facts": ["Has a bike"]}, {"facts": [{"entity": "Robin"}]}):
            with self.subTest(bad=bad):
                self.assertEqual(self.call("POST", "/v1/memory/forget-learned", bad)[0], 400)

    def test_a_fact_added_by_hand_is_never_forgotten_through_the_chat_offer(self):
        self.call("POST", "/v1/memory/add", {"entity": "Robin", "fact": "Owns a red kayak"})
        status, body = self.call("POST", "/v1/memory/forget-learned", {"facts": [{"entity": "Robin", "fact": "Owns a red kayak"}]})
        self.assertEqual((status, body["removed"]), (200, 0))
        self.assertIn("Owns a red kayak", self.facts_in_memory())

    def test_a_fact_edited_by_hand_is_never_forgotten_through_the_chat_offer(self):
        self.learn("Likes tea", "I really like my tea")
        self.call("POST", "/v1/memory/edit", {"entity": "Robin", "old": "Likes tea", "new": "Likes green tea"})
        status, body = self.call("POST", "/v1/memory/forget-learned", {"facts": [{"entity": "Robin", "fact": "Likes green tea"}]})
        self.assertEqual((status, body["removed"]), (200, 0))
        self.assertIn("Likes green tea", self.facts_in_memory())

    def test_an_entity_made_by_hand_is_never_removed_with_its_last_forgotten_fact(self):
        self.call("POST", "/v1/memory/add", {"entity": "Kayak", "fact": "Is red"})
        self.learn("Is red", "Kayak is red as far as I know")
        memory_facts.note_learned("Kayak", "Has a paddle", said_mark=recall_left_out.message_mark("the kayak has a paddle"))
        self.call("POST", "/v1/memory/forget-learned", {"facts": [{"entity": "Kayak", "fact": "Has a paddle"}]})
        self.assertIsNotNone(self.memory.named("Kayak"))

    def test_a_queued_answer_already_being_answered_makes_the_chat_count_as_replying(self):
        self.say(FIRST, "earlier", "reply")
        with archive.in_chat(archive.chat_key(FIRST)):
            later_queue.add(self.config, "a question", [], "ios")
        item = later_queue.claim_next()
        status, body = self.request(f"/v1/conversations/{FIRST}")
        self.assertEqual(status, 409)
        self.assertIn("still replying", body["error"]["message"])
        self.assertEqual(self.remaining(), ["earlier"])
        later_queue.finish(item["id"], later_queue.DONE, "answer")
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)

    def test_a_job_thread_that_cannot_start_does_not_leave_the_chat_looking_busy(self):
        self.say(FIRST, "earlier", "reply")
        caller = brain.Caller("", archive.chat_key(FIRST), brain.TURN_OWNER)

        class NeverStarts:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")

        with unittest.mock.patch.object(brain.threading, "Thread", NeverStarts), self.assertRaises(RuntimeError):
            brain.chat_jobs.start([{"role": "user", "content": "hello"}], "arty", "ios", caller=caller)
        self.assertEqual(self.request(f"/v1/conversations/{FIRST}")[0], 200)

    def test_a_job_that_blows_up_still_releases_its_chat(self):
        caller = brain.Caller("", archive.chat_key(FIRST), brain.TURN_OWNER)
        archive.begin_chat(caller.chat)
        with unittest.mock.patch.object(brain.ChatJobs, "_answer_job", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
            brain.chat_jobs._run("job", [], "arty", "ios", False, caller, None, None)
        self.assertEqual(archive.replying_chats, {})

    def test_the_facts_list_waits_for_a_memory_extraction_still_running(self):
        self.say(FIRST, "I bought a new bike today", "nice")
        holding, proceed = threading.Event(), threading.Event()

        def slow_extraction():
            with memory_facts.memory_lock:
                holding.set()
                proceed.wait(WAIT)
                self.learn("Has a bike", "I bought a new bike today")

        extraction = threading.Thread(target=slow_extraction)
        extraction.start()
        self.assertTrue(holding.wait(WAIT))
        threading.Timer(0.5, proceed.set).start()
        body = self.request(f"/v1/conversations/{FIRST}")[1]
        extraction.join()
        self.assertEqual(body["facts_learned"], [{"entity": "Robin", "fact": "Has a bike"}])


if __name__ == "__main__":
    unittest.main()
