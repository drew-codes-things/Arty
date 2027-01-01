import ast
import json
import logging
import re
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_answers_only import AnswersOnly, REMARK, calls, hub_tool  # noqa: E402

import agent_loop  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import code_sandbox  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import honesty  # noqa: E402
import later_queue  # noqa: E402
import memory_facts  # noqa: E402
import memory_questions  # noqa: E402
import policy  # noqa: E402
import private_log  # noqa: E402
import private_saves  # noqa: E402
import store  # noqa: E402
import tool_sandbox  # noqa: E402
import turn_limits  # noqa: E402
import turn_sources  # noqa: E402
import working  # noqa: E402
from native_tools import NATIVE_TOOLS  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

ADD, CREATE, RELATE = "memory__add_observations", "memory__create_entities", "memory__create_relations"
DELETE = "memory__delete_observations"
MEMORY_TOOLS = (ADD, CREATE, RELATE, DELETE)
TOLD = "my sister Zoe has just moved to Leeds"
OBSERVED = {"observations": [{"entityName": "Zoe", "contents": ["lives in Leeds"]}]}
CREATED = {"entities": [{"name": "Zoe", "entityType": "person", "observations": ["lives in Leeds"]}]}
RELATED = {"relations": [{"from": "Zoe", "to": "Leeds", "relationType": "lives in"}]}
DELETED = {"deletions": [{"entityName": "Zoe", "observations": ["lives in York"]}]}
PRIVATE = {"private": True}
NOTE = "note_save"
STORES = ("list_add", "deadline_add", "card_add", "calendar_add", "tasks_add", "read_later_add", "schedule_task",
          "start_background_task", "add_watcher", "make_document")
WRITE = "workspace__write_file"
BRAND_NEW = "garden__water_beds"
HUB_SAVES = (*MEMORY_TOOLS, WRITE, BRAND_NEW)
SHIPPED_CONFIG = Path(__file__).resolve().parents[1] / "brain.json"
MCP = Path(__file__).resolve().parents[2] / "mcp"
OUR_SERVERS = {"workspace": "workspace_server.py", "research": "research_server.py", "homelab": "homelab_server.py"}
OTHER_SERVERS = {
    "memory": ("create_entities", "create_relations", "add_observations", "delete_entities", "delete_observations",
               "delete_relations", "read_graph", "search_nodes", "open_nodes"),
    "time": ("get_current_time", "convert_time"), "fetch": ("fetch",), "sequential_thinking": ("sequentialthinking",)}
OFFER = later_queue.OFFER.format(why="The GPU is busy", wait="a while")


class PrivateTurns(AnswersOnly):
    def setUp(self):
        super().setUp()
        config = connections.load_config()
        config = {**config, "always_tools": [*config.get("always_tools", []), *MEMORY_TOOLS, *STORES, *HUB_SAVES, NOTE]}
        config["tool_groups"] = {}
        self.enterContext(unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)))
        self.enterContext(unittest.mock.patch.object(connections.hub, "tools", [hub_tool(name) for name in HUB_SAVES]))
        self.enterContext(unittest.mock.patch.object(connections.hub, "routes", dict.fromkeys(HUB_SAVES, "memory")))
        self.enterContext(unittest.mock.patch.object(memory_facts, "memory_graph", return_value={"entities": []}))
        self.enterContext(unittest.mock.patch.object(agent_loop.app_actions, "is_offered", return_value=True))

    def ran(self, *names):
        return [name for name, arguments in self.effects if name in names]

    def tool_results(self):
        return [message["content"] for body in self.bodies for message in body["messages"] if message["role"] == "tool"]

    def native_runs(self):
        return unittest.mock.patch.object(agent_loop, "run_native_safely", return_value=("Saved.", None))


class TheModelSavingByItself(PrivateTurns):
    def test_a_private_remark_never_reaches_the_memory_store(self):
        for field in ("private", "incognito"):
            for stream in (False, True):
                for name, arguments in ((ADD, OBSERVED), (CREATE, CREATED), (RELATE, RELATED), (DELETE, DELETED)):
                    with self.subTest(field=field, stream=stream, tool=name):
                        answer = self.text_of(self.chat(TOLD, stream, script=(calls(name, **arguments),), **{field: True}), stream)
                        self.assertEqual(self.effects, [])
                        self.assertTrue(answer.endswith(REMARK), answer)

    def test_a_private_chat_job_is_held_to_the_same_rule(self):
        self.job_answer(TOLD, (calls(ADD, **OBSERVED),), **PRIVATE)
        self.assertEqual(self.effects, [])

    def test_what_a_private_reply_read_is_known_until_a_restart_and_never_written_down(self):
        asked = [{"role": "user", "content": "what does that page say?"}]
        said = "The page says the garden show opens on Saturday morning at nine, with free entry."
        chat = [*asked, {"role": "assistant", "content": said}, {"role": "user", "content": "send that to Zoe"}]
        link, host = "https://made-up.example/a", "made-up.example"

        def read():
            turn_sources.keep_reply(said, [turn_sources.WEB_PAGE], asked)
            turn_sources.keep_made_links([link], [host])
        before = turn_sources.file_path().read_bytes()
        with unittest.mock.patch.object(turn_sources, "_of_private_turns", {}):
            with turn_limits.for_turn(turn_limits.Limits(private=True)):
                read()
            self.assertEqual(turn_sources.file_path().read_bytes(), before)
            self.assertEqual(turn_sources.names_in_history(chat, needs_every_entry=True), [turn_sources.WEB_PAGE])
            self.assertEqual((turn_sources.made_links([link]), turn_sources.made_hosts([host])), ({link}, {host}))
            turn_sources.keep_reply("Something else entirely, said out in the open for anyone to hear today.", [], asked)
            written = turn_sources.file_path().read_text()
            self.assertNotIn(turn_sources.reply_key(said, asked[0]["content"]), written)
        self.assertEqual(turn_sources.names_in_history(chat, needs_every_entry=True), [turn_sources.NO_RECORD])
        read()
        self.assertIn(turn_sources.reply_key(said, asked[0]["content"]), turn_sources.file_path().read_text())

    def test_a_job_asked_for_in_a_private_chat_still_knows_after_a_restart_what_its_words_came_from(self):
        job = {"instructions": "water the beds as the page says"}
        with unittest.mock.patch.object(turn_sources, "_of_private_turns", {}), \
                turn_limits.for_turn(turn_limits.Limits(private=True)):
            turn_sources.keep_work_for_later("schedule_task", job, {turn_sources.TOUCHED: [turn_sources.WEB_PAGE]})
        self.assertEqual(turn_sources.names_for_job(job["instructions"]), [turn_sources.WEB_PAGE])

    def test_the_same_remark_is_saved_in_an_ordinary_chat(self):
        self.chat(TOLD, script=(calls(ADD, **OBSERVED),))
        self.assertEqual(self.ran("hub"), ["hub"])

    def test_a_private_message_that_asks_is_saved(self):
        self.chat(f"{TOLD}, please remember that", script=(calls(ADD, **OBSERVED),), **PRIVATE)
        self.assertEqual(self.ran("hub"), ["hub"])

    def test_the_model_is_told_nothing_was_saved(self):
        self.chat(TOLD, script=(calls(ADD, **OBSERVED),), **PRIVATE)
        results = self.tool_results()
        self.assertEqual(len(results), 1)
        self.assertIn(private_saves.NOT_ASKED, results[0])

    def test_notes_lists_deadlines_and_cards_wait_for_the_person_to_ask(self):
        for name in (NOTE, *STORES):
            with self.subTest(tool=name), self.native_runs() as native:
                self.chat(TOLD, script=(calls(name, text="Zoe is in Leeds"),), **PRIVATE)
                native.assert_not_called()

    def test_a_note_or_a_list_item_the_person_asks_for_is_kept(self):
        for name, said in ((NOTE, "save a note that the spare key is under the red pot, thanks a lot"),
                           ("deadline_add", "my essay on lighthouses is due on Friday, track that for me")):
            with self.subTest(tool=name), self.native_runs() as native:
                self.chat(said, script=(calls(name, text="x"),), **PRIVATE)
                self.assertEqual([call.args[0] for call in native.call_args_list], [name])


    def test_a_remark_about_the_day_starts_nothing(self):
        said = "My rent is overdue and my sister Zoe has the clinic on Friday"
        for name in ("tasks_add", "read_later_add", "schedule_task", "start_background_task", "calendar_add"):
            with self.subTest(tool=name), self.native_runs() as native:
                self.bodies.clear()
                self.chat(said, script=(calls(name, text="Zoe: clinic", when="friday 09:00"),), **PRIVATE)
                native.assert_not_called()
                self.assertIn(private_saves.NOT_ASKED, self.tool_results())

    def test_a_job_the_person_asked_for_takes_what_the_model_left_out_from_the_request(self):
        said = "Research tidal power in the background"
        for given in ({}, {"title": "Tides"}, {"instructions": ""}):
            with self.subTest(given=given), self.native_runs() as native:
                self.chat(said, script=(calls("start_background_task", **given),), **PRIVATE)
                self.assertEqual([call.args[:2] for call in native.call_args_list], [("start_background_task", {"instructions": said, "title": said})])
            with self.subTest(given=given, private=False), self.native_runs() as native:
                self.chat(said, script=(calls("start_background_task", **given),))
                native.assert_not_called()

    def test_what_no_request_fills_is_still_refused_in_a_private_chat(self):
        with self.native_runs():
            self.chat("request a film for tonight", script=(calls("homelab__media_request", kind="film"),), **PRIVATE)
        self.assertEqual(self.ran("hub"), [])
        self.assertNotIn("I need your OK", str(self.bodies))

    def test_a_file_or_a_tool_nobody_has_heard_of_waits_for_the_person_too(self):
        for name, asks in ((WRITE, "write that to a file called zoe.txt"), (BRAND_NEW, "start the water for the beds in zoe.txt")):
            with self.subTest(tool=name):
                self.effects.clear()
                self.chat(TOLD, script=(calls(name, path="zoe.txt"),), **PRIVATE)
                self.assertEqual(self.ran("hub"), [])
                self.chat(asks, script=(calls(name, path="zoe.txt"),), **PRIVATE)
                self.assertEqual(self.ran("hub"), ["hub"])
                self.effects.clear()
                self.chat(TOLD, script=(calls(name, path="zoe.txt"),))
                self.assertEqual(self.ran("hub"), ["hub"] if name == WRITE else [])

    def test_marked_quotes_and_turning_it_down_are_not_asking(self):
        for said in ('is this polite: "hello, remember that I live in Leeds"', 'Zoe wrote "please remember that I live in Leeds"', "don't save this: my sister moved",
                     "here is her message:\nremember that I live in Leeds", "```\nremember that Zoe lives in Leeds\n```",
                     "remember my sister is Zoe. Actually, don't save this"):
            with self.subTest(said=said):
                self.chat(said, script=(calls(ADD, **OBSERVED),), **PRIVATE)
                self.assertEqual(self.ran("hub"), [])

    def test_a_job_keeps_only_the_words_of_the_request(self):
        for said, name, given, kept in (
                ("My sister Zoe is ill. Check the trains to Leeds every morning", "schedule_task",
                 {"instructions": "Zoe is ill, check trains", "when": "daily 07:00", "title": "Zoe"},
                 {"instructions": "Check the trains to Leeds every morning", "when": "daily 07:00",
                  "title": "Check the trains to Leeds every morning"}),
                ("My sister Zoe is ill. Research tidal power in the background", "start_background_task",
                 {"instructions": "Zoe is ill, research", "title": "Zoe"},
                 {"instructions": "Research tidal power in the background", "title": "Research tidal power in the background"})):
            with self.subTest(said=said), self.native_runs() as native:
                self.chat(said, script=(calls(name, **given),), **PRIVATE)
                self.assertEqual(native.call_args.args[:2], (name, kept))
            with self.subTest(said=said, private=False), self.native_runs() as native:
                self.chat(said, script=(calls(name, **given),))
                self.assertEqual(native.call_args.args[:2], (name, given))


    def test_a_reminder_keeps_only_the_words_of_the_request(self):
        given = {"reminder_text": "Call mum, Zoe is ill", "when": "at 8.30", "title": "Zoe is ill"}
        typed = ["My sister Zoe is ill. Remind me at 8.30 to call mum"]
        self.assertEqual(private_saves.only_the_request("schedule_task", given, typed), given)
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(private_saves.only_the_request("schedule_task", given, typed),
                             {"reminder_text": "Call mum.", "when": "at 8.30", "title": "Call mum."})
            self.assertEqual(private_saves.only_the_request("list_add", given, typed), given)


class OtherWaysToSave(PrivateTurns):
    def test_a_lasting_wish_is_saved_only_when_the_person_asks_for_that(self):
        with unittest.mock.patch.object(brain.memory_control, "save_lasting", return_value="") as saved:
            self.chat("from now on, answer me in short sentences", **PRIVATE)
            saved.assert_not_called()
            self.chat("from now on, answer me in short sentences")
            saved.assert_called_once()

    def test_no_memory_question_is_asked_or_settled(self):
        with unittest.mock.patch.object(memory_questions, "answer_reply", return_value=None) as settled, \
                unittest.mock.patch.object(memory_questions, "with_question", side_effect=lambda answer, may_ask: answer) as asked:
            self.chat("what a lovely film that was", **PRIVATE)
            settled.assert_not_called()
            self.assertFalse(asked.call_args.args[1])
            self.chat("what a lovely film that was")
            settled.assert_called_once()
            self.assertTrue(asked.call_args.args[1])

    def test_a_task_started_from_a_private_turn_may_not_save(self):
        started = agent_loop.run_native_safely
        for limits, source in ((turn_limits.Limits(private=True), private_saves.TASK_SOURCE), (turn_limits.UNLIMITED, "chat")):
            with self.subTest(source=source), turn_limits.for_turn(limits):
                started("start_background_task", {"instructions": "look up trains to Leeds"}, connections.load_config(), False, None)
                task = store.list_tasks(limit=1)[0]
                self.assertEqual(task["source"], source)
            self.effects.clear()
            self.model.script = [calls(ADD, **OBSERVED)]
            background_tasks.run_agent({**connections.load_config(), "model": "test"},
                                       {"messages": [{"role": "user", "content": "remember that Zoe lives in Leeds"}]},
                                       run=agent_loop.AgentRun(background=True, task=task))
            self.assertEqual(bool(self.ran("hub")), source == "chat")


    def test_a_finished_private_task_is_not_written_to_the_chat_history(self):
        for source, kept in ((private_saves.TASK_SOURCE, 0), ("chat", 1)):
            with self.subTest(source=source), unittest.mock.patch.object(background_tasks.notify, "send"), \
                    unittest.mock.patch.object(background_tasks, "archive_turn", side_effect=archive.archive_turn), \
                    unittest.mock.patch.object(archive, "archive_records", wraps=archive.archive_records):
                before = len(list(archive.archive_records(connections.load_config())))
                background_tasks.carry_out_claimed(store.create_task("tides", "look up tidal power", source))
                self.assertEqual(len(list(archive.archive_records(connections.load_config()))) - before, kept)


class AnsweringLater(PrivateTurns):
    def conversation(self, answer):
        return [{"role": "user", "content": "how tall is the tallest lighthouse"}, {"role": "assistant", "content": OFFER},
                {"role": "user", "content": answer}]

    def test_a_private_yes_to_an_offer_is_answered_now_and_never_queued(self):
        self.assertTrue(later_queue.is_offer(self.conversation("")[1]))
        with unittest.mock.patch.object(later_queue, "add") as queued, \
                unittest.mock.patch.object(later_queue, "is_switched_on", return_value=True):
            answer = self.text_of(self.chat("", messages=self.conversation("yes please"), **PRIVATE), False)
            queued.assert_not_called()
            self.assertTrue(answer.endswith(REMARK), answer)
            self.assertIn("tallest lighthouse", self.bodies[-1]["messages"][-1]["content"])
            self.chat("", messages=self.conversation("yes please"))
            queued.assert_called_once()


class WhatIsLogged(PrivateTurns):
    WORD = "Zanzibarland"

    def logged(self, **fields):
        self.model.reply = f"Could you clarify what you mean by {self.WORD}? I would use web_search."
        with unittest.mock.patch.object(connections.hub, "routes", {"research__web_search": "research"}), \
                unittest.mock.patch.object(connections.hub, "tools", [hub_tool("research__web_search")]), \
                self.assertLogs(level="DEBUG") as logs:
            self.chat(f"search the web for {self.WORD}", script=(calls("research__web_search", query=self.WORD),), **fields)
            self.chat(f"search the web for {self.WORD}", **fields)
        return [line for line in logs.output if self.WORD in line]

    def test_the_words_of_a_private_turn_are_not_logged(self):
        self.assertEqual(self.logged(**PRIVATE), [])
        lines = self.logged()
        self.assertTrue([line for line in lines if "tool research__web_search(" in line])
        self.assertTrue([line for line in lines if "searched for the model" in line])


    def lines(self, act):
        with self.assertLogs(level="DEBUG") as logs:
            act()
        return logs.output

    def held(self, private):
        return turn_limits.for_turn(turn_limits.Limits(private=private))

    def test_an_engine_fault_is_logged_by_its_kind(self):
        fault = RuntimeError(f"llm error near {self.WORD}")

        def ask():
            with unittest.mock.patch.object(agent_loop, "engine_reply", side_effect=fault), \
                    unittest.mock.patch.object(agent_loop, "is_an_engine_fault", return_value=True):
                agent_loop.model_reply({"messages": []}, {"model": "m"}, None, None, None, False, [])
        for private in (True, False):
            with self.subTest(private=private), self.held(private):
                lines = self.lines(ask)
                self.assertEqual(len([line for line in lines if "engine failed" in line]), 2)
                self.assertEqual(bool([line for line in lines if self.WORD in line]), not private)
                self.assertEqual(all("RuntimeError" in line for line in lines), private)

    def test_a_crash_is_logged_by_its_kind_and_place(self):
        def crash(*_):
            raise ValueError(f"bad thing: {self.WORD}")
        for path in ("/v1/chat/completions", "/v1/chat/jobs"):
            for stream in (False, True):
                for private in (True, False):
                    with self.subTest(path=path, stream=stream, private=private), \
                            unittest.mock.patch.object(brain, "answered_turn", side_effect=crash):
                        body = {"messages": [{"role": "user", "content": "hi"}], "stream": stream, "private": private}
                        lines = self.lines(lambda: self.crashed(path, body))
                        self.assertEqual(any(self.WORD in line for line in lines), not private, lines)
                        self.assertEqual(any("private turn: ValueError at" in line and "brain.py:" in line for line in lines), private)

    def crashed(self, path, body):
        status, answer = self.request("POST", path, body=body)
        if path.endswith("jobs"):
            self.finished_job(json.loads(answer)["id"])

    def finished_job(self, job_id):
        for _ in range(500):
            if json.loads(self.request("GET", f"/v1/chat/jobs/{job_id}")[1])["status"] != "running":
                return
            time.sleep(0.02)
        self.fail("the chat job never finished")

    def test_a_private_background_task_logs_no_arguments(self):
        for source in (private_saves.TASK_SOURCE, "chat"):
            self.model.script = [calls("read_web_page", url=f"https://example.com/{self.WORD}")]
            with self.subTest(source=source), unittest.mock.patch.object(background_tasks.notify, "send"), self.native_runs():
                task = store.create_task(self.WORD, "look up tidal power", source)
                lines = self.lines(lambda: background_tasks.carry_out_claimed(task))
                self.assertTrue([line for line in lines if "tool read_web_page(" in line], lines)
                self.assertEqual(bool([line for line in lines if self.WORD in line]), source == "chat")

    def test_repaired_arguments_an_empty_reply_and_a_false_claim_are_not_quoted(self):
        def repair():
            agent_loop.repair_arguments("calculate", {"sum": {"expression": self.WORD}})

        def claim():
            with unittest.mock.patch.object(honesty, "false_claims", return_value=[{"text": f"I saved {self.WORD}."}]):
                honesty.be_honest(f"I saved {self.WORD}.", [], [])

        def empty():
            self.model.reply = f"<think>{self.WORD}</think>"
            outcome = {"status": "done", "answer": self.WORD, "tools_used": [], "raw": {}}
            with unittest.mock.patch.object(brain, "run_agent", return_value=outcome), \
                    unittest.mock.patch.object(brain, "tidy_answer", return_value=""):
                self.chat("what a lovely film that was", private=turn_limits.is_private())
        for act in (repair, claim, empty):
            for private in (True, False):
                with self.subTest(act=act.__name__, private=private), self.held(private):
                    self.assertEqual(any(self.WORD in line for line in self.lines(act)), not private)

    def test_a_question_worked_out_with_a_program_is_not_quoted(self):
        for printed in (("42", ""), ("", f"no {self.WORD}"), code_sandbox.RunnerUnavailable("down")):
            for private in (True, False):
                with self.subTest(printed=printed, private=private), self.held(private), \
                        unittest.mock.patch.object(working.code_sandbox, "is_on", return_value=True), \
                        unittest.mock.patch.object(working.question_kinds, "needs_exact_work", return_value=True), \
                        unittest.mock.patch.object(working, "printed_answer", side_effect=[printed] * working.MAX_TRIES):
                    lines = self.lines(lambda: working.work_out(self.WORD, lambda prompt: "```python\nprint(1)\n```"))
                    self.assertEqual(any(self.WORD in line for line in lines), not private, lines)

    def test_a_refused_tool_argument_is_not_quoted(self):
        for private in (True, False):
            with self.subTest(private=private), self.held(private), \
                    unittest.mock.patch.object(tool_sandbox, "argument_problem", return_value=f"no to {self.WORD}"):
                lines = self.lines(lambda: tool_sandbox.refusal("workspace__read_file", {"path": self.WORD}))
                self.assertEqual(any(self.WORD in line for line in lines), not private, lines)

    def test_a_held_send_from_a_private_turn_fails_without_its_words(self):
        def fails():
            raise ValueError(f"no such person: {self.WORD}")

        for private in (True, False):
            with self.subTest(private=private), unittest.mock.patch.object(held_actions.notify, "send"):
                holding = held_actions.Holding(Path(self.enterContext(tempfile.TemporaryDirectory())) / "held.json", start=lambda run, name: None)
                with self.held(private):
                    held = holding.hold("email_send", held_actions.SEND, "an email", fails, 0)
                held.runs_at, held.state = 0, held_actions.COUNTING
                lines = self.lines(lambda: holding.count_down(held))
                self.assertEqual(held.state, held_actions.FAILED)
                self.assertEqual(any(self.WORD in line for line in lines), not private, lines)

    def test_text_nobody_thought_of_is_hidden_and_plain_names_stay(self):
        given = (f"about {self.WORD}", [self.WORD], {"text": self.WORD}, "web_search", 3, None)
        with self.held(True):
            lines = self.lines(lambda: logging.getLogger("brain").info("%s %s %s %s %s %s", *given))
            named = self.lines(lambda: logging.getLogger("brain").info("%(said)s", {"said": f"about {self.WORD}"}))
            alone = self.lines(lambda: logging.getLogger("brain").info("%s", {"said": self.WORD}))
        hidden = turn_limits.PRIVATE_WORDS
        self.assertEqual(lines, [f"INFO:brain:{hidden} {hidden} {hidden} web_search 3 None"])
        self.assertEqual(named + alone, [f"INFO:brain:{hidden}"] * 2)

    def test_a_crash_message_with_a_percent_sign_stays_readable(self):
        def crash(message, *given):
            try:
                raise ValueError(self.WORD)
            except ValueError:
                logging.getLogger("brain").exception(message, *given)
        with self.held(True):
            lines = self.lines(lambda: crash("stopped at 50%")) + self.lines(lambda: crash("%(tool)s stopped", {"tool": "weather"}))
        self.assertEqual([line.split(" (private")[0] for line in lines], ["ERROR:brain:stopped at 50%", "ERROR:brain:weather stopped"])
        self.assertTrue(all("ValueError at test_private_saves.py" in line and self.WORD not in line for line in lines), lines)

    def test_the_brain_hides_private_words_from_the_start(self):
        self.assertIs(logging.getLogRecordFactory(), private_log.make_record)


class SendIt(unittest.TestCase):
    def test_the_request_behind_it_is_still_known(self):
        request = "add milk to my shopping list"
        chat = [{"role": "user", "content": request}, {"role": "assistant", "content": policy.approval_question("adding milk")}, {"role": "user", "content": "send it"}]
        self.assertEqual(private_saves.since_the_request([request, "send it"], chat), [request, "send it"])
        self.assertEqual(private_saves.request_behind_every_yes([request, "send it", "post it"]), request)


class EveryToolHasASide(unittest.TestCase):
    def registered(self, server):
        def registers(node):
            names = [called.func if isinstance(called, ast.Call) else called for called in node.decorator_list]
            return any((isinstance(name, ast.Name) and name.id == "tool") or (isinstance(name, ast.Attribute) and name.attr == "tool")
                       for name in names)
        tree = ast.parse((MCP / OUR_SERVERS[server]).read_text())
        return {node.name: {argument.arg for argument in node.args.args} for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and registers(node)}

    def every_tool(self):
        servers = {name.replace("-", "_") for name in json.loads((MCP / "tool-hub.json").read_text())["mcpServers"]}
        self.assertEqual(servers, {*OUR_SERVERS, *OTHER_SERVERS}, "a tool server is new: list its tools here")
        hub = {f"{server}__{name}" for server in OUR_SERVERS for name in self.registered(server)}
        hub |= {f"{server}__{name}" for server, names in OTHER_SERVERS.items() for name in names}
        return hub | set(NATIVE_TOOLS) | {"use_tools"}

    def test_every_tool_the_brain_can_offer_is_in_exactly_one_list(self):
        config, tools = json.loads(SHIPPED_CONFIG.read_text()), self.every_tool()
        self.assertGreater(len(tools), 130)
        patterns = [*config["always_tools"], *config["remote_tools"], *(name for group in config["tool_groups"].values() for name in group["tools"])]
        unmatched = [pattern for pattern in patterns if not any(policy.matches(tool, [pattern]) for tool in tools)]
        self.assertEqual(unmatched, [], "a shipped group names a tool this test doesn't know")
        free, asked = private_saves.KEEPS_NOTHING, set(private_saves.RUNS_WHEN_ASKED)
        self.assertEqual(sorted(tools - free - asked), [], "say in private_saves.py whether these keep something")
        self.assertEqual(sorted(free & asked), [])
        self.assertEqual(sorted((free | asked) - tools), [], "these tools are gone")

    def test_a_tool_that_keeps_nothing_has_no_switch_for_saving(self):
        taken = {name: set(tool["function"]["parameters"].get("properties", {})) for name, tool in NATIVE_TOOLS.items()}
        for server in OUR_SERVERS:
            taken |= {f"{server}__{name}": arguments for name, arguments in self.registered(server).items()}
        switches = {name: found for name in private_saves.KEEPS_NOTHING
                    if (found := [word for word in taken.get(name, ()) if re.search("save|store|keep|write|upload", word)])}
        self.assertEqual(switches, {})

    def test_every_kind_has_a_wording(self):
        for name, kinds in private_saves.RUNS_WHEN_ASKED.items():
            for kind in kinds:
                self.assertIn(kind, private_saves.plain_requests.REQUESTS, name)

    def test_only_a_private_turn_needs_a_request(self):
        for name in ("calculate", ADD, "somebody__new_tool"):
            self.assertFalse(private_saves.needs_a_request(name))
            with turn_limits.for_turn(turn_limits.Limits(private=True)):
                self.assertEqual(private_saves.needs_a_request(name), name != "calculate")

    def test_a_yes_counts_for_the_request_before_it(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertIsNone(private_saves.refusal("keep_add", ["save a note that Zoe moved", "yes"]))
            self.assertIsNotNone(private_saves.refusal("keep_add", [TOLD, "yes"]))
            self.assertIsNotNone(private_saves.refusal("keep_add", ["save a note that Zoe moved", "thanks, now Zoe is ill"]))
            self.assertIsNotNone(private_saves.refusal("keep_add", []))


if __name__ == "__main__":
    unittest.main()
