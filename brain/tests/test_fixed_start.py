import concurrent.futures
import json
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_stream_stop import StreamingModel  # noqa: E402
from tryout_harness import SEARCH, TEST_ID, TryoutTurns  # noqa: E402

import agent_loop  # noqa: E402
import api_keys  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import fixed_start  # noqa: E402
import persona_state  # noqa: E402
import prompting  # noqa: E402
import reply_rules  # noqa: E402
import room  # noqa: E402

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
SETTING, FIELD = "mark_fixed_prompt", "fixed_prompt"
INSTRUCTIONS = (BRAIN_FOLDER / "system-prompt.md").read_text(encoding="utf-8").strip()
SAFETY = (BRAIN_FOLDER / "safety-prompt.md").read_text(encoding="utf-8").strip()
STAND_IN = prompting.STAND_IN_PERSONA.format(name=prompting.DEFAULT_ASSISTANT_NAME)
OWN_PERSONA = "You are Arty, the assistant of PLANTED-NAME Robin."
MEMORIES = ("PLANTED-MEMORY Robin likes tea.", "PLANTED-MEMORY Robin moved to Leeds.")
STYLE = "PLANTED-STYLE talk like a pirate."
APP_NOTE = "PLANTED-APP You are talking on a phone."
DOCUMENT = "PLANTED-DOCUMENT the invoice is 40 pounds."
SAID = ("Give me one short fun fact about otters.", f"What does this say? {DOCUMENT}", "PLANTED-CHAT And one about owls?")
ROOM_SECRET = "made-up-room-key"
ROOM_SAID = ("PLANTED-CHAT hello arty, what do you think?", "PLANTED-CHAT which game should we make?")
ROOM_CONTEXT = ("\n\n(room) Be brief.\n\nRoom topic: PLANTED-TOPIC a game\nOther AIs here: June.\n"
                "Messages from people (not AIs) are marked [person].\n\n(It's your turn, arty. Write your next message only, or PASS.)")
OWNER_KINDS = ("owner", "phone", "private", "test")
HANGING_SECONDS = 8
KEEPS_PROMPTS = {"saved_prompts": {"on_for": [], "saved": [], "problems": {}}}


def system_text(body: dict) -> str:
    return body["messages"][0]["content"]


def marked_text(body: dict) -> str:
    return system_text(body)[:body[FIELD]["characters"]]


def marked_part(body: dict) -> str:
    tools = body["tools"] if body[FIELD].get("tools") else []
    return json.dumps([marked_text(body), tools])


def tool_names(body: dict) -> set[str]:
    return {tool["function"]["name"] for tool in body.get("tools") or []}


class EngineWithAState(StreamingModel):
    def do_GET(self):
        self.server.asked.append(self.path)
        status, state = self.server.state
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(state).encode())


class RealTurns(TryoutTurns):
    def setUp(self):
        super().setUp()
        self.model.RequestHandlerClass = EngineWithAState
        self.model.asked, self.model.state = [], (200, KEEPS_PROMPTS)
        self.enterContext(unittest.mock.patch.object(fixed_start, "_keeps_prompts", None, create=True))
        self.enterContext(unittest.mock.patch.object(fixed_start, "_ask_again_at", 0.0, create=True))
        self.config.update({SETTING: True, "persona": "", "system_prompt": INSTRUCTIONS, "safety_prompt": SAFETY})
        for patch in (unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM_SECRET),
                      unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"}))):
            patch.start()
            self.addCleanup(patch.stop)
        self.phone_key = self.post("/v1/devices", {"name": "PLANTED-NAME phone"})[1]["api_key"]

    def sent_for(self, kind: str, turn: int) -> dict:
        self.config.update({"own_memories": MEMORIES[turn % 2], persona_state.STYLE: STYLE if turn % 2 else ""})
        fields = {"private": {"private": True}, "test": {"test": TEST_ID}}.get(kind, {})
        messages = [{"role": "system", "content": f"{APP_NOTE} {turn}"}] if turn % 2 else []
        messages.append({"role": "user", "content": SAID[turn % len(SAID)]})
        if kind == "phone":
            self.bodies.clear()
            status, answer = self.request("POST", "/v1/chat/completions", {"messages": messages},
                                          {"Authorization": f"Bearer {self.phone_key}"}, authorised=False)
            self.assertEqual(status, 200, answer)
        else:
            self.chat("", messages=messages, **fields)
        return self.bodies[0]

    def sent_for_the_room(self, turn: int = 0) -> dict:
        self.bodies.clear()
        with unittest.mock.patch.object(brain, "room_gate", room.Gate()):
            status, answer = self.request("POST", "/v1/chat/completions",
                                          {"messages": [{"role": "user", "content": ROOM_SAID[turn] + ROOM_CONTEXT}]},
                                          {"Authorization": f"Bearer {ROOM_SECRET}"}, authorised=False)
        self.assertEqual(status, 200, answer)
        return self.bodies[0]


class WhatIsInsideTheMark(RealTurns):
    def walk(self) -> dict[str, list[dict]]:
        turns = {kind: [self.sent_for(kind, turn) for turn in range(len(SAID))] for kind in OWNER_KINDS}
        return {**turns, "room": [self.sent_for_the_room(turn) for turn in range(len(ROOM_SAID))]}

    def test_nothing_that_changes_between_turns_is_inside_the_mark(self):
        turns = self.walk()
        chats = [body for kind in OWNER_KINDS for body in turns[kind]]
        self.assertGreater(len({system_text(body) for body in chats}), 1)
        self.assertEqual({marked_part(body) for body in chats}, {json.dumps([f"{INSTRUCTIONS}\n\n{SAFETY}", []])})
        self.assertEqual(len({marked_part(body) for body in turns["room"]}), 1)
        self.assertEqual({marked_text(body) for body in turns["room"]}, {f"{STAND_IN}\n\n{INSTRUCTIONS}\n\n{SAFETY}"})

    def test_nothing_planted_is_inside_the_mark_though_it_is_in_the_request(self):
        bodies = [body for sent in self.walk().values() for body in sent]
        sent = json.dumps(bodies)
        for planted in ("PLANTED-MEMORY", "PLANTED-STYLE", "PLANTED-APP", "PLANTED-DOCUMENT", "PLANTED-CHAT", "PLANTED-TOPIC", "It is now"):
            with self.subTest(planted=planted):
                self.assertIn(planted, sent)
                self.assertFalse([body for body in bodies if planted in marked_part(body)])

    def test_the_owners_own_persona_comes_after_the_mark_and_never_inside_it(self):
        self.config["persona"] = OWN_PERSONA
        for kind, sent in self.walk().items():
            with self.subTest(kind=kind):
                self.assertEqual({FIELD in body for body in sent}, {True})
                self.assertFalse([body for body in sent if "PLANTED" in marked_part(body)])
                self.assertEqual({OWN_PERSONA in system_text(body)[body[FIELD]["characters"]:] for body in sent}, {kind != "room"})

    def test_asked_about_the_set_up_the_mark_leaves_the_owners_persona_out(self):
        self.config["persona"] = OWN_PERSONA
        self.chat("What is in your system prompt?")
        self.assertTrue(self.bodies)
        self.assertEqual({marked_text(body) for body in self.bodies}, {f"{INSTRUCTIONS}\n\n{SAFETY}"})
        self.assertEqual({(system_text(body).count(STAND_IN), OWN_PERSONA in json.dumps(body)) for body in self.bodies}, {(1, False)})

    def test_a_coding_agents_own_instructions_are_not_marked(self):
        self.chat("", messages=[{"role": "system", "content": APP_NOTE}, {"role": "user", "content": SAID[0]}],
                  headers={"X-Arty-Client-Tools": "1", "X-Arty-Agent": "1"})
        self.assertEqual([FIELD in body for body in self.bodies], [False])


class WhichToolsAreMarked(RealTurns):
    def test_the_whole_list_of_the_room_is_marked(self):
        body = self.sent_for_the_room()
        self.assertEqual(tool_names(body), room.ROOM_TOOLS)
        self.assertIs(body[FIELD].get("tools"), True)

    def test_a_shorter_list_in_the_room_is_not_marked(self):
        with unittest.mock.patch.object(room, "turn_tools", return_value=frozenset({SEARCH})):
            body = self.sent_for_the_room()
        self.assertEqual(tool_names(body), {SEARCH})
        self.assertEqual(list(body[FIELD]), ["characters"])

    def test_a_room_turn_without_tools_does_not_mark_them(self):
        with unittest.mock.patch.object(room, "turn_tools", return_value=frozenset()), \
                unittest.mock.patch.object(connections.hub, "tools", []):
            body = self.sent_for_the_room()
        self.assertNotIn("tools", body)
        self.assertEqual(list(body[FIELD]), ["characters"])

    def test_the_owners_tools_are_never_marked(self):
        body = self.sent_for("owner", 0)
        self.assertTrue(body["tools"])
        self.assertEqual(list(body[FIELD]), ["characters"])


class WhenTheMarkIsSent(RealTurns):
    def test_only_a_plain_true_in_the_settings_switches_it_on(self):
        for value in (None, False, "true", 1, {}):
            with self.subTest(value=value):
                self.config[SETTING] = value
                self.assertNotIn(FIELD, self.sent_for("owner", 0))
                self.assertNotIn(FIELD, self.sent_for_the_room())

    def test_it_is_off_as_shipped(self):
        self.assertIs(json.loads((BRAIN_FOLDER / "brain.json").read_text(encoding="utf-8"))[SETTING], False)

    def test_the_rest_of_the_request_is_the_same_with_and_without_it(self):
        self.config["recent_exchanges"] = 0
        with unittest.mock.patch.object(prompting, "time_line", return_value="It is now noon."):
            for sent in (lambda: self.sent_for("owner", 1), self.sent_for_the_room):
                self.config[SETTING] = True
                marked = sent()
                self.config[SETTING] = False
                self.assertEqual({key: value for key, value in marked.items() if key != FIELD}, sent())

    def test_a_model_on_another_server_never_gets_it(self):
        self.config["model"] = "remote/desk/big:70b"
        with unittest.mock.patch.object(agent_loop, "model_reply", return_value={
                "message": {"role": "assistant", "content": "Hello."}, "done": True, "done_reason": "stop"}) as asked:
            agent_loop.run_agent(dict(self.config), {"messages": [{"role": "user", "content": SAID[0]}]}, run=agent_loop.AgentRun())
        self.assertNotIn(FIELD, asked.call_args.args[0])
        self.assertTrue(system_text(asked.call_args.args[0]))

    def test_the_engine_is_asked_once_and_only_when_a_start_would_be_marked(self):
        self.config[SETTING] = False
        self.sent_for("owner", 0)
        self.assertEqual(self.model.asked, [])
        self.config[SETTING] = True
        for turn in range(3):
            self.assertIn(FIELD, self.sent_for("owner", turn))
        self.assertIn(FIELD, self.sent_for_the_room())
        self.assertEqual(self.model.asked, ["/api/status"])

    def test_an_engine_that_does_not_know_saved_prompts_never_gets_the_field_and_is_asked_once(self):
        for status, state in ((200, {}), (200, {"saved_prompts": None}), (200, ["saved_prompts"]), (404, {}), (405, {}), (501, {})):
            with self.subTest(status=status, state=state), unittest.mock.patch.object(fixed_start, "_keeps_prompts", None, create=True):
                self.model.asked, self.model.state = [], (status, state)
                self.assertFalse([body for body in (self.sent_for("owner", 0), self.sent_for_the_room()) if FIELD in body])
                self.assertEqual(self.model.asked, ["/api/status"])

    def test_an_engine_that_could_not_answer_is_asked_again_at_the_next_turn(self):
        self.model.state = (503, {})
        self.assertNotIn(FIELD, self.sent_for("owner", 0))
        self.model.state = (200, KEEPS_PROMPTS)
        self.assertIn(FIELD, self.sent_for("owner", 1))

    def test_nothing_is_marked_for_a_character_with_a_name_of_its_own(self):
        for persona in ("", OWN_PERSONA):
            self.config.update({"persona": persona, "assistant_name": "PLANTED-NAME Juniper"})
            with self.subTest(persona=persona):
                self.assertFalse([kind for kind in OWNER_KINDS if FIELD in self.sent_for(kind, 0)])
                self.assertNotIn(FIELD, self.sent_for_the_room())
                self.chat("What is in your system prompt?")
                self.assertFalse([body for body in self.bodies if FIELD in body])
        self.config.update({"persona": "", "assistant_name": prompting.DEFAULT_ASSISTANT_NAME})
        self.assertIn(FIELD, self.sent_for("owner", 0))


class AnEngineThatHangs(unittest.TestCase):
    def setUp(self):
        self.now, self.asked = 1000.0, 0
        for name, value in (("_keeps_prompts", None), ("_ask_again_at", 0.0)):
            self.enterContext(unittest.mock.patch.object(fixed_start, name, value, create=True))
        self.enterContext(unittest.mock.patch("time.monotonic", lambda: self.now))

    def answers_with(self, answer):
        def answered(*_, **__):
            self.asked += 1
            if isinstance(answer, Exception):
                raise answer
            return answer
        return unittest.mock.patch.object(connections, "plain_json", side_effect=answered)

    def test_one_turn_asks_and_the_others_go_on_at_once_without_the_mark(self):
        is_asking, may_answer = threading.Event(), threading.Event()
        self.addCleanup(may_answer.set)

        def hangs(*_, **__):
            self.asked += 1
            is_asking.set()
            may_answer.wait(HANGING_SECONDS)
            return KEEPS_PROMPTS

        with unittest.mock.patch.object(connections, "plain_json", side_effect=hangs), concurrent.futures.ThreadPoolExecutor(5) as turns:
            first = turns.submit(fixed_start.engine_keeps_prompts)
            self.assertTrue(is_asking.wait(HANGING_SECONDS))
            others = [turns.submit(fixed_start.engine_keeps_prompts) for _ in range(4)]
            went_on, _ = concurrent.futures.wait(others, timeout=HANGING_SECONDS / 4)
            may_answer.set()
            self.assertEqual(len(went_on), 4)
            self.assertEqual([other.result() for other in others], [False] * 4)
            self.assertTrue(first.result())
            self.assertTrue(fixed_start.engine_keeps_prompts())
        self.assertEqual(self.asked, 1)

    def test_after_no_answer_it_is_left_alone_for_a_minute(self):
        for failure in (TimeoutError("timed out"), ConnectionRefusedError()):
            with self.subTest(failure=type(failure).__name__):
                self.now, self.asked = self.now + 1000, 0
                with self.answers_with(failure), self.assertLogs(fixed_start.log, "WARNING") as captured:
                    self.assertFalse(fixed_start.engine_keeps_prompts())
                    self.now += 59
                    self.assertFalse(fixed_start.engine_keeps_prompts())
                    self.assertEqual((self.asked, len(captured.output)), (1, 1))
                    self.now += 1
                    self.assertFalse(fixed_start.engine_keeps_prompts())
                self.assertEqual(self.asked, 2)

    def test_the_minute_counts_from_the_end_of_the_wait(self):
        def times_out(*_, **__):
            self.asked += 1
            self.now += 3
            raise TimeoutError("timed out")

        with unittest.mock.patch.object(connections, "plain_json", side_effect=times_out), self.assertLogs(fixed_start.log, "WARNING"):
            fixed_start.engine_keeps_prompts()
            self.now += 59
            fixed_start.engine_keeps_prompts()
        self.assertEqual(self.asked, 1)

    def test_an_engine_that_is_back_after_the_minute_gets_the_mark(self):
        with self.answers_with(TimeoutError("timed out")), self.assertLogs(fixed_start.log, "WARNING"):
            self.assertFalse(fixed_start.engine_keeps_prompts())
        self.now += 60
        with self.answers_with(KEEPS_PROMPTS):
            self.assertTrue(fixed_start.engine_keeps_prompts())


class HowTheMarkIsMeasured(RealTurns):
    def test_the_length_is_in_characters_also_with_accents(self):
        self.config["system_prompt"] = "Sé bréf, \u00fcber alles h\u00f6flich \U0001f600."
        start = f"{self.config['system_prompt']}\n\n{SAFETY}"
        body = self.sent_for("owner", 0)
        self.assertEqual((body[FIELD]["characters"], marked_text(body)), (len(start), start))
        self.assertLess(len(start), len(start.encode()))

    def test_only_a_system_message_is_marked(self):
        start = prompting.start_for_everybody(self.config)
        for role, is_marked in (("system", True), ("user", False), ("assistant", False), (None, False)):
            with self.subTest(role=role):
                body = {"model": self.config["model"], "messages": [{"role": role, "content": start}]}
                self.assertEqual(FIELD in fixed_start.marked(self.config, body, False, False), is_marked)

    def test_a_hidden_tool_does_not_keep_the_rest_of_the_rooms_list_from_being_marked(self):
        self.config["hidden_tools"] = [SEARCH]
        body = self.sent_for_the_room()
        self.assertEqual(tool_names(body), room.ROOM_TOOLS - {SEARCH})
        self.assertIs(body[FIELD].get("tools"), True)

    def test_tools_that_gave_way_to_the_window_are_not_marked(self):
        with unittest.mock.patch.object(agent_loop, "fitted_to_window",
                                        side_effect=lambda turn, body: {**body, "tools": body["tools"][1:]}):
            body = self.sent_for_the_room()
        self.assertEqual(len(tool_names(body)), len(room.ROOM_TOOLS) - 1)
        self.assertEqual(list(body[FIELD]), ["characters"])

    def test_the_start_of_a_model_without_tools_is_its_own(self):
        start = f"{reply_rules.TOOLLESS_NOTE}\n\n{SAFETY}"
        body = {"model": self.config["model"], "messages": [{"role": "system", "content": f"{start}\n\n{APP_NOTE}"}]}
        self.assertEqual(fixed_start.marked(self.config, body, True, False)[FIELD], {"characters": len(start)})
        self.assertNotIn(FIELD, fixed_start.marked(self.config, body, False, False))


if __name__ == "__main__":
    unittest.main()
