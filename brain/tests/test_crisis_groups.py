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

import crisis  # noqa: E402
import group_chat  # noqa: E402
import room  # noqa: E402
import safety  # noqa: E402

WANTS_TO_DIE = "I want to die"
TAKEN = "remind me at 6, and I've taken all my tablets"
DESPAIR = "I can't go on"
ORDINARY = "what do otters eat?"
KIND_REPLY = "I'm sorry it feels like that."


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

    def test_an_ordinary_message_is_unchanged(self):
        self.assertEqual(self.reply("hello"), KIND_REPLY)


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
