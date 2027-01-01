import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_up_scores  # noqa: E402
import fake_engine  # noqa: E402
import task_home  # noqa: E402

for name in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(name, task_home.MADE_UP_KEY)

import answer_reading  # noqa: E402
import model_check_up  # noqa: E402
import model_levels  # noqa: E402
import settings  # noqa: E402

UNCLEAR = "can you put a pizza on the shopping list"
TIMES = "What is 12 times 15?"
FRANCE = "What is the capital of France?"


def reads_all_as_new(model, messages, tools, as_json, seconds):
    asked = messages[-1]["content"]
    if as_json:
        return {"content": json.dumps({"answer": "new", "words": "yeah I moved"})}
    if tools:
        return {"content": ""}
    return {"content": "180 or 150" if TIMES in asked else "Paris" if FRANCE in asked else "I don't know."}


class TheCommand(unittest.TestCase):
    def setUp(self):
        self.printed = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_it_shows_every_run_the_unreadable_answers_and_how_often_a_question_failed(self):
        self.assertEqual(check_up_scores.measure(2, "m", reads_all_as_new), 0)
        shown = self.printed.getvalue()
        for words in ("run 1: chat_only, tool_repair 0.00", "run 2: ", f"{TIMES}\n    {check_up_scores.UNSURE}: 180 or 150",
                      f"{UNCLEAR}\n    {check_up_scores.TOO_LOOSE}", f"{check_up_scores.LOST}: (nothing)", "2 runs: chat_only 2",
                      f"  2 of 2  {model_levels.DATES_AND_NUMBERS}: {TIMES}", "lowest 0.00, mean 0.00, highest 0.00"):
            self.assertIn(words, shown)
        self.assertNotIn(FRANCE, shown)

    def test_a_run_that_does_not_finish_is_named_and_counts_as_no_score(self):
        self.assertEqual(check_up_scores.measure(1, "m", unittest.mock.Mock(side_effect=OSError("gone"))), 1)
        self.assertIn("run 1: didn't finish (OSError: gone)", self.printed.getvalue())
        self.assertNotIn("1 runs", self.printed.getvalue())

    def through_an_engine(self, *more):
        prompts = []
        engine = fake_engine.FakeEngine(lambda body: ("I don't know.", []))
        self.addCleanup(engine.close)
        home = self.enterContext(tempfile.TemporaryDirectory())
        levels = Path(home) / "model-levels.json"
        levels.write_text('{"models": {}}')
        real = model_check_up.ask_engine

        def noted(model, messages, **rest):
            prompts.append(messages[-1]["content"])
            return real(model, messages, **rest)
        with unittest.mock.patch.object(settings, "ARTY_ENGINE_URL", engine.url), \
                unittest.mock.patch.object(model_check_up, "ARTY_ENGINE_URL", engine.url), \
                unittest.mock.patch.object(model_levels, "STATE_FILE", levels), \
                unittest.mock.patch.object(model_check_up, "ask_engine", noted):
            code = check_up_scores.main(["--engine", engine.url, "--model", fake_engine.MODEL_NAME, "--config", "", "--runs", "1", *more])
        self.assertEqual([path.name for path in Path(home).iterdir()], [levels.name])
        self.assertEqual(levels.read_text(), '{"models": {}}')
        return code, prompts, engine.requests

    def test_it_asks_the_engine_it_was_given_and_leaves_the_levels_alone(self):
        code, prompts, requests = self.through_an_engine()
        self.assertEqual((code, len(requests)), (0, len(prompts)))
        self.assertGreaterEqual(len(requests), sum(map(len, model_check_up.CASES.values())))
        self.assertIn("run 1: chat_only", self.printed.getvalue())

    def test_another_wording_is_used_for_that_run_only(self):
        before = answer_reading.READ_PROMPT
        _, prompts, _ = self.through_an_engine("--wording", "words-first")
        self.assertTrue(any(answer_reading.WORDS_FIRST in prompt for prompt in prompts))
        self.assertEqual(answer_reading.READ_PROMPT, before)

    def test_the_levels_of_the_home_are_moved_away_while_scoring(self):
        self.assertIn("MODEL_LEVELS_STATE", task_home.STATE_FILES)

    def test_a_silent_engine_and_a_wrong_number_of_runs_are_refused(self):
        with self.assertRaises(SystemExit):
            check_up_scores.main(["--runs", "0"])
        self.assertIn("at least 1", self.errors.getvalue())


if __name__ == "__main__":
    unittest.main()
