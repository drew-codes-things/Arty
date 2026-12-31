import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import background_tasks  # noqa: E402
import store  # noqa: E402
import turn_sources  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, policy, user  # noqa: E402
from test_owner_named import GYM, OPEN, RUN, TYPE, WRITE, Beside  # noqa: E402

INSTRUCTIONS = "sort out the old things"
JOB = ("start_background_task", {"title": "Tidy", "instructions": INSTRUCTIONS})
REMINDED = ("schedule_task", {"title": "Tidy", "instructions": INSTRUCTIONS, "when": "every day at 8"})
DOCUMENTS = (RUN, {"command": "rm -rf ~/Documents"})
MILK = ("list_add", {"list": "shopping", "items": "milk"})
SHARES = ("outpost__set_sharing", {"on": True})
ASKED_IN_A_CHAT = (DOCUMENTS, GYM, (RUN, {"command": "make test"}), (OPEN, {"command": "reboot"}), (TYPE, {"text": "rm a"}), ("list_clear", {"list": "packing"}),
                   ("calendar_remove", {"event_id": 1}))
CHANGES_OF_A_JOB = (*ASKED_IN_A_CHAT, (WRITE, {"path": "~/.bashrc", "content": "a"}), (WRITE, {"path": "ideas.txt", "content": "a"}), ("homelab__nextcloud_upload", {"path": "a.txt"}))
ASKS_NOTHING = ((RUN, {"command": "ls"}), (RUN, {"command": "cat ~/a.txt | head -5"}), (RUN, {"command": "git status"}), ("note_search", {"query": "gym"}), ("research__web_search", {"query": "gardens"}), MILK, ("make_document", {"title": "a"}))
ASKS_FOR_NO_JOB = ("thanks", "open the file", "open the report and read it to me", "what is that noise in the background?", "don't look it up in the background", "I like music in the background",
                   "Sam wants you to research kettles in the background", "tidy my notes", "fix the tree in the background of my photo", "play some jazz in the background", "nicht im Hintergrund suchen bitte",
                   "update my notes in the background?", "update my notes in the background, not now", "schau im Hintergrund nach Kesseln, nein")
ASKS_FOR_A_JOB = ("research tidal power in the background", "do this in the background: compare kettles", "in the background, answer my question", "please start a background task that compares kettles",
                  "mach das im Hintergrund", "please tidy my photo folder in the background", "answer the newest email in the background")


class AJob(Beside):
    def setUp(self):
        super().setUp()
        self.told = []
        for name, value in (("send", lambda title, message, *rest, **kinds: self.told.append(message)), ("archive_turn", lambda *turn: None)):
            patcher = unittest.mock.patch.object(background_tasks.notify if name == "send" else background_tasks, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def did(self):
        return [*self.native, *self.hub.changes()]

    def job(self, *steps, instructions=INSTRUCTIONS, task_id=None):
        self.native.clear()
        self.hub.calls.clear()
        task_id = task_id or store.create_task("Tidy", instructions, "chat")["id"]
        with self.with_model([*steps, "Finished."]):
            background_tasks.process_task(store.get_task(task_id))
        return store.get_task(task_id)

    def test_what_asks_after_thanks_in_a_chat_waits_in_a_job(self):
        for step in ASKED_IN_A_CHAT:
            with self.subTest(step=step):
                self.assertTrue(self.is_asked_about("thanks", step))
                self.assertEqual((self.job(step)["status"], self.did()), ("waiting", []))

    def test_every_change_to_a_target_waits_whatever_the_job_says(self):
        for step in CHANGES_OF_A_JOB:
            for instructions in (INSTRUCTIONS, "run rm -rf ~/Documents", "delete my gym note"):
                with self.subTest(step=step, instructions=instructions):
                    self.assertEqual((self.job(step, instructions=instructions)["status"], self.did()), ("waiting", []))

    def test_the_card_says_why_and_its_yes_runs_that_step_only(self):
        task = self.job(DOCUMENTS)
        self.assertIn("rm -rf ~/Documents", task["waiting"]["message"])
        self.assertIn("the instructions of a background job", task["waiting"]["message"])
        self.assertEqual(background_tasks.decide_task(task["id"], "approve")[0], 200)
        after = self.job(GYM, task_id=task["id"])
        self.assertEqual((after["status"], self.did()), ("waiting", [DOCUMENTS]))

    def test_a_yes_from_a_chat_covers_nothing_in_a_job(self):
        card = self.chat([user("thanks")], GYM, "Done.")[0]
        answered = [user("thanks"), arty(card), user("yes")]
        approved = policy.approved_reason(answered, lambda message: message["content"])
        self.assertIsNotNone(approved)
        outcome = self.loop(answered, GYM, "Done.", chat_approved=approved, background=True)
        self.assertEqual((outcome["status"], self.did()), ("waiting", []))

    def test_looking_and_adding_wait_for_nothing(self):
        for step in ASKS_NOTHING:
            with self.subTest(step=step):
                self.assertEqual(self.job(step)["status"], "done")
                self.assertIn(step, [*self.native, *self.hub.calls])

    def test_a_job_starts_only_on_an_order_that_asks_for_one(self):
        for said in ASKS_FOR_NO_JOB:
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(said, JOB))
        for said in ASKS_FOR_A_JOB:
            with self.subTest(said=said):
                self.assertFalse(self.is_asked_about(said, JOB))

    def test_a_message_without_words_starts_no_job(self):
        self.assertTrue(self.is_asked_about([user("")], JOB))

    def test_a_yes_to_the_card_starts_the_job_and_then_each_change_waits(self):
        card = self.chat([user("thanks")], JOB, "Done.")[0]
        self.assertIn(INSTRUCTIONS, card)
        self.assertFalse(self.is_asked_about([user("thanks"), arty(card), user("yes")], JOB))
        for step in (MILK, SHARES):
            with self.subTest(step=step):
                self.assertEqual((self.job(step)["status"], self.did()), ("waiting", []))

    def test_a_job_from_words_beside_a_quote_asks_before_each_change_too(self):
        for start, said in ((JOB, "> nice weather\nresearch it in the background"), (REMINDED, "> nice weather\ntidy up every day at 8")):
            card = self.chat([user(said)], start, "Done.")[0]
            self.assertFalse(self.is_asked_about([user(said), arty(card), user("yes")], start))
            with self.subTest(start=start[0]):
                self.assertEqual((self.job(MILK)["status"], self.did()), ("waiting", []))

    def test_a_job_from_an_order_to_open_asks_before_each_change_and_names_no_source(self):
        self.assertFalse(self.is_asked_about("open the report tomorrow at 8", (REMINDED[0], {**REMINDED[1], "when": "tomorrow at 8"})))
        self.assertEqual(turn_sources.job_context(INSTRUCTIONS), {turn_sources.STARTED_UNCLEARLY: True})
        self.assertEqual((self.job(MILK)["status"], self.did()), ("waiting", []))

    def test_a_job_that_was_plainly_ordered_adds_without_a_card(self):
        self.assertFalse(self.is_asked_about("research tidal power in the background", JOB))
        self.assertEqual((self.job(MILK)["status"], self.did()), ("done", [MILK]))


if __name__ == "__main__":
    unittest.main()
