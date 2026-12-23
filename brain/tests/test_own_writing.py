import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import own_writing
import writing_habits

LONG_TEXT_CHARS = 200_000
MOST_SECONDS = 1.0
OWN = "I can come on Friday, and I will bring the ladder with me."
THEIRS = "Zebra crossings belong to someone else entirely."


def kept(text, name="Robin"):
    return "\n".join(letter.body for letter in own_writing.own_words(text, name).letters)


class OtherPeoplesWords(unittest.TestCase):
    def test_words_of_others_are_left_out_and_said_to_be(self):
        for label, text in {
            "quoted reply": f"{OWN}\n\nOn Mon, 5 Jan 2026 at 09:12, Sam <sam@example.org> wrote:\n> {THEIRS}\n> More.",
            "quote without marks": f"{OWN}\n\nOn Mon, 5 Jan 2026 at 09:12, Sam wrote:\n\n{THEIRS}",
            "wrapped heading": f"{OWN}\n\nOn Mon, 5 Jan 2026 at 09:12, Sam Example\n<sam@example.org> wrote:\n\n> {THEIRS}",
            "forwarded": f"{OWN}\n\n---------- Forwarded message ---------\nFrom: Sam <sam@example.org>\n\n{THEIRS}",
            "original message": f"{OWN}\n\n-----Original Message-----\nFrom: Sam\n{THEIRS}",
            "header block": f"{OWN}\n\nFrom: Sam Example <sam@example.org>\nSent: Monday\nTo: Robin\nSubject: Hi\n\n{THEIRS}",
            "signature": f"{OWN}\n\n--\n{THEIRS}",
            "long quotation": f"{OWN} \u201c{THEIRS}\u201d",
            "code": f"{OWN}\n```\n{THEIRS}\n```",
        }.items():
            with self.subTest(label):
                self.assertIn("bring the ladder", kept(text))
                self.assertNotIn("Zebra", kept(text))
                self.assertTrue(own_writing.own_words(text, "Robin").left_something_out)

    def test_a_reply_under_a_quote_is_kept(self):
        text = f"On Mon, 5 Jan 2026 at 09:12, Sam wrote:\n> {THEIRS}\n\n{OWN}"
        self.assertIn("bring the ladder", kept(text))
        self.assertNotIn("Zebra", kept(text))

    def test_only_the_owners_lines_of_a_chat_export_are_kept(self):
        chat = (f"[05/01/2026, 09:12] Sam: {THEIRS}\n[05/01/2026, 09:13] Robin: {OWN}\n"
                f"[05/01/2026, 09:14] Sam: {THEIRS}")
        self.assertIn("bring the ladder", kept(chat))
        self.assertNotIn("Zebra", kept(chat))
        self.assertEqual("", kept(chat, "Margaret").strip())

    def test_plain_writing_is_kept_whole(self):
        given = own_writing.own_words(f"Hi Sam,\n\n{OWN}\n\nCheers,\nRobin", "Robin")
        self.assertEqual([own_writing.Letter(OWN, "hi", "cheers")], given.letters)

    def test_nothing_gives_nothing(self):
        for text in ("", None, "   \n\n"):
            self.assertEqual(0, own_writing.own_words(text).words())

    def test_what_stands_between_code_marks_is_left_out_and_what_follows_is_kept(self):
        for code in (f"```\n> a\n\n{THEIRS}\n```", f"```{THEIRS}```"):
            self.assertEqual(OWN, kept(f"{code}\n{OWN}"))


class LongTexts(unittest.TestCase):
    def test_the_time_grows_with_the_length_only(self):
        for piece in ('"', "\u201c", "\u00ab", "'", "(", "x", "a-", ",.-", "a@a.", "http://a@", "ok\n", "thanks\n", "hi\n", "\n", "- a\n",
                      "Aa: b\n", "On a\n", "a wrote\n", "From: a\n", "best x, ", "Mr. ", ". ", f"{'a word ' * 9}\n"):
            text = (piece * (LONG_TEXT_CHARS // len(piece) + 1))[:LONG_TEXT_CHARS - 1] + "x"
            with self.subTest(piece=piece):
                started = time.process_time()
                given = own_writing.own_words(text, "Robin")
                split = time.process_time()
                writing_habits.read(given)
                self.assertLess(split - started, MOST_SECONDS)
                self.assertLess(time.process_time() - split, 2 * MOST_SECONDS)


if __name__ == "__main__":
    unittest.main()
