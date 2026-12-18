import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_turn_resume  # noqa: E402
from test_turn_resume import ANSWER, TURN, WAIT_SECONDS, ResumeFixture, headers  # noqa: E402

import memory_doubts  # noqa: E402
import memory_evidence  # noqa: E402
import memory_questions  # noqa: E402
import turn_records  # noqa: E402

HEARD = "Saving the"
API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"


class TheRecordSaysWhatWasHeard(unittest.TestCase):
    def setUp(self):
        self.records = turn_records.TurnRecords(clock=lambda: 0.0)

    def test_a_turn_nobody_reported_on_has_no_heard_text(self):
        record, _ = self.records.claim("turn-a")
        self.assertIsNone(turn_records.view(record, [])["heard"])

    def test_what_was_heard_is_kept_even_after_the_turn_finished(self):
        record, _ = self.records.claim("turn-b")
        self.records.finish(record, "One. Two. Three.", [], [], "stop", {}, {}, "id", 0)
        self.assertIs(self.records.note_heard("turn-b", "One."), record)
        self.assertEqual(turn_records.view(record, [])["heard"], "One.")

    def test_heard_text_is_cut_to_a_safe_length(self):
        record, _ = self.records.claim("turn-c")
        self.records.note_heard("turn-c", "x" * (turn_records.HEARD_CHARS + 50))
        self.assertEqual(len(record.heard), turn_records.HEARD_CHARS)

    def test_an_unknown_turn_keeps_nothing(self):
        self.assertIsNone(self.records.note_heard("never-started", "anything"))


class StoppingWithWhatWasHeard(ResumeFixture):
    def stop_with(self, body):
        sent, _ = headers("desktop")
        status, answer = self.request("POST", f"/v1/chat/turns/{TURN}/stop", body, sent)
        return status, json.loads(answer)

    def test_the_stop_keeps_what_the_person_actually_heard_with_the_turn(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        status, body = self.stop_with({"heard": HEARD})
        self.assertEqual((status, body), (200, {"stopped": True}))
        self.turns.release.set()
        connection.close()
        _, state = self.turn_state()
        self.assertEqual(state["heard"], HEARD)

    def test_a_reply_that_had_finished_still_records_how_much_was_spoken(self):
        self.turns.release.set()
        self.post("phone")
        status, body = self.stop_with({"heard": HEARD})
        self.assertEqual((status, body), (200, {"stopped": False}))
        _, state = self.turn_state()
        self.assertEqual((state["answer"], state["heard"]), (ANSWER, HEARD))

    def test_heard_must_be_text(self):
        self.turns.release.set()
        self.post("phone")
        status, _ = self.stop_with({"heard": 12})
        self.assertEqual(status, 400)
        _, state = self.turn_state()
        self.assertIsNone(state["heard"])

    def test_a_stop_without_heard_text_leaves_it_unknown(self):
        self.turns.release.set()
        self.post("phone")
        self.stop_with({})
        _, state = self.turn_state()
        self.assertIsNone(state["heard"])


class StoppingBeforeAMemoryQuestionWasHeard(ResumeFixture):
    def setUp(self):
        super().setUp()
        isolated_state.clear()
        clash = memory_doubts.clash_between("Lives in York", "Lives in Leeds")
        memory_doubts.hold("Robin", clash, memory_evidence.made(memory_evidence.INFERRED))
        self.reply = memory_questions.with_question(ANSWER, True)
        self.turns.release.set()
        with unittest.mock.patch.object(test_turn_resume, "ANSWER", self.reply):
            self.post("phone")

    def stop_with(self, body):
        sent, _ = headers("desktop")
        return self.request("POST", f"/v1/chat/turns/{TURN}/stop", body, sent)[0]

    def asks(self):
        return memory_doubts.waiting()[0]["asks"]

    def test_the_stop_gives_back_a_question_the_person_never_heard(self):
        self.assertEqual(self.asks(), 1)
        self.assertEqual(self.stop_with({"heard": ANSWER}), 200)
        self.assertEqual(self.asks(), 0)

    def test_the_stop_keeps_a_question_that_was_heard(self):
        self.assertEqual(self.stop_with({"heard": self.reply}), 200)
        self.assertEqual(self.asks(), 1)


class TheApiDocsDescribeHeard(unittest.TestCase):
    def test_the_stop_and_the_turn_view_name_heard(self):
        docs = API_DOCS.read_text(encoding="utf-8")
        self.assertIn('`{"heard": "<what was spoken before the stop>"}`', docs)
        self.assertIn('"heard"', docs)


if __name__ == "__main__":
    unittest.main()
