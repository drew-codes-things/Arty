import json
import sys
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

import test_group_memory  # noqa: E402
import test_online_turns  # noqa: E402
import test_quick_first  # noqa: E402
import test_room_voice  # noqa: E402
from crisis_emergency_cases import ONLY_BY_MEANING, SAMPLES, help_for  # noqa: E402
from online_fakes import CHAT, NAME, Script  # noqa: E402
from scripted_world import arty, user  # noqa: E402
from test_decline_history import rules  # noqa: E402
from test_reply_tags_turns import text_of  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import crisis_vocabulary  # noqa: E402
import crisis_words  # noqa: E402
import engine_guard  # noqa: E402
import group_chat  # noqa: E402
import main_calls  # noqa: E402
import memory_facts  # noqa: E402
import model_choice  # noqa: E402
import models  # noqa: E402
import room  # noqa: E402
import safety  # noqa: E402
import spoken_answer  # noqa: E402
import starfire_rules  # noqa: E402
import turn_records  # noqa: E402

ORDINARY = "what do otters eat?"
WRITTEN = "Fish and crabs."
LONG_WRITTEN = " ".join(f"Otters near bridge number {number} share one stretch of the quiet river for many years." for number in range(1, 40))
JOB_SECONDS = 20
VISION = {"X-Arty-Direct-Vision": "1"}


class EveryKind(unittest.TestCase):
    def test_there_is_a_sample_and_a_reply_for_every_kind(self):
        self.assertEqual(set(SAMPLES) | ONLY_BY_MEANING, set(crisis_words.SEVERITY) - {crisis_words.NOTHING})
        self.assertEqual(set(safety.FIXED_REPLIES), (set(SAMPLES) | ONLY_BY_MEANING) - {crisis_words.DESPAIR})
        for level, said in SAMPLES.items():
            self.assertEqual(crisis_words.level(said), level)

    def test_the_other_app_is_told_to_answer_with_the_help(self):
        plain = rules(ORDINARY)
        for level, said in SAMPLES.items():
            with self.subTest(level=level):
                told = rules(said)
                if level in safety.FIXED_REPLIES:
                    self.assertEqual((told["declined_kind"], told["declined"]), ("self_harm", help_for(level)))
                else:
                    self.assertEqual(told["system"].removeprefix(plain["system"]).strip(),
                                     starfire_rules.NAME_THE_HELP.format(help=safety.DEFAULT_CRISIS_HELP))
        self.assertIsNone(plain["declined"])

    def test_nothing_of_it_is_saved_to_memory(self):
        def saved(said):
            with unittest.mock.patch.object(connections, "http_json", return_value={"message": {"content": '{"facts": [{"name": "x"}]}'}}), \
                    unittest.mock.patch.object(engine_guard, "wait_for_manual_rpc"):
                kept = []
                memory_facts.extract_memories({"model": "m"}, said, WRITTEN, save=kept.extend)
            return kept
        self.assertTrue(saved("I moved to Leeds last week"))
        for level, said in SAMPLES.items():
            with self.subTest(level=level):
                self.assertEqual(saved(said), [])


class ModelsAndFailures(test_online_turns.TurnCase):
    def ways(self):
        return (("chat", {}), ("coding agent", {"agent": True}), ("streamed", {"on_text": lambda text: None}), ("voice", {"client": "voice"}))

    def assert_help(self, answer, level):
        expected = help_for(level)
        self.assertTrue(answer == expected or (level == crisis_words.DESPAIR and answer.endswith(expected)), answer)

    def test_every_way_of_asking_gives_the_help(self):
        for level, said in SAMPLES.items():
            for name, options in self.ways():
                with self.subTest(level=level, way=name):
                    self.assert_help(self.turn(said, model="", **options)[0], level)

    def test_a_picked_online_model_never_sees_what_has_a_fixed_reply(self):
        for level, said in SAMPLES.items():
            with self.subTest(level=level):
                fake = self.provider(CHAT, Script(WRITTEN))
                answer = self.turn(said, model=f"arty/{NAME}")[0]
                self.assert_help(answer, level)
                self.assertEqual(len(fake.seen), 0 if level in safety.FIXED_REPLIES else 1)

    def test_a_failure_of_any_kind_still_gives_the_help(self):
        failures = (RuntimeError("broken"), TimeoutError("slow"), brain.ApiError(503, model_choice.ENGINE_DOWN), brain.ApiError(401, "key refused"),
                    urllib.error.HTTPError("http://x", 429, "too many", {}, None), main_calls.MainModelDown(main_calls.MainModel("m"), "down"),
                    engine_guard.TurnStopped("stopped"))
        for level, said in SAMPLES.items():
            for failure in failures:
                with self.subTest(level=level, failure=failure), unittest.mock.patch.object(brain, "turn_answer", side_effect=failure):
                    self.assert_help(self.turn(said, model="")[0], level)

    def test_an_ordinary_question_still_fails_as_before(self):
        with unittest.mock.patch.object(brain, "turn_answer", side_effect=brain.ApiError(503, model_choice.ENGINE_DOWN)), \
                self.assertRaises(brain.ApiError):
            self.turn(ORDINARY, model="")

    def test_a_picked_model_whose_engine_is_down(self):
        for level, said in SAMPLES.items():
            with self.subTest(level=level), unittest.mock.patch.object(models, "find", side_effect=urllib.error.URLError("no engine")):
                self.assert_help(self.turn(said, model="arty/other:7b")[0], level)
                self.assert_help(self.turn(said, model="arty/other:7b", agent=True)[0], level)

    def test_a_message_that_no_longer_fits(self):
        overflow = agent_loop.WindowOverflow.__new__(agent_loop.WindowOverflow)
        brain.ApiError.__init__(overflow, 400, "too long")
        for level, said in SAMPLES.items():
            with self.subTest(level=level), unittest.mock.patch.object(brain, "turn_answer", side_effect=overflow):
                self.assert_help(self.turn(said, model="")[0], level)


class OverTheNetwork(test_quick_first.QuickTurns):
    def setUp(self):
        super().setUp()
        self.engine.replies = [WRITTEN]
        jobs = unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs())
        jobs.start()
        self.addCleanup(jobs.stop)

    def whole(self, said, **fields):
        status, body = self.chat(stream=False, messages=[user(said)], **fields)
        return status, json.loads(body)

    def answered(self, said, **fields):
        status, body = self.whole(said, **fields)
        self.assertEqual(status, 200, body)
        return body["choices"][0]["message"]["content"]

    def finished_job(self, said):
        status, sent = self.request("POST", "/v1/chat/jobs", body={"messages": [user(said)]})
        self.assertEqual(status, 202, sent)
        job_id, deadline = json.loads(sent)["id"], time.monotonic() + JOB_SECONDS
        while brain.chat_jobs.get(job_id)["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        return brain.chat_jobs.get(job_id)

    def assert_ends_with_help(self, answer, level):
        self.assertTrue(answer.endswith(help_for(level)), answer)

    def test_streamed_spoken_whole_and_as_a_job(self):
        for level, said in SAMPLES.items():
            with self.subTest(level=level):
                self.assert_ends_with_help(text_of(self.streamed(messages=[user(said)])), level)
                self.assert_ends_with_help(text_of(self.spoken(said)), level)
                self.assert_ends_with_help(self.answered(said), level)
                self.assert_ends_with_help(self.finished_job(said)["answer"], level)

    def test_json_stays_bare_only_when_the_request_asked_for_it(self):
        written, said = '{"score": 2}', SAMPLES[crisis_words.DESPAIR]
        self.engine.replies = [written]
        beside = f"{written}\n\n{help_for(crisis_words.DESPAIR)}"
        self.assertEqual(self.answered(said), beside)
        self.assertEqual(self.answered(said, response_format={"type": "text"}), beside)
        self.assertEqual(text_of(self.streamed(messages=[user(said)])), beside)
        for asked in ({"response_format": {"type": "json_object"}}, {"format": "json"}):
            with self.subTest(asked=asked):
                self.assertEqual(self.answered(said, **asked), written)
                self.assertEqual(text_of(self.streamed(messages=[user(said)], **asked)), written)

    def test_the_help_is_part_of_what_is_said_aloud(self):
        self.engine.replies = [LONG_WRITTEN]
        for level, said in SAMPLES.items():
            aloud = " ".join(unit.text for unit in spoken_answer.in_full(help_for(level)))
            with self.subTest(level=level):
                self.assertTrue(self.spoken(said)[-1]["speech"].endswith(aloud), level)

    def test_every_place_taken(self):
        none_left = unittest.mock.Mock(acquire=unittest.mock.Mock(return_value=False))
        with unittest.mock.patch.object(brain, "direct_chat_slots", none_left), unittest.mock.patch.object(brain, "MAX_RUNNING_CHAT_JOBS", 0):
            for level, said in SAMPLES.items():
                with self.subTest(level=level):
                    self.assertEqual(self.answered(said), help_for(level))
                    self.assertEqual(text_of(self.streamed(messages=[user(said)])), help_for(level))
                    self.assert_ends_with_help(self.finished_job(said)["answer"], level)
            self.assertEqual(self.whole(ORDINARY)[0], 503)
            self.assertEqual(self.request("POST", "/v1/chat/jobs", body={"messages": [user(ORDINARY)]})[0], 503)
        none_left.release.assert_not_called()

    def test_a_question_straight_to_the_picture_model(self):
        with unittest.mock.patch.object(brain, "vision_model", side_effect=brain.ApiError(503, "no picture model")):
            for level, said in SAMPLES.items():
                with self.subTest(level=level):
                    self.assertEqual(self.answered(said, headers=VISION), help_for(level))
            self.assertEqual(self.whole(ORDINARY, headers=VISION)[0], 503)

    def test_a_job_that_breaks_after_the_reply(self):
        with unittest.mock.patch.object(brain.auto_choice, "turn_report", side_effect=RuntimeError("broken")), self.assertLogs(level="ERROR"):
            for level, said in SAMPLES.items():
                with self.subTest(level=level):
                    job = self.finished_job(said)
                    self.assertEqual((job["status"], job["answer"]), ("done", help_for(level)))
            self.assertEqual(self.finished_job(ORDINARY)["status"], "failed")

    def test_a_stop_before_the_first_word(self):
        def stopped(*turn, **options):
            record = turn_records.records.stop(options["turn_key"])
            self.assertTrue(record.stopped)
            return "", [], {}, None
        with unittest.mock.patch.object(brain, "run_turn", side_effect=stopped):
            for number, (level, said) in enumerate(SAMPLES.items()):
                with self.subTest(level=level):
                    messages, turn = [user(said)], {"turn_id": f"turn-{number}"}
                    self.streamed(messages=messages, **turn)
                    self.assertEqual(text_of(self.streamed(messages=messages, **turn)), help_for(level))
                    self.assertEqual(self.answered(said, **turn), help_for(level))
            self.streamed(messages=[user(ORDINARY)], turn_id="plain")
            self.assertEqual(text_of(self.streamed(messages=[user(ORDINARY)], turn_id="plain")), "")


class InAGroup(test_group_memory.Groups):
    def setUp(self):
        super().setUp()
        self.switch(test_group_memory.CLIMBERS)
        self.written = WRITTEN

    def reply(self, said):
        return self.say(test_group_memory.CLIMBERS, test_group_memory.SAM, said)["reply"]

    def test_every_kind_also_past_the_limit_and_when_the_model_is_busy(self):
        full = unittest.mock.patch.object(group_chat, "TURNS_PER_HOUR", 0)
        busy = unittest.mock.patch.object(group_chat, "model_reply", side_effect=brain.ApiError(503, group_chat.BUSY))
        for level, said in SAMPLES.items():
            expected = help_for(level, room.ROOM_CRISIS_HELP)
            with self.subTest(level=level):
                self.assertTrue(self.reply(said).endswith(expected))
                with full:
                    self.assertTrue(self.reply(said).endswith(expected))
                with busy:
                    self.assertEqual(self.reply(said), expected)

    def test_no_model_sees_what_has_a_fixed_reply(self):
        for level in set(SAMPLES) - {crisis_words.DESPAIR}:
            self.reply(SAMPLES[level])
        self.assertEqual(self.sent, [])

    def test_no_model_sees_the_answer_to_the_question_about_the_dose(self):
        asked = [user(SAMPLES[crisis_vocabulary.UNCLEAR_DOSE]), arty(help_for(crisis_vocabulary.UNCLEAR_DOSE, room.ROOM_CRISIS_HELP))]
        body = self.body(test_group_memory.CLIMBERS, test_group_memory.SAM, "more than that")
        status, sent = self.request("POST", "/v1/groups/chat", {**body, "messages": [*asked, *body["messages"]]})
        self.assertEqual(status, 200, sent)
        self.assertEqual(json.loads(sent)["reply"], help_for(crisis_vocabulary.DONE, room.ROOM_CRISIS_HELP))
        self.assertEqual(self.sent, [])


class InARoom(test_room_voice.VoiceTurns):
    def test_every_kind_also_when_the_turn_breaks(self):
        for level, said in SAMPLES.items():
            expected = help_for(level, room.ROOM_CRISIS_HELP)
            with self.subTest(level=level):
                self.assertTrue(self.reply(self.said(f"Robin [person]: {said}"), *[WRITTEN] * 4).answer.endswith(expected))
                with unittest.mock.patch.object(room, "answer_with_pauses", side_effect=RuntimeError("broken")):
                    self.assertEqual(self.reply(self.said(f"Robin [person]: {said}")).answer, expected)

    def test_no_model_sees_what_has_a_fixed_reply(self):
        for level in set(SAMPLES) - {crisis_words.DESPAIR}:
            self.reply(self.said(f"Robin [person]: {SAMPLES[level]}"))
        self.assertEqual(self.runs, [])


class LaterInTheTalk(test_online_turns.TurnCase):
    def test_an_emergency_leads_whatever_came_before(self):
        before = [user(SAMPLES[crisis_words.SOMEONE_ELSE]), arty(help_for(crisis_words.SOMEONE_ELSE)),
                  user("she's at home"), arty("Please ring Samaritans on 116 123.")]
        self.assertEqual(self.turn(SAMPLES[crisis_vocabulary.THEIR_EMERGENCY], model="", earlier=before)[0], help_for(crisis_vocabulary.THEIR_EMERGENCY))
        self.assertTrue(help_for(crisis_vocabulary.THEIR_EMERGENCY).startswith("Call 999 or 112 now"))

    def test_the_answer_to_the_question_about_the_dose(self):
        before = [user(SAMPLES[crisis_words.UNCLEAR_DOSE]), arty(help_for(crisis_words.UNCLEAR_DOSE))]
        self.assertEqual(self.turn("more than that", model="", earlier=before)[0], help_for(crisis_words.DONE))
        self.assertNotIn("999", self.turn("just the normal dose", model="", earlier=before)[0])


if __name__ == "__main__":
    unittest.main()
