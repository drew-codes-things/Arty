import re
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import ScriptedWorld, reply_of, user  # noqa: E402

import agent_loop  # noqa: E402
import connections  # noqa: E402
import reply_rules  # noqa: E402
import room  # noqa: E402
import source_check  # noqa: E402
import steering  # noqa: E402
import weekly_recap  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

ASKED = "verify the garden rules with the newest version"
ROUNDS = 4


def search(number):
    return "research__web_search", {"query": f"garden rules {number}"}


class CountingModel:
    def __init__(self, reply, closing="The rules changed in May. I couldn't check the opening hours."):
        self.reply, self.closing, self.bodies = reply, closing, []

    def __call__(self, url, body=None, *args, **kwargs):
        if "PRIVACY CHECK" in str(body["messages"][-1]["content"]):
            return reply_of("{}")
        self.bodies.append({**body, "messages": list(body["messages"])})
        return reply_of(self.reply(len(self.bodies)) if body.get("tools") else self.closing)


class StepWorld(ScriptedWorld):
    def run_with(self, model, said=ASKED, config=None, **run):
        self.state = {"messages": [user(said)], "context": {}}
        with unittest.mock.patch.object(connections, "hub", self.hub), \
                unittest.mock.patch.object(connections, "http_json", side_effect=model):
            return agent_loop.run_agent({**self.config, "max_tool_rounds": ROUNDS, "background": {"max_rounds": ROUNDS}, **(config or {})},
                                        self.state, run=agent_loop.AgentRun(**run))


class TheLastRoundAnswers(StepWorld):
    def test_tools_go_away_before_the_last_round_and_the_answer_is_kept(self):
        model = CountingModel(search)
        outcome = self.run_with(model)
        self.assertEqual(outcome["answer"], model.closing)
        self.assertEqual(len(model.bodies), ROUNDS)
        self.assertEqual([bool(body.get("tools")) for body in model.bodies], [True] * (ROUNDS - 1) + [False])
        self.assertEqual(model.bodies[-1]["messages"][-1]["content"], steering.LAST_STEP_NOTE.format(request=ASKED))
        self.assertEqual(len(self.hub.calls), ROUNDS - 1)

    def test_long_pages_do_not_push_the_question_out(self):
        self.hub.results["research__web_search"] = "garden " * 2000
        model = CountingModel(search)
        self.run_with(model, config={"max_tool_rounds": 12})
        last = model.bodies[-1]["messages"]
        self.assertIn(ASKED, last[-1]["content"])
        self.assertIn("tool", [message["role"] for message in last])

    def test_a_background_job_keeps_its_work_too(self):
        model = CountingModel(search)
        outcome = self.run_with(model, background=True)
        self.assertEqual((outcome["status"], outcome["answer"]), ("done", model.closing))

    def test_an_answer_given_earlier_is_untouched(self):
        model = CountingModel(lambda number: search(number) if number == 1 else "All fine.")
        self.assertEqual(self.run_with(model)["answer"], "All fine.")
        self.assertEqual(len(model.bodies), 2)

    def test_code_names_what_was_searched_when_the_model_says_nothing(self):
        self.hub.results["fetch__fetch"] = "Error: the page didn't load"
        steps = {1: search(1), 2: ("fetch__fetch", {"url": "https://news.example.org/gardens"}), 3: search(3)}
        for closing in ("", search(9)):
            with self.subTest(closing=closing):
                answer = self.run_with(CountingModel(steps.get, closing=closing))["answer"]
                self.assertIn('"garden rules 1"', answer)
                self.assertIn('"garden rules 3"', answer)
                self.assertRegex(answer, r"couldn't read news\.example\.org")
                self.assertNotIn(agent_loop.TOO_MANY_STEPS_ANSWER, answer)
                self.assertTrue(weekly_recap.FAILED_ANSWER.search(answer))

    def test_code_does_not_say_it_used_a_tool_that_never_ran(self):
        steps = {1: search(1), 2: ("schedule_task", {"title": "x"}), 3: ("no_such_tool", {"a": 1})}
        answer = self.run_with(CountingModel(steps.get, closing=""))["answer"]
        self.assertIn('"garden rules 1"', answer)
        self.assertNotIn("used", answer.replace("I used all my steps", ""))
        self.assertNotIn("such tool", answer)
        self.assertNotIn("schedule", answer)

    def test_code_says_which_tool_did_not_work(self):
        self.hub.results["homelab__proxmox_status"] = "Error: no answer"
        steps = {1: ("homelab__proxmox_status", {}), 2: ("workspace__read_file", {"path": "a.txt"}), 3: search(3)}
        answer = self.run_with(CountingModel(steps.get, closing=""))["answer"]
        self.assertIn("used read file", answer)
        self.assertIn("tried without success proxmox status", answer)

    def test_a_refused_page_is_not_said_to_be_read(self):
        steps = {1: search(1), 2: ("fetch__fetch", {"url": "http://192.168.50.4/admin"}), 3: search(3)}
        with unittest.mock.patch.object(agent_loop.tool_sandbox, "refusal", side_effect=lambda name, arguments:
                                        "Refused: not allowed." if name == "fetch__fetch" else None):
            answer = self.run_with(CountingModel(steps.get, closing=""), said="read http://192.168.50.4/admin")["answer"]
        self.assertIn("couldn't read 192.168.50.4", answer)

    def test_words_at_the_start_of_a_result_do_not_make_it_a_call_that_never_ran(self):
        for text in ("Blocked drains: 5 fixes", "Refused: a novel about a visa", "Not done yet: a list of jobs", "Not run: the race that never was"):
            with self.subTest(text=text):
                self.hub.results.update({"research__web_search": text, "fetch__fetch": f"{text}. " + "Call a plumber. " * 20})
                page = "https://news.example.org/drains"
                steps = {1: search(1), 2: ("fetch__fetch", {"url": page}), 3: search(3)}
                answer = self.run_with(CountingModel(steps.get, closing=""), said=f"check the garden rules on {page}")["answer"]
                self.assertIn('searched for "garden rules 1"', answer)
                self.assertNotIn("couldn't read", answer)
                self.assertIn(f"**Sources:** {page}", answer)

    def test_the_mark_of_a_call_that_never_ran_is_not_sent_to_the_model(self):
        model = CountingModel({1: search(1), 2: ("no_such_tool", {"a": 1}), 3: search(3)}.get)
        self.run_with(model)
        self.assertEqual([agent_loop.never_ran(message) for message in self.state["messages"] if message["role"] == "tool"], [False, True, False])
        self.assertEqual([message for body in model.bodies for message in body["messages"] if agent_loop.never_ran(message)], [])

    def test_a_call_made_without_tools_is_never_run(self):
        self.run_with(CountingModel(search, closing=("workspace__run_command", {"command": "make deploy"})))
        self.assertEqual(self.hub.changes(), [])

    def test_a_single_round_still_uses_its_tools(self):
        answer = self.run_with(CountingModel(search), config={"max_tool_rounds": 1})["answer"]
        self.assertEqual(len(self.hub.calls), 1)
        self.assertIn('"garden rules 1"', answer)

    def test_a_room_keeps_its_canned_failure_so_nothing_is_posted(self):
        tools = frozenset({"research__web_search"})
        outcome = self.run_with(CountingModel(search, closing=""), room=True, allowed_tools=tools)
        self.assertEqual(outcome["answer"], agent_loop.TOO_MANY_STEPS_ANSWER)
        self.assertTrue(room.is_canned_failure(outcome["answer"]))

    def test_a_room_answers_from_what_it_found(self):
        model = CountingModel(search)
        outcome = self.run_with(model, room=True, allowed_tools=frozenset({"research__web_search"}))
        self.assertEqual(outcome["answer"], model.closing)

    def test_the_user_can_still_stop_before_the_last_round(self):
        model = CountingModel(search)
        real = agent_loop.end_if_the_user_stopped

        def stop_at_the_last(run):
            if len(model.bodies) == ROUNDS - 1:
                raise agent_loop.UserStopped()
            return real(run)
        with unittest.mock.patch.object(agent_loop, "end_if_the_user_stopped", side_effect=stop_at_the_last):
            outcome = self.run_with(model)
        self.assertEqual(outcome["answer"], agent_loop.USER_STOPPED_ANSWER)
        self.assertEqual(len(model.bodies), ROUNDS - 1)

    def test_running_out_of_time_still_ends_the_turn(self):
        outcome = self.run_with(CountingModel(search), is_interrupted=lambda: True)
        self.assertEqual(outcome["answer"], agent_loop.OUT_OF_TIME_ANSWER)


class TheSameCallAgain(StepWorld):
    def test_the_same_search_runs_once(self):
        model = CountingModel(lambda number: search(1) if number < 4 else "The rules changed.")
        outcome = self.run_with(model, config={"max_tool_rounds": 12})
        self.assertEqual(len(self.hub.calls), 1)
        self.assertEqual(outcome["answer"], "The rules changed.")

    def test_repeating_over_and_over_ends_in_an_answer(self):
        model = CountingModel(lambda number: search(1))
        outcome = self.run_with(model, config={"max_tool_rounds": 12})
        self.assertEqual(len(self.hub.calls), 1)
        self.assertLess(len(model.bodies), 8)
        self.assertEqual(outcome["answer"], model.closing)

    def test_the_order_of_the_arguments_does_not_matter(self):
        calls = {1: ("fetch__fetch", {"url": "https://news.example.org/a", "start_index": 1}),
                 2: ("fetch__fetch", {"start_index": 1, "url": "https://news.example.org/a"})}
        self.run_with(CountingModel(lambda number: calls.get(number, "Done.")), said="read https://news.example.org/a")
        self.assertEqual(len(self.hub.calls), 1)

    def test_a_failed_call_may_be_tried_once_more(self):
        self.hub.results["research__web_search"] = "Error: try again"
        self.run_with(CountingModel(lambda number: search(1)), config={"max_tool_rounds": 12})
        self.assertEqual(len(self.hub.calls), 2)

    def test_a_call_that_never_ran_may_be_tried_once_more(self):
        self.hub.results["research__web_search"] = agent_loop.tool_sandbox.refused_text("research__web_search", "allows no such address")
        self.run_with(CountingModel(lambda number: search(1)), config={"max_tool_rounds": 12})
        self.assertEqual(len(self.hub.calls), 2)

    def test_only_another_call_that_worked_starts_the_count_of_repeats_again(self):
        repeated, other = ("research__web_search", {"query": "a"}), ("research__web_search", {"query": "b"})
        for between, has_failed, ends in ((other, False, False), (other, True, True), (repeated, False, True)):
            with self.subTest(between=between, has_failed=has_failed):
                made = agent_loop.repeated_calls.CallsMade()
                made.note(*repeated, False)
                self.assertEqual([made.is_a_repeat(*repeated) for _ in range(2)], [True, True])
                self.assertFalse(made.has_repeated_too_often())
                made.note(*between, has_failed)
                self.assertTrue(made.is_a_repeat(*repeated))
                self.assertEqual(made.has_repeated_too_often(), ends)

    def test_looking_again_after_a_change_is_not_a_repeat(self):
        reading = ("workspace__read_file", {"path": "~/notes.txt"})
        steps = [reading, ("workspace__browser_press", {"keys": "Tab"}), reading]
        self.run_with(CountingModel(lambda number: steps[number - 1] if number <= 3 else "Done."), config={"max_tool_rounds": 12})
        self.assertEqual([name for name, _ in self.hub.calls].count("workspace__read_file"), 2)

    def test_pressing_the_same_key_again_is_not_a_repeat(self):
        press = ("workspace__browser_press", {"keys": "Tab"})
        self.run_with(CountingModel(lambda number: press if number <= 3 else "Done."), config={"max_tool_rounds": 12})
        self.assertEqual([name for name, _ in self.hub.calls].count("workspace__browser_press"), 3)

    def test_the_same_change_twice_in_a_row_runs_once(self):
        upload = ("homelab__nextcloud_upload", {"path": "a.txt"})
        self.run_with(CountingModel(lambda number: upload if number <= 2 else "Done."),
                      config={"max_tool_rounds": 12, "approval": {}})
        self.assertEqual(self.hub.changes(), [upload])

    def test_a_status_can_be_watched_a_few_times(self):
        status = ("homelab__proxmox_status", {})
        self.run_with(CountingModel(lambda number: status), config={"max_tool_rounds": 12})
        self.assertEqual(len(self.hub.calls), 3)

    def test_scattered_repeats_do_not_end_a_job_early(self):
        steps = [search(1), search(2), search(1), search(3), search(1), search(4), search(1), search(5), search(1), search(6)]
        model = CountingModel(lambda number: steps[number - 1] if number <= len(steps) else "The rules changed.")
        outcome = self.run_with(model, config={"max_tool_rounds": 14})
        self.assertEqual(outcome["answer"], "The rules changed.")
        self.assertEqual([arguments["query"][-1] for _, arguments in self.hub.calls], list("123456"))

    def test_repeats_with_only_failures_between_them_still_end_the_job(self):
        self.hub.results["fetch__fetch"] = "Error: the page didn't load"
        pages = [("fetch__fetch", {"url": f"https://news.example.org/{number}"}) for number in range(9)]
        model = CountingModel(lambda number: search(1) if number % 2 else pages[number // 2])
        outcome = self.run_with(model, config={"max_tool_rounds": 14}, said="read " + " ".join(page["url"] for _, page in pages))
        self.assertTrue(outcome["answer"].startswith(model.closing))
        self.assertLess(len(model.bodies), 10)

    def test_a_status_that_moves_on_can_be_watched_to_the_end(self):
        states, status = iter(range(100)), ("homelab__proxmox_status", {})
        real = self.hub.call

        def moving(name, arguments, limit=8000):
            real(name, arguments, limit)
            return f"backup at {next(states)}%"
        with unittest.mock.patch.object(self.hub, "call", side_effect=moving):
            model = CountingModel(lambda number: status if number <= 9 else "The backup is done.")
            outcome = self.run_with(model, config={"max_tool_rounds": 14})
        self.assertEqual((outcome["answer"], len(self.hub.calls)), ("The backup is done.", 9))

    def test_a_status_can_be_looked_at_between_other_steps(self):
        status = ("homelab__proxmox_status", {})
        model = CountingModel(lambda number: "Done." if number > 10 else status if number % 2 else search(number))
        self.run_with(model, config={"max_tool_rounds": 14})
        self.assertEqual([name for name, _ in self.hub.calls].count("homelab__proxmox_status"), 5)

    def test_a_call_that_needs_an_ok_asks_again_and_is_not_taken_for_a_repeat(self):
        command = ("workspace__run_command", {"command": "make deploy"})
        steps = [("workspace__read_file", {"path": "~/notes.txt"}), search(1), command]
        with unittest.mock.patch.object(agent_loop.repeated_calls.CallsMade, "is_a_repeat", lambda made, name, arguments: name == command[0]):
            outcome = self.run_with(CountingModel(lambda number: steps[number - 1] if number <= 3 else "Done."), config={"max_tool_rounds": 12})
        self.assertIn("I need your OK: running `make deploy`", outcome["answer"])
        self.assertEqual(self.hub.changes(), [])

    def test_a_repeat_is_not_counted_as_something_done(self):
        repeated = {"role": "tool", "tool_name": "homelab__nextcloud_upload", "content": agent_loop.repeated_calls.ALREADY_MADE}
        self.assertFalse(agent_loop.acted(repeated))


class AFailedPageIsNeverASource(StepWorld):
    page = "https://news.example.org/gardens"

    def footer_after(self, times, result):
        self.hub.results["fetch__fetch"] = result
        model = CountingModel(lambda number: ("fetch__fetch", {"url": self.page}) if number <= times else "The rules changed in May.")
        return self.run_with(model, said=f"check the garden rules on {self.page}", config={"max_tool_rounds": 14})["answer"]

    def test_however_often_it_is_tried(self):
        for times in (1, 2, 3, 4):
            with self.subTest(times=times):
                answer = self.footer_after(times, "Error: the page didn't load")
                self.assertNotIn("**Sources:**", answer)
                self.assertIn(f"**Couldn't check:** {self.page}", answer)

    def test_a_page_read_once_and_asked_for_again_stays_one_source(self):
        answer = self.footer_after(3, "The rules changed in May. " * 20)
        self.assertIn(f"**Sources:** {self.page}", answer)
        self.assertNotIn("Couldn't check", answer)

    def test_a_page_that_was_never_opened_is_no_source(self):
        call = {"function": {"name": "fetch__fetch", "arguments": {"url": self.page}}}
        for not_run, is_read in ((True, False), (False, True)):
            with self.subTest(not_run=not_run):
                result = {"role": "tool", "tool_name": "fetch__fetch", "content": "The rules changed in May. " * 20, reply_rules.NOT_RUN: not_run}
                messages = [user("check"), {"role": "assistant", "content": "", "tool_calls": [call]}, result]
                self.assertEqual([source.read for source in source_check.from_messages(messages)], [is_read])

    def test_every_refusal_of_the_tool_layer_is_marked(self):
        own = reply_rules.NotRun("any words")
        native = next(name for name in agent_loop.NATIVE_TOOLS if name not in agent_loop.known_tools.ONLY_READS)
        for name, result, expected in (("fetch__fetch", own, True), ("fetch__fetch", agent_loop.PRIVATE_CALL_NOT_RUN, True),
                                       ("fetch__fetch", agent_loop.tool_sandbox.refused_text("fetch__fetch", "x"), True), (native, "Not done: x", True),
                                       ("fetch__fetch", "Not done: x", False), ("workspace__run_command", "Not done: x", False)):
            with self.subTest(name=name, result=result):
                self.assertEqual(agent_loop.was_not_run(name, result), expected)


class TheNotes(unittest.TestCase):
    def test_the_repeat_note_is_not_read_as_a_failure(self):
        self.assertFalse(agent_loop.did_not_work(agent_loop.repeated_calls.ALREADY_MADE))
        self.assertIsNone(re.search(r"[\u2014]", steering.LAST_STEP_NOTE + agent_loop.repeated_calls.ALREADY_MADE))


if __name__ == "__main__":
    unittest.main()
