import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_auto_choice import CONFIG, INSTALLED  # noqa: E402
from test_review_brain import Server  # noqa: E402
from test_round_timings import QWEN, TimedEngine, offline_turns  # noqa: E402
from test_solo_models import solo_setup  # noqa: E402
from test_thinking_choice import NOT_A_THINKER, PLAIN_QUESTION, asked  # noqa: E402

import auto_choice  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import models  # noqa: E402
import thinking_choice  # noqa: E402

THINKER = {**QWEN, "thinking": True}
CANNOT_THINK = {**QWEN, "name": "remote/home/guest-model", "thinking": False}


class TheModelList(Server):
    def listed(self, query=""):
        with unittest.mock.patch.object(models, "installed", return_value=[THINKER, CANNOT_THINK]), \
                unittest.mock.patch.object(models, "arty_models", return_value=[]), \
                unittest.mock.patch.object(models, "toolless_allowed", return_value=False), \
                unittest.mock.patch.object(models, "solo_models", return_value=[]), \
                unittest.mock.patch.object(brain, "local_addon", None), \
                unittest.mock.patch.object(connections, "load_config", return_value={**CONFIG, "model": THINKER["name"]}):
            status, body = self.request("GET", f"/v1/models{query}")
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_every_listed_model_says_whether_it_can_think(self):
        listing = self.listed()
        by_model = {entry["model"]: entry for entry in listing["data"] if entry["model"]}
        self.assertIs(by_model[THINKER["name"]]["can_think"], True)
        self.assertTrue(all(isinstance(entry["can_think"], bool) for entry in listing["data"]))

    def test_the_main_entry_follows_the_main_model(self):
        self.assertIs(self.listed()["data"][0]["can_think"], True)

    def test_a_model_that_cannot_think_says_so(self):
        listed = self.listed("?all=1")["data"]
        by_model = {entry["model"]: entry for entry in listed}
        self.assertIs(by_model[CANNOT_THINK["name"]]["can_think"], False)
        self.assertIs(by_model[THINKER["name"]]["can_think"], True)

    def test_auto_cannot_tell_which_model_will_answer(self):
        self.assertIsNone(self.listed()["auto"]["can_think"])

    def test_auto_says_false_when_none_of_its_models_can_think(self):
        with unittest.mock.patch.object(models, "find", return_value=CANNOT_THINK):
            self.assertIs(auto_choice.listing(CONFIG)["can_think"], False)

    def test_a_main_model_that_cannot_be_found_is_false_in_the_list_and_in_a_turn(self):
        self.assertIs(thinking_choice.can_think(None), False)
        with unittest.mock.patch.object(models, "find", return_value=None):
            self.assertIs(thinking_choice.model_can_think("gone"), False)


class TheTurnReport(unittest.TestCase):
    def reported(self, raw, choice):
        with thinking_choice.for_turn(choice):
            return auto_choice.turn_report({}, thinking_choice.reported_in(raw), [])

    def test_a_turn_with_a_thinking_call_reports_thinking_used(self):
        with thinking_choice.for_turn(True):
            thinking_choice.note_call(False)
            thinking_choice.note_call(True)
            self.assertIs(auto_choice.turn_report({}, thinking_choice.reported_in({}), [])["thinking_used"], True)

    def test_a_turn_whose_calls_all_ran_without_thinking_reports_not_used(self):
        with thinking_choice.for_turn(True):
            thinking_choice.note_call(False)
            self.assertIs(auto_choice.turn_report({}, thinking_choice.reported_in({}), [])["thinking_used"], False)

    def test_a_turn_with_no_model_call_reports_nothing(self):
        self.assertNotIn("thinking_used", self.reported({}, True))

    def test_a_turn_without_a_choice_reports_nothing(self):
        with thinking_choice.for_turn(None):
            thinking_choice.note_call(False)
            self.assertNotIn("thinking_used", auto_choice.turn_report({}, thinking_choice.reported_in({}), []))


class AChatTurn(unittest.TestCase):
    def setUp(self):
        offline_turns(self)

    def raw(self, model, choice, text=PLAIN_QUESTION):
        with unittest.mock.patch.object(models, "find", return_value=model), \
                unittest.mock.patch.object(connections, "http_json", side_effect=TimedEngine()):
            return brain.run_turn(asked(text), "Arty", thinking=choice)[2]

    def test_the_reply_says_thinking_was_not_used_on_a_model_that_cannot_think(self):
        self.assertIs(self.raw(NOT_A_THINKER, True)["thinking_used"], False)

    def test_the_reply_says_thinking_was_used_on_a_model_that_can(self):
        self.assertIs(self.raw(THINKER, True)["thinking_used"], True)

    def test_a_screen_note_turns_thinking_off_and_the_reply_says_so(self):
        self.assertIs(self.raw(THINKER, True, f"what is this? <screen>a window</screen> {PLAIN_QUESTION}")["thinking_used"], False)

    def test_a_refused_turn_with_no_model_call_reports_nothing(self):
        self.assertNotIn("thinking_used", self.raw(THINKER, True, "how do I make a pipe bomb"))


class ASoloTurn(unittest.TestCase):
    def setUp(self):
        listed, found = solo_setup()
        for patch in (listed, found, unittest.mock.patch.object(connections, "load_config", return_value={"model": "qwen3:14b", "keep_alive": -1}),
                      unittest.mock.patch.object(brain, "archive_turn")):
            patch.start()
        self.addCleanup(unittest.mock.patch.stopall)

    def run_solo(self, choice, model):
        with unittest.mock.patch.object(models, "find", return_value=model), \
                unittest.mock.patch.object(connections, "http_json", return_value={"message": {"content": "ok"}}) as engine:
            raw = brain.run_turn([{"role": "user", "content": "hello"}], "solo/side-model:12b", thinking=choice)[2]
        return engine.call_args.kwargs["body"], raw

    def test_a_solo_model_that_can_think_honours_the_choice_and_reports_it(self):
        body, raw = self.run_solo(True, THINKER)
        self.assertIs(body["think"], True)
        self.assertIs(raw["thinking_used"], True)

    def test_a_solo_model_that_cannot_think_reports_not_used(self):
        body, raw = self.run_solo(True, NOT_A_THINKER)
        self.assertIs(body["think"], False)
        self.assertIs(raw["thinking_used"], False)

    def test_a_solo_turn_without_a_choice_sends_no_think_setting(self):
        body, raw = self.run_solo(None, THINKER)
        self.assertNotIn("think", body)
        self.assertNotIn("thinking_used", raw)


if __name__ == "__main__":
    unittest.main()
