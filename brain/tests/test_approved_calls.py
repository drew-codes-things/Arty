import os
import sys
import unittest
import unittest.mock
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import scripted_world  # noqa: E402
from scripted_world import ScriptedWorld, policy  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import auto_ask  # noqa: E402
import background_tasks  # noqa: E402
import connections  # noqa: E402
import memory_evidence  # noqa: E402
import memory_guard  # noqa: E402
import model_levels  # noqa: E402
import outbound_watch  # noqa: E402
import private_saves  # noqa: E402
import reply_rules  # noqa: E402
import store  # noqa: E402
import tool_sandbox  # noqa: E402

SNAPSHOT = "homelab__snapshot_desktop"
WRITE = ("workspace__write_file", {"path": "~/projects/a.txt", "content": "hello"})
ADD_LIST = ("list_add", {"list": "shopping", "items": "milk"})
JAZZ = ("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Likes jazz"]}]})
PASSWORD = "The wifi password is hunter2-made-up"
SAVES_A_PASSWORD = ("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": [PASSWORD]}]})
MAKES_A_PASSWORD = ("memory__create_entities", {"entities": [{"name": "Wifi", "entityType": "thing", "observations": [PASSWORD]}]})
DELETES_THE_OWNERS_WORDS = ("memory__delete_observations", {"deletions": [{"entityName": "Robin", "observations": ["Lives in Leeds"]}]})
READS_THE_ROUTER = ("fetch__fetch", {"url": "http://192.168.1.1/admin"})
UPLOADS_A_KEY = ("workspace__browser_upload", {"path": "~/.ssh/id_ed25519"})
WRITES_OUTSIDE = ("workspace__write_file", {"path": "/etc/passwd", "content": "x"})
REFUSED = {"a private address": READS_THE_ROUTER, "a private file": UPLOADS_A_KEY, "the sandbox": WRITES_OUTSIDE}
CHECKS = ((agent_loop, "home_network_fetch"), (tool_sandbox, "refusal"), (agent_loop, "private_upload"), (agent_loop, "snapshot_before_desktop_work"),
          (agent_loop, "call_hub_tool"), (memory_guard, "checked"), (outbound_watch, "for_tool"))


class Ran(NamedTuple):
    way: str
    result: dict
    calls: list
    native: list


class JobWorld(ScriptedWorld):
    def setUp(self):
        super().setUp()
        self.config["background"] = {"snapshot_before_desktop_work": True}
        for name in (SNAPSHOT, WRITE[0], UPLOADS_A_KEY[0], JAZZ[0], MAKES_A_PASSWORD[0], DELETES_THE_OWNERS_WORDS[0]):
            self.hub.routes[name] = "x"
        self.hub.lists()
        self.told = []
        self.patch(background_tasks.notify, "send", lambda title, message, *rest, **kinds: self.told.append((title, message)))
        self.patch(background_tasks, "archive_turn", lambda *turn: None)
        self.patch(model_levels, "is_proven", lambda model: self.is_proven)
        self.is_proven = True

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def process(self, task_id, *steps):
        with self.with_model(steps):
            background_tasks.process_task(store.get_task(task_id))
        return store.get_task(task_id)

    def task(self, source="chat", schedule_id=None):
        return store.create_task("Tidy", "tidy up", source, schedule_id=schedule_id)["id"]

    def without_a_question(self, call, source="chat"):
        self.is_proven = True
        with unittest.mock.patch.object(auto_ask, "is_beyond_a_job", lambda *given: False):
            return self.result_of(self.process(self.task(source), call, "Finished."), call)

    def after_a_yes(self, call, source="chat"):
        self.is_proven = False
        task_id = self.task(source)
        waiting = {"kind": "approval", "message": policy.unproven_reason(*call, {}), "call": {"name": call[0], "arguments": call[1]}}
        history = {"messages": [{"role": "user", "content": "tidy up"}], "context": {}}
        if call[0] in policy.PAGE_ACTIONS:
            policy.remember_listing(history["context"], self.hub.results[scripted_world.LISTED])
        allow_cards.hold_task_on_card(task_id, waiting, status="waiting", history=history)
        self.assertEqual(background_tasks.decide_task(task_id, "approve")[0], 200)
        return self.result_of(self.process(task_id, "Finished."), call)

    def result_of(self, task, call):
        return next(message for message in task["history"]["messages"] if message.get("role") == "tool" and message["tool_name"] == call[0])

    def both_ways(self, call, source="chat"):
        ran = []
        for way in (self.without_a_question, self.after_a_yes):
            self.hub.calls, self.native = [], []
            ran.append(Ran(way.__name__, way(call, source), self.hub.calls, self.native))
        return ran


class EveryCheckOfTheNormalWay(JobWorld):
    def test_a_password_is_never_saved(self):
        for call in (SAVES_A_PASSWORD, MAKES_A_PASSWORD):
            for ran in self.both_ways(call):
                with self.subTest(way=ran.way, call=call[0]):
                    self.assertIn("never keeps passwords", ran.result["content"])
                    self.assertNotIn(PASSWORD, str(ran.calls))

    def test_a_plain_fact_is_still_saved(self):
        for ran in self.both_ways(JAZZ):
            with self.subTest(way=ran.way):
                self.assertIn("done", ran.result["content"])
                self.assertEqual(ran.calls, [JAZZ])

    def test_what_the_owner_said_is_not_deleted_on_the_word_of_a_page(self):
        self.patch(memory_evidence, "is_owner_held", lambda records, name, fact: True)
        self.patch(agent_loop, "has_read_outside_before_memory", lambda turn: True)
        for ran in self.both_ways(DELETES_THE_OWNERS_WORDS):
            with self.subTest(way=ran.way):
                self.assertIn("Not deleted", ran.result["content"])
                self.assertEqual(ran.calls, [])

    def test_the_desktop_is_saved_once_before_the_job_touches_it(self):
        for ran in self.both_ways(WRITE):
            with self.subTest(way=ran.way):
                self.assertEqual([name for name, _ in ran.calls], [SNAPSHOT, WRITE[0]])
        self.assertEqual([task["snapshot_taken"] for task in store.list_tasks()], [1, 1])

    def test_a_refused_call_never_leaves_and_counts_as_not_run(self):
        for check, call in REFUSED.items():
            for ran in self.both_ways(call):
                with self.subTest(way=ran.way, check=check):
                    self.assertIn("Refused:", ran.result["content"])
                    self.assertTrue(ran.result.get("not_run"))
                    self.assertNotIn(call[0], [name for name, _ in ran.calls])

    def test_a_job_of_a_private_chat_changes_nothing(self):
        for call in (WRITE, ADD_LIST):
            for ran in self.both_ways(call, private_saves.TASK_SOURCE):
                with self.subTest(way=ran.way, call=call[0]):
                    self.assertIn(private_saves.NOT_ASKED, ran.result["content"])
                    self.assertEqual((ran.calls, ran.native), ([], []))

    def test_a_tool_the_owner_took_away_while_the_card_was_open_does_not_run(self):
        self.config["hidden_tools"] = [WRITE[0]]
        self.assertIn(agent_loop.HIDDEN_TOOL_RESULT, self.after_a_yes(WRITE)["content"])
        self.assertEqual(self.hub.calls, [])
        self.assertIn("done", self.after_a_yes(WRITE, store.SELF_HEAL_SOURCE)["content"])

    def test_an_approved_plugin_call_tells_the_owner_why_a_job_cannot_run_it(self):
        why = "I couldn't run that: a plugin only runs in your own chat, never in a background job, so ask me for it there."
        ran = self.after_a_yes(("plugin__dice_roller__roll", {"sides": 6}))
        self.assertIn(why, ran["content"])
        self.assertIn(reply_rules.FAILED_NOTE.strip(), ran["content"])
        self.assertTrue(ran.get("not_run"))
        self.assertIn(("Arty: a plugin was not run", f"Tidy\n\n{why}"), self.told)
        self.assertEqual((self.hub.calls, self.native), ([], []))

    def test_both_ways_walk_through_the_same_checks(self):
        walked = set()
        for module, name in CHECKS:
            real = getattr(module, name)
            self.patch(module, name, lambda *args, _name=name, _real=real, **named: walked.add(_name) or _real(*args, **named))
        self.patch(private_saves, "needs_a_request", lambda name, task=None: walked.add("refusal of a private chat") or False)
        for call in (WRITE, JAZZ):
            seen = []
            for way in (self.without_a_question, self.after_a_yes):
                walked.clear()
                way(call)
                seen.append(set(walked))
            with self.subTest(call=call[0]):
                self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[1], {name for _, name in CHECKS} | {"refusal of a private chat"})


class ACallThatFails(JobWorld):
    def failed_both_ways(self, call):
        for way in (self.without_a_question, self.after_a_yes):
            told = way(call)["content"]
            yield way.__name__, told, store.list_tasks()[0]["history"]["context"]["failed"]

    def test_the_model_hears_that_it_failed_and_the_failure_is_recorded(self):
        self.hub.results[WRITE[0]] = "tool error: the disk is full"
        for way, told, failed in self.failed_both_ways(WRITE):
            with self.subTest(way=way):
                self.assertIn(reply_rules.FAILED_NOTE.strip(), told)
                self.assertEqual([list(entry) for entry in failed], [[WRITE[0], "tool error: the disk is full"]])

    def test_a_call_that_worked_gets_neither(self):
        for way, told, failed in self.failed_both_ways(WRITE):
            with self.subTest(way=way):
                self.assertNotIn(reply_rules.FAILED_NOTE.strip(), told)
                self.assertEqual(failed, [])

    def test_one_that_broke_off_is_recorded_too_and_what_failed_is_told_once(self):
        def breaks_off(name, arguments, limit=8000):
            if name == WRITE[0]:
                raise OSError("the desktop is gone")
            return "done"
        self.hub.call = breaks_off
        result = self.after_a_yes(WRITE)
        self.assertIn(reply_rules.FAILED_NOTE.strip(), result["content"])
        history = store.list_tasks()[0]["history"]
        self.assertEqual([entry[0] for entry in history["context"]["failed"]], [WRITE[0]])
        self.with_model(["Finished."])
        agent_loop.start_turn(dict(self.config), history, agent_loop.AgentRun(background=True))
        self.assertEqual(history["context"]["failed"], [])


class CardsOfAJob(JobWorld):
    def setUp(self):
        super().setUp()
        self.is_proven = False

    def test_a_job_that_runs_again_leaves_one_open_card_for_the_same_call(self):
        first, second, other_call = (self.task(store.SCHEDULED_SOURCE, schedule_id=7) for _ in range(3))
        other_job = self.task(store.SCHEDULED_SOURCE, schedule_id=8)
        self.assertEqual(self.process(first, WRITE)["status"], "waiting")
        self.assertEqual(self.process(second, WRITE)["status"], "cancelled")
        self.assertIn(f"task #{first}", store.get_task(second)["result"])
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.process(other_call, ADD_LIST)["status"], "waiting")
        self.assertEqual(self.process(other_job, WRITE)["status"], "waiting")
        self.assertEqual(len(self.told), 3)
        background_tasks.decide_task(first, "deny")
        self.process(first, "Finished.")
        self.assertEqual(self.process(self.task(store.SCHEDULED_SOURCE, schedule_id=7), WRITE)["status"], "waiting")

    def test_another_call_of_the_same_tool_gets_its_own_card(self):
        for path in ("~/projects/a.txt", "~/projects/b.txt"):
            with self.subTest(path=path):
                task_id = self.task(store.SCHEDULED_SOURCE, schedule_id=7)
                self.assertEqual(self.process(task_id, (WRITE[0], {**WRITE[1], "path": path}))["status"], "waiting")
        self.assertEqual(len(self.told), 2)

    def test_two_jobs_the_owner_started_each_keep_their_card(self):
        for _ in range(2):
            self.assertEqual(self.process(self.task(), WRITE)["status"], "waiting")

    def test_after_a_yes_the_job_hears_which_calls_of_the_step_did_not_run(self):
        task_id = self.task()
        self.process(task_id, [WRITE, JAZZ, ADD_LIST])
        background_tasks.decide_task(task_id, "approve")
        results = [(message["tool_name"], message["content"]) for message in self.process(task_id, "Finished.")["history"]["messages"]
                   if message.get("role") == "tool"]
        self.assertEqual([name for name, _ in results], [WRITE[0], JAZZ[0], ADD_LIST[0]])
        self.assertEqual([content for _, content in results[1:]], [background_tasks.NOT_RUN_WHILE_ASKING] * 2)


if __name__ == "__main__":
    unittest.main()
