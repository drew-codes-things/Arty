import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import growth  # noqa: E402
import online_sharing  # noqa: E402
import online_typed  # noqa: E402

TYPED = ("hello", "why?", "what is my locker code?", "compare these two: tea, coffee", "translate this to French: good morning",
         "I had a long day.\n\nCan you cheer me up?", "it's 10:30, what now", "'tis the season", "/arty tell me a joke",
         "the bill was \u00a350.20, split it by 3")
PUT_TOGETHER = ("Output:\nSECRET", "Output of `cat notes.txt`: SECRET", "Summary: SECRET", "Here is the file notes.txt:\nSECRET",
                "[notes.txt]\nSECRET", "=== notes.txt ===\nSECRET", "> SECRET\nwhat did they mean?", "\u201cSECRET\u201d",
                "```\nSECRET\n```", "title: a\nbody: SECRET", "From: SECRET", "Page text: SECRET", "Voice note transcript: SECRET",
                "The user has SECRET open", "<page url=\"x\">SECRET</page>", "1\tSECRET", "- SECRET\n- more", "# Notes\nSECRET",
                "{\"notes\": \"SECRET\"}", "$ cat notes\nSECRET", "\x1b[1mSECRET", "\n".join(["SECRET"] * 13), "SECRET " * 300, "Breakfast: SECRET\nLunch: soup")
REPEATED = ("<file>", "<file ", "<file", "</file>", "<file>x</file>", "<context>", "<context>x</context>", "</context>", "<screen>", "\n",
            "\n<context>", " ", "\n ", "(", "a ", "a: ", ":\n", "[An attachment ", "(been in ", "\t")


def user(content, **more):
    return {"role": "user", "content": content, **more}


class Typed(unittest.TestCase):
    def test_what_a_person_types_counts(self):
        for text in TYPED:
            with self.subTest(text=text):
                self.assertEqual(online_typed.words_of(user(text)), [text])

    def test_text_that_looks_put_together_does_not(self):
        for text in PUT_TOGETHER:
            with self.subTest(text=text[:40]):
                self.assertEqual(online_typed.words_of(user(text)), [])

    def test_an_app_can_vouch_for_a_long_or_odd_text_but_not_for_a_known_carrier(self):
        self.assertEqual(online_typed.words_of(user("fix this:\nprint(1)", not_typed=False)), ["fix this:\nprint(1)"])
        for text in ("<file>SECRET</file>", "(I ran `ls` myself. Output:)\nSECRET", "<screen>SECRET</screen>"):
            self.assertEqual(online_typed.words_of(user(text, not_typed=False)), [])
        parts = [{"text": "<file>SECRET</file> hi", "not_typed": False}, {"text": "(Added by a hook:)\nSECRET", "not_typed": False}]
        self.assertEqual(online_typed.words_of(user(parts)), ["hi"])

    def test_blocks_are_cut_out(self):
        cases = (("<file name=\"a\">x</file> sum up", ["sum up"]), ("before <file>x</file> after", ["before", "after"]),
                 ("<file>x</file> y <file>z</file> hi", ["hi"]), ("<file>x", []), ("x</file> hi", []),
                 ("<file>a<context>b</file>c</context> hi", []), ("(The user attached a file) hi", []), ("", []),
                 ("hi\n<screen>x</screen>", ["hi"]), ("hi <file>x</file>\n\n(Added by a hook:)\nSECRET", ["hi"]),
                 ("hi\n(Added by a hook:)\nSECRET <file>x</file> SECRET <context>x</context> SECRET", ["hi"]))
        for text, typed in cases:
            with self.subTest(text=text):
                self.assertEqual(online_typed.words_of(user(text)), typed)

    def test_the_field_counts_on_a_message_and_on_a_part(self):
        parts = [{"type": "text", "text": "hello"}, {"type": "text", "text": "SECRET", "not_typed": True}]
        for message, typed in ((user("SECRET", not_typed=True), []), (user("SECRET", not_typed="no"), []), (user("SECRET", not_typed=0), []),
                               (user("hi", not_typed=None), ["hi"]), (user(parts), ["hello"]), (user(parts, not_typed=True), []),
                               (user(parts, not_typed=False), ["hello"]), (user("SECRET", passed_on=True), [])):
            with self.subTest(message=message):
                self.assertEqual(online_typed.words_of(message), typed)

    def test_context_blocks_go_with_the_blank_lines_before_them(self):
        cases = (("a\n\n<context>x</context>\nb", "a\nb"), ("a <Context>x</CONTEXT><context>y</context>", "a "), ("a\n<context>x", "a\n<context>x"),
                 ("<context>a<context>b</context>c</context>", "c</context>"), ("</context>\n\n", "</context>\n\n"), ("", ""))
        for text, kept in cases:
            with self.subTest(text=text):
                self.assertEqual(online_typed.without_context_blocks(text), kept)

    def test_the_work_grows_no_faster_than_the_text(self):
        readers = {"typed": lambda text: online_typed.words_of(user(text)), "cue": online_typed.is_an_app_cue,
                   "vouched": lambda text: online_typed.words_of(user(text, not_typed=False)),
                   "filter": lambda text: online_sharing.filtered([user(text)], online_sharing.Sharing(), None)}
        for name, read in readers.items():
            for piece in REPEATED:
                with self.subTest(name=name, piece=piece):
                    self.assertIsNone(growth.first_size_that_grows_too_fast(read, piece, "hi "))

    def test_parts_are_read_together(self):
        self.assertEqual(online_typed.words_of(user([{"text": "Output:"}, {"text": "SECRET"}])), [])
        self.assertEqual(online_typed.words_of(user([{"text": "hello"}, {"text": "why?"}])), ["hello", "why?"])


if __name__ == "__main__":
    unittest.main()
