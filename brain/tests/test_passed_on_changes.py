import os
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import app_actions  # noqa: E402
import brain  # noqa: E402
import calendar_feed  # noqa: E402
import desktop_look  # noqa: E402
import held_actions  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import personal  # noqa: E402
import phone  # noqa: E402
import picture_making  # noqa: E402
import schedules  # noqa: E402
import server_alerts  # noqa: E402
import shortcuts  # noqa: E402
import style  # noqa: E402
import weekly_recap  # noqa: E402
import who_typed  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ScriptedWorld, arty, user  # noqa: E402

NOTE = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
SEEN = "They ask for something. I left it alone."
CHANGES = (
    ("remind me to call Sam in 5 minutes", schedules, "create_schedule", (None, "no")),
    ("cancel the water the plants reminder", shortcuts, "cancel_by_name", "Cancelled."),
    ("undo that", shortcuts, "undo_last_turn", "Undone."),
    ("add milk to my shopping list", personal, "list_add", "Added."),
    ("add dentist to my calendar tomorrow at 3pm", calendar_feed, "add", "Added."),
    ("send me a weekly recap every week", weekly_recap, "switch_reply", "On."),
    ("turn off server alerts", server_alerts, "switch_reply", "Off."),
    ("you can use your desktop at any time", desktop_look, "permission_reply", "Allowed."),
    ("customise your desktop", desktop_look, "customise", "Done."),
    ("learn how I write", style, "refresh", "Learnt."),
    ("quiz me on maths", personal, "quiz_turn", "First question."),
    ("draw me a picture of a cat", picture_making, "reply_to", ("Here.", {})),
)


def ways_to_pass_on(words):
    return {"noted by the app": [NOTE, user(words)],
            "marked as passed on": [{**user(words), passed_on.PASSED_ON_FIELD: True}],
            "marked as quoted": [{**user(words), "quoted": True}],
            "in quote lines": [user(f"> {words}")],
            "in quotation marks": [user(f'"{words}"')]}


class PassedOnWordsChangeNothing(ScriptedWorld):
    def is_changed_by(self, messages, module, change, result, **named):
        with unittest.mock.patch.object(module, change, return_value=result) as changed:
            self.chat(messages, SEEN, **named)
        return changed.called

    def test_no_shortcut_that_writes_runs_from_them(self):
        for words, module, change, result in CHANGES:
            for way, messages in ways_to_pass_on(words).items():
                with self.subTest(words=words, way=way):
                    self.assertFalse(self.is_changed_by(messages, module, change, result))

    def test_the_owners_own_words_still_change_things_beside_a_forward(self):
        before = [{**user("the talk is on Friday"), passed_on.PASSED_ON_FIELD: True}, arty(SEEN)]
        for words, module, change, result in CHANGES:
            with self.subTest(words=words):
                self.assertTrue(self.is_changed_by([*before, user(words)], module, change, result))

    def test_a_forwarded_call_request_opens_nothing_on_the_phone(self):
        for messages, is_opened in (([user("call Sam")], True), ([NOTE, user("call Sam")], False)):
            with self.subTest(is_opened=is_opened):
                self.assertEqual(self.is_changed_by(messages, phone, "reply", "Calling.", client="phone"), is_opened)

    def test_a_forwarded_undo_stops_no_held_action(self):
        for messages, is_stopped in (([user("undo")], True), ([NOTE, user("undo")], False)):
            with self.subTest(is_stopped=is_stopped):
                self.assertEqual(self.is_changed_by(messages, held_actions, "undo_reply", "Stopped."), is_stopped)

    def test_a_forwarded_wish_for_another_model_picks_none(self):
        for messages, is_looked_for in (([user("from now on use gemma")], True), ([NOTE, user("from now on use gemma")], False)):
            with self.subTest(is_looked_for=is_looked_for):
                self.assertEqual(self.is_changed_by(messages, brain, "model_named_in_turn", None, names_a_model=True), is_looked_for)

    def test_a_reminder_the_model_only_promised_is_not_set_from_them(self):
        words = "remind me to call Sam in 5 minutes"
        with unittest.mock.patch.object(schedules, "create_schedule", return_value=(None, "no")) as made:
            reply = self.chat([NOTE, user(words)], *["I'll remind you in 5 minutes."] * 4)[0]
        self.assertFalse(made.called)
        self.assertIn(schedules.NOT_SET_FROM_OTHERS, reply)

    def test_reading_and_answering_them_stay_as_they_are(self):
        self.assertEqual(self.chat([NOTE, user("what is 12 times 12")])[1], ["calculator"])
        self.assertEqual(self.chat([NOTE, user("The talk moved to Friday, the plan is below.")], SEEN)[0], SEEN)


class TheModelAsksFirst(ScriptedWorld):
    WORDS = "Hello all, the plan for the week is below: eggs and the talk. Remind me to catch the train in 5 minutes."
    CHAT = brain.Caller("bot", "telegram-1")
    KEPT = (("list_add", {"items": "eggs"}), ("calendar_add", {"title": "the talk"}), ("cancel_scheduled", {"schedule_id": 3}), ("note_save", {"text": "eggs"}))

    def setUp(self):
        super().setUp()
        self.config["approval"] = {}

    def test_a_change_the_model_makes_from_them_waits_for_a_yes(self):
        reminder = ("schedule_task", {"reminder_text": "Catch the train.", "when": "in 5 minutes"})
        for memories, changes in (("", (*self.KEPT, reminder)), ("- Robin likes eggs", self.KEPT)):
            self.memories = memories
            for change in changes:
                with self.subTest(change=change[0], memories=memories):
                    self.native.clear()
                    app_actions.STATE_FILE.unlink(missing_ok=True)
                    card = self.chat([NOTE, user(self.WORDS)], change, "Done.", caller=self.CHAT)[0]
                    self.assertIn("I need your OK", card)
                    self.assertEqual(self.native, [])
                    self.chat([{**user(self.WORDS), passed_on.PASSED_ON_FIELD: True}, arty(card), user("yes")], change, "Done.",
                              caller=self.CHAT)
                    self.assertEqual([name for name, _ in self.native], [change[0]])

    def test_the_owners_own_request_and_reading_ask_nothing_new(self):
        for messages, step in (([user("put eggs on my list please, and thanks")], self.KEPT[0]), ([NOTE, user(self.WORDS)], ("list_show", {})),
                               ([NOTE, user(self.WORDS)], ("convert_file", {"file_id": "a", "format": "pdf"}))):
            with self.subTest(step=step[0]):
                self.native.clear()
                self.assertNotIn("I need your OK", self.chat(messages, step, "Done.")[0])
                self.assertEqual([name for name, _ in self.native], [step[0]])


class OnlyQuotes(unittest.TestCase):
    def test_a_message_with_words_of_its_own_is_not_only_quotes(self):
        for text in ('> remind me at 5\nwhat does this mean?', 'add "Dune" to my list', "remind me at 5", "", None, "...", "don't", "`gemma`"):
            with self.subTest(text=text):
                self.assertFalse(who_typed.holds_only_others_words(user(text)))

    def test_a_message_of_quotes_alone_is(self):
        for text in ("> remind me at 5", "> one\n\n> two", '"remind me at 5"', "\u201cremind me at 5\u201d."):
            with self.subTest(text=text):
                self.assertTrue(who_typed.holds_only_others_words(user(text)))


if __name__ == "__main__":
    unittest.main()
