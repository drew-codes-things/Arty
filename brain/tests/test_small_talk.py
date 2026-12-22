import json
import sys
import unittest
from pathlib import Path

BRAIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import small_talk  # noqa: E402

GROUPS = json.loads((BRAIN_DIR / "brain.json").read_text())["tool_groups"]
SMALL = ("Wave at me!", "wave at me please", "Can you nod for me?", "Arty, shake your head", "Nod if you can hear me.", "Hi Arty!",
         "Hello, how are you?", "Good morning", "Thanks a lot", "Goodnight", "I love you", "You're so silly", "Smile!",
         "Can you look sad?", "Show me your happy face", "What's up?", "Are you ok?", "I passed my exam!", "My cat died", "ok",
         "That was funny", "Do you like tea?", "Look at me", "hi arty how are you", "ok thanks", "I'm so tired today", "look sad please",
         "Wave!", "nod twice")
JOBS = ("Email Sam that I am late", "Text mum I'm on my way", "Tell Sam I'm late", "Turn off the lights", "Lock the door",
        "Can you lock the door?", "Buy milk", "I need you to call Sam", "I'd like a table for two", "Wave at me and lock the door",
        "Thanks, now text mum", "Hi Arty, dim the lamp", "What is 17 times 4?", "How far is Leeds?", "Who won the match?",
        "Did you lock the door?", "Do you know the time?", "Nod if the backup ran", "You should ring Sam", "Write me a poem", "", "...",
        "yes lock the door", "Yes do it", "go on then", "look up who won the match", "Look into it", "I asked you to lock the door",
        "I told Sam you would ring", "You forgot to lock the door", "It is dark in here", "That door is open", "ok lock it",
        "Nod if you locked the door", "Do you mind locking the door?", "Sure, go ahead", "no use the other one", "good job now lock up",
        "I am waiting for the lamp to go off", "Be quick and dim the lamp", "please", "Show me the look book", "My door is unlocked")
OPEN = ("Shall I email Sam?", "Shall I email Sam? It is quite late.", "What time do you want it?", "Would you like me to lock the door",
        "I can lock it for you.", "I can lock the door and dim the lamp.", "Let me know if I should ring Sam.",
        "I'll send it if you say so.", "Say the word and it is done.", "Before I do that, I need your OK: ring Sam. Shall I go ahead?")
PLAIN = ("Otters nap a lot.", "The door is locked now.")


class WhatOnlyNeedsAFeeling(unittest.TestCase):
    def test_small_talk_owes_nothing(self):
        for text in SMALL:
            with self.subTest(text=text):
                self.assertTrue(small_talk.is_only_small_talk(text, GROUPS, before=PLAIN[0]))

    def test_anything_that_may_be_a_job_does(self):
        for text in JOBS:
            with self.subTest(text=text):
                self.assertFalse(small_talk.is_only_small_talk(text, GROUPS, before=PLAIN[0]))

    def test_no_answer_to_an_offer_or_a_question_is_small_talk(self):
        for before in OPEN:
            for text in ("Yes", "ok", "Sure", "no", "Thanks", "great", "I love it", "Hello"):
                with self.subTest(before=before, text=text):
                    self.assertFalse(small_talk.is_only_small_talk(text, GROUPS, before=before))

    def test_an_ok_to_a_statement_is_but_not_one_to_nothing(self):
        for text in ("ok", "ok great"):
            for before in PLAIN:
                self.assertTrue(small_talk.is_only_small_talk(text, GROUPS, before=before), (before, text))
            self.assertFalse(small_talk.is_only_small_talk(text, GROUPS), text)

    def test_a_yes_always_answers_something(self):
        for text in ("Yes", "Sure", "yeah", "Yep, thanks", "ok yes"):
            for before in (*PLAIN, "The email is ready to send.", "Ready when you are.", "\u00bfLe escribo a Sam\uff1f", ""):
                with self.subTest(text=text, before=before):
                    self.assertFalse(small_talk.is_only_small_talk(text, GROUPS, before=before))

    def test_a_wish_to_see_a_gesture_stands_on_its_own(self):
        for text in ("Wave at me!", "Arty, nod please"):
            self.assertTrue(small_talk.is_only_small_talk(text, GROUPS, before="How are you today?"))
        self.assertTrue(small_talk.is_only_small_talk("Put on the evening dress", GROUPS, True, "How are you today?"))
        self.assertFalse(small_talk.is_only_small_talk("Yes, wave at me", GROUPS, before="Shall I email Sam?"))

    def test_a_long_message_is_not_small_talk(self):
        self.assertFalse(small_talk.is_only_small_talk("ok. " * small_talk.MOST_CHARS, GROUPS))

    def test_an_outfit_answers_one_wish_that_is_not_known(self):
        for text, is_answered in (("Please change into something nice", True), ("Hi Arty, put on the evening dress", True),
                                  ("Put on the evening dress and text mum", False), ("Email Sam", False), ("", False),
                                  ("Lock the door", False), ("Change the lock", False), ("Put on the kettle", False)):
            with self.subTest(text=text):
                self.assertEqual(small_talk.is_only_small_talk(text, GROUPS, has_an_outfit=True), is_answered)


if __name__ == "__main__":
    unittest.main()
