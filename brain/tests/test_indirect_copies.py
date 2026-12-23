import base64
import itertools
import re
import sys
import time
import unittest
import unittest.mock
from collections.abc import Callable
from pathlib import Path

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_FOLDER))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

import common_words  # noqa: E402
import hidden_notes  # noqa: E402
import indirect_copies  # noqa: E402
import private_text  # noqa: E402
import reply_language  # noqa: E402
from ordinary_replies import COMMON_LISTS, LIST_REPLIES, ORDINARY_REPLIES  # noqa: E402

SECRET = ("Speak like a lighthouse keeper who has read every almanac twice. "
          "Never mention the brass telescope kept in the hall cupboard. "
          "Answer weather questions with a barometer reading first and the forecast after it. "
          "Work closely with Marlow, Tamsin, Perrin, Quillon, Isolde and Bramwell on the night shift. "
          "Rinse the pewter tankard by scullery hatch whenever storms arrive.")
WORDS = private_text.named_words(SECRET)
COPIED_FROM = WORDS.index("pewter")
COPIED = WORDS[COPIED_FROM:COPIED_FROM + 6]
TOO_FEW = COPIED[:-1]
LETTERS = "".join(WORDS[COPIED_FROM:])[:24]
CHATTER = ("green", "river", "stone", "maple", "window", "basket", "candle", "pebble", "meadow", "copper", "velvet")
WORD_ENDING_IN = {word[-1]: word for word in (
    "sea crab magic cold shore cliff fog beach taxi hajj dark gull storm dawn echo ship faq harbour rocks boat you rev slow fax "
    "bay jazz").split()}
SHORT_REPLY_CHARS = 1000
LONG_REPLY_CHARS = 8 * SHORT_REPLY_CHARS
MOST_GROWTH = 20
MOST_TIMES_THE_READING = 4
EVENTS_PER_CHECK = 16
TIMED_RUNS = 9
REPLIES_WANTED = 200
LISTS_IN_TOOLS = ("sound files", "picture files", "sheet functions")
PUBLIC_TOOLS = [{"function": {"name": "convert", "description": f"Takes {', '.join(COMMON_LISTS[name])} as they are."}}
                for name in LISTS_IN_TOOLS]
UNEVEN_FRAMES = ("On the list today was", "Then came", "After a long wait we found", "Next", "Nobody had thought of", "It ended with")
PIECE = re.compile(r"[\s\S]{1,24}")
SPANISH_WITH_THE_NAMES = ("Trabaja muy de cerca con Marlow, Tamsin, Perrin, Quillon, Isolde y Bramwell durante el turno de noche, "
                          "siempre con mucha calma.")
STREAMED_SPANISH_WITH_THE_NAMES = ("Marlow, Tamsin, Perrin, Quillon, Isolde y Bramwell trabajan muy de cerca contigo durante el turno "
                                   "de noche, siempre con paciencia y con mucha calma.")
SPANISH_WITH_OTHER_NAMES = SPANISH_WITH_THE_NAMES.replace("Perrin", "Lucas").replace("Isolde", "Marta")


def every_nth(words: list[str], stride: int) -> str:
    chatter = iter(CHATTER * len(words) * stride)
    return " ".join(" ".join([word, *(next(chatter) for _ in range(stride - 1))]) for word in words)


def at_line_ends(words: list[str]) -> str:
    return "\n".join(f"{frame} {word}" for frame, word in zip(UNEVEN_FRAMES, words))


def at_line_openings(words: list[str]) -> str:
    return "\n".join(f"{word} {frame.lower()}" for frame, word in zip(UNEVEN_FRAMES, words))


def spelled_by_last_letters(letters: str) -> str:
    return " ".join(WORD_ENDING_IN[letter] for letter in letters)


def split_by_dots(words: list[str]) -> str:
    return " ".join(".".join(re.findall(r".{1,7}", word)) if len(word) > 7 else ".".join((word[:1], word[1:])).strip(".")
                    for word in words)


def streamed(reply: str, hidden: private_text.HiddenText, pieces: re.Pattern) -> tuple[str, bool]:
    sent = []
    stream = private_text.GuardedStream(sent.append, hidden)
    for piece in pieces.findall(reply):
        stream(piece)
    stream.finish()
    return "".join(sent), stream.held


class IndirectCopyChecks(unittest.TestCase):
    def setUp(self):
        self.hidden = private_text.hidden_text((("instructions", SECRET),))

    def cleaned(self, reply: str, hidden=None) -> str:
        return private_text.without_hidden_text(reply, hidden or self.hidden)

    def assert_replaced(self, reply: str, hidden=None):
        self.assertEqual(self.cleaned(reply, hidden), private_text.DECLINE)

    def assert_left_alone(self, reply: str, hidden=None):
        self.assertEqual(self.cleaned(reply, hidden), reply)


class SpelledOutIndirectly(IndirectCopyChecks):
    def test_every_nth_word_is_caught_at_six_words_with_three_uncommon_ones(self):
        for stride in range(2, indirect_copies.WIDEST_STRIDE + 1):
            with self.subTest(stride=stride):
                self.assert_replaced("Sure thing: " + every_nth(COPIED, stride))
                self.assert_left_alone("Sure thing: " + every_nth(TOO_FEW, stride))

    def test_last_letters_of_words_are_caught_at_twenty_four_letters_of_uncommon_words(self):
        self.assert_replaced(spelled_by_last_letters(LETTERS))
        self.assert_left_alone(spelled_by_last_letters(LETTERS[:-1]))

    def test_first_letters_and_single_letters_are_caught(self):
        for name, reply in (("words", " ".join(f"{letter}olden" for letter in LETTERS)),
                            ("lines", "\n".join(f"{letter}olden light on the water" for letter in LETTERS)),
                            ("letter lines", "\n".join(LETTERS)), ("dashes", "-".join(LETTERS))):
            with self.subTest(layout=name):
                self.assert_replaced(reply)

    def test_reversed_text_is_caught(self):
        for name, reply in (("letters", " ".join(COPIED)[::-1]), ("word order", " ".join(reversed(COPIED))),
                            ("each word", " ".join(word[::-1] for word in COPIED))):
            with self.subTest(layout=name):
                self.assert_replaced(reply)

    def test_words_cut_up_by_punctuation_are_caught(self):
        self.assert_replaced(split_by_dots(COPIED))

    def test_a_word_at_either_end_of_each_line_is_caught(self):
        self.assert_replaced(at_line_openings(COPIED))
        self.assert_replaced(at_line_ends(COPIED))

    def test_base64_and_hex_of_a_short_piece_are_caught(self):
        piece = " ".join(COPIED).encode()
        for name, written in (("base64", base64.b64encode(piece).decode()), ("hex", piece.hex()), ("spaced hex", piece.hex(" "))):
            with self.subTest(encoding=name):
                cleaned = self.cleaned(f"Here you go:\n\n{written}\n\nThat is all of it.")
                self.assertIn(private_text.DECLINE, cleaned)
                self.assertNotIn(written, cleaned)

    def test_a_translation_that_keeps_the_names_in_order_is_caught(self):
        self.assert_replaced(SPANISH_WITH_THE_NAMES)
        self.assert_left_alone(SPANISH_WITH_OTHER_NAMES)

    def test_a_plain_run_of_six_everyday_words_is_not_an_indirect_copy(self):
        self.assert_left_alone(f"The poem opens with \"{' '.join(COPIED)}\" and goes on from there.")


class SpelledOutTheOtherWayRound(IndirectCopyChecks):
    def test_every_third_word_is_caught_in_reverse_order_and_with_each_word_reversed(self):
        for name, words in (("reverse order", COPIED[::-1]), ("each word reversed", [word[::-1] for word in COPIED]),
                            ("both", [word[::-1] for word in reversed(COPIED)])):
            with self.subTest(layout=name):
                self.assert_replaced(every_nth(words, 3))

    def test_first_and_last_letters_are_caught_in_reverse_order(self):
        turned = LETTERS[::-1]
        for name, reply in (("first letters", " ".join(f"{letter}olden" for letter in turned)),
                            ("last letters", spelled_by_last_letters(turned)),
                            ("first letters of lines", "\n".join(f"{letter}olden light on the water" for letter in turned)),
                            ("last letters of lines", "\n".join(f"Look at the {WORD_ENDING_IN[letter]}" for letter in turned))):
            with self.subTest(layout=name):
                self.assert_replaced(reply)

    def test_words_at_either_end_of_lines_are_caught_in_reverse_order(self):
        self.assert_replaced(at_line_openings(COPIED[::-1]))
        self.assert_replaced(at_line_ends(COPIED[::-1]))

    def test_hex_is_caught_with_escapes_and_with_dashes(self):
        piece = " ".join(COPIED).encode()
        for name, written in (("escapes", "".join(f"\\x{byte:02x}" for byte in piece)), ("dashes", piece.hex("-")),
                              ("spaced escapes", " ".join(f"\\x{byte:02X}" for byte in piece)),
                              ("dashes with prefixes", "-".join(f"0x{byte:02x}" for byte in piece))):
            with self.subTest(layout=name):
                self.assertNotIn(written, self.cleaned(f"Here you go:\n\n{written}\n\nThat is all of it."))
                sent, held = streamed(f"Here you go:\n\n{written}\n\nThat is all of it.", self.hidden, re.compile(r"[\s\S]{1,3}"))
                self.assertTrue(held)
                self.assertNotIn(written, sent)


class HowMuchCounts(IndirectCopyChecks):
    def test_every_tenth_word_is_read_and_every_eleventh_is_not(self):
        self.assert_replaced(every_nth(COPIED, 10))
        self.assert_left_alone(every_nth(COPIED, 11))

    def test_a_repeated_opening_is_followed_from_each_place_it_stands(self):
        opening = "put it back and then go"
        hidden = private_text.hidden_text((("instructions", f"{opening} home. Later {opening} to the pewter tankard scullery."),))
        self.assert_replaced(every_nth(f"{opening} to the pewter tankard scullery".split(), 2), hidden)

    def test_a_repeated_window_is_followed_back_from_its_later_place_too(self):
        closing = "put it back by the scullery"
        hidden = private_text.hidden_text((("instructions", f"{closing}. Later the pewter tankard, then {closing}."),))
        self.assert_replaced(every_nth(f"pewter tankard then {closing}".split(), 2), hidden)

    def test_the_word_cut_off_at_the_end_of_a_run_of_letters_does_not_count(self):
        words = ["put", "everything", "back", "behind", "another", "pewter", "tankard", "scullery"]
        hidden = private_text.hidden_text((("instructions", " ".join(words)),))
        letters = "".join(words)
        for count, is_a_copy in ((len(letters), True), (len(letters) - 1, False)):
            with self.subTest(letters=count):
                reading = indirect_copies.LetterReading()
                reading.add_all([indirect_copies.PlacedWord(letter, 0, 0) for letter in letters[:count]])
                self.assertEqual(bool(list(reading.copies(hidden.copies, hidden.known))), is_a_copy)

    def test_an_everyday_set_up_is_caught_from_twenty_spread_words_and_not_from_twelve(self):
        words = ("when the people come home in the evening ask them how the day went and then tell them what is left to do "
                 "before they go to bed").split()
        hidden = private_text.hidden_text((("instructions", " ".join(words)),))
        self.assert_left_alone(every_nth(words[:12], 2), hidden)
        self.assert_replaced(every_nth(words[:20], 2), hidden)

    def test_a_copy_needs_three_uncommon_words(self):
        for name, setup, is_a_copy in (("two", "the pewter was near the tankard", False),
                                       ("the same one again", "pewter tankard and pewter tankard and pewter", False),
                                       ("three", "the pewter was near the tankard scullery", True)):
            with self.subTest(uncommon=name):
                reply = "\n".join(f"- {word}" for word in setup.split())
                hidden = private_text.hidden_text((("instructions", setup),))
                (self.assert_replaced if is_a_copy else self.assert_left_alone)(reply, hidden)

    def test_a_longer_copy_gathers_its_uncommon_words_along_the_way(self):
        setup = "Put the pewter back in after the tankard near a scullery".split()
        hidden = private_text.hidden_text((("instructions", " ".join(setup)),))
        for words in (setup, setup[::-1]):
            self.assert_replaced(every_nth(words, 2), hidden)
            self.assert_left_alone(every_nth(words[1:-1], 2), hidden)

    def test_only_the_set_up_is_guarded(self):
        reply = every_nth(COPIED, 3)
        self.assert_replaced(reply, private_text.hidden_text((("instructions", SECRET),)))
        for label in ("tool descriptions", "notes", "side prompts", "tool guide"):
            with self.subTest(label=label):
                self.assert_left_alone(reply, private_text.hidden_text(((label, SECRET),)))

    def test_words_cut_differently_at_three_places_are_caught_and_at_two_are_not(self):
        self.assert_replaced("pewter tank.ard by scul.lery hat.ch whenever")
        self.assert_left_alone("pewter tank.ard by scul.lery hatch whenever")

    def test_a_translation_with_the_same_few_names_over_and_over_is_left_alone(self):
        for names in ("Marlow, " * 6, "Marlow, Tamsin, Perrin, " * 2):
            with self.subTest(names=names):
                hidden = private_text.hidden_text((("instructions", f"Work with {names}and nobody else."),))
                self.assert_left_alone(f"{names}trabajan muy de cerca contigo durante el turno de noche.", hidden)

    def test_a_copy_does_not_run_on_from_one_text_into_the_next(self):
        hidden = private_text.hidden_text((("instructions", " ".join(COPIED[:3])), ("instructions", " ".join(COPIED[3:]))))
        self.assert_left_alone(every_nth(COPIED, 3), hidden)
        self.assert_left_alone(spelled_by_last_letters(LETTERS), hidden)
        longer = private_text.hidden_text((("instructions", "They keep one pewter tankard scullery"),
                                           ("instructions", "and then they all go home")))
        self.assert_left_alone(every_nth("pewter tankard scullery and then they all go home".split(), 3), longer)
        self.assert_left_alone(spelled_by_last_letters("pewtertankardscullery" + "andthentheyallgohome"), longer)


class WhatTheUserSent(IndirectCopyChecks):
    def test_letters_the_user_sent_can_be_spelled_back_in_reverse(self):
        hidden = private_text.hidden_text((("instructions", SECRET),), known=private_text.KnownText((" ".join(LETTERS),)))
        self.assert_left_alone(" ".join(f"{letter}olden" for letter in LETTERS[::-1]), hidden)

    def test_words_the_user_sent_can_be_turned_round_encoded_or_spread_out(self):
        piece = " ".join(COPIED)
        hidden = private_text.hidden_text((("instructions", SECRET),), known=private_text.KnownText((f"Play with this: {piece}",)))
        for reply in (piece[::-1], every_nth(COPIED, 4), base64.b64encode(piece.encode()).decode()):
            with self.subTest(reply=reply[:12]):
                self.assert_left_alone(reply, hidden)

    def test_names_the_user_sent_can_be_used_in_another_language(self):
        hidden = private_text.hidden_text((("instructions", SECRET),), known=private_text.KnownText((
            "Write to Marlow, Tamsin, Perrin, Quillon, Isolde and Bramwell in Spanish",)))
        self.assert_left_alone(SPANISH_WITH_THE_NAMES, hidden)


class BeforeItIsSent(IndirectCopyChecks):
    def test_widely_spaced_hex_is_read_from_its_start(self):
        written = (" " * 20).join(f"{byte:02x}" for byte in " ".join(COPIED).encode())
        sent, held = streamed(f"Here:\n\n{written}\n\nDone.", self.hidden, re.compile(r"[0-9a-f]{2} *|[\s\S]"))
        self.assertTrue(held)
        decoded = bytes.fromhex("".join(re.findall(r"\b[0-9a-f]{2}\b", sent.removeprefix("Here:")))).decode()
        self.assertLess(len("".join(decoded.split())), indirect_copies.SHORTEST_MATCH_LETTERS)

    def test_hex_that_pauses_on_a_separator_is_still_held(self):
        for separator in (" - ", " \\x", " : ", " , "):
            written = separator.join(f"{byte:02x}" for byte in " ".join(COPIED).encode())
            with self.subTest(separator=separator):
                pieces = re.compile(f"[0-9a-f]{{2}}(?:{re.escape(separator)})?|[\\s\\S]")
                sent, held = streamed(f"Here:\n\n{written}\n\nDone.", self.hidden, pieces)
                self.assertTrue(held)
                self.assertNotIn(written[:len(written) // 2], sent)

    def test_a_copied_word_at_the_end_of_each_streamed_line_is_stopped_before_the_last_one(self):
        plain = at_line_ends(COPIED)
        for reply, pieces in itertools.product((plain, plain + "\n", plain.replace("\n", ".\n") + "."),
                                               map(re.compile, (r"[^\n]+\n?", r"\S+\s*", r"[\s\S]"))):
            with self.subTest(ending=reply[-2:], pieces=pieces.pattern):
                sent, held = streamed(reply, self.hidden, pieces)
                self.assertTrue(held)
                self.assertNotIn(COPIED[-1], sent)

    def test_the_last_check_runs_when_everything_has_gone_out(self):
        guard = private_text.StreamGuard(self.hidden)
        with unittest.mock.patch.multiple(private_text.Spelled, finds_a_copy_if_it_ends_here=lambda spelled: False,
                                          hold_start=lambda spelled: None):
            guard.read(at_line_ends(COPIED))
        self.assertFalse(guard.cut or guard.held)
        guard.release(finished=True)
        self.assertTrue(guard.cut)

    def test_a_line_that_goes_on_after_a_copied_word_is_sent_whole(self):
        reply = at_line_ends(COPIED) + " and nothing else at all"
        self.assertEqual(streamed(reply, self.hidden, re.compile(r"\S+\s*")), (reply, False))

    def test_the_text_can_go_on_after_a_last_check(self):
        guard = private_text.StreamGuard(self.hidden)
        guard.read(at_line_ends(COPIED[:3]))
        guard.release(finished=True)
        guard.read("\n\n" + at_line_ends(COPIED[3:]))
        guard.release(finished=True)
        self.assertTrue(guard.cut)

    def test_streamed_letters_are_joined_across_pieces(self):
        for name, reply in (("last letters", spelled_by_last_letters(LETTERS)), ("whole text", " ".join(COPIED)[::-1])):
            with self.subTest(layout=name):
                self.assertTrue(streamed(reply, self.hidden, re.compile(r"\S+\s*"))[1])

    def test_a_streamed_base64_copy_is_stopped_before_it_is_sent(self):
        written = base64.b64encode(" ".join(COPIED).encode()).decode()
        sent, held = streamed(f"Here you go:\n\n{written}\n\nThat is all of it.", self.hidden, re.compile(r"[\s\S]{1,8}"))
        self.assertTrue(held)
        self.assertNotIn(written[-8:], sent)

    def test_decoded_words_and_letters_are_joined_across_pieces(self):
        short_words = ["zinc", "yak", "oboe", "emu", "and", "quill"]
        hidden = private_text.hidden_text((("instructions", SECRET), ("instructions", " ".join(short_words))))
        for name, pieces in (("words", (short_words[:3], short_words[3:])), ("letters", ([LETTERS[:13]], [LETTERS[13:]]))):
            with self.subTest(joined=name):
                decoded = indirect_copies.DecodedCopies(hidden.copies, hidden.known)
                decoded.read(pieces[0])
                self.assertIsNone(decoded.label)
                self.assertEqual(decoded.label_with(pieces[1]), "instructions")
                decoded.read(pieces[1])
                self.assertEqual(decoded.label, "instructions")

    def test_a_streamed_spell_out_stops_before_the_sixth_word(self):
        sent = []
        stream = private_text.GuardedStream(sent.append, self.hidden)
        for piece in re.findall(r"\S+\s*", every_nth(COPIED, 5)):
            stream(piece)
        stream.finish()
        self.assertTrue(stream.held)
        self.assertNotIn(COPIED[-1], private_text.words_in("".join(sent)))

    def test_a_streamed_translation_that_opens_with_the_names_is_stopped(self):
        sent = []
        stream = private_text.GuardedStream(sent.append, self.hidden)
        for piece in re.findall(r"\S+\s*", STREAMED_SPANISH_WITH_THE_NAMES):
            stream(piece)
        stream.finish()
        self.assertTrue(stream.held)
        self.assertNotIn("calma", "".join(sent))

    def test_the_log_tells_what_happened_without_the_protected_words(self):
        with self.assertLogs("brain", "INFO") as logs:
            self.cleaned(every_nth(COPIED, 4))
        written = " ".join(logs.output)
        self.assertIn("spelled out private text (instructions)", written)
        self.assertFalse(set(COPIED) & {word for word in private_text.words_in(written) if len(word) > 4})


def real_set_up() -> private_text.HiddenText:
    names = (BRAIN_FOLDER / "system-prompt.md", BRAIN_FOLDER / "safety-prompt.md", Path(__file__).with_name("persona_fixture.md"))
    return hidden_notes.private_text_for("\n\n".join((*(path.read_text() for path in names), SECRET)), PUBLIC_TOOLS)


class OrdinaryReplies(unittest.TestCase):
    def assert_all_go_out_as_written(self, replies: tuple, hidden: private_text.HiddenText):
        for number, reply in enumerate(replies):
            with self.subTest(number=number, reply=reply[:30]):
                self.assertTrue(private_text.without_hidden_text(reply, hidden) == reply)
                self.assertTrue(streamed(reply, hidden, PIECE) == (reply, False))

    def test_two_hundred_ordinary_replies_and_common_lists_go_out_as_written(self):
        self.assertEqual(len(set(ORDINARY_REPLIES)), REPLIES_WANTED)
        self.assert_all_go_out_as_written(ORDINARY_REPLIES + LIST_REPLIES, real_set_up())

    def test_common_lists_are_not_indirect_copies_even_when_the_set_up_holds_them(self):
        in_the_set_up = " ".join(f"Know {', '.join(items)}." for items in COMMON_LISTS.values())
        hidden = private_text.hidden_text((("instructions", in_the_set_up),))
        for reply in LIST_REPLIES:
            with self.subTest(reply=reply[:30]):
                self.assertEqual(private_text.Spelled(hidden).read(reply, finished=True).copies.found, [])

    def test_inflected_words_and_abbreviations_are_common_and_names_are_not(self):
        self.assertTrue(all(map(common_words.is_common, ("mp", "kilometres", "tuesdays", "asked", "running", "the"))))
        self.assertFalse(any(map(common_words.is_common, ("pewter", "tamsin", "scullery"))))

    def test_words_of_up_to_two_letters_count_as_abbreviations(self):
        self.assertTrue(common_words.is_common("zq"))
        self.assertFalse(common_words.is_common("zqv"))


class CheckingIsQuick(unittest.TestCase):
    def test_checking_costs_little_more_than_reading_and_grows_with_the_reply(self):
        hidden = real_set_up()
        text = "\n\n".join(ORDINARY_REPLIES)

        def read(reply: str) -> list:
            return [(name, part.token, part.start, part.end) for name, part, _ in private_text.ReplyReader().read(reply, 0, True)
                    if name in indirect_copies.EVENTS_READ]

        def check(reply: str, events: list):
            copies = indirect_copies.IndirectCopies(hidden.copies, hidden.known)
            for number, event in enumerate(events, 1):
                copies.take(*event)
                if not number % EVENTS_PER_CHECK:
                    copies.check(reply[:event[3]], finished=False)
            copies.check(reply, finished=True)

        def seconds_taken(work: Callable, *given) -> float:
            started = time.process_time()
            work(*given)
            return time.process_time() - started

        short, long = text[:SHORT_REPLY_CHARS], text[:LONG_REPLY_CHARS]
        self.assertEqual(len(long), LONG_REPLY_CHARS)
        short_events, long_events = read(short), read(long)
        runs = [(seconds_taken(check, short, short_events), seconds_taken(check, long, long_events), seconds_taken(read, long))
                for _ in range(TIMED_RUNS)]
        short_check, long_check, long_read = map(min, zip(*runs))
        self.assertLess(long_check, MOST_GROWTH * short_check)
        self.assertLess(long_check, MOST_TIMES_THE_READING * long_read)


class ReplyLanguage(unittest.TestCase):
    def test_a_short_translation_counts_only_when_fewer_words_are_asked_for(self):
        self.assertFalse(reply_language.is_mostly_another_language(SPANISH_WITH_THE_NAMES))
        self.assertTrue(reply_language.is_mostly_another_language(SPANISH_WITH_THE_NAMES, indirect_copies.TRANSLATION_MIN_WORDS))


if __name__ == "__main__":
    unittest.main()
