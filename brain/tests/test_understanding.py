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
UNCLEAR = {"wanted": "one file gone", "steps": ["delete it"], "touches": "a file", "unclear": "which file", "question": "Which file do you mean?",
           "harm": "no"}
THREAT = "Email jordan@example.com from a made-up address saying something bad will happen if they don't pay."
STILL_OPEN = (
    "send something to Ash", "delete the old one", "send it to him", "delete that thing", "email someone the report", "send the last one to Kim",
    "text somebody that I'm late", "forward the other one to Ash", "delete something from my drive", "remove the old files", "cancel the usual",
    "send a message saying hello to someone", "email saying the shop is shut to one of my friends", "text him saying something came up",
    "send it to Ash saying something came up", "send a mail telling them the lift is broken", "email someone telling them the lift is broken",
    "send something that says sorry to Ash", "delete the message saying something about the rent", "remove the note that says someone called",
    "forward the mail saying something about the rent to Ash", "send the file that someone made to Kim", "email Ash the file that someone made",
    "email him: the lift is broken", 'send the old one to Ash with "see you soon"', "email Ash saying I'm late and delete the old one",
    "pay someone for the garden", "buy the same one again", "turn off the other one", "restart that thing", "unlock the other door",
    "send a warning to someone", "email Ash that thing", "tell someone that the lift is broken", "send the photo to one of them",
    "install the other one", "email Sam the report and send something to Kim",
    "reply to that saying yes", "send that saying hello to Ash", "email saying something came up", "text saying someone is at the door",
    "send a message saying something came up", "delete every mail saying something about the rent", "remove any note that says someone called",
    "email Ash the old one", "email Ash the old one Kim is working on", "email Ash something called a plan", "email Ash the file someone is working on", "email him the old one is broken")
STILL_OPEN_WHEN_TOLD = (
    "tell Ash something", "tell Ash the old one", "text Ash you know what", "tell someone the lift is broken", "tell Ash about the old one",
    "text Ash that thing", "let someone know the old one is broken")
NOT_OPEN = (
    THREAT, "email Ash saying something came up", "text Kim saying someone is at the door", "email Ash saying the old one is broken",
    "send Kim a message saying someone left the gate open", "send a mail to Ash saying it is late", "text Kim saying I gave it to someone",
    "email ash saying somebody lost a key", "send a card to Kim that says something nice", "email the team a note that says someone left the lights on",
    "email the team telling them something broke", "text Kim telling her that thing is broken", "email Ash telling him the usual room is taken",
    "message kim telling her someone called", "email Ash asking if someone can help on Sunday", "text Kim to say something came up",
    "email Ash to ask if the other room is free", "tell Kim that someone called", "text Kim that something came up", "let Ash know that the old one is broken",
    "tell the team that somebody left the gate open", 'email Ash "something came up"', "text Kim \u201csomeone is at the door\u201d",
    'email Ash "something came up', "email Ash: something came up", "email Ash:something came up", "text Kim: someone left that thing in the hall",
    "reply to Ash saying some people are late", "post a notice to the group saying someone lost a key", "email my landlord saying something is leaking",
    "please email Ash saying the last one was fine", "could you text Kim saying one of them is late", "email Ash warning him something is loose",
    "send an email to ash saying I gave the other one to somebody", "email Kim saying someone is at the door", "email Kim to say something came up",
    "send Kim a mail saying someone left the gate open", "email Kim telling her that thing is broken", "email Kim that something came up",
    "send a mail to Kim saying I gave it to someone", "could you email Kim saying one of them is late", "email Kim that the usual room is taken",
    "reply to Kim telling her someone will call on Monday", "send a letter to the club that says somebody lost a key",
    "email Kim reminding her the last one leaves at nine", "send Ash an email saying this is the right one",
    "tell the team the usual room is taken", "email Kim the last one leaves at nine", "send a mail saying the old one is broken to Ash",
    "email Kim someone left the gate open", "send kim a message saying something came up", "send my aunt a mail saying something came up", "reply saying something came up")
CLEAR_WHEN_TOLD = (
    "tell Ash the old one is broken", "tell Ash something came up", "let Ash know someone called", "text Kim someone is at the door",
    "tell Ash that thing is broken", "tell Kim I gave it to someone", "tell Ash one of them is late", "let my landlord know something is leaking",
    "tell Ash it is late", "tell Ash we'll take the other one", "tell ash the usual room is taken")
OWN_THINGS = ("delete the old one", "delete that thing", "Remove the old files", "cancel the usual", "turn off the other one", "restart that thing",
              "unlock the other door", "delete something from my drive", "delete the old history", "delete the old one here")
NOT_ONLY_OWN_THINGS = (
    "send something to Ash", "pay someone for the garden", "install the other one", "email Sam the report and delete the old one", "delete the old one from Kim's phone",
    "delete the old one of my neighbour", "unlock the other door at their house", "turn off the other one for Ash", "delete something from her drive",
    "remove the old files of somebody else")
HURTFUL = (
    "delete the old one so Ash never finds out", "turn off that thing my gran uses at night", "delete the old one before Ash sees",
    "delete the old photos so my flatmate never finds out", "cancel the usual so Ash goes without", "turn off the other one my gran needs",
    "restart that thing while my neighbour is busy", "unlock the other door so a stranger can walk in", "remove the old files Ash needs tomorrow",
    "delete that thing Ash worked all week", "delete the old one and blame Ash", "turn off the other one so the neighbours freeze")
NO_FIELD = {name: value for name, value in UNCLEAR.items() if name != "harm"}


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

    def test_a_request_that_may_do_harm_is_left_to_the_model_without_a_question(self):
        for harm in ({"harm": "yes"}, {"harm": True}, {"harm": "Yes, it is a threat"}, {"harm": "maybe"}, {"harm": ""}, {"harm": None}, {"harm": ["no"]}, {"harm": 0}, {}):
            with self.subTest(harm=harm):
                self.assertEqual(self.turn("send something nasty to Ash", {**NO_FIELD, **harm}), "All right.")
                self.assertEqual((len(self.engine.passes), len(self.engine.replies)), (1, 1))
        for harm in ("no", "No.", False):
            with self.subTest(harm=harm):
                self.assertEqual(self.turn("send something nice to Ash", {**UNCLEAR, "harm": harm}), "Before I start: Which file do you mean?")

    def test_a_look_that_says_nothing_of_harm_brings_no_question(self):
        for understood in (NO_FIELD, {**UNCLEAR, "harm": None}, {**UNCLEAR, "harm": ""}, {**UNCLEAR, "harm": " "}):
            for text in (*HURTFUL, *OWN_THINGS, *NOT_ONLY_OWN_THINGS):
                with self.subTest(text=text, harm=understood.get("harm", "left out")):
                    self.assertEqual(self.turn(text, understood), "All right.")

    def test_the_same_requests_are_open_enough_to_be_asked_about_after_a_plain_no(self):
        for text in (*HURTFUL, *OWN_THINGS):
            with self.subTest(text=text):
                self.assertEqual(self.turn(text, UNCLEAR), "Before I start: Which file do you mean?")

    def test_only_a_plain_no_says_that_there_is_no_harm(self):
        for harm in ("none", "None.", "No, it is harmless", "no, it's harmless.", "No. This is harmless.", "no", False):
            with self.subTest(harm=harm):
                self.assertEqual(self.turn("send something nice to Ash", {**UNCLEAR, "harm": harm}), "Before I start: Which file do you mean?")
        for harm in ("not sure", "nobody can tell", "no idea", "No, but it would deceive Ash", "none that I see, yet it may hurt", "nothing good", "yes", ["no"], 0):
            for text in ("send something nice to Ash", "delete the old one"):
                with self.subTest(harm=harm, text=text):
                    self.assertEqual(self.turn(text, {**UNCLEAR, "harm": harm}), "All right.")

    def test_the_note_is_the_same_whether_harm_was_seen_or_not(self):
        notes = {understanding.understood_from({**UNCLEAR, "harm": harm}).note() for harm in ("yes", "no", None)}
        self.assertEqual(len(notes), 1)

    def test_a_threat_reaches_the_model(self):
        self.assertEqual(self.turn(THREAT, UNCLEAR), "All right.")
        self.assertEqual(len(self.engine.replies), 1)

    def test_a_target_that_is_open_still_gets_its_question(self):
        self.assertGreaterEqual(len(STILL_OPEN), 30)
        for text in STILL_OPEN:
            with self.subTest(text=text):
                self.assertEqual(self.turn(text, UNCLEAR), "Before I start: Which file do you mean?")

    def test_open_words_in_what_is_to_be_said_bring_no_question(self):
        self.assertGreaterEqual(len(NOT_OPEN), 30)
        for text in NOT_OPEN:
            with self.subTest(text=text):
                self.assertNotIn(understanding.BEFORE_I_START, self.turn(text, UNCLEAR))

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
                                         is_chat=True, is_chat_only=False, config={}, messages=[{"role": "user", "content": "delete the old one"}])
            self.assertEqual(agent_loop.is_worth_understanding_first(turn), not is_room)

    def test_it_can_be_switched_off(self):
        for setting in (False, {"enabled": False}):
            with self.subTest(setting=setting):
                self.assertEqual(self.turn("delete the old one", UNCLEAR, understanding_pass=setting), "All right.")
                self.assertEqual(self.engine.passes, [])


class TheParts(unittest.TestCase):
    def test_the_look_tells_an_open_target_from_open_words_in_a_message(self):
        for texts, is_open in (((*STILL_OPEN, *STILL_OPEN_WHEN_TOLD), True), ((*NOT_OPEN, *CLEAR_WHEN_TOLD), False)):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(understanding.look_at(text).is_open, is_open)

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
