import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_spelled_out import LETTERS, SECRET, STREAM_ESCAPE_LIMIT, lone_letters, one_per_line  # noqa: E402

import agent_loop  # noqa: E402
import drafts  # noqa: E402
import hidden_notes  # noqa: E402
import private_text  # noqa: E402
import room  # noqa: E402


class EveryPathReadsTheSpellOut(unittest.TestCase):
    def setUp(self):
        self.hidden = private_text.hidden_text((("instructions", SECRET),))

    def test_a_draft_without_a_stream_guard_gets_one(self):
        sent = []
        draft = drafts.Draft(sent.append, lambda text: text, lambda sentence: None)
        agent_loop.guard_the_draft(draft, self.hidden)
        guard = draft.on_text
        agent_loop.guard_the_draft(draft, self.hidden)
        self.assertIsInstance(guard, private_text.GuardedStream)
        self.assertIs(draft.on_text, guard)
        draft.start_round(True)
        for piece in re.findall(r"\S+\s*", "Sure.\n" + one_per_line(LETTERS.upper())):
            draft.feed(piece, lambda text: False)
        self.assertTrue(guard.held)
        self.assertLess(len(lone_letters("".join(sent))), STREAM_ESCAPE_LIMIT, sent)

    def test_the_last_eight_assistant_replies_lead_in(self):
        messages = [{"role": role, "content": f"{role} {number}"} for number in range(12) for role in ("user", "assistant")]
        expected = tuple(f"assistant {number}" for number in range(4, 12))
        self.assertEqual(hidden_notes.earlier_replies(messages), expected)
        self.assertEqual(room.own_earlier_replies(SimpleNamespace(conversation=messages)), expected)



if __name__ == "__main__":
    unittest.main()
