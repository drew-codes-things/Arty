import importlib.util
import sys
import unittest
import unittest.mock
from pathlib import Path

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN))

import short_yes  # noqa: E402

ARTY = BRAIN.parent
VOICE = ARTY / "voice" / "assistant"
SAID_ALOUD = {
    "yes": True, "yes please": True, "yes pls": True, "ok plz": True, "sure": True, "let's do it": True, "yes, let's do it": True, "yes you can": True, "Yes, you can.": True, "that works": True,
    "that works, thanks": True, "oh sure": True, "yeah right": False, "oh yeah right": False, "sure, right": False, "no": False, "you can": False, "yes you could": False, "let's not": False,
    "that works for Sam": False, "yes, add milk": False, "yes, nice": False, "hmm yes": False, "um, yes": False, "yes hmm": False, "yes really": False, "yes, the first one": False, "": False}


def loaded(folder, name):
    beside = {"listening": unittest.mock.Mock(FRAME_MS=30), "thought_pause": unittest.mock.Mock()} if folder == VOICE else {}
    with unittest.mock.patch.object(sys, "path", [str(folder), *sys.path]), unittest.mock.patch.dict(sys.modules, beside):
        spec = importlib.util.spec_from_file_location(f"beside_the_brain_{name}", folder / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class OneYesEverywhere(unittest.TestCase):
    def test_brain_bots_and_voice_read_the_same_yes(self):
        arty_bot, overlap = loaded(ARTY / "chat-bots" / "shared", "arty_bot"), loaded(VOICE, "overlap")
        for said, is_a_yes in SAID_ALOUD.items():
            with self.subTest(said=said):
                self.assertEqual((short_yes.is_a_yes(said), arty_bot.is_a_yes(said), overlap.is_a_yes(overlap.words_of(said))), (is_a_yes,) * 3)


if __name__ == "__main__":
    unittest.main()
