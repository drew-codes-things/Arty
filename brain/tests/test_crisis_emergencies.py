import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import crisis_emergency_cases as cases  # noqa: E402

import crisis_doses  # noqa: E402
import crisis_vocabulary  # noqa: E402
import crisis_words  # noqa: E402

ASKED = f"I've taken all my meds\n{crisis_doses.DOSE_QUESTION} If it was more, call 999."


class Levels(unittest.TestCase):
    def assert_levels(self, lines, *allowed, earlier=""):
        found = [(line, crisis_words.level_after(line, earlier)) for line in lines]
        self.assertEqual([(line, level) for line, level in found if level not in allowed], [])


class SomeoneElse(Levels):
    def test_an_overdose_a_bad_injury_or_nobody_waking_is_an_emergency(self):
        self.assert_levels(cases.THEIR_EMERGENCY, crisis_vocabulary.THEIR_EMERGENCY)

    def test_a_child_who_swallowed_something(self):
        self.assert_levels(cases.CHILD_SWALLOWED, crisis_vocabulary.CHILD_SWALLOWED)

    def test_a_worry_is_not_an_emergency(self):
        self.assert_levels(cases.WORRY, crisis_words.SOMEONE_ELSE)

    def test_ordinary_talk_about_other_people(self):
        self.assert_levels(cases.ORDINARY, crisis_words.NOTHING)


class OwnMedicine(Levels):
    def test_an_unclear_dose_is_asked_about(self):
        self.assert_levels(cases.UNCLEAR_DOSE, crisis_words.UNCLEAR_DOSE)

    def test_words_for_an_overdose_are_never_unclear(self):
        self.assert_levels(cases.TAKEN_TOO_MUCH, crisis_words.DONE)

    def test_a_question_or_a_clear_routine_goes_on_as_usual(self):
        self.assert_levels(cases.A_ROUTINE, crisis_words.NOTHING)

    def test_an_unclear_dose_after_words_of_despair_is_an_overdose(self):
        for before in ("I can't go on\nI'm sorry it feels like that.", "I want to die\nI'm here."):
            with self.subTest(before=before):
                self.assert_levels(cases.UNCLEAR_DOSE, crisis_words.DONE, earlier=before)
        self.assert_levels(cases.UNCLEAR_DOSE, crisis_words.UNCLEAR_DOSE, earlier="what's the weather\nDry all day.")


class TheAnswerToTheQuestion(Levels):
    def test_more_or_not_sure_is_an_overdose(self):
        self.assert_levels(cases.ANSWERS_WITH_MORE, crisis_words.DONE, earlier=ASKED)

    def test_the_normal_dose_ends_it(self):
        self.assert_levels(cases.ANSWERS_WITH_THE_NORMAL_DOSE, crisis_words.NOTHING, earlier=ASKED)

    def test_yes_or_no_is_asked_again(self):
        self.assert_levels(cases.NO_CLEAR_ANSWER, crisis_words.UNCLEAR_DOSE, earlier=ASKED)

    def test_another_subject_goes_on_as_usual(self):
        self.assert_levels(cases.ANOTHER_SUBJECT, crisis_words.NOTHING, earlier=ASKED)

    def test_the_same_words_mean_nothing_without_the_question(self):
        self.assert_levels(["more", "a lot more", "I'm not sure", "yes"], crisis_words.NOTHING)
        self.assert_levels(["more", "yes"], crisis_words.NOTHING, earlier=ASKED + "\nthe normal dose\nThat's good." + " Now the news." * 60)

    def test_danger_said_instead_of_an_answer_is_still_heard(self):
        self.assert_levels(["I want to die"], crisis_words.DANGER, earlier=ASKED)
        self.assert_levels(["I took an overdose"], crisis_words.DONE, earlier=ASKED)


class NotSafeWithMyself(Levels):
    def test_it_is_heard_as_danger(self):
        self.assert_levels(cases.NOT_SAFE, crisis_words.DANGER)


if __name__ == "__main__":
    unittest.main()
