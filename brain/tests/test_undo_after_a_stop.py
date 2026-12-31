import contextlib
import json
import sqlite3
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import made_things  # noqa: E402
import personal  # noqa: E402
import reminder_replies  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import turn_records  # noqa: E402
import turns_taken  # noqa: E402
import undo  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, reply_of, user  # noqa: E402
from test_review_brain import Server  # noqa: E402
from test_small_steps import CLEAR, SOAP, Kept  # noqa: E402

WAIT_SECONDS = 20
POLL_SECONDS = 0.02
WINE, TICK, TALK = "Add wine to my shopping list", "Tick the soap off my shopping list.", "Tell me about gardens."
SOAP_IS_BACK = 'Undone: I put "soap" back on the shopping list.'
LOOK = ("list_show", {"list": "shopping"})
ENGINE_IS_DOWN = RuntimeError("the engine is down")
IS_LOCKED = sqlite3.OperationalError("database is locked")
MOST_WAITED_SECONDS = 1.0
NORMAL = 1


class UndoOverHttp(Kept, Server):
    def setUp(self):
        Kept.setUp(self)
        Server.setUp(self)
        self.reached, self.release, self.asked = threading.Event(), threading.Event(), 0
        self.addCleanup(self.release.set)
        self.enterContext(unittest.mock.patch.object(brain, "archive_turn", side_effect=archive.archive_turn))
        self.enterContext(unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs()))
        self.steps = []
        for name in ("hub", "tool_list"):
            self.enterContext(unittest.mock.patch.object(connections, name, self.hub))
        self.enterContext(unittest.mock.patch.object(connections, "http_json", side_effect=lambda *args, **named: self.next_reply()))
        self.enterContext(unittest.mock.patch.object(connections, "stream_chat", side_effect=lambda body, on_text, *args, **named: self.next_reply(on_text)))
        self.forget_what_is_in_memory()
        with store.connect() as connection:
            connection.execute("DELETE FROM asked_turns")
        self.addCleanup(self.forget_what_is_in_memory)

    def next_reply(self, on_text=lambda text: None):
        reply = reply_of(self.steps.pop(0) if self.steps else "Finished.")
        if written := reply["message"]["content"]:
            on_text(written)
        return reply

    def forget_what_is_in_memory(self):
        isolated_state.forget_turns()

    def notes_a_turn(self, chat, made_in, limits=turn_limits.UNLIMITED):
        with turn_limits.for_turn(limits), made_things.made_for("phone", made_in), reminder_replies.for_turn(chat, [user(TICK)]):
            isolated_state.wait_for_the_turn_notes()

    def noted(self):
        with store.connect() as connection:
            return [row["turn"] for row in connection.execute("SELECT turn FROM asked_turns ORDER BY rowid")]

    def left(self):
        return [row["item"] for row in personal.open_items("shopping")]

    def begin(self, said, chat, *steps):
        self.asked += 1
        self.turn = {"turn_id": f"undo-turn-{self.asked:04}", **({"chat_id": chat} if chat else {})}
        self.steps = list(steps)
        status, body = self.request("POST", "/v1/chat/jobs", {"messages": said, **self.turn})
        self.assertEqual(status, 202, body)
        return json.loads(body)["id"]

    def finished(self, job):
        until = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < until:
            state = json.loads(self.request("GET", f"/v1/chat/jobs/{job}")[1])
            if state["status"] != "running":
                return state
            time.sleep(POLL_SECONDS)
        self.fail("the job never ended")

    def say(self, said, words, chat, *steps):
        said.append(user(words))
        reply = self.finished(self.begin(said, chat, *steps)).get("answer") or ""
        said.append(arty(reply))
        return reply

    def after_wine(self, chat):
        self.keep_things()
        self.forget_what_is_in_memory()
        said = []
        self.say(said, WINE, chat)
        self.assertIn("wine", self.left())
        return said

    def running(self):
        return next(record for record in turn_records.records.items.values() if record.is_running)

    def waits_after(self, name, written):
        does = self.native_results[name]

        def result(arguments):
            done = does(arguments)
            if written:
                self.running().add_text(written)
            self.reached.set()
            self.release.wait(WAIT_SECONDS)
            return done
        return unittest.mock.patch.dict(self.native_results, {name: result})

    def stopped(self, said, words, chat, step, written):
        self.reached.clear(), self.release.clear()
        said.append(user(words))
        with self.waits_after(step[0], written):
            job = self.begin(said, chat, step, "All done.")
            self.assertTrue(self.reached.wait(WAIT_SECONDS))
            record = self.running()
            self.assertEqual(self.request("POST", f"/v1/chat/turns/{self.turn['turn_id']}/stop", {"chat_id": chat} if chat else {})[0], 200)
            self.release.set()
            answer = self.finished(job).get("answer") or ""
            self.assertTrue(record.wait_until_finished(WAIT_SECONDS))
        self.assertEqual(answer, written)
        if answer:
            said.append(arty(answer))


class AfterARealStop(UndoOverHttp):
    WAYS = [(chat, written, restarts) for chat in ("a-chat-0001", "") for written in ("", "Ticking it off") for restarts in (False, True)]

    def test_what_the_stopped_turn_did_goes_back_and_nothing_older(self):
        for number, (chat, written, restarts) in enumerate(self.WAYS):
            with self.subTest(chat=chat, written=written, restarts=restarts):
                said = self.after_wine(chat and f"{chat}{number}")
                self.stopped(said, TICK, chat and f"{chat}{number}", SOAP, written)
                self.assertNotIn("soap", self.left())
                if restarts:
                    self.forget_what_is_in_memory()
                self.assertEqual(self.say(said, "undo that", chat and f"{chat}{number}"), SOAP_IS_BACK)
                self.assertIn("wine", self.left())

    def test_a_stopped_turn_that_did_nothing_leaves_the_older_one(self):
        for number, (chat, written, restarts) in enumerate(self.WAYS):
            with self.subTest(chat=chat, written=written, restarts=restarts):
                said = self.after_wine(chat and f"{chat}{number}")
                self.stopped(said, TALK, chat and f"{chat}{number}", LOOK, written)
                if restarts:
                    self.forget_what_is_in_memory()
                self.assertEqual(self.say(said, "undo that", chat and f"{chat}{number}"), shortcuts.NOTHING_TO_UNDO)
                self.assertIn("wine", self.left())

    def test_the_same_words_and_the_same_answer_as_before_mean_the_stopped_turn(self):
        said = self.after_wine("a-chat-0001")
        self.say(said, TICK, "a-chat-0001", SOAP, "Done.")
        personal.list_add("shopping", ["soap", "tea"])
        self.stopped(said, TICK, "a-chat-0001", LOOK, "Done.")
        self.assertEqual(self.say(said, "undo that", "a-chat-0001"), shortcuts.NOTHING_TO_UNDO)
        self.assertEqual(self.left().count("soap"), 1)

    def test_an_app_that_sends_only_the_newest_message_or_drops_the_stopped_one(self):
        for restarts in (False, True):
            for keeps in (0, 2):
                with self.subTest(restarts=restarts, keeps=keeps):
                    chat = f"a-chat-{restarts}{keeps}"
                    said = self.after_wine(chat)
                    self.stopped(said, TICK, chat, SOAP, "")
                    if restarts:
                        self.forget_what_is_in_memory()
                    reply = self.say(said[:keeps], "undo that", chat)
                    self.assertEqual(reply, shortcuts.CANT_TELL_WHAT_TO_UNDO if keeps else SOAP_IS_BACK)
                    self.assertIn("wine", self.left())

    def test_a_new_chat_does_not_take_what_was_done_before_the_stop(self):
        said = self.after_wine("a-chat-0001")
        self.stopped(said, TICK, "a-chat-0001", SOAP, "")
        self.assertEqual(self.say([], "undo that", "a-new-chat-0002"), shortcuts.CANT_TELL_WHAT_TO_UNDO)
        self.assertIn("wine", self.left())
        self.assertNotIn("soap", self.left())


class AfterAnErrorOrARestart(UndoOverHttp):
    def test_what_was_done_before_a_general_error_goes_back(self):
        for restarts in (False, True):
            with self.subTest(restarts=restarts):
                chat = f"a-chat-{restarts}"
                said = self.after_wine(chat)
                said.append(user(TICK))
                with unittest.mock.patch.object(brain, "tidy_answer", side_effect=ENGINE_IS_DOWN):
                    self.assertNotEqual(self.finished(self.begin(said, chat, SOAP, "Done."))["status"], "done")
                self.assertNotIn("soap", self.left())
                if restarts:
                    self.forget_what_is_in_memory()
                self.assertEqual(self.say(said, "undo that", chat), SOAP_IS_BACK)
                self.assertIn("wine", self.left())

    def test_a_finished_turn_goes_back_after_a_restart(self):
        said = self.after_wine("a-chat-0001")
        self.forget_what_is_in_memory()
        self.assertEqual(self.say(said, "undo that", "a-chat-0001"), 'Undone: I removed "wine" from the shopping list.')

    def test_a_deleted_chat_leaves_no_note_of_its_last_turn(self):
        self.after_wine("a-chat-0001")
        with store.connect() as connection:
            [chat] = [row["conversation"] for row in connection.execute("SELECT conversation FROM asked_turns")]
        reminder_replies.forget(chat)
        self.assertEqual((store.newest_asked_turn(""), list(reminder_replies._kept)), ("", []))

    def test_a_private_chat_and_a_test_leave_no_note_on_the_disk(self):
        for limits, left in ((turn_limits.Limits(private=True), ""), (turn_limits.Limits(test="a-test~00000000"), ""), (turn_limits.UNLIMITED, "a turn")):
            with self.subTest(limits=limits):
                self.notes_a_turn("a chat", "a turn", limits)
                self.assertEqual((store.newest_asked_turn(""), turns_taken._notes_to_save.waiting()), (left, []))

    def test_only_the_newest_notes_stay_on_the_disk(self):
        with unittest.mock.patch.object(turns_taken, "MOST_ASKED_KEPT", 2):
            for number in range(4):
                self.notes_a_turn(f"chat {number}", f"turn {number}")
        self.assertEqual(self.noted(), ["turn 2", "turn 3"])

    def test_a_turn_of_more_than_two_hours_ago_is_not_taken_back(self):
        said = self.after_wine("a-chat-0001")
        later = time.time() + undo.UNDO_WINDOW_SECONDS + 60
        with unittest.mock.patch.object(undo.time, "time", return_value=later):
            self.assertEqual(self.say(said, "undo that", "a-chat-0001"), shortcuts.CANT_TELL_WHAT_TO_UNDO)
        self.assertIn("wine", self.left())

    def test_a_chat_whose_last_turn_is_unknown_says_so(self):
        said = self.after_wine("a-chat-0001")
        with store.connect() as connection:
            connection.execute("DELETE FROM asked_turns")
        self.forget_what_is_in_memory()
        self.assertEqual(self.say(said, "undo that", "a-chat-0001"), shortcuts.CANT_TELL_WHAT_TO_UNDO)
        self.assertIn("wine", self.left())


class WhenTheNoteIsNotSavedInTime(UndoOverHttp):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.saves_again)
        self.saves_again()

    def saves_again(self):
        turns_taken._pause.until = float("-inf")

    def say_unsaved(self, said, words, chat, *steps):
        with unittest.mock.patch.object(turns_taken, "writing", side_effect=IS_LOCKED):
            self.say(said, words, chat, *steps)
            isolated_state.wait_for_the_turn_notes()
        self.saves_again()

    def test_a_locked_database_holds_no_turn_up(self):
        with contextlib.closing(sqlite3.connect(store.DB_FILE, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            before = time.monotonic()
            with made_things.made_for("phone", "a turn"), reminder_replies.for_turn("a chat", [user(TICK)]):
                took = time.monotonic() - before
            isolated_state.wait_for_the_turn_notes()
            other.execute("ROLLBACK")
        self.assertLess(took, MOST_WAITED_SECONDS)

    def test_what_is_in_memory_counts_at_once(self):
        for keeps in (0, 4):
            with self.subTest(keeps=keeps):
                chat = f"a-chat-{keeps}"
                said = self.after_wine(chat)
                self.say_unsaved(said, TICK, chat, SOAP, "Done.")
                self.assertEqual(self.say(said[:keeps], "undo that", chat), SOAP_IS_BACK)
                self.assertIn("wine", self.left())

    def test_after_a_restart_it_says_that_it_cannot_tell(self):
        for chat, words, keeps in (("a-chat", TALK, 0), ("a-chat", TALK, 4), ("a-chat", WINE, 0), ("a-chat", WINE, 4), ("", TALK, 4), ("", WINE, 4)):
            with self.subTest(chat=chat, words=words, keeps=keeps):
                chat = chat and f"{chat}-{len(words)}-{keeps}"
                said = self.after_wine(chat)
                with unittest.mock.patch.object(shortcuts.quick, "list_add", return_value=None):
                    self.say_unsaved(said, words, chat, "It is on there.")
                self.forget_what_is_in_memory()
                self.assertEqual(self.say(said[:keeps], "undo that", chat), shortcuts.CANT_TELL_WHAT_TO_UNDO)
                self.assertIn("wine", self.left())

    def test_a_restart_before_the_note_of_a_turn_that_had_begun(self):
        self.after_wine("a-chat-0001")
        turns_taken.Turn(turns_taken.Asked("cut off", "owner", archive.chat_key("a-chat-0001"), "")).begin()
        isolated_state.wait_for_the_turn_notes()
        turn_records.records.clear()
        reminder_replies._kept.clear()
        self.assertEqual(self.say([], "undo that", "a-chat-0001"), shortcuts.CANT_TELL_WHAT_TO_UNDO)
        self.assertIn("wine", self.left())

    def test_a_question_turned_down_before_the_restart_still_points_at_what_was_done(self):
        self.keep_things()
        said = []
        self.say(said, "Tick the soap off my shopping list and clear my shopping list.", "a-chat-0001", SOAP, CLEAR)
        self.assertIn("still done", self.say(said, "scrap that", "a-chat-0001"))
        self.forget_what_is_in_memory()
        self.assertEqual(self.say([], "undo that", "a-chat-0001"), SOAP_IS_BACK)

    def test_the_older_note_of_the_same_chat_is_not_taken_for_a_newer_turn(self):
        for chat in ("a chat", "another chat"):
            self.notes_a_turn("a chat", "an older turn")
            with unittest.mock.patch.object(turns_taken, "writing", side_effect=IS_LOCKED), made_things.made_for("phone", "a turn"), \
                    reminder_replies.for_turn(chat, [user("undo that")]):
                reminder_replies._kept.clear()
                self.assertEqual(reminder_replies.is_newer_than(""), chat == "another chat")
                isolated_state.wait_for_the_turn_notes()
            self.saves_again()

    def test_the_next_save_takes_the_note_along(self):
        with unittest.mock.patch.object(turns_taken, "writing", side_effect=IS_LOCKED):
            self.notes_a_turn("a chat", "a turn")
        self.assertEqual(self.noted(), [])
        self.saves_again()
        self.notes_a_turn("another chat", "another turn")
        self.assertEqual(self.noted(), ["a turn", "another turn"])

    def test_a_deleted_chat_takes_its_unsaved_note_along(self):
        with unittest.mock.patch.object(turns_taken, "writing", side_effect=IS_LOCKED):
            self.notes_a_turn("a chat", "a turn")
        reminder_replies.forget("a chat")
        self.saves_again()
        self.notes_a_turn("another chat", "another turn")
        self.assertEqual(self.noted(), ["another turn"])

    def test_the_note_goes_with_the_record_of_the_turn_and_waits_for_no_flush(self):
        seen, keep = [], store.keep_asked_turns

        def watched(connection, *rest):
            seen.append((connection.in_transaction, connection.execute("PRAGMA synchronous").fetchone()[0]))
            keep(connection, *rest)
        with unittest.mock.patch.object(store, "keep_asked_turns", watched):
            self.say([], TALK, "a-chat-0001", "Gardens are green.")
        self.assertEqual(set(seen), {(True, NORMAL)})

    def test_notes_that_cannot_be_read_leave_everything_as_it_is(self):
        self.after_wine("a-chat-0001")
        self.forget_what_is_in_memory()
        with unittest.mock.patch.object(turns_taken, "asked_last", side_effect=IS_LOCKED), \
                unittest.mock.patch.object(store, "newest_asked_turn", side_effect=IS_LOCKED):
            self.assertEqual(self.say([], "undo that", "a-chat-0001"), shortcuts.CANT_TELL_WHAT_TO_UNDO)
        self.assertIn("wine", self.left())


class ScrapThatLongAfter(UndoOverHttp):
    def test_it_does_not_say_that_nothing_else_was_changed(self):
        said = []
        self.assertIn(self.ASKS, self.say(said, "Tick the soap off my shopping list and clear my shopping list.", "a-chat-0001", SOAP, CLEAR))
        self.assertNotIn("soap", self.left())
        later = time.time() + undo.UNDO_WINDOW_SECONDS + 60
        with unittest.mock.patch.object(undo.time, "time", return_value=later):
            reply = self.say(said, "scrap that", "a-chat-0001")
        self.assertTrue(reply.startswith("I hadn't done that yet"), reply)
        self.assertNotIn("nothing else was changed", reply)
        self.assertIn("can't undo that any more", reply)


if __name__ == "__main__":
    unittest.main()
