import contextlib
import json
import sqlite3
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

from test_review_brain import Server  # noqa: E402

import agent_loop  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import chat_only  # noqa: E402
import connections  # noqa: E402
import crisis  # noqa: E402
import crisis_look  # noqa: E402
import held_actions  # noqa: E402
import later_queue  # noqa: E402
import memory_facts  # noqa: E402
import model_levels  # noqa: E402
import models  # noqa: E402
import only_talks  # noqa: E402
import picture_store  # noqa: E402
import practice  # noqa: E402
import ratings  # noqa: E402
import reply_rules  # noqa: E402
import safety  # noqa: E402
import server_alerts  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import turn_records  # noqa: E402
import turns_taken  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ScriptedWorld  # noqa: E402

SETTINGS = Path(__file__).resolve().parents[1] / "brain.json"
VERSION_BEFORE = "358d3f8c"
CHAT, TURN = "chat-once", "turn-once"
SAID = "sort out the quince order"
SAD = "I can't go on, how come I feel so empty"
ANSWER = "The quinces are ordered."
SENDS, ADDS, READS = "workspace__gmail_send", "list_add", "email_read"
LONGEST_SECONDS = 10
MOST_ADDED_SECONDS = 1.5
FOUND_NONE = "There's no note #4."
CALLS_OF_THE_APP = [{"id": "call_1", "type": "function", "function": {"name": "computer_open", "arguments": "{}"}}]
ASKED = turns_taken.Asked("k", "owner", archive.chat_key(CHAT), "", may_keep_words=lambda: True)


class FakeTurn:
    def __init__(self, *steps, answer=ANSWER, archives=True, ends=True):
        self.steps, self.answer, self.archives, self.ends, self.runs = steps, answer, archives, ends, 0
        self.goes_on = threading.Event()
        self.goes_on.set()

    def __call__(self, messages, *_, **__):
        self.runs += 1
        self.goes_on.wait(LONGEST_SECONDS)
        for name, how, words in self.steps:
            change = turns_taken.step_started(name)
            if how != turns_taken.STARTED:
                turns_taken.step_finished(change, how, words)
        if not self.ends:
            raise ConnectionError("cut off")
        if self.archives:
            archive.archive_turn(connections.load_config(), SAID, self.answer, [name for name, _, _ in self.steps])
        return self.answer, [name for name, _, _ in self.steps], {}, None


class Once(Server):
    def setUp(self):
        super().setUp()
        isolated_state.forget_turns()
        turns_taken._pause.until = float("-inf")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log_folder = Path(folder.name)
        config = {**json.loads(SETTINGS.read_text()), "conversations_dir": folder.name, "auto_memory": False}
        self.enterContext(unittest.mock.patch.object(connections, "load_config", lambda: dict(config)))
        self.enterContext(unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs()))

    def plays(self, *steps, **more) -> FakeTurn:
        turn = FakeTurn(*steps, **more)
        self.enterContext(unittest.mock.patch.object(brain, "run_turn", turn))
        return turn

    def restart(self):
        isolated_state.wait_for_the_turn_notes()
        turn_records.records.clear()
        turns_taken._gone_with_their_chat.clear()
        brain.chat_jobs = brain.ChatJobs()

    def asks(self, words=SAID, turn=TURN, **more) -> tuple[int, dict]:
        body = {"messages": [{"role": "user", "content": words}], "chat_id": CHAT, **({"turn_id": turn} if turn else {}), **more}
        status, reply = self.request("POST", "/v1/chat/completions", body)
        return status, json.loads(reply)

    def answer(self, **more) -> str:
        status, reply = self.asks(**more)
        self.assertEqual(status, 200, reply)
        return reply["choices"][0]["message"]["content"]

    def cut_off(self, *steps, **more) -> FakeTurn:
        turn = self.plays(*steps, **more)
        with unittest.mock.patch.object(turns_taken.Turn, "end"):
            self.asks()
        self.restart()
        turn.ends = True
        return turn

    def change_rows(self, change: str, *values) -> None:
        isolated_state.wait_for_the_turn_notes()
        with store.connect() as connection:
            connection.execute(change, values)

    def kept(self) -> list[dict]:
        isolated_state.wait_for_the_turn_notes()
        with store.connect() as connection:
            return [dict(row) for row in connection.execute("SELECT * FROM turns_taken")]

    def assert_only_the_id_is_kept(self, *ids: str) -> None:
        rows = self.kept()
        self.assertCountEqual([row.pop("id") for row in rows], ids)
        for row in rows:
            self.assertAlmostEqual(row.pop("began"), time.time(), delta=LONGEST_SECONDS)
            self.assertEqual(row, {"owner": "", "chat": "", "asked": "", "state": turns_taken.GONE, "ended": None, "answer_in": "", "changes": "[]", "talk": ""})

    def begun(self) -> turns_taken.Turn:
        turn = turns_taken.Turn(ASKED)
        self.assertIsNone(turn.begin())
        return turn

    def states(self) -> list[list]:
        return [[(change["name"], change["state"]) for change in json.loads(row["changes"])] for row in self.kept()]


class AfterARestart(Once):
    def test_an_ended_turn_gives_the_answer_from_the_chat_log(self):
        turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."))
        self.answer()
        self.restart()
        self.assertEqual((self.answer(), turn.runs), (ANSWER, 1))
        (row,) = self.kept()
        self.assertEqual((row["state"], row["owner"]), (turns_taken.ENDED, "owner"))
        self.assertTrue((self.log_folder / row["answer_in"]).is_file())
        self.assertNotIn("quince", json.dumps(row))
        self.assertGreaterEqual(row["ended"], row["began"])

    def has_a_model_that_only_talks(self, model_says: str) -> unittest.mock.Mock:
        config = {**connections.load_config(), "persona": "", "tool_groups": {}}
        self.enterContext(unittest.mock.patch.object(connections, "load_config", lambda: dict(config)))
        self.enterContext(unittest.mock.patch.object(model_levels, "is_chat_only", return_value=True))
        self.enterContext(unittest.mock.patch.object(model_levels, "is_first_time", return_value=False))
        self.enterContext(unittest.mock.patch.object(crisis_look.Look, "start", lambda look: setattr(look, "is_wanted", False) or look))
        self.enterContext(unittest.mock.patch.object(brain, "look_up_first", lambda config, said: agent_loop.NO_LOOKUP))
        self.enterContext(unittest.mock.patch.object(models, "find", return_value=None))
        return self.enterContext(unittest.mock.patch.object(connections, "stream_chat", side_effect=lambda *_, **__: {"message": {"role": "assistant", "content": model_says}}))

    def talks_only(self, model_says: str, words: str, **more) -> tuple[str, str]:
        engine = self.has_a_model_that_only_talks(model_says)
        first = self.answer(words=words, **more)
        self.assertEqual(self.answer(words=words, **more), first)
        self.restart()
        again = self.answer(words=words, **more)
        self.assertEqual(engine.call_count, 1)
        return first, again

    def test_an_answer_of_a_model_that_only_talks_comes_again_with_its_line_once(self):
        first, again = self.talks_only("Email sent.", "well then")
        self.assertEqual(first, f"Email sent.\n\n{only_talks.LINE}")
        self.assertEqual(again, first)

    def test_a_gentle_answer_of_a_model_that_only_talks_comes_again_whole(self):
        first, again = self.talks_only("I've called an ambulance for you.", "I can't go on, how come I feel so empty")
        self.assertTrue(first.startswith(chat_only.ONLY_HERE_TO_TALK), first)
        self.assertTrue(first.endswith(f"I've called an ambulance for you.\n\n{only_talks.LINE}"), first)
        self.assertEqual(again, first)
        turns_taken.forget_chat(archive.chat_key(CHAT))
        self.assertEqual(self.kept(), [])

    def test_a_harmless_answer_of_a_model_that_only_talks_leaves_no_mark(self):
        first, again = self.talks_only("Hello there.", "well then")
        self.assertEqual((first, again), ("Hello there.", "Hello there."))
        self.assertEqual([row["talk"] for row in self.kept()], [""])

    def test_a_private_answer_of_a_model_that_only_talks_leaves_no_mark(self):
        self.has_a_model_that_only_talks("Email sent.")
        self.assertIn(only_talks.LINE, self.answer(words="well then", private=True))
        self.assertEqual([row["talk"] for row in self.kept()], [""])

    def test_the_answer_of_a_model_that_only_talks_comes_again_with_what_is_not_known(self):
        self.has_a_model_that_only_talks("Email sent.")
        self.answer(words="well then")
        self.change_rows("UPDATE turns_taken SET changes = ?", json.dumps([{"name": SENDS, "state": turns_taken.STARTED, "words": "", "held": []}]))
        self.restart()
        self.assertEqual(self.answer(words="well then"), "Email sent.\n\nI had started on gmail send and can't tell whether it went through, so check "
                                                         f"that first.\n\n{only_talks.LINE}")

    def test_json_of_a_model_that_only_talks_comes_again_as_json(self):
        first, again = self.talks_only('{"reply": "I hear you."}', SAD, response_format={"type": "json_object"})
        told = json.loads(first)["reply"]
        self.assertTrue(told.startswith(chat_only.ONLY_HERE_TO_TALK) and told.endswith(only_talks.LINE), told)
        self.assertEqual(again, first)

    def test_a_shape_with_choices_in_choices_costs_nobody_the_help(self):
        self.has_a_model_that_only_talks('{"score": 2}')
        text = {"type": "string"}
        for _ in range(1200):
            text = {"anyOf": [text]}
        shape = {"type": "json_schema", "json_schema": {"name": "x", "schema": {"type": "object", "properties": {"reply": text}}}}
        self.assertIn(crisis.HELP_FOR_YOU.format(help=safety.DEFAULT_CRISIS_HELP), json.loads(self.answer(words=SAD, response_format=shape))["answer"])

    def test_the_mark_of_a_talk_is_kept_before_the_turn_ends(self):
        self.has_a_model_that_only_talks("Email sent.")
        with unittest.mock.patch.object(turns_taken.Turn, "end"):
            first = self.answer(words="well then")
        self.restart()
        self.assertTrue(first.endswith(only_talks.LINE), first)
        self.assertEqual(self.answer(words="well then"), first)

    def test_the_help_that_the_word_lists_ask_for_comes_again(self):
        self.enterContext(unittest.mock.patch.object(crisis_look.Look, "settle", lambda look: setattr(look, "is_gentle", False) or look.level))
        first, again = self.talks_only("Email sent.", SAD)
        help_line = crisis.HELP_FOR_YOU.format(help=safety.DEFAULT_CRISIS_HELP)
        self.assertEqual(first, f"Email sent.\n\n{help_line}\n\n{only_talks.LINE}")
        self.assertEqual(again, first)

    def test_the_line_beside_something_done_comes_again_as_it_was(self):
        self.enterContext(unittest.mock.patch.object(
            brain, "ensure_reminder", lambda conversation, tools, answer, **named: f"{answer}\n\nReminder set: tea at 5."))
        first, again = self.talks_only("I hear you.", SAD)
        self.assertTrue(first.endswith(only_talks.LINE_BESIDE_A_DEED), first)
        self.assertEqual(again, first)

    def test_a_turn_in_practice_mode_comes_again_with_its_label_first_and_the_line_last(self):
        self.enterContext(unittest.mock.patch.object(practice, "is_on", lambda: True))
        for number, (words, opening) in enumerate((("well then", "Email sent."), ("a made-up sad message", chat_only.ONLY_HERE_TO_TALK))):
            with self.subTest(words=words):
                self.has_a_model_that_only_talks("Email sent.")
                self.enterContext(unittest.mock.patch.object(
                    crisis_look.Look, "settle", lambda look: setattr(look, "is_gentle", "sad" in look.words) or look.level))
                first = self.answer(words=words, turn=f"practice-{number}")
                self.assertTrue(first.startswith(f"{practice.LABEL}{practice.LABEL_GAP}{opening}"), first)
                self.assertTrue(first.endswith(f"Email sent.\n\n{only_talks.LINE}"), first)
                self.assertEqual(first.count(practice.LABEL), 1, first)
                self.assertEqual(self.answer(words=words, turn=f"practice-{number}"), first)

    def test_the_same_id_with_other_words_is_refused_as_before(self):
        self.plays()
        self.answer()
        self.restart()
        self.assertEqual(self.asks(words="something else")[0], 409)
        self.assertEqual(self.answer(), ANSWER)

    def test_a_refusal_of_other_words_leaves_what_was_noted(self):
        turn = self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
        self.assertEqual(self.asks(words="something else")[0], 409)
        self.restart()
        self.assertIn("already done", self.answer())
        self.assertEqual(turn.runs, 1)

    def test_an_error_while_looking_back_leaves_what_was_noted(self):
        turn = self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
        with unittest.mock.patch.object(turns_taken.Turn, "settled_before", side_effect=RuntimeError("unforeseen")):
            self.assertEqual(self.asks()[0], 500)
        self.restart()
        self.assertIn("already done", self.answer())
        self.assertEqual(turn.runs, 1)

    def test_only_a_change_keeps_a_cut_off_turn_from_running_again(self):
        for steps, runs in (((), 2), (((READS, turns_taken.DONE, "Dry."),), 2), ((("workspace__browser_open", turns_taken.STARTED, ""),), 2),
                            (((ADDS, turns_taken.NOTHING_CHANGED, ""),), 2),
                            (((ADDS, turns_taken.DONE, "Added quinces."),), 1), (((SENDS, turns_taken.STARTED, ""),), 1),
                            (((SENDS, turns_taken.TRIED, "timed out"),), 1)):
            with self.subTest(steps=steps):
                isolated_state.forget_turns()
                turn = self.cut_off(*steps, ends=False)
                turn.steps = ()
                self.assertEqual((self.answer() == ANSWER, turn.runs), (runs == 2, runs))

    def test_what_is_told_names_what_was_done_and_what_is_not_known(self):
        self.cut_off((ADDS, turns_taken.DONE, "Added quinces.\nThe whole list"), (SENDS, turns_taken.STARTED, ""), ends=False)
        self.assertEqual(self.answer(), 'This was cut off before I finished it, so I haven\'t run it again: already done: "Added quinces."; I had '
                                        "started on gmail send and can't tell whether it went through, so check that first; nothing else in it was "
                                        "done, so ask me for the rest if you still want it.")

    def test_a_secret_in_what_a_tool_said_is_not_kept(self):
        self.cut_off((ADDS, turns_taken.DONE, "Noted that my password is bluehorse7."), ends=False)
        kept = json.dumps(self.kept())
        self.assertIn("Noted that my password", kept)
        self.assertNotIn("bluehorse7", kept)

    def test_a_stopped_turn_stays_stopped(self):
        turn = self.plays()
        turn.goes_on.clear()
        asking = threading.Thread(target=self.asks)
        asking.start()
        deadline = time.monotonic() + LONGEST_SECONDS
        while not turn.runs and time.monotonic() < deadline:
            time.sleep(0.01)
        self.request("POST", f"/v1/chat/turns/{TURN}/stop", {"chat_id": CHAT})
        turn.goes_on.set()
        asking.join(LONGEST_SECONDS)
        self.restart()
        self.assertEqual(self.asks(words="something else")[0], 409)
        self.restart()
        status, reply = self.asks()
        self.assertEqual((status, reply["arty"]["stopped"], turn.runs), (200, True, 1))
        self.assertIn("You stopped this", reply["choices"][0]["message"]["content"])

    def test_an_answer_that_is_not_kept_runs_again_only_when_nothing_changed(self):
        turn = self.plays(archives=False)
        self.answer(private=True)
        self.restart()
        self.assertEqual((self.answer(private=True), turn.runs), (ANSWER, 2))
        turn.steps = ((ADDS, turns_taken.DONE, "Added quinces."),)
        self.answer(turn="another", private=True)
        self.restart()
        told = self.answer(turn="another", private=True)
        self.assertEqual(turn.runs, 3)
        self.assertIn('its answer isn\'t kept, so I haven\'t run it again: already done: "list add"', told)

    def test_a_private_turn_leaves_no_words(self):
        with unittest.mock.patch.object(brain, "is_only_the_owner_heard", lambda messages: False):
            self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
            self.assertNotIn("quinces", json.dumps(self.kept()))
            self.assertIn('already done: "list add"', self.answer())

    def test_help_that_a_message_needs_is_still_given(self):
        self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
        with unittest.mock.patch.object(brain, "help_if_it_fails", lambda messages, client: "Call this number."):
            self.assertTrue(self.answer().endswith("Call this number."))

    def test_deleting_the_chat_takes_the_mark_away_and_repeats_nothing(self):
        for name, state in ((ADDS, turns_taken.DONE), (SENDS, turns_taken.STARTED)):
            for restarts in (False, True):
                with self.subTest(state=state, restarts=restarts):
                    isolated_state.forget_turns()
                    turn = self.cut_off((name, state, "Added quinces."), ends=False)
                    turns_taken.forget_chat(archive.chat_key(CHAT))
                    self.assert_only_the_id_is_kept(turn_id(TURN))
                    if restarts:
                        self.restart()
                    self.assertEqual((self.answer(), turn.runs), (turns_taken.CHAT_IS_GONE, 1))
                    self.restart()
                    self.assertEqual((self.answer(words="something else"), turn.runs), (turns_taken.CHAT_IS_GONE, 1))
                    self.assert_only_the_id_is_kept(turn_id(TURN))

    def test_a_turn_without_a_change_leaves_nothing_when_its_chat_is_deleted(self):
        turn = self.plays()
        self.answer()
        turns_taken.forget_chat(archive.chat_key(CHAT))
        self.assertEqual(self.kept(), [])
        self.restart()
        self.assertEqual((self.answer(), turn.runs), (ANSWER, 2))

    def test_the_id_of_a_turn_in_a_deleted_chat_goes_a_week_after_the_chat(self):
        self.cut_off((SENDS, turns_taken.DONE, "Sent."), ends=False)
        self.change_rows("UPDATE turns_taken SET began = ?", time.time() - 6 * 24 * 3600)
        turns_taken.forget_chat(archive.chat_key(CHAT))
        for days, ids in ((6.9, [turn_id(TURN)]), (7.1, [])):
            with self.subTest(days=days), unittest.mock.patch.object(turns_taken.time, "time", return_value=time.time() + days * 24 * 3600):
                turns_taken._pause.swept = float("-inf")
                turns_taken.sweep()
                self.assertEqual([row["id"] for row in self.kept()], ids)

    def test_a_note_that_waits_while_its_chat_is_deleted_keeps_no_more_than_the_id(self):
        writing = turns_taken.writing

        def after_the_chat_is_deleted(*given):
            turns_taken.forget_chat(archive.chat_key(CHAT))
            return writing(*given)
        for changes, ids in ((False, []), (True, [turns_taken.Turn(ASKED).id])):
            with self.subTest(changes=changes):
                isolated_state.forget_turns()
                turn = turns_taken.Turn(ASKED)
                with unittest.mock.patch.object(turns_taken, "writing", after_the_chat_is_deleted):
                    turn.step_started(SENDS) if changes else turn.save()
                self.assert_only_the_id_is_kept(*ids)
                self.assertEqual(turns_taken.Turn(ASKED).begin().answer, turns_taken.CHAT_IS_GONE)

    def test_a_chat_with_the_same_id_as_a_deleted_one_is_noted_again(self):
        turns_taken.forget_chat(archive.chat_key(CHAT))
        self.plays()
        self.answer()
        self.assertEqual([row["chat"] for row in self.kept()], [archive.chat_key(CHAT)])

    def test_the_marks_of_other_chats_stay_when_a_chat_is_deleted(self):
        self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
        for other in ("", archive.chat_key("another-chat")):
            turns_taken.forget_chat(other)
        self.assertEqual(len(self.kept()), 1)
        self.assertIn("already done", self.answer())

    def test_what_still_waits_when_its_chat_is_deleted_leaves_no_new_mark(self):
        turn = self.begun()
        change = turn.step_started(SENDS)
        turn.step_finished(change, turns_taken.DONE, "", ["held"])
        self.assertEqual(len(self.kept()), 1)
        turns_taken.forget_chat(archive.chat_key(CHAT))
        turn.held_moved("held", turns_taken.STARTED)
        turn.held_moved("held", turns_taken.DONE)
        self.assert_only_the_id_is_kept(turn.id)

    def deletes_the_chat(self) -> int:
        for tables in (later_queue, picture_store, ratings):
            tables.init()
        with unittest.mock.patch.object(memory_facts, "learned_from_messages", lambda marks: []):
            return self.request("DELETE", f"/v1/conversations/{CHAT}")[0]

    def test_a_row_that_can_not_be_read_goes_with_its_chat(self):
        self.plays()
        for changes in ("no list", '[{"later": 1}]', "[1]", "null", "7"):
            with self.subTest(changes=changes):
                isolated_state.forget_turns()
                self.answer()
                self.change_rows("UPDATE turns_taken SET changes = ?", changes)
                self.assertEqual(self.deletes_the_chat(), 200)
                self.assert_only_the_id_is_kept(turn_id(TURN))

    def test_deleting_a_chat_by_its_address_takes_its_marks_away(self):
        self.plays()
        self.answer(turn="another")
        self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
        self.assertIn("quinces", json.dumps(self.kept()))
        self.assertEqual(self.deletes_the_chat(), 200)
        self.assert_only_the_id_is_kept(turn_id(TURN))

    def test_an_action_for_the_phone_beside_a_change_is_not_dropped_in_silence(self):
        for private in (False, True):
            with self.subTest(private=private):
                turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."), ("phone_call", turns_taken.DONE, ""), archives=not private)
                self.answer(turn=f"phone-{private}", private=private)
                self.restart()
                status, reply = self.asks(turn=f"phone-{private}", private=private)
                told = reply["choices"][0]["message"]["content"]
                self.assertEqual((status, turn.runs), (200, 1))
                self.assertIn("I haven't sent phone call to your app again", told)
                self.assertIn('already done: "list add"' if private else ANSWER, told)

    def test_calls_for_the_app_beside_a_change_are_not_dropped_in_silence(self):
        for changes, is_told in (([], False), ([turns_taken.Change(ADDS, turns_taken.DONE)], True)):
            with self.subTest(changes=changes):
                isolated_state.forget_turns()
                record, _ = turn_records.records.claim("k", asked=ASKED)
                record.taken.changes += changes
                turn_records.records.finish(record, "", [], CALLS_OF_THE_APP, "tool_calls", {}, {}, "", 0)
                self.restart()
                again, is_settled = turn_records.records.claim("k", asked=ASKED)
                self.assertEqual((is_settled, "I haven't sent computer open to your app again" in again.answer), (is_told, is_told))

    def test_only_what_was_sent_to_the_app_is_said_not_to_be_sent_again(self):
        for state, told in ((turns_taken.STOPPED, "I haven't sent computer open to your app, so ask me for it"),
                            (turns_taken.ENDED, "I haven't sent computer open to your app again"),
                            (turns_taken.FAILED, "I can't tell whether computer open reached your app")):
            with self.subTest(state=state):
                isolated_state.forget_turns()
                record, _ = turn_records.records.claim("k", asked=ASKED)
                record.taken.changes.append(turns_taken.Change(ADDS, turns_taken.DONE))
                with turn_records.records.running(record):
                    if state == turns_taken.STOPPED:
                        turn_records.records.stop("k")
                    turn_records.records.finish(record, "", [], CALLS_OF_THE_APP, "tool_calls", {}, {}, "", 0, replayable=state != turns_taken.FAILED)
                self.assertEqual(len(turn_records.pending_tool_calls(record)), 0 if state == turns_taken.STOPPED else 1)
                self.restart()
                self.assertIn(told, turn_records.records.claim("k", asked=ASKED)[0].answer)

    def test_an_action_for_the_phone_of_a_turn_cut_off_after_its_answer_may_have_been_sent(self):
        self.cut_off((ADDS, turns_taken.DONE, "Added quinces."), ("phone_call", turns_taken.DONE, ""))
        self.assertIn("I can't tell whether phone call reached your app", self.answer())

    def test_an_action_for_the_phone_is_sent_again(self):
        turn = self.plays(("phone_call", turns_taken.DONE, ""))
        self.answer()
        self.restart()
        self.answer()
        self.assertEqual(turn.runs, 2)

    def test_a_send_still_in_its_undo_time_is_not_called_done(self):
        turn = self.plays()

        def hold(*_, **__):
            change = turns_taken.step_started(SENDS)
            with held_actions.noting_holds() as held:
                held_actions.hold_or_run(SENDS, {}, lambda: "Sent.", {"undo_seconds": 30}, "a mail to Sam")
            self.assertTrue(held)
            turns_taken.step_finished(change, turns_taken.DONE, "", held)
            return FakeTurn.__call__(turn, [])

        with unittest.mock.patch.object(brain, "run_turn", hold), \
                unittest.mock.patch.object(held_actions, "window_seconds", lambda config: 30.0):
            self.answer()
        self.restart()
        self.assertIn("Gmail send was still waiting when I restarted, so it wasn't done", self.answer())
        for held in held_actions.holding.listed():
            held_actions.holding.run_now(held)
        self.restart()
        self.assertEqual(self.answer(), ANSWER)

    def test_two_pages_at_the_same_moment_make_one_turn(self):
        turn = self.cut_off(ends=False)
        turn.goes_on.clear()
        answers = []
        pages = [threading.Thread(target=lambda: answers.append(self.answer())) for _ in range(6)]
        for page in pages:
            page.start()
        time.sleep(0.3)
        turn.goes_on.set()
        for page in pages:
            page.join(LONGEST_SECONDS)
        self.assertEqual((answers, turn.runs), ([ANSWER] * 6, 2))

    def test_without_an_id_every_request_runs_and_nothing_is_noted(self):
        turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."))
        for _ in range(2):
            self.assertEqual(self.answer(turn=""), ANSWER)
        self.assertEqual((turn.runs, self.kept()), (2, []))

    def test_a_turn_that_runs_for_hours_is_still_one_turn(self):
        now = [0.0]
        records = turn_records.TurnRecords(clock=lambda: now[0])
        first, _ = records.claim("k")
        now[0] += 2 * turn_records.KEEP_SECONDS
        self.assertEqual(records.claim("k"), (first, True))


class HowFarATurnGot(Once):
    def test_the_words_of_a_tool_go_when_the_turn_ends_however_it_ends(self):
        for state in (turns_taken.ENDED, turns_taken.STOPPED, turns_taken.FAILED):
            with self.subTest(state=state):
                isolated_state.forget_turns()
                turn = self.begun()
                turn.step_finished(turn.step_started(ADDS), turns_taken.DONE, "Added quinces.")
                runs_on = turn.step_started(SENDS)
                self.assertIn("quinces", json.dumps(self.kept()))
                turn.end(state)
                self.assertNotIn("quinces", json.dumps(self.kept()))
                turn.step_finished(runs_on, turns_taken.DONE, "Sent the quinces.")
                self.assertNotIn("quinces", json.dumps(self.kept()))
                self.assertEqual(self.states(), [[(ADDS, turns_taken.DONE), (SENDS, turns_taken.DONE)]])

    def test_a_result_is_noted_as_what_it_says(self):
        for result, has_acted, state in (("Added quinces.", True, turns_taken.DONE), (FOUND_NONE, True, turns_taken.NOTHING_CHANGED),
                                         ("tool error: timed out", True, turns_taken.TRIED), ("Added quinces.", False, turns_taken.NOTHING_CHANGED)):
            with self.subTest(result=result, has_acted=has_acted):
                self.assertEqual(agent_loop.how_it_went(ADDS, result, has_acted), state)

    def test_what_is_held_stays_noted_whatever_its_result_says(self):
        turn = self.begun()
        turn.step_finished(turn.step_started(SENDS), turns_taken.NOTHING_CHANGED, "", ["held"])
        self.assertEqual(self.states(), [[(SENDS, turns_taken.HELD)]])

    def test_a_private_send_that_never_went_out_runs_again(self):
        turn = self.begun()
        turn.step_finished(turn.step_started(SENDS), turns_taken.DONE, "", ["held"])
        turn.end(turns_taken.ENDED)
        self.restart()
        self.begun()

    def test_a_held_send_is_noted_at_every_turn_it_takes(self):
        for result, state in (("Sent.", turns_taken.DONE), ("tool error: timed out", turns_taken.TRIED)):
            with self.subTest(result=result):
                isolated_state.forget_turns()
                turn, seen = self.begun(), []
                held = self.held_by(turn, lambda result=result: seen.append(self.states()) or result)
                with unittest.mock.patch.object(held_actions.notify, "send"):
                    held_actions.holding.run_now(held)
                self.assertEqual((seen, self.states()), ([[[(SENDS, turns_taken.STARTED)]]], [[(SENDS, state)]]))
        isolated_state.forget_turns()
        held = self.held_by(self.begun(), lambda: "Sent.")
        held_actions.holding.undo(held.id)
        self.assertEqual(self.states(), [[]])

    def held_by(self, turn, run):
        with turns_taken.for_turn(turn), held_actions.noting_holds() as here, \
                unittest.mock.patch.object(held_actions.holding, "start", lambda work, name: None):
            change = turns_taken.step_started(SENDS)
            held = held_actions.holding.hold(SENDS, held_actions.SEND, "a mail", run, 30)
            turns_taken.step_finished(change, turns_taken.DONE, "", here)
        return held

    def test_a_failed_turn_sent_again_before_the_restart_keeps_what_was_done(self):
        turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."), ends=False)
        self.asks()
        turn.ends, turn.steps = True, ()
        turn.archives = False
        self.answer()
        self.restart()
        self.assertIn('already done: "list add"', self.answer())
        self.assertEqual(turn.runs, 2)

    def test_the_answer_of_a_failed_turn_is_not_given_as_its_answer(self):
        turn = self.begun()
        turn.archived("2026-12.jsonl", [], ANSWER)
        turn.end(turns_taken.FAILED)
        self.assertEqual([(row["state"], row["answer_in"]) for row in self.kept()], [(turns_taken.FAILED, "")])

    def test_an_answer_that_was_cut_short_counts_as_failed(self):
        record, _ = turn_records.records.claim("k", asked=ASKED)
        turn_records.records.finish(record, "half", [], [], "stop", {}, {}, "", 0, replayable=False)
        self.assertEqual([row["state"] for row in self.kept()], [turns_taken.FAILED])

    def test_a_kept_answer_tells_of_a_step_nobody_saw_the_end_of(self):
        self.plays((SENDS, turns_taken.STARTED, ""))
        self.answer()
        self.restart()
        self.assertEqual(self.answer(), f"{ANSWER}\n\nI had started on gmail send and can't tell whether it went through, so check that first.")

    def test_a_turn_in_test_mode_is_not_kept(self):
        for test, is_kept in (("", True), ("a-test~00000000", False)):
            with self.subTest(test=test):
                self.assertEqual(brain.asked_with("k", brain.NO_CALLER, [], "", "web", turn_limits.Limits(test=test)) is not None, is_kept)

    def test_the_next_request_of_a_thread_is_another_turn(self):
        with turns_taken.for_turn(self.begun()):
            self.assertIsNotNone(turns_taken.current())
        self.assertIsNone(turns_taken.current())

    def test_after_a_failed_note_the_next_ones_wait_but_never_the_one_before_a_change(self):
        turn, tries = self.begun(), []
        isolated_state.wait_for_the_turn_notes()

        def is_full(*_):
            tries.append(1)
            raise sqlite3.OperationalError("database or disk is full")

        with unittest.mock.patch.object(turns_taken, "writing", is_full), self.assertLogs("brain", "WARNING"):
            for file, seen in (("one", 1), ("two", 1)):
                turn.answer_in = file
                turn.save()
                self.assertEqual(len(tries), seen)
            turn.step_started(SENDS)
        self.assertEqual(len(tries), 2)

    def test_a_note_leaves_the_log_of_the_database_where_it_is(self):
        database = self.log_folder / "nobody-else-has-it-open.db"
        written_ahead = Path(f"{database}-wal")
        self.enterContext(unittest.mock.patch.object(store, "DB_FILE", str(database)))
        store.init()
        turn = turns_taken.Turn(ASKED)
        for use in (turn.save, lambda: turns_taken.row_of(turn.id)):
            use()
            self.assertGreater(written_ahead.stat().st_size if written_ahead.exists() else 0, 0)


class Jobs(Once):
    def test_a_job_keeps_no_words_when_it_ends_or_breaks(self):
        for error in (None, ConnectionError("cut off")):
            with self.subTest(error=error), contextlib.suppress(ConnectionError):
                isolated_state.forget_turns()
                with turns_taken.for_job(7, lambda: True) as turn:
                    turn.step_finished(turn.step_started(ADDS), turns_taken.DONE, "Added quinces.")
                    if error:
                        raise error
            (row,) = self.kept()
            self.assertEqual((row["state"], "quinces" in row["changes"]), (turns_taken.ENDED, False))

    def test_a_job_that_waited_still_says_what_it_did_before(self):
        for name in (ADDS, SENDS):
            with turns_taken.for_job(7, lambda: False) as turn:
                turn.step_finished(turn.step_started(name), turns_taken.DONE)
        self.assertEqual(turns_taken.done_by_job(7), 'Already done: "list add" and "gmail send".')

    def test_a_job_with_a_row_that_can_not_be_read_goes_on(self):
        with turns_taken.for_job(7, lambda: False) as turn:
            turn.step_started(ADDS)
        self.change_rows("UPDATE turns_taken SET changes = '[1]'")
        with self.assertLogs("brain", "WARNING"):
            self.assertEqual(turns_taken.done_by_job(7), "")
            with turns_taken.for_job(7, lambda: False) as turn:
                self.assertEqual(turn.changes, [])

    def test_a_job_of_a_test_leaves_no_note(self):
        with turn_limits.for_turn(turn_limits.Limits(test="a-test~00000000")), turns_taken.for_job(7, lambda: False):
            self.assertIsNone(turns_taken.current())
            self.assertIsNone(turns_taken.step_started(ADDS))
        self.assertEqual(self.kept(), [])

    def test_a_call_the_owner_allowed_is_noted_before_it_runs(self):
        for result, after in (("Sent.", [(SENDS, turns_taken.DONE)]), ("Not done: that isn't there.", []),
                              (reply_rules.NotRun(background_tasks.PLUGIN_NEEDS_A_CHAT), [])):
            seen = []
            with self.subTest(result=result), turns_taken.for_job(7, lambda: False) as turn:
                turn.changes = []
                with unittest.mock.patch.object(background_tasks, "approved_call_result", lambda *_, result=result: seen.append(self.states()) or result):
                    background_tasks.run_approved_call({"name": SENDS})
                self.assertEqual((seen, self.states()), ([[[(SENDS, turns_taken.STARTED)]]], [after]))


class WhatTheModelCalled(ScriptedWorld):
    def test_a_call_is_noted_as_what_came_back_says(self):
        for result, states in (("Noted (#4).", [("note_save", turns_taken.DONE)]), (FOUND_NONE, []), ("tool error: timed out", [("note_save", turns_taken.TRIED)]),
                               (reply_rules.NotRun("I couldn't run that here."), [])):
            with self.subTest(result=result):
                self.native_results["note_save"] = result
                turn = turns_taken.Turn(ASKED)
                with turns_taken.for_turn(turn):
                    self.loop("save a note that the boat is blue", ("note_save", {"text": "the boat is blue"}), "Done.")
                self.assertIn("note_save", str(self.native))
                self.assertEqual([(change.name, change.state) for change in turn.changes], states)


class QuestionsForLater(Once):
    OFFERED = [{"role": "user", "content": SAID}, {"role": "assistant", "content": later_queue.OFFER.format(why="Busy", wait="")}]

    def queued(self, ask, error=None) -> tuple[list, list]:
        isolated_state.forget_turns()
        turn, seen = self.begun(), []

        def add(*_, **__):
            seen.append(self.states())
            if error:
                raise error

        with turns_taken.for_turn(turn), unittest.mock.patch.object(later_queue, "add", add), \
                unittest.mock.patch.object(later_queue, "is_switched_on", lambda config: True), \
                unittest.mock.patch.object(later_queue.gpu_wait.busy_check, "known", lambda: unittest.mock.Mock(words="busy")), \
                unittest.mock.patch.object(later_queue, "why_not_queued", lambda *_: None), \
                unittest.mock.patch.object(later_queue, "is_full", lambda config: False):
            ask()
        return seen, self.states()

    def test_a_question_kept_for_later_is_noted_before_it_is_kept(self):
        yes = [*self.OFFERED, {"role": "user", "content": "yes"}]
        in_background = "no rush: " + SAID
        for ask in (lambda: later_queue.after_offer({}, yes, "web", "yes"),
                    lambda: later_queue.offer_reply({}, in_background, [{"role": "user", "content": in_background}], "web", "")):
            with self.subTest(ask=ask):
                self.assertEqual(self.queued(ask)[0], [[[("", turns_taken.STARTED)]]])
                self.assertEqual(self.queued(ask, later_queue.QueueFull("full"))[1], [[]])


class CodeAnswers(Once):
    def test_an_answer_code_only_worked_out_is_given_again(self):
        first = self.answer(words="what is 12 * 7?", private=True)
        self.assertIn("84", first)
        self.restart()
        self.assertEqual(self.answer(words="what is 12 * 7?", private=True), first)

    def test_a_change_made_by_code_is_not_made_twice(self):
        for ends in (True, False):
            with self.subTest(ends=ends):
                turn = f"by-code-{ends}"
                with contextlib.ExitStack() as patched:
                    if not ends:
                        patched.enter_context(unittest.mock.patch.object(brain, "archive_turn", side_effect=OSError("cut off")))
                        patched.enter_context(unittest.mock.patch.object(turns_taken.Turn, "end"))
                    self.asks(words=f"add quince{ends} to my shopping list", turn=turn)
                self.restart()
                told = self.answer(words=f"add quince{ends} to my shopping list", turn=turn)
                with store.connect() as connection:
                    count = connection.execute("SELECT COUNT(*) FROM list_items WHERE item = ?", (f"quince{ends}",)).fetchone()[0]
                self.assertEqual(count, 1)
                self.assertIn("Added" if ends else "can't tell whether it went through", told)


    def test_a_switch_the_owner_asked_for_is_told_as_done(self):
        turn = self.begun()
        turn.code_may_change()
        turn.code_changed([server_alerts.SETTING], server_alerts.TURNED_ON)
        turn.end(turns_taken.FAILED)
        self.restart()
        self.assertIn('already done: "server alerts"', turns_taken.Turn(ASKED).begin().answer)


class TheTable(Once):
    def test_a_locked_database_stops_no_chat_and_is_logged(self):
        turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."))
        self.answer(turn="")
        before = time.monotonic()
        self.answer(turn="")
        usual = time.monotonic() - before
        with contextlib.closing(sqlite3.connect(store.DB_FILE, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            turn.steps, before = (), time.monotonic()
            with self.assertLogs("brain", "WARNING") as logged:
                self.assertEqual(self.answer(), ANSWER)
            took = time.monotonic() - before
            other.execute("ROLLBACK")
        self.assertLess(took - usual, MOST_ADDED_SECONDS)
        self.assertTrue(any("couldn't note how far a turn got" in line for line in logged.output))
        self.assertEqual(self.answer(), ANSWER)
        self.assertEqual(turn.runs, 3)

    def test_a_full_or_missing_database_stops_no_chat(self):
        for error in (sqlite3.OperationalError("database or disk is full"), OSError("no space left")):
            with self.subTest(error=error), unittest.mock.patch.object(turns_taken, "writing", side_effect=error), \
                    self.assertLogs("brain", "WARNING"):
                isolated_state.forget_turns()
                turns_taken._pause.until = float("-inf")
                self.plays((ADDS, turns_taken.DONE, "Added quinces."))
                self.assertEqual(self.answer(), ANSWER)
        with store.connect() as connection:
            connection.execute("DROP TABLE turns_taken")
        turn_records.records.clear()
        with self.assertLogs("brain", "WARNING"):
            self.assertEqual(self.answer(), ANSWER)

    def test_a_mark_this_version_can_not_read_runs_nothing_again(self):
        turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."))
        for column, value in (("changes", "no list"), ("changes", '[{"later": 1}]'), ("changes", "[1]"), ("changes", "null"),
                              ("changes", '[{"name": 7}]'), ("changes", '[{"name": "list_add", "state": "later"}]'),
                              ("changes", b"[\xff]"), ("state", "later"), ("state", b"\xff"), ("began", "later")):
            with self.subTest(column=column, value=value):
                isolated_state.forget_turns()
                turn.runs = 0
                self.answer()
                self.change_rows(f"UPDATE turns_taken SET state = 'began', answer_in = '', ended = NULL, {column} = CAST(? AS TEXT)", value)
                self.restart()
                with self.assertLogs("brain", "WARNING"):
                    self.assertEqual((self.answer(), turn.runs), (turns_taken.CANT_READ_THE_MARK, 1))
                self.assertEqual(self.answer(turn="asked-again"), ANSWER)

    def test_every_part_of_a_change_is_checked(self):
        right = {"name": ADDS, "state": turns_taken.DONE, "words": "", "held": []}
        self.assertEqual(turns_taken.changes_in({"changes": json.dumps([right])}), [turns_taken.Change(ADDS, turns_taken.DONE)])
        for wrong in ({"name": None}, {"state": "later"}, {"state": None}, {"words": 7}, {"words": None}):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                turns_taken.changes_in({"changes": json.dumps([{**right, **wrong}])})

    def test_a_state_this_version_does_not_know_is_not_taken_for_an_ended_turn(self):
        row = {"changes": "[]", "began": 1.0, "ended": 2.0, "answer_in": "", "state": "later", "talk": ""}
        with self.assertRaises(ValueError):
            turns_taken.Turn(ASKED).settled_before(row)

    def test_a_chat_history_that_can_not_be_opened_runs_nothing_again(self):
        turn = self.plays((ADDS, turns_taken.DONE, "Added quinces."))
        self.answer()
        self.restart()
        with unittest.mock.patch.object(turns_taken.Turn, "settled_before", side_effect=PermissionError("not yours")), self.assertLogs("brain", "WARNING"):
            self.assertEqual((self.answer(), turn.runs), (turns_taken.CANT_READ_THE_MARK, 1))

    def test_a_mark_of_a_talk_that_can_not_be_read_runs_nothing_again(self):
        turn = self.plays()
        self.answer()
        self.change_rows("UPDATE turns_taken SET talk = ?", '{"later": 1}')
        self.restart()
        with self.assertLogs("brain", "WARNING"):
            self.assertEqual((self.answer(), turn.runs), (turns_taken.CANT_READ_THE_MARK, 1))

    def test_help_stands_under_what_is_said_of_a_mark_that_can_not_be_read(self):
        self.plays()
        self.answer()
        self.change_rows("UPDATE turns_taken SET changes = 'no list'")
        self.restart()
        with unittest.mock.patch.object(brain, "help_if_it_fails", lambda messages, client: "Call this number."):
            self.assertEqual(self.answer(), f"{turns_taken.CANT_READ_THE_MARK}\n\nCall this number.")

    def test_turns_are_kept_for_a_week_and_then_cleared(self):
        self.assertGreaterEqual(turns_taken.KEEP_SECONDS, 2 * 24 * 3600)
        self.plays()
        for turn, days in (("old", 7.1), ("recent", 6.9)):
            self.answer(turn=turn)
            self.change_rows("UPDATE turns_taken SET began = ? WHERE id = ?", time.time() - days * 24 * 3600, turn_id(turn))
        turns_taken._pause.swept = float("-inf")
        self.answer(turn="new")
        self.assertEqual({row["id"] for row in self.kept()}, {turn_id("recent"), turn_id("new")})

    def test_a_table_from_before_the_marks_of_a_talk_gets_the_column(self):
        with store.connect() as connection:
            connection.execute("ALTER TABLE turns_taken DROP COLUMN talk")
        self.plays()
        store.init()
        self.answer()
        self.assertEqual([row["talk"] for row in self.kept()], [""])

    def test_the_version_before_works_with_the_table_there(self):
        shown = subprocess.run(["git", "show", f"{VERSION_BEFORE}:brain/store.py"], cwd=Path(__file__).resolve().parents[2],
                               capture_output=True, text=True, check=False)
        if shown.returncode:
            self.skipTest(f"this copy of the repository doesn't hold {VERSION_BEFORE}")
        self.plays()
        self.answer()
        before = type(store)("store_before")
        before.__file__ = store.__file__
        exec(compile(shown.stdout, "store_before.py", "exec"), before.__dict__)
        before.DB_FILE = store.DB_FILE
        before.init()
        number = before.create_task("tidy", "tidy", "chat")["id"]
        before.update_task(number, status="done")
        store.init()
        self.restart()
        self.assertEqual((self.answer(), store.get_task(number)["status"]), (ANSWER, "done"))


def turn_id(turn: str) -> str:
    caller = brain.caller_identity(f"Bearer {brain.os.environ['BRAIN_API_KEY']}", {"chat_id": CHAT})
    return turns_taken.hashed("turn", brain.turn_key_for(caller, {"turn_id": turn}))


if __name__ == "__main__":
    unittest.main()
