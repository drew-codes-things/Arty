import json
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

from test_review_brain import KEY, Server  # noqa: E402
from test_test_mode import TryoutTurns  # noqa: E402

import allow_cards  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import devices  # noqa: E402
import gpu_queue  # noqa: E402
import helper_jobs  # noqa: E402
import later_queue  # noqa: E402
import pc_job_chat  # noqa: E402
import pc_jobs  # noqa: E402
import queue_tools  # noqa: E402
import person_memory  # noqa: E402
import ratings  # noqa: E402
import secret_scrub  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402

CHAT, TASK = "chat-pc-1", "tidy the downloads folder"
STEP = {"text": "Looking at 40 files", "state": "done"}
WAIT_SECONDS = 5
OWN_ID, OTHER_ID = "study-pc-own-id-0001", "laptop-own-id-000002"
SECRET = "hunter2-hunter2-hunter2"
SENDS = 6
TABLES = ("pcs", "pc_jobs", "tasks", "allow_cards", "later", "approved_devices")


class Jobs(Server):
    def setUp(self):
        super().setUp()
        for part in (share_links, later_queue, ratings, pc_jobs):
            part.init()
        with store.write_lock, store.connect() as connection:
            for table in TABLES:
                connection.execute(f"DELETE FROM {table}")
        pc_jobs._heard.clear()
        self.sent = unittest.mock.patch.object(pc_jobs.notify, "send").start()
        unittest.mock.patch.object(archive, "archive_turn", side_effect=self.keep).start()
        unittest.mock.patch.object(connections, "load_config", return_value={"conversations_dir": self.folder()}).start()
        self.addCleanup(unittest.mock.patch.stopall)
        self.archived = []
        self.phone, self.phone_id = self.linked("Pixel 9")
        self.pc, self.pc_id = self.linked("Study PC")

    def folder(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        return kept.name

    def keep(self, config, asked, answer, tools):
        self.archived.append((archive.current_chat.get(), asked, answer))

    def linked(self, name, may_control=True):
        key = devices.new_device_key()
        number = store.add_device(name, "192.0.2.50", devices.key_hash(key))
        store.set_device_remote_control(number, may_control)
        return key, number

    def call(self, key, method, path, body=None):
        status, sent = self.request(method, f"/v1/pc-jobs{path}", body, {"Authorization": f"Bearer {key}"}, authorised=False)
        return status, json.loads(sent)

    def pc_is_here(self):
        self.assertEqual(self.call(self.pc, "GET", "/next"), (200, {"job": None}))

    def pc_was_silent_for(self, seconds):
        then = time.time() - seconds
        pc_jobs._heard.clear()
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE pcs SET heard = ?", (then,))
            connection.execute("UPDATE pc_jobs SET began = ? WHERE began IS NOT NULL", (then,))
            connection.execute("UPDATE tasks SET created = MIN(created, ?)", (then,))
        started = unittest.mock.patch.object(pc_jobs, "_started", then)
        started.start()

    def ask(self, **fields):
        return self.call(self.phone, "POST", "", {"task": TASK, "chat_id": CHAT, **fields})

    def begun(self, **fields):
        self.pc_is_here()
        number = self.ask(**fields)[1]["id"]
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/start", {})[0], 200)
        return number

    def seen(self, number, key=None):
        return self.call(key or self.phone, "GET", f"/{number}")[1]


class ARunOnThePc(Jobs):
    def test_the_steps_show_on_both_and_the_result_comes_back_to_the_chat(self):
        self.pc_is_here()
        status, asked = self.ask()
        self.assertEqual((status, asked["state"], asked["line"]), (201, "waiting_for_pc", "Sent to Study PC. It hasn't started yet."))
        number = asked["id"]
        self.assertEqual(self.call(self.pc, "GET", "/next")[1]["job"]["task"], TASK)
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/start", {})[1]["state"], "running")
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/steps", {"steps": [STEP]}), (200, {"state": "running"}))
        self.assertEqual(self.seen(number)["steps"], [STEP])
        self.assertEqual(self.seen(number, self.pc)["steps"], [STEP])
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": "40 files sorted"})[0], 200)
        done = self.seen(number)
        self.assertEqual((done["state"], done["result"], done["line"]), ("done", "40 files sorted", "Done on Study PC."))
        self.assertEqual(self.archived, [(archive.chat_key(CHAT), f"[on Study PC] {TASK}", "40 files sorted")])
        self.assertEqual(len(self.sent.call_args_list), 1)
        in_chat = self.call(self.phone, "GET", f"?chat_id={CHAT}")[1]["jobs"]
        self.assertEqual([job["id"] for job in in_chat], [number])
        self.assertEqual(self.call(self.phone, "GET", "?chat_id=other")[1]["jobs"], [])

    def test_a_waiting_look_answers_at_the_next_step(self):
        number = self.begun()
        found = []
        before = self.seen(number)["seen"]
        look = threading.Thread(target=lambda: found.append(self.call(self.phone, "GET", f"/{number}?seen={before}&wait={WAIT_SECONDS}")[1]))
        look.start()
        self.call(self.pc, "POST", f"/{number}/steps", {"steps": [STEP]})
        look.join(WAIT_SECONDS)
        self.assertEqual(found[0]["steps"], [STEP])

    def test_the_pc_starts_it_once(self):
        number = self.begun()
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/start", {})[0], 409)

    def test_a_cancelled_job_does_not_start(self):
        self.pc_is_here()
        number = self.ask()[1]["id"]
        background_tasks.decide_task(number, "cancel")
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/start", {})[0], 409)
        self.assertEqual((self.seen(number)["state"], pc_jobs.job(number)["began"]), ("cancelled", None))

    def test_nothing_is_asked_shown_or_finished_before_the_start(self):
        self.pc_is_here()
        number = self.ask()[1]["id"]
        for action, body in (("ask", {"text": "delete it"}), ("steps", {"steps": [STEP]}), ("finish", {"ok": True, "result": "done"})):
            self.assertEqual(self.call(self.pc, "POST", f"/{number}/{action}", body)[0], 409, action)
        self.assertEqual((self.seen(number)["state"], self.seen(number)["steps"]), ("waiting_for_pc", []))
        self.assertEqual((store.pending_allow_cards(allow_cards.OWNER), self.archived), ([], []))

    def test_an_ending_is_taken_once(self):
        number = self.begun()
        for ok, result, status in ((True, "40 files sorted", 200), (True, "sent again", 200), (False, "no", 409)):
            self.assertEqual(self.call(self.pc, "POST", f"/{number}/finish", {"ok": ok, "result": result})[0], status, result)
        self.assertEqual((self.seen(number)["state"], self.seen(number)["result"]), ("done", "40 files sorted"))
        self.assertEqual(len(self.archived), 1)

    def test_a_secret_is_taken_out_of_the_steps_and_the_result(self):
        secret_scrub.remember(SECRET)
        self.addCleanup(secret_scrub.forget_all)
        number = self.begun()
        self.call(self.pc, "POST", f"/{number}/steps", {"steps": [{"text": f"found {SECRET}", "state": "done"}]})
        self.assertNotIn(SECRET, self.seen(number)["steps"][0]["text"])
        self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": f"it is {SECRET}"})
        self.assertNotIn(SECRET, self.seen(number)["result"])
        self.assertNotIn(SECRET, str(self.archived))

    def test_arty_itself_never_takes_the_job_and_a_restart_does_not_queue_it_again(self):
        number = self.begun()
        store.init()
        self.assertEqual(self.seen(number)["state"], "running")
        self.assertEqual(self.ask(task="empty the bin")[0], 201)
        self.assertIsNone(store.claim_next_task())
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/ask", {"text": "delete 12 files"})[0], 200)

    def test_an_empty_ending_is_not_dressed_up(self):
        number = self.begun()
        self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": " "})
        self.assertEqual(self.seen(number)["result"], "Study PC says it is finished, but sent no result.")

    def test_a_cancel_reaches_the_pc_and_no_late_result_is_taken(self):
        number = self.begun()
        self.assertEqual(background_tasks.decide_task(number, "cancel")[0], 200)
        for action, body in (("steps", {"steps": [STEP]}), ("finish", {"ok": True, "result": "done"}), ("ask", {"text": "delete it"})):
            self.assertEqual(self.call(self.pc, "POST", f"/{number}/{action}", body)[0], 409, action)
        self.assertEqual((self.seen(number)["state"], self.archived), ("cancelled", []))

    def test_the_helper_shows_a_plain_title(self):
        self.assertEqual(helper_jobs.SOURCE_TITLES[store.PC_JOB], "Working on your PC")

    def test_bad_steps_are_refused(self):
        number = self.begun()
        for steps in ("x", [{"text": "a"}], [{"text": 5, "state": "done"}], [STEP] * (pc_jobs.MOST_STEPS + 1)):
            self.assertEqual(self.call(self.pc, "POST", f"/{number}/steps", {"steps": steps})[0], 400)

    def test_nothing_of_the_task_is_logged(self):
        with self.assertLogs("brain", "INFO") as logged:
            number = self.begun()
            self.call(self.pc, "POST", f"/{number}/steps", {"steps": [STEP]})
            self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": "40 files sorted"})
        said = "\n".join(logged.output)
        for words in (TASK, STEP["text"], "40 files sorted"):
            self.assertNotIn(words, said)


class BesideTheGpuLine(Jobs):
    def test_a_running_job_on_the_pc_outlives_the_sweep_and_a_restart(self):
        number = self.begun()
        background_tasks.close_what_was_left_running()
        background_tasks.report_after_a_restart()
        self.assertEqual(self.seen(number)["state"], "running")
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": "done"})[0], 200)

    def test_a_job_waiting_for_the_pc_takes_no_place_in_the_gpu_line(self):
        self.pc_is_here()
        number = self.ask()[1]["id"]
        self.assertNotIn((gpu_queue.TASK, number), gpu_queue.places())
        self.assertEqual([entry for entry in gpu_queue.line() if (entry.job, entry.id) == (gpu_queue.TASK, number)], [])

    def test_jobs_waiting_for_the_pc_do_not_fill_the_background_task_limit(self):
        self.pc_is_here()
        for _ in range(3):
            self.ask()
        made = store.create_task("Tides", "compare tide tables", "chat", most_waiting=1)
        self.assertEqual(made["source"], "chat")

    def test_the_chat_tools_never_cancel_or_move_a_job_on_the_pc(self):
        number = self.begun()
        for name in ("cancel_task", "move_task_first"):
            with self.subTest(name=name):
                told = queue_tools.TOOLS[name][0]({"job": f"task {number}"}, {})
                self.assertTrue(told.startswith("Not done"), told)
        self.assertEqual(self.seen(number)["state"], "running")


class APcThatIsAway(Jobs):
    def test_no_pc_is_said(self):
        self.assertEqual(self.ask()[0], 409)
        self.assertEqual(store.list_tasks(), [])

    def test_it_says_so_offers_to_wait_and_starts_nothing(self):
        self.pc_is_here()
        self.pc_was_silent_for(600)
        status, said = self.ask()
        self.assertEqual((status, said["can_wait"], said["pc"]["name"]), (409, True, "Study PC"))
        self.assertIn("Nothing was started", said["error"]["message"])
        self.assertEqual(store.list_tasks(), [])

    def test_a_job_that_may_wait_starts_when_the_pc_is_back(self):
        self.pc_is_here()
        self.pc_was_silent_for(600)
        status, asked = self.ask(wait=True)
        self.assertEqual((status, asked["state"]), (201, "waiting_for_pc"))
        self.assertIn("Nothing has started", asked["line"])
        self.assertEqual(self.ask(wait=True)[1]["id"], asked["id"])
        self.assertEqual(self.call(self.pc, "GET", "/next")[1]["job"]["id"], asked["id"])

    def test_a_job_already_sent_may_still_be_told_to_wait(self):
        self.pc_is_here()
        self.ask()
        self.pc_was_silent_for(50)
        self.ask(wait=True)
        self.pc_was_silent_for(600)
        self.assertIn("starts when Study PC is back", self.call(self.phone, "GET", "")[1]["jobs"][0]["line"])

    def test_waiting_ends_after_twelve_hours(self):
        self.pc_is_here()
        self.ask(wait=True)
        self.pc_was_silent_for(13 * 3600)
        pc_jobs.sweep()
        job, = self.call(self.phone, "GET", "")[1]["jobs"]
        self.assertEqual(job["state"], "cancelled")
        self.assertIn("Nothing was done", job["result"])

    def test_a_pc_that_falls_silent_is_never_called_finished(self):
        number = self.begun()
        self.pc_was_silent_for(100)
        self.assertIn("can't say how far", self.seen(number)["line"])
        self.pc_was_silent_for(200)
        job = self.seen(number)
        self.assertEqual(job["state"], "failed")
        self.assertIn("can't say whether it was finished", job["result"])

    def test_a_pc_that_was_restarted_does_not_run_it_twice(self):
        number = self.begun()
        self.assertIsNone(self.call(self.pc, "GET", "/next")[1]["job"])
        self.assertEqual(self.seen(number)["state"], "failed")


class AYesOnTheWay(Jobs):
    def held(self):
        number = self.begun()
        status, asked = self.call(self.pc, "POST", f"/{number}/ask", {"text": "delete 12 files"})
        self.assertEqual(status, 200)
        return number, asked["card"]

    def answer(self, card, action):
        return self.request("POST", f"/v1/allow-cards/{card}/{action}", {"via": "android"}, {"Authorization": f"Bearer {self.phone}"},
                            authorised=False)[0]

    def test_the_card_shows_letters_nobody_sees_as_marks(self):
        number = self.begun()
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/ask", {"text": "delete a\u202eb"})[0], 200)
        self.assertEqual(self.seen(number)["card"]["text"], "On Study PC: delete a[U+202E]b")

    def test_the_card_waits_and_the_pc_goes_on_only_after_the_yes(self):
        number, card = self.held()
        shown = self.seen(number)
        self.assertEqual((shown["state"], shown["card"]["id"], shown["card"]["text"]), ("needs_yes", card, "On Study PC: delete 12 files"))
        self.assertEqual(self.call(self.pc, "GET", f"/{number}/answer?card={card}")[1]["allowed"], False)
        self.assertEqual(self.answer(card, "allow"), 200)
        given = self.call(self.pc, "GET", f"/{number}/answer?card={card}")[1]
        self.assertEqual((given["allowed"], given["line"]), (True, "Allowed by the Android app (Pixel 9)"))
        self.assertEqual(self.seen(number)["state"], "running")
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/ask", {"text": "delete 3 more"})[0], 200)

    def test_a_no_is_a_no(self):
        number, card = self.held()
        self.answer(card, "deny")
        self.assertEqual(self.call(self.pc, "GET", f"/{number}/answer?card={card}")[1]["allowed"], False)

    def test_asking_again_after_a_lost_answer_raises_no_second_card(self):
        number, card = self.held()
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/ask", {"text": "delete 12 files"})[1]["card"], card)

    def test_a_cancelled_job_withdraws_its_card_and_a_late_yes_does_nothing(self):
        number, card = self.held()
        background_tasks.decide_task(number, "cancel")
        self.assertEqual(self.answer(card, "allow"), 409)
        self.assertEqual(self.call(self.pc, "GET", f"/{number}/answer?card={card}")[1]["allowed"], False)

    def test_a_yes_for_one_job_is_no_yes_for_another(self):
        number, card = self.held()
        other = self.ask(task="empty the bin")[1]["id"]
        self.assertEqual(self.call(self.pc, "GET", f"/{other}/answer?card={card}")[0], 404)

    def test_a_job_that_goes_on_after_a_yes_cannot_be_started_again(self):
        number, card = self.held()
        self.answer(card, "allow")
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/start", {})[0], 409)

    def test_a_yes_allows_nothing_once_the_job_is_over(self):
        number, card = self.held()
        self.answer(card, "allow")
        background_tasks.decide_task(number, "cancel")
        given = self.call(self.pc, "GET", f"/{number}/answer?card={card}")[1]
        self.assertEqual((given["state"], given["allowed"]), ("allowed", False))

    def test_a_question_too_long_is_refused_not_cut(self):
        number = self.begun()
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/ask", {"text": "x" * (pc_jobs.QUESTION_CHARS + 1)})[0], 400)

    def test_a_job_cancelled_while_it_asks_is_not_brought_back(self):
        number = self.begun()
        row = pc_jobs.job(number)
        background_tasks.decide_task(number, "cancel")
        with self.assertRaises(pc_jobs.ApiError):
            pc_jobs.ask_for_a_yes(row, "delete 12 files")
        self.assertEqual((self.seen(number)["state"], store.pending_allow_cards(allow_cards.OWNER)), ("cancelled", []))


    def test_deleting_the_chat_forgets_the_question_but_no_later_card_is_missed(self):
        number, card = self.held()
        self.answer(card, "deny")
        self.call(self.pc, "POST", f"/{number}/finish", {"ok": False, "result": "stopped"})
        seen = store.latest_allow_card_version()
        self.assertEqual(self.request("DELETE", f"/v1/conversations/{CHAT}")[0], 200)
        self.assertEqual(store.get_allow_card(card)["text"], "")
        _, later = self.held()
        self.assertEqual([found["id"] for found in store.allow_cards_after(seen, allow_cards.OWNER)], [later])


class WhoMay(Jobs):
    def test_a_device_without_remote_control_may_not_ask(self):
        self.pc_is_here()
        store.set_device_remote_control(self.phone_id, False)
        self.assertEqual(self.ask()[0], 403)

    def test_a_pc_without_remote_control_gets_and_moves_nothing(self):
        number = self.begun()
        self.assertEqual(self.ask(task="empty the bin")[0], 201)
        store.set_device_remote_control(self.pc_id, False)
        self.assertEqual(self.call(self.pc, "GET", "/next")[0], 403)
        self.assertEqual(self.call(self.pc, "GET", f"/{number}/answer?card=x")[0], 403)
        for action, body in (("start", {}), ("steps", {"steps": [STEP]}), ("ask", {"text": "a"}), ("finish", {"ok": True, "result": "b"})):
            self.assertEqual(self.call(self.pc, "POST", f"/{number}/{action}", body)[0], 403, action)
        self.assertEqual((self.seen(number)["state"], self.seen(number)["steps"]), ("running", []))

    def test_a_device_without_remote_control_answers_no_card_and_cancels_nothing(self):
        number = self.begun()
        card = self.call(self.pc, "POST", f"/{number}/ask", {"text": "delete 12 files"})[1]["card"]
        tablet, _ = self.linked("Tablet", False)
        for path in (f"allow-cards/{card}/allow", f"allow-cards/{card}/deny", f"tasks/{number}/approve", f"tasks/{number}/deny",
                     f"tasks/{number}/cancel", f"tasks/{number}/front"):
            status, _ = self.request("POST", f"/v1/{path}", {"via": "android"}, {"Authorization": f"Bearer {tablet}"}, authorised=False)
            self.assertEqual(status, 403, path)
        self.assertEqual((self.seen(number)["state"], store.get_allow_card(card)["state"]), ("needs_yes", allow_cards.PENDING))

    def test_a_device_without_remote_control_still_cancels_other_tasks(self):
        tablet, _ = self.linked("Tablet", False)
        task = store.create_task("Fix it", "fix it", "api")
        self.assertEqual(self.request("POST", f"/v1/tasks/{task['id']}/cancel", {"via": "android"}, {"Authorization": f"Bearer {tablet}"},
                                      authorised=False)[0], 200)

    def test_a_declined_task_is_not_sent(self):
        self.pc_is_here()
        with unittest.mock.patch.object(pc_jobs, "declined_reply", return_value="I won't do that."):
            status, said = self.ask()
        self.assertEqual((status, said["error"]["message"], store.list_tasks()), (400, "I won't do that.", []))

    def test_only_so_many_jobs_are_open(self):
        self.pc_is_here()
        numbers = [self.ask(task=f"{TASK} {number}")[1]["id"] for number in range(pc_jobs.MOST_OPEN)]
        self.assertEqual(self.ask()[0], 409)
        background_tasks.decide_task(numbers[0], "cancel")
        self.assertEqual(self.ask()[0], 201)

    def test_a_private_chat_never_goes_there(self):
        self.pc_is_here()
        for name in turn_limits.PRIVATE_FIELDS:
            self.assertEqual(self.ask(**{name: True})[0], 403)
        self.assertEqual(store.list_tasks(), [])

    def test_only_the_pc_itself_moves_its_job(self):
        self.pc_is_here()
        number = self.ask()[1]["id"]
        for action in ("start", "steps", "ask", "finish"):
            self.assertEqual(self.call(self.phone, "POST", f"/{number}/{action}", {})[0], 403, action)

    def test_a_removed_pc_loses_its_job(self):
        number = self.begun()
        brain.remove_device(self.pc_id)
        self.assertEqual(self.call(self.pc, "GET", "/next")[0], 401)
        self.assertEqual(self.seen(number)["state"], "failed")
        self.assertEqual(self.call(self.phone, "GET", "/pcs")[1], {"pcs": []})

    def test_what_a_removed_phone_asked_does_not_start(self):
        self.pc_is_here()
        number = self.ask()[1]["id"]
        brain.remove_device(self.phone_id)
        self.assertEqual(self.call(self.pc, "GET", "/next"), (200, {"job": None}))
        self.assertEqual(self.seen(number, self.pc)["state"], "cancelled")

    def test_a_removed_phone_ends_only_what_it_asked_and_what_had_not_begun(self):
        number = self.begun()
        tablet, _ = self.linked("Tablet")
        other = self.call(tablet, "POST", "", {"task": "empty the bin", "chat_id": CHAT})[1]["id"]
        brain.remove_device(self.phone_id)
        self.assertEqual([self.seen(job, tablet)["state"] for job in (number, other)], ["running", "waiting_for_pc"])

    def test_deleting_the_chat_removes_its_jobs_but_not_under_a_running_one(self):
        number = self.begun()
        path = f"/v1/conversations/{CHAT}"
        self.assertEqual(self.request("DELETE", path)[0], 409)
        self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": "sorted"})
        status, sent = self.request("DELETE", path)
        self.assertEqual((status, json.loads(sent)["pc_jobs_removed"]), (200, 1))
        self.assertIsNone(store.get_task(number))

    def test_a_delete_while_the_result_is_put_away_waits_for_it(self):
        number, statuses = self.begun(), []
        self.sent.side_effect = lambda *_, **__: statuses.append(self.request("DELETE", f"/v1/conversations/{CHAT}")[0])
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": "sorted"})[0], 200)
        self.assertEqual((statuses, len(self.archived)), ([409], 1))
        self.assertEqual(self.request("DELETE", f"/v1/conversations/{CHAT}")[0], 200)

    def test_a_job_does_not_start_while_its_chat_is_deleted(self):
        self.pc_is_here()
        number, statuses, forget = self.ask()[1]["id"], [], pc_jobs.forget_chat
        starting = threading.Thread(target=lambda: statuses.append(self.call(self.pc, "POST", f"/{number}/start", {})[0]))

        def started_meanwhile(chat):
            starting.start()
            starting.join(1)
            return forget(chat)
        with unittest.mock.patch.object(pc_jobs, "forget_chat", side_effect=started_meanwhile):
            self.assertEqual(self.request("DELETE", f"/v1/conversations/{CHAT}")[0], 200)
        starting.join(WAIT_SECONDS)
        self.assertEqual(len(statuses), 1)
        self.assertIn(statuses[0], (404, 409))
        self.assertIsNone(store.get_task(number))


class SentTwice(Jobs):
    def all_at_once(self, **fields):
        gate, found = threading.Barrier(SENDS), []

        def send():
            gate.wait()
            found.append(self.ask(**fields)[1]["id"])
        threads = [threading.Thread(target=send) for _ in range(SENDS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT_SECONDS * 2)
        self.assertEqual(len(found), SENDS)
        return found

    def test_the_same_turn_at_the_same_moment_makes_one_job(self):
        self.pc_is_here()
        self.assertEqual(len(set(self.all_at_once(turn_id="turn-1"))), 1)
        self.assertEqual(len(store.list_tasks()), 1)

    def test_an_app_that_names_no_turn_makes_one_job_too(self):
        self.pc_is_here()
        self.assertEqual(len(set(self.all_at_once())), 1)

    def test_a_turn_sent_again_after_the_start_or_the_end_is_the_same_job(self):
        number = self.begun(turn_id="turn-1")
        self.assertEqual(self.ask(turn_id="turn-1")[1]["id"], number)
        self.call(self.pc, "POST", f"/{number}/finish", {"ok": True, "result": "sorted"})
        self.assertEqual(self.ask(turn_id="turn-1")[1]["id"], number)
        self.assertEqual(len(store.list_tasks()), 1)

    def test_two_turns_that_share_a_waiting_job_both_find_it_again(self):
        self.pc_is_here()
        number = self.ask(turn_id="turn-1")[1]["id"]
        self.assertEqual(self.ask(turn_id="turn-2")[1]["id"], number)
        self.call(self.pc, "POST", f"/{number}/start", {})
        self.assertEqual([self.ask(turn_id=turn)[1]["id"] for turn in ("turn-1", "turn-2")], [number, number])

    def test_asking_again_in_a_new_turn_while_it_runs_is_a_new_job(self):
        number = self.begun(turn_id="turn-1")
        self.assertNotEqual(self.ask(turn_id="turn-2")[1]["id"], number)


class APcThatKeepsAsking(Jobs):
    def saved(self):
        with store.connect() as connection:
            return connection.execute("SELECT heard FROM pcs").fetchone()["heard"]

    def test_polls_closer_together_than_the_notes_are_still_noted(self):
        pc, now = pc_jobs.Pc(f"device:{self.pc_id}", "Study PC"), time.time()
        with unittest.mock.patch.object(pc_jobs, "time", unittest.mock.Mock(wraps=time)) as clock:
            for poll in range(20):
                clock.time.return_value = now + poll * 25
                pc_jobs.note_heard(pc)
            self.assertLess(clock.time() - self.saved(), pc_jobs.HERE_SECONDS)

    def test_a_removed_pc_that_was_still_waiting_is_not_put_back(self):
        self.pc_is_here()
        brain.remove_device(self.pc_id)
        pc_jobs.note_heard(pc_jobs.Pc(f"device:{self.pc_id}", "Study PC"))
        self.assertEqual(pc_jobs.known_pcs(), [])


class PcsWithArtysOwnKey(Jobs):
    def next_on(self, own_id, name="Study%20PC", key=KEY):
        return self.call(key, "GET", f"/next?name={name}&pc_id={own_id}")

    def begun_on_the_main_key(self):
        self.assertEqual(self.next_on(OWN_ID)[0], 200)
        number = self.ask()[1]["id"]
        self.assertEqual(self.call(KEY, "POST", f"/{number}/start", {"pc_id": OWN_ID})[0], 200)
        return number

    def test_another_pc_with_the_same_name_does_not_end_the_job(self):
        number = self.begun_on_the_main_key()
        self.assertEqual(self.next_on(OTHER_ID), (200, {"job": None}))
        self.assertEqual(self.seen(number)["state"], "running")
        self.assertEqual(self.next_on(OWN_ID)[0], 200)
        self.assertEqual(self.seen(number)["state"], "failed")

    def test_only_the_id_moves_the_job_not_the_name_or_the_id_that_is_shown(self):
        number = self.begun_on_the_main_key()
        shown = self.seen(number)["pc"]["id"]
        self.assertNotIn(OWN_ID, shown)
        for own_id, status in ((OTHER_ID, 403), (shown.partition(":")[2], 403), (shown, 400), ("Study PC", 400), (None, 400)):
            for action in ("start", "steps", "ask", "finish"):
                body = {"pc_id": own_id, "name": "Study PC", "ok": True, "result": "x", "text": "x"}
                self.assertEqual(self.call(KEY, "POST", f"/{number}/{action}", body)[0], status, (own_id, action))
        self.assertEqual(self.call(KEY, "GET", f"/{number}/answer?card=x&pc_id={OTHER_ID}")[0], 403)
        self.assertEqual(self.seen(number)["state"], "running")

    def test_a_pc_has_to_name_itself(self):
        self.assertEqual(self.next_on("")[0], 400)
        self.assertEqual(self.next_on(OWN_ID, name="")[0], 400)

    def test_artys_own_key_does_not_move_the_job_of_a_device(self):
        self.pc_is_here()
        number = self.ask()[1]["id"]
        for action in ("start", "steps", "ask", "finish"):
            self.assertEqual(self.call(KEY, "POST", f"/{number}/{action}", {"pc_id": OWN_ID})[0], 403, action)
        self.assertEqual(self.seen(number)["state"], "waiting_for_pc")

    def test_a_device_is_only_itself_whatever_it_sends(self):
        self.next_on(OWN_ID)
        number = self.ask()[1]["id"]
        self.assertEqual(self.next_on(OWN_ID, key=self.pc), (200, {"job": None}))
        self.assertEqual(self.call(self.pc, "POST", f"/{number}/start", {"pc_id": OWN_ID})[0], 403)

    def test_two_pcs_with_one_name_are_never_guessed_between(self):
        self.next_on(OWN_ID)
        self.pc_is_here()
        self.assertEqual(self.ask()[0], 409)
        self.assertEqual(self.ask(pc=f"device:{self.pc_id}")[1]["pc"]["id"], f"device:{self.pc_id}")
        messages = [{"role": "user", "content": "on study pc: empty the bin"}]
        with pc_job_chat.asked_by(lambda: brain.MAIN_CALLER):
            self.assertIsNone(pc_job_chat.reply_to(messages, {}))
        self.assertEqual(len(store.list_tasks()), 1)


class SaidInTheChat(Jobs):
    def setUp(self):
        super().setUp()
        self.caller = brain.device_caller(devices.key_hash(self.phone))

    def say(self, said, *earlier):
        messages = [*earlier, {"role": "user", "content": said}]
        with pc_job_chat.asked_by(lambda: self.caller), archive.in_chat(archive.chat_key(CHAT)):
            return pc_job_chat.reply_to(messages, {})

    def test_it_is_off_until_a_pc_takes_jobs(self):
        self.assertIsNone(self.say(f"Do this on my PC: {TASK}"))
        self.assertIsNone(self.say("do this on my pc"))

    def test_the_ways_to_say_it(self):
        self.pc_is_here()
        for said in ("Do this on my PC: {}", "can you run this on my computer, {}", "On my PC: {}", "on study pc: {}"):
            task = f"{TASK} {len(store.list_tasks())}"
            self.assertEqual(self.say(said.format(task)), "Sent to Study PC. I'll put the result here when it's done.", said)
            self.assertEqual(store.list_tasks()[0]["instructions"], task)
        self.assertEqual(self.say("Do this on my PC"), pc_job_chat.HELP)

    def test_ordinary_talk_is_left_alone(self):
        self.pc_is_here()
        for said in ("on my PC, Chrome is slow", "how do I do this on my pc?", "On Monday: gym", "it runs on my PC: does that matter"):
            self.assertIsNone(self.say(said), said)

    def test_away_it_offers_and_a_yes_queues_it(self):
        self.pc_is_here()
        self.pc_was_silent_for(600)
        asked = f"Do this on my PC: {TASK}"
        offer = self.say(asked)
        self.assertTrue(offer.endswith(pc_job_chat.OFFER_END))
        self.assertEqual(store.list_tasks(), [])
        earlier = [{"role": "user", "content": asked}, {"role": "assistant", "content": offer}]
        self.assertIsNone(self.say("no thanks", *earlier))
        self.assertIn("Nothing has started yet", self.say("yes please", *earlier))
        self.assertEqual([task["instructions"] for task in store.list_tasks()], [TASK])

    def test_a_private_chat_and_a_device_that_may_not_are_refused(self):
        self.pc_is_here()
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(self.say(f"On my PC: {TASK}"), pc_jobs.PRIVATE)
        store.set_device_remote_control(self.phone_id, False)
        self.caller = brain.device_caller(devices.key_hash(self.phone))
        self.assertEqual(self.say(f"On my PC: {TASK}"), pc_jobs.MAY_NOT_CONTROL)
        self.assertEqual(store.list_tasks(), [])


class InARealTurn(TryoutTurns):
    ASKED = f"Do this on my PC: {TASK}"

    def setUp(self):
        super().setUp()
        pc_jobs.init()
        pc_jobs._heard.clear()
        with store.write_lock, store.connect() as connection:
            for table in TABLES[:3]:
                connection.execute(f"DELETE FROM {table}")
        pc_jobs.note_heard(pc_jobs.Pc("main:Study PC", "Study PC"))

    def jobs(self):
        return pc_jobs.rows_where("1")

    def test_a_chat_sends_it_without_the_model(self):
        self.assertEqual(self.chat(self.ASKED), pc_job_chat.SENT.format(pc="Study PC"))
        self.assertEqual((self.bodies, [job["instructions"] for job in self.jobs()]), ([], [TASK]))

    def device(self, may_control):
        key = devices.new_device_key()
        number = store.add_device("Pixel 9", "192.0.2.50", devices.key_hash(key))
        store.set_device_remote_control(number, may_control)
        return {"Authorization": f"Bearer {key}"}, f"device:{number}"

    def test_a_device_asks_as_itself_and_never_as_artys_own_key(self):
        headers, _ = self.device(may_control=False)
        self.assertEqual((self.chat(self.ASKED, headers=headers), self.jobs()), (pc_jobs.MAY_NOT_CONTROL, []))
        headers, key_id = self.device(may_control=True)
        self.chat(self.ASKED, headers=headers)
        self.assertEqual([(job["asked_by"], job["asked_on"]) for job in self.jobs()], [(key_id, "Pixel 9")])

    def test_the_chat_and_the_app_send_one_turn_once(self):
        turn = {"chat_id": CHAT, "turn_id": "turn-1"}
        self.chat(self.ASKED, **turn)
        self.assertEqual(pc_jobs.start(self.jobs()[0])["state"], "running")
        self.assertEqual(self.post("/v1/pc-jobs", {"task": TASK, **turn})[1]["id"], self.jobs()[0]["id"])
        self.assertEqual(len(self.jobs()), 1)

    def test_a_yes_to_the_offer_queues_it_and_raises_no_card(self):
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE pcs SET heard = heard - 600")
        pc_jobs._heard.clear()
        asked = {"role": "user", "content": self.ASKED}
        offer = self.chat(self.ASKED)
        self.assertEqual((offer, self.jobs()), (pc_job_chat.OFFER.format(pc="Study PC"), []))
        accepted = self.chat("yes", messages=[asked, {"role": "assistant", "content": offer}, {"role": "user", "content": "yes"}])
        self.assertIn("Nothing has started yet", accepted)
        self.assertEqual((self.bodies, [job["may_wait"] for job in self.jobs()]), ([], [1]))
        self.assertEqual(store.pending_allow_cards(allow_cards.OWNER), [])

    def test_a_shared_private_or_test_chat_never_does(self):
        shared = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        self.chat(self.ASKED, messages=[shared, {"role": "user", "content": self.ASKED}])
        self.assertEqual(self.chat(self.ASKED, private=True), pc_jobs.PRIVATE)
        self.assertNotIn("Study PC", self.chat(self.ASKED, test="check-one"))
        self.assertEqual(self.jobs(), [])


if __name__ == "__main__":
    unittest.main()
