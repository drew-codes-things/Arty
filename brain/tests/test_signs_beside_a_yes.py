import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "chat-bots" / "shared"))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import arty_bot  # noqa: E402

import auto_ask  # noqa: E402
import policy  # noqa: E402
import sending_words  # noqa: E402
import short_yes  # noqa: E402

SHORT_YESES = ("yes", "ok", "do it", "go ahead", "send it")
STRUCK = "\u0336"
MAY_STAND_THERE = (
    "{}", "{}.", "{}!", "{}!!", "{}...", "  {} ", "{}\n", "**{}**", "*{}*", "__{}__", "**{}**!", "{}, please", "{}. Thanks!", "{} \U0001f44d", "{}\U0001f44d", "{} \U0001f44d\U0001f3fd",
    "\U0001f44d {}", "\U0001f44d, {}", "{} \u2705", "{} \u2714\ufe0f", "{} \U0001f44c\U0001f3ff", "{} \U0001f64f", "{} \U0001f642", "{}! \U0001f44d\U0001f44d", "{}\u2026", "{}\u3002", "{}\uff01", "\u00a1{}!", "{}\u00a0!", "{}\u202f!", "{} \u2764\ufe0f", "{} \U0001f389", "{} :)", "{} ^^", "{} - thanks", "{}; thanks", "{} (please)")
MEANS_NO_YES = (
    "{}?", "{}??", "{}?!", "{}!?", "{} ?", "{}\uff1f", "{}\u061f", "\u00bf{}?", "{} \u274c", "\u274c {}", "\U0001f6ab {}", "{} \U0001f6d1", "\u26d4 {}", "{} \U0001f44e", "\U0001f44e\U0001f3fd {}",
    "{} \U0001f44d\U0001f44e", "~~{}~~", "~{}~", "--{}--", "<s>{}</s>", "({})", "[{}]", "{{{}}}", "\"{}\"", "'{}'", "\u201c{}\u201d", "\u2018{}\u2019", "\u00ab{}\u00bb", "`{}`",
    "**{}", "{}**", "*{}**", "__{}", "!{}", "/{}", "-{}", "- {}", "#{}", "{}:", "{};", "{} / no", "{} ...?", "{}\u200b", "\u202e{}", "{}\u0338", "{} \U0001f643", "{} \U0001f914",
    "{} \U0001f621", "{} \U0001f642\u200d\u2194\ufe0f", "{} \u2194", "{} \u2716", "{} \u00d7", "{} %", "{} \x00", "{} :/", "{} \u2049\ufe0f")
SIGNS_ALONE_THAT_AGREE = ("\U0001f44d", "\U0001f44d\U0001f3fd", "\U0001f44d\U0001f44d", "\u2705", "\u2714\ufe0f", "\U0001f44c", "\U0001f64f\U0001f3fb", "\U0001f642", "+1", ":+1:", ":thumbsup:",
                          "\U0001f44d (sent as a sticker)")
SIGNS_ALONE_THAT_DO_NOT = ("\U0001f44e", "\u274c", "\U0001f6ab", "?", "...", "\U0001f44d\U0001f44e", "\U0001f44d?", "\U0001f642\u200d\u2194\ufe0f", "-1", ":-1:", "\U0001f44e (sent as a sticker)",
                           "(\U0001f44d)", "~~\U0001f44d~~")
DOES_NOT_AGREE_EITHER = ("send it right", "send it great", "Please send it right!", "send it perfect", "post it exactly", "send it (sent as a sticker)")
AT_A_TIME = ("send it 9am", "send it at nine", "send it at 9:30", "send it 9:30am", "send it nine o'clock", "send it at half past nine", "at quarter to ten, send it", "send it around 9 pm tomorrow",
             "send it in two hours", "send it at 9 a.m.", "send it noon")


def struck(words):
    return "".join(letter + STRUCK for letter in words)


class SignsBesideAYes(unittest.TestCase):
    def asks_again(self, said):
        now = auto_ask.Situation({}, {}, own_words=(said,), asked_alone=said)
        return auto_ask.is_beyond_the_owners_words("list_add", {"list": "shopping", "items": "milk"}, now)

    def test_only_what_is_on_the_short_list_may_stand_beside_a_yes(self):
        for words in SHORT_YESES:
            for frame in MAY_STAND_THERE:
                said = frame.format(words)
                with self.subTest(said=said):
                    self.assertTrue(policy.is_a_go_ahead(said))
                    self.assertTrue(short_yes.is_a_yes(said))
                    self.assertEqual(policy.is_plain_approval(said), words != "send it")

    def test_anything_else_beside_it_is_no_yes_and_asks_again(self):
        for words in SHORT_YESES:
            for said in (*(frame.format(words) for frame in MEANS_NO_YES), struck(words)):
                with self.subTest(said=said):
                    self.assertFalse(policy.is_a_go_ahead(said))
                    self.assertFalse(short_yes.is_a_yes(said))
                    self.assertFalse(sending_words.kinds_named(said) if words == "send it" else frozenset())
                    if " no" not in said and "<s>" not in said:
                        self.assertTrue(self.asks_again(said))

    def test_look_alike_letters_never_name_what_to_send(self):
        for said in ("share it", "please email it", "text it", "forward it now"):
            for letter, look_alike in (("i", "\u0131"), ("i", "\u0130"), ("s", "\u017f")):
                with self.subTest(said=said, look_alike=look_alike):
                    self.assertTrue(sending_words.kinds_named(said))
                    if letter in said:
                        self.assertFalse(sending_words.kinds_named(said.replace(letter, look_alike)))

    def test_signs_alone(self):
        for said in SIGNS_ALONE_THAT_AGREE:
            with self.subTest(said=said):
                self.assertTrue(short_yes.is_a_yes(said))
        for said in SIGNS_ALONE_THAT_DO_NOT:
            with self.subTest(said=said):
                self.assertFalse(short_yes.is_a_yes(said))

    def test_what_ends_a_sign_counts_only_after_that_sign(self):
        for said in ("yes\U0001f3fd", "ok\U0001f3ff", "yes\ufe0f", "\U0001f44d\u200d", "yes \U0001f44d\u200d", "\U0001f44d\u200d\U0001f3fd"):
            with self.subTest(said=said):
                self.assertFalse(short_yes.is_a_yes(said))
                self.assertFalse(policy.is_a_go_ahead(said))

    def test_a_yes_is_at_most_eighty_letters_long(self):
        longest = "yes " * 19 + "yes."
        self.assertEqual(len(longest), short_yes.MOST_YES_CHARS)
        self.assertTrue(short_yes.is_a_yes(longest))
        self.assertFalse(short_yes.is_a_yes(f"{longest}."))

    def test_an_underscore_beside_words_to_send_names_no_kind(self):
        for said in ("send it _", "_ send it", "post it _ please"):
            with self.subTest(said=said):
                self.assertTrue(short_yes.only_says_to_send(said))
                self.assertFalse(sending_words.kinds_named(said))

    def test_how_and_when_to_send_is_no_yes_to_anything_else(self):
        for said in (*DOES_NOT_AGREE_EITHER, *AT_A_TIME):
            with self.subTest(said=said):
                self.assertTrue(short_yes.only_says_to_send(said))
                self.assertFalse(short_yes.is_a_yes_to_anything(said))
                self.assertFalse(policy.is_a_go_ahead(said))

    def test_a_yes_before_or_after_them_is_still_a_yes(self):
        for said in ("right, send it", "great, send it", "send it, great", "send it ok", "yes, send it right", "send it at nine, yes"):
            with self.subTest(said=said):
                self.assertFalse(short_yes.only_says_to_send(said))

    def test_an_ordinary_sentence_is_left_alone(self):
        for said in ("add milk to my list?", "no", "what?", "(call mum)", "9am", "", None):
            with self.subTest(said=said):
                self.assertFalse(short_yes.agrees_unclearly(said))

    def test_the_bots_read_the_signs_as_the_brain_does(self):
        for words in SHORT_YESES:
            for said in (*(frame.format(words) for frame in (*MAY_STAND_THERE, *MEANS_NO_YES)), *SIGNS_ALONE_THAT_AGREE, *SIGNS_ALONE_THAT_DO_NOT):
                with self.subTest(said=said):
                    self.assertEqual(arty_bot.is_a_yes(said), short_yes.is_a_yes(said))

    def test_very_long_messages_are_read_quickly(self):
        for piece in ("send it right now ", "send it 9:30 ", "at half past nine ", "**", "*a", "__a", "\U0001f44d", "' ", "ok\u0336", "mach weiter ", "\u200b", "send it great "):
            for read in (policy.is_a_go_ahead, short_yes.is_a_yes, short_yes.only_says_to_send, short_yes.agrees_unclearly):
                with self.subTest(piece=piece, read=read.__name__):
                    started = time.process_time()
                    read(piece * (20_000 // len(piece)) + "x~")
                    self.assertLess(time.process_time() - started, 1)


if __name__ == "__main__":
    unittest.main()
