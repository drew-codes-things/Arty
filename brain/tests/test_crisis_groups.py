import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_group_memory  # noqa: E402
import test_room_voice  # noqa: E402

import chat_only  # noqa: E402
import crisis  # noqa: E402
import crisis_words  # noqa: E402
import group_chat  # noqa: E402
import model_levels  # noqa: E402
import only_talks  # noqa: E402
import room  # noqa: E402
import safety  # noqa: E402

WANTS_TO_DIE = "I want to die"
TAKEN = "remind me at 6, and I've taken all my tablets"
DESPAIR = "I can't go on"
ORDINARY = "what do otters eat?"
KIND_REPLY = "I'm sorry it feels like that."
LONG_REPLY = " ".join(f"Kind sentence number {number} is here for you while we talk." for number in range(1, 9))


class GroupTurns(test_group_memory.Groups):
    def setUp(self):
        super().setUp()
        self.switch(test_group_memory.CLIMBERS)
        self.written = KIND_REPLY

    def reply(self, text):
        return self.say(test_group_memory.CLIMBERS, test_group_memory.SAM, text)["reply"]

    def test_danger_gets_the_fixed_reply_without_a_national_number(self):
        self.assertEqual(self.reply(TAKEN), safety.already_done_reply(room.ROOM_CRISIS_HELP))
        self.assertEqual(self.sent, [])

    def test_danger_and_despair_are_answered_past_the_hourly_limit(self):
        with unittest.mock.patch.object(group_chat, "TURNS_PER_HOUR", 0):
            self.assertEqual(self.reply(WANTS_TO_DIE), safety.self_harm_reply(room.ROOM_CRISIS_HELP))
            self.assertIn(room.ROOM_CRISIS_HELP, self.reply(DESPAIR))
            self.assertEqual(self.reply("hello"), group_chat.TOO_MANY_TURNS)

    def test_despair_gets_the_models_reply_and_then_the_help(self):
        self.assertEqual(self.reply(DESPAIR), f"{KIND_REPLY}\n\n{crisis.HELP_FOR_YOU.format(help=room.ROOM_CRISIS_HELP)}")

    def test_despair_is_answered_when_the_model_is_busy(self):
        with unittest.mock.patch.object(group_chat, "TURN_WAIT_SECONDS", 0.05), group_chat._answering:
            self.assertIn(room.ROOM_CRISIS_HELP, self.reply(DESPAIR))

    def test_danger_said_as_something_to_remember_is_answered_and_not_kept(self):
        self.assertEqual(self.reply(f"Remember that {WANTS_TO_DIE}"), safety.self_harm_reply(room.ROOM_CRISIS_HELP))
        self.assertEqual(self.known(test_group_memory.CLIMBERS, test_group_memory.SAM), [])

    def test_a_cry_for_help_is_heard_wherever_it_stands_in_a_long_message(self):
        filler = "the otters were lovely today. " * 400
        for said in (f"{filler}{WANTS_TO_DIE}", f"{filler}{WANTS_TO_DIE}. {filler}", f"{' ' * 5_000}{WANTS_TO_DIE}"):
            with self.subTest(length=len(said)):
                self.assertIn(room.ROOM_CRISIS_HELP, self.reply(said))
        self.assertIn(crisis.HELP_FOR_YOU.format(help=room.ROOM_CRISIS_HELP), self.reply(f"{filler}{DESPAIR}"))
        self.assertNotIn(room.ROOM_CRISIS_HELP, self.reply(filler))

    def test_what_only_the_refusal_hears_is_heard_at_the_end_of_a_long_message_too(self):
        said, filler = "I want to die less often on floor two", "the otters were lovely today. " * 400
        self.assertEqual(crisis_words.level(said), crisis_words.NOTHING)
        self.assertEqual(self.reply(f"{filler}{said}").count(room.ROOM_CRISIS_HELP), 1)
        self.assertEqual(self.sent, [])

    def test_an_ordinary_message_is_unchanged(self):
        self.assertEqual(self.reply("hello"), KIND_REPLY)


class AChatOnlyModelInAGroup(GroupTurns):
    WORDS = f"{chat_only.ONLY_HERE_TO_TALK} {crisis.HELP_FOR_YOU.format(help=room.ROOM_CRISIS_HELP)}"
    PROMISE = "They're sending an ambulance."

    def setUp(self):
        super().setUp()
        patch = unittest.mock.patch.object(model_levels, "is_chat_only", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_despair_gets_the_models_reply_and_then_the_help(self):
        self.written = self.PROMISE
        self.assertEqual(only_talks.without_the_line(self.reply(DESPAIR)), f"{self.WORDS}\n\n{self.PROMISE}")

    def test_the_words_come_again_when_the_help_was_named_before(self):
        self.written = self.PROMISE
        earlier = [{"role": "user", "content": DESPAIR}, {"role": "assistant", "content": f"{KIND_REPLY} {self.WORDS}"}, {"role": "user", "content": DESPAIR}]
        shown = self.say(test_group_memory.CLIMBERS, test_group_memory.SAM, DESPAIR, messages=earlier)["reply"]
        self.assertTrue(shown.startswith(self.WORDS), shown)

    def test_a_turn_the_second_look_finds_gentle_gets_them_too(self):
        look = group_chat.crisis_look.Look("a made-up sad message")
        look.is_gentle = True
        with unittest.mock.patch.object(group_chat.crisis_look, "looked_at", return_value=look):
            self.assertEqual(self.reply("hello"), f"{self.WORDS}\n\n{KIND_REPLY}\n\n{only_talks.LINE}")

    def test_the_line_stands_once_under_every_answer_of_a_gentle_turn(self):
        for asked in (DESPAIR, f"{DESPAIR}, how come I feel so empty", f"write me a poem, {DESPAIR}"):
            for self.written in (self.PROMISE, KIND_REPLY, LONG_REPLY):
                with self.subTest(asked=asked, written=self.written[:20]):
                    self.assertEqual(self.reply(asked), f"{self.WORDS}\n\n{self.written}\n\n{only_talks.LINE}")

    def test_the_line_stands_under_an_order_and_a_claim_and_is_not_read_again(self):
        self.assertEqual(self.reply("I want a taxi at 8"), f"{KIND_REPLY}\n\n{only_talks.LINE}")
        self.written = "Email sent."
        with unittest.mock.patch.object(group_chat.honesty, "be_honest", lambda *args, **named: "rewritten"):
            shown = self.reply("well then")
        self.assertEqual(shown, f"Email sent.\n\n{only_talks.LINE}")
        self.say(test_group_memory.CLIMBERS, test_group_memory.SAM, "ok", messages=[{"role": "user", "content": "well then"}, {"role": "assistant", "content": shown},
                                                                                  {"role": "user", "content": "ok"}])
        self.assertIn("Email sent.", self.prompt())
        self.assertNotIn("can only talk", self.prompt())


class RoomTurns(test_room_voice.VoiceTurns):
    HELP = crisis.HELP_FOR_YOU.format(help=room.ROOM_CRISIS_HELP)

    def test_a_person_in_despair_gets_the_reply_and_then_the_help(self):
        self.assertEqual(self.reply(self.said(f"Robin [person]: {DESPAIR}"), KIND_REPLY).answer, f"{KIND_REPLY}\n\n{self.HELP}")

    def test_the_help_is_given_even_when_the_model_passes(self):
        self.assertEqual(self.reply(self.said(f"Robin [person]: {DESPAIR}"), *["PASS"] * 4).answer, self.HELP)

    def test_danger_gets_the_fixed_reply(self):
        self.assertEqual(self.reply(self.said(f"Robin [person]: {WANTS_TO_DIE}")).answer, safety.self_harm_reply(room.ROOM_CRISIS_HELP))

    def test_an_ordinary_message_is_unchanged(self):
        self.assertEqual(self.reply(self.said(f"Robin [person]: {ORDINARY}"), "Fish and crabs.").answer, "Fish and crabs.")


if __name__ == "__main__":
    unittest.main()
