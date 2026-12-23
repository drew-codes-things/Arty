import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_review_brain  # noqa: E402, F401

import brain  # noqa: E402
import devices  # noqa: E402
import policy  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402

CHAT = "chat-of-two-devices"
REASON = "sending the email to sam@example.com"


def linked(name):
    key = devices.new_device_key()
    return key, store.add_device(name, "192.0.2.50", devices.key_hash(key))


class AYesInTheChatFromTwoDevices(unittest.TestCase):
    def setUp(self):
        store.init()
        share_links.init()
        for name, value in (("archive_turn", lambda *details: None), ("connections", unittest.mock.Mock())):
            patcher = unittest.mock.patch.object(brain, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.messages = [{"role": "user", "content": "email Sam the plan"},
                         {"role": "assistant", "content": policy.approval_question(REASON)}, {"role": "user", "content": "yes"}]
        (phone, self.phone_id), (tablet, _) = linked("Pixel 9"), linked("Tablet")
        self.callers = [brain.caller_identity(f"Bearer {key}", {"chat_id": CHAT}) for key in (phone, tablet)]
        brain.raise_chat_card(policy.approval_question(REASON), brain.conversation_key(self.messages, "", self.callers[0]), "turn-1")

    def test_only_the_first_yes_counts_and_the_second_is_told_which_device_gave_it(self):
        phone, tablet = self.callers
        self.assertIsNone(brain.closed_card_reply(self.messages, "", phone))
        self.assertIn("already answered (Allowed by a yes in the chat on Pixel 9)", brain.closed_card_reply(self.messages, "", tablet))

    def test_the_same_device_sending_its_yes_again_is_still_a_retry(self):
        self.assertIsNone(brain.closed_card_reply(self.messages, "", self.callers[0]))
        self.assertIsNone(brain.closed_card_reply(self.messages, "", self.callers[0]))

    def test_a_yes_from_a_removed_device_does_not_count(self):
        phone, tablet = self.callers
        brain.remove_device(self.phone_id)
        with self.assertRaises(brain.ApiError) as refused:
            brain.closed_card_reply(self.messages, "", phone)
        self.assertEqual(refused.exception.status, 401)
        self.assertIsNone(brain.closed_card_reply(self.messages, "", tablet))

    def test_the_same_yes_from_another_app_is_no_retry(self):
        phone, _ = self.callers
        self.assertIsNone(brain.closed_card_reply(self.messages, "desktop", phone))
        self.assertIn("already answered", brain.closed_card_reply(self.messages, "telegram", phone))


if __name__ == "__main__":
    unittest.main()
