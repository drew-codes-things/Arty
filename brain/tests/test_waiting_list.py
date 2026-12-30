import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import gpu_queue  # noqa: E402
import gpu_wait  # noqa: E402
import held_actions  # noqa: E402
import later_queue  # noqa: E402
import made_things  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402
import waiting_list  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
QUESTION = "what were the main causes of the first world war"


class WaitingList(Server):
    def setUp(self):
        super().setUp()
        later_queue.init()
        share_links.init()
        with store.write_lock, store.connect() as connection:
            for table in ("later", "tasks", "made_by", "job_times"):
                connection.execute(f"DELETE FROM {table}")
        patcher = unittest.mock.patch.object(brain.connections, "load_config", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.phone = brain.make_device_key("Sam's phone", "127.0.0.1")["api_key"]
        self.tablet = brain.make_device_key("Robin's tablet", "127.0.0.1")["api_key"]

    def call(self, method, path, key=None, body=None):
        headers = {"Authorization": f"Bearer {key}"} if key else None
        status, reply = self.request(method, path, body=body, headers=headers, authorised=key is None)
        return status, json.loads(reply)

    def ask(self, key=None, message=QUESTION):
        status, item = self.call("POST", "/v1/later", key, {"message": message})
        self.assertIn(status, (200, 201))
        return item["id"]

    def questions(self, key=None):
        return self.call("GET", "/v1/later", key)[1]["items"]

    def jobs(self, key=None):
        return self.call("GET", "/v1/later", key)[1]["jobs"]

    def job(self, title, key=None, **fields):
        with made_things.made_for(held_actions.key_caller(f"Bearer {key}") if key else ""):
            task = store.create_task(title, "do it", fields.pop("source", "chat"), **{name: fields.pop(name) for name in ("shown_title",) if name in fields})
        if fields:
            store.update_task(task["id"], **fields)
        return task["id"]

    def test_a_second_device_sees_only_its_own_questions(self):
        mine, theirs = self.ask(self.phone), self.ask(self.tablet, "how far away is the moon from us")
        self.assertEqual([item["id"] for item in self.questions(self.phone)], [mine])
        self.assertEqual([item["id"] for item in self.questions(self.tablet)], [theirs])
        self.assertEqual(self.call("GET", "/v1/later", self.phone)[1]["waiting"], 1)
        self.assertEqual({item["id"] for item in self.questions()}, {mine, theirs})

    def test_a_second_device_can_not_cancel_move_or_share_it(self):
        mine = self.ask(self.phone)
        self.assertEqual(self.call("DELETE", f"/v1/later/{mine}", self.tablet)[0], 404)
        self.assertEqual(self.call("POST", f"/v1/later/{mine}/front", self.tablet, {})[0], 404)
        self.assertEqual(self.questions(self.phone)[0]["status"], "waiting")
        later_queue.finish(mine, later_queue.DONE, "Alliances.")
        self.assertEqual(self.call("POST", "/v1/shares", self.tablet, {"kind": "later", "id": mine})[0], 404)
        self.assertEqual(self.call("POST", "/v1/shares", self.phone, {"kind": "later", "id": mine})[0], 201)

    def test_its_own_device_and_artys_own_key_can(self):
        first, second = self.ask(self.phone), self.ask(self.phone, "how far away is the moon from us")
        self.assertEqual(self.call("POST", f"/v1/later/{second}/front", self.phone, {})[0], 200)
        self.assertEqual(self.call("DELETE", f"/v1/later/{first}", self.phone)[0], 200)
        self.assertEqual(self.call("DELETE", f"/v1/later/{second}")[0], 200)

    def test_the_same_question_from_two_devices_is_kept_for_each(self):
        self.assertNotEqual(self.ask(self.phone), self.ask(self.tablet))
        self.assertEqual(self.ask(self.phone), self.questions(self.phone)[0]["id"])

    def test_a_question_from_before_the_record_shows_only_with_artys_own_key(self):
        old = self.ask(self.phone)
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM made_by")
        self.assertEqual((self.questions(self.phone), [item["id"] for item in self.questions()]), ([], [old]))

    def test_a_reused_number_never_passes_to_the_earlier_device(self):
        mine = self.ask(self.phone)
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE later SET created = created + 1 WHERE id = ?", (mine,))
        self.assertEqual(self.questions(self.phone), [])

    def test_every_state_is_said_in_words(self):
        later_queue.finish(self.ask(message="why is the sky blue"), later_queue.EXPIRED)
        self.ask()
        self.ask(message="how far away is the moon from us")
        said = {item["message"]: item["state_words"] for item in self.questions()}
        self.assertEqual(said, {
            "why is the sky blue": "Dropped after waiting too long", QUESTION: "Waiting, next in line, starts in under a minute",
            "how far away is the moon from us": "Waiting, number 2 in line, can't tell yet how long"})
        self.assertEqual(set(waiting_list.QUESTION_WORDS), set(later_queue.STATES))
        self.assertEqual(set(waiting_list.JOB_WORDS), set(store.TASK_STATES))

    def test_the_time_until_it_starts_is_said_when_it_is_known(self):
        item = {"status": "waiting", **gpu_queue.Place(2, "asked", 240).public()}
        self.assertEqual(waiting_list.state_words(item, waiting_list.QUESTION_WORDS), "Waiting, number 2 in line, starts in about 4 minutes")

    def test_jobs_come_with_their_state_and_a_finished_one_with_its_answer(self):
        self.job("compare tide tables", self.phone, status="done", result="Dover is highest.")
        self.job("a long title with every word of the request", self.phone, shown_title="Read the report")
        jobs = self.jobs(self.phone)
        self.assertEqual([(job["title"], job["state_words"], job["answer"]) for job in jobs],
                         [("Read the report", "Waiting, next in line, starts in under a minute", None),
                          ("compare tide tables", "Done", "Dover is highest.")])
        self.assertEqual(set(jobs[0]) & {"token", "instructions", "history", "chat"}, set())

    def test_a_job_that_did_not_work_does_not_show_its_error_as_an_answer(self):
        self.job("compare tide tables", status="failed", result="ValueError: x")
        self.assertEqual([(job["state_words"], job["answer"]) for job in self.jobs()], [("Didn't work", None)])

    def test_jobs_of_another_device_voice_notes_and_long_finished_jobs_are_left_out(self):
        self.job("Sam's job", self.phone)
        self.job("a background job")
        self.job("a voice note", self.phone, source=store.PRIVATE_VOICE_NOTE)
        self.job("a job on the PC", self.phone, source=store.PC_JOB)
        old = self.job("done last week", self.phone, status="done", result="x")
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE tasks SET updated = updated - ? WHERE id = ?", (waiting_list.FINISHED_SHOWN_SECONDS + 60, old))
        self.assertEqual([job["title"] for job in self.jobs(self.phone)], ["Sam's job"])
        self.assertEqual(self.jobs(self.tablet), [])
        self.assertEqual([job["title"] for job in self.jobs()], ["a background job", "Sam's job"])

    def test_asking_for_one_state_answers_with_questions_only(self):
        self.job("a background job")
        self.assertEqual(self.call("GET", "/v1/later?status=waiting")[1]["jobs"], [])

    def test_the_wait_is_said_in_one_sentence_every_app_shows(self):
        busy = gpu_wait.Busy(gpu_wait.TRAINING)
        self.assertEqual(gpu_wait.slow_words(busy, "about 3 minutes"),
                         "The GPU is training my own model, so replies are slow. A reply would take about 3 minutes.")
        self.assertEqual(gpu_wait.slow_words(None, None), "Arty is answering another chat first. Can't tell yet how long a reply would take.")
        with unittest.mock.patch.object(gpu_wait.busy_check, "known", return_value=busy):
            self.assertEqual(self.call("GET", "/v1/wait")[1]["words"], gpu_wait.slow_words(busy, None))
        with unittest.mock.patch.object(gpu_wait.busy_check, "known", return_value=None):
            self.assertNotIn("words", self.call("GET", "/v1/wait")[1])

    def test_an_app_that_waits_for_its_own_reply_is_not_told_of_another_chat(self):
        with unittest.mock.patch.object(gpu_wait.busy_check, "known", return_value=None), \
                unittest.mock.patch.object(gpu_wait, "ahead_now", return_value=1):
            self.assertEqual(self.call("GET", "/v1/wait")[1]["ahead"], 1)
            alone = self.call("GET", "/v1/wait?answering=1")[1]
        self.assertEqual((alone["ahead"], alone["delayed"]), (0, False))
        self.assertNotIn("words", alone)
        with unittest.mock.patch.object(gpu_wait.busy_check, "known", return_value=None), \
                unittest.mock.patch.object(gpu_wait, "ahead_now", return_value=2):
            self.assertEqual(self.call("GET", "/v1/wait?answering=1")[1]["ahead"], 1)
            self.assertEqual(self.call("GET", "/v1/wait?answering=0")[1]["ahead"], 2)

    def test_another_device_learns_and_changes_nothing_by_saying_it_is_answering(self):
        with unittest.mock.patch.object(gpu_wait.busy_check, "known", return_value=None), \
                unittest.mock.patch.object(gpu_wait, "ahead_now", return_value=3):
            plain = self.call("GET", "/v1/wait", self.tablet)[1]
            claimed = self.call("GET", "/v1/wait?answering=1", self.tablet)[1]
            self.assertEqual(claimed, {**plain, "ahead": plain["ahead"] - 1})
            for odd in ("3", "-5", "01", "true", "", "1%00", "0&answering=1", "1000000"):
                self.assertEqual(self.call("GET", f"/v1/wait?answering={odd}", self.tablet)[1], plain, odd)
            self.assertEqual(self.call("GET", "/v1/wait?answering=1&answering=1", self.tablet)[1], claimed)
            self.assertEqual(self.call("GET", "/v1/wait", self.phone)[1], plain)
            self.assertEqual(self.request("GET", "/v1/wait?answering=1", authorised=False)[0], 401)
        with unittest.mock.patch.object(gpu_wait.busy_check, "known", return_value=None), \
                unittest.mock.patch.object(gpu_wait, "ahead_now", return_value=0):
            self.assertEqual(self.call("GET", "/v1/wait?answering=1", self.tablet)[1]["ahead"], 0)

    def test_the_docs_say_what_answering_does_and_does_not_do(self):
        docs = API_DOCS.read_text(encoding="utf-8")
        for needle in ("- `?answering=1`", "one less, never below 0", "Any other value counts as not sent", "changes only this one answer"):
            self.assertIn(needle, docs)

    def test_the_docs_describe_the_words(self):
        docs = API_DOCS.read_text(encoding="utf-8")
        for needle in ("`state_words`", "`jobs`", "`words`"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
