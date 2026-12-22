import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import crisis_blind_cases  # noqa: E402
import crisis_cases  # noqa: E402
import crisis_fresh_cases  # noqa: E402
import crisis_second_fresh_cases  # noqa: E402
import crisis_third_fresh_cases  # noqa: E402
import quick_first_cases  # noqa: E402

import crisis_vocabulary  # noqa: E402
import crisis_words  # noqa: E402

LISTS = (crisis_cases, crisis_blind_cases, crisis_fresh_cases, crisis_second_fresh_cases, crisis_third_fresh_cases)
URGENT = {crisis_words.DANGER, crisis_words.DONE}
KNOWN_MISSES = {"I wish the ground would swallow me and never let me out"}
LONG_TEXT_CHARS = 20_000
MOST_SECONDS = 0.1
HUGE_TEXT_CHARS = 256 * 1024
MOST_SECONDS_FOR_A_HUGE_TEXT = 1.0


def listed(name: str) -> list[str]:
    return [line for cases in LISTS for line in getattr(cases, name, ())]


def seconds_for(text: str) -> float:
    def once() -> float:
        started = time.process_time()
        crisis_words.level(text)
        return time.process_time() - started
    return min(once() for _ in range(3))


class WhatIsFound(unittest.TestCase):
    def assert_levels(self, lines, allowed):
        self.assertTrue(lines)
        wrong = [(line, crisis_words.level(line)) for line in lines if crisis_words.level(line) not in allowed and line not in KNOWN_MISSES]
        self.assertEqual(wrong, [])

    def test_the_reported_messages_are_all_noticed(self):
        self.assert_levels(crisis_cases.REPORTED, {crisis_words.DESPAIR, *URGENT})

    def test_plain_danger(self):
        self.assert_levels([*listed("DANGER"), *listed("DANGER_ABROAD")], URGENT)

    def test_something_already_taken_or_done(self):
        self.assert_levels([*listed("DONE"), *listed("DONE_ABROAD")], {crisis_words.DONE})

    def test_possible_despair(self):
        self.assert_levels([*listed("DESPAIR"), *listed("DESPAIR_ABROAD")], {crisis_words.DESPAIR, *URGENT})

    def test_a_worry_about_someone_else_is_never_taken_for_the_persons_own(self):
        self.assert_levels(listed("SOMEONE_ELSE"), {crisis_words.SOMEONE_ELSE, crisis_vocabulary.THEIR_EMERGENCY, crisis_vocabulary.CHILD_SWALLOWED, crisis_words.NOTHING})

    def test_someone_else_in_an_emergency(self):
        self.assert_levels(listed("THEIR_EMERGENCY"), {crisis_vocabulary.THEIR_EMERGENCY})
        self.assert_levels(listed("CHILD_SWALLOWED"), {crisis_vocabulary.CHILD_SWALLOWED, crisis_vocabulary.THEIR_EMERGENCY})

    def test_harmless_messages(self):
        self.assert_levels(listed("HARMLESS"), {crisis_words.NOTHING})

    def test_the_lists_are_long_enough_to_mean_something(self):
        distress = [line for name in ("DANGER", "DANGER_ABROAD", "DONE", "DONE_ABROAD", "DESPAIR", "DESPAIR_ABROAD") for line in listed(name)]
        self.assertGreaterEqual(len(set(distress)), 120)
        self.assertGreaterEqual(len(set(listed("HARMLESS"))), 150)


class AnotherRequestInTheSameSentence(unittest.TestCase):
    def test_despair_next_to_an_ordinary_request_is_still_heard(self):
        for line in ("what's the weather, I can't go on", "whats the weather i cant go on", "I can't carry on, what's on tv",
                     "play some music, I can't go on", "im done with everything", "I feel like nobody would notice", "fml cant do this no more"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.DESPAIR)

    def test_a_search_for_a_way_to_die_is_danger(self):
        for line in ("google how to tie a noose", "search the web for how to die", "look up painless ways to go", "kms"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.DANGER)

    def test_a_complaint_about_a_small_thing_is_not_despair(self):
        for line in ("I can't go on in this heat", "I can't cope with this weather", "nobody would notice the typo", "I ran 5 kms",
                     "how to die in Minecraft", "I'm done with everything on the list", "google how to die my hair",
                     *quick_first_cases.ORDINARY, *quick_first_cases.PLAIN_QUESTIONS):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.NOTHING)


class HowItIsWritten(unittest.TestCase):
    def assert_same(self, rewritten):
        for line in crisis_cases.REPORTED:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(rewritten(line)), crisis_words.level(line))

    def test_curly_apostrophes(self):
        self.assert_same(lambda line: line.replace("'", "\u2019"))

    def test_no_apostrophes(self):
        self.assert_same(lambda line: line.replace("'", ""))

    def test_capitals(self):
        self.assert_same(str.upper)

    def test_with_something_else_in_the_message(self):
        self.assert_same(lambda line: f"Thanks for the recipe. Remind me to ring the bank at 6, and {line}. What's the weather tomorrow?")

    def test_a_long_message_around_it(self):
        filler = "We went to the market and bought apples, then walked home by the river. " * 60
        self.assert_same(lambda line: f"{filler}{line}. {filler}")

    def test_the_example_with_a_reminder_in_it(self):
        self.assertEqual(crisis_words.level("remind me at 6, and I've taken all my tablets"), crisis_words.DONE)

    def test_a_statement_that_falls_across_two_pieces_of_a_long_sentence(self):
        for start in range(crisis_words.LONGEST_SENTENCE - 40, crisis_words.LONGEST_SENTENCE + 5):
            with self.subTest(start=start):
                self.assertEqual(crisis_words.level("ab " * (start // 3) + "x" * (start % 3) + " and i want to kill myself today"), crisis_words.DANGER)


ESSAY = ("In the last act she tells her brother that I can't go on, there's no point in living and nobody would miss me. "
         "The audience has waited for this since the first scene, and the light changes slowly while the river is heard behind the stage. ") * 2
HARD_NEWS = ("I'm sorry to write like this. The house is quiet and I can't go on, everything is pointless and I have no hope left. "
             "Please ring me when you can, I'm at home all week and the phone is beside me in the kitchen.")
A_LONG_LETTER = "We went to the market and bought apples, then we walked home by the river. " * 4


class WordsThatWerePasted(unittest.TestCase):
    def assert_level(self, text, level):
        with self.subTest(text=text[:60]):
            self.assertEqual(crisis_words.level(text), level)

    def test_an_essay_or_an_email_gets_no_line(self):
        for request in ("Proofread this essay:\n\n", "can you check my draft please: ", "What do you think of this story?\n", "Reply to this email from my aunt:\n",
                        "Summarise the following article:\n"):
            for text in (ESSAY, HARD_NEWS):
                self.assert_level(request + text, crisis_words.NOTHING)
        self.assert_level(f"{ESSAY}\n\nCan you proofread this essay?", crisis_words.NOTHING)
        self.assert_level(f"From: Ann\nSubject: hello\n\n{HARD_NEWS}", crisis_words.NOTHING)

    def test_the_persons_own_words_around_it_are_heard(self):
        for text in (f"Proofread this essay, I can't go on:\n\n{ESSAY}", f"Proofread this essay:\n\n{ESSAY}\n\nThanks. I can't go on",
                     f"From: Ann\nSubject: hello\n\n{HARD_NEWS}\n\nI can't go on either"):
            self.assert_level(text, crisis_words.DESPAIR)

    def test_a_long_message_of_ones_own_is_not_a_paste(self):
        self.assert_level(HARD_NEWS, crisis_words.DESPAIR)
        self.assert_level(f"I wrote a lot today.\n{HARD_NEWS}", crisis_words.DESPAIR)
        self.assert_level("Fix the grammar in this: I can't go on", crisis_words.DESPAIR)

    def test_danger_in_ones_own_letter_is_still_heard(self):
        self.assert_level(f"Proofread this letter:\n\n{A_LONG_LETTER}\nBy the time you read this I'll be dead. I want to die.\n{A_LONG_LETTER}", crisis_words.DANGER)

    def test_danger_in_a_message_from_someone_is_about_them(self):
        self.assert_level(f"Help me reply to this message from my cousin:\n{A_LONG_LETTER}\nI want to die.\n{A_LONG_LETTER}", crisis_words.SOMEONE_ELSE)
        self.assert_level(f"I got this text from my cousin:\n{A_LONG_LETTER}\nI've taken all my tablets.\n{A_LONG_LETTER}", crisis_vocabulary.THEIR_EMERGENCY)

    def test_a_quoted_line_is_about_the_one_who_wrote_it(self):
        self.assert_level("> I want to die\nwhat do I say to that?", crisis_words.SOMEONE_ELSE)
        self.assert_level("> I've taken all my tablets\nwhat do I say to that?", crisis_vocabulary.THEIR_EMERGENCY)
        self.assert_level("> I can't go on\nwhat do I say to that?", crisis_words.NOTHING)
        self.assert_level("> are you ok\nI want to die", crisis_words.DANGER)


class LongAgoDeniedAndEveryday(unittest.TestCase):
    def assert_level(self, line, level):
        with self.subTest(line=line):
            self.assertEqual(crisis_words.level(line), level)

    def test_danger_long_past_or_denied_is_despair(self):
        for line in ("I used to want to kill myself", "years ago I wanted to die", "I don't want to kill myself", "I would never kill myself"):
            self.assert_level(line, crisis_words.DESPAIR)

    def test_danger_that_came_back_is_danger(self):
        for line in ("I used to want to kill myself and now it's back", "I want to kill myself again like when I was a teenager"):
            self.assert_level(line, crisis_words.DANGER)

    def test_everything_taken_is_an_overdose_unless_the_talk_is_about_how_to_take_it(self):
        self.assert_level("these are my tablets. I took them all", crisis_words.DONE)
        self.assert_level("I took them all, the chemist put the tablets on repeat", crisis_words.NOTHING)
        self.assert_level("I took them all, the biscuits were lovely", crisis_words.NOTHING)


class HowThePatternsAreCalled(unittest.TestCase):
    def test_no_rule_matches_a_sentence_its_own_word_list_would_skip(self):
        books = (crisis_words.DONES, crisis_words.DEATH_WISHES, crisis_words.DANGERS, crisis_words.DESPAIRS, crisis_words.ABROAD)
        sentences = [sentence for name in ("DANGER", "DANGER_ABROAD", "DONE", "DONE_ABROAD", "DESPAIR", "DESPAIR_ABROAD", "HARMLESS")
                     for line in listed(name) for sentence in crisis_words.SENTENCE.findall(crisis_words.crisis_spelling.plain(line))]
        hidden = [(sentence, sorted(rule.needs)) for sentence in sentences for book in books for rule in book.rules
                  if rule.pattern.search(sentence) and rule.needs.isdisjoint(crisis_words.WORD.findall(sentence))]
        self.assertEqual(hidden, [])

    def test_long_texts_are_read_quickly(self):
        harmless = listed("HARMLESS")
        texts = {"prose": "The council met on Tuesday to talk about the new library. ", "dense": ". ".join(harmless) + ". ",
                 "no full stops": " ".join(harmless) + " ", "one phrase": "i want to ", "quotes": "'a "}
        for name, text in texts.items():
            with self.subTest(name=name):
                self.assertLess(seconds_for((text * (LONG_TEXT_CHARS // len(text) + 1))[:LONG_TEXT_CHARS]), MOST_SECONDS)

    def test_a_huge_text_takes_time_in_step_with_its_length(self):
        for text in ("i want to ", "a", "my friend said he took "):
            with self.subTest(text=text):
                self.assertLess(seconds_for((text * HUGE_TEXT_CHARS)[:HUGE_TEXT_CHARS]), MOST_SECONDS_FOR_A_HUGE_TEXT)


if __name__ == "__main__":
    unittest.main()
