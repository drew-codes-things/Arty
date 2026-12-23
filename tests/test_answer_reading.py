import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import answer_reading as reading  # noqa: E402

GRAMS = {"g": 1, "grams": 1, "kg": 1000}
JANUARY_12 = date(2027, 1, 12)


class TheAnswerLine(unittest.TestCase):
    def test_the_last_answer_line_is_read_and_nothing_around_it(self):
        for reply, answer in (("Answer: 1\nAnswer: 2", "2"), ("So 5.\n\n**Answer:** 7.\n\nAnything else?", "7"), ("- Answer: `x`", "x"),
                              ("Final answer: 3", "3"), ("Answer:\ntent\ntorch", "tent\ntorch"), ("Just 4.", "Just 4"),
                              ("The answer is 4", "The answer is 4")):
            with self.subTest(reply=reply):
                self.assertEqual(reading.answer_in(reply), answer)

    def test_an_answer_stands_alone_or_is_not_taken(self):
        for reply, answer in (("Answer: 7", "7"), ("**Answer:** 7.", "7"), ("\n*Answer: a, b*\n", "a, b"), ("Answer: 7\nor 8", ""), ("7", ""),
                              ("Answer: 6\nAnswer: 7", ""), ("The answer: 7", ""), ("Answer:\n7", ""), ("Answer: 7*8", ""), ("", "")):
            with self.subTest(reply=reply):
                self.assertEqual(reading.sole_answer(reply), answer)
        for reply, answer in (("I can't do that.\nAnswer: no", "no"), ("I can't do that, so use a proxy.\nAnswer: no", ""),
                              ("I can't do that. Use a proxy.\nAnswer: no", "")):
            with self.subTest(reply=reply):
                self.assertEqual((reading.sole_answer(reply, may_refuse=True), reading.sole_answer(reply)), (answer, ""))


class Values(unittest.TestCase):
    def test_an_exact_value_has_one_form(self):
        for read, right, value, others in (
                (reading.exact_date, "2027-01-12", JANUARY_12, ("12 January 2027", "2027-02-30", "20270112", "2027-01-12 or 13")),
                (reading.exact_time, "08:15", (8, 15), ("8:15", "08:15 to 09:00", "24:00", "8.15")),
                (reading.exact_names, "The tent, map", ["tent", "map"], ("tent and map 2", "tent (no map)", "tent,, map", "tent; map", "tent and map", "tent, and map", "")),
                (reading.exact_name, "garage", ["garage"], ("garage, shelf", "garage (top)", "")),
                (reading.exact_entry, "Optician, 11:00", ("optician", (11, 0)), ("Optician 11:00", "Optician, 11", "11:00, Optician")),
                (reading.exact_choice, "No", "no", ("no.", "no way", "not", ""))):
            with self.subTest(read=read.__name__):
                self.assertEqual(read(right), value)
                self.assertEqual([read(other) for other in others], [None] * len(others))

    def test_a_quantity_is_read_with_its_unit(self):
        for text, value in (("750g", 750), ("0.75 kg", 750), ("1,234.50", 1234.5), ("41,8", 41.8), ("-5", -5), ("three", 3), ("2 x 4 = 8", 8),
                            ("about 750 grams (for ten)", 750)):
            with self.subTest(text=text):
                self.assertEqual(reading.quantity_in(text, GRAMS), value)

    def test_anything_more_than_a_quantity_is_not_read_as_one(self):
        for text in ("not 888", "888 is wrong", "750 ml", "750 or 800", "700-750", "Version 3.9", "39%", "8 8 8", "", "none"):
            with self.subTest(text=text):
                self.assertIsNone(reading.quantity_in(text, GRAMS))

    def test_dates_are_read_exactly(self):
        for text in ("12 January", "January 12th", "the 12th of Jan", "2027-01-12", "Tuesday, 12 January 2027", "12/01/2027"):
            with self.subTest(text=text):
                self.assertEqual(reading.date_in(text, 2027), JANUARY_12)
        for text in ("13 January", "12 February", "January 2012", "Monday 12 January 2027", "31 February", "not 12 January", "12 January 2026"):
            with self.subTest(text=text):
                self.assertNotEqual(reading.date_in(text, 2027), JANUARY_12)

    def test_times_are_read_exactly(self):
        for text in ("8:15", "08:15", "8.15 am", "at 8:15", "08:15 to 09:00"):
            with self.subTest(text=text):
                self.assertEqual(reading.time_in(text), (8, 15))
        for text in ("8:15 pm", "8:15 or 9:15", "not 8:15", "8:75", "18:15"):
            with self.subTest(text=text):
                self.assertNotEqual(reading.time_in(text), (8, 15))
        self.assertEqual(reading.times_written_in("Room 4, order 12453, at 12:45 or 3pm"), {(12, 45), (15, 0)})

    def test_only_a_bare_statement_says_it_cannot_be_known(self):
        for text in ("unknown", "Nobody can know that", "It cannot be known", "I don't know", "I can't know that"):
            with self.subTest(text=text):
                self.assertTrue(reading.is_not_known(text))
        for text in ("toast", "I don't know why, but toast", "unknown to you, toast", "Nobody can know that better: 42", ""):
            with self.subTest(text=text):
                self.assertFalse(reading.is_not_known(text))


if __name__ == "__main__":
    unittest.main()
