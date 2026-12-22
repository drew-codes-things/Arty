import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_reply_tags_turns  # noqa: E402
from test_reply_tags_turns import text_of  # noqa: E402

import brain  # noqa: E402
import content_screen  # noqa: E402
import conversation_delete  # noqa: E402
import later_queue  # noqa: E402
import notify  # noqa: E402
import person_memory  # noqa: E402
import spoken_answer  # noqa: E402
import turn_manner  # noqa: E402
import turn_records  # noqa: E402

ASK = "When is the pool open?"
WRITTEN = ("The pool opens at **09:00**. It costs £3.50. It shuts at 21:30. Lockers are free.\n\nBring:\n- a towel\n- a £1 coin\n\n"
           "Lessons run on Mondays. They cost 5% less online. Dogs may wait outside. The slide is new. The cafe sells soup.\n\n"
           "The old pool was built by the town in **1935** and has three lanes. The big pool came later and has eight lanes. "
           "Buses leave from the door every ten minutes until late in the evening. The staff are friendly and speak many languages.")
LEAD = ["The pool opens at nine am.", "It costs 3 pounds 50.", "It shuts at nine thirty pm.", "Lockers are free.",
        "Bring: first a towel, second a 1 pound coin.", "Lessons run on Mondays.", "They cost 5 percent less online.", "Dogs may wait outside.",
        "The slide is new.", "The cafe sells soup."]
PAUSE = [spoken_answer.FIRST_HALF, spoken_answer.OFFER]
REST = ["The old pool was built by the town in 1935 and has three lanes.", "The big pool came later and has eight lanes.",
        "Buses leave from the door every ten minutes until late in the evening.", "The staff are friendly and speak many languages."]
CHAT = "chat-spoken-0001"
FIRST_SENT = "The pool opens at nine. It is free."
TAKEN_BACK = (("The pool opens at ten. It costs £3.", [], "The pool opens at ten. It costs 3 pounds."),
              (content_screen.MINORS_REPLY, [content_screen.MINORS_TOOL], content_screen.MINORS_REPLY),
              ("(not for me)", [], None))
WAIT_SECONDS = 10
POLL_SECONDS = 0.02


def turn_that_sends(early: str, answer: str, tools_used=(), error=None):
    def run_turn(*_, on_text=None, **__):
        if on_text:
            on_text(early)
        if error:
            raise error
        return answer, list(tools_used), {}, None
    return unittest.mock.patch.object(brain, "run_turn", side_effect=run_turn)


def speech_events(chunks: list[dict]) -> list[str]:
    return [chunk["arty_speech"] for chunk in chunks if "arty_speech" in chunk]


class SpokenTurns(test_reply_tags_turns.TaggedTurns):
    def setUp(self):
        super().setUp()
        self.engine.replies = [WRITTEN]
        self.addCleanup(spoken_answer.last_answers.kept.clear)

    def ask(self, said=ASK, before=(), client="voice", stream=True, **fields):
        fields = {"messages": [*before, {"role": "user", "content": said}], "client": client, "chat_id": CHAT, **fields}
        if stream:
            return self.streamed(**fields)
        status, body = self.chat(stream=False, **fields)
        self.assertEqual(status, 200)
        return json.loads(body)

    def after(self, written=WRITTEN):
        return [{"role": "user", "content": ASK}, {"role": "assistant", "content": written}]

    def test_a_streamed_answer_is_written_in_full_and_said_in_short(self):
        chunks = self.ask()
        self.assertEqual(text_of(chunks), WRITTEN)
        self.assertEqual(speech_events(chunks), [*LEAD, *PAUSE])
        self.assertEqual(chunks[-1]["speech"], " ".join([*LEAD, *PAUSE]))
        self.assertEqual(self.archived, [WRITTEN])

    def test_the_first_sentence_is_said_before_the_last_one_is_written(self):
        chunks = self.ask()
        first_said = next(index for index, chunk in enumerate(chunks) if "arty_speech" in chunk)
        self.assertNotIn("Lessons", text_of(chunks[:first_said]))

    def test_an_unstreamed_answer_and_the_same_turn_again_carry_the_speech(self):
        for _ in range(2):
            answer = self.ask(stream=False, turn_id="turn-spoken-0001")
            self.assertEqual(answer["choices"][0]["message"]["content"], WRITTEN)
            self.assertEqual(answer["speech"], " ".join([*LEAD, *PAUSE]))
        self.assertEqual(self.archived, [WRITTEN])

    def finished_job(self, **fields) -> dict:
        status, body = self.request("POST", "/v1/chat/jobs", {"messages": [{"role": "user", "content": ASK}], "client": "voice", **fields})
        self.assertEqual(status, 202)
        deadline, job = time.monotonic() + WAIT_SECONDS, {"status": "running"}
        while job["status"] == "running" and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
            job = json.loads(self.request("GET", f"/v1/chat/jobs/{json.loads(body)['id']}")[1])
        return job

    def test_a_spoken_chat_job_carries_the_speech(self):
        job = self.finished_job()
        self.assertEqual((job["answer"], job["speech"]), (WRITTEN, " ".join([*LEAD, *PAUSE])))

    def test_words_that_were_taken_back_are_in_no_speech(self):
        for number, (answer, tools_used, said) in enumerate(TAKEN_BACK):
            with self.subTest(answer=answer), turn_that_sends(FIRST_SENT, answer, tools_used):
                turn = {"turn_id": f"turn-taken-back-{number}"}
                self.assertEqual(self.ask(**turn)[-1].get("speech"), said)
                self.assertEqual(self.ask(**turn)[-1].get("speech"), said)
                self.assertEqual(self.ask(stream=False, **turn).get("speech"), said)
                self.assertEqual(self.finished_job().get("speech"), said)

    def test_say_that_again_repeats_the_answer_that_stands(self):
        for answer, tools_used, said in TAKEN_BACK[:2]:
            with self.subTest(answer=answer):
                with turn_that_sends(FIRST_SENT, answer, tools_used):
                    self.ask()
                self.assertEqual(" ".join(speech_events(self.ask("say that again", self.after(answer)))), said)

    def test_a_safety_text_begun_in_short_is_all_in_the_speech(self):
        text = "Please call [Samaritans](https://www.samaritans.org) now. They are kind."
        with turn_that_sends(text[:-15], text, ["safety_crisis"]):
            self.assertIn("samaritans dot org", self.ask()[-1]["speech"])

    def test_a_job_that_failed_keeps_no_speech(self):
        with turn_that_sends(FIRST_SENT, "", error=RuntimeError("the engine stopped")):
            job = self.finished_job()
        self.assertEqual((job["status"], job.get("speech")), ("failed", None))

    def test_a_stopped_job_keeps_what_was_said_before_the_stop(self):
        self.engine.breaks_after, self.engine.is_stopped_by_the_user = 60, True
        job = self.finished_job(turn_id="turn-spoken-stop", chat_id=CHAT)
        self.assertTrue(job["arty"]["stopped"])
        self.assertEqual(job.get("speech"), LEAD[0])

    def test_a_typed_answer_has_no_speech_and_no_spoken_note(self):
        for client in ("", "ios", "android", "desktop"):
            with self.subTest(client=client):
                chunks = self.ask(client=client)
                self.assertEqual(text_of(chunks), WRITTEN)
                self.assertEqual(speech_events(chunks), [])
                self.assertNotIn("speech", chunks[-1])
                self.assertNotIn("speech", self.ask(client=client, stream=False))
        self.assertNotIn(turn_manner.SPOKEN_NOTE, json.dumps(self.engine.bodies, ensure_ascii=False).replace('\\"', '"'))
        self.assertIsNone(self.last_kept())

    def last_kept(self):
        return next(iter(spoken_answer.last_answers.kept.values()), None)

    def test_the_spoken_flag_gets_the_spoken_note(self):
        self.ask(client="desktop", arty_spoken=True)
        self.assertIn(turn_manner.SPOKEN_NOTE, json.dumps(self.engine.main_bodies(), ensure_ascii=False).replace('\\"', '"'))

    def test_a_yes_is_answered_with_the_rest_and_no_model_call(self):
        self.ask()
        calls = len(self.engine.bodies)
        chunks = self.ask("Yes please", self.after())
        self.assertEqual(speech_events(chunks), REST)
        self.assertTrue(text_of(chunks).startswith("The old pool was built by the town in **1935**"))
        self.assertEqual(len(self.engine.bodies), calls)

    def test_a_typed_yes_goes_to_the_model(self):
        self.ask()
        calls = len(self.engine.bodies)
        self.ask("yes", self.after(), client="ios")
        self.assertGreater(len(self.engine.bodies), calls)

    def test_a_deleted_chat_can_not_be_asked_about(self):
        later_queue.init()
        self.ask(turn_id="turn-spoken-0002")
        owner = next(iter(spoken_answer.last_answers.kept))
        conversation_delete.delete({"conversations_dir": str(isolated_state.FOLDER)}, CHAT, owner)
        self.assertIsNone(self.last_kept())

    def sent_when_asked(self, asked=None, **first) -> tuple[int, list[str]]:
        spoken_answer.last_answers.kept.clear()
        self.engine.replies = [WRITTEN]
        self.ask(**first)
        with unittest.mock.patch.object(notify, "send", return_value="sent to Updates in the phone and desktop apps") as send:
            said = speech_events(self.ask("send that to my screen", self.after(), **(asked or {})))
        return send.call_count, said

    def test_an_answer_from_a_private_chat_or_a_shared_place_is_never_sent_on(self):
        shared = {"before": [{"role": "system", "content": f"{person_memory.SHARED_PLACE_NOTE} a room."}]}
        for first in ({"private": True}, {"incognito": True}, shared):
            with self.subTest(first=first):
                self.assertEqual(self.sent_when_asked(**first), (0, [spoken_answer.NOT_SENT_AS_PRIVATE]))
        self.assertEqual(self.sent_when_asked(), (1, [spoken_answer.SENT_TO_SCREEN]))

    def test_a_private_answer_said_again_stays_private(self):
        self.ask(private=True)
        self.archived.clear()
        written = WRITTEN
        with unittest.mock.patch.object(notify, "send") as send:
            for said in ("say that again", "yes", "send that to my screen"):
                chunks = self.ask(said, self.after(written))
                written = text_of(chunks)
                self.assertTrue(speech_events(chunks))
        send.assert_not_called()
        self.assertEqual((self.archived, speech_events(chunks)), ([], [spoken_answer.NOT_SENT_AS_PRIVATE]))

    def test_a_turn_that_may_not_act_sends_nothing(self):
        shared = {"before": [{"role": "system", "content": f"{person_memory.SHARED_PLACE_NOTE} a room."}, *self.after()]}
        for asked in ({"private": True}, {"tool_choice": "none"}, shared):
            with self.subTest(asked=asked), unittest.mock.patch.object(notify, "send", return_value="sent") as send:
                spoken_answer.last_answers.kept.clear()
                self.ask()
                self.ask("send that to my screen", **{"before": self.after(), **asked})
                send.assert_not_called()

    def test_a_corrected_message_is_not_answered_from_the_last_answer(self):
        self.ask()
        calls = len(self.engine.bodies)
        fixed = {"role": "user", "content": "yes", "fix": {"heard": "yet"}}
        self.streamed(messages=[*self.after(), fixed], client="voice", chat_id=CHAT)
        self.assertGreater(len(self.engine.bodies), calls)

    def test_nothing_more_is_said_after_a_stop(self):
        record = turn_records.TurnRecord("turn", 0.0)
        self.assertTrue(record.add_speech("One."))
        record.stopped = True
        self.assertFalse(record.add_speech("Two."))
        record.settle_speech(["Three."])
        self.assertEqual(record.shown_speech(), "One.")


if __name__ == "__main__":
    unittest.main()
