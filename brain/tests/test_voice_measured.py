import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()

import facts_kept
import own_writing
import writing_differences
import writing_habits
from made_up_writers import WRITERS

MOST_SECONDS = 0.05
TIMED_WORDS = 2000
MOST_OWN_TEXTS_FAR_OFF = 0.05
FEWEST_RIGHT_WRITERS = 0.9
FEWEST_FAITHFUL_KEPT = 0.95
GIVEN = {name: [own_writing.own_words(text, name) for text in texts] for name, texts in WRITERS.items()}
SPELLED = (("I'm", "I am"), ("it's", "it is"), ("It's", "It is"), ("can't", "cannot"), ("don't", "do not"), ("Don't", "Do not"),
           ("won't", "will not"), ("didn't", "did not"), ("isn't", "is not"), ("we're", "we are"), ("We're", "We are"),
           ("I've", "I have"), ("I'll", "I will"))
FIGURE = re.compile(r"\d+")


def profile_of(name, left_out=None):
    profile = None
    for position, given in enumerate(GIVEN[name]):
        if position != left_out:
            profile = writing_habits.added(profile, given)
    return profile


def distances(left_out_habits):
    whole = {name: profile_of(name) for name in GIVEN}
    for name, texts in GIVEN.items():
        for position, given in enumerate(texts):
            reading = writing_habits.read(given)
            yield name, {other: writing_habits.distance(profile_of(name, position) if other == name else whole[other], reading, left_out_habits)
                         for other in GIVEN}


def spelled_out(text):
    for short, long in SPELLED:
        text = re.sub(rf"(?<!\w){re.escape(short)}(?!\w)", long, text)
    return text


def shortened(text):
    for short, long in SPELLED:
        text = re.sub(rf"(?<!\w){re.escape(long)}(?!\w)", short, text)
    return text


def calmer(text):
    return re.sub(r"!+", ".", text)


def another_courtesy(text):
    lines = text.splitlines()
    lines[0] = re.sub(r"^(?:Hi|Dear|Hello|Hey|hey|hi)\b", "Hello", lines[0])
    return "\n".join(lines)


FAITHFUL = (spelled_out, shortened, calmer, another_courtesy)


def with_another_number(text):
    return FIGURE.sub(lambda found: str(int(found[0]) + 1), text, count=1)


def with_a_new_name(text):
    return f"{text}\nI also told Zebedee."


def without_its_last_half(text):
    lines = [line for line in text.splitlines() if line.strip()]
    whole = " ".join(lines)
    return whole[:len(whole) // 2]


def with_a_lost_refusal(text):
    return re.sub(r"\b(?:not|never|no)\b |n't\b", "", text, count=1)


def with_a_new_day(text):
    return f"{text}\nOr perhaps in September."


SPOILT = (with_another_number, with_a_new_name, without_its_last_half, with_a_lost_refusal, with_a_new_day)


def judged(changes):
    pairs = [(change.__name__, text, change(text)) for texts in WRITERS.values() for text in texts for change in changes]
    return [(label, facts_kept.are_the_same(before, after)) for label, before, after in pairs if after != before]


class MadeUpWriters(unittest.TestCase):
    def test_there_are_six_writers_with_ten_texts_each(self):
        self.assertGreaterEqual(len(WRITERS), 6)
        self.assertEqual({10}, {len(texts) for texts in WRITERS.values()})

    def test_the_right_writer_is_nearest_and_own_texts_are_seldom_far_off(self):
        for label, left_out in (("everything", frozenset()), ("drafts", writing_habits.TYPING_HABITS)):
            with self.subTest(label):
                found = list(distances(left_out))
                right = sum(min(steps, key=steps.get) == name for name, steps in found) / len(found)
                far = sum(steps[name] >= writing_habits.FAR_OFF for name, steps in found) / len(found)
                self.assertGreaterEqual(right, FEWEST_RIGHT_WRITERS)
                self.assertLess(far, MOST_OWN_TEXTS_FAR_OFF)

    def test_faithful_rewordings_pass_the_fact_check(self):
        found = judged(FAITHFUL)
        self.assertGreater(len(found), 60)
        self.assertGreaterEqual(sum(kept for _, kept in found) / len(found), FEWEST_FAITHFUL_KEPT, found)

    def test_every_spoilt_rewording_is_refused(self):
        found = judged(SPOILT)
        self.assertGreater(len(found), 200)
        self.assertEqual([], [label for label, kept in found if kept])

    def test_a_long_text_is_compared_in_time(self):
        profile = profile_of("Margaret")
        text = "\n\n".join(WRITERS["Robin"] * 3)
        self.assertGreater(len(text.split()), TIMED_WORDS)
        took = []
        for _ in range(5):
            started = time.process_time()
            writing_differences.compared(profile, own_writing.own_words(text))
            took.append(time.process_time() - started)
        self.assertLess(min(took), MOST_SECONDS)


class TheProfile(unittest.TestCase):
    def test_it_holds_figures_and_short_word_lists_only(self):
        profile = profile_of("Priya")
        words = {word for name in ("small_words", "watched") for word in profile[name]}
        self.assertLessEqual(words, {*writing_habits.SMALL_WORDS, *writing_habits.WATCHED_WORDS})
        self.assertLessEqual({*profile["openings"], *profile["closings"]}, {*own_writing.GREETINGS, *own_writing.SIGN_OFFS})
        self.assertLessEqual(set(profile["habits"]), set(writing_habits.HABITS))

    def test_learning_in_two_goes_adds_up(self):
        profile = profile_of("Jo")
        self.assertEqual(profile["words"], sum(writing_habits.read(given).words for given in GIVEN["Jo"]))

    def test_differences_are_two_or_three_in_plain_words(self):
        found = writing_differences.compared(profile_of("Robin"), GIVEN["Margaret"][0])
        self.assertTrue(found.is_far_off())
        self.assertIn(len(found.differences), (2, 3))
        self.assertNotRegex(" ".join(one.words for one in found.differences), r"%|percent|machine|AI\b")

    def test_a_short_or_foreign_text_is_not_compared(self):
        profile = profile_of("Robin")
        foreign = "Vielen Dank f\u00fcr deine Nachricht, ich komme gerne am Freitag zu euch nach Hause. " * 5
        for text in ("See you on Friday!", foreign):
            self.assertIsNone(writing_differences.compared(profile, own_writing.own_words(text)))


class FactsAreKept(unittest.TestCase):
    BEFORE = "Hi Sam,\n\nThe Leeds trip on 14 May costs \u00a320. We leave at 9am and I won't bring lunch. See https://example.org/a\n\nBest,\nRobin"

    def test_a_faithful_rewording_is_accepted(self):
        after = "Hey Sam!\n\nThe Leeds trip on 14 May costs \u00a320! We leave at 9am! I will not bring lunch! See https://example.org/a\n\nCheers,\nRobin"
        self.assertTrue(facts_kept.are_the_same(self.BEFORE, after))

    def test_swapped_people_and_swapped_figures_are_caught(self):
        self.assertFalse(facts_kept.are_the_same("On Friday Anna will pay Luis back for the 3 tickets and the 4 programmes.",
                                                 "On Friday Luis will pay Anna back for the 3 tickets and the 4 programmes."))
        self.assertFalse(facts_kept.are_the_same("Version 4 is right and version 3 has the wrong room, so use version 4.",
                                                 "Version 3 is right and version 4 has the wrong room, so use version 4."))

    def test_what_is_swapped_between_two_things_is_caught(self):
        for before, after in (("I can come on Friday but I can't come on Saturday.", "I can't come on Friday but I can come on Saturday."),
                              ("You can go in, but you can't smoke.", "You can't go in, but you can smoke."),
                              ("Friday doesn't work but Saturday does.", "Saturday doesn't work but Friday does."),
                              ("I'd take the blue one, not the red one.", "I'd take the red one, not the blue one."),
                              ("I'll bring two chairs and three tables for the party.", "I'll bring three chairs and two tables for the party."),
                              ("Bring 3 chairs and 4 tables to the hall.", "Bring 3 tables and 4 chairs to the hall."),
                              ("Sam owes Anna and Anna owes Luis for the tickets.", "Sam owes Anna and Luis owes Anna for the tickets.")):
            with self.subTest(after):
                self.assertFalse(facts_kept.are_the_same(before, after))
                self.assertTrue(facts_kept.are_the_same(before, before.replace(".", "!")))

    def test_quotes_code_and_spelling_of_names_and_figures_stay_to_the_letter(self):
        for before, old, new in (('She said "we will pay the full amount" on the phone.', "full", "whole"), ("She said 'we will pay it all' to me.", "will", "can"),
                                 ("She said \u201cwe will pay\u201d on the phone.", "will", "can"), ("Please run `rm -r build` before the release.", "-r", "-rf"),
                                 ("Set timeout=max_wait in the settings file first.", "max", "min"), ("Set maxWait in the settings file first.", "maxWait", "maxwait"),
                                 ("Start it with --force on the server please.", "--force", "--forced"), ("Open the .env file on the server.", ".env", "env"),
                                 ("I spoke with Sam about the garden.", "Sam", "sam"), ("Bring the tickets at 9am please.", "9am", "9 am"),
                                 ("It is 3 miles from the station.", "miles", "kilometres"), ("It cost 1,000 pounds in the end.", "1,000", "1000"),
                                 ("Write to sam@example.org about the garden.", "sam@example.org", "Sam@example.org")):
            with self.subTest(before):
                self.assertFalse(facts_kept.are_the_same(before, before.replace(old, new)))
                self.assertTrue(facts_kept.are_the_same(before, f"{before[:-1]}!"))

    def test_each_lost_or_added_detail_is_caught(self):
        for old, new in (("Leeds ", ""), ("14 May", "15 May"), ("14 May", "14 June"), ("\u00a320", "\u00a330"), ("9am", "9pm"),
                         ("won't", "will"), ("/a", "/b"), ("Sam", "Pat"), ("lunch.", "lunch. Omar is coming."),
                         ("Robin", "Robin [your number]")):
            with self.subTest(f"{old} to {new}"):
                self.assertFalse(facts_kept.are_the_same(self.BEFORE, self.BEFORE.replace(old, new)))


if __name__ == "__main__":
    unittest.main()
