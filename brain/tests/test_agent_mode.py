import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import honesty  # noqa: E402
import models  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

CONFIG = {"model": "qwen3:14b", "persona": "You are Arty.", "system_prompt": "Use your tools.", "options": {},
          "tool_groups": {}, "approval": {}}
CLIENT_SYSTEM = "You are a coding agent working in /home/sam/project."
READ_FILE = {"type": "function", "function": {"name": "read_file", "description": "Read a file.",
                                              "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}
WEB_SEARCH = {"type": "function", "function": {"name": "research__web_search", "description": "Search the web.",
                                               "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}
AGENT_HEADERS = {"X-Arty-Client-Tools": "1", "X-Arty-Agent": "1"}


def conversation(text):
    return [{"role": "system", "content": CLIENT_SYSTEM}, {"role": "user", "content": text}]


class FakeEngine:
    def __init__(self, *messages):
        self.replies = list(messages)
        self.bodies = []

    def __call__(self, url, body=None, **_):
        if not url.endswith("/api/chat"):
            return {}
        self.bodies.append(body)
        message = self.replies.pop(0) if self.replies else {"role": "assistant", "content": "done"}
        return {"message": message, "done_reason": "stop"}


class AgentTurns(unittest.TestCase):
    def setUp(self):
        self.engine = None
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = {**CONFIG, "conversations_dir": folder.name}
        patches = [
            unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)),
            unittest.mock.patch.object(connections.hub, "refresh"),
            unittest.mock.patch.object(connections.hub, "tools", [WEB_SEARCH]),
            unittest.mock.patch.object(connections.hub, "routes", {"research__web_search": "research"}),
            unittest.mock.patch.object(connections.hub, "call", side_effect=AssertionError("the brain ran a tool itself")),
            unittest.mock.patch.object(brain, "archive_turn"),
            unittest.mock.patch.object(brain, "extract_memories"),
            unittest.mock.patch.object(models, "find", return_value={"name": "qwen3:14b", "billions": 14.8, "tools": True, "vision": False,
                                                                        "embedding": False, "thinking": True}),
        ]
        for patch in patches:
            patch.start()
        self.addCleanup(unittest.mock.patch.stopall)

    def run_agent_turn(self, text, *replies):
        self.engine = FakeEngine(*replies)
        with unittest.mock.patch.object(connections, "http_json", side_effect=self.engine):
            return brain.run_turn(conversation(text), "Arty", client_tools=[READ_FILE], agent=True)

    def sent_tool_names(self, index=0):
        return [tool["function"]["name"] for tool in self.engine.bodies[index].get("tools") or []]

    def test_an_agent_turn_offers_only_the_client_tools(self):
        self.run_agent_turn("what does main.py do?", {"role": "assistant", "content": "It prints hello."})
        self.assertEqual(self.sent_tool_names(), ["read_file"])

    def test_an_agent_turn_uses_the_client_system_prompt_not_arty_s(self):
        self.run_agent_turn("what does main.py do?", {"role": "assistant", "content": "It prints hello."})
        system = self.engine.bodies[0]["messages"][0]
        self.assertEqual(system["role"], "system")
        self.assertIn(CLIENT_SYSTEM, system["content"])
        self.assertNotIn("Use your tools.", system["content"])

    def test_a_tool_call_written_as_text_is_returned_not_sent_back_for_plain_words(self):
        written = '```json\n{"name": "read_file", "arguments": {"path": "main.py"}}\n```'
        answer, _, _, calls = self.run_agent_turn("read main.py", {"role": "assistant", "content": written})
        self.assertFalse(any("plain words" in json.dumps(body) for body in self.engine.bodies))
        self.assertIn("read_file", answer)
        self.assertIsNone(calls)

    def test_a_reply_without_a_tool_call_is_never_replaced_by_a_web_search(self):
        reply = "Could you clarify which file you mean?"
        answer, used, _, _ = self.run_agent_turn("search the code for the parser", {"role": "assistant", "content": reply},
                                                 {"role": "assistant", "content": reply})
        self.assertNotIn("research__web_search", used)
        self.assertIn("clarify", answer)

    def test_every_tool_call_goes_back_to_the_client(self):
        call = {"function": {"name": "research__web_search", "arguments": {"query": "x"}}}
        _, _, _, calls = self.run_agent_turn("find x", {"role": "assistant", "content": "", "tool_calls": [call]})
        self.assertEqual([c["function"]["name"] for c in calls], ["research__web_search"])

    def test_chat_shortcuts_and_memory_are_skipped(self):
        answer, used, _, _ = self.run_agent_turn("remember that the tests live in tests/",
                                                 {"role": "assistant", "content": "Noted for this session."})
        self.assertEqual(answer, "Noted for this session.")
        self.assertNotIn("memory__add_observations", used)
        brain.archive_turn.assert_not_called()
        brain.extract_memories.assert_not_called()

    def test_ordinary_chat_still_offers_arty_s_own_tools(self):
        self.engine = FakeEngine({"role": "assistant", "content": "It prints hello."})
        with unittest.mock.patch.object(connections, "http_json", side_effect=self.engine), \
                unittest.mock.patch.object(brain, "look_up_first", return_value=([], "", None)), \
                unittest.mock.patch.object(brain, "be_honest", side_effect=lambda answer, *_: answer):
            brain.run_turn(conversation("what does main.py do?"), "Arty", client_tools=[READ_FILE])
        self.assertIn("research__web_search", self.sent_tool_names())


def client_call(call_id, name, arguments):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


def client_result(call_id, content):
    return {"role": "tool", "tool_call_id": call_id, "content": content}


SENT_BACK_FOR_HISTORY = ("Before you finish (ArtyCode's built-in rules):\n\nNow append one entry for this task to the end of "
                         ".arty/history.md.")
FINISHED_AFTER_SEND_BACK = [
    {"role": "system", "content": CLIENT_SYSTEM},
    {"role": "user", "content": "add a function that reverses the order of the words in a string to utils.py, with a test"},
    client_call("call_1", "read_file", {"path": "utils.py"}),
    client_result("call_1", "1\tdef add(first, second):\n2\t    return first + second"),
    client_call("call_2", "edit_file", {"path": "utils.py", "old_text": "x", "new_text": "y"}),
    client_result("call_2", "Error: old_text was not found; read the file again and copy the text exactly"),
    client_call("call_3", "edit_file", {"path": "utils.py", "old_text": "x", "new_text": "y"}),
    client_result("call_3", "Edited utils.py"),
    client_call("call_4", "edit_file", {"path": "tests/test_utils.py", "old_text": "x", "new_text": "y"}),
    client_result("call_4", "Edited tests/test_utils.py"),
    client_call("call_5", "run_command", {"command": "python3 -m pytest tests/test_utils.py"}),
    client_result("call_5", "5 passed in 0.01s\n[exit code 0]"),
    {"role": "assistant", "content": "Added `reverse_words` to utils.py and tests for it. All 5 tests pass."},
    {"role": "user", "content": SENT_BACK_FOR_HISTORY},
    client_call("call_6", "read_file", {"path": ".arty/history.md"}),
    client_result("call_6", "Error: .arty/history.md is not a file"),
    client_call("call_7", "write_file", {"path": ".arty/history.md", "content": "entry"}),
    client_result("call_7", "Created .arty/history.md (9 lines)"),
]
FINAL_REPORT = ("Added `reverse_words` to utils.py and a test class for it. All 5 tests pass with python3 -m pytest. "
                "The history entry is in .arty/history.md.")


REPORTED_EDIT = "Added `reverse_words` to utils.py and a test class for it."
REPORTED_TESTS = "All 5 tests pass with python3 -m pytest."
NOTHING_RAN = "No tool ran that would have done so."


class JudgeThatFlagsEveryReport:
    def __init__(self, answer):
        self.answer = answer
        self.check_prompts = []

    def __call__(self, url, body=None, **_):
        if not url.endswith("/api/chat"):
            return {}
        if body.get("format") != "json":
            return {"message": {"role": "assistant", "content": self.answer}, "done_reason": "stop"}
        prompt = body["messages"][0]["content"]
        if prompt.startswith("The person said"):
            return {"message": {"content": json.dumps({"kind": "A"})}}
        self.check_prompts.append(prompt)
        claims = [{"text": sentence, "correction": NOTHING_RAN} for sentence in (REPORTED_EDIT, REPORTED_TESTS)]
        return {"message": {"content": json.dumps({"false_claims": claims})}}


class AgentHonesty(unittest.TestCase):
    setUp = AgentTurns.setUp

    def finish(self, conversation_so_far):
        judge = JudgeThatFlagsEveryReport(FINAL_REPORT)
        with unittest.mock.patch.object(connections, "http_json", side_effect=judge):
            reply, _, _, calls = brain.run_turn(conversation_so_far, "Arty", client_tools=[READ_FILE], agent=True)
        self.assertIsNone(calls)
        return reply, judge

    def test_work_the_client_did_before_a_sent_back_note_still_counts(self):
        reply, judge = self.finish(FINISHED_AFTER_SEND_BACK)
        self.assertEqual(reply, FINAL_REPORT)
        self.assertEqual(judge.check_prompts, [])

    def test_a_report_straight_after_a_sent_back_note_keeps_the_work_before_it(self):
        note = FINISHED_AFTER_SEND_BACK.index({"role": "user", "content": SENT_BACK_FOR_HISTORY})
        reply, judge = self.finish(FINISHED_AFTER_SEND_BACK[:note + 1])
        self.assertEqual(reply, FINAL_REPORT)
        self.assertEqual(judge.check_prompts, [])

    def test_a_report_with_no_client_tool_run_is_still_corrected(self):
        reply, judge = self.finish(FINISHED_AFTER_SEND_BACK[:2])
        self.assertNotIn(REPORTED_EDIT, reply)
        self.assertIn(NOTHING_RAN, reply)
        self.assertIn("- none", judge.check_prompts[0])

    def test_a_report_after_every_client_tool_failed_is_still_corrected(self):
        failed = FINISHED_AFTER_SEND_BACK[:2] + [
            client_call("call_1", "edit_file", {"path": "utils.py", "old_text": "x", "new_text": "y"}),
            client_result("call_1", "Error: old_text was not found; read the file again and copy the text exactly")]
        reply, judge = self.finish(failed)
        self.assertNotIn(REPORTED_EDIT, reply)
        self.assertIn("- edit_file: failed (Error: old_text was not found", judge.check_prompts[0])


FALSE_REPORT_EDIT = "I updated calc.py and report.py."
TRUE_REPORT_EDIT = "I updated report.py."
TRUE_REPORT_TESTS = "All 5 tests pass."
FALSE_SEARCH = "I searched the documentation and confirmed the flag is called --retries."
TRUE_REPORT_CLI = "Added --retries to cli.py."
CORRECTION = "I updated calc.py; the write to report.py failed."


def partial_turn(*steps):
    turn = [{"role": "system", "content": CLIENT_SYSTEM}, {"role": "user", "content": "rename total in calc.py and report.py"}]
    for number, (name, arguments, result) in enumerate(steps, 1):
        turn += [client_call(f"call_{number}", name, arguments), client_result(f"call_{number}", result)]
    return turn


WRITE_DENIED = "Error: [Errno 13] Permission denied: 'report.py'"
TESTS_PASSED = "5 passed in 0.01s\n[exit code 0]"


class JudgeThatKnowsTheTruth:
    def __init__(self, answer, false_sentences):
        self.answer = answer
        self.false_sentences = false_sentences
        self.check_prompts = []

    def __call__(self, url, body=None, **_):
        if not url.endswith("/api/chat"):
            return {}
        if body.get("format") != "json":
            return {"message": {"role": "assistant", "content": self.answer}, "done_reason": "stop"}
        prompt = body["messages"][0]["content"]
        if prompt.startswith("The person said"):
            return {"message": {"content": json.dumps({"kind": "A"})}}
        self.check_prompts.append(prompt)
        found = [{"text": sentence, "correction": CORRECTION} for sentence in self.false_sentences]
        return {"message": {"content": json.dumps({"false_claims": found})}}


class PartialFailures(unittest.TestCase):
    setUp = AgentTurns.setUp

    def finish(self, turn, answer, false_sentences):
        judge = JudgeThatKnowsTheTruth(answer, false_sentences)
        with unittest.mock.patch.object(connections, "http_json", side_effect=judge):
            reply, _, _, calls = brain.run_turn(turn, "Arty", client_tools=[READ_FILE], agent=True)
        self.assertIsNone(calls)
        return reply, judge

    def test_a_two_file_edit_where_the_first_write_failed_is_still_checked(self):
        turn = partial_turn(("write_file", {"path": "report.py", "content": "x"}, WRITE_DENIED),
                            ("write_file", {"path": "calc.py", "content": "x"}, "Updated calc.py (2 lines)"),
                            ("run_command", {"command": "python -m pytest -q"}, TESTS_PASSED))
        reply, judge = self.finish(turn, f"{FALSE_REPORT_EDIT} {TRUE_REPORT_TESTS}", [FALSE_REPORT_EDIT])
        self.assertEqual(len(judge.check_prompts), 1)
        self.assertNotIn(FALSE_REPORT_EDIT, reply)
        self.assertIn(TRUE_REPORT_TESTS, reply)

    def test_a_failed_write_is_still_checked_when_another_tool_changed_a_file(self):
        turn = partial_turn(("edit_file", {"path": "calc.py", "old_text": "a", "new_text": "b"}, "Edited calc.py"),
                            ("write_file", {"path": "report.py", "content": "x"}, WRITE_DENIED))
        reply, judge = self.finish(turn, FALSE_REPORT_EDIT, [FALSE_REPORT_EDIT])
        self.assertIn("- write_file: failed (Error: [Errno 13] Permission denied", judge.check_prompts[0])
        self.assertNotIn(FALSE_REPORT_EDIT, reply)

    def test_saying_it_searched_after_the_fetch_failed_is_still_checked(self):
        turn = partial_turn(("web_fetch", {"url": "https://docs.example.test/cli"}, "Error: couldn't fetch it: timed out"),
                            ("edit_file", {"path": "cli.py", "old_text": "a", "new_text": "b"}, "Edited cli.py"))
        reply, judge = self.finish(turn, f"{FALSE_SEARCH} {TRUE_REPORT_CLI}", [FALSE_SEARCH])
        self.assertEqual(len(judge.check_prompts), 1)
        self.assertNotIn(FALSE_SEARCH, reply)
        self.assertIn(TRUE_REPORT_CLI, reply)

    def test_a_failure_put_right_on_the_same_file_is_not_checked_again(self):
        turn = partial_turn(("edit_file", {"path": "report.py", "old_text": "a", "new_text": "b"}, "Error: old_text was not found"),
                            ("write_file", {"path": "report.py", "content": "x"}, "Updated report.py (2 lines)"),
                            ("write_file", {"path": "calc.py", "content": "x"}, "Updated calc.py (2 lines)"))
        reply, judge = self.finish(turn, FALSE_REPORT_EDIT, [FALSE_REPORT_EDIT])
        self.assertEqual(reply, FALSE_REPORT_EDIT)
        self.assertEqual(judge.check_prompts, [])

    def test_a_read_of_the_same_file_does_not_put_right_a_failed_write(self):
        turn = partial_turn(("write_file", {"path": "report.py", "content": "x"}, WRITE_DENIED),
                            ("read_file", {"path": "report.py"}, "1\tx = 1"))
        reply, judge = self.finish(turn, FALSE_REPORT_EDIT, [FALSE_REPORT_EDIT])
        self.assertEqual(len(judge.check_prompts), 1)
        self.assertNotIn(FALSE_REPORT_EDIT, reply)

    def test_a_search_of_the_same_path_does_not_put_right_a_failed_edit(self):
        turn = partial_turn(("edit_file", {"path": "report.py", "old_text": "a", "new_text": "b"}, "Error: old_text was not found"),
                            ("search", {"path": "report.py", "pattern": "x"}, "report.py:1: x = 1"))
        reply, judge = self.finish(turn, FALSE_REPORT_EDIT, [FALSE_REPORT_EDIT])
        self.assertEqual(len(judge.check_prompts), 1)

    def test_a_look_tool_is_told_by_its_exact_name_not_by_a_word_inside_it(self):
        for change, look in (("copy_file", "read_file"), ("make_directory", "list_files"), ("create_post", "read_posts")):
            turn = partial_turn((change, {"path": "report.py"}, WRITE_DENIED), (look, {"path": "report.py"}, "ok"))
            reply, judge = self.finish(turn, FALSE_REPORT_EDIT, [FALSE_REPORT_EDIT])
            self.assertEqual(len(judge.check_prompts), 1, change)

    def test_a_tool_whose_name_starts_with_a_look_verb_but_changes_something_is_not_put_right_by_a_later_look(self):
        for change, look, key, target in (
                ("fetch_and_send", "fetch_page", "url", "https://ex.test/p"),
                ("fetch_and_send", "web_fetch", "url", "https://ex.test/p"),
                ("search_and_message", "web_search", "query", "flights to rome"),
                ("find_and_replace", "read_file", "path", "report.py"),
                ("workspace__find_and_replace", "read_file", "path", "report.py"),
                ("get_or_create", "read_file", "path", "report.py"),
                ("fetch_and_save", "read_file", "url", "https://ex.test/p"),
                ("search_replace", "read_file", "path", "report.py"),
                ("get_and_delete", "read_file", "path", "report.py"),
                ("view_and_edit", "read_file", "path", "report.py"),
                ("status_update", "read_file", "path", "report.py"), ("find_and_fix", "read_file", "path", "report.py"),
                ("get_and_run", "read_file", "path", "report.py"), ("fetch_and_store", "read_file", "path", "report.py"),
                ("get_and_archive", "read_file", "path", "report.py"), ("fetch_and_deploy", "read_file", "path", "report.py"),
                ("find_and_cancel", "read_file", "path", "report.py"), ("get_and_approve", "read_file", "path", "report.py"),
                ("read_and_lock", "read_file", "path", "report.py"), ("search_and_tag", "read_file", "path", "report.py"),
                ("find_and_print", "read_file", "path", "report.py")):
            turn = partial_turn((change, {key: target}, WRITE_DENIED), (look, {key: target}, "ok"))
            reply, judge = self.finish(turn, FALSE_REPORT_EDIT, [FALSE_REPORT_EDIT])
            self.assertEqual(len(judge.check_prompts), 1, change)

    def test_a_look_tool_with_a_channel_or_status_word_in_its_name_is_still_a_look(self):
        for name in ("email_search", "email_read", "get_message_history", "view_message", "show_status_update", "get_updates"):
            self.assertFalse(honesty.is_change({"tool_name": name}), name)
        for name in ("email_send", "message_user", "status_update", "find_and_update"):
            self.assertTrue(honesty.is_change({"tool_name": name}), name)

    def test_a_different_change_tool_on_the_same_file_still_puts_a_failed_write_right(self):
        turn = partial_turn(("write_file", {"path": "report.py", "content": "x"}, WRITE_DENIED),
                            ("edit_file", {"path": "report.py", "old_text": "a", "new_text": "b"}, "Edited report.py"))
        reply, judge = self.finish(turn, TRUE_REPORT_EDIT, [])
        self.assertEqual(reply, TRUE_REPORT_EDIT)
        self.assertEqual(judge.check_prompts, [])

    def test_a_failure_from_an_earlier_request_does_not_bring_the_check_back(self):
        turn = partial_turn(("write_file", {"path": "report.py", "content": "x"}, WRITE_DENIED)) + [
            {"role": "assistant", "content": "The write to report.py was refused."},
            {"role": "user", "content": "ok, just do calc.py"},
            client_call("call_9", "write_file", {"path": "calc.py", "content": "x"}),
            client_result("call_9", "Updated calc.py (2 lines)")]
        reply, judge = self.finish(turn, "Updated calc.py.", ["Updated calc.py."])
        self.assertEqual(reply, "Updated calc.py.")
        self.assertEqual(judge.check_prompts, [])


class LastResultPerTarget(unittest.TestCase):
    def test_a_failure_on_one_file_is_not_hidden_by_a_success_on_another(self):
        turn = partial_turn(("edit_file", {"path": "report.py", "old_text": "a", "new_text": "b"}, "Error: old_text was not found"),
                            ("edit_file", {"path": "calc.py", "old_text": "a", "new_text": "b"}, "Edited calc.py"))
        engine_turn = brain.to_engine_messages(turn)
        _, failed = brain.client_tool_runs(engine_turn, by_last_result=True)
        self.assertEqual([name for name, _ in failed], ["edit_file"])

    def test_calls_without_a_target_still_count_by_tool_name(self):
        turn = partial_turn(("take_screenshot", {}, "Error: no display"), ("take_screenshot", {}, "Saved shot.png"))
        _, failed = brain.client_tool_runs(brain.to_engine_messages(turn), by_last_result=True)
        self.assertEqual(failed, [])


class ResultsPairedByCallId(unittest.TestCase):
    def test_results_that_arrive_out_of_order_are_matched_to_their_own_call(self):
        turn = [{"role": "user", "content": "fix both"},
                {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call_a", "type": "function", "function": {"name": "edit_file", "arguments": json.dumps({"path": "a.py"})}},
                    {"id": "call_b", "type": "function", "function": {"name": "edit_file", "arguments": json.dumps({"path": "b.py"})}}]},
                client_result("call_b", "Error: old_text was not found"),
                client_result("call_a", "Edited a.py"),
                client_call("call_c", "edit_file", {"path": "a.py"}),
                client_result("call_c", "Edited a.py")]
        _, failed = brain.client_tool_runs(brain.to_engine_messages(turn), by_last_result=True)
        self.assertEqual(failed, [("edit_file", "Error: old_text was not found")])

    def test_the_engine_messages_keep_the_call_ids(self):
        turn = [client_call("call_a", "read_file", {"path": "a.py"}), client_result("call_a", "1\tx")]
        converted = brain.to_engine_messages(turn)
        self.assertEqual(converted[0]["tool_calls"][0]["id"], "call_a")
        self.assertEqual(converted[1]["tool_call_id"], "call_a")


class AgentHeader(Server):
    def captured_agent_flag(self, headers):
        seen = {}

        def fake_turn(*args, **kwargs):
            seen.update(kwargs)
            return "ok", [], {}, None
        with unittest.mock.patch.object(brain, "run_turn", side_effect=fake_turn):
            status, _ = self.request("POST", "/v1/chat/completions", headers=headers,
                                     body={"model": "Arty", "messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(status, 200)
        return seen.get("agent")

    def test_the_agent_header_with_client_tools_turns_agent_mode_on(self):
        self.assertTrue(self.captured_agent_flag(AGENT_HEADERS))

    def test_the_agent_header_alone_is_ignored(self):
        self.assertFalse(self.captured_agent_flag({"X-Arty-Agent": "1"}))

    def test_ordinary_requests_are_not_agent_turns(self):
        self.assertFalse(self.captured_agent_flag({"X-Arty-Client-Tools": "1"}))


class LastResultCounts(unittest.TestCase):
    def results(self, *outcomes):
        turn = [{"role": "user", "content": "fix it"}]
        for outcome in outcomes:
            turn.append({"role": "tool", "tool_name": "edit_file", "content": outcome})
        return brain.client_tool_runs(turn, by_last_result=True)

    def test_a_tool_that_failed_then_worked_is_not_reported_as_failed(self):
        used, failed = self.results("Error: old text not found", "Edited calc/ops.py")
        self.assertEqual(used, ["edit_file", "edit_file"])
        self.assertEqual(failed, [])

    def test_a_tool_whose_last_run_failed_is_still_reported(self):
        _, failed = self.results("Edited calc/ops.py", "Error: old text not found")
        self.assertEqual([name for name, _ in failed], ["edit_file"])


if __name__ == "__main__":
    unittest.main()
