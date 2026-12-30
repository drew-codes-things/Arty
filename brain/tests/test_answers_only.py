import json
import sys
import threading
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

from test_agent_mode import AGENT_HEADERS, READ_FILE  # noqa: E402
from test_stream_stop import CLIENT_CALL, ScriptedEngine, streamed_chunks, streamed_content  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import api_keys  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import code_sandbox  # noqa: E402
import connections  # noqa: E402
import follow_ups  # noqa: E402
import held_actions  # noqa: E402
import hidden_notes  # noqa: E402
import later_queue  # noqa: E402
import memory_facts  # noqa: E402
import person_memory  # noqa: E402
import policy  # noqa: E402
import revision_plan  # noqa: E402
import room  # noqa: E402
import room_harness  # noqa: E402
import room_notes  # noqa: E402
import schedules  # noqa: E402
import steering  # noqa: E402
import run_requests  # noqa: E402
import turn_limits  # noqa: E402
import turn_records  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

REMARK = "What a quiet scene."
NONE = {"tool_choice": "none"}
SEARCH = "research__web_search"
RESTART = "homelab__restart_guest"
CLIENT_TOOLS_HEADER = {"X-Arty-Client-Tools": "1"}
ROOM_SECRET = "room-secret-for-answers-only"
JOB_WAIT_SECONDS = 10


FAKE_TOOL_ARGUMENTS = ("query", "url", "guest", "path", "content", "observations", "entities", "relations", "deletions")


def hub_tool(name):
    return {"type": "function", "function": {"name": name, "description": name,
                                             "parameters": {"type": "object", "properties": dict.fromkeys(FAKE_TOOL_ARGUMENTS, {"type": "string"})}}}


def calls(name, **arguments):
    return {"reply": "", "calls": [{"function": {"name": name, "arguments": arguments}}]}


ACTING_MESSAGES = (
    ("remember that my name is Robin", ()),
    ("search the web for the tallest lighthouse", (calls(SEARCH, query="tallest lighthouse"),)),
    ("remind me at 8 to call mum", ()),
    ("turn off the light", ()),
    ("restart the media server", (calls(RESTART),)),
)


class AnswersOnly(ScriptedEngine):
    def setUp(self):
        super().setUp()
        self.bodies, self.effects = [], []
        self.model.reply, self.model.piece_size = REMARK, 64
        real_reply = agent_loop.model_reply

        def recorded_reply(body, *rest, **named):
            self.bodies.append(body)
            return real_reply(body, *rest, **named)

        def effect(name, answer):
            return lambda *arguments, **named: self.effects.append((name, arguments)) or answer
        for patch in (
                unittest.mock.patch.object(agent_loop, "model_reply", side_effect=recorded_reply),
                unittest.mock.patch.object(connections.hub, "tools", [hub_tool(SEARCH), hub_tool(RESTART)]),
                unittest.mock.patch.object(connections.hub, "routes", {SEARCH: "research", RESTART: "homelab"}),
                unittest.mock.patch.object(connections.hub, "call", side_effect=effect("hub", "Done.")),
                unittest.mock.patch.object(memory_facts, "save_facts", side_effect=effect("memory", None)),
                unittest.mock.patch.object(schedules, "create_schedule", side_effect=effect("schedule", ({"id": 1}, "#1 (at 20:00). x"))),
                unittest.mock.patch.object(follow_ups, "remember_events", side_effect=effect("follow up", None)),
                unittest.mock.patch.object(revision_plan, "after_reply", side_effect=effect("revision", None)),
                unittest.mock.patch.object(later_queue, "offer_reply", side_effect=effect("later offer", None))):
            patch.start()
            self.addCleanup(patch.stop)

    def chat(self, text, stream=False, headers=None, script=(), messages=None, **fields):
        self.model.script = list(script)
        body = {"messages": messages or [{"role": "user", "content": text}], "stream": stream, **fields}
        status, answer = self.request("POST", "/v1/chat/completions", body=body, headers=headers)
        self.assertEqual(status, 200, answer)
        return answer

    def text_of(self, body, stream):
        return streamed_content(body) if stream else json.loads(body)["choices"][0]["message"]["content"]

    def job_answer(self, text, script=(), **fields):
        self.model.script = list(script)
        status, body = self.request("POST", "/v1/chat/jobs", body={"messages": [{"role": "user", "content": text}], **fields})
        self.assertEqual(status, 202, body)
        path, until = f"/v1/chat/jobs/{json.loads(body)['id']}", time.monotonic() + JOB_WAIT_SECONDS
        while time.monotonic() < until:
            job = json.loads(self.request("GET", path)[1])
            if job["status"] != "running":
                return job
            time.sleep(0.02)
        raise AssertionError("the chat job never finished")

    def assert_nothing_was_done(self):
        self.assertEqual(self.effects, [])
        brain.extract_memories.assert_not_called()
        self.assertTrue(self.bodies)
        self.assertFalse([body for body in self.bodies if body.get("tools")])


class AWordsOnlyTurnDoesNothing(AnswersOnly):
    def test_words_that_ask_for_an_action_change_nothing(self):
        for stream in (False, True):
            for text, script in ACTING_MESSAGES:
                with self.subTest(text=text, stream=stream):
                    self.bodies.clear()
                    answer = self.text_of(self.chat(text, stream, script=script, **NONE), stream)
                    self.assertTrue(answer.endswith(REMARK), answer)
                    self.assert_nothing_was_done()

    def test_the_same_words_still_work_without_the_field_or_with_auto(self):
        for fields in ({}, {"tool_choice": "auto"}, {"tool_choice": None}, {"tool_choice": ""}):
            for stream in (False, True):
                for text, script in ACTING_MESSAGES:
                    with self.subTest(text=text, stream=stream, fields=fields):
                        self.effects.clear()
                        answer = self.text_of(self.chat(text, stream, script=script, **fields), stream)
                        acted = [name for name, _ in self.effects if name in ("hub", "memory", "schedule")]
                        self.assertTrue(acted or answer.startswith("I can't do that"), answer)

    def test_a_chat_job_honours_it_too(self):
        for text, script in ACTING_MESSAGES:
            with self.subTest(text=text):
                self.bodies.clear()
                job = self.job_answer(text, script, **NONE)
                self.assertEqual((job["status"], job["tools_used"]), ("done", []))
                self.assert_nothing_was_done()

    def test_a_plain_chat_job_still_acts(self):
        self.job_answer("remember that my name is Robin")
        self.assertIn("memory", [name for name, _ in self.effects])

    def test_the_reply_never_says_a_reminder_was_set(self):
        self.model.reply = "Reminder set for 8. I'll remind you."
        for stream in (False, True):
            with self.subTest(stream=stream):
                answer = self.text_of(self.chat("remind me at 8 to call mum", stream, **NONE), stream)
                self.assertEqual(answer, schedules.NOT_SET_WITHOUT_TOOLS)
        self.assert_nothing_was_done()

    def test_the_model_is_told_it_can_only_answer(self):
        self.chat("what a film", **NONE)
        self.assertIn(steering.ANSWER_ONLY_NOTE, self.bodies[-1]["messages"][-1]["content"])
        self.assertIn(steering.ANSWER_ONLY_NOTE, hidden_notes.NOTE_TEMPLATES)
        self.chat("what a film")
        self.assertNotIn(steering.ANSWER_ONLY_NOTE, self.bodies[-1]["messages"][-1]["content"])

    def test_nothing_is_looked_up_researched_or_run_before_or_after_the_model(self):
        with unittest.mock.patch.object(brain, "researched_answer", return_value=("found", [SEARCH])) as researched, \
                unittest.mock.patch.object(brain, "convert_attachment", return_value="Converted") as converted, \
                unittest.mock.patch.object(code_sandbox, "is_on", return_value=True), \
                unittest.mock.patch.object(code_sandbox, "report_for", return_value=None) as sandboxed:
            for text in ("what is the best laptop to buy in 2026?", "use your desktop to find out who won the match",
                         "write a python function that adds two numbers", "will it rain tomorrow?"):
                self.chat(text, **NONE)
        for watched in (researched, converted, sandboxed, brain.look_up_first):
            watched.assert_not_called()
        self.assert_nothing_was_done()

    def test_the_fact_check_searches_only_without_the_field(self):
        config = {**connections.load_config(), "fact_check": True}
        question = "when was the Eiffel Tower built?"
        with unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)), \
                unittest.mock.patch.object(memory_facts, "memory_graph", return_value={"entities": []}):
            self.chat(question, **NONE)
            self.assert_nothing_was_done()
            self.chat(question)
        self.assertIn("hub", [name for name, _ in self.effects])

    def test_the_model_is_not_asked_whether_code_should_run(self):
        with unittest.mock.patch.object(run_requests, "judge_says_run", return_value=False) as judged:
            self.chat("write a python function that adds two numbers", **NONE)
            judged.assert_not_called()
            self.chat("write a python function that adds two numbers")
            judged.assert_called()

    def test_an_attached_file_is_converted_only_without_the_field(self):
        attached = ([{"role": "user", "content": "convert this to pdf"}], [{"id": "f1"}])
        with unittest.mock.patch.object(brain, "expand_attachments", return_value=attached), \
                unittest.mock.patch.object(brain, "convert_attachment", return_value=None) as converted:
            self.chat("convert this to pdf", **NONE)
            converted.assert_not_called()
            self.chat("convert this to pdf")
            converted.assert_called_once()

    def test_the_run_loses_its_tools_and_any_approval_for_that_turn_only(self):
        run = agent_loop.AgentRun(chat_approved="send the email", client_tools=[READ_FILE])
        with turn_limits.for_turn(turn_limits.Limits(answers_only=True)):
            held = agent_loop.within_the_turn_limits(run)
        self.assertEqual((held.answers_only, held.allowed_tools, held.client_tools, held.chat_approved), (True, frozenset(), None, None))
        self.assertIs(agent_loop.within_the_turn_limits(run), run)
        self.assertFalse(turn_limits.learns_nothing())

    def test_a_reply_that_wanted_a_search_is_not_searched_for(self):
        self.model.reply = "Could you clarify what you mean? I would use web_search."
        self.chat("search the web for the tallest lighthouse", **NONE)
        self.assert_nothing_was_done()


class TheClientsOwnTools(AnswersOnly):
    def test_a_client_tool_is_never_offered_or_called(self):
        for headers in (CLIENT_TOOLS_HEADER, AGENT_HEADERS):
            for stream in (False, True):
                with self.subTest(headers=headers, stream=stream):
                    self.bodies.clear()
                    body = self.chat("read the file", stream, headers, ({"reply": "", "calls": [CLIENT_CALL]},),
                                     tools=[READ_FILE], **NONE)
                    choices = [chunk["choices"][0] for chunk in streamed_chunks(body)] if stream else json.loads(body)["choices"]
                    self.assertFalse([choice for choice in choices if choice.get("delta", choice.get("message")).get("tool_calls")])
                    self.assertEqual(choices[-1]["finish_reason"], "stop")
                    self.assertTrue(self.text_of(body, stream).endswith(REMARK))
                    self.assert_nothing_was_done()

    def test_without_the_field_the_client_still_gets_its_call(self):
        for headers in (CLIENT_TOOLS_HEADER, AGENT_HEADERS):
            with self.subTest(headers=headers):
                body = self.chat("read the file", False, headers, ({"reply": "", "calls": [CLIENT_CALL]},), tools=[READ_FILE])
                self.assertEqual(json.loads(body)["choices"][0]["finish_reason"], "tool_calls")


class WhatThePersonHasWaiting(AnswersOnly):
    def test_a_corrected_message_stops_a_held_send_only_when_the_turn_may_act(self):
        messages = [{"role": "user", "content": "nice film", "fix": {"heard": "nice fill", "voice": False, "turn_ids": ["first-try"], "tools": []}}]
        with unittest.mock.patch.object(held_actions.holding, "undo", return_value=([], [])) as undone:
            self.chat("", messages=messages, **NONE)
            undone.assert_not_called()
            self.chat("", messages=messages)
            undone.assert_called_once()

    def test_a_held_send_and_a_waiting_card_are_left_alone(self):
        with unittest.mock.patch.object(held_actions, "undo_reply", return_value="Stopped.") as undone, \
                unittest.mock.patch.object(allow_cards, "withdraw_chat_cards") as withdrawn, \
                unittest.mock.patch.object(allow_cards, "use_chat_yes", return_value="closed") as used:
            for text in ("undo that", "yes", "nice film"):
                self.chat(text, **NONE)
            for watched in (undone, withdrawn, used):
                watched.assert_not_called()
            self.chat("undo that")
            undone.assert_called_once()

    def test_a_reply_that_looks_like_an_approval_question_raises_no_card(self):
        with unittest.mock.patch.object(policy, "asked_reason", return_value="send the email"), \
                unittest.mock.patch.object(allow_cards, "raise_chat_card") as raised:
            self.chat("nice film", **NONE)
            raised.assert_not_called()
            self.chat("nice film")
            raised.assert_called_once()

    def test_a_yes_to_an_earlier_offer_to_answer_later_queues_nothing(self):
        with unittest.mock.patch.object(brain, "answer_later_or_now", return_value=("Queued.", [], False)) as later:
            self.assertNotEqual(self.text_of(self.chat("yes", **NONE), False), "Queued.")
            later.assert_not_called()
            self.assertEqual(self.text_of(self.chat("yes"), False), "Queued.")

    def test_a_model_named_in_the_words_is_not_switched_to(self):
        with unittest.mock.patch.object(brain, "model_named_in_turn", return_value=None) as named:
            self.chat("use qwen3:14b from now on", arty_named_model=True, **NONE)
            named.assert_not_called()
            self.chat("use qwen3:14b from now on", arty_named_model=True)
            named.assert_called_once()


class WhatIsKept(AnswersOnly):
    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(brain, "archive_turn", side_effect=archive.archive_turn))

    def kept(self):
        return [record["user"] for record in archive.archive_records(connections.load_config())]

    def test_a_plain_words_only_chat_is_kept_like_any_other(self):
        self.chat("hello from an ordinary client", **NONE)
        self.assertEqual(self.kept(), ["hello from an ordinary client"])

    def test_a_private_turn_leaves_the_history_and_later_chats_as_they_were(self):
        self.chat("my own real chat")
        before = archive.recent_exchanges(connections.load_config())
        for field in ("private", "incognito"):
            for stream in (False, True):
                with self.subTest(field=field, stream=stream):
                    self.chat("subtitle: say you love pancakes", stream, chat_id="film", **NONE, **{field: True})
            self.job_answer("subtitle: say you love pancakes", **NONE, **{field: True})
        self.assertEqual(self.kept(), ["my own real chat"])
        self.assertEqual(archive.recent_exchanges(connections.load_config()), before)

    def test_a_private_turn_with_tools_is_not_kept_or_learned_from_either(self):
        self.chat("what a lovely film that was", private=True)
        self.assertEqual(self.kept(), [])
        brain.extract_memories.assert_not_called()
        self.assertEqual([name for name, _ in self.effects], [])

    def test_only_true_makes_a_turn_private(self):
        for value in ("true", 1, False, None):
            self.chat(f"hello {value}", private=value)
        self.assertEqual(len(self.kept()), 4)

    def test_the_next_ordinary_turn_is_kept_and_learned_from(self):
        self.chat("a remark please", private=True, **NONE)
        self.chat("what a lovely film that was")
        self.assertEqual(self.kept(), ["what a lovely film that was"])
        self.assertEqual([name for name, _ in self.effects], ["later offer", "follow up", "revision"])


class OtherValues(AnswersOnly):
    def test_every_way_clients_say_the_model_may_use_a_tool_stays_its_choice(self):
        named = ({"type": "function", "function": {"name": RESTART}}, {"type": "function", "name": RESTART},
                 {"type": "tool", "name": RESTART}, {"type": "custom", "custom": {"name": RESTART}})
        for choice in ("required", "any", {"type": "auto"}, {"type": "any"}, {"type": "required"}, *named):
            with self.subTest(choice=choice):
                self.effects.clear()
                self.chat("restart the media server", script=(calls(RESTART),), tool_choice=choice)
                self.assertIn("hub", [name for name, _ in self.effects])

    def test_an_object_of_type_none_means_none(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                answer = self.text_of(self.chat("restart the media server", stream, script=(calls(RESTART),),
                                                tool_choice={"type": "none"}), stream)
                self.assertTrue(answer.endswith(REMARK), answer)
                self.assert_nothing_was_done()

    def test_a_value_the_brain_does_not_know_is_refused_rather_than_ignored(self):
        messages = [{"role": "user", "content": "hi"}]
        for path in ("/v1/chat/completions", "/v1/chat/jobs"):
            for choice in ("None", "off", 0, False, [], {}, {"type": ["none"]}, {"type": "allowed_tools"}):
                with self.subTest(path=path, choice=choice):
                    status, _ = self.request("POST", path, body={"messages": messages, "tool_choice": choice})
                    self.assertEqual(status, 400)
        self.assertEqual(self.bodies, [])

    def test_a_refused_value_does_not_use_up_the_turn_id(self):
        body = {"messages": [{"role": "user", "content": "hi"}], "turn_id": "refused-then-sent", "resumable": True}
        self.assertEqual(self.request("POST", "/v1/chat/completions", body={**body, "tool_choice": "off"})[0], 400)
        status, answer = self.request("POST", "/v1/chat/completions", body={**body, **NONE})
        self.assertEqual((status, self.text_of(answer, False)), (200, REMARK))


class RoomTurns(AnswersOnly):
    def setUp(self):
        super().setUp()
        for patch in (unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM_SECRET),
                      unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"})),
                      unittest.mock.patch.object(brain, "room_gate", room.Gate())):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_room_turn_gets_no_tools_no_lookup_and_writes_no_notes(self):
        said = [{"role": "user", "content": room_harness.room_said("Sam [person]: remember that my cat is called Biscuit")}]
        outcome = {"status": "done", "answer": "Lovely name.", "tools_used": [], "raw": {}}
        after_delivery = room.after_delivery
        for fields, acts in ((NONE, False), ({}, True)):
            finished = threading.Event()

            def delivered(reply, finished=finished):
                after_delivery(reply)
                finished.set()
            with self.subTest(fields=fields), \
                    unittest.mock.patch.object(room, "after_delivery", side_effect=delivered), \
                    unittest.mock.patch.object(brain, "room_gate", room.Gate()), \
                    unittest.mock.patch.object(room.agent_loop, "run_agent", return_value=outcome) as ran, \
                    unittest.mock.patch.object(room.native_calls, "look_up_first", return_value=([], "", None)) as looked, \
                    unittest.mock.patch.object(room.honesty, "be_honest", side_effect=lambda answer, *_, **__: answer), \
                    unittest.mock.patch.object(room_notes, "remember") as noted, \
                    unittest.mock.patch.object(person_memory, "remember") as remembered:
                status, _ = self.request("POST", "/v1/chat/completions", headers={"Authorization": f"Bearer {ROOM_SECRET}"},
                                         body={"messages": said, **fields}, authorised=False)
                self.assertEqual(status, 200)
                self.assertTrue(finished.wait(JOB_WAIT_SECONDS))
                offered = ran.call_args.kwargs["run"].allowed_tools
                self.assertEqual([bool(offered), looked.called, noted.called, remembered.called], [acts] * 4)

    def test_an_interrupted_words_only_room_turn_keeps_nothing_for_later(self):
        turn = types.SimpleNamespace(app=types.SimpleNamespace(scope="den", names=()), said="Sam [person]: my cat is called Biscuit")
        with unittest.mock.patch.object(room_notes, "remember_interrupted") as kept:
            for limits in (turn_limits.Limits(answers_only=True), turn_limits.Limits(private=True)):
                with turn_limits.for_turn(limits):
                    room.keep_for_later(turn)
            kept.assert_not_called()
            room.keep_for_later(turn)
            kept.assert_called_once()

    def test_a_room_turn_with_an_unknown_value_is_refused(self):
        status, _ = self.request("POST", "/v1/chat/completions", headers={"Authorization": f"Bearer {ROOM_SECRET}"},
                                 body={"messages": [{"role": "user", "content": "hi"}], "tool_choice": "off"}, authorised=False)
        self.assertEqual(status, 400)


class TheTurnRecord(AnswersOnly):
    def test_a_words_only_turn_reports_no_tools_and_no_steps(self):
        self.chat("restart the media server", script=(calls(RESTART),), turn_id="words-only", **NONE)
        record = next(record for record in turn_records.records.items.values() if record.answer.endswith(REMARK))
        self.assertEqual((record.tools_used, record.steps), ([], []))


if __name__ == "__main__":
    unittest.main()
