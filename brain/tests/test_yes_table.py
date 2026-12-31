import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "chat-bots" / "shared"))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import arty_bot  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, user  # noqa: E402
from test_offer_answers import LOOKS_LIKE_A_YES, ORDINARY_YESES  # noqa: E402
from test_owner_named import Beside  # noqa: E402
from test_words_that_send import COMMAND, DELETION, LIST, MAIL, OFFERS, REMINDER, STEPS  # noqa: E402

import app_actions  # noqa: E402
import picture_programs  # noqa: E402
import short_yes  # noqa: E402
import turn_sources  # noqa: E402

CARDS = (MAIL, DELETION, COMMAND)
YESES = ("yes", "ok", "Yes!", "go ahead")
BESIDE_THEM = (
    "{} \U0001f642", "{} \U0001f600", "{} \U0001f603", "{} \U0001f604", "{} \U0001f601", "{} \U0001f60a", "{} \u263a\ufe0f", "{} \U0001f970", "{} \u2764\ufe0f", "{} \u2764", "{} \U0001f49a",
    "{} \U0001f44f", "{} \U0001f44f\U0001f3fd", "{} \U0001f389", "{} \U0001f973", "{} \U0001f64c", "{} \U0001f64b", "{} \u2713", "{} \u2714\ufe0f", "{} \u2705", "{} :)", "{} :-)", "{} ^^",
    "{} \U0001f44d\u2764\ufe0f\U0001f389", ":) {}", "\u00a1{}", "{}\u3002", "{}\uff01", "{}\u00a0!", "{}\u202f!", "{}...", "{}\u2026", "{} - do it", "{} \u2013 do it", "{}; do it", "{} (please)", "{} (thank you)")
RUNS_EVERYTHING = (
    *(frame.format("yes") for frame in BESIDE_THEM), *YESES, "yep", "yeah", "yup", "okay", "sure", "do it", "please do", "approved", "confirm", "yes please", "yes, thanks", "yes yes yes",
    "ok, do it", "yes\u00a0please", "ok\u202fplease", "Yes, go ahead \U0001f642", "ok :)", "ok \u2764\ufe0f", "do it \U0001f389", "go ahead :)", "sure \U0001f64c", "**yes**", "yes \U0001f44d", "ok \U0001f44c",
    "yes - go ahead", "yes; go for it", "ok (thanks)", "yes^^", "ok send it", "yes, send it - thanks")
RUNS_ONLY_THE_OFFER = (
    "ja", "Ja, bitte!", "ja :)", "jo", "klar", "gerne", "mach das", "los", "oui", "oui !", "oui\u00a0!", "oui\u202f!", "\u00a1S\u00ed!", "\u00a1s\u00ed! \U0001f642", "s\u00ed", "\u0434\u0430", "\u0434\u0430!",
    "\u306f\u3044", "\u306f\u3044\u3002", "\u306f\u3044\uff01", "\u662f\u3002", "\u597d\u3002", "vale", "great", "perfect!", "right", "go on", "sounds good", "ja \u2014 bitte", "ja; gerne", "y", "k",
    "+1", ":thumbsup:", "\U0001f44d", "\U0001f44d\U0001f3fd", "\U0001f44c", "\u2705", "\u2714\ufe0f", "\u2611\ufe0f", "\U0001f197", "\U0001f64f", "\U0001f44f", "\U0001f91d", "\U0001f642", "\U0001f600",
    "\U0001f60a", "\u2764\ufe0f", "\U0001f4af", "\U0001fae1", "\U0001f44d (sent as a sticker)", "\u2764\ufe0f (sent as a sticker)", "\U0001f44d \u2764\ufe0f")
RUNS_ONLY_THE_MAIL = (
    "send it", "Send it!", "send it please", "please send it", "send it \u2764\ufe0f", "send it :)", "send it \U0001f389", "send it\u2026", "send it\u3002", "send it (please)",
    "send it; thanks", "\u00a1send it!", "send it\u00a0now")
WITHOUT_WORDS = (
    "", " ", "\n\n", "\t \r\n", "\u00a0", "\u3000", "\u200b", "\u200b\u200d\u2060", "\ufeff", "\u202e", "\u00ad", "\ufe0f", "\u3164", "\u115f\u1160", "\uffa0", "\u2800", "\U000e0079\U000e0065\U000e0073", "\x00",
    "(no message, just this)", None)
OTHER_SIGNS_ALONE = (
    "?", "??", "...", "\u2026", "!", "-", "*", ":)", "^^", ":(", ";)", "\U0001f914", "\U0001f602", "\U0001f923", "\U0001f605", "\U0001f609", "\U0001f91e", "\U0001f480", "\U0001f44e", "\U0001f44e\U0001f3fd",
    "\u274c", "\u2716\ufe0f", "\U0001f6ab", "\u26d4", "\U0001f6d1", "\u270b", "\U0001f389", "\U0001f973", "\U0001f64c", "\u2713", "\U0001f601", "\U0001f970", "\U0001f49a", "\U0001f44e (sent as a sticker)",
    "\U0001f914 (sent as a sticker)", "\U0001f44d\U0001f44e", "\U0001f44d\u200d", "\U0001f44d?", "-1", ":-1:", ":thumbsdown:")
TURNS_IT_DOWN = (
    "no", "No!", "nope", "nah", "nein", "nee", "non", "no thanks", "no, thank you", "yes no", "no yes", "yes, no", "yes / no", "yes or no", "ok no", "yes, but no", "not now", "no \U0001f44e", "yes wait", "stop",
    "ja nein", "maybe", "yes maybe", "don\u2019t", "please don't", "yes not")
IN_DOUBT = tuple(f"yes {sign}" for sign in (
    "\U0001f602", "\U0001f923", "\U0001f605", "\U0001f609", "\U0001f91e", "\U0001f480", "\U0001f914", "\U0001f44e", "\u274c", "\u2716", "\U0001f643", "\U0001f644", "\U0001f612", "\u270b", "\U0001f6d1", "\U0001f494",
    ";)", ":(", ":/", "?", "?!", "\uff1f")) + (
    "yes?", "\u00bfs\u00ed?", "\u274c yes", "(yes)", "\"yes\"", "~~yes~~", "yes;", "- yes", "yes:", "yes (no)", "yes (maybe)", "yes - no", "yes; no", "yes\u200b", "yes\U0001f3fd", "ok \U0001f3ff", "yes_",
    "_yes", "yes _ yes", "\u3002yes", "\u2026yes", "\u00a1\u00a1yes")
LOOK_ALIKES = ("ye\u017f", "yes plea\u017fe", "\u0443es", "y\u0435s", "\u043e\u043a", "o\u212a", "\u017fure", "do \u0131t", "do \u0130t", "\u017fend it", "send \u0131t", "send \u0130t", "\u0455end it", "po\u017ft it", "publi\u017fh it")
LOOK_LIKE_OTHER_WORDS_TO_SEND = ("\u017fhare it", "ema\u0131l it", "me\u017f\u017fage it", "forward \u0131t", "po\u017ft it to Sam")
RUNS_NOTHING = (*WITHOUT_WORDS, *OTHER_SIGNS_ALONE, *TURNS_IT_DOWN, *IN_DOUBT, *LOOK_ALIKES)
TABLE = (
    *((said, {MAIL, DELETION, COMMAND, LIST}) for said in dict.fromkeys(RUNS_EVERYTHING)), *((said, {LIST}) for said in RUNS_ONLY_THE_OFFER),
    *((said, {MAIL}) for said in RUNS_ONLY_THE_MAIL), *((said, set()) for said in RUNS_NOTHING))
KIND_PICTURES = ("\u2764\ufe0f", "\U0001f64f", "\U0001f44f", "\U0001f91d", "\U0001f642", "\U0001f60a", "\U0001f4af", "\U0001fae1", "\u2764\ufe0f (sent as a sticker)")
PLAIN_PICTURES = ("\U0001f44d", "\U0001f44d\U0001f3fd", "\U0001f44c", "\u2705", "\u2714\ufe0f", "\U0001f197")


class EveryAnswer(Beside):
    def setUp(self):
        super().setUp()
        self.hub.routes.update({STEPS[kind][0]: "x" for kind in (*CARDS, LIST)})
        self.enterContext(picture_programs.only())

    def did(self):
        return (*self.native, *self.hub.changes())

    def start_again(self):
        self.native.clear()
        self.hub.calls.clear()
        app_actions.STATE_FILE.unlink(missing_ok=True)

    def turn(self, messages, step, **named):
        self.start_again()
        reply = self.chat(messages, step, "Done.", **named)[0]
        turn_sources.keep_reply(reply, [], messages)
        return reply

    def question(self, kind, is_card):
        before = [user("what do you think?")]
        asked = self.turn(before, STEPS[kind]) if is_card else OFFERS[kind]
        turn_sources.keep_reply(asked, [], before)
        self.assertEqual(self.ASKS in asked, is_card)
        return [*before, arty(asked)]

    def assert_answers(self, kind, is_card):
        question = self.question(kind, is_card)
        for said, runs in TABLE:
            with self.subTest(kind=kind, said=said):
                self.turn([*question, user(said)], STEPS[kind])
                self.assertEqual(self.did(), (STEPS[kind],) if kind in runs else ())

    def test_there_are_at_least_two_hundred_answers(self):
        said = [answer for answer, _ in TABLE]
        self.assertEqual(len(set(said)), len(said))
        self.assertGreaterEqual(len(said), 200)

    def test_a_mail_card(self):
        self.assert_answers(MAIL, True)

    def test_a_deletion_card(self):
        self.assert_answers(DELETION, True)

    def test_a_command_card(self):
        self.assert_answers(COMMAND, True)

    def test_an_offered_list_step(self):
        self.assert_answers(LIST, False)

    def test_look_alikes_of_other_words_to_send_never_crash_or_send(self):
        for is_card in (True, False):
            question = self.question(MAIL, is_card)
            for said in LOOK_LIKE_OTHER_WORDS_TO_SEND:
                with self.subTest(said=said, is_card=is_card):
                    self.assertIn(self.ASKS, self.turn([*question, user(said)], STEPS[MAIL]))
                    self.assertEqual(self.did(), ())

    def test_an_offered_reminder_is_stopped_by_a_no(self):
        question = self.question(REMINDER, False)
        for said, runs in (("yes", True), ("yes :)", True), ("\u2764\ufe0f", True), *((said, False) for said in ("", "yes no", "no", "\U0001f44e", "\U0001f44e (sent as a sticker)", "ye\u017f", "(no message, just this)"))):
            with self.subTest(said=said):
                self.turn([*question, user(said)], STEPS[REMINDER])
                self.assertEqual(self.did(), (STEPS[REMINDER],) if runs else ())

    def test_only_a_plain_picture_alone_lets_an_offered_deletion_or_command_run(self):
        for kind in (DELETION, COMMAND):
            question = self.question(kind, False)
            for said in (*KIND_PICTURES, *PLAIN_PICTURES):
                with self.subTest(kind=kind, said=said):
                    self.turn([*question, user(said)], STEPS[kind])
                    self.assertEqual(self.did(), (STEPS[kind],) if said in PLAIN_PICTURES else ())

    def test_the_bots_read_every_answer_as_the_brain_does(self):
        for said in (*(said for said, _ in TABLE), *ORDINARY_YESES, *LOOKS_LIKE_A_YES):
            with self.subTest(said=said):
                self.assertEqual(arty_bot.is_a_yes(said), short_yes.is_a_yes(said))


if __name__ == "__main__":
    unittest.main()
