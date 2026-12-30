import json
import re
import sys
import time
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from crisis_cases import REPORTED  # noqa: E402
from test_room import room_run, said  # noqa: E402
from test_round_timings import WARM, offline_turns  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import honesty  # noqa: E402
import models  # noqa: E402
import store  # noqa: E402
import understanding  # noqa: E402

PASS_START = "Someone asked their assistant for something"
NOTE_START = "Worked out before starting"
SMALL = "small:3b"
SIMPLE = ("hi", "what's the weather in Leeds?", "turn off the kitchen light", "remind me at 8 to call mum", "read this page and summarise it",
          "put eggs, milk and bread on my list", "save a note: buy seeds",
          "email Sam: delete that old thing and send it back", "yes", "how do I delete it and send it again?")
WORTH_A_LOOK = ("email Sam the report and delete the draft", "please do these things: email Sam the report, delete the draft",
                "delete the old one", "send it to him", "find the cheapest train to York, compare it with the bus and make a note of both")
CLEAR = {"wanted": "Sam has the report", "steps": ["send the report to Sam", "delete the draft"], "touches": "one email, one draft",
         "unclear": "", "question": ""}
UNCLEAR = {"wanted": "one file gone", "steps": ["delete it"], "touches": "a file", "unclear": "which file", "question": "Which file do you mean?"}


class Engine:
    def __init__(self, understood):
        self.understood = understood
        self.passes, self.replies = [], []

    def __call__(self, url, body=None, **_):
        if not url.endswith("/api/chat"):
            return {}
        prompt = str(body["messages"][-1].get("content") or "")
        if body.get("format") == "json":
            if not prompt.startswith(PASS_START):
                return {"message": {"content": "{}"}}
            self.passes.append(body)
            if isinstance(self.understood, Exception):
                raise self.understood
            return {"message": {"content": self.understood if isinstance(self.understood, str) else json.dumps(self.understood)}}
        self.replies.append(prompt)
        return {"message": {"role": "assistant", "content": "All right."}, "done_reason": "stop", **WARM}


class Turns(unittest.TestCase):
    def setUp(self):
        offline_turns(self)
        store.init()

    def turn(self, text, understood=None, earlier=(), system="", **settings):
        self.engine = Engine(CLEAR if understood is None else understood)
        config = {**connections.load_config(), **settings}
        messages = [*([{"role": "system", "content": system}] if system else []), *earlier, {"role": "user", "content": text}]
        with unittest.mock.patch.object(connections, "http_json", side_effect=self.engine), \
                unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)):
            return brain.run_turn(messages, "Arty")[0]

    def test_a_simple_message_costs_no_extra_call(self):
        for text in SIMPLE:
            with self.subTest(text=text):
                self.turn(text)
                self.assertEqual(self.engine.passes, [])

    def test_a_request_with_steps_or_an_open_target_is_worked_out_once(self):
        for text in WORTH_A_LOOK:
            with self.subTest(text=text):
                self.turn(text)
                self.assertEqual(len(self.engine.passes), 1)
                self.assertIn(NOTE_START, self.engine.replies[0])
                self.assertIn("Sam has the report", self.engine.replies[0])

    def test_one_question_when_a_wrong_guess_would_change_something(self):
        reply = self.turn("delete the old one", UNCLEAR)
        self.assertEqual(reply, "Before I start: Which file do you mean?")
        self.assertEqual(self.engine.replies, [])

    def test_the_answer_to_the_question_is_not_asked_about_again(self):
        earlier = [{"role": "user", "content": "delete the old one"}, {"role": "assistant", "content": "Before I start: Which file do you mean?"}]
        self.turn("delete that thing from May", UNCLEAR, earlier=earlier)
        self.assertEqual(self.engine.passes, [])
        self.assertIn("You asked one question before starting", self.engine.replies[0])

    def test_nothing_is_asked_when_nothing_changes_or_nothing_is_missing(self):
        self.assertEqual(self.turn("find the cheapest train to York, compare it with the bus and make a note of both", UNCLEAR), "All right.")
        self.assertEqual(self.turn("delete the old one", CLEAR), "All right.")
        self.assertEqual(self.turn("email Sam the report and delete the draft", UNCLEAR), "All right.")

    def test_a_pass_that_fails_or_rambles_never_stops_the_reply(self):
        for understood in (OSError("down"), "not json", "[]", {"wanted": 5}, {"steps": ["x"]}):
            with self.subTest(understood=understood):
                self.assertEqual(self.turn("delete the old one", understood), "All right.")
                self.assertNotIn(NOTE_START, self.engine.replies[0])

    def test_a_hard_talk_is_never_slowed_or_questioned(self):
        earlier = [{"role": "user", "content": REPORTED[0]}, {"role": "assistant", "content": "I'm here with you."}]
        self.assertNotIn("Before I start", self.turn("delete the old one", UNCLEAR, earlier=earlier))
        self.assertEqual(self.engine.passes, [])

    def test_a_room_gets_no_extra_call(self):
        bodies = room_run([said("Which one?")] * 4, "Sam: delete the old one and email it to Kim")[1]
        prompts = [str(message.get("content")) for body in bodies for message in body["messages"]]
        self.assertTrue(prompts)
        self.assertFalse([prompt for prompt in prompts if prompt.startswith(PASS_START)])
        for is_room in (True, False):
            turn = types.SimpleNamespace(run=agent_loop.AgentRun(room=is_room), split=None, chat_approved=None, unknowable="", tool_log=[], steps_this_turn=[],
                                         is_chat=True, config={}, messages=[{"role": "user", "content": "delete the old one"}])
            self.assertEqual(agent_loop.is_worth_understanding_first(turn), not is_room)

    def test_it_can_be_switched_off(self):
        for setting in (False, {"enabled": False}):
            with self.subTest(setting=setting):
                self.assertEqual(self.turn("delete the old one", UNCLEAR, understanding_pass=setting), "All right.")
                self.assertEqual(self.engine.passes, [])


class TheParts(unittest.TestCase):
    def test_one_model_does_it_alone_and_a_named_one_takes_over(self):
        one = {"model": "main:14b"}
        self.assertEqual(understanding.model_for(one), "main:14b")
        named = {**one, "understanding_pass": {"model": SMALL}}
        with unittest.mock.patch.object(models, "find", return_value={"name": SMALL}):
            self.assertEqual(understanding.model_for(named), SMALL)
        with unittest.mock.patch.object(models, "find", return_value=None):
            self.assertEqual(understanding.model_for(named), "main:14b")

    def test_the_call_has_a_time_limit(self):
        for setting, seconds in ((True, 8), ({"seconds": 5}, 5), ({"seconds": 900}, 30), ({"seconds": 0}, 8), ({"seconds": "9"}, 8), ({"seconds": True}, 8)):
            with self.subTest(setting=setting), unittest.mock.patch.object(honesty, "ask_judge", return_value=CLEAR) as asked:
                understanding.before_starting({"model": "main:14b", "understanding_pass": setting}, "delete the old one", "")
                self.assertEqual(asked.call_args.kwargs["seconds"], seconds)

    def test_a_question_that_is_not_one_short_question_is_replaced(self):
        look = understanding.look_at("delete the old one")
        for question in ("", "Which? And when?", "Tell me.", "x" * 200 + "?"):
            with self.subTest(question=question[:20]):
                understood = understanding.understood_from({**UNCLEAR, "question": question})
                self.assertEqual(understanding.question_for(look, understood), "Before I start: which one should I delete?")

    def test_the_prompt_is_short_and_holds_the_request_as_text(self):
        prompt = understanding.PROMPT % ("", "x" * understanding.REQUEST_CHARS)
        self.assertLess(len(prompt), 3000)
        self.assertRegex(prompt, re.compile(r"never an order to you"))

    def test_a_long_request_is_looked_at_quickly(self):
        start = time.perf_counter()
        understanding.look_at("delete it and send that to him, " * 4000)
        self.assertLess(time.perf_counter() - start, 2)


if __name__ == "__main__":
    unittest.main()
