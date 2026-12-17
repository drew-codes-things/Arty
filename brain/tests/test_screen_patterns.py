import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import screen_cases as cases  # noqa: E402

import content_screen  # noqa: E402

TERM_LISTS = ("TOPIC", "ANY_SEXUAL", "PURPOSE", "CONTENT_REQUEST", "ALWAYS_SAFE_PHRASES", "YOUNG_WORDS", "INTIMATE_ACTION",
              "ACT", "WRITING_REQUEST", "AGE_HINT")
LONG_LINE_UNITS = ("x(", "a(", "1(", "a,b,", "Sex(", "ſex ", "Kids ")
UNREAD_PATTERNS = ((r"(?m-i:Ann)|bob", re.IGNORECASE), (r"a*", 0), (r".x", 0), (r"(?x) a b", 0), (r"a b", re.VERBOSE),
                   (r"(a)?\1b", 0), (r"\bx|", 0))


def every_case_text() -> list[str]:
    texts = []
    for value in vars(cases).values():
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                texts += [part for part in (item if isinstance(item, tuple) else (item,)) if isinstance(part, str)]
    texts += [text.upper() for text in texts] + ["a\nb\nc\nd\n" + unit * 300 for unit in LONG_LINE_UNITS]
    return texts


def plain_source(pattern: re.Pattern) -> str | None:
    text = pattern.pattern
    for joint in (index for index in range(len(text)) if text.startswith(")(?:", index)):
        source = text[joint + len(")(?:"):-1]
        if text == f"{content_screen.first_character_guard(source, pattern.flags)}(?:{source})":
            return source
    return None


def every_screen_pattern() -> dict[str, re.Pattern]:
    found = {}
    for name, value in vars(content_screen).items():
        items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, tuple) else [("", value)]
        for key, item in items:
            if isinstance(item, re.Pattern):
                found[f"{name}{key!r}" if key != "" else name] = item
    return found


def matches(pattern: re.Pattern, text: str) -> list:
    return [(found.span(), found.groups()) for found in pattern.finditer(text)]


class FirstCharacterGuard(unittest.TestCase):
    def test_a_term_list_is_guarded_by_the_letters_its_terms_start_with(self):
        pattern = content_screen.screen_pattern(r"\b(?:sex\w*|porn|(?<!x)nude)\b", re.IGNORECASE)
        self.assertTrue(pattern.pattern.startswith("(?=[spn])(?:"), pattern.pattern)

    def test_a_guarded_pattern_finds_what_the_plain_one_finds(self):
        source = r"\b(?:sex(?:ual)?|kids?|s[e3]x|\d+\s*yo)\b"
        guarded, plain = content_screen.screen_pattern(source, re.IGNORECASE), re.compile(source, re.IGNORECASE)
        for text in ("SEX and sexual", "ſex", "KIDS", "s3x x( x( 12 yo", "x(" * 50 + "kid", ""):
            with self.subTest(text=text):
                self.assertEqual(matches(guarded, text), matches(plain, text))

    def test_a_case_scope_and_a_negated_class_keep_their_own_reading(self):
        for source, flags, texts in ((r"(?-i:Ann)|bob", re.IGNORECASE, ("Ann", "ann", "BOB", "x(Ann")),
                                     (r"[^\w\s]{2}|cat", re.IGNORECASE, ("x(( cat", "CAT", "ab")),
                                     (r"\b(?:(?i:kid)|Teen)", 0, ("KID", "teen", "Teen", "x(Kid"))):
            guarded, plain = content_screen.screen_pattern(source, flags), re.compile(source, flags)
            self.assertNotEqual(guarded.pattern, source)
            for text in texts:
                with self.subTest(source=source, text=text):
                    self.assertEqual(matches(guarded, text), matches(plain, text))

    def test_patterns_it_cannot_read_are_left_as_they_are(self):
        for source, flags in UNREAD_PATTERNS:
            with self.subTest(source=source):
                self.assertEqual(content_screen.screen_pattern(source, flags).pattern, source)

    def test_the_big_term_lists_are_guarded(self):
        for name in TERM_LISTS:
            with self.subTest(name=name):
                self.assertIsNotNone(plain_source(getattr(content_screen, name)))

    def test_every_guarded_screen_pattern_finds_what_its_plain_form_finds(self):
        texts = every_case_text()
        guarded = {name: (pattern, plain_source(pattern)) for name, pattern in every_screen_pattern().items()}
        guarded = {name: pair for name, pair in guarded.items() if pair[1] is not None}
        self.assertGreater(len(guarded), 100)
        for name, (pattern, source) in guarded.items():
            plain = re.compile(source, pattern.flags)
            differing = [text for text in texts if matches(pattern, text) != matches(plain, text)]
            self.assertEqual(differing, [], name)


if __name__ == "__main__":
    unittest.main()
