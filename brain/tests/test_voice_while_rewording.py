import json
import os
import sys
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

from test_busy_voice import BUSY, FETCH_CALL, PAGE_TEXT, BusyTurns, lines_in  # noqa: E402
from test_quick_first import LINE, SPOKEN  # noqa: E402
from test_reply_tags_turns import text_of  # noqa: E402
from test_spoken_turns import speech_events  # noqa: E402
from test_voice_check import DRAFT, LIKE_ROBIN, SAME_START, learned  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import busy_voice  # noqa: E402
import connections  # noqa: E402
import quick_first  # noqa: E402
import step_words  # noqa: E402
import voice_check  # noqa: E402
import writing_voice  # noqa: E402

ASK = "Help me compose a reply to Sam, I can't make Thursday"
ASK_WITHOUT_A_DRAFT = "Put an email for Sam about Thursday in my drafts"
TURN = {"turn_id": "turn-rewording-0001", "chat_id": "chat-rewording-0001"}
REWRITE_START = voice_check.REWRITE_PROMPT.partition("\n")[0]
SAVES_A_DRAFT = {"function": {"name": "email_draft", "arguments": {"to": "sam@example.org", "subject": "Thursday", "body": DRAFT}}}
GET_READY = brain.get_ready_to_speak_first
HANGS_SECONDS = 5.0
AT_ONCE_SECONDS = 2.0


class RewordedTurns(BusyTurns):
    def setUp(self):
        super().setUp()
        self.while_rewording, self.answers = lambda: None, self.engine.json
        for patch in (unittest.mock.patch.dict(os.environ, {writing_voice.FILE_SETTING: str(self.folder / "voice" / "writing-voice.json")}),
                      unittest.mock.patch.object(connections, "engine_or_plain_json", side_effect=self.answered)):
            patch.start()
            self.addCleanup(patch.stop)
        writing_voice.save(learned("Robin"))
        self.engine.replies = [DRAFT]

    def answered(self, url, body=None, headers=None, timeout=600):
        if str(body["messages"][-1]["content"]).startswith(SAME_START):
            return {"message": {"role": "assistant", "content": json.dumps(voice_check.SAYS_THE_SAME)}, "done": True, "done_reason": "stop"}
        if not str(body["messages"][-1]["content"]).startswith(REWRITE_START):
            return self.answers(url, body, headers, timeout)
        self.while_rewording()
        return {"message": {"role": "assistant", "content": json.dumps({"text": LIKE_ROBIN})}, "done": True, "done_reason": "stop"}

    def stop(self):
        status, body = self.request("POST", f"/v1/chat/turns/{TURN['turn_id']}/stop", body={"chat_id": TURN["chat_id"]})
        self.assertEqual((status, json.loads(body)["stopped"]), (200, True))

    def stop_and_hang(self):
        never = threading.Event()
        self.stop()
        never.wait(HANGS_SECONDS)


class WhileADraftIsReworded(RewordedTurns):
    def test_the_line_said_first_and_the_waiting_lines_go_on_and_only_the_reworded_text_follows(self):
        self.while_rewording = lambda: self.time.pass_by(20)
        with unittest.mock.patch.object(brain, "quick_opening", side_effect=lambda *_: quick_first.Opening(LINE)), \
                unittest.mock.patch.object(brain, "get_ready_to_speak_first", side_effect=self.ready_with_a_line):
            chunks = self.busy(ASK, **{**SPOKEN, **BUSY, "arty_quick_first": True})
        self.assertEqual(lines_in(chunks), [busy_voice.STILL_HERE])
        self.assertEqual(text_of(chunks), f"{LINE}\n\n{LIKE_ROBIN}")
        self.assertEqual(self.kept(), [f"{LINE}\n\n{LIKE_ROBIN}"])

    def ready_with_a_line(self, on_text, draft=None):
        GET_READY(on_text, draft)
        quick_first.current().own_line = LINE
        quick_first.current().about_to_use("weather")

    def test_a_waiting_line_is_said_again_while_the_text_of_a_tool_is_reworded(self):
        self.while_rewording = lambda: self.time.pass_by(20)
        self.engine.replies = [{"content": "", "tool_calls": [FETCH_CALL]},
                               {"content": "I read it. Now I save the draft.", "tool_calls": [SAVES_A_DRAFT]}, "It is saved."]
        with self.tools_take(0, [PAGE_TEXT]):
            chunks = self.busy(ASK_WITHOUT_A_DRAFT)
        self.assertTrue(text_of(chunks).startswith("I read it."), text_of(chunks))
        self.assertEqual(lines_in(chunks), [busy_voice.STILL_HERE])

    def test_the_whole_reworded_text_is_spoken(self):
        chunks = self.busy(ASK, client="voice")
        self.assertEqual(text_of(chunks), LIKE_ROBIN)
        self.assertIn("It's about our meeting on Thursday", " ".join(speech_events(chunks)))
        self.assertNotIn("I am writing with regard", json.dumps(chunks))

    def test_the_steps_show_the_rewording_as_it_runs(self):
        seen = []
        real = brain.send_step

        def noting(send_chunk, step):
            seen.append(step)
            return real(send_chunk, step)
        self.while_rewording = lambda: seen.append("rewording")
        with unittest.mock.patch.object(brain, "send_step", side_effect=noting):
            chunks = self.busy(ASK, arty_steps=True)
        before = seen[seen.index("rewording") - 1]
        self.assertEqual((before["label"], before["state"]), (step_words.CHECKS_ANSWER.doing, "running"))
        self.assertTrue(all(step["state"] == "done" for step in chunks[-1]["arty"]["timeline"]["steps"]))


class AStop(RewordedTurns):
    def stopped_turn(self, said=ASK, **fields):
        started = time.monotonic()
        chunks = self.busy(said, **TURN, **fields)
        self.assertLess(time.monotonic() - started, AT_ONCE_SECONDS)
        return chunks

    def test_it_ends_the_rewording_of_a_reply_at_once(self):
        self.while_rewording = self.stop_and_hang
        chunks = self.stopped_turn()
        self.assertEqual(text_of(chunks), agent_loop.USER_STOPPED_ANSWER)
        self.assertEqual(self.kept(), [])
        self.assertTrue(self.busy(ASK, **TURN)[-1]["arty"]["stopped"])

    def test_it_ends_the_rewording_of_the_text_of_a_tool_and_nothing_is_saved(self):
        self.while_rewording = self.stop_and_hang
        self.engine.replies = [{"content": "", "tool_calls": [SAVES_A_DRAFT]}, "It is saved."]
        with unittest.mock.patch.object(agent_loop, "run_tool_call") as run:
            chunks = self.stopped_turn(ASK_WITHOUT_A_DRAFT)
        self.assertEqual(text_of(chunks), agent_loop.USER_STOPPED_ANSWER)
        run.assert_not_called()

    def test_it_ends_the_rewording_of_a_new_draft(self):
        self.while_rewording = self.stop_and_hang
        chunks = self.stopped_turn("Write an email to Sam that I can't make it at 3pm on 14 May, Thursday, I'm in Leeds")
        self.assertEqual(text_of(chunks), agent_loop.USER_STOPPED_ANSWER)

    def test_it_ends_the_reply_while_the_model_still_writes_it(self):
        self.engine.breaks_after, self.engine.is_stopped_by_the_user = 40, True
        chunks = self.stopped_turn()
        self.assertEqual(text_of(chunks), agent_loop.USER_STOPPED_ANSWER)

    def test_after_a_click_it_says_that_the_click_stands(self):
        self.while_rewording = self.stop_and_hang
        real = agent_loop.start_turn

        def clicked(*given):
            turn = real(*given)
            turn.clicks = agent_loop.CLICK_WENT_THROUGH
            return turn
        with unittest.mock.patch.object(agent_loop, "start_turn", side_effect=clicked):
            chunks = self.stopped_turn()
        self.assertEqual(text_of(chunks), agent_loop.CLICKED_THEN_STOPPED_ANSWER)

    def test_a_stop_after_the_rewording_comes_too_late(self):
        real, answers = brain.archive_turn, []

        def late(*given):
            answers.append(json.loads(self.request("POST", f"/v1/chat/turns/{TURN['turn_id']}/stop", body={"chat_id": TURN["chat_id"]})[1]))
            return real(*given)
        with unittest.mock.patch.object(brain, "archive_turn", side_effect=late):
            chunks = self.busy(ASK, **TURN)
        self.assertEqual([answer["stopped"] for answer in answers], [False])
        self.assertEqual(text_of(chunks), LIKE_ROBIN)


if __name__ == "__main__":
    unittest.main()
