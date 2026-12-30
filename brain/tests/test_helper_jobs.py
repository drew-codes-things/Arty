import json
import sqlite3
import sys
import threading
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import job_fakes  # noqa: E402
from job_fakes import FakeTools, Sent, services  # noqa: E402
from test_answers_only import AnswersOnly, calls  # noqa: E402
from test_review_brain import Server  # noqa: E402

import allow_cards  # noqa: E402
import api_keys  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import engine_guard  # noqa: E402
import helper_jobs  # noqa: E402
import inbox_tidy  # noqa: E402
import jobs  # noqa: E402
import person_memory  # noqa: E402
import private_saves  # noqa: E402
import room  # noqa: E402
import scheduler  # noqa: E402
import schedules  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

PATH = "/v1/artybox/jobs"
CHAT_PATH = "/v1/chat/completions"
ROOM_SECRET = "room-secret-for-helper-jobs"
CONTRACT_KEEP_SECONDS = 30
CONTRACT_MOST_JOBS = 50
CONTRACT_ID_CHARS = 64
CONTRACT_TITLE_CHARS = 40
STATES = {"running", "question", "approval", "done", "failed"}
WAIT_SECONDS = 10
OTHER_START_SECONDS = 0.3
APPROVAL = {"kind": "approval", "message": "send the biopsy letter to dr@clinic.example",
            "call": {"name": "email_send", "arguments": {"subject": "Biopsy"}}}
SIGN_IN = {"kind": "user", "message": "Please sign in on bank.example"}
GROUP_CHAT = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": "hi"}]
HELLO = [{"role": "user", "content": "hello"}]
PRIVATE = turn_limits.Limits(private=True)
UNSAFE_WORDING = (
    "Read /home/robin/tax/return.pdf", "Open C:\\Users\\robin", "Summarise return.pdf", "Look at ~/notes",
    "Log in with password hunter2horse", "My password is swordfish", "The wifi passcode: 4471", "Use token abcdef",
    "Try sk-abcdefghijklmnopqrstuvwxyz0123", "Call 07700 900123", "Code 482913 for the bank", "Order a1b2c3d4e5",
    "Email robin@example.org", "Check https://example.org/reset", "Fix 192.0.2.10", 'Answer "Your biopsy results"',
    "Answer \u201cYour biopsy results\u201d", "Answer 'Your biopsy results'", "Sum this up:\nDear Robin, your results",
    "She wrote: your results are in", "My door code is 4471", "Swordfish is the passwd", "Send it to 22 Baker Street", "\u3164\u3164",
    "\u115f", "Read <b>this</b>", "x" * 41, "word " * 60,
)
SAFE_WORDING = ("Tidy the photo folder", "Which album first?", "Compare 3 kettles", "Review my code", "Plan 2 quiet days", "Don't forget the cat", "R\u00e9server un train",
                "\u5199\u8bd7", "\u0939\u093f\u0928\u094d\u0926\u0940 \u0938\u0940\u0916\u0947\u0902")


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def set_task(task_id, **fields):
    columns = ", ".join(f"{name} = ?" for name in fields)
    with store.write_lock, store.connect() as connection:
        connection.execute(f"UPDATE tasks SET {columns} WHERE id = ?", (*fields.values(), task_id))


class JobsFeed(Server):
    def setUp(self):
        super().setUp()
        job_fakes.clean_database()
        self.clock = Clock()
        self.live = helper_jobs.LiveJobs(self.clock)
        for patch in (unittest.mock.patch.object(helper_jobs, "live", self.live),
                      unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs()),
                      unittest.mock.patch.object(brain.connections, "load_config", return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def listed(self, headers=None):
        status, body = self.request("GET", PATH, headers=headers)
        self.assertEqual(status, 200, body)
        answer = json.loads(body)
        self.assertEqual(list(answer), ["jobs"])
        for job in answer["jobs"]:
            self.assertEqual(sorted(job), ["id", "state", "title"])
            self.assertIn(job["state"], STATES)
            self.assertTrue(1 <= len(job["id"]) <= CONTRACT_ID_CHARS)
            self.assertTrue(1 <= len(job["title"]) <= CONTRACT_TITLE_CHARS, job)
        self.assertLessEqual(len(answer["jobs"]), CONTRACT_MOST_JOBS)
        return answer["jobs"]

    def shown(self):
        return [(job["title"], job["state"]) for job in self.listed()]

    def task(self, status, shown_title="Tidy the photo folder", source="api", **fields):
        task = store.create_task("raw title", "raw instructions", source, shown_title=shown_title)
        store.update_task(task["id"], status=status, **fields)
        return task["id"]


class WhatIsListed(JobsFeed):
    def test_nothing_running_is_an_empty_list(self):
        self.assertEqual(self.listed(), [])

    def test_each_state_a_task_can_show(self):
        for status, fields, state in (("running", {}, "running"), ("waiting", {"waiting": APPROVAL}, "approval"),
                                      ("waiting", {"waiting": SIGN_IN}, "question"), ("done", {"result": "secret result"}, "done"),
                                      ("failed", {"result": "failed: secret"}, "failed")):
            with self.subTest(status=status, state=state):
                job_fakes.clean_database()
                self.task(status, **fields)
                self.assertEqual(self.shown(), [("Tidy the photo folder", state)])

    def test_a_queued_job_is_left_out_and_a_cancelled_one_goes_at_once(self):
        self.task("queued")
        task_id = self.task("running")
        self.assertEqual(self.shown(), [("Tidy the photo folder", "running")])
        self.assertEqual(self.request("POST", f"/v1/tasks/{task_id}/cancel", body={"via": "web"})[0], 200)
        self.assertEqual(self.listed(), [])

    def test_a_task_waiting_on_an_allow_card_goes_when_it_is_cancelled(self):
        task_id = self.task("queued")
        allow_cards.hold_task_on_card(task_id, APPROVAL, status="waiting")
        self.assertEqual(self.shown(), [("Tidy the photo folder", "approval")])
        self.request("POST", f"/v1/tasks/{task_id}/cancel", body={"via": "web"})
        self.assertEqual(self.listed(), [])

    def test_a_finished_job_stays_thirty_seconds_and_then_goes(self):
        for status in ("done", "failed"):
            with self.subTest(status=status):
                job_fakes.clean_database()
                task_id = self.task(status)
                set_task(task_id, updated=time.time() - CONTRACT_KEEP_SECONDS)
                self.assertEqual(len(self.listed()), 1)
                set_task(task_id, updated=time.time() - helper_jobs.KEEP_FINISHED_SECONDS - 1)
                self.assertEqual(self.listed(), [])

    def test_waiting_jobs_come_first_then_the_newest(self):
        old_question = self.task("waiting", "Old question", waiting=SIGN_IN)
        self.task("running", "Older run")
        self.task("done", "Newer done")
        new_approval = self.task("waiting", "New approval", waiting=APPROVAL)
        for age, title in ((90, "Old question"), (60, "Older run"), (30, "Newer done"), (10, "New approval")):
            with store.write_lock, store.connect() as connection:
                connection.execute("UPDATE tasks SET created = ? WHERE shown_title = ?", (time.time() - age, title))
        self.assertLess(old_question, new_approval)
        self.assertEqual([title for title, _ in self.shown()], ["New approval", "Old question", "Newer done", "Older run"])

    def test_at_most_fifty_are_sent_and_a_waiting_one_is_never_pushed_out(self):
        self.task("waiting", "Asks first", waiting=APPROVAL)
        for _ in range(CONTRACT_MOST_JOBS + 5):
            self.task("done")
        listed = self.listed()
        self.assertEqual(len(listed), CONTRACT_MOST_JOBS)
        self.assertEqual(listed[0]["title"], "Asks first")

    def test_an_id_stays_with_its_job_and_is_never_given_to_another(self):
        first = self.task("running")
        [listed] = self.listed()
        set_task(first, status="waiting", waiting=json.dumps(SIGN_IN))
        self.assertEqual(self.listed()[0]["id"], listed["id"])
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM tasks")
        self.assertEqual(self.task("running"), first)
        self.assertNotEqual(self.listed()[0]["id"], listed["id"])

    def test_the_id_is_not_the_token_that_answers_the_task(self):
        token = store.get_task(self.task("waiting", waiting=APPROVAL))["token"]
        [listed] = self.listed()
        self.assertNotIn(token[:8], json.dumps(listed))


class WhatATitleMaySay(JobsFeed):
    def test_a_job_never_shows_its_raw_title_result_question_or_history(self):
        self.task("waiting", "", waiting=APPROVAL, history={"messages": [{"role": "user", "content": "biopsy"}]})
        self.task("done", "", result="Your balance is 12")
        self.assertEqual({title for title, _ in self.shown()}, {helper_jobs.BACKGROUND_TITLE})

    def test_the_kind_of_job_names_what_no_person_worded(self):
        for source, title in ((inbox_tidy.SOURCE, "Tidy the inbox"), ("self-heal", "Fix a server problem"),
                              ("schedule", "Scheduled job"), ("chat", "Background task"), ("something new", "Background task")):
            with self.subTest(source=source):
                job_fakes.clean_database()
                self.task("running", "", source)
                self.assertEqual(self.shown(), [(title, "running")])

    def test_an_unsafe_wording_falls_back_to_the_kind_of_job(self):
        for wording in UNSAFE_WORDING:
            with self.subTest(wording=wording):
                self.assertEqual(helper_jobs.own_wording(wording), "")
                job_fakes.clean_database()
                self.task("running", wording)
                self.assertEqual(self.shown(), [("Background task", "running")])

    def test_a_safe_wording_is_shown_as_the_person_put_it(self):
        for wording in SAFE_WORDING:
            with self.subTest(wording=wording):
                self.assertEqual(helper_jobs.own_wording(wording), wording)

    def test_a_long_request_is_cut_at_a_word(self):
        job_fakes.clean_database()
        self.task("running", "Find the best three quiet washing machines for a small flat")
        self.assertEqual(self.shown(), [("Find the best three quiet washing\u2026", "running")])

    def test_a_secret_arty_knows_is_never_shown_even_if_it_was_learned_later(self):
        self.task("running", "Water the marigold bed")
        self.assertEqual(self.shown(), [("Water the marigold bed", "running")])
        self.addCleanup(secret_scrub.forget_all)
        secret_scrub.remember_values(["marigold"])
        self.assertEqual(self.shown(), [("Background task", "running")])

    def test_a_task_an_app_queues_keeps_only_a_safe_wording(self):
        long_paste = "Sum up this letter\nDear Robin, your biopsy results are in."
        for body, title in (({"instructions": "Tidy the photo folder"}, "Tidy the photo folder"),
                            ({"instructions": long_paste}, "Background task"),
                            ({"instructions": "Go on, log in, my password is swordfish", "title": "Go on"}, "Background task"),
                            ({"instructions": "read /etc/hosts and tell me", "title": "Look at the hosts"}, "Look at the hosts")):
            with self.subTest(body=body):
                job_fakes.clean_database()
                status, made = self.request("POST", "/v1/tasks", body=body)
                self.assertEqual(status, 201)
                store.update_task(json.loads(made)["id"], status="running")
                self.assertEqual(self.shown(), [(title, "running")])

    def test_a_scheduled_job_passes_its_wording_on_to_the_task_it_starts(self):
        for body, title in (({"instructions": "Check the trains", "when": "daily 08:00"}, "Check the trains"),
                            ({"instructions": "Read ~/plan.txt", "when": "daily 08:00"}, "Scheduled job")):
            with self.subTest(body=body):
                job_fakes.clean_database()
                self.assertEqual(self.request("POST", "/v1/schedules", body=body)[0], 201)
                [schedule] = store.list_schedules()
                scheduler.run_schedule(schedule, datetime.now())
                store.update_task(store.list_tasks()[0]["id"], status="running")
                self.assertEqual(self.shown(), [(title, "running")])


class ATitleTheModelWrote(AnswersOnly):
    def setUp(self):
        super().setUp()
        job_fakes.clean_database()

    def shown_title(self, said, title, instructions="Go through it all.", **fields):
        self.chat(said, script=(calls("start_background_task", title=title, instructions=instructions),), **fields)
        return store.list_tasks(limit=1)[0]["shown_title"]

    def test_it_is_kept_only_when_the_person_used_those_words(self):
        said = "please tidy my photo folder in the background"
        self.assertEqual(self.shown_title(said, "Tidy the photo folder"), "Tidy the photo folder")
        self.assertEqual(self.shown_title(said, "Photo folder: 3 of Zoe at the clinic"), "")
        self.assertEqual(self.shown_title("answer the newest email in the background", "Answer: Your biopsy results"), "")

    def test_words_the_person_only_quoted_or_pasted_do_not_count(self):
        self.assertEqual(self.shown_title('in the background, answer "your biopsy results"', "Answer your biopsy results"), "")
        self.assertEqual(self.shown_title("sum this up in the background\nyour biopsy results", "Sum up your biopsy results"), "")
        self.assertEqual(self.shown_title("work on this in the background " + "biopsy results " * 40, "Biopsy results"), "")

    def test_a_private_or_shared_chat_gives_no_wording(self):
        said = "research tidal power in the background"
        self.assertEqual(self.shown_title(said, "Research tidal power", private=True), "")
        shared = [GROUP_CHAT[0], {"role": "user", "content": said}]
        self.assertEqual(self.shown_title(said, "Research tidal power", messages=shared), "")

    def test_a_schedule_the_model_makes_follows_the_same_rule(self):
        made = {"instructions": "Check the trains", "when": "daily 08:00"}
        with helper_jobs.asked_with("check the trains every day"):
            self.assertEqual(helper_jobs.title_from_the_request("Check the trains", made["instructions"]), "Check the trains")
            self.assertEqual(helper_jobs.title_from_the_request("Zoe's trains", made["instructions"]), "")
        self.assertEqual(helper_jobs.title_from_the_request("Check the trains", made["instructions"]), "")


class WhoGetsAnAnswer(JobsFeed):
    def setUp(self):
        super().setUp()
        self.task("running")

    def status_for(self, headers, path=PATH):
        return self.request("GET", path, headers=headers, authorised=False)[0]

    def test_the_owners_keys_see_the_jobs_and_nobody_else_does(self):
        device = brain.make_device_key("Headset", "192.0.2.9")["api_key"]
        self.assertEqual(len(self.listed({"Authorization": f"Bearer {device}"})), 1)
        with unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM_SECRET), \
                unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"})), \
                unittest.mock.patch.object(brain, "room_gate", room.Gate()):
            for headers, status in (({}, 401), ({"Authorization": "Bearer wrong"}, 401), ({"Authorization": f"Bearer {ROOM_SECRET}"}, 403),
                                    ({"Authorization": f"Bearer {brain.BRAIN_KEY}", "X-Arty-Other-Account": "1"}, 403)):
                with self.subTest(headers=headers):
                    self.assertEqual(self.status_for(headers), status)
                    self.assertEqual(self.status_for(headers, "/v1/tasks"), status)

    def test_a_revoked_device_key_gets_nothing(self):
        made = brain.make_device_key("Old phone", "192.0.2.9")
        self.request("DELETE", f"/v1/devices/{made['id']}")
        self.assertEqual(self.status_for({"Authorization": f"Bearer {made['api_key']}"}), 401)

    def test_only_a_get_of_the_exact_path_answers(self):
        for method, path, status in (("GET", f"{PATH}/x", 404), ("POST", PATH, 404),
                                     ("PUT", PATH, 404), ("DELETE", PATH, 404)):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path, body={} if method in ("POST", "PUT") else None)[0], status)

    def test_a_browser_question_is_answered_exactly_like_the_one_for_the_chat_route(self):
        asked = {"Origin": "https://elsewhere.example", "Access-Control-Request-Method": "GET",
                 "Access-Control-Request-Headers": "authorization"}
        self.assertEqual(self.request("OPTIONS", PATH, headers=asked, authorised=False)[0],
                         self.request("OPTIONS", CHAT_PATH, headers=asked, authorised=False)[0])

    def test_a_task_from_a_private_chat_is_never_listed(self):
        for status, fields in (("running", {}), ("waiting", {"waiting": APPROVAL}), ("done", {})):
            job_fakes.clean_database()
            self.task(status, source=private_saves.TASK_SOURCE, **fields)
            with self.subTest(status=status):
                self.assertEqual(self.listed(), [])


class AskedEveryTwoSeconds(JobsFeed):
    def test_an_answer_writes_no_log_line_while_a_neighbour_and_a_refusal_do(self):
        self.task("running")
        with self.assertNoLogs(level="INFO"):
            self.listed()
        with self.assertLogs("brain", "INFO"):
            self.request("GET", "/v1/tasks")
        with self.assertLogs("brain", "INFO"):
            self.request("GET", PATH, authorised=False)
        with self.assertLogs("brain", "INFO"):
            self.request("GET", f"{PATH}/x")

    def test_asking_is_not_activity(self):
        chat_id = "a-running-chat"
        brain.chat_jobs.jobs[chat_id] = {"status": "running", "created": time.time()}
        owner, outside = brain.owner_activity.last_seen, engine_guard.outside_work.last_seen
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=AssertionError("called another service")):
            self.listed()
        self.assertEqual((brain.owner_activity.last_seen, engine_guard.outside_work.last_seen), (owner, outside))
        self.assertFalse(brain.chat_jobs.is_watched(chat_id))

    def test_asking_writes_nothing_to_the_database(self):
        self.task("running")
        self.listed()
        with store.connect() as connection:
            before = connection.execute("PRAGMA data_version").fetchone()[0]
            self.listed()
            self.assertEqual(connection.execute("PRAGMA data_version").fetchone()[0], before)

    def test_old_finished_tasks_are_found_through_an_index_and_not_read(self):
        with store.connect() as connection:
            plans = [row["detail"] for row in connection.execute(f"EXPLAIN QUERY PLAN {store.HELPER_TASKS_QUERY}",
                                                                 store.helper_tasks_values("", 0.0, 1))]
        self.assertTrue(any("status=? AND updated>?" in plan for plan in plans), plans)
        self.assertFalse(any(plan.startswith("SCAN tasks") for plan in plans), plans)

    def test_a_database_from_before_gets_the_new_columns(self):
        with store.write_lock, store.connect() as connection:
            connection.execute("DROP INDEX tasks_finished")
            for table in ("tasks", "schedules"):
                connection.execute(f"ALTER TABLE {table} DROP COLUMN shown_title")
            connection.execute("INSERT INTO tasks (title, instructions, status, token, created, updated) VALUES ('Zoe', 'x', 'waiting', 't', 1, 1)")
        with self.assertRaises(sqlite3.OperationalError):
            store.helper_tasks("", 0.0, 1)
        store.init()
        self.assertEqual(self.shown(), [("Background task", "question")])

    def test_a_start_that_meets_another_one_adding_the_columns_waits_for_it(self):
        with store.write_lock, store.connect() as connection:
            connection.execute("DROP INDEX tasks_finished")
            for table in ("tasks", "schedules"):
                connection.execute(f"ALTER TABLE {table} DROP COLUMN shown_title")
        other = sqlite3.connect(store.DB_FILE, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")
        for table in ("tasks", "schedules"):
            other.execute(f"ALTER TABLE {table} ADD COLUMN shown_title TEXT NOT NULL DEFAULT ''")
        failures = []

        def start():
            try:
                with unittest.mock.patch.multiple(store, SCHEMA="", ALLOW_CARDS_SCHEMA=""):
                    store.init()
            except sqlite3.OperationalError as error:
                failures.append(str(error))
        starting = threading.Thread(target=start)
        starting.start()
        time.sleep(OTHER_START_SECONDS)
        other.execute("COMMIT")
        starting.join(WAIT_SECONDS)
        self.assertEqual((failures, starting.is_alive()), ([], False))


class ChatsBehindAJob(JobsFeed):
    def chat(self, messages=HELLO, turn=None, limits=turn_limits.UNLIMITED, turn_key=""):
        release, started = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow_turn(*_, **__):
            started.set()
            release.wait(WAIT_SECONDS)
            if turn:
                raise turn
            return "The answer is private", [], {}, None
        patch = unittest.mock.patch.object(brain, "run_turn", slow_turn)
        patch.start()
        self.addCleanup(patch.stop)
        job_id = brain.chat_jobs.start(messages, "", limits=limits, turn_key=turn_key)
        self.assertTrue(started.wait(WAIT_SECONDS))
        return job_id, release

    def settle(self, job_id, release):
        release.set()
        until = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < until and (brain.chat_jobs.get(job_id)["status"] == "running" or any(job.finished is None for job in self.live.jobs)):
            time.sleep(0.01)

    def test_a_long_answer_is_listed_under_a_fixed_title_and_a_quick_one_is_not(self):
        job_id, release = self.chat()
        self.assertEqual(self.listed(), [])
        self.clock.now += helper_jobs.CHAT_SHOWN_AFTER_SECONDS
        [running] = self.listed()
        self.assertEqual((running["title"], running["state"]), ("Answering a chat", "running"))
        self.assertNotIn(job_id, running["id"])
        self.settle(job_id, release)
        self.assertEqual(self.listed(), [{**running, "state": "done"}])
        self.clock.now += CONTRACT_KEEP_SECONDS
        self.assertEqual(self.listed(), [{**running, "state": "done"}])
        self.clock.now += helper_jobs.KEEP_FINISHED_SECONDS
        self.assertEqual(self.listed(), [])

    def test_a_quick_answer_never_shows(self):
        self.settle(*self.chat())
        self.clock.now += helper_jobs.CHAT_SHOWN_AFTER_SECONDS
        self.assertEqual(self.listed(), [])

    def test_a_chat_that_fails_says_so(self):
        job_id, release = self.chat(turn=RuntimeError("secret detail"))
        self.clock.now += helper_jobs.CHAT_SHOWN_AFTER_SECONDS
        self.settle(job_id, release)
        self.assertEqual(self.shown(), [("Answering a chat", "failed")])

    def test_a_private_chat_and_one_in_a_shared_place_are_never_listed(self):
        for messages, limits in ((HELLO, PRIVATE), (GROUP_CHAT, turn_limits.UNLIMITED)):
            with self.subTest(limits=limits):
                job_id, release = self.chat(messages, limits=limits)
                self.clock.now += helper_jobs.CHAT_SHOWN_AFTER_SECONDS
                self.assertEqual(self.listed(), [])
                self.settle(job_id, release)
                self.assertEqual(self.listed(), [])

    def test_a_stopped_chat_goes_at_once_and_does_not_come_back_as_done(self):
        job_id, release = self.chat(turn_key="turn-to-stop")
        self.clock.now += helper_jobs.CHAT_SHOWN_AFTER_SECONDS
        self.assertEqual(len(self.listed()), 1)
        brain.turn_records.records.stop("turn-to-stop")
        self.assertEqual(self.listed(), [])
        self.settle(job_id, release)
        self.assertEqual(self.listed(), [])


class ScheduledJobsRunningNow(JobsFeed):
    def schedule(self, kind=jobs.WATCH_PAGE, cron="*/30 * * * *"):
        return store.create_schedule("Zoe's clinic page", f"{jobs.MARKER}{kind}", cron, "every 30 minutes", time.time(), None,
                                     {"kind": kind, "spec": {}, "state": {}})

    def run_job(self, schedule, handler):
        with unittest.mock.patch.dict(jobs.HANDLERS, {jobs.job_of(schedule)["kind"]: handler}):
            jobs.run(schedule, services(FakeTools(), Sent()), datetime.now())

    def test_it_is_listed_by_its_kind_while_it_runs_and_then_as_done(self):
        for kind, title in jobs.NAMES.items():
            with self.subTest(kind=kind):
                self.clock.now += helper_jobs.KEEP_FINISHED_SECONDS + 1
                during = []
                self.run_job(self.schedule(kind), lambda run, during=during: during.extend(self.listed()))
                self.assertEqual([(job["title"], job["state"]) for job in during], [(title, "running")])
                self.assertEqual(self.listed(), [{**during[0], "state": "done"}])

    def test_each_run_has_its_own_id(self):
        schedule, seen = self.schedule(), []
        for _ in range(2):
            self.run_job(schedule, lambda run: seen.append(self.listed()[0]["id"]))
        self.assertEqual(len(set(seen)), 2)

    def test_a_run_that_fails_is_listed_as_failed(self):
        for error in (jobs.JobFailed("secret detail"), ValueError("secret detail")):
            with self.subTest(error=error):
                self.clock.now += helper_jobs.KEEP_FINISHED_SECONDS + 1
                self.run_job(self.schedule(), unittest.mock.Mock(side_effect=error))
                self.assertEqual(self.shown(), [("Page watcher", "failed")])

    def test_a_job_deleted_or_cancelled_while_it_runs_goes_at_once(self):
        for stop in (lambda row: jobs.delete(row["id"]), lambda row: schedules.cancel_active(row["id"])):
            schedule, during = self.schedule(), []

            def handler(run, schedule=schedule, stop=stop, during=during):
                during.append(len(self.listed()))
                stop(schedule)
                during.append(len(self.listed()))
            self.run_job(schedule, handler)
            self.assertEqual(during, [1, 0])
            self.assertEqual(self.listed(), [])

    def test_a_job_that_runs_once_is_not_mistaken_for_a_cancelled_one(self):
        schedule, during = self.schedule(jobs.BRIEFING, cron=None), []
        store.update_schedule(schedule["id"], enabled=0, next_run=None)
        self.run_job(schedule, lambda run: during.extend(self.listed()))
        self.assertEqual(len(during), 1)

    def test_a_job_that_waits_its_turn_is_not_listed(self):
        with jobs._one_job_at_a_time, unittest.mock.patch.object(jobs, "LOCK_WAIT_SECONDS", 0.01):
            self.run_job(self.schedule(), unittest.mock.Mock(side_effect=AssertionError("ran")))
        self.assertEqual(self.listed(), [])

    def test_an_older_briefing_schedule_is_listed_too(self):
        during = []
        with unittest.mock.patch.object(scheduler.briefing, "build", side_effect=lambda *_: during.extend(self.listed()) or "Hello"), \
                unittest.mock.patch.object(scheduler.connections.hub, "routes", {"x": "y"}), \
                unittest.mock.patch.object(scheduler.notify, "send"):
            scheduler.run_briefing(self.schedule(), "morning")
        self.assertEqual([(job["title"], job["state"]) for job in during], [("Daily briefing", "running")])
        self.assertEqual(self.shown(), [("Daily briefing", "done")])


class ARealTask(JobsFeed):
    def test_a_task_the_worker_carries_out_is_followed_from_start_to_end(self):
        store.create_task("raw", "raw", "api", shown_title="Tidy the photo folder")
        during = []

        def agent(config, state, run):
            during.extend(self.listed())
            return {"status": "done", "answer": "All tidy, see /home/robin", "tools_used": [], "raw": {}}
        with unittest.mock.patch.object(background_tasks, "run_agent", side_effect=agent), \
                unittest.mock.patch.object(background_tasks, "archive_turn"), \
                unittest.mock.patch.object(background_tasks.notify, "send"), \
                unittest.mock.patch.object(background_tasks.models, "manual_rpc_in_use", return_value=False):
            self.assertTrue(background_tasks.worker_step())
        self.assertEqual([(job["title"], job["state"]) for job in during], [("Tidy the photo folder", "running")])
        self.assertEqual(self.listed(), [{**during[0], "state": "done"}])


if __name__ == "__main__":
    unittest.main()
