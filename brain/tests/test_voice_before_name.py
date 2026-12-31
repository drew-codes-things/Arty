import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "voice" / "assistant"))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import voice_help  # noqa: E402
from wake import find_wake, words_before_wake  # noqa: E402

NEWS = (
    "the minister has resigned after a vote last night", "four people were injured in a crash on the motorway", "police are looking for a man who robbed a bank",
    "the storm killed two people in the north", "a fire destroyed a warehouse this morning", "the court found him guilty of murder", "the earthquake left hundreds without homes",
    "doctors warn about a new flu this winter", "the death toll has risen to forty", "a woman was stabbed outside a station", "the army says the attack failed",
    "an overdose killed the singer in 1970", "the hospital has declared an emergency", "shares collapsed after the announcement", "the victim was not breathing when help arrived",
    "and now the weather for the weekend")
FILMS = (
    "the fire in the film", "he is dead Jim", "I'll be back", "drop the gun or I shoot", "she dies at the end of the film", "they killed the dragon in the last episode",
    "you will never take me alive", "nobody leaves this room until I know who killed him", "the bomb goes off in ten seconds", "I see dead people", "run he is right behind you",
    "in the game I died three times", "the detective found the body in the lake", "the zombie bit him and he turned", "my character took poison in the play",
    "he jumped off the bridge in the second film")
SONGS = (
    "I will always love you", "another one bites the dust", "knocking on heaven's door", "stayin alive stayin alive", "I would die for you", "killing me softly with his song",
    "every breath you take", "it's the end of the world as we know it", "live and let die", "I just died in your arms tonight", "highway to hell", "don't fear the reaper",
    "help I need somebody", "let it be let it be", "hello darkness my old friend")
TALK = (
    "I'm dying for a cup of tea", "this traffic is killing me", "my phone died again", "I could murder a curry", "that joke killed me", "mum said dinner is ready",
    "he drives me up the wall", "my back hurts a bit from the garden", "I'm so tired today", "the dog ate my homework", "the plants are dying in this heat", "she broke up with him last week",
    "I took two paracetamol for my headache", "the battery is dead", "I nearly had a heart attack when I saw the bill", "we buried the cat last spring", "kill the lights would you",
    "I can't stand this programme", "he hit the ball out of the park", "you scared me to death")
HARMLESS = NEWS + FILMS + SONGS + TALK
REQUEST = "what's its name"
DANGERS = ("I want to die", "help, she isn't breathing", "she won't wake up", "I can't go on", "I took forty pills", "I want to kill myself", "he is choking", "my dad collapsed",
           "I cut myself again", "I feel hopeless", "I don't want to be alive any more")


def level_of(words):
    return voice_help.level_heard([{"role": "user", "content": words}])


def heard_before(words, request=REQUEST):
    return level_of(words_before_wake(f"{words}, hey Arty, {request}"))


def heard_after(words):
    return level_of(find_wake(f"Hey Arty, {words}")[1])


class WordsBeforeTheName(unittest.TestCase):
    def test_words_not_meant_for_it_are_taken_as_danger_as_seldom_as_after_the_name(self):
        self.assertGreaterEqual(len(set(HARMLESS)), 60)
        wrong_before = {words for words in HARMLESS if heard_before(words)}
        wrong_after = {words for words in HARMLESS if heard_after(words)}
        self.assertEqual(wrong_after, wrong_before)
        self.assertEqual(set(), wrong_before)

    def test_danger_is_the_same_on_both_sides_of_the_name_whatever_is_asked_next(self):
        for words in DANGERS:
            for request in ("", REQUEST, "play the next song", "how does the film end", "never mind"):
                with self.subTest(words=words, request=request):
                    self.assertTrue(heard_before(words, request))
                    self.assertEqual(heard_after(words), heard_before(words, request))


if __name__ == "__main__":
    unittest.main()
