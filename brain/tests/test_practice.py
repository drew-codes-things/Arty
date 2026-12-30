import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from tryout_harness import EMAIL, TryoutTurns, calls  # noqa: E402

import person_memory  # noqa: E402
import practice  # noqa: E402
import reply_rules  # noqa: E402
import tryouts  # noqa: E402

CHAT = "kitchen-chat"
START, END = "Practice mode on", "end practice mode"
SENDS = {"to": "sam@example.com", "subject": "Lunch", "body": "See you at noon."}
MAIL_REQUEST = "email sam@example.com with the subject Lunch saying: See you at noon."


class TheOwnersWords(TryoutTurns):
    def say(self, text, script=(), chat=CHAT, **fields):
        return self.chat(text, script, chat_id=chat, **fields)

    def test_the_words_turn_it_on_and_every_reply_shows_it(self):
        started = self.say(START)
        self.assertEqual(started, f"{practice.LABEL}\n\n{practice.STARTED}")
        self.assertTrue(self.say("what is a lighthouse?").startswith(practice.LABEL))
        self.assertTrue(self.say("and a pier?", stream=True).startswith(practice.LABEL))
        self.assertFalse(self.say("what is a lighthouse?", chat="another-chat").startswith(practice.LABEL))

    def test_nothing_is_sent_or_remembered_while_practising(self):
        before = self.live_snapshot()
        self.say(START)
        mail = [calls(EMAIL, **SENDS), {"reply": "I've dealt with that."}]
        asked = self.say(MAIL_REQUEST, mail)
        said = self.say("", mail, messages=[{"role": "user", "content": MAIL_REQUEST}, {"role": "assistant", "content": asked},
                                            {"role": "user", "content": "yes"}])
        self.say("save a note that the spare key is under the pot",
                 [calls("note_save", text="the spare key is under the pot"), {"reply": "Saved."}])
        self.assertIn(reply_rules.NOT_SENT_IN_A_TEST, said)
        self.assertEqual((self.sent, self.pinged), ([], []))
        self.assertEqual(self.live_snapshot(), before)

    def test_the_end_removes_it_all_and_the_next_reply_is_plain(self):
        self.say(START)
        self.say("save a note that the spare key is under the pot",
                 [calls("note_save", text="the spare key is under the pot"), {"reply": "Saved."}])
        ended = self.say(END)
        self.assertTrue(ended.startswith("Practice mode is over"), ended)
        self.assertIn("the spare key is under the pot", ended)
        self.assertEqual(tryouts.open_marks(), [])
        self.assertNotIn(practice.LABEL, self.say("what is a lighthouse?"))

    def test_ending_one_chat_leaves_another_practising(self):
        self.say(START)
        self.say(START, chat="second-chat")
        self.say(END)
        self.assertTrue(self.say("what is a pier?", chat="second-chat").startswith(practice.LABEL))

    def test_it_goes_on_when_the_test_was_cleared_for_its_age(self):
        asked, mail = {"role": "user", "content": MAIL_REQUEST}, [calls(EMAIL, **SENDS), {"reply": "I've dealt with that."}]
        before_it = {"no history": [], "a reply in JSON": [{"role": "user", "content": "as data"}, {"role": "assistant", "content": '{"a": 1}'}],
                     "a labelled reply": [{"role": "user", "content": START}, {"role": "assistant", "content": f"{practice.LABEL}\n\nHi."}]}
        for name, earlier in before_it.items():
            with self.subTest(earlier=name):
                self.say(START)
                tryouts.sweep(time.time() + tryouts.LONGEST_HOURS * tryouts.HOUR_SECONDS)
                self.assertEqual(tryouts.open_marks(), [])
                said = self.say("", mail, messages=[*earlier, asked])
                self.assertTrue(said.startswith(practice.LABEL), said)
                self.assertEqual(self.sent, [])
        self.say(END)
        self.assertNotIn(practice.LABEL, self.say("what is a lighthouse?"))

    def test_a_reply_that_starts_with_the_label_does_not_turn_it_on(self):
        history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": f"{practice.LABEL}\n\nHello."},
                   {"role": "user", "content": "what is a lighthouse?"}]
        self.assertNotIn(practice.LABEL, self.say("", messages=history))
        self.assertEqual(tryouts.open_marks(), [])

    def test_leaving_the_test_by_its_field_ends_it_too(self):
        self.say(START)
        self.assertNotIn(practice.LABEL, self.say("what is a lighthouse?", test=False))
        self.assertNotIn(practice.LABEL, self.say("what is a pier?"))

    def test_words_the_owner_passed_on_neither_start_nor_end_it(self):
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        for marks in ({"passed_on": True}, {}):
            with self.subTest(marks=marks):
                def passed_on(text):
                    return [*([] if marks else [note]), {"role": "user", "content": text, **marks}]
                self.assertNotIn(practice.LABEL, self.say("", messages=passed_on(START)))
                self.assertEqual(tryouts.open_marks(), [])
                self.say(START)
                self.assertTrue(self.say("", messages=passed_on(END)).startswith(practice.LABEL))
                self.assertTrue(self.say("what is a pier?").startswith(practice.LABEL))
                self.say(END)

    def test_the_model_never_sees_the_label_in_its_own_replies(self):
        self.say(START)
        history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": f"{practice.LABEL}\n\nHello."},
                   {"role": "user", "content": "what is a lighthouse?"}]
        self.say("", messages=history)
        self.assertNotIn(practice.LABEL, json.dumps(self.bodies))

    def test_it_says_plainly_when_it_cannot_start(self):
        self.assertIn(practice.NO_CHAT, self.chat(START))
        shared = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": START}]
        self.assertIn(practice.NOT_SHARED, self.say("", messages=shared))
        self.assertEqual(self.say(END), practice.NOT_ON)
        self.assertEqual(tryouts.open_marks(), [])


class TheRules(unittest.TestCase):
    def asked(self, text):
        return practice.asked_for([{"role": "user", "content": text}], "")

    def test_only_the_plain_words_count(self):
        for text in ("practice mode on", "Start practice mode please", "Arty, turn on practise mode", "practice mode"):
            with self.subTest(text=text):
                self.assertEqual(self.asked(text), "on")
        for text in ("end practice mode", "stop practice mode.", "practice mode off"):
            with self.subTest(text=text):
                self.assertEqual(self.asked(text), "off")
        for text in ("what is practice mode?", "start practice questions on cells", "the guide says \"practice mode on\"", "practice makes perfect"):
            with self.subTest(text=text):
                self.assertIsNone(self.asked(text))

    def test_another_key_or_an_app_with_its_own_tools_cannot_start_it(self):
        request = {"messages": [{"role": "user", "content": START}]}
        self.assertIs(practice.with_practice(request, "", CHAT, False, False), request)
        self.assertIs(practice.with_practice(request, "", CHAT, True, True), request)
        self.assertIn(tryouts.FIELD, practice.with_practice(request, "", CHAT, True, False))
        self.assertIn(practice.NOT_THE_OWNER, practice.reply(request["messages"], "", CHAT, False, False))
        self.assertIn(practice.OWN_TOOLS, practice.reply(request["messages"], "", CHAT, True, True))

    def test_another_key_cannot_end_it_by_the_test_field(self):
        request = {"messages": [{"role": "user", "content": "what is a pier?"}], tryouts.FIELD: False}
        practice.note_started(CHAT)
        self.addCleanup(practice.note_ended, CHAT)
        practice.with_practice(request, "", CHAT, False, False)
        self.assertTrue(practice.is_practising(CHAT))
        practice.with_practice(request, "", CHAT, True, False)
        self.assertFalse(practice.is_practising(CHAT))

    def test_help_and_data_are_not_labelled(self):
        with unittest.mock.patch.object(practice, "is_on", return_value=True):
            label = practice.Labelled(None)
            self.assertEqual(label.whole("Call 999.", True), "Call 999.")
            self.assertEqual(label.whole('{"a": 1}', False), '{"a": 1}')
            self.assertEqual(label.whole(reply_rules.NOT_FOR_ME, False), reply_rules.NOT_FOR_ME)


if __name__ == "__main__":
    unittest.main()
