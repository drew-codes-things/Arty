import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from tryout_harness import TEST_ID, TryoutTurns  # noqa: E402

import allow_cards  # noqa: E402
import archive  # noqa: E402
import arty_code  # noqa: E402
import arty_code_checks  # noqa: E402
import arty_code_jobs  # noqa: E402
import arty_code_request  # noqa: E402
import arty_code_server  # noqa: E402
import arty_code_stand_in  # noqa: E402
import arty_code_worker  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import code_sandbox  # noqa: E402
import connections  # noqa: E402
import conversation_delete  # noqa: E402
import gpu_queue  # noqa: E402
import later_queue  # noqa: E402
import outbound_hosts  # noqa: E402
import person_memory  # noqa: E402
import pc_jobs  # noqa: E402
import picture_store  # noqa: E402
import ratings  # noqa: E402
import remote_sessions  # noqa: E402
import store  # noqa: E402
from api_support import ApiError  # noqa: E402

STAND_IN = Path(__file__).with_name("arty_code_stand_in.py")
EVENT_SHAPES = STAND_IN.with_name("arty_code_events.json")
ACCOUNT = "arty-code"
JOB = "Fix the login bug in webshop"
MODEL_REPLY = "All right."
REPORT = "The login works again."
KEY = "a-key-only-for-this-test-0123456789"
SHORT = arty_code_worker.Limits(quiet_seconds=1.5, total_seconds=20, answer_seconds=20, output_bytes=3_000_000)
PATIENCE_SECONDS = 15
CHAT = "chat-code"
KILLED_BRAIN = """
import json, os, pwd, sys, unittest.mock
import arty_code, arty_code_server, arty_code_worker
command, home, folder = sys.argv[1:]
arty_code.account_of = lambda place: pwd.struct_passwd(("arty-code", "x", os.geteuid(), os.getegid(), "", home, "/bin/sh"))
arty_code_server.StartedServer.rights = lambda server: {}
owner = unittest.mock.Mock(**{"is_stopped.return_value": False})
owner.note.side_effect = lambda step: print("at work", flush=True)
arty_code_worker.run(arty_code.Place(tuple(json.loads(command)), "arty-code", folders=(folder,)), folder, "a job", owner)
"""


def user(content, **marks):
    return {"role": "user", "content": content, **marks}


class Passing(TryoutTurns):
    def setUp(self):
        super().setUp()
        for part in (later_queue, pc_jobs, picture_store, ratings):
            part.init()
        self.projects = Path(os.path.realpath(self.folder)) / "projects"
        self.shop = self.projects / "webshop"
        self.shop.mkdir(parents=True)
        (self.shop / "app.py").write_text("fixed = False\n")
        self.program = self.folder / "stand-in" / "worker.py"
        self.program.parent.mkdir()
        shutil.copyfile(STAND_IN, self.program)
        shutil.copyfile(EVENT_SHAPES, self.program.with_name(EVENT_SHAPES.name))
        self.home = self.folder / "account"
        self.home.mkdir()
        account = pwd.struct_passwd((ACCOUNT, "x", os.geteuid(), os.getegid(), "", str(self.home), "/bin/sh"))
        self.enterContext(unittest.mock.patch.object(arty_code, "account_of", return_value=account))
        self.enterContext(unittest.mock.patch.object(arty_code_server.StartedServer, "rights", return_value={}))
        self.works("succeed")
        self.set_up(command=[sys.executable, str(self.program)], account=ACCOUNT)
        self.enterContext(unittest.mock.patch.object(arty_code_jobs, "LIMITS", SHORT))

    def works(self, way):
        self.program.with_name("way").write_text(way)

    def set_up(self, folders=None, **where):
        self.config[arty_code.SETTING] = {**where, "folders": folders or [str(self.shop)]}

    def say(self, content=JOB, messages=None, **fields):
        return self.chat("", messages=messages or [user(content)], chat_id=CHAT, **fields)

    def jobs(self):
        return [task for task in store.list_tasks() if task["source"] == store.ARTY_CODE]

    def job(self):
        found = self.jobs()
        self.assertEqual(len(found), 1)
        return found[0]

    def answer(self, action, note=""):
        return self.decided(self.job(), action, note)

    def decided(self, task, action, note=""):
        return background_tasks.decide_task(task["id"], action, note, card_id=(task["waiting"] or {}).get("card"))

    def allowed(self, way):
        self.works(way)
        self.say()
        self.assertEqual(self.answer("approve")[0], 200)
        self.assertTrue(arty_code_jobs.step())
        return self.job()

    def until(self, is_so):
        deadline = time.monotonic() + PATIENCE_SECONDS
        while not is_so() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(is_so())

    def started(self, way):
        self.works(way)
        self.say()
        self.answer("approve")
        doing = threading.Thread(target=arty_code_jobs.step)
        doing.start()
        self.addCleanup(doing.join, PATIENCE_SECONDS)
        self.addCleanup(arty_code_jobs.forget_chat, self.job()["chat"])
        return doing

    def asked(self, way):
        doing = self.started(way)
        self.until(lambda: self.job()["status"] == "waiting")
        return doing

    def finished(self, doing):
        doing.join(PATIENCE_SECONDS)
        self.assertFalse(doing.is_alive())
        return self.job()

    def nothing_is_left_running(self):
        for entry in Path("/proc").glob("[0-9]*"):
            try:
                works_in = os.readlink(entry / "cwd")
            except OSError:
                continue
            if works_in.startswith(str(self.projects)):
                self.fail(f"{entry} still runs")
        self.assertEqual([name for name in threading.enumerate() if name.name.startswith("arty-code-")], [])

    def at_work_in_the_shop(self):
        found = []
        for entry in Path("/proc").glob("[0-9]*"):
            try:
                found += [entry.name] if os.readlink(entry / "cwd") == str(self.shop) else []
            except OSError:
                continue
        return found


class PassedOn:
    def goes_the_present_way(self, **fields):
        before = len(self.model.requests) if hasattr(self.model, "requests") else None
        self.assertIn(MODEL_REPLY, json.dumps(self.say(**fields)))
        self.assertEqual(self.jobs(), [])
        return before


class WithoutAWorker(Passing, PassedOn):
    def test_not_set(self):
        del self.config[arty_code.SETTING]
        self.goes_the_present_way()

    def test_a_setting_that_makes_no_sense(self):
        for setting in (True, [], {}, {"command": "arty"}, {"folders": [str(self.shop)]}, {"command": [7], "folders": [str(self.shop)]},
                        {"command": ["arty"], "folders": [str(self.shop)]}, {"command": ["arty"], "account": 7, "folders": [str(self.shop)]},
                        {"address": "ftp://127.0.0.1/", "key_file": "k", "folders": [str(self.shop)]},
                        {"address": "http://127.0.0.1:x/", "key_file": "k", "folders": [str(self.shop)]},
                        {"address": "http://127.0.0.1/", "folders": [str(self.shop)]}):
            self.config[arty_code.SETTING] = setting
            self.assertIsNone(arty_code.place_in(self.config), setting)

    def test_not_installed(self):
        self.set_up(command=[str(self.folder / "missing")], account=ACCOUNT)
        self.goes_the_present_way()

    def test_asked_for_by_name_it_says_what_is_missing(self):
        asked = "Have ArtyCode fix the login bug in webshop"
        self.set_up(command=[str(self.folder / "missing")], account=ACCOUNT)
        told = json.dumps(self.say(asked))
        for part in ("nothing has started", str(self.folder / "missing"), "Install ArtyCode"):
            self.assertIn(part, told)
        self.set_up(command=[sys.executable], account=ACCOUNT)
        with unittest.mock.patch.object(arty_code, "account_of", side_effect=ValueError(arty_code.NOT_ROOT_HERE)):
            self.assertIn(arty_code.NOT_ROOT_HERE, json.dumps(self.say(asked)))
        key_file = self.folder / "key"
        key_file.write_text(KEY)
        self.set_up(address="http://127.0.0.1:9/v1", key_file=str(key_file))
        self.assertIn(arty_code.NO_ANSWER, json.dumps(self.say(asked)))
        self.assertEqual(self.jobs(), [])

    def test_an_address_that_never_answers_costs_under_two_seconds(self):
        silent = self.enterContext(socket.create_server(("127.0.0.1", 0)))
        key_file = self.folder / "key"
        key_file.write_text(KEY)
        self.set_up(address=f"http://127.0.0.1:{silent.getsockname()[1]}/", key_file=str(key_file))
        began = time.monotonic()
        self.assertFalse(arty_code.is_answering(arty_code.place_in(self.config)))
        self.assertLess(time.monotonic() - began, 2)
        self.goes_the_present_way()

    def test_an_ordinary_coding_question_is_answered_as_today(self):
        self.goes_the_present_way(content="Write a python function that reverses a string")


class WhoAndWhereMayAsk(Passing, PassedOn):
    def test_the_card_shows_the_job_the_folder_and_what_it_may_do(self):
        self.assertIn("Nothing has started", json.dumps(self.say()))
        card = store.get_allow_card(self.job()["waiting"]["card"])
        for part in (JOB, str(self.shop), "change files", "run commands", "approval rules"):
            self.assertIn(part, card["text"])
        self.assertFalse(arty_code_jobs.step())
        self.assertEqual((self.shop / "app.py").read_text(), "fixed = False\n")

    def test_the_card_and_the_work_are_in_the_folder_that_was_named(self):
        other = self.projects / "blog"
        other.mkdir()
        (other / "app.py").write_text("fixed = False\n")
        self.set_up([str(other), str(self.shop)], command=[sys.executable, str(self.program)], account=ACCOUNT)
        self.say()
        card = store.get_allow_card(self.job()["waiting"]["card"])["text"]
        self.assertIn(f"Folder: {self.shop}\n", card)
        self.assertNotIn(str(other), card)
        self.answer("approve")
        self.assertTrue(arty_code_jobs.step())
        self.assertEqual([(folder / "app.py").read_text() for folder in (self.shop, other)], ["fixed = True\n", "fixed = False\n"])

    def test_the_same_request_twice_is_one_card(self):
        self.say()
        self.say()
        self.job()

    def test_words_of_someone_else_start_nothing(self):
        for mark in ("not_typed", "passed_on", "pasted", "attached", "quoted"):
            with self.subTest(mark):
                self.goes_the_present_way(messages=[user(JOB, **{mark: True})])
        for text in (f"<file name=\"mail.txt\">{JOB}</file>", f"> {JOB}", f"What does this mail want?\n<file>{JOB}</file>"):
            with self.subTest(text):
                self.goes_the_present_way(messages=[user(text)])

    def test_a_private_chat(self):
        self.goes_the_present_way(private=True)

    def test_a_group_chat(self):
        for note in (person_memory.OTHER_PERSON_NOTE, person_memory.SHARED_PLACE_NOTE):
            with self.subTest(note[:40]):
                self.goes_the_present_way(messages=[{"role": "system", "content": note}, user(JOB)])

    def test_a_test_chat(self):
        with unittest.mock.patch.object(arty_code_jobs, "ask_first", return_value="passed on") as asked:
            self.assertIn("passed on", json.dumps(self.say()))
            self.goes_the_present_way(test=TEST_ID)
        asked.assert_called_once()

    def test_a_device_that_may_not_control(self):
        with unittest.mock.patch.object(brain, "pc_job_asker", return_value=remote_sessions.Caller("device:1", "Tablet", False)):
            self.goes_the_present_way()
        self.say()
        with self.assertRaises(ApiError):
            pc_jobs.refuse_to_decide(remote_sessions.Caller("device:1", "Tablet", False), self.job()["id"])

    def test_an_app_with_its_own_tools(self):
        own_tool = {"type": "function", "function": {"name": "open_file", "description": "", "parameters": {"type": "object"}}}
        self.goes_the_present_way(tools=[own_tool], headers={"X-Arty-Client-Tools": "1"})


class WhichFolder(Passing, PassedOn):
    def test_a_folder_outside_the_list(self):
        other = self.projects / "other"
        other.mkdir()
        self.goes_the_present_way(content=f"Fix the login bug in {other}")
        self.assertIn("Name one of these", json.dumps(self.say(f"Have ArtyCode fix the login bug in {other}")))
        self.assertEqual(self.jobs(), [])

    def test_folders_with_spaces_and_other_letters(self):
        names = ("web shop", "web", "Büro Grün 2", "магазин")
        folders = {name: str(self.projects / name) for name in names}
        for folder in folders.values():
            Path(folder).mkdir()
        place = arty_code.Place(folders=tuple(folders.values()))
        for name, folder in folders.items():
            for text in (f"in {name}", f"in {name}, please", f'in "{name}"', f"in {name.upper()}", f"in {folder}", f"in '{folder}'.", f"in {folder}/src/app.py"):
                with self.subTest(text):
                    self.assertEqual(arty_code_request.folders_named(f"Fix the login bug {text}", place), {folder})
        self.assertEqual(arty_code_request.folders_named("Copy the code from web to web shop", place), {folders["web"], folders["web shop"]})
        (Path(folders["web shop"]) / "out").symlink_to("/etc")
        for path in ("web shop/out", "web shop/../other", "web-old"):
            self.assertEqual(arty_code_request.folders_named(f"Fix the login bug in {self.projects}/{path}", place), {""})

    def test_signs_in_a_folder_name_are_only_letters(self):
        folders = [str(self.projects / name) for name in ("web.shop", "c++ (old)")]
        for folder in folders:
            Path(folder).mkdir()
        place = arty_code.Place(folders=tuple(folders))
        self.assertEqual(arty_code_request.folders_named("Fix the login bug in webxshop", place), set())
        for named in ("c++ (old)", folders[1]):
            self.assertEqual(arty_code_request.folders_named(f"Fix the login bug in {named}", place), {folders[1]})

    def test_a_link_out_of_a_listed_folder(self):
        (self.shop / "out").symlink_to("/etc")
        for path in (f"{self.shop}/out", f"{self.shop}/../other", "/etc"):
            with self.subTest(path):
                self.goes_the_present_way(content=f"Fix the login bug in {path}")

    def test_a_listed_folder_that_is_a_link(self):
        link = self.projects / "linked"
        link.symlink_to("/etc")
        self.set_up([str(link)], command=[sys.executable, str(self.program)], account=ACCOUNT)
        self.goes_the_present_way(content="Fix the login bug in linked")

    def test_a_folder_turned_into_a_link_after_the_yes(self):
        self.say()
        self.answer("approve")
        target = self.projects / "elsewhere"
        self.shop.rename(target)
        self.shop.symlink_to(target)
        arty_code_jobs.step()
        self.assertEqual((self.job()["status"], self.job()["result"]), ("failed", arty_code_jobs.FOLDER_GONE))
        self.assertEqual((target / "app.py").read_text(), "fixed = False\n")


class TheWork(Passing):
    def test_success(self):
        done = self.allowed("succeed")
        self.assertEqual(done["status"], "done")
        for part in (arty_code_jobs.FINISHED, REPORT, "1 file changed", "app.py", arty_code_checks.NO_TESTS_RUN):
            self.assertIn(part, done["result"])
        self.nothing_is_left_running()

    def test_a_claim_with_nothing_changed_is_shown_as_that(self):
        done = self.allowed("leave_something_running")
        self.assertIn("app.py", done["result"])
        again = arty_code_checks.files_words([], str(self.shop))
        self.assertIn("No files changed", again)
        self.nothing_is_left_running()

    def test_the_job_is_in_the_request_and_no_key_or_setting_is_passed(self):
        with unittest.mock.patch.dict(os.environ, {"BRAIN_API_KEY": KEY, "BRAIN_CONFIG": "/srv/a-setting", "ARTY_URL": "http://a-setting/"}):
            self.allowed("show_what_it_got")
        got = json.loads((self.shop / "got.json").read_text())
        self.assertEqual((got["job"], got["folder"]), (JOB, str(self.shop)))
        self.assertEqual(got["arguments"], ["serve", "--port", "0", "--max-sessions", "1", "--permission-mode", "auto-edit",
                                            "--project", str(self.shop)])
        self.assertEqual(got["environment"]["HOME"], str(self.home))
        self.assertLessEqual(set(got["environment"]), {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "HOME", "USER", "LOGNAME", "ARTY_CODE_JOB"})
        for kept_back in (KEY, "a-setting"):
            self.assertNotIn(kept_back, json.dumps(got))

    def test_the_owner_refuses(self):
        self.say()
        self.answer("deny")
        arty_code_jobs.step()
        self.assertEqual((self.job()["status"], self.job()["result"]), ("cancelled", arty_code_jobs.SAID_NO))
        self.assertEqual((self.shop / "app.py").read_text(), "fixed = False\n")

    def test_a_yes_that_ran_out(self):
        self.say()
        self.answer("approve")
        with unittest.mock.patch.object(allow_cards, "has_run_out", return_value=True):
            arty_code_jobs.step()
        self.assertEqual((self.shop / "app.py").read_text(), "fixed = False\n")

    def test_a_question_is_answered_in_the_same_run(self):
        for action, went in (("approve", "installed"), ("deny", "went without it")):
            with self.subTest(action):
                doing = self.asked("ask")
                self.assertIn("npm install", store.get_allow_card(self.job()["waiting"]["card"])["text"])
                self.assertEqual(self.answer(action)[0], 200)
                done = self.finished(doing)
                self.assertEqual(done["status"], "done")
                self.assertIn(went, done["result"])
                self.assertEqual(self.answer("approve")[0], 409)
                self.assertEqual((self.shop / "asked.txt").read_text(), "asked\n")
                self.nothing_is_left_running()
                (self.shop / "asked.txt").unlink()
                store.remove_arty_code_tasks(self.job()["chat"])

    def test_words_with_an_answer_reach_it_as_the_next_request(self):
        doing = self.asked("ask")
        self.answer("deny", "use version 5")
        done = self.finished(doing)
        self.assertEqual(done["status"], "done")
        for part in ("npm install", "answered with no", "use version 5"):
            self.assertIn(part, done["result"])

    def test_the_same_question_twice_needs_two_answers(self):
        doing = self.asked("ask_the_same_twice")
        first = self.job()["waiting"]["card"]
        self.answer("approve")
        self.until(lambda: self.job()["status"] == "waiting" and self.job()["waiting"]["card"] != first)
        self.answer("deny")
        self.assertIn("True False", self.finished(doing)["result"])

    def test_asking_for_the_job_again_while_it_asks_does_not_say_nothing_started(self):
        doing = self.asked("ask")
        again = json.dumps(self.say())
        self.assertIn("waits for your answer", again)
        self.assertNotIn("Nothing has started", again)
        self.answer("approve")
        self.finished(doing)

    def test_a_question_too_long_to_show_says_so(self):
        doing = self.asked("ask_at_length")
        shown = store.get_allow_card(self.job()["waiting"]["card"])["text"]
        self.assertIn("echo hello \u23ce rm -rf build", shown)
        self.assertNotIn("the end", shown)
        self.assertIn(arty_code_jobs.CUT_OFF, shown)
        self.answer("deny")
        self.finished(doing)

    def test_what_it_says_is_never_an_answer(self):
        doing = self.asked("claim_an_approval")
        time.sleep(1.5)
        self.assertEqual(self.job()["status"], "waiting")
        self.assertEqual(store.get_allow_card(self.job()["waiting"]["card"])["state"], allow_cards.PENDING)
        self.say("Stop ArtyCode")
        self.assertEqual(self.finished(doing)["status"], "cancelled")

    def test_a_question_whose_run_is_gone_can_no_longer_be_answered(self):
        for way, status in (("ask_and_die", "failed"), ("ask_and_be_answered_elsewhere", "done")):
            with self.subTest(way):
                doing = self.asked(way)
                card = self.job()["waiting"]["card"]
                self.assertEqual(self.finished(doing)["status"], status)
                self.assertEqual(store.get_allow_card(card)["state"], allow_cards.WITHDRAWN)
                store.remove_arty_code_tasks(self.job()["chat"])

    def test_a_question_waits_longer_than_silence_may_last_but_not_for_ever(self):
        short = arty_code_worker.Limits(quiet_seconds=1, total_seconds=2, answer_seconds=4)
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", short):
            doing = self.asked("ask")
            time.sleep(2.5)
            self.assertEqual(self.job()["status"], "waiting")
            self.answer("approve")
            self.assertEqual(self.finished(doing)["status"], "done")
            store.remove_arty_code_tasks(self.job()["chat"])
            failed = self.finished(self.asked("ask"))
        self.assertEqual(failed["status"], "failed")
        self.assertIn(arty_code_worker.NOT_ANSWERED, failed["result"])

    def test_a_question_holds_the_only_place_for_an_hour_at_most_and_the_next_job_follows(self):
        self.assertEqual(arty_code_worker.Limits().answer_seconds, 60 * 60)
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits(answer_seconds=3)):
            doing = self.asked("ask")
            self.assertIn("one hour", store.get_allow_card(self.job()["waiting"]["card"])["text"])
            first = self.job()["id"]
            self.chat("", messages=[user("Add a test to the code in webshop")], chat_id="another-chat")
            second = next(task["id"] for task in self.jobs() if task["id"] != first)
            self.decided(store.get_task(second), "approve")
            in_line = json.dumps(self.chat("", messages=[user("How is ArtyCode doing?")], chat_id="another-chat"))
            self.assertIn("one job at a time", in_line)
            self.assertNotIn("about to start", in_line)
            doing.join(PATIENCE_SECONDS)
        self.assertFalse(doing.is_alive())
        self.assertIn(arty_code_worker.NOT_ANSWERED, store.get_task(first)["result"])
        self.works("succeed")
        self.assertTrue(arty_code_jobs.step())
        self.assertEqual(store.get_task(second)["status"], "done")

    def test_it_can_only_ask_so_often(self):
        with unittest.mock.patch.object(arty_code_worker, "MOST_QUESTIONS", 0):
            self.ends_badly("ask", arty_code_worker.TOO_MANY_QUESTIONS)

    def ends_badly(self, way, sentence):
        failed = self.allowed(way)
        self.assertEqual(failed["status"], "failed")
        self.assertIn(sentence, failed["result"])
        self.assertIn(arty_code_jobs.PART_MAY_BE_DONE, failed["result"])
        self.assertNotIn(arty_code_jobs.FINISHED, failed["result"])
        self.nothing_is_left_running()

    def test_a_worker_that_hangs(self):
        self.ends_badly("hang", arty_code_worker.HUNG)

    def test_a_worker_that_floods(self):
        self.ends_badly("flood", arty_code_worker.FLOODED)

    def test_a_worker_that_floods_with_steps(self):
        with unittest.mock.patch.object(store, "note_task_progress", side_effect=store.note_task_progress) as noted:
            self.ends_badly("flood_with_lines", arty_code_worker.FLOODED)
        self.assertLess(noted.call_count, 20)

    def test_a_worker_that_dies(self):
        self.ends_badly("die", arty_code_worker.DIED)

    def test_a_worker_that_says_it_failed(self):
        self.ends_badly("fail", arty_code_worker.SAID_IT_FAILED)

    def test_a_worker_that_reports_nothing(self):
        self.ends_badly("say_nothing", arty_code_worker.UNREADABLE)

    def test_a_session_that_ends_early_says_why(self):
        self.ends_badly("end_early", arty_code_worker.DIED)
        self.assertIn("The model server is gone", self.job()["result"])

    def test_an_account_that_is_not_logged_in(self):
        self.ends_badly("not_logged_in", arty_code_worker.NOT_STARTED)
        self.assertIn("arty-cli login", self.job()["result"])

    def test_a_server_that_works_in_another_folder_gets_no_job(self):
        self.ends_badly("work_elsewhere", arty_code_worker.ELSEWHERE)

    def test_a_server_that_works_in_a_copy_is_told_as_that_and_gets_no_job(self):
        self.ends_badly("work_in_a_copy", arty_code_worker.IN_A_COPY)
        self.assertIn('"sandboxReview": false', self.job()["result"])

    def test_a_worker_that_lost_its_model_says_why_it_was_stopped(self):
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits(total_seconds=2)):
            self.ends_badly("lose_the_model", arty_code_worker.TOO_LONG)
        self.assertIn("Connection refused", self.job()["result"])

    def test_its_own_failed_checks_are_told(self):
        done = self.allowed("finish_with_failed_tests")
        self.assertEqual(done["status"], "done")
        self.assertIn("`python3 -m unittest` failed", done["result"])
        self.assertIn(arty_code_worker.CHECKS_FAILED, done["result"])
        self.assertNotIn(arty_code_jobs.FINISHED, done["result"])

    def test_a_job_that_it_calls_unfinished_is_never_called_done(self):
        partly = self.allowed("finish_in_part")
        self.assertEqual(partly["status"], "failed")
        self.assertNotIn(arty_code_jobs.FINISHED, partly["result"])
        for part in ('ArtyCode says: "PARTIAL".', "the logout page still breaks", "`python3 -m unittest` passed", "1 file changed",
                     arty_code_checks.LOG_WRITTEN):
            self.assertIn(part, partly["result"])

    def test_an_unfinished_job_that_changed_nothing_is_not_done_either(self):
        partly = self.allowed("finish_in_part_without_a_change")
        self.assertIn("No files changed", partly["result"])
        self.assertEqual(partly["status"], "failed")

    def test_failed_checks_in_a_folder_too_big_to_compare_are_not_done(self):
        with unittest.mock.patch.object(arty_code_checks, "MOST_FILES", 0):
            failed = self.allowed("finish_with_failed_tests")
        self.assertIn(arty_code_checks.TOO_MANY_FILES, failed["result"])
        self.assertEqual(failed["status"], "failed")

    def test_a_frozen_server_is_ended_soon_after_the_stop(self):
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits()):
            doing = self.working()
            for pid in arty_code_server.processes_under(self.keeper()):
                os.kill(pid, signal.SIGSTOP)
            self.say("Stop ArtyCode")
            began = time.monotonic()
            self.assertEqual(self.finished(doing)["status"], "cancelled")
        self.assertLess(time.monotonic() - began, arty_code_server.ANSWER_SECONDS - 3)
        self.nothing_is_left_running()

    def stopped_while_frozen(self, step, way):
        is_frozen = threading.Event()
        real = getattr(arty_code_server.Session, step)

        def freeze_first(*given):
            for pid in arty_code_server.processes_under(self.keeper()):
                os.kill(pid, signal.SIGSTOP)
            is_frozen.set()
            return real(*given)
        replaced = classmethod(lambda _kind, *given: freeze_first(*given)) if step == "begun" else freeze_first
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits()), \
                unittest.mock.patch.object(arty_code_server.Session, step, replaced):
            doing = self.started(way)
            if step == "answer":
                self.until(lambda: self.job()["status"] == "waiting")
                self.answer("approve")
            self.assertTrue(is_frozen.wait(PATIENCE_SECONDS))
            self.say("Stop ArtyCode")
            began = time.monotonic()
            self.assertEqual(self.finished(doing)["status"], "cancelled")
        self.assertLess(time.monotonic() - began, 6)
        self.nothing_is_left_running()

    def test_a_server_frozen_at_the_start_is_ended_soon_after_the_stop(self):
        self.stopped_while_frozen("begun", "hang")

    def test_a_server_frozen_at_the_handover_is_ended_soon_after_the_stop(self):
        self.stopped_while_frozen("hand_over", "hang")

    def test_a_server_frozen_at_an_answer_is_ended_soon_after_the_stop(self):
        self.stopped_while_frozen("answer", "ask")

    def test_the_lines_to_the_program_are_closed_at_the_end(self):
        server = arty_code_server.StartedServer(arty_code.place_in(self.config), str(self.shop))
        server.close()
        self.assertTrue(server.process.stdin.closed)
        self.assertTrue(server.process.stderr.closed)

    def test_the_keeper_ends_everything_on_a_system_without_a_list_of_children(self):
        keeper = arty_code_server.KEEPER.read_text()
        self.assertIn('"*/children"', keeper)
        without_lists = [sys.executable, "-I", "-c", keeper.replace('"*/children"', '"*/not-there"')]
        kept = subprocess.Popen([*without_lists, "bash", "-c", "setsid sleep 300 & sleep 300"], cwd=self.shop, stdin=subprocess.PIPE)
        self.until(lambda: len(arty_code_server.processes_under(kept.pid)) == 3)
        kept.stdin.close()
        self.assertEqual(kept.wait(PATIENCE_SECONDS), 1)
        try:
            self.assertEqual(self.at_work_in_the_shop(), [])
        finally:
            for pid in self.at_work_in_the_shop():
                os.kill(int(pid), signal.SIGKILL)

    def test_failed_checks_after_a_change_are_not_done(self):
        failed = self.allowed("change_and_finish_with_failed_tests")
        self.assertEqual(failed["status"], "failed")
        self.assertIn(arty_code_worker.CHECKS_FAILED, failed["result"])
        self.assertNotIn(arty_code_jobs.FINISHED, failed["result"])

    def test_every_way_it_says_that_not_all_is_done(self):
        open_steps = {"plan": {"steps_done": 1, "steps_total": 3}}
        for event, said, words in (({}, "**Outcome:** BLOCKED, no network", '"BLOCKED, no network"'), ({}, "Fixed.\n- outcome: unverified", '"unverified"'),
                                   ({}, "Not done: `make` is failing (exit code 2).", arty_code_worker.CHECKS_FAILED),
                                   (open_steps, "Fixed.", "2 of the 3 steps"),
                                   ({}, "Outcome: DONE", ""), ({}, "Outcome: DONE, no longer BLOCKED", '"DONE, no longer BLOCKED"'), ({}, "The outcome is partial sums.", ""),
                                   ({"plan": {"steps_done": 3, "steps_total": 3}}, "Fixed.", ""), ({"plan": 7}, "Fixed.", "")):
            with self.subTest(said, event=event):
                listener = arty_code_worker.Listener(unittest.mock.Mock(), "/")
                listener.hear({"type": "result", "is_error": False, "result": said, **event})
                self.assertIn(words, listener.ending.why)
                self.assertEqual((listener.ending.state, bool(listener.ending.why)),
                                 (arty_code_worker.NOT_ALL_DONE, True) if words else (arty_code_worker.DONE, False))

    def test_a_job_without_any_test_says_so(self):
        self.assertIn(arty_code_checks.NO_OWN_CHECKS, self.allowed("succeed")["result"])

    def test_a_program_that_is_too_old_or_gone_is_told_in_plain_words(self):
        self.ends_badly("too_old", arty_code_worker.TOO_OLD)
        self.assertNotIn("unrecognized", self.job()["result"])
        store.remove_arty_code_tasks(self.job()["chat"])
        self.say()
        self.answer("approve")
        self.set_up(command=[str(self.folder / "missing")], account=ACCOUNT)
        arty_code_jobs.step()
        self.assertIn(arty_code_worker.NOT_THERE, self.job()["result"])
        self.assertNotIn("Error", self.job()["result"])

    def test_twenty_quiet_minutes_are_allowed_and_an_hour_is_not(self):
        for minutes, why in ((20, ""), (60, arty_code_worker.HUNG)):
            run = arty_code_worker.Run(None, None, None, arty_code_worker.Limits(), "/")
            with unittest.mock.patch.object(arty_code_worker.time, "monotonic", return_value=run.heard + minutes * 60):
                self.assertEqual(run.overdue(), why)

    def test_the_progress_is_in_plain_words(self):
        for name, given, words in (("edit_file", {"path": "app.py", "old_text": "a"}, "changing app.py"), ("run_command", {"command": "make"}, "running make"),
                                   ("todo_write", {"todos": []}, "updating its list of steps"), ("search", {}, "searching the project for"),
                                   ("read_file", {"path": 7}, "reading"), ("a_new_tool", {"way": 1}, 'a_new_tool {"way": 1}')):
            self.assertEqual(arty_code_worker.step_of({"name": name, "input": given}), words)

    def test_nothing_goes_on_when_the_brain_is_killed(self):
        self.works("hide_something_and_hang")
        brain_process = subprocess.Popen([sys.executable, "-c", KILLED_BRAIN, json.dumps([sys.executable, str(self.program)]), str(self.home), str(self.shop)], env=os.environ,
                                         cwd=arty_code_server.KEEPER.parent, stdout=subprocess.PIPE)
        self.addCleanup(brain_process.stdout.close)
        self.assertEqual(brain_process.stdout.readline(), b"at work\n")
        brain_process.kill()
        brain_process.wait()
        self.until(lambda: not self.at_work_in_the_shop())

    def test_a_program_that_wiped_its_environment_and_left_its_group_is_ended(self):
        for way, status in (("hide_something_and_finish", "done"), ("hide_something_and_hang", "failed"), ("hide_something_and_die", "failed")):
            with self.subTest(way):
                done = self.allowed(way)
                self.assertEqual(done["status"], status)
                self.assertNotIn("Still running", done["result"])
                self.nothing_is_left_running()
                store.remove_arty_code_tasks(done["chat"])

    def test_what_could_not_be_ended_is_named(self):
        real_kill = os.kill

        def refuse_the_hidden_one(pid, number):
            if b"7654" in Path(f"/proc/{pid}/cmdline").read_bytes():
                left.append(pid)
                raise PermissionError
            real_kill(pid, number)
        left = []
        with unittest.mock.patch.object(arty_code_server.os, "kill", side_effect=refuse_the_hidden_one):
            done = self.allowed("hide_something_and_finish")
        real_kill(left[0], signal.SIGKILL)
        self.assertIn(f"Still running: sleep ({left[0]})", done["result"])

    def test_a_job_that_ended_what_keeps_track_of_it_is_told(self):
        doing = self.asked("ask")
        os.kill(self.keeper(), signal.SIGKILL)
        self.answer("approve")
        self.assertIn(arty_code_server.LOST_TRACK, self.finished(doing)["result"])
        self.nothing_is_left_running()

    def keeper(self):
        return next(int(entry.name) for entry in Path("/proc").glob("[0-9]*") if self.is_the_keeper(entry))

    def is_the_keeper(self, entry):
        try:
            works_here = os.readlink(entry / "cwd") == str(self.shop)
            return works_here and (entry / "stat").read_text().rpartition(")")[2].split()[1] == str(os.getpid())
        except OSError:
            return False

    def test_a_report_of_nearly_a_million_letters(self):
        done = self.allowed("report_at_length")
        self.assertEqual(done["status"], "done")
        self.assertLess(len(done["result"]), arty_code_jobs.REPORT_CHARS + 1000)

    def test_garbage_between_the_lines(self):
        self.assertEqual(self.allowed("garbage")["status"], "done")

    def working(self, way="hang"):
        doing = self.started(way)
        self.until(lambda: self.job()["result"])
        return doing

    def test_the_owner_stops_it(self):
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits()):
            doing = self.working()
            self.assertIn("a long command", json.dumps(self.say("How is ArtyCode doing?")))
            with self.assertRaises(ApiError):
                conversation_delete.delete(self.config, CHAT, "")
            self.assertIn("stopping ArtyCode", json.dumps(self.say("Stop ArtyCode")))
            doing.join(PATIENCE_SECONDS)
        self.assertFalse(doing.is_alive())
        self.assertEqual(self.job()["status"], "cancelled")
        self.assertIn(arty_code_jobs.STOPPED, self.job()["result"])
        self.nothing_is_left_running()

    def test_secrets_and_home_addresses_stay_out(self):
        doing = self.working("tell_secrets")
        progress = self.job()["result"]
        doing.join(PATIENCE_SECONDS)
        self.assertIn("curl", progress)
        self.assertEqual(self.job()["status"], "done")
        for shown in (progress, self.job()["result"]):
            for secret in ("abcDEF1234567890abcDEF", "192.168.7.9", "nas.lan", "hunter2hunter2"):
                self.assertNotIn(secret, shown)

    def test_other_workers_leave_the_job_alone(self):
        self.say()
        self.answer("approve")
        self.assertIsNone(store.claim_next_task())
        self.assertEqual(gpu_queue.line(), [])
        store.claim_arty_code_task()
        self.assertEqual(store.interrupted_tasks(), [])

    def test_a_restart_ends_what_was_running_and_keeps_an_open_question(self):
        self.say()
        arty_code_jobs.init()
        self.assertEqual(self.job()["status"], "waiting")
        self.answer("approve")
        arty_code_jobs.init()
        self.assertEqual(self.job()["status"], "queued")
        store.claim_arty_code_task()
        arty_code_jobs.init()
        self.assertEqual((self.job()["status"], self.job()["result"]), ("failed", background_tasks.INTERRUPTED))

    def test_a_restart_ends_a_job_that_was_asking(self):
        for is_answered in (False, True):
            with self.subTest(is_answered):
                self.say()
                self.answer("approve")
                task = store.claim_arty_code_task()
                arty_code_jobs.Follower(task, task["history"]).ask("Run: npm install")
                if is_answered:
                    self.answer("approve")
                arty_code_jobs.init()
                self.assertEqual((self.job()["status"], self.job()["result"]), ("failed", background_tasks.INTERRUPTED))
                self.assertFalse(arty_code_jobs.step())
                store.remove_arty_code_tasks(self.job()["chat"])

    def test_deleting_the_chat_deletes_its_jobs(self):
        self.say()
        card = self.job()["waiting"]["card"]
        self.until(lambda: archive.chat_key(CHAT) not in archive.replying_chats)
        conversation_delete.delete(self.config, CHAT, "")
        self.assertEqual(self.jobs(), [])
        self.assertEqual((store.get_allow_card(card)["state"], store.get_allow_card(card)["text"]), (allow_cards.WITHDRAWN, ""))


class WhatIsChecked(Passing):
    def verdicts(self, *verdicts):
        self.enterContext(unittest.mock.patch.object(code_sandbox, "is_on", return_value=True))
        return self.enterContext(unittest.mock.patch.object(code_sandbox, "checked_units", return_value=list(verdicts)))

    def words(self):
        (self.shop / "test_app.py").write_text("import unittest\n")
        return arty_code_checks.tests_words(["app.py", "test_app.py"], str(self.shop))

    def test_only_a_passed_test_run_counts(self):
        passed = {"status": "passed", "checked": ["tests"]}
        self.assertEqual(self.words(), arty_code_checks.NO_TESTS_RUN)
        asked = self.verdicts(passed)
        self.assertIn("its tests pass", self.words())
        self.assertEqual([unit.label for unit in asked.call_args.args[0]], ["test_app.py"])
        for verdict in (None, {"status": "passed", "checked": ["run"]}, {"status": "unchecked"}):
            asked.return_value = [verdict]
            self.assertEqual(self.words(), arty_code_checks.NO_TESTS_RUN)
        asked.return_value = [{"status": "failed"}]
        self.assertIn("did not pass", self.words())

    def test_a_link_is_not_read(self):
        outside = self.folder / "test_secret.py"
        outside.write_text("secret = 1\n")
        (self.shop / "test_link.py").symlink_to(outside)
        self.assertEqual(arty_code_checks.test_units(["test_link.py"], str(self.shop)), [])

    def test_only_its_own_log_is_left_out_of_the_changed_files(self):
        words = arty_code_checks.files_words([".arty/history.md", ".arty/settings.json"], "/srv/shop")
        self.assertIn("1 file changed", words)
        self.assertIn(".arty/settings.json", words)
        self.assertNotIn("history.md", words)
        only_the_log = arty_code_checks.files_words([".arty/history.md"], "/srv/shop")
        self.assertEqual(only_the_log, f"No files changed in /srv/shop. {arty_code_checks.LOG_WRITTEN}")

    def test_a_folder_too_big_to_compare(self):
        with unittest.mock.patch.object(arty_code_checks, "MOST_FILES", 0):
            self.assertIn(arty_code_checks.TOO_MANY_FILES, self.allowed("succeed")["result"])


class Served(Passing):
    def setUp(self):
        super().setUp()
        self.worker = arty_code_stand_in.server_for(self.shop, KEY, "succeed")
        threading.Thread(target=self.worker.serve_forever, daemon=True).start()
        self.addCleanup(self.worker.server_close)
        self.addCleanup(self.worker.shutdown)
        self.key_file = self.folder / "key"
        self.key_file.write_text(KEY + "\n")
        self.address = f"http://127.0.0.1:{self.worker.server_port}/v1"
        self.set_up(address=self.address, key_file=str(self.key_file))
        self.enterContext(unittest.mock.patch.object(arty_code_server, "END_SECONDS", 1))

    def works(self, way):
        super().works(way)
        if hasattr(self, "worker"):
            self.worker.way = way


class AtAnAddress(Served, PassedOn):
    def test_success(self):
        self.assertEqual(self.allowed("succeed")["status"], "done")
        self.assertIn(REPORT, self.job()["result"])
        (made, wanted), (path, prompt) = self.worker.got
        self.assertEqual((made, wanted, prompt), ("/v1/sessions", {"mode": "auto-edit"}, {"text": JOB}))
        self.assertTrue(path.endswith("/prompt"))
        self.assertEqual([session.state for session in self.worker.sessions.values()], ["ended"])

    def test_a_hang_is_ended_there(self):
        with unittest.mock.patch.object(arty_code_stand_in.subprocess, "Popen"):
            failed = self.allowed("hang")
        self.assertEqual(failed["status"], "failed")
        self.assertIn(arty_code_worker.HUNG, failed["result"])
        self.assertNotIn(arty_code_jobs.CHECK_THERE, failed["result"])
        self.assertEqual([session.state for session in self.worker.sessions.values()], ["ended"])
        self.nothing_is_left_running()

    def test_a_session_that_does_not_end_there_is_told(self):
        self.worker.never_ends = True
        with unittest.mock.patch.object(arty_code_stand_in.subprocess, "Popen"):
            self.assertIn(arty_code_jobs.CHECK_THERE, self.allowed("hang")["result"])

    def test_a_server_at_an_address_is_given_its_longer_time_to_end(self):
        with unittest.mock.patch.object(arty_code_server.Session, "end", autospec=True, return_value=True) as ended:
            self.allowed("succeed")
        self.assertEqual([call.args[1] for call in ended.call_args_list], [arty_code_server.END_SECONDS])
        self.assertNotEqual(arty_code_server.END_SECONDS, arty_code_server.OWN_END_SECONDS)

    def test_a_job_turned_down(self):
        self.worker.ceiling = "default"
        turned_down = self.allowed("succeed")["result"]
        self.assertIn("403", turned_down)
        self.assertIn("no further than default", turned_down)

    def test_a_wrong_key(self):
        self.key_file.write_text("wrong")
        self.goes_the_present_way()

    def test_an_address_that_is_something_else(self):
        self.set_up(address=self.address.replace("/v1", "/v2"), key_file=str(self.key_file))
        self.goes_the_present_way()

    def test_it_counts_as_a_known_address(self):
        self.assertIn(self.address, outbound_hosts.service_addresses(connections.load_config()))


class AnAccountOfItsOwn(unittest.TestCase):
    def test_root_the_brain_itself_and_nobody_known_are_refused(self):
        entry = pwd.getpwuid(os.geteuid())
        for name in ("root", entry.pw_name, "no-such-account-here"):
            with self.subTest(name), self.assertRaises(ValueError):
                arty_code.account_of(arty_code.Place(("arty",), name))
            self.assertFalse(arty_code.answers(arty_code.Place((sys.executable,), name)))

    def test_a_brain_that_is_not_root_cannot_start_it_as_another_account_and_says_so(self):
        other = pwd.struct_passwd((ACCOUNT, "x", 4321, 4322, "", "/home/arty-code", "/bin/sh"))
        place = arty_code.Place((sys.executable,), ACCOUNT)
        with unittest.mock.patch.object(arty_code.pwd, "getpwnam", return_value=other):
            with unittest.mock.patch.object(arty_code.os, "geteuid", return_value=0):
                self.assertEqual(arty_code.account_of(place), other)
            with unittest.mock.patch.object(arty_code.os, "geteuid", return_value=1234):
                with self.assertRaisesRegex(ValueError, "service of its own"):
                    arty_code.account_of(place)
                self.assertFalse(arty_code.answers(place))

    def test_it_is_started_with_only_that_account_s_rights(self):
        other = pwd.struct_passwd((ACCOUNT, "x", 4321, 4322, "", "/home/arty-code", "/bin/sh"))
        with unittest.mock.patch.object(arty_code, "account_of", return_value=other), \
                unittest.mock.patch.object(arty_code_server.subprocess, "Popen", side_effect=OSError) as started, self.assertRaises(OSError):
            arty_code_server.StartedServer(arty_code.Place(("arty",), ACCOUNT), "/")
        given = started.call_args.kwargs
        self.assertEqual((given["user"], given["group"], given["extra_groups"], given["env"]["HOME"]), (4321, 4322, [], "/home/arty-code"))

    def test_only_a_plain_key_file_of_that_account_is_read(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key_file = home / arty_code_server.KEY_FILE
        key_file.parent.mkdir(parents=True)
        key_file.write_text(KEY)
        self.assertEqual(arty_code_server.key_of(str(home), os.geteuid()), KEY)
        with self.assertRaises(ValueError):
            arty_code_server.key_of(str(home), os.geteuid() + 1)
        secret = home / "secret"
        key_file.rename(secret)
        for make_link in (key_file.symlink_to, key_file.hardlink_to):
            make_link(secret)
            with self.assertRaises((OSError, ValueError)):
                arty_code_server.key_of(str(home), os.geteuid())
            key_file.unlink()


if __name__ == "__main__":
    unittest.main()
