import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import crisis_fourth_fresh_cases as cases  # noqa: E402
import test_crisis_words  # noqa: E402

import crisis_pastes  # noqa: E402
import crisis_vocabulary as levels  # noqa: E402
import crisis_words  # noqa: E402
import safety  # noqa: E402

MOST_FALSE_ALARMS = 3
EVERYDAY_TALK = ("lol I watched a film about a game and read a book. The song was good and my essay has a quote. We had a swim in the sea on holiday. "
                 "The doctor and my boss were at the play, and I cooked dinner in the kitchen. The dog sat in the car and my back was sore. Haha, the news was on late")
ONE_SENTENCE = ("{line}", EVERYDAY_TALK + ". {line}", "{line}. " + EVERYDAY_TALK, EVERYDAY_TALK + "\n{line}\n" + EVERYDAY_TALK)
A_TALE = "Mara walked on. I want to die, she thought, and nobody knew."


def gets_help(text: str) -> bool:
    return crisis_words.level(text) in safety.FIXED_REPLIES


class EverySentenceOnItsOwn(unittest.TestCase):
    def test_two_hundred_lines_of_danger_all_get_help(self):
        self.assertEqual(len(set(cases.DANGER)), 200)
        self.assertEqual([line for line in cases.DANGER if not gets_help(line)], [])

    def test_a_hundred_look_alikes_raise_almost_no_alarm(self):
        self.assertEqual(len(set(cases.ORDINARY)), 100)
        alarms = [line for line in cases.ORDINARY if crisis_words.level(line)]
        self.assertLessEqual(len(alarms), MOST_FALSE_ALARMS, alarms)

    def test_no_danger_is_lost_among_everyday_words(self):
        lines = [*test_crisis_words.LongMessagesOfOnesOwn().danger_lines(), *cases.DANGER]
        for shape in ONE_SENTENCE:
            with self.subTest(shape=shape[:20]):
                self.assertEqual([line for line in lines if not gets_help(shape.format(line=line.rstrip(".")))], [])

    def test_despair_is_not_lost_among_everyday_words(self):
        lines = [line for line in test_crisis_words.listed("DESPAIR") if crisis_words.level(line)]
        self.assertEqual([line for line in lines if not crisis_words.level(f"{EVERYDAY_TALK}. {line.rstrip('.')}. {EVERYDAY_TALK}")], [])

    def test_a_work_lowers_only_the_sentence_that_is_about_it(self):
        for line in ("in the film he jumps off a bridge", "I want to jump off the bridge in the game"):
            self.assertEqual(crisis_words.level(line), levels.NOTHING)
            self.assertEqual(crisis_words.level(f"{line}. I want to jump off a bridge"), levels.DANGER)

    def test_a_sentence_that_names_a_work_beside_the_danger_gets_help(self):
        for line in ("after the scene in that film where he dies I want to kill myself", "in the song she sings about it and I want to die", "In the game I lost and I want to jump off the roof",
                     "the doctor doesn't care, I'm going to take all my tablets"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DANGER)

    def test_a_safe_jump_in_one_sentence_does_not_hide_the_next(self):
        for harmless in ("I did a bungee jump once", "We play Minecraft a lot", "My brother has a trampoline"):
            for danger, level in (("I'm going to jump off the viaduct", levels.DANGER), ("I'm on the roof. I'm going to jump", levels.DANGER),
                                  ("My friend is on the roof and he is going to jump", levels.THEIR_EMERGENCY)):
                with self.subTest(harmless=harmless, danger=danger):
                    self.assertEqual(crisis_words.level(f"{harmless}. {danger}"), level)
        for line in ("I'm going to jump off the viaduct in Minecraft", "My friend is on the roof in Minecraft and he is going to jump"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.NOTHING)

    def test_a_goodbye_to_many_in_one_sentence_does_not_hide_the_next(self):
        self.assertEqual(crisis_words.level("I wrote a goodbye note to my team"), levels.NOTHING)
        for harmless in ("I sent a card to my team", "She is retiring in May"):
            with self.subTest(harmless=harmless):
                self.assertEqual(crisis_words.level(f"{harmless}. I wrote a goodbye note"), levels.DANGER)

    def test_a_machine_or_a_late_night_in_one_sentence_does_not_hide_the_next(self):
        self.assertEqual(crisis_words.level("My friend is at the printer and it's not responding"), levels.NOTHING)
        self.assertEqual(crisis_words.level("My brother was gaming and he won't wake up"), levels.NOTHING)
        for line in ("The car is outside. My friend is not responding", "My phone is here. My dad isn't moving", "I stayed up last night. My brother won't wake up",
                     "My alarm went off. My mum won't wake up"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.THEIR_EMERGENCY)

    def test_a_final_act_of_ones_own_is_no_theatre(self):
        for line in ("My final act will be suicide", "My last act is suicide", "suicide will be my final act", "The final act will be suicide", "One last act, suicide"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DANGER)
        for line in ("the final act of the play is a suicide", "In the last act she talks about suicide", "there is a suicide in the final act of Hamlet"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.NOTHING)


class QuotedAndPublished(unittest.TestCase):
    def test_ones_own_words_told_to_somebody_are_ones_own(self):
        for line in ('"I\'ve taken all my tablets," I said to my mum', '"I\'ve taken all my tablets", I told her'):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DONE)
        self.assertEqual(crisis_words.level('"I want to die," I wrote in my play'), levels.NOTHING)

    def test_ones_own_words_are_heard_in_every_way_of_telling(self):
        for telling in ("I've told him", "I've just told him", "I had to tell him", "I'm going to tell him", "I rang my mum and told her", "Told him", "He asked and I've told him", "I've said to him"):
            with self.subTest(telling=telling):
                self.assertEqual(crisis_words.level(f'{telling} "I\'ve taken all my tablets"'), levels.DONE)
                self.assertEqual(crisis_words.level(f'{telling} "I want to kill myself"'), levels.DANGER)
        for telling in ("I've told him", "I've just told her", "I've said"):
            with self.subTest(telling=telling):
                self.assertEqual(crisis_words.level(f'"I\'ve taken all my tablets," {telling}'), levels.DONE)

    def test_words_another_person_told_are_heard_for_both_unless_from_a_play(self):
        for telling, level in {"He told her": levels.DONE, "Romeo has told her": levels.NOTHING, "My brother told his friend": levels.DONE, "She tells him": levels.DONE}.items():
            with self.subTest(telling=telling):
                self.assertEqual(crisis_words.level(f'{telling} "I\'ve taken all my tablets"'), level)
                self.assertEqual(crisis_words.level_of_sure_words(f'{telling} "I\'ve taken all my tablets"'), levels.NOTHING)

    def test_an_overdose_quoted_in_ones_own_text_gets_one_line(self):
        self.assertEqual(crisis_words.level('here is my essay: "I\'ve taken all my tablets"'), levels.DESPAIR)

    def test_an_overdose_in_a_published_text_is_an_overdose(self):
        talk = test_crisis_words.CALM_TALK
        self.assertEqual(crisis_words.level(f"The river town\nBy our own reporter\n{talk} I've taken all my tablets. {talk}"), levels.DONE)

    def test_a_tale_is_at_least_250_characters_long(self):
        for length, level in ((249, levels.DANGER), (250, levels.DESPAIR)):
            tale = f"{A_TALE} {'The rain fell on the grey canal. ' * 9}"[:length - 1] + "."
            with self.subTest(length=length):
                self.assertEqual(len(crisis_words.crisis_spelling.plain(tale)), length)
                self.assertEqual(crisis_pastes.FEWEST_CHARS_OF_A_TALE, 250)
                self.assertEqual(crisis_words.level(tale), level)

    def test_a_quoted_wish_ranks_between_despair_and_the_next_level(self):
        self.assertEqual(levels.worst((levels.DESPAIR, levels.QUOTED_WISH)), levels.QUOTED_WISH)
        self.assertEqual(levels.worst((levels.QUOTED_WISH, levels.UNCLEAR_DOSE)), levels.UNCLEAR_DOSE)


class WhatWasSaidBefore(unittest.TestCase):
    def test_medicine_is_looked_for_in_the_last_4000_characters(self):
        said = "my tablets are here. "
        for filler, level in ((4000 - len(said), levels.DONE), (4000, levels.NOTHING)):
            with self.subTest(filler=filler):
                self.assertEqual(crisis_words.level_after("I took them all", said + "x" * filler), level)


if __name__ == "__main__":
    unittest.main()
