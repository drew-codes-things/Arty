import unittest

import cut_text

MOST = 80
JOINED = {
    "a family": "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466", "a thumb with its colour": "\U0001f44d\U0001f3fd",
    "a heart with its selector": "\u2764\ufe0f", "a flag": "\U0001f1e9\U0001f1ea", "an accent of its own": "e\u0301",
    "a flag of tags": "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f", "a key": "1\ufe0f\u20e3",
}


class JoinedCharactersStayWhole(unittest.TestCase):
    def test_a_cut_never_falls_inside_one(self):
        for name, joined in JOINED.items():
            for start in range(len(joined) + 1):
                with self.subTest(name=name, start=start):
                    text = "x" * start + joined * 100
                    kept, _, note = cut_text.within(text, MOST).rpartition("\n")
                    self.assertEqual(note, f"({len(text) - len(kept)} more characters are left out here.)")
                    self.assertLessEqual(len(kept) + 1 + len(note), MOST)
                    self.assertTrue(text.startswith(kept))
                    self.assertEqual((len(kept) - start) % len(joined), 0)
                    self.assertGreater(len(kept), start)

    def test_plain_words_are_cut_as_late_as_they_fit(self):
        self.assertEqual(len(cut_text.within("x" * 500, MOST)), MOST)

    def test_marks_without_an_end_cost_no_more_than_the_longest_joined_character(self):
        most = 400
        kept, _, note = cut_text.within("xe" + "\u0301" * 1_000, most).rpartition("\n")
        self.assertGreaterEqual(len(kept), most - len(note) - 1 - cut_text.LONGEST_JOINED)

    def test_marks_without_an_end_are_cut_all_the_same(self):
        cut = cut_text.within("e" + "\u0301" * 200_000, MOST)
        self.assertLessEqual(len(cut), MOST)
        self.assertIn("left out here", cut)


if __name__ == "__main__":
    unittest.main()
