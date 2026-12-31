import json
import sys
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import app_actions  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import calendar_feed  # noqa: E402
import made_things  # noqa: E402
import personal  # noqa: E402
import reminder_replies  # noqa: E402
import schedules  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import undo  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, user  # noqa: E402
from test_small_steps import CLEAR, SOAP, Kept  # noqa: E402

WINE = "Add wine to my shopping list"
NOT_DONE_YET = "I hadn't done that yet, I had only asked: "
DAY = 86400


class Chat:
    def __init__(self, world, name="", device="laptop", is_private=False):
        self.world, self.said, self.is_private = world, [], is_private
        self.caller = brain.Caller(device, name, device)

    def say(self, words, *steps):
        self.said.append(user(words))
        with turn_limits.for_turn(turn_limits.Limits(private=self.is_private)):
            reply = self.world.chat(self.said, *steps, caller=self.caller)[0]
        self.said.append(arty(reply))
        return reply


class UndoThat(Kept):
    def setUp(self):
        super().setUp()
        reminder_replies._kept.clear()
        self.records = []
        patcher = unittest.mock.patch.object(shortcuts, "archive_records", side_effect=lambda config: iter(self.records))
        patcher.start()
        self.addCleanup(patcher.stop)

    def left(self, name="shopping"):
        return [row["item"] for row in personal.open_items(name)]

    def titles(self):
        return [event["title"] for event in store.list_events()]

    def reminders(self):
        return [row["message"] for row in store.list_schedules() if row["message"]]

    def noted_in_the_archive(self, turn, *tools, **more):
        self.records = [{"time": datetime.now().isoformat(timespec="seconds"), "user": "hi", "assistant": "Done.", "tools": list(tools), "made_in": turn, **more}]


class NewlyAllowedStepsGoBack(UndoThat):
    def everything(self):
        with store.connect() as connection:
            return [[tuple(row) for row in connection.execute(f"SELECT {fields} FROM {table} ORDER BY id")] for table, fields in (
                ("list_items", "id, item, done"), ("events", "id, title, starts, ends"), ("schedules", "id, title, next_run"))]

    def test_one_undo_that_brings_everything_back(self):
        self.native_results.update({"calendar_remove": lambda arguments: calendar_feed.remove(**arguments), "cancel_scheduled": lambda arguments: schedules.cancel_active(**arguments)})
        for said, step in (("Mark the soap as bought.", SOAP), ("Tacha el soap de mi lista.", SOAP), ("Make the vet 4pm.", ("calendar_change", {"event_id": 1, "when": "Monday at 4pm"})),
                           ("Leg den Vet auf Mittwoch.", ("calendar_change", {"event_id": 1, "when": "Wednesday at 10:00"})),
                           ("Cancel the vet appointment.", ("calendar_remove", {"event_id": 1})), ("Cancel the garage reminder.", ("cancel_scheduled", {"schedule_id": 1}))):
            with self.subTest(said=said):
                self.keep_things()
                before, chat = self.everything(), Chat(self, said)
                self.assertNotIn(self.ASKS, chat.say(said, step))
                self.assertNotEqual(self.everything(), before)
                self.assertTrue(chat.say("undo that").startswith("Undone: "))
                self.assertEqual(self.everything(), before)


class OnlyWhatReallyHappened(UndoThat):
    def test_a_change_goes_back_and_is_named(self):
        for is_private in (False, True):
            for name in ("", "a chat"):
                with self.subTest(is_private=is_private, name=name):
                    reminder_replies._kept.clear()
                    before, chat = self.left(), Chat(self, name, is_private=is_private)
                    chat.say(WINE)
                    self.assertIn("wine", self.left())
                    self.assertEqual(chat.say("undo that"), 'Undone: I removed "wine" from the shopping list.')
                    self.assertEqual(self.left(), before)

    def test_a_step_that_was_only_asked_is_closed_and_nothing_older_is_touched(self):
        for is_private in (False, True):
            for words in ("scrap that", "undo that", "Take that back."):
                with self.subTest(is_private=is_private, words=words):
                    self.keep_things()
                    chat = Chat(self, f"{words} {is_private}", is_private=is_private)
                    chat.say(WINE)
                    self.assertIn(self.ASKS, chat.say("I got everything, clear my shopping list.", CLEAR))
                    reply = chat.say(words)
                    self.assertTrue(reply.startswith(NOT_DONE_YET), reply)
                    self.assertIn("nothing else was changed", reply)
                    self.assertIn("wine", self.left())
                    self.assertNotIn("Undone", chat.say("undo that"))
                    chat.say("yes", "What do you mean?")
                    self.assertIn("wine", self.left())

    def test_what_was_done_before_the_question_is_told_and_goes_back_with_the_next_undo(self):
        for is_private in (False, True):
            with self.subTest(is_private=is_private):
                self.keep_things()
                chat = Chat(self, f"a chat {is_private}", is_private=is_private)
                self.assertIn(self.ASKS, chat.say("Tick the soap off my shopping list and clear my packing list.", SOAP, ("list_clear", {"list": "packing"})))
                self.assertNotIn("soap", self.left())
                reply = chat.say("scrap that")
                self.assertTrue(reply.startswith(NOT_DONE_YET), reply)
                self.assertNotIn("nothing else was changed", reply)
                self.assertIn("is still done", reply)
                self.assertNotIn("soap", self.left())
                self.assertEqual(chat.say("undo that"), 'Undone: I put "soap" back on the shopping list.')
                self.assertEqual(self.left("packing"), ["socks", "tent"])

    def test_an_app_step_before_the_question_is_told_too(self):
        chat = Chat(self, "a chat")
        self.native_results["list_done"] = lambda arguments: app_actions.record("drive_save", '"shopping.txt" in My Drive', node_id=1) or "Saved."
        self.assertIn(self.ASKS, chat.say("Tick the soap off my shopping list and clear my packing list.", SOAP, ("list_clear", {"list": "packing"})))
        self.assertIn("is still done", chat.say("scrap that"))
        self.assertIn("shopping.txt", chat.say("undo that"))

    def test_a_reminder_set_before_the_question_stays(self):
        chat = Chat(self, "a chat")
        self.native_results["schedule_task"] = lambda arguments: schedules.create_schedule(arguments)[1]
        self.assertIn(self.ASKS, chat.say("The cat needs food tomorrow at 5pm, set that as a reminder. I got everything, clear my shopping list.",
                                          ("schedule_task", {"reminder_text": "Feed the cat", "when": "tomorrow at 5pm"}), CLEAR))
        self.assertIn("Feed the cat", self.reminders())
        self.assertTrue(chat.say("scrap that").startswith(NOT_DONE_YET))
        self.assertIn("Feed the cat", self.reminders())

    def test_a_step_that_was_refused_leaves_the_older_one(self):
        chat = Chat(self, "a chat")
        chat.say(WINE)
        chat.say("I got everything, clear my shopping list.", CLEAR)
        chat.say("no", "OK, I left it.")
        self.assertEqual(chat.say("undo that"), shortcuts.NOTHING_TO_UNDO)
        self.assertIn("wine", self.left())

    def test_a_step_that_failed_or_changed_nothing_leaves_the_older_one(self):
        for is_private in (False, True):
            with self.subTest(is_private=is_private):
                self.keep_things()
                chat = Chat(self, f"a chat {is_private}", is_private=is_private)
                chat.say(WINE)
                chat.say("Tick the soap off my shopping list.", ("list_done", {"list": "shopping", "items": ["gloves"]}), "That isn't on it.")
                self.assertEqual(chat.say("undo that"), shortcuts.NOTHING_TO_UNDO)
                self.assertIn("wine", self.left())

    def test_plain_talk_in_between_leaves_the_older_one(self):
        chat = Chat(self, "a chat")
        chat.say(WINE)
        chat.say("Tell me about gardens.", "Gardens are green.")
        self.assertEqual(chat.say("undo that"), shortcuts.NOTHING_TO_UNDO)
        self.assertIn("wine", self.left())

    def test_a_second_undo_takes_nothing_more(self):
        chat = Chat(self, "a chat")
        chat.say(WINE)
        chat.say("Add tea to my shopping list")
        self.assertIn('"tea"', chat.say("undo that"))
        self.assertEqual(chat.say("undo that"), shortcuts.NOTHING_TO_UNDO)
        self.assertIn("wine", self.left())

    def test_a_tick_without_a_question_goes_back(self):
        chat = Chat(self, "a chat")
        chat.say("Tick the soap off my shopping list.", SOAP, "Done.")
        self.assertNotIn("soap", self.left())
        self.assertEqual(chat.say("undo that"), 'Undone: I put "soap" back on the shopping list.')
        self.assertIn("soap", self.left())


class FromWhere(UndoThat):
    def test_a_private_chat_leaves_what_another_chat_or_device_did(self):
        for other in (Chat(self, "another"), Chat(self, "", "phone"), Chat(self, "another private one", is_private=True), Chat(self, is_private=True)):
            for name in ("", "a chat"):
                with self.subTest(other=other.caller, is_private=other.is_private, name=name):
                    self.keep_things()
                    chat = Chat(self, name, "tablet", is_private=True)
                    chat.say("Tell me about gardens.", "Gardens are green.")
                    other.say(WINE)
                    self.assertEqual(chat.say("undo that"), shortcuts.NOTHING_TO_UNDO)
                    self.assertEqual(Chat(self, name, "tablet", is_private=True).say("undo that"), shortcuts.NOTHING_TO_UNDO)
                    self.assertIn("wine", self.left())

    def test_two_private_chats_that_look_the_same_take_nothing_from_each_other(self):
        chats = [Chat(self, is_private=True) for _ in range(2)]
        for chat in chats:
            chat.say("Tick the soap off my shopping list.", SOAP, "Done.")
            personal.list_add("shopping", ["soap"])
        before = self.left()
        self.assertEqual(chats[0].say("undo that"), shortcuts.NOTHING_TO_UNDO)
        self.assertEqual(self.left(), before)

    def test_the_same_words_twice_take_back_the_last_of_them_and_nothing_of_another_device(self):
        chat = Chat(self, "a chat")
        for _ in range(3):
            personal.list_add("shopping", ["soap"])
            chat.say("Tick the soap off my shopping list.", SOAP, "Done.")
        with made_things.made_for("phone", "a turn"):
            personal.list_add("shopping", ["wine"])
        self.noted_in_the_archive("a turn", "list_add")
        self.assertIn('put "soap" back on the shopping list', chat.say("undo that"))
        self.assertIn("wine", self.left())

    def test_a_chat_and_a_private_one_that_look_the_same_take_nothing_from_each_other(self):
        for private_goes_first in (True, False):
            with self.subTest(private_goes_first=private_goes_first):
                self.keep_things()
                reminder_replies._kept.clear()
                chat, private = Chat(self), Chat(self, is_private=True)
                for each in (private, chat) if private_goes_first else (chat, private):
                    each.say("Tick the soap off my shopping list.", SOAP, "Done.")
                    personal.list_add("shopping", ["soap"] if each is chat else ["soap", "tea"])
                    if each is private:
                        with store.connect() as connection:
                            its_turn = connection.execute("SELECT turn FROM kept_changes ORDER BY id DESC LIMIT 1").fetchone()["turn"]
                before = self.left()
                self.assertEqual(private.say("undo that"), shortcuts.NOTHING_TO_UNDO)
                self.assertEqual(self.left(), before)
                chat.say("undo that")
                with store.connect() as connection:
                    self.assertTrue(connection.execute("SELECT 1 FROM kept_changes WHERE turn = ?", (its_turn,)).fetchone())

    def test_a_private_chat_whose_turn_is_unknown_leaves_what_the_archive_names(self):
        with made_things.made_for("tablet", "a turn"):
            personal.list_add("shopping", ["wine"])
        self.noted_in_the_archive("a turn", "list_add")
        self.assertEqual(Chat(self, "a chat", "tablet", is_private=True).say("undo that"), shortcuts.NOTHING_TO_UNDO)
        self.assertIn("wine", self.left())

    def test_an_unknown_turn_is_never_the_newest_change(self):
        personal.list_add("shopping", ["wine"])
        personal.list_done("shopping", ["soap"])
        before = self.left()
        self.assertEqual(undo.undo_last(made_in=""), "")
        self.assertEqual(self.left(), before)

    def test_a_change_of_another_device_is_taken_back_by_name(self):
        with made_things.made_for("phone", "a turn"):
            personal.list_add("shopping", ["wine"])
        self.noted_in_the_archive("a turn", "list_add")
        self.assertEqual(Chat(self, "a new chat").say("undo that"), 'Undone: I removed "wine" from the shopping list.')

    def test_what_the_newest_record_did_not_change_is_left(self):
        with made_things.made_for("phone", "an older turn"):
            personal.list_add("shopping", ["wine"])
        for more in ({"tools": ["list_done"]}, {"tools": ["list_clear"], "made_in": ""}, {"tools": []}):
            with self.subTest(more=more):
                self.noted_in_the_archive("a newer turn", **{"assistant": "Nothing matches that.", **{key: value for key, value in more.items() if key != "tools"}})
                self.records[0]["tools"] = more["tools"]
                self.assertEqual(Chat(self, "a new chat").say("undo that"), shortcuts.NOTHING_TO_UNDO)
                self.assertIn("wine", self.left())

    def test_a_question_asked_in_another_chat_is_what_undo_means(self):
        with made_things.made_for("phone", "a turn"):
            personal.list_add("shopping", ["wine"])
        self.noted_in_the_archive("a turn", "list_clear", assistant=brain.policy.approval_question("emptying the shopping list"))
        self.assertTrue(Chat(self, "a new chat").say("undo that").startswith(NOT_DONE_YET))
        self.assertIn("wine", self.left())

    def test_what_another_chat_did_before_its_question_is_told_and_goes_back_with_the_next_undo(self):
        with made_things.made_for("phone", "a turn"):
            personal.list_add("shopping", ["wine"])
        self.noted_in_the_archive("a turn", "list_add", "list_clear", assistant=brain.policy.approval_question("emptying the shopping list"))
        chat = Chat(self, "a new chat")
        self.assertIn("is still done", chat.say("scrap that"))
        self.assertIn("wine", self.left())
        self.assertEqual(chat.say("undo that"), 'Undone: I removed "wine" from the shopping list.')

    def test_the_record_of_a_turn_says_which_one_it_was(self):
        with made_things.made_for("phone", "a turn"):
            archive.archive_turn(self.config, "hi", "hello", [])
        self.assertEqual(next(archive.archive_records(self.config))["made_in"], "a turn")

    def test_an_app_step_of_an_earlier_turn_is_not_offered(self):
        with made_things.made_for("phone", "an older turn"):
            app_actions.record("drive_save", '"shopping.txt" in My Drive', node_id=1)
        self.noted_in_the_archive("a newer turn", "drive_save")
        self.assertEqual(shortcuts.undo_last_turn({}), shortcuts.NOTHING_TO_UNDO)
        self.noted_in_the_archive("an older turn", "drive_save")
        self.assertIn("shopping.txt", shortcuts.undo_last_turn({}))


class AfterAStop(UndoThat):
    ENDINGS = (brain.turn_trace.StoppedByTheUser("stopped"), brain.main_calls.MainModelDown(brain.main_calls.MainModel("m"), "down"))

    def cut_short(self, chat, words, ending, written="", does=lambda: None):
        def answer(*args, **named):
            does()
            if written:
                args[4](written)
            raise ending
        chat.said.append(user(words))
        with unittest.mock.patch.object(brain, "turn_answer", side_effect=answer):
            return brain.run_turn(list(chat.said), on_text=lambda text: None, caller=chat.caller)[0]

    def ways_an_app_keeps_it(self, written, told):
        return ([], [arty(told)], *(([arty(written)], [arty(f"{written}\n\n{told}")]) if written else ()))

    def after_wine(self, name):
        self.keep_things()
        reminder_replies._kept.clear()
        chat = Chat(self, name)
        with unittest.mock.patch.object(brain, "archive_turn") as archived:
            chat.say(WINE)
        self.assertTrue(archived.called)
        with store.connect() as connection:
            self.noted_in_the_archive(connection.execute("SELECT turn FROM made_by WHERE kind = 'list_items' ORDER BY item DESC LIMIT 1").fetchone()["turn"], "list_add")
        return chat

    def test_undo_after_a_turn_that_was_cut_short_leaves_the_one_before(self):
        for ending in self.ENDINGS:
            for written in ("", "Gardens are"):
                for way in range(4 if written else 2):
                    with self.subTest(ending=ending, written=written, way=way):
                        chat = self.after_wine("a chat")
                        told = self.cut_short(chat, "Tell me about gardens.", ending, written)
                        chat.said += self.ways_an_app_keeps_it(written, told)[way]
                        self.assertEqual(chat.say("undo that"), shortcuts.NOTHING_TO_UNDO)
                        self.assertIn("wine", self.left())

    def test_undo_after_a_stop_takes_back_what_was_done_before_the_stop(self):
        chat = self.after_wine("a chat")
        self.cut_short(chat, "Tick the soap off my shopping list.", self.ENDINGS[0], does=lambda: personal.list_done("shopping", ["soap"]))
        self.assertEqual(chat.say("undo that"), 'Undone: I put "soap" back on the shopping list.')
        self.assertIn("wine", self.left())


class EditsMadeSince(UndoThat):
    def with_an_edited_event(self, **edits):
        self.keep_things()
        reminder_replies._kept.clear()
        chat = Chat(self, "a chat")
        chat.say("Add physio to my calendar tomorrow at 3pm")
        event = next(event for event in store.list_events() if event["title"].lower() == "physio")
        with made_things.made_for("phone"):
            calendar_feed.change(event["id"], **edits)
        return chat

    def test_it_asks_and_names_what_would_be_lost(self):
        for edits, named in (({"title": "Doctor"}, 'the new title "Doctor"'), ({"location": "Leeds"}, 'the new place "Leeds"'), ({"when": "in 5 days at 16:00"}, "16:00"),
                             ({"duration_minutes": 90}, "16:30")):
            with self.subTest(edits=edits):
                chat = self.with_an_edited_event(**edits)
                before = store.list_events()
                reply = chat.say("undo that")
                self.assertIn(named, reply)
                self.assertTrue(reply.endswith("Shall I remove it anyway?"), reply)
                self.assertEqual(store.list_events(), before)

    def test_a_yes_to_that_removes_it(self):
        chat = self.with_an_edited_event(title="Doctor")
        chat.say("undo that")
        self.assertEqual(chat.say("yes"), 'Undone: I removed the calendar event "Doctor".')
        self.assertNotIn("Doctor", self.titles())

    def test_anything_else_keeps_it(self):
        for words, steps in (("no", ("OK.",)), ("undo that", ()), ("scrap that", ())):
            with self.subTest(words=words):
                chat = self.with_an_edited_event(title="Doctor")
                chat.say("undo that")
                chat.say(words, *steps)
                self.assertIn("Doctor", self.titles())

    def test_a_yes_does_not_cover_a_newer_edit(self):
        chat = self.with_an_edited_event(title="Doctor")
        chat.say("undo that")
        number = next(event["id"] for event in store.list_events() if event["title"] == "Doctor")
        with made_things.made_for("phone"):
            calendar_feed.change(number, location="Leeds")
        self.assertIn('the new place "Leeds"', chat.say("yes"))
        self.assertIn("Doctor", self.titles())
        self.assertTrue(chat.say("yes").startswith("Undone: "))

    def test_a_yes_to_nothing_is_no_undo(self):
        chat = Chat(self, "a chat")
        chat.say(WINE)
        chat.say("yes", "What do you mean?")
        self.assertIn("wine", self.left())

    def test_a_ticked_item_and_a_moved_reminder_count_as_edited(self):
        for add, edit, named in ((lambda: personal.list_add("shopping", ["wine"]), lambda: personal.list_done("shopping", ["wine"]), "it was ticked off"),
                                 (lambda: store.create_schedule("Call Ash", "", None, "once", time.time() + DAY, message="Call Ash"),
                                  lambda: store.change_reminder(store.list_schedules()[-1]["id"], description="every Friday"), 'the new time "every Friday"')):
            with self.subTest(named=named):
                with store.connect() as connection:
                    connection.execute("DELETE FROM schedules")
                with made_things.made_for("phone", "a turn"):
                    add()
                with made_things.made_for("phone", "a later turn"):
                    edit()
                self.assertIn(named, undo.undo_last(made_in="a turn"))
                self.assertTrue(undo.undo_last(made_in="a turn", agreed_to=undo.undo_last(made_in="a turn")).startswith("Undone: "))

    def test_an_edit_in_the_same_message_needs_no_question(self):
        with made_things.made_for("phone", "a turn"):
            calendar_feed.add("Dentist", "tomorrow at 3pm")
            calendar_feed.change(next(event["id"] for event in store.list_events() if event["title"] == "Dentist"), title="Physio")
        self.assertEqual(undo.undo_last(made_in="a turn"), 'Undone: I removed the calendar event "Physio".')

    def test_a_new_thing_that_got_the_number_of_a_removed_one_stays(self):
        with made_things.made_for("phone", "a turn"):
            personal.note_save("the first one")
        with store.write_lock, store.connect() as connection:
            number = connection.execute("SELECT MAX(id) FROM notes").fetchone()[0]
            connection.execute("DELETE FROM notes WHERE id = ?", (number,))
            connection.execute("INSERT INTO notes (id, text, created) VALUES (?, 'a newer one', ?)", (number, time.time() + 1))
        self.assertEqual(undo.undo_last(made_in="a turn"), "")
        with store.connect() as connection:
            self.assertIn("a newer one", [row["text"] for row in connection.execute("SELECT text FROM notes")])

    def test_what_the_note_of_a_reply_keeps_on_disk_has_no_turn(self):
        with made_things.made_for("phone", "a turn"), reminder_replies.for_turn("a chat", [user("hi")]) as turn:
            reminder_replies.note_cancelled()
            turn.keep("Done.")
        with store.connect() as connection:
            self.assertEqual([sorted(json.loads(row["told"])) for row in connection.execute("SELECT told FROM reminder_replies")], [["has_cancelled", "if_dropped", "reminders"]])


if __name__ == "__main__":
    unittest.main()
