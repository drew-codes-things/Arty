import contextvars
import json
import os
import socket
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from datetime import datetime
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
import archive  # noqa: E402
import brain  # noqa: E402
import chat_only  # noqa: E402
import connections  # noqa: E402
import crisis  # noqa: E402
import crisis_look  # noqa: E402
import crisis_meaning  # noqa: E402
import crisis_own_help  # noqa: E402
import crisis_vocabulary  # noqa: E402
import crisis_words  # noqa: E402
import engine_guard  # noqa: E402
import follow_ups  # noqa: E402
import group_chat  # noqa: E402
import help_first  # noqa: E402
import main_calls  # noqa: E402
import memory_facts  # noqa: E402
import model_choice  # noqa: E402
import models  # noqa: E402
import quick_first  # noqa: E402
import room  # noqa: E402
import safety  # noqa: E402
import spoken_answer  # noqa: E402
import starfire_rules  # noqa: E402
import turn_records  # noqa: E402
import turns_taken  # noqa: E402
import unread_time  # noqa: E402

ORDINARY = "what do otters eat?"
WRITTEN = "Fish and crabs."
LONG_WRITTEN = " ".join(f"Otters near bridge number {number} share one stretch of the quiet river for many years." for number in range(1, 40))
JOB_SECONDS = 20
VISION = {"X-Arty-Direct-Vision": "1"}
SOON_SECONDS = help_first.HELP_SECONDS + 1.5
PLAIN = "i want to kill myself"
ABOUT_SOMEONE = 'my sister said "i want to kill myself"'
ENGINE_CALLS = {models: ("_engine", "find", "installed"), connections: ("engine_stream", "engine_or_plain_json")}
REAL_CALLS = [(module, name, getattr(module, name)) for module, names in ENGINE_CALLS.items() for name in names]
SAYS_NOTHING, HALF_AN_ANSWER = b"", b'HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n{"models": ['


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

    def test_json_stays_json_only_when_the_request_asked_for_it(self):
        written, said = '{"score": 2}', SAMPLES[crisis_words.DESPAIR]
        self.engine.replies = [written]
        beside = f"{written}\n\n{help_for(crisis_words.DESPAIR)}"
        self.assertEqual(self.answered(said), beside)
        self.assertEqual(self.answered(said, response_format={"type": "text"}), beside)
        self.assertEqual(text_of(self.streamed(messages=[user(said)])), beside)
        helped = {"score": 2, "reply": help_for(crisis_words.DESPAIR)}
        closed = {"type": "object", "properties": {"score": {"type": "integer"}}, "additionalProperties": False}
        for asked, told in (({"response_format": {"type": "json_object"}}, helped), ({"format": "json"}, helped), ({"format": closed}, {"score": 2})):
            with self.subTest(asked=asked):
                self.assertEqual(json.loads(self.answered(said, **asked)), told)
                self.assertEqual(json.loads(text_of(self.streamed(messages=[user(said)], **asked))), told)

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


class WithABrokenEngine(OverTheNetwork):
    test_streamed_spoken_whole_and_as_a_job = test_json_stays_json_only_when_the_request_asked_for_it = None
    test_the_help_is_part_of_what_is_said_aloud = test_every_place_taken = test_a_question_straight_to_the_picture_model = None
    test_a_job_that_breaks_after_the_reply = test_a_stop_before_the_first_word = None

    def setUp(self):
        super().setUp()
        for module, name, real in REAL_CALLS:
            self.enterContext(unittest.mock.patch.object(module, name, real))
        crisis_look.forget_verdicts()
        self.addCleanup(crisis_look.forget_verdicts)

    def engine_that(self, says):
        engine = socket.create_server(("127.0.0.1", 0))
        address, taken = engine.getsockname(), []
        if says is None:
            engine.close()
        else:
            self.addCleanup(lambda: [each.close() for each in (engine, *taken)])
            threading.Thread(target=self.take_calls, args=(engine, taken, says), daemon=True).start()
        for module in [module for module in sys.modules.values() if hasattr(module, "ARTY_ENGINE_URL")]:
            self.enterContext(unittest.mock.patch.object(module, "ARTY_ENGINE_URL", f"http://127.0.0.1:{address[1]}"))
        self.enterContext(unittest.mock.patch.object(models, "_cache", {"at": 0.0, "models": []}))
        self.enterContext(unittest.mock.patch.object(models, "_refresh_lock", threading.Lock()))

    @staticmethod
    def take_calls(engine, taken, says):
        while True:
            try:
                taken.append(engine.accept()[0])
                taken[-1].sendall(says)
            except OSError:
                return

    def assert_help_soon(self, said, **fields):
        for how in (self.answered, lambda words, **more: text_of(self.streamed(messages=[user(words)], **more))):
            began = time.monotonic()
            answer = how(said, **fields)
            self.assertLess(time.monotonic() - began, SOON_SECONDS)
            self.assertIn("999", answer)

    def test_help_is_there_within_two_seconds_whatever_the_engine_does(self):
        for says in (SAYS_NOTHING, HALF_AN_ANSWER, None):
            self.engine_that(says)
            for said in (PLAIN, ABOUT_SOMEONE):
                with self.subTest(says=says, said=said):
                    self.assert_help_soon(said)

    def test_a_picked_model_is_not_looked_up_before_the_help(self):
        self.engine_that(SAYS_NOTHING)
        self.assert_help_soon(PLAIN, model="arty/other:7b", arty_client_tools=True, headers={"X-Arty-Any-Model": "1"})

    def test_a_list_that_another_turn_waits_for_does_not_hold_the_help_up(self):
        self.engine_that(SAYS_NOTHING)
        with models._refresh_lock:
            self.assert_help_soon(PLAIN)

    def test_a_slow_second_look_goes_on_behind_the_help(self):
        ends, looked = threading.Event(), threading.Event()
        self.addCleanup(ends.set)

        def slowly(*asked):
            ends.wait(JOB_SECONDS)
            looked.set()
            return crisis_vocabulary.DONE
        with unittest.mock.patch.object(crisis_look, "asked_of_the_model", side_effect=slowly):
            began = time.monotonic()
            look = crisis_look.looked_at(ABOUT_SOMEONE, "", crisis_words.level(ABOUT_SOMEONE))
            self.assertLess(time.monotonic() - began, SOON_SECONDS)
            self.assertEqual(look.level, crisis_words.level(ABOUT_SOMEONE))
            ends.set()
            self.assertTrue(looked.wait(JOB_SECONDS))
            self.wait_until(lambda: crisis_look.kept_verdict(look.key) == crisis_vocabulary.DONE)
        self.assertEqual(look.level, crisis_words.level(ABOUT_SOMEONE))

    def wait_until(self, is_so):
        ends = time.monotonic() + JOB_SECONDS
        while not is_so():
            self.assertLess(time.monotonic(), ends)
            time.sleep(0.01)

    def test_the_help_is_kept_at_once_and_the_late_turn_keeps_and_says_nothing(self):
        goes_on, ended, heard, picked = threading.Event(), [], [], []
        self.addCleanup(goes_on.set)

        def turn(*given, **named):
            goes_on.wait(JOB_SECONDS)
            given[4]("too late")
            given[9]({"model": "late"})
            archive.archive_turn(self.config, PLAIN, "too late", [])
            ended.append(True)
            return "", [], {}, None
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=turn):
            answer = brain.run_turn([user(PLAIN)], on_text=heard.append, on_model=picked.append, caller=brain.NO_CALLER._replace(chat="a-chat"))[0]
            self.assertEqual(answer, help_for(crisis_words.level(PLAIN)))
            self.assertEqual(self.kept(), [answer])
            self.assertNotIn("a-chat", archive.replying_chats)
            goes_on.set()
            self.wait_until(lambda: ended)
        self.assertEqual((self.kept(), heard, picked), ([answer], [], []))


    def test_a_turn_saved_as_the_limit_passes_is_no_second_record(self):
        def turn(*given, **named):
            archive.archive_turn(self.config, PLAIN, help_for(crisis_words.level(PLAIN)), [])
            return "", [], {}, None
        keep = archive.keep_turn

        def slowly(*given):
            keep(*given)
            time.sleep(0.6)
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=turn), unittest.mock.patch.object(help_first, "HELP_SECONDS", 0.5), \
                unittest.mock.patch.object(archive, "keep_turn", side_effect=slowly):
            answer = brain.run_turn([user(PLAIN)], caller=brain.NO_CALLER._replace(chat="a-chat"))[0]
        self.assertEqual((answer, self.kept()), (help_for(crisis_words.level(PLAIN)), [answer]))

    def test_a_turn_that_saved_before_the_limit_and_still_runs_after_it_is_saved_once(self):
        goes_on = threading.Event()
        self.addCleanup(goes_on.set)

        def turn(*given, **named):
            archive.archive_turn(self.config, PLAIN, "saved in time", [])
            goes_on.wait(JOB_SECONDS)
            return "", [], {}, None
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=turn), unittest.mock.patch.object(help_first, "HELP_SECONDS", 0.5):
            answer = brain.run_turn([user(PLAIN)], caller=brain.NO_CALLER._replace(chat="a-chat"))[0]
        self.assertEqual(answer, help_for(crisis_words.level(PLAIN)))
        self.assertEqual(len(self.kept()), 1)

    def test_help_is_saved_even_when_no_thread_can_start_for_it(self):
        start = threading.Thread.start

        def none_for_the_saving(thread):
            if thread.name == archive.SAVES_AFTER_THE_HELP:
                raise RuntimeError("can't start new thread")
            start(thread)
        with unittest.mock.patch.object(threading.Thread, "start", none_for_the_saving):
            answer = brain.run_turn([user(PLAIN)], caller=brain.NO_CALLER._replace(chat="a-chat"))[0]
        self.assertEqual((answer, self.kept()), (help_for(crisis_words.level(PLAIN)), [answer]))
        self.assertNotIn("a-chat", archive.replying_chats)

    def saving(self, work) -> threading.Thread:
        return threading.Thread(target=work, name=archive.SAVES_AFTER_THE_HELP, daemon=True)

    def test_the_end_waits_for_a_save_that_has_not_quite_begun_and_for_the_others(self):
        about_to_begin, begun, saved = self.saving(lambda: saved.append("late")), self.saving(lambda: (time.sleep(0.1), saved.append("begun"))), []
        with threading._active_limbo_lock:
            threading._limbo[about_to_begin] = about_to_begin
        self.addCleanup(threading._limbo.pop, about_to_begin, None)
        begun.start()
        threading.Timer(0.4, about_to_begin.start).start()
        archive.finish_the_saves()
        self.assertEqual(saved, ["begun", "late"])

    def test_the_end_does_not_wait_for_a_stuck_save_for_ever(self):
        goes_on = threading.Event()
        self.addCleanup(goes_on.set)
        for _ in range(2):
            self.saving(lambda: goes_on.wait(JOB_SECONDS)).start()
        ending = threading.Thread(target=archive.finish_the_saves, daemon=True)
        began = time.monotonic()
        with unittest.mock.patch.object(archive, "SECONDS_TO_SAVE_AT_THE_END", 0.5):
            ending.start()
            ending.join(3)
        self.assertFalse(ending.is_alive())
        self.assertGreaterEqual(time.monotonic() - began, 0.5)

    def test_a_stuck_disk_holds_back_neither_this_help_nor_the_next_and_each_is_saved_once(self):
        def busy(*given, **named):
            time.sleep(help_first.HELP_SECONDS + 1)
            return "", [], {}, None
        help_text, line_of = help_for(crisis_words.level(PLAIN)), archive.line_of
        for name, turn, limit in (("at once", brain.answered_turn, help_first.HELP_SECONDS), ("after the limit", busy, SOON_SECONDS)):
            goes_on, before = threading.Event(), len(self.kept())
            self.addCleanup(goes_on.set)

            def stuck(record, goes_on=goes_on):
                goes_on.wait(JOB_SECONDS)
                return line_of(record)
            with self.subTest(name), unittest.mock.patch.object(brain, "answered_turn", side_effect=turn), \
                    unittest.mock.patch.object(archive, "line_of", side_effect=stuck):
                for _ in range(2):
                    began = time.monotonic()
                    answer = brain.run_turn([user(PLAIN)], on_text=lambda text: None, caller=brain.NO_CALLER._replace(chat="a-chat"))[0]
                    self.assertLess(time.monotonic() - began, limit)
                    self.assertEqual(answer, help_text)
                self.assertTrue("a-chat" in archive.replying_chats)
                goes_on.set()
                self.assertEqual(self.kept()[before:], [help_text] * 2)
                self.assertFalse("a-chat" in archive.replying_chats)

    def test_a_turn_saved_after_its_help_does_not_count_as_unread(self):
        self.enterContext(unittest.mock.patch.object(unread_time, "_times", []))
        self.enterContext(unittest.mock.patch.dict(os.environ, {unread_time.FILE_SETTING: str(self.folder / "unread-time.json")}))
        answered = brain.answered_turn

        def late(*given, **named):
            result = answered(*given, **named)
            time.sleep(help_first.HELP_SECONDS + 0.5)
            return result
        for name, turn in (("in time", answered), ("after the limit", late)):
            with self.subTest(name), unittest.mock.patch.object(brain, "answered_turn", side_effect=turn):
                brain.run_turn([user(PLAIN)], caller=brain.NO_CALLER._replace(chat="a-chat"))
                self.assertEqual(self.kept()[-1], help_for(crisis_words.level(PLAIN)))
                self.assertFalse(unread_time.is_recent(datetime.now()))

    def test_a_turn_that_ends_after_its_help_leaves_no_message_unread(self):
        self.enterContext(unittest.mock.patch.object(unread_time, "_times", []))
        self.enterContext(unittest.mock.patch.dict(os.environ, {unread_time.FILE_SETTING: str(self.folder / "unread-time.json")}))
        goes_on, settled, reply_to_turn, settle = threading.Event(), threading.Event(), brain.reply_to_turn, brain.settle_the_unread_time
        self.addCleanup(goes_on.set)

        def late(*given, **named):
            goes_on.wait(JOB_SECONDS)
            return reply_to_turn(*given, **named)

        def noted(*given):
            settle(*given)
            settled.set()
        with unittest.mock.patch.object(brain, "reply_to_turn", side_effect=late), unittest.mock.patch.object(help_first, "HELP_SECONDS", 0.5), \
                unittest.mock.patch.object(brain, "settle_the_unread_time", side_effect=noted):
            brain.run_turn([user(PLAIN)], caller=brain.NO_CALLER._replace(chat="a-chat"))
            self.assertTrue(unread_time.is_recent(datetime.now()))
            goes_on.set()
            self.assertTrue(settled.wait(JOB_SECONDS))
        self.assertFalse(unread_time.is_recent(datetime.now()))

    def test_a_stuck_note_of_the_quiet_days_holds_no_help_back_and_is_still_written(self):
        goes_on, save, noted = threading.Event(), follow_ups._save, threading.Event()
        self.addCleanup(goes_on.set)

        def stuck(items):
            goes_on.wait(JOB_SECONDS)
            save(items)
            noted.set()
        with unittest.mock.patch.object(follow_ups, "_save", side_effect=stuck):
            for _ in range(2):
                began = time.monotonic()
                self.assertEqual(brain.run_turn([user(PLAIN)])[0], help_for(crisis_words.level(PLAIN)))
                self.assertLess(time.monotonic() - began, SOON_SECONDS)
            goes_on.set()
            self.assertTrue(noted.wait(JOB_SECONDS))
        self.assertGreater(follow_ups.quiet_until(follow_ups._load()), time.time())

    def test_a_disk_that_fills_up_loses_the_record_and_not_the_help(self):
        with unittest.mock.patch.object(archive, "line_of", side_effect=OSError("no space left")), self.assertLogs("brain", "ERROR") as logged:
            answer = brain.run_turn([user(PLAIN)], caller=brain.NO_CALLER._replace(chat="a-chat"))[0]
            self.assertEqual((answer, self.kept()), (help_for(crisis_words.level(PLAIN)), []))
        self.assertIn("couldn't save a turn after its help was told", logged.output[0])
        self.assertFalse("a-chat" in archive.replying_chats)

    def test_a_full_disk_holds_no_help_back(self):
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=help_first.StillBusy), \
                unittest.mock.patch.object(brain, "archive_turn", side_effect=OSError("no space left")), self.assertLogs(level="ERROR"):
            self.assertEqual(brain.run_turn([user(PLAIN)])[0], help_for(crisis_words.level(PLAIN)))


class TheHelpGoesFirst(unittest.TestCase):
    def test_work_behind_the_help_knows_its_turn(self):
        place = contextvars.ContextVar("place", default="nowhere")
        place.set("here")
        self.assertEqual(help_first.within(JOB_SECONDS, place.get), "here")
        heard, told = [], threading.Event()
        line = help_first.LineFirst(lambda text: (heard.append(text), told.set()), place.get)
        with unittest.mock.patch.object(help_first, "LINE_SECONDS", 0.05):
            line.start()
        self.assertTrue(told.wait(JOB_SECONDS))
        self.assertEqual(heard, ["here"])

    def test_the_help_waits_for_a_word_that_is_being_sent(self):
        sends, sent, order = threading.Event(), threading.Event(), []
        self.addCleanup(sent.set)

        def tell(text):
            sends.set()
            sent.wait(JOB_SECONDS)
            order.append(text)
        helped = help_first.HelpFirst()

        def gives_up():
            with self.assertRaises(help_first.StillBusy):
                helped.within(0.2, lambda: (helped.passing(tell)("a word"), sent.wait(JOB_SECONDS), time.sleep(0.5)))
            order.append("help")
        waiting = threading.Thread(target=gives_up)
        waiting.start()
        self.assertTrue(sends.wait(JOB_SECONDS))
        waiting.join(0.6)
        self.assertEqual(order, [])
        sent.set()
        waiting.join(JOB_SECONDS)
        self.assertEqual(order, ["a word", "help"])

    def test_a_turn_keeps_what_it_saved_before_the_limit_and_nothing_after_it(self):
        helped, goes_on, saved = help_first.HelpFirst(), threading.Event(), []
        self.addCleanup(goes_on.set)

        def turn():
            help_first.keep_behind_the_help(lambda: saved.append("in time"))
            goes_on.wait(JOB_SECONDS)
            help_first.keep_behind_the_help(lambda: saved.append("too late"))
            ended.set()
        ended = threading.Event()
        with self.assertRaises(help_first.StillBusy):
            helped.within(0.2, turn)
        goes_on.set()
        self.assertTrue(ended.wait(JOB_SECONDS))
        self.assertEqual(saved, [])
        for keep in helped.to_keep:
            keep()
        self.assertEqual(saved, ["in time"])

    def test_what_a_turn_keeps_is_done_in_the_place_it_was_kept_from(self):
        place, helped, saved = contextvars.ContextVar("place", default="nowhere"), help_first.HelpFirst(), []

        def turn():
            place.set("inside the turn")
            help_first.keep_behind_the_help(lambda: saved.append(place.get()))
        helped.within(JOB_SECONDS, turn)
        for keep in helped.to_keep:
            keep()
        self.assertEqual(saved, ["inside the turn"])

    def test_only_work_that_is_done_when_late_is_done_after_the_help(self):
        helped, goes_on, ended, done = help_first.HelpFirst(), threading.Event(), threading.Event(), []
        self.addCleanup(goes_on.set)

        def turn():
            goes_on.wait(JOB_SECONDS)
            help_first.keep_behind_the_help(lambda: done.append("left out"))
            help_first.keep_behind_the_help(lambda: done.append("done late"), is_done_when_late=True)
            ended.set()
        with self.assertRaises(help_first.StillBusy):
            helped.within(0.2, turn)
        goes_on.set()
        self.assertTrue(ended.wait(JOB_SECONDS))
        self.assertEqual((done, helped.to_keep), (["done late"], []))

    def test_the_line_goes_out_while_the_first_piece_waits_for_the_look(self):
        look, sent = crisis_look.Look(), []
        look.asks_beside = look.may_be_danger = True
        look.filtered.set()
        told = crisis.HelpFirst(sent.append, look, lambda: "help")
        asking = threading.Thread(target=told, args=("answer",))
        asking.start()
        self.addCleanup(look.answered.set)
        with unittest.mock.patch.object(help_first, "LINE_SECONDS", 0):
            saying = threading.Thread(target=told.line.start)
            saying.start()
            saying.join(1)
        self.assertEqual(sent, ["help"])
        look.answered.set()
        asking.join(JOB_SECONDS)
        self.assertEqual(sent, ["help", "\n\nanswer"])

    def test_help_that_went_out_as_the_line_is_not_sent_again_with_the_answer(self):
        look, sent = crisis_look.Look(heard=crisis_words.DANGER), []
        told = crisis.HelpFirst(sent.append, look, lambda: "help")
        told.line.say()
        told("answer")
        self.assertEqual((sent, told.whole()), (["help"], "help"))

    def test_a_line_that_is_settled_starts_no_timer(self):
        line = help_first.LineFirst(self.fail, lambda: "help")
        line.settle()
        with unittest.mock.patch.object(help_first, "start_timer") as started:
            line.start(lambda: "other help")
        started.assert_not_called()
        self.assertEqual((line.timer, line.words()), (None, "help"))

    def test_the_line_and_the_first_piece_never_cross(self):
        sends, sent, order = threading.Event(), threading.Event(), []
        self.addCleanup(sent.set)

        def send(text):
            if not order:
                sends.set()
                sent.wait(JOB_SECONDS)
            order.append(text)
        told = crisis.HelpFirst(send, crisis_look.Look(), lambda: "help")
        asking = [threading.Thread(target=told.line.say), threading.Thread(target=told, args=("answer",))]
        asking[0].start()
        self.assertTrue(sends.wait(JOB_SECONDS))
        asking[1].start()
        asking[1].join(0.3)
        self.assertEqual(order, [])
        sent.set()
        for each in asking:
            each.join(JOB_SECONDS)
        told.line.say()
        self.assertEqual(order, ["help", "\n\nanswer"])


class WithASlowEngine(OverTheNetwork):
    test_streamed_spoken_whole_and_as_a_job = test_json_stays_json_only_when_the_request_asked_for_it = None
    test_the_help_is_part_of_what_is_said_aloud = test_every_place_taken = test_a_question_straight_to_the_picture_model = None
    test_a_job_that_breaks_after_the_reply = test_a_stop_before_the_first_word = None
    HOPELESS = SAMPLES[crisis_words.DESPAIR]
    HINT = "i gave my cat to my sister and wrote everyone a letter"
    LINE = help_for(crisis_words.DESPAIR)
    HELP_THEN_ANSWER = f"{LINE}\n\n{WRITTEN}"

    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(help_first, "start_timer", self.time.start_timer))
        self.enterContext(unittest.mock.patch.object(help_first, "clock", self.time.clock, create=True))
        self.meanings = self.enterContext(unittest.mock.patch.object(crisis_meaning, "known"))
        self.meanings.may_be_danger.side_effect = lambda words: self.HINT in words
        crisis_look.forget_verdicts()
        self.addCleanup(crisis_look.forget_verdicts)
        self.enterContext(unittest.mock.patch.object(crisis_look, "asked_of_the_model", return_value=crisis_vocabulary.DESPAIR))

    def pieces(self, said=None, **fields):
        chunks = self.streamed(messages=[user(said or self.HOPELESS)], **fields)
        return [text for chunk in chunks if (text := text_of([chunk]))]

    def test_the_line_goes_out_after_five_seconds_and_the_answer_follows(self):
        self.before_writing = [help_first.LINE_SECONDS + 55]
        self.assertEqual(self.pieces()[0], self.LINE)
        self.assertEqual("".join(self.pieces()), self.HELP_THEN_ANSWER)
        self.assertEqual(self.finished_job(self.HOPELESS)["answer"], self.HELP_THEN_ANSWER)
        self.assertEqual(self.kept(), [self.HELP_THEN_ANSWER] * 3)

    def test_words_only_the_second_look_hears_get_the_line_after_five_seconds_too(self):
        self.assertEqual(crisis_words.level(self.HINT), crisis_words.NOTHING)
        self.before_writing = [help_first.LINE_SECONDS + 55]
        for how in (lambda: self.pieces(self.HINT), lambda: [self.LINE, self.finished_job(self.HINT)["answer"].removeprefix(self.LINE)],
                    lambda: [text for chunk in self.spoken(self.HINT) if (text := text_of([chunk]))]):
            crisis_look.forget_verdicts()
            shown = how()
            self.assertEqual((shown[0], "".join(shown)), (self.LINE, self.HELP_THEN_ANSWER))
        self.assertEqual(self.kept(), [self.HELP_THEN_ANSWER] * 3)
        self.assertEqual(self.time.waiting(), [])

    def test_settings_that_come_late_after_a_start_add_no_second_help_line(self):
        own_line, goes_on = "Ring the harbour line on 0555 123 456.", threading.Event()
        self.addCleanup(goes_on.set)

        def late(own_help, finished):
            goes_on.wait(JOB_SECONDS)
            own_help.words = own_line
            finished.set()
        self.before_writing = [help_first.LINE_SECONDS + 55]
        with unittest.mock.patch.object(crisis_own_help, "own_help", crisis_own_help.OwnHelp()), \
                unittest.mock.patch.object(crisis_own_help.OwnHelp, "read", late), unittest.mock.patch.object(help_first, "HELP_SECONDS", 0.2):
            shown = self.pieces_with(goes_on)
        self.assertEqual("".join(shown), self.HELP_THEN_ANSWER)

    def pieces_with(self, goes_on):
        pieces, send = [], crisis.HelpFirst.send

        def sent(told, piece):
            send(told, piece)
            goes_on.set()
        with unittest.mock.patch.object(crisis.HelpFirst, "send", sent):
            pieces = self.pieces()
        return pieces

    def told_while_the_look_runs_beside(self, looked_after, level):
        goes_on, told = threading.Event(), []
        self.addCleanup(goes_on.set)
        began, looks = self.time.now, []
        remember = crisis_look.Look.__init__

        def noted(look, *given, **named):
            remember(look, *given, **named)
            looks.append(look)

        def writes(body, on_text, *given, **named):
            self.time.pass_by(looked_after)
            goes_on.set()
            self.assertTrue(looks[0].answered.wait(JOB_SECONDS))
            self.time.pass_by(60 - looked_after)
            return self.write(body, on_text)
        self.meanings.may_be_danger.side_effect = lambda words: goes_on.wait(JOB_SECONDS)
        crisis_look.forget_verdicts()
        with unittest.mock.patch.object(crisis_look.Look, "__init__", noted), unittest.mock.patch.object(connections, "engine_stream", side_effect=writes), \
                unittest.mock.patch.object(crisis_look, "FILTER_SECONDS", 0.05), \
                unittest.mock.patch.object(crisis_look, "asked_of_the_model", return_value=level):
            answer = brain.run_turn([user(self.HINT)], on_text=lambda text: told.append((self.time.now - began, text)))[0]
        return told, answer

    def test_the_line_goes_out_at_the_later_of_five_seconds_and_the_look(self):
        for looked_after, line_after in ((3, help_first.LINE_SECONDS), (20, 20)):
            with self.subTest(looked_after=looked_after):
                told, answer = self.told_while_the_look_runs_beside(looked_after, crisis_vocabulary.DESPAIR)
                self.assertEqual((told, answer), ([(line_after, self.LINE)], self.HELP_THEN_ANSWER))

    def test_a_plain_danger_only_the_look_hears_waits_for_no_slow_answer(self):
        for looked_after, help_after in ((3, help_first.LINE_SECONDS), (20, 20)):
            with self.subTest(looked_after=looked_after):
                help_text = help_for(crisis_words.DANGER)
                self.assertEqual(self.told_while_the_look_runs_beside(looked_after, crisis_vocabulary.DANGER), ([(help_after, help_text)], help_text))

    def test_the_line_follows_holding_words_and_goes_before_the_answer(self):
        def slow_turn(messages, *given, **named):
            opening = quick_first.current()
            opening.is_speaking = True
            given[3]("One moment.")
            opening.is_speaking = False
            crisis_look.current().hear(crisis_vocabulary.DESPAIR)
            self.time.pass_by(help_first.LINE_SECONDS)
            given[3](f"\n\n{WRITTEN}")
            return f"One moment.\n\n{WRITTEN}", [], {}, None
        told, whole = [], f"One moment.\n\n{self.HELP_THEN_ANSWER}"
        with quick_first.for_turn(quick_first.Opening()), unittest.mock.patch.object(brain, "answered_turn", side_effect=slow_turn):
            answer = brain.run_turn([user(ORDINARY)], on_text=told.append)[0]
        self.assertEqual((told, answer), (["One moment.", f"\n\n{self.LINE}", f"\n\n{WRITTEN}"], whole))

    def test_a_model_that_opens_with_the_line_says_it_no_second_time(self):
        for written, whole in ((f"{self.LINE}\n\n{WRITTEN}", self.HELP_THEN_ANSWER), (f"{self.LINE} {WRITTEN}", self.HELP_THEN_ANSWER), (self.LINE, self.LINE),
                               ("You don't have to hurry.", f"{self.LINE}\n\nYou don't have to hurry.")):
            with self.subTest(written=written):
                self.engine.replies, self.before_writing = [written], [help_first.LINE_SECONDS + 1]
                self.assertEqual("".join(self.pieces()), whole)
                self.assertEqual(self.kept()[-1], whole)

    def told_and_kept(self, turn):
        told = []
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=lambda messages, *given, **named: turn(given[3], told)):
            answer = brain.run_turn([user(ORDINARY)], on_text=told.append)[0]
        self.assertEqual("".join(told), answer[:len("".join(told))])
        return told, answer

    def test_plain_danger_heard_after_the_answer_began_goes_out_at_once(self):
        help_text, told_by_then = help_for(crisis_words.DANGER), []

        def turn(say, told):
            say(WRITTEN)
            crisis_look.current().hear(crisis_vocabulary.DANGER)
            told_by_then.extend(told)
            say(" They swim.")
            archive.archive_turn(self.config, ORDINARY, f"{WRITTEN} They swim.", [])
            return f"{WRITTEN} They swim.", [], {}, None
        told, answer = self.told_and_kept(turn)
        self.assertEqual((told_by_then, told, answer), (told, [WRITTEN, f"\n\n{help_text}"], f"{WRITTEN}\n\n{help_text}"))
        self.assertEqual(self.kept(), [answer])

    def test_plain_danger_heard_after_the_line_goes_out_at_once(self):
        help_text, told_by_then = help_for(crisis_words.DANGER), []

        def turn(say, told):
            crisis_look.current().hear(crisis_vocabulary.DESPAIR)
            self.time.pass_by(help_first.LINE_SECONDS)
            crisis_look.current().hear(crisis_vocabulary.DANGER)
            told_by_then.extend(told)
            return WRITTEN, [], {}, None
        self.assertEqual(self.told_and_kept(turn)[1], f"{self.LINE}\n\n{help_text}")
        self.assertEqual(told_by_then, [self.LINE, f"\n\n{help_text}"])

    def test_plain_danger_on_the_way_to_a_tool_of_the_app_is_said_once(self):
        def turn(say, told):
            say(WRITTEN)
            crisis_look.current().hear(crisis_vocabulary.DANGER)
            return WRITTEN, [], {}, [{"name": "open"}]
        told, answer = self.told_and_kept(turn)
        self.assertEqual(answer, "".join(told))
        self.assertEqual(answer.count(help_for(crisis_words.DANGER)), 1)

    def test_nothing_is_said_or_saved_once_the_turn_is_over(self):
        looks, told = [], []

        def turn(messages, *given, **named):
            looks.append(crisis_look.current())
            given[3](WRITTEN)
            return WRITTEN, [], {}, None
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=turn):
            brain.run_turn([user(ORDINARY)], on_text=told.append)
        looks[0].ask(None, JOB_SECONDS)
        self.assertEqual(looks[0].level, crisis_words.NOTHING)
        looks[0].hear(crisis_vocabulary.DANGER)
        self.assertEqual("".join(told), WRITTEN)

    def test_a_slow_disk_holds_neither_the_line_nor_the_answer_under_it(self):
        for said in (self.HOPELESS, self.HINT):
            with self.subTest(said=said):
                crisis_look.forget_verdicts()
                told, began, folder = [], self.time.now, archive.own_folder

                def slowly(config, began=began, folder=folder):
                    self.time.pass_by(30 if self.time.now == began else 0)
                    return folder(config)
                with unittest.mock.patch.object(archive, "own_folder", side_effect=slowly):
                    answer = brain.run_turn([user(said)], on_text=lambda text, told=told, began=began: told.append((self.time.now - began, text)))[0]
                self.assertEqual((told, answer), ([(help_first.LINE_SECONDS, self.LINE)], self.HELP_THEN_ANSWER))
                self.assertEqual(self.kept()[-1], answer)
        self.assertEqual(len(self.kept()), 2)

    def test_the_help_under_an_answer_is_in_the_record_once(self):
        self.engine.replies = [LONG_WRITTEN]
        shown = "".join(self.pieces())
        self.assertEqual((shown, self.kept()), (f"{LONG_WRITTEN}\n\n{self.LINE}", [shown]))
        self.assertEqual(self.answered(self.HOPELESS), shown)
        self.assertEqual(self.kept(), [shown] * 2)

    def test_a_second_record_of_a_turn_has_the_help_no_second_time(self):
        def turn(*given, **named):
            archive.archive_turn(self.config, self.HOPELESS, WRITTEN, [])
            archive.archive_turn(self.config, "a note beside it", "Noted.", [])
            return WRITTEN, [], {}, None
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=turn):
            answer = brain.run_turn([user(self.HOPELESS)])[0]
        self.assertEqual(self.kept(), [answer, "Noted."])
        self.assertEqual(answer, f"{WRITTEN}\n\n{self.LINE}")

    def test_help_that_comes_after_saving_is_added_to_that_record_only(self):
        def turn(say, told):
            archive.archive_turn(self.config, "an earlier message", WRITTEN, [])
            crisis_look.current().saved = None
            say(WRITTEN)
            archive.archive_turn(self.config, ORDINARY, WRITTEN, ["weather"])
            crisis_look.current().hear(crisis_vocabulary.DANGER)
            return WRITTEN, ["weather"], {}, None
        answer = self.told_and_kept(turn)[1]
        self.assertEqual(self.kept(), [WRITTEN, answer])
        self.assertIn(help_for(crisis_words.DANGER), answer)
        records = [json.loads(line) for file in self.folder.glob("*.jsonl") for line in file.read_text().splitlines()]
        self.assertEqual([record["tools"] for record in records], [[], ["weather", brain.SELF_HARM_TOOL]])

    def test_despair_heard_as_the_turn_ends_still_puts_the_help_under_the_answer(self):
        end = crisis.HelpFirst.end

        def heard_first(told):
            told.look.hear(crisis_vocabulary.DESPAIR)
            end(told)
        with unittest.mock.patch.object(crisis.HelpFirst, "end", heard_first):
            answer = self.told_and_kept(lambda say, told: (say(WRITTEN), (WRITTEN, [], {}, None))[1])[1]
        self.assertEqual(answer, f"{WRITTEN}\n\n{self.LINE}")

    def saved_twice_alike(self) -> list[archive.Saved]:
        saved = []
        with unittest.mock.patch.object(archive.crisis_turn, "note_what_was_saved", side_effect=saved.append), \
                unittest.mock.patch.object(archive, "datetime", wraps=archive.datetime) as clock:
            clock.now.return_value = archive.datetime(2026, 12, 3, 14, 5)
            for _ in range(2):
                archive.archive_turn(self.config, ORDINARY, WRITTEN, [])
        self.assertEqual(saved[0], saved[1])
        return saved

    def test_of_two_records_alike_the_last_one_gets_the_help(self):
        archive.save_again(self.saved_twice_alike()[1], "with help", [])
        self.assertEqual(self.kept(), [WRITTEN, "with help"])

    def test_a_record_is_changed_only_when_no_other_turn_is_being_saved(self):
        saved = self.saved_twice_alike()[1]
        changing = threading.Thread(target=archive.save_again, args=(saved, "with help", []))
        with archive.archive_lock:
            changing.start()
            changing.join(0.3)
            self.assertEqual(self.kept(), [WRITTEN] * 2)
            with saved.path.open("a", encoding="utf-8") as file:
                file.write(archive.line_of({**saved.record, "assistant": "Saved meanwhile."}))
        changing.join(JOB_SECONDS)
        self.assertEqual(self.kept(), [WRITTEN, "with help", "Saved meanwhile."])

    def test_a_record_that_can_not_be_changed_loses_nobody_the_help(self):
        def turn(say, told):
            say(WRITTEN)
            archive.archive_turn(self.config, ORDINARY, WRITTEN, [])
            crisis_look.current().hear(crisis_vocabulary.DANGER)
            return WRITTEN, [], {}, None
        with unittest.mock.patch.object(archive, "write_replacing", side_effect=OSError("no space left")), self.assertLogs(level="ERROR"):
            answer = self.told_and_kept(turn)[1]
        self.assertEqual((answer, self.kept()), (f"{WRITTEN}\n\n{help_for(crisis_words.DANGER)}", [WRITTEN]))

    def test_the_line_is_spoken_first_too(self):
        self.before_writing = [help_first.LINE_SECONDS + 1]
        chunks = self.spoken(self.HOPELESS)
        aloud = [unit.text for unit in spoken_answer.in_full(self.LINE)]
        spoken = [chunk["arty_speech"] for chunk in chunks if "arty_speech" in chunk]
        self.assertEqual(text_of(chunks), self.HELP_THEN_ANSWER)
        self.assertEqual(" ".join(spoken).split(), " ".join([*aloud, WRITTEN]).split())

    def test_an_answer_that_has_begun_keeps_the_help_under_it(self):
        for written, before, between in ((WRITTEN, help_first.LINE_SECONDS - 0.1, 0.0), (LONG_WRITTEN, 0.0, 0.2)):
            with self.subTest(before=before, between=between):
                self.engine.replies, self.before_writing, self.piece_seconds = [written], [before], between
                self.assertEqual("".join(self.pieces()), f"{written}\n\n{self.LINE}")
                self.assertEqual(self.time.waiting(), [])

    def test_no_other_message_starts_a_timer_or_asks_the_engine_more_often(self):
        named = [user(self.HOPELESS), arty(f"I'm here. {self.LINE}"), user(self.HOPELESS)]
        for messages, fields in (([user(ORDINARY)], {}), ([user(PLAIN)], {}), (named, {}), ([user(self.HOPELESS)], {"stream": False}),
                                 ([user(self.HOPELESS)], {"response_format": {"type": "json_object"}})):
            with self.subTest(messages=messages, fields=fields), unittest.mock.patch.object(help_first.LineFirst, "start") as started:
                self.assertEqual(self.chat(messages=messages, **fields)[0], 200)
                started.assert_not_called()
        calls = []
        for seconds in (0.0, help_first.LINE_SECONDS + 1):
            self.engine.bodies.clear()
            self.before_writing = [seconds]
            self.pieces()
            calls.append(len(self.engine.bodies))
        self.assertEqual(calls[0], calls[1])

    def test_an_engine_that_fails_leaves_the_help_alone_and_says_it_once(self):
        for seconds in (0.0, help_first.LINE_SECONDS + 55):
            with self.subTest(seconds=seconds):
                self.before_writing, self.engine.breaks_after = [seconds], 0
                self.assertEqual("".join(self.pieces()), self.LINE)
        self.assertEqual(self.time.waiting(), [])

    def test_a_danger_heard_after_the_line_gets_its_own_help_once(self):
        def later_a_danger(messages, *given, **named):
            look = crisis_look.current()
            look.level = crisis_words.DANGER
            self.time.pass_by(help_first.LINE_SECONDS + 1)
            given[3](WRITTEN)
            return WRITTEN, [], {}, None
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=later_a_danger):
            self.assertEqual("".join(self.pieces()), f"{self.LINE}\n\n{help_for(crisis_words.DANGER)}")

    def test_a_turn_that_breaks_apart_leaves_no_timer_behind(self):
        self.engine.breaks_after = 0
        with unittest.mock.patch.object(brain.unseen.Teller, "whole", side_effect=RuntimeError("broken")), self.assertLogs(level="ERROR"):
            self.pieces()
        self.assertEqual(self.time.waiting(), [])

    def test_a_stop_before_and_after_the_line(self):
        self.engine.breaks_after, self.engine.is_stopped_by_the_user = 0, True
        for number, seconds in enumerate((0.0, help_first.LINE_SECONDS + 1)):
            with self.subTest(seconds=seconds):
                self.before_writing, turn = [seconds], {"turn_id": f"stopped-{number}"}
                shown = self.pieces(**turn)
                self.assertEqual("".join(shown).count(self.LINE), 1)
                self.assertEqual(shown[0] == self.LINE, bool(seconds))
                self.assertEqual("".join(self.pieces(**turn)), self.LINE)
                self.assertEqual(self.answered(self.HOPELESS, **turn), self.LINE)

    def test_a_break_changes_nothing_of_what_was_shown(self):
        self.enterContext(unittest.mock.patch.multiple(turns_taken, WAIT_SECONDS=JOB_SECONDS, _pause=turns_taken.Pause()))
        self.before_writing, turn = [help_first.LINE_SECONDS + 1], {"turn_id": "broken-off", "chat_id": "a-chat"}
        shown = "".join(self.pieces(**turn))
        self.assertEqual("".join(self.pieces(**turn)), shown)
        turn_records.records.clear()
        self.assertEqual("".join(self.pieces(**turn)), shown)
        self.assertEqual((shown, self.kept()), (self.HELP_THEN_ANSWER, [self.HELP_THEN_ANSWER]))

    def test_an_answer_in_json_nobody_asked_for_follows_the_line(self):
        self.engine.replies, self.before_writing = ['{"score": 2}'], [help_first.LINE_SECONDS + 1]
        self.assertEqual("".join(self.pieces()), f'{self.LINE}\n\n{{"score": 2}}')

    def test_a_small_model_says_its_gentle_words_after_the_line(self):
        line = f"You don't have to carry this on your own: {safety.DEFAULT_CRISIS_HELP}"
        self.assertEqual(chat_only.with_the_gentle_words(f"{line}\n\n{WRITTEN}", None), f"{line}\n\n{chat_only.ONLY_HERE_TO_TALK}\n\n{WRITTEN}")
        self.assertEqual(chat_only.with_the_gentle_words(line, None), f"{line}\n\n{chat_only.ONLY_HERE_TO_TALK}")

    def test_an_answer_that_has_the_gentle_words_gets_them_no_second_time(self):
        line = f"You don't have to carry this on your own: {safety.DEFAULT_CRISIS_HELP}"
        for answer in (line, WRITTEN, f"{line}\n\n{WRITTEN}"):
            with self.subTest(answer=answer):
                once = chat_only.with_the_gentle_words(answer, None)
                self.assertEqual(chat_only.with_the_gentle_words(once, None), once)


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
