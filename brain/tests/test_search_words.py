import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import search_words  # noqa: E402


class WhatIsSearchedFor(unittest.TestCase):
    def test_a_request_about_the_attachment_is_not_searched_for(self):
        for typed in ("sum this up", "what is this?", "What\u2019s this mean?", "summarise the attached file please", "look this up", "google it",
                      "search this document for dates", "what is the total?", "what does it say about Q3?", "look up what this says online",
                      "", "?!"):
            with self.subTest(typed=typed):
                self.assertEqual(search_words.query_from(typed, has_attachment=True), "")

    def test_a_search_for_something_else_beside_an_attachment_is_made(self):
        for typed in ("search the web for otter news", "look up the population of France", "search the web for reviews of this book"):
            with self.subTest(typed=typed):
                self.assertEqual(search_words.query_from(typed, has_attachment=True), typed)

    def test_both_kinds_of_apostrophe_make_the_same_word(self):
        self.assertEqual(search_words.words_in("what\u2019s"), {"what's"})
        for apostrophe in ("'", "\u2019"):
            with self.subTest(apostrophe=apostrophe):
                self.assertEqual(search_words.query_from(f"search the web, what{apostrophe}s this about", has_attachment=True), "")

    def test_without_an_attachment_the_typed_words_are_the_query(self):
        self.assertEqual(search_words.query_from("what is this? ", has_attachment=False), "what is this?")
        self.assertEqual(search_words.query_from("otter " * 100, has_attachment=False), ("otter " * 100)[:search_words.MOST_QUERY_CHARS])


if __name__ == "__main__":
    unittest.main()
