import json
import sys
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from digest_fakes import CARS, CARS_FACT, RUGBY, SEARCH, SUNDAY, DigestCase  # noqa: E402
from isolated_state import clear as tearDownModule  # noqa: E402, F401
from test_review_brain import Server  # noqa: E402

import connections  # noqa: E402
import digest_issue  # noqa: E402
import digest_spec  # noqa: E402
import digests  # noqa: E402
import job_tools  # noqa: E402
import jobs  # noqa: E402
import native_calls  # noqa: E402
import store  # noqa: E402
import timing  # noqa: E402

DAY = timedelta(days=1)
WEEK = timedelta(days=7)


class Running(DigestCase):
    def test_a_missed_time_sends_one_late_issue(self):
        digest_id = self.make()
        back = SUNDAY + 3 * WEEK + timedelta(hours=5)
        self.tick(back)
        self.tick(back + timedelta(minutes=1))
        self.assertEqual(len(self.sent.items), 1)
        self.assertEqual(self.next_run(digest_id), SUNDAY + 4 * WEEK)

    def test_summer_time_keeps_the_time_on_the_clock(self):
        for before, after in ((datetime(2026, 10, 24, 8, 0), datetime(2026, 10, 25, 8, 0)), (datetime(2027, 3, 27, 8, 0), datetime(2027, 3, 28, 8, 0))):
            with self.subTest(before):
                digest_id = self.make(topics=[], own=["notes"], when="daily 08:00", now=before - timedelta(hours=1))
                self.tick(before)
                self.assertEqual(self.next_run(digest_id), after)
                store.delete_schedule(digest_id)

    def test_a_busy_machine_puts_the_issue_off_and_does_not_lose_it(self):
        digest_id = self.make()
        with self.busy_gpu():
            self.tick()
        self.assertEqual((self.sent.items, self.web.tools.calls), ([], []))
        self.assertEqual(self.next_run(digest_id), SUNDAY + timedelta(minutes=5))
        self.tick(SUNDAY + timedelta(minutes=5))
        self.assertIn(CARS_FACT, self.only_message())
        self.assertEqual(self.next_run(digest_id), SUNDAY + WEEK)

    def test_two_digests_never_run_at_once(self):
        first, second = self.make(topics=[CARS]), self.make(topics=[RUGBY])
        started = []

        def meanwhile(prompt):
            if not started:
                started.append(True)
                self.assertEqual(self.next_run(first), SUNDAY + timedelta(minutes=30))
                jobs.run(store.get_schedule(second), self.services(), SUNDAY)
            return self.web.complete(prompt)
        jobs.run(store.get_schedule(first), self.services(meanwhile), SUNDAY)
        self.assertEqual(self.sent.titles(), ["Digest: electric cars, Sunday 22 November 2026"])
        self.assertEqual(self.next_run(second), SUNDAY + timedelta(minutes=5))

    def test_a_digest_does_not_hold_up_the_other_jobs(self):
        digest_id = self.make(topics=[CARS])
        free = []

        def look(prompt):
            free.append(not jobs._one_job_at_a_time.locked())
            return self.web.complete(prompt)
        jobs.run(store.get_schedule(digest_id), self.services(look), SUNDAY)
        self.assertEqual(set(free), {True})

    def test_no_time_for_any_topic_puts_the_issue_off(self):
        digest_id = self.make()
        with unittest.mock.patch.object(digest_issue, "Clock", return_value=digest_issue.Clock(0)):
            self.tick()
        self.assertEqual(self.sent.items, [])
        self.assertAlmostEqual(self.next_run(digest_id).timestamp(), (SUNDAY + timedelta(minutes=5)).timestamp(), delta=5)
        self.tick(SUNDAY + timedelta(minutes=6))
        self.assertIn(CARS_FACT, self.only_message())

    def test_waiting_for_hours_ends_in_one_plain_message(self):
        digest_id = self.make()
        with self.busy_gpu():
            for minutes in range(0, 400, 5):
                self.tick(SUNDAY + timedelta(minutes=minutes))
        self.assertIn("busy with other work", self.only_message())
        self.assertEqual(self.next_run(digest_id), SUNDAY + WEEK)

    def test_a_run_the_machine_stopped_is_tried_again_and_not_for_ever(self):
        digest_id = self.make()
        with unittest.mock.patch.object(jobs, "run_held", side_effect=KeyboardInterrupt):
            for attempt in range(3):
                with self.assertRaises(KeyboardInterrupt):
                    self.tick(SUNDAY + timedelta(minutes=30 * attempt))
        self.assertEqual(self.next_run(digest_id), SUNDAY + timedelta(minutes=90))
        self.tick(SUNDAY + timedelta(minutes=90))
        self.assertIn("stopped part way", self.only_message())
        self.assertEqual(self.next_run(digest_id), SUNDAY + WEEK)

    def test_deleted_or_paused_while_it_runs_sends_nothing(self):
        for act in (digests.delete, digests.pause):
            with self.subTest(act.__name__):
                digest_id = self.make(topics=[CARS])

                def meanwhile(prompt, act=act, digest_id=digest_id):
                    if digests.find(digest_id):
                        act(digest_id)
                    return self.web.complete(prompt)
                self.tick(complete=meanwhile)
                self.assertEqual(self.sent.items, [])
                self.assertEqual(store.digest_issues(digest_id), [])

    def test_nothing_more_is_looked_up_once_it_is_deleted_paused_or_made_anew(self):
        def made_anew(digest_id):
            digests.delete(digest_id)
            self.assertEqual(self.make(topics=[CARS, RUGBY]), digest_id)
        for act in (digests.delete, digests.pause, made_anew):
            with self.subTest(act.__name__):
                self.web.tools.calls.clear()
                digest_id, done = self.make(topics=[CARS, RUGBY]), []

                def meanwhile(prompt, act=act, digest_id=digest_id, done=done):
                    if not done:
                        done.append(act(digest_id))
                    return self.web.complete(prompt)
                self.tick(complete=meanwhile)
                self.assertEqual([call["query"] for call in self.web.called(SEARCH)], [CARS])
                self.assertEqual(self.sent.items, [])
                for row, _ in digests.rows():
                    digests.delete(row["id"])

    def test_a_new_digest_with_the_same_number_keeps_its_own_time(self):
        digest_id = self.make(topics=[CARS])

        def meanwhile(prompt):
            if store.get_schedule(digest_id)["title"] == "Digest: electric cars":
                digests.delete(digest_id)
                self.assertEqual(self.make(topics=["chess"], when="mondays 10:00"), digest_id)
                store.update_schedule(digest_id, next_run=(SUNDAY + timedelta(hours=2)).timestamp())
            return self.web.complete(prompt)
        self.tick(complete=meanwhile)
        self.assertEqual(self.next_run(digest_id), SUNDAY + timedelta(hours=2))

    def test_one_paused_just_before_it_starts_does_not_run(self):
        digest_id = self.make(topics=[CARS])
        due = store.get_schedule(digest_id)
        digests.pause(digest_id)
        paused = store.get_schedule(digest_id)
        jobs.run(due, self.services(), SUNDAY)
        self.assertEqual((self.web.tools.calls, self.sent.items, store.get_schedule(digest_id)), ([], [], paused))

    def test_a_digest_is_refused_any_other_tool(self):
        asked = []

        def nosy(run):
            asked.append(run.call("email_send", {"to": "x"}))
        self.make(topics=[CARS])
        with unittest.mock.patch.dict(jobs.HANDLERS, {jobs.DIGEST: nosy}):
            self.tick()
        self.assertEqual((asked, self.web.tools.calls), ([jobs.TOOL_REFUSED.format(name="email_send")], []))

    def test_moving_a_waiting_digest_starts_its_wait_again(self):
        digest_id = self.make()
        with self.busy_gpu():
            self.tick()
            digests.change(digest_id, {"when": "mondays 10:00"}, {}, SUNDAY)
            monday = datetime(2026, 11, 23, 10, 0)
            self.tick(monday)
        self.assertEqual(self.sent.items, [])
        self.assertEqual(self.next_run(digest_id), monday + timedelta(minutes=5))

    def test_another_change_leaves_the_wait_alone(self):
        digest_id = self.make()
        with self.busy_gpu():
            self.tick()
        digests.change(digest_id, {"length": "long"}, {}, SUNDAY)
        self.assertEqual(self.state(digest_id), {jobs.WAITING_SINCE: SUNDAY.timestamp()})

    def test_a_change_made_while_it_runs_is_kept(self):
        digest_id = self.make(topics=[CARS])

        def meanwhile(prompt):
            digests.change(digest_id, {"topics": [CARS, "chess"], "when": "mondays 10:00"}, {}, SUNDAY)
            return self.web.complete(prompt)
        self.tick(complete=meanwhile)
        self.assertEqual(digests.found(digest_id)[1]["spec"]["topics"], [CARS, "chess"])
        self.assertEqual(self.next_run(digest_id), datetime(2026, 11, 23, 10, 0))


class Failing(DigestCase):
    def test_a_failure_is_told_once_and_tried_again_at_the_next_time(self):
        digest_id = self.make()
        self.web.results = {CARS: "search is unavailable: timed out", RUGBY: "search is unavailable: timed out"}
        for week in range(3):
            self.tick(SUNDAY + week * WEEK)
        message = self.only_message()
        self.assertEqual(self.sent.titles(), ["Digest: electric cars and Welsh rugby: no issue this time"])
        self.assertIn("I couldn't search the web", message)
        self.assertIn("try again at its next set time", message)
        self.assertEqual(self.next_run(digest_id), SUNDAY + 3 * WEEK)
        self.web.results = {CARS: [("https://cars.example.org/battery", "2026-12-12")]}
        self.tick(SUNDAY + 3 * WEEK)
        self.assertIn(CARS_FACT, self.sent.items[1]["message"])
        self.assertEqual(jobs.status_of(*digests.found(digest_id)), "active")

    def test_one_topic_that_fails_is_said_in_the_issue(self):
        self.make()
        self.web.results[RUGBY] = "search is unavailable: timed out"
        self.tick()
        self.assertIn(CARS_FACT, self.only_message())
        self.assertIn("Welsh rugby\nI couldn't search the web for this topic this time.", self.only_message())

    def test_a_model_that_is_down_is_a_failure_in_plain_words(self):
        self.make()

        def down(prompt):
            raise OSError("connection refused on 10.0.0.5")
        self.tick(complete=down)
        self.assertIn("I couldn't sum up the pages", self.only_message())
        self.assertNotIn("10.0.0.5", self.only_message())


class Keeping(DigestCase):
    def test_deleting_a_digest_deletes_its_issues_only(self):
        first, second = self.make(topics=[CARS]), self.make(topics=[RUGBY])
        self.tick()
        digests.delete(first)
        self.assertEqual(store.digest_issues(first), [])
        self.assertEqual(len(store.digest_issues(second)), 1)

    def test_an_issue_is_not_kept_for_another_digest_with_the_same_number(self):
        digest_id = self.make(topics=[CARS])
        self.assertFalse(store.add_digest_issue(digest_id, 1.0, 2.0, "t", "x", []))
        self.assertEqual(store.digest_issues(digest_id), [])

    def test_the_safety_check_reads_every_topic(self):
        with unittest.mock.patch.object(jobs.safety, "check_each", return_value=("harm", "No.")) as checked, \
                self.assertRaises(digest_spec.SpecProblem):
            self.make()
        self.assertIn(RUGBY, checked.call_args[0][0])

    def test_the_safety_check_reads_every_change(self):
        digest_id = self.make()
        with unittest.mock.patch.object(digests.safety, "check_each", return_value=("harm", "No.")) as checked, \
                self.assertRaises(digest_spec.SpecProblem):
            digests.change(digest_id, {"topics": ["chess"], "title": "My title"}, {})
        self.assertEqual(checked.call_args[0][0][:2], ["My title", "chess"])
        self.assertEqual(digests.found(digest_id)[1]["spec"]["topics"], [CARS, RUGBY])

    def test_no_model_tool_changes_a_digest(self):
        digest_id = self.make()
        before = store.get_schedule(digest_id)
        for name in ("pause_job", "resume_job", "delete_job"):
            with self.subTest(name):
                self.assertIn(f"digest {digest_id}\"", job_tools.TOOLS[name][0]({"job_id": digest_id}, {}))
                self.assertEqual(store.get_schedule(digest_id), before)
        self.assertIn(f"\"pause digest {digest_id}\"", native_calls.native_tool_result("cancel_scheduled", {"schedule_id": digest_id}, {}, False, None)[0])
        self.assertEqual(store.get_schedule(digest_id), before)

    def test_it_comes_at_most_once_a_day(self):
        for when in ("every 2 hours", "hourly", "tomorrow 08:00", "0 8,20 * * *", "nonsense"):
            with self.subTest(when), self.assertRaises(digest_spec.SpecProblem):
                self.make(when=when)
        self.assertEqual(digests.rows(), [])


class Routes(DigestCase, Server):
    def setUp(self):
        Server.setUp(self)
        DigestCase.setUp(self)
        self.enterContext(unittest.mock.patch.object(connections, "load_config", return_value={}))

    def call(self, method, path, body=None, status=200, **options):
        got, answer = self.request(method, path, body=body, **options)
        self.assertEqual(got, status, answer)
        return json.loads(answer)

    def made(self, **fields):
        return self.call("POST", "/v1/digests", {"topics": [CARS, RUGBY], "own": ["calendar"], "when": "sundays 09:00", **fields}, 201)

    def test_create_show_change_pause_and_delete(self):
        made = self.made()
        self.assertEqual({name: made[name] for name in ("title", "topics", "own", "length", "when", "paused", "state", "issues", "last_issue")},
                         {"title": "Digest: electric cars and Welsh rugby", "topics": [CARS, RUGBY], "own": ["calendar"], "length": "short",
                          "when": "Sundays at 09:00", "paused": False, "state": "active", "issues": 0, "last_issue": None})
        self.assertEqual(made["next_issue"], timing.next_run("0 9 * * 0", datetime.now()).timestamp())
        path = f"/v1/digests/{made['id']}"
        self.assertEqual(self.call("GET", "/v1/digests"), {"digests": [made]})
        changed = self.call("PUT", path, {"topics": ["chess"], "length": "long", "when": "daily 08:00"})
        self.assertEqual((changed["topics"], changed["own"], changed["length"], changed["when"], changed["title"]),
                         (["chess"], ["calendar"], "long", "every day at 08:00", "Digest: chess"))
        self.assertTrue(self.call("POST", f"{path}/pause")["paused"])
        self.call("POST", f"{path}/send", status=400)
        self.assertFalse(self.call("POST", f"{path}/resume")["paused"])
        self.assertEqual(self.call("DELETE", path), {"ok": True})
        self.call("GET", path, status=404)
        self.call("DELETE", path, status=404)
        self.call("PUT", path, {"topics": ["chess"]}, status=404)

    def test_send_now_runs_at_the_next_tick_and_the_issue_can_be_read_later(self):
        digest_id = self.made()["id"]
        self.call("POST", f"/v1/digests/{digest_id}/send", status=202)
        self.web.results = {CARS: [("https://cars.example.org/battery", "")]}
        self.tick(datetime.now() + timedelta(seconds=1))
        self.assertIn(CARS_FACT, self.only_message())
        issue = self.call("GET", f"/v1/digests/{digest_id}/issues")["issues"][0]
        self.assertEqual((issue["text"], issue["points"][0]["url"]), (self.only_message(), "https://cars.example.org/battery"))
        self.assertGreater(self.next_run(digest_id), datetime.now() + timedelta(minutes=30))

    def test_bad_requests_say_why_and_make_nothing(self):
        for body in ({}, {"topics": ["chess"]}, {"topics": "chess", "when": "daily 08:00"}, {"topics": ["chess"], "when": 5},
                     {"topics": ["chess"], "when": "hourly"}, {"topics": ["chess"], "when": "daily 08:00", "own": ["photos"]},
                     {"topics": ["chess"], "when": "daily 08:00", "colour": "red"}, {"topics": ["chess"], "when": "daily 08:00", "title": 5},
                     {"topics": ["chess"], "when": "daily 08:00", "test": True}, {"topics": [], "own": [], "when": "daily 08:00"}, []):
            with self.subTest(body):
                self.assertTrue(self.call("POST", "/v1/digests", body, 400)["error"]["message"])
        self.assertEqual(self.call("GET", "/v1/digests"), {"digests": []})

    def test_no_key_or_another_account_gets_nothing(self):
        digest_id = self.made()["id"]
        for method, path in (("GET", "/v1/digests"), ("POST", "/v1/digests"), ("PUT", f"/v1/digests/{digest_id}"),
                             ("DELETE", f"/v1/digests/{digest_id}"), ("GET", f"/v1/digests/{digest_id}/issues"),
                             ("POST", f"/v1/digests/{digest_id}/send")):
            with self.subTest((method, path)):
                self.call(method, path, {} if method in ("POST", "PUT") else None, 401, authorised=False)
                self.call(method, path, {} if method in ("POST", "PUT") else None, 403, headers={"X-Arty-Other-Account": "1"})
        self.assertIsNotNone(digests.find(digest_id))

    def test_unknown_paths_are_404(self):
        digest_id = self.made()["id"]
        for method, path in (("GET", "/v1/digests/x"), ("GET", "/v1/digests/999"), ("POST", f"/v1/digests/{digest_id}/dance"),
                             ("GET", f"/v1/digests/{digest_id}/issues/1"), ("PUT", "/v1/digests"), ("DELETE", "/v1/digests")):
            with self.subTest((method, path)):
                self.call(method, path, {} if method in ("POST", "PUT") else None, 404)


class Recency(DigestCase):
    def test_the_search_covers_the_time_since_the_last_issue(self):
        self.make(topics=[CARS], when="daily 08:00", now=SUNDAY)
        monday = SUNDAY + DAY - timedelta(hours=1)
        self.tick(monday)
        self.tick(monday + DAY)
        self.tick(monday + 5 * DAY)
        self.assertEqual([call["recent"] for call in self.web.called(SEARCH)], ["week", "day", "week"])
        self.assertEqual(digest_issue.span_word(90), "year")

    def test_own_data_covers_the_longest_gap_between_issues(self):
        friday = datetime(2026, 11, 27, 9, 0)
        for cron, days in (("0 9 * * 1-5", 3), ("0 9 * * 0", 7), ("0 9 * * *", 1), ("0 9 * * 0,3", 4)):
            self.assertEqual(digest_issue.longest_gap_days(cron, friday), days, cron)


if __name__ == "__main__":
    unittest.main()
