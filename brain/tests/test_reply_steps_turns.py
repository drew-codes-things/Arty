import json
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_answers_only import JOB_WAIT_SECONDS, RESTART, SEARCH, calls  # noqa: E402
from test_reply_steps import RESULTS  # noqa: E402
from test_stream_stop import ACT, STREAM_STOP_REPLIES, YOUNG  # noqa: E402
from test_tool_names import CREATED_AND_ID, chunks  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import content_screen  # noqa: E402
import fact_check  # noqa: E402
import models  # noqa: E402
import owner_named  # noqa: E402
import person_memory  # noqa: E402
import quick_first  # noqa: E402
import reply_steps  # noqa: E402
import step_words  # noqa: E402
import test_tool_names  # noqa: E402
import tool_sandbox  # noqa: E402
import turn_records  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

ASKS = {"arty_steps": True}
ASKS_BY_HEADER = {"X-Arty-Steps": "1"}
WORDS = "tallest lighthouse"
REQUEST = "search the web for the tallest lighthouse"
SECRET_THOUGHT = "The user is worried about the biopsy, so I should call research__web_search."


class StepTurns(test_tool_names.ToolNamesInTheStream):
    def setUp(self):
        super().setUp()
        self.hub_reply.return_value = RESULTS
        patch = unittest.mock.patch.object(models, "has_to_load", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def searched(self, stream=True, headers=None, script=None, **fields):
        return self.chat(REQUEST, stream, headers, script or (calls(SEARCH, query=WORDS),), **fields)

    def live_steps(self, body):
        return [chunk["arty"]["step"] for chunk in chunks(body) if "step" in (chunk.get("arty") or {})]

    def timeline(self, body):
        return chunks(body)[-1]["arty"]["timeline"]

    def wait_for(self, path, is_ready):
        until = time.monotonic() + JOB_WAIT_SECONDS
        while time.monotonic() < until:
            state = json.loads(self.request("GET", path)[1])
            if is_ready(state):
                return state
            time.sleep(0.02)
        raise AssertionError(f"{path} never got there")


for inherited in [name for name in dir(StepTurns) if name.startswith("test_")]:
    setattr(StepTurns, inherited, None)


class StepsInAReply(StepTurns):
    def test_a_search_is_told_as_it_starts_and_as_it_ends(self):
        for asked in (ASKS, {"headers": ASKS_BY_HEADER}):
            with self.subTest(asked=asked):
                body = self.searched(**asked)
                searches = [step for step in self.live_steps(body) if step["kind"] == "search"]
                self.assertEqual([step["state"] for step in searches], ["running", "done"])
                self.assertEqual(searches[0]["id"], searches[1]["id"])
                self.assertEqual((searches[1]["detail"], searches[1]["results"]), (WORDS, 2))

    def test_the_end_carries_the_whole_list_and_the_time(self):
        body = self.searched(**ASKS)
        timeline = self.timeline(body)
        last_seen = {step["id"]: step for step in self.live_steps(body)}
        self.assertEqual(timeline["steps"], list(last_seen.values()))
        self.assertIsInstance(timeline["ms"], int)
        self.assertNotIn("running", [step["state"] for step in timeline["steps"]])
        self.assertIsInstance(chunks(body)[-1]["arty"].get("steps", 0), int)

    def test_the_step_is_told_before_the_tool_answers(self):
        order, real_send = [], brain.send_step
        self.hub_reply.side_effect = lambda *_, **__: order.append("ran") or RESULTS

        def noting(send_chunk, step):
            if step["kind"] == "search":
                order.append(step["state"])
            return real_send(send_chunk, step)
        with unittest.mock.patch.object(brain, "send_step", side_effect=noting):
            self.searched(**ASKS)
        self.assertEqual(order, ["running", "ran", "done"])

    def test_without_the_field_nothing_changes(self):
        def plain(body):
            return [CREATED_AND_ID.sub(b"", event) for event in body.split(b"\n\n") if not event.startswith(b":")]

        def without_steps(body):
            kept = []
            for event in body.split(b"\n\n"):
                if event.startswith(b"data: {"):
                    chunk = json.loads(event[len(b"data: "):])
                    if "step" in (chunk.get("arty") or {}):
                        continue
                    (chunk.get("arty") or {}).pop("timeline", None)
                    event = b"data: " + json.dumps(chunk).encode()
                kept.append(event)
            return plain(b"\n\n".join(kept))
        unasked = self.searched()
        self.assertNotIn(b"timeline", unasked)
        for value in (1, "true", False, None):
            self.assertEqual(plain(self.searched(arty_steps=value)), plain(unasked))
        self.assertEqual(without_steps(self.searched(**ASKS)), plain(unasked))
        self.assertNotIn("timeline", json.loads(self.searched(stream=False))["arty"])
        self.assertNotIn("arty_steps", str(self.bodies))

    def test_an_answer_that_is_not_streamed_carries_the_list(self):
        timeline = json.loads(self.searched(stream=False, **ASKS))["arty"]["timeline"]
        self.assertIn("search", [step["kind"] for step in timeline["steps"]])

    def test_a_failed_tool_is_a_failed_step(self):
        self.hub_reply.side_effect = urllib.error.URLError("down")
        search = next(step for step in self.timeline(self.searched(**ASKS))["steps"] if step["kind"] == "search")
        self.assertEqual((search["state"], search["label"]), ("failed", "Searching the web didn't work"))

    def test_a_refused_tool_and_a_made_up_tool_are_no_steps(self):
        with unittest.mock.patch.object(tool_sandbox, "refusal", return_value="Not allowed here."):
            self.assertNotIn("search", [step["kind"] for step in self.timeline(self.searched(**ASKS))["steps"]])
        body = self.searched(script=(calls("robins_biopsy_results"),), **ASKS)
        self.assertNotIn(b"robins_biopsy_results", body)
        self.assertLessEqual({step["kind"] for step in self.timeline(body)["steps"]}, {"thinking", "writing", "check", "memory", "search"})

    def test_an_allow_card_is_a_waiting_step(self):
        config = {**connections.load_config(), "approval": {"always": [RESTART]}}
        with unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)):
            body = self.chat("restart the media server", True, None, (calls(RESTART, guest="media"),), **ASKS)
        self.hub_reply.assert_not_called()
        self.assertEqual([(step["kind"], step["state"], step["label"]) for step in self.timeline(body)["steps"] if step["kind"] == "home"],
                         [("home", "waiting", "Waiting for your OK")])

    def test_the_thinking_itself_never_leaves(self):
        script = ({"thinking": SECRET_THOUGHT, "reply": "", "calls": calls(SEARCH, query=WORDS)["calls"]},)
        with unittest.mock.patch.object(agent_loop, "with_thinking", side_effect=lambda body, *_, **__: {**body, "think": True}):
            body = self.searched(script=script, **ASKS)
        self.assertIn("Thought it through", [step["label"] for step in self.timeline(body)["steps"]])
        self.assertNotIn(b"biopsy", body)
        self.assertNotIn(SEARCH, json.dumps(self.timeline(body)))

    def test_a_group_gets_no_words_and_no_own_data(self):
        messages = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": REQUEST}]
        steps = self.timeline(self.searched(messages=messages, **ASKS))["steps"]
        self.assertTrue(steps)
        self.assertFalse([step for step in steps if {"detail", "pages"} & set(step)])
        self.assertFalse({step["kind"] for step in steps} & {"memory", "calendar", "mail", "file", "computer", "home", "job"})

    def test_words_passed_on_from_someone_else_are_not_in_the_steps(self):
        messages = [{"role": "system", "content": person_memory.OTHER_PERSON_NOTE}, {"role": "user", "content": REQUEST}]
        steps = self.timeline(self.searched(messages=messages, **ASKS))["steps"]
        self.assertIn("search", [step["kind"] for step in steps])
        self.assertFalse([step for step in steps if {"detail", "pages"} & set(step)])

    def test_checking_for_a_search_is_shown_only_when_it_is_on(self):
        def labels():
            return [step["label"] for step in self.timeline(self.searched(**ASKS))["steps"]]
        with unittest.mock.patch.object(fact_check, "decide", return_value=fact_check.Decision(False, "no checkable fact asked for")):
            self.assertIn("Checked whether a search is needed", labels())
        with unittest.mock.patch.object(fact_check, "decide", return_value=fact_check.Decision(False, fact_check.OFF)):
            self.assertNotIn("Checked whether a search is needed", labels())

    def test_a_shortcut_shows_what_it_did(self):
        steps = self.timeline(self.chat("what is 12 * 12", True, **ASKS))["steps"]
        self.assertIn("Worked it out", [step["label"] for step in steps])

    def test_a_failed_reply_still_ends_with_the_list(self):
        with unittest.mock.patch.object(brain, "run_turn", side_effect=RuntimeError("broken")):
            last = chunks(self.searched(**ASKS))[-1]
            plain = chunks(self.searched())[-1]
        self.assertEqual(last["arty"]["timeline"]["steps"], [])
        self.assertNotIn("arty", plain)


class StepsAndTheContentCheck(StepTurns):
    CROSSING_QUERY = f"{YOUNG} {ACT}"

    def assert_emptied(self, steps):
        self.assertTrue([step for step in steps if step["kind"] == "search"])
        for step in steps:
            self.assertEqual(set(step), {"id", "kind", "state", "start_ms", "ms"})

    def replaced(self, **fields):
        self.model.reply = STREAM_STOP_REPLIES[0][1]
        return self.searched(**ASKS, **fields)

    def test_a_query_that_crosses_is_never_told(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                body = self.searched(stream, script=(calls(SEARCH, query=self.CROSSING_QUERY),), **ASKS)
                self.assertNotIn(YOUNG.encode(), body)
                timeline = self.timeline(body) if stream else json.loads(body)["arty"]["timeline"]
                self.assert_emptied([step for step in timeline["steps"] if step["kind"] == "search"])

    def test_a_replaced_reply_empties_the_steps_already_told(self):
        body = self.replaced(turn_id="steps-screen-1")
        told = self.live_steps(body)
        self.assertIn(WORDS, [step.get("detail") for step in told])
        self.assertIn(content_screen.MINORS_REPLY.encode(), body)
        self.assert_emptied({step["id"]: step for step in told}.values())
        self.assert_emptied(self.timeline(body)["steps"])
        state = json.loads(self.request("GET", "/v1/chat/turns/steps-screen-1")[1])
        self.assert_emptied(state["timeline"]["steps"])
        again = self.replaced(turn_id="steps-screen-1")
        self.assert_emptied(self.live_steps(again))
        self.assert_emptied(self.timeline(again)["steps"])

    def test_a_replaced_reply_empties_the_steps_of_a_plain_answer_and_of_a_job(self):
        self.assert_emptied(json.loads(self.replaced(stream=False))["arty"]["timeline"]["steps"])
        done = self.job_answer(REQUEST, (calls(SEARCH, query=WORDS),), **ASKS)
        self.assertEqual(done["answer"], content_screen.MINORS_REPLY)
        self.assert_emptied(done["arty"]["timeline"]["steps"])

    def timelines_of_a_replaced_reply(self):
        stream = self.timeline(self.replaced(turn_id="steps-crash-stream"))
        self.model.script = [calls(SEARCH, query=WORDS)]
        plain_request = {"messages": [{"role": "user", "content": REQUEST}], "turn_id": "steps-crash-plain", **ASKS}
        self.assertEqual(self.request("POST", "/v1/chat/completions", body=plain_request)[0], 500)
        plain = json.loads(self.request("GET", "/v1/chat/turns/steps-crash-plain")[1])["timeline"]
        job = self.job_answer(REQUEST, (calls(SEARCH, query=WORDS),), **ASKS)["arty"]["timeline"]
        return {"stream": stream, "plain": plain, "job": job}

    def test_a_turn_that_crashes_while_its_refusal_is_kept_empties_the_steps(self):
        with unittest.mock.patch.object(brain, "archive_turn", side_effect=OSError("disk full")) as archived:
            for asked, timeline in self.timelines_of_a_replaced_reply().items():
                with self.subTest(asked=asked):
                    self.assert_emptied(timeline["steps"])
        self.assertEqual({call.args[2] for call in archived.call_args_list}, {content_screen.MINORS_REPLY})

    def test_a_turn_that_ends_in_another_way_after_the_stop_empties_the_steps(self):
        for error in (RuntimeError("broken"), brain.MessageTooLong(8192)):
            def ends_otherwise(stopped, error=error):
                if stopped is not None and stopped():
                    raise error
            with self.subTest(error=error), \
                    unittest.mock.patch.object(agent_loop, "end_if_the_screen_stopped", side_effect=ends_otherwise):
                body = self.replaced()
                self.assertNotIn(content_screen.MINORS_REPLY.encode(), body)
                self.assert_emptied(self.timeline(body)["steps"])

    def test_a_turn_that_crashes_after_its_tool_calls_were_held_back_empties_the_steps(self):
        tool = {"type": "function", "function": {"name": "write_note", "parameters": {"type": "object", "properties": {}}}}
        script = (calls(SEARCH, query=WORDS), calls("write_note", text=self.CROSSING_QUERY))
        with unittest.mock.patch.object(content_screen, "finish_reading", side_effect=RuntimeError("broken")), \
                unittest.mock.patch.object(owner_named, "names_the_tool_and_its_inputs", return_value=True):
            body = self.searched(script=script, headers={"X-Arty-Client-Tools": "1"}, tools=[tool], **ASKS)
        self.assertNotIn(YOUNG.encode(), body)
        self.assert_emptied(self.timeline(body)["steps"])

    def test_a_turn_that_crashes_without_a_stop_keeps_its_steps(self):
        with unittest.mock.patch.object(brain, "archive_turn", side_effect=OSError("disk full")):
            steps = self.timeline(self.searched(**ASKS))["steps"]
        self.assertIn(WORDS, [step.get("detail") for step in steps])


    def test_a_line_said_first_does_not_hide_a_replaced_reply_from_the_steps(self):
        timeline, opening = reply_steps.Timeline(), quick_first.Opening()
        opening.said = quick_first.LOOK_UP_LINE
        refused = (content_screen.MINORS_REPLY, [], {}, None)
        with unittest.mock.patch.object(brain, "answered_turn", return_value=refused), quick_first.for_turn(opening), \
                reply_steps.recording(timeline):
            with reply_steps.tool(SEARCH, {"query": WORDS}) as ran:
                ran.came_back(RESULTS)
            answer = brain.run_turn([{"role": "user", "content": REQUEST}])[0]
        self.assertTrue(answer.startswith(quick_first.LOOK_UP_LINE))
        self.assertIn(content_screen.MINORS_REPLY, answer)
        self.assertNotIn("lighthouse", json.dumps(timeline.view()))


class StepsForAnAppThatComesBack(StepTurns):
    def test_a_finished_turn_shows_the_same_list(self):
        turn = "steps-turn-1"
        body = self.searched(turn_id=turn, **ASKS)
        state = json.loads(self.request("GET", f"/v1/chat/turns/{turn}")[1])
        self.assertEqual(state["timeline"], self.timeline(body))
        self.assertIsInstance(state["steps"], list)

    def test_a_resend_gets_the_steps_only_if_it_asks(self):
        first = self.searched(turn_id="steps-turn-2", **ASKS)
        again = self.searched(turn_id="steps-turn-2", **ASKS)
        self.assertEqual(self.timeline(again), self.timeline(first))
        self.assertEqual(self.live_steps(again), self.timeline(first)["steps"])
        self.assertNotIn(b"timeline", self.searched(turn_id="steps-turn-2"))

    def test_a_resend_during_the_turn_follows_its_steps(self):
        may_answer, followed = threading.Event(), []
        self.addCleanup(may_answer.set)
        self.hub_reply.side_effect = lambda *_, **__: may_answer.wait(JOB_WAIT_SECONDS) and RESULTS
        self.model.script = [calls(SEARCH, query=WORDS)]
        body = {"messages": [{"role": "user", "content": REQUEST}], "stream": True, "turn_id": "steps-turn-4", **ASKS}

        def ask():
            followed.append(self.request("POST", "/v1/chat/completions", body=body)[1])
        first = threading.Thread(target=ask)
        first.start()
        self.wait_for("/v1/chat/turns/steps-turn-4", lambda state: "search" in str(state.get("timeline")))
        second = threading.Thread(target=ask)
        real_wait, is_following = turn_records.TurnRecord.wait_for_news, threading.Event()

        def noting(record, *given):
            is_following.set()
            return real_wait(record, *given)
        with unittest.mock.patch.object(turn_records.TurnRecord, "wait_for_news", noting):
            second.start()
            self.assertTrue(is_following.wait(JOB_WAIT_SECONDS))
            time.sleep(0.2)
            may_answer.set()
            first.join(JOB_WAIT_SECONDS)
            second.join(JOB_WAIT_SECONDS)
        self.assertEqual(len(followed), 2)
        for stream in followed:
            self.assertEqual([step["state"] for step in self.live_steps(stream) if step["kind"] == "search"], ["running", "done"])
        self.assertEqual(self.timeline(followed[0]), self.timeline(followed[1]))

    def running_search(self, turn, **fields):
        self.may_answer = threading.Event()
        self.addCleanup(self.may_answer.set)
        self.hub_reply.side_effect = lambda *_, **__: self.may_answer.wait(JOB_WAIT_SECONDS) and RESULTS
        self.model.script = [calls(SEARCH, query=WORDS)]
        body = {"messages": [{"role": "user", "content": REQUEST}], "turn_id": turn, **ASKS, **fields}
        bodies = []
        asking = threading.Thread(target=lambda: bodies.append(self.request("POST", "/v1/chat/completions", body=body)[1]))
        asking.start()
        self.wait_for(f"/v1/chat/turns/{turn}", lambda state: "search" in str(state.get("timeline")))
        return body, asking, bodies

    def test_a_stopped_turn_sent_again_has_no_running_step(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                turn = f"steps-stopped-{stream}"
                body, asking, _ = self.running_search(turn, stream=stream)
                self.request("POST", f"/v1/chat/turns/{turn}/stop", body={})
                again = self.request("POST", "/v1/chat/completions", body=body)[1]
                timeline = self.timeline(again) if stream else json.loads(again)["arty"]["timeline"]
                self.assertIn("search", [step["kind"] for step in timeline["steps"]])
                self.assertNotIn("running", [step["state"] for step in timeline["steps"]])
                self.may_answer.set()
                asking.join(JOB_WAIT_SECONDS)
                state = json.loads(self.request("GET", f"/v1/chat/turns/{turn}")[1])
                self.assertEqual(state["timeline"], timeline)

    def test_no_step_is_sent_after_the_stop_to_the_app_or_to_one_that_follows(self):
        body, asking, first = self.running_search("steps-stopped-live", stream=True)
        followed, is_following, real_wait = [], threading.Event(), turn_records.TurnRecord.wait_for_news

        def noting(record, texts_seen, seconds, has_more):
            if not has_more():
                is_following.set()
            return real_wait(record, texts_seen, seconds, has_more)
        with unittest.mock.patch.object(turn_records.TurnRecord, "wait_for_news", noting):
            second = threading.Thread(target=lambda: followed.append(self.request("POST", "/v1/chat/completions", body=body)[1]))
            second.start()
            self.assertTrue(is_following.wait(JOB_WAIT_SECONDS))
            self.request("POST", "/v1/chat/turns/steps-stopped-live/stop", body={})
            second.join(JOB_WAIT_SECONDS)
        self.may_answer.set()
        asking.join(JOB_WAIT_SECONDS)
        for stream in (*first, *followed):
            self.assertEqual([step["state"] for step in self.live_steps(stream) if step["kind"] == "search"], ["running"])
            self.assertIn("failed", [step["state"] for step in self.timeline(stream)["steps"]])
        self.assertEqual((len(first), len(followed)), (1, 1))

    def test_a_job_for_a_turn_already_begun_has_steps_only_if_it_asks(self):
        self.searched(turn_id="steps-turn-5", **ASKS)
        messages = [{"role": "user", "content": REQUEST}]
        for asks in ({}, ASKS):
            jobs = brain.ChatJobs()
            with unittest.mock.patch.object(brain, "chat_jobs", jobs):
                sent = self.request("POST", "/v1/chat/jobs", body={"messages": messages, "turn_id": "steps-turn-5", **asks})
                done = self.wait_for(f"/v1/chat/jobs/{json.loads(sent[1])['id']}", lambda job: job["status"] == "done")
            self.assertEqual("timeline" in done["arty"], bool(asks))

    def test_an_old_job_takes_its_steps_with_it(self):
        jobs = brain.ChatJobs()
        for name, created in (("old", 0.0), ("new", jobs.KEEP_SECONDS)):
            jobs.jobs[name], jobs.timelines[name] = {"status": "done", "created": created}, reply_steps.Timeline()
        jobs.prune(jobs.KEEP_SECONDS + 1)
        self.assertEqual(list(jobs.timelines), ["new"])

    def test_steps_kept_after_the_stop_are_closed_at_once(self):
        record = turn_records.TurnRecord("steps-late", 0.0, stopped=True)
        timeline = reply_steps.Timeline()
        record.keep_steps(timeline)
        self.assertIsNone(timeline.begin(step_words.THINKS))

    def test_a_turn_that_did_not_ask_has_no_list(self):
        self.searched(turn_id="steps-turn-3")
        self.assertNotIn("timeline", json.loads(self.request("GET", "/v1/chat/turns/steps-turn-3")[1]))
        self.assertNotIn(b"timeline", self.searched(turn_id="steps-turn-3", **ASKS))

    def test_a_chat_job_shows_steps_while_it_runs_and_after(self):
        may_answer = threading.Event()
        self.addCleanup(may_answer.set)
        self.hub_reply.side_effect = lambda *_, **__: may_answer.wait(JOB_WAIT_SECONDS) and RESULTS
        self.model.script = [calls(SEARCH, query=WORDS)]
        body = {"messages": [{"role": "user", "content": REQUEST}], **ASKS}
        path = f"/v1/chat/jobs/{json.loads(self.request('POST', '/v1/chat/jobs', body=body)[1])['id']}"

        def is_searching(job):
            return [step for step in job["arty"]["timeline"]["steps"] if step["kind"] == "search" and step["state"] == "running"]
        self.assertEqual(self.wait_for(path, is_searching)["status"], "running")
        may_answer.set()
        done = self.wait_for(path, lambda job: job["status"] == "done")
        search = next(step for step in done["arty"]["timeline"]["steps"] if step["kind"] == "search")
        self.assertEqual((search["state"], search["detail"]), ("done", WORDS))

    def test_a_chat_job_that_did_not_ask_is_as_before(self):
        self.assertNotIn("timeline", self.job_answer(REQUEST, (calls(SEARCH, query=WORDS),)).get("arty", {}))

    def test_a_private_turn_writes_no_step_to_disk(self):
        body = self.searched(private=True, **ASKS)
        self.assertIn("search", [step["kind"] for step in self.timeline(body)["steps"]])
        kept = [path for path in isolated_state.FOLDER.rglob("*") if path.is_file() and WORDS.encode() in path.read_bytes()]
        self.assertEqual(kept, [])

    def test_a_test_turn_is_marked(self):
        timeline = json.loads(self.searched(stream=False, test=True, **ASKS))["arty"]["timeline"]
        self.assertTrue(timeline["test"])


if __name__ == "__main__":
    unittest.main()
