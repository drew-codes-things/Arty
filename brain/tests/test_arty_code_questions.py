import contextlib
import json
import sys
import time
import unittest
import unittest.mock
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_arty_code  # noqa: E402

import allow_cards  # noqa: E402
import announcements  # noqa: E402
import arty_code_checks  # noqa: E402
import arty_code_jobs  # noqa: E402
import notify  # noqa: E402
import store  # noqa: E402


class OneAnswerForOneQuestion(test_arty_code.Served):
    def setUp(self):
        super().setUp()
        self.sent = []
        listener = self.enterContext(unittest.mock.patch.object(notify, "listeners", [announcements.record_announcement]))
        listener.append(lambda title, message, actions, urgent, category: self.sent.append(actions))

    def links(self):
        card = self.job()["waiting"]["card"]
        self.until(lambda: any(self.sent) and card in [actions for actions in self.sent if actions][-1][0]["callback"])
        return {action["label"]: urllib.parse.urlsplit(action["url"]) for action in [actions for actions in self.sent if actions][-1]}

    def tap(self, link):
        return self.request("POST", f"{link.path}?{link.query}", authorised=False)[0]

    def second_question(self):
        doing = self.asked("ask_the_same_twice")
        first = self.links(), self.job()["waiting"]["card"]
        self.assertEqual(self.tap(first[0]["Approve"]), 200)
        self.until(lambda: self.job()["status"] == "waiting" and self.job()["waiting"]["card"] != first[1])
        return doing, *first

    def test_a_link_says_yes_to_its_own_question_once(self):
        doing, old_links, _card = self.second_question()
        for label in ("Approve", "Deny"):
            self.assertEqual(self.tap(old_links[label]), 403)
        self.assertEqual(self.request("GET", f"{old_links['Approve'].path}?{old_links['Approve'].query}", authorised=False)[0], 403)
        self.assertEqual(self.job()["status"], "waiting")
        self.assertEqual(self.tap(self.links()["Deny"]), 200)
        self.assertIn("True False", self.finished(doing)["result"])

    def test_the_yes_that_started_the_job_answers_no_question(self):
        self.say()
        start = self.links()["Approve"]
        self.assertEqual(self.tap(start), 200)
        self.assertNotEqual(self.tap(start), 200)
        store.claim_arty_code_task()
        task = self.job()
        arty_code_jobs.Follower(task, task["history"]).ask("Run: npm install")
        self.assertEqual(self.tap(start), 403)
        self.assertEqual(self.job()["status"], "waiting")

    def test_no_other_token_answers(self):
        self.say()
        task, links = self.job(), self.links()
        approve = links["Approve"].path
        for token in (task["token"], task["waiting"]["card"], "", links["Cancel task"].query.removeprefix("token=")):
            self.assertEqual(self.request("POST", f"{approve}?token={token}", authorised=False)[0], 403)
        with contextlib.closing(store.connect()) as connection, connection:
            connection.execute("UPDATE tasks SET waiting = json_set(waiting, '$.message', 'something else') WHERE id = ?", (task["id"],))
        self.assertEqual(self.tap(links["Approve"]), 403)
        self.assertEqual(self.job()["status"], "waiting")

    def test_the_cancel_link_keeps_working_while_the_job_does(self):
        self.say()
        cancel = self.links()["Cancel task"]
        self.answer("approve")
        store.claim_arty_code_task()
        self.assertEqual(self.tap(cancel), 200)
        self.assertEqual(self.job()["status"], "cancelled")

    def by_app(self, action, **fields):
        return self.request("POST", f"/v1/tasks/{self.job()['id']}/{action}", body={"via": "iphone", **fields})

    def test_an_app_names_the_question_it_answers(self):
        doing, _links, first_card = self.second_question()
        for old in ({}, {"card": first_card}, {"card": ""}, {"card": 7}, {"card": "0123456789abcdef"}):
            for action in ("approve", "deny"):
                self.assertEqual(self.by_app(action, **old)[0], 409, old)
        self.assertEqual(self.job()["status"], "waiting")
        shown = [item for item in json.loads(self.request("GET", "/v1/announcements")[1])["announcements"] if item["actions"]]
        self.assertEqual([shown[-2]["card"], shown[-1]["card"]], [first_card, self.job()["waiting"]["card"]])
        self.assertEqual(self.by_app("deny", card=shown[-1]["card"])[0], 200)
        self.assertIn("True False", self.finished(doing)["result"])


class AnAnswerIsTaken(test_arty_code.Served):
    def follower(self):
        self.say()
        self.answer("approve")
        task = store.claim_arty_code_task()
        follower = arty_code_jobs.Follower(task, task["history"])
        follower.ask("Run: npm install")
        return follower

    def test_a_yes_that_ran_out_counts_as_no(self):
        follower = self.follower()
        self.answer("approve")
        with contextlib.closing(store.connect()) as connection, connection:
            connection.execute("UPDATE allow_cards SET expires = ?", (time.time() - 1,))
        self.assertFalse(follower.answer().is_allowed)

    def test_an_answer_is_taken_once_and_the_job_goes_on(self):
        follower = self.follower()
        self.assertIsNone(follower.answer())
        self.answer("approve")
        self.assertTrue(follower.answer().is_allowed)
        self.assertEqual((self.job()["status"], self.job()["waiting"]), ("running", None))
        self.assertIsNone(follower.answer())

    def test_a_question_taken_back_can_not_be_answered(self):
        follower = self.follower()
        card = self.job()["waiting"]["card"]
        follower.take_back()
        self.assertEqual((self.job()["status"], self.job()["waiting"]), ("running", None))
        self.assertEqual(store.get_allow_card(card)["state"], allow_cards.WITHDRAWN)

    def test_a_job_without_a_yes_is_never_begun(self):
        store.create_task("a job", "a job", store.ARTY_CODE, chat=test_arty_code.CHAT)
        self.assertIsNone(store.claim_arty_code_task())
        self.assertFalse(arty_code_jobs.step())
        self.assertEqual(self.job()["status"], "queued")

    def test_letters_that_steer_the_screen_are_left_out(self):
        steering = "Run:\x1b[2J ls\x07 \u202egnp.exe\u200b\x00"
        self.assertEqual(arty_code_checks.cleaned(steering, 100), "Run:[2J ls gnp.exe")
        shown = arty_code_jobs.question_words(1, steering)
        self.assertTrue(all(letter.isprintable() or letter == "\n" for letter in shown))


if __name__ == "__main__":
    unittest.main()
