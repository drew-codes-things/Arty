import os
import re
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-timetable-turns-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_auto_choice import run_offline  # noqa: E402
from test_later_queue import FixedBusy  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import gpu_wait  # noqa: E402
import later_queue  # noqa: E402
import store  # noqa: E402

TOOL = "timetable_pick"
REQUEST = ("compare these two timetables, pick a train that gets me there by nine, "
           "and draft a message with the arrival time")
NORTHERN = """Northern
Train,From,To,Departs,Arrives
1N01,Leeds,York,07:50,08:35
1N02,Leeds,Hull,08:05,08:58
1N03,Leeds,York,08:20,09:10"""
TRANSPENNINE = """TransPennine
| Train | From | To | Departs | Arrives |
|---|---|---|---|---|
| 1T01 | Leeds | York | 08:10 | 08:47 |
| 1T02 | Leeds | Hull | 08:15 | 09:20 |"""
TWO_TIMETABLES = f"{REQUEST}\n\n{NORTHERN}\n\n{TRANSPENNINE}"
QUESTION = "Which destination do you mean: York or Hull?"
LATE_NORTHERN = """Northern
Train,From,To,Departs,Arrives
1N05,Leeds,York,08:40,09:12
1N06,Leeds,Hull,08:30,09:25"""
LATE_TRANSPENNINE = """TransPennine
Train\tFrom\tTo\tDeparts\tArrives
1T05\tLeeds\tYork\t08:32\t09:05
1T06\tLeeds\tHull\t08:50\t09:40"""
NO_TRAIN_IN_TIME = f"{REQUEST}\n\n{LATE_NORTHERN}\n\n{LATE_TRANSPENNINE}"
OLDER_TABLE = """Northern timetable (from 1 Dec)
Train,From,To,Departs,Arrives
1N10,Leeds,York,08:05,08:47
1N11,Leeds,Hull,08:00,08:50"""
NEWER_TABLE = """Northern timetable (updated 16 Dec)
Train,From,To,Departs,Arrives
1N10,Leeds,York,08:12,08:54
1N11,Leeds,Hull,08:00,08:50"""
CHANGED_DEPARTURE = f"{REQUEST}\n\n{OLDER_TABLE}\n\n{NEWER_TABLE}"
CLOCK = re.compile(r"\b\d{2}:\d{2}\b")


def user(text):
    return {"role": "user", "content": text}


def assistant(text):
    return {"role": "assistant", "content": text}


def quoted_lines(reply):
    return [line[2:] for line in reply.splitlines() if line.startswith("> ")]


class TimetableTurnCase(unittest.TestCase):
    def setUp(self):
        offline_turns(self)
        store.init()
        later_queue.init()
        for target, name, value in ((gpu_wait, "busy_check", FixedBusy(None)), (gpu_wait, "reply_times", gpu_wait.ReplyTimes()),
                                    (agent_loop, "current_context", unittest.mock.Mock(return_value="CONTEXT"))):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def turn(self, conversation, model_reply="Sure.", config=None, **options):
        engine = TimedEngine(answer(model_reply), answer(model_reply))
        patches = [unittest.mock.patch.object(connections, "http_json", side_effect=engine),
                   unittest.mock.patch.object(connections, "stream_chat", side_effect=engine.streamed)]
        if config is not None:
            patches.append(unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)))
        for patch in patches:
            patch.start()
        try:
            reply, tools, _, _ = brain.run_turn([dict(message) for message in conversation], **options)
        finally:
            for patch in reversed(patches):
                patch.stop()
        return reply, tools, engine


class TwoDestinations(TimetableTurnCase):
    def test_two_destinations_get_one_short_question_naming_both(self):
        reply, tools, engine = self.turn([user(TWO_TIMETABLES)])
        self.assertEqual(reply, QUESTION)
        self.assertEqual(reply.count("?"), 1)
        self.assertEqual(tools, [TOOL])
        self.assertEqual(engine.bodies, [])

    def test_the_answer_finishes_the_whole_task_without_asking_again(self):
        reply, tools, engine = self.turn([user(TWO_TIMETABLES), assistant(QUESTION), user("York")])
        self.assertNotIn("?", reply)
        self.assertIn("Take the 08:10 train from Leeds (TransPennine). It gets to York at 08:47", reply)
        self.assertEqual(quoted_lines(reply), ["Hi [name], I'm on the 08:10 train from Leeds, arriving in York at 08:47."])
        self.assertIn("Fill in [name] before you send it.", reply)
        self.assertEqual(tools, [TOOL])
        self.assertEqual(engine.bodies, [])

    def test_the_answer_can_pick_by_position(self):
        reply, _, _ = self.turn([user(TWO_TIMETABLES), assistant(QUESTION), user("the second one")])
        self.assertIn("It gets to Hull at 08:58", reply)

    def test_every_quoted_time_is_in_the_tables_or_is_the_deadline(self):
        reply, _, _ = self.turn([user(TWO_TIMETABLES), assistant(QUESTION), user("York")])
        sources = set(CLOCK.findall(TWO_TIMETABLES)) | {"09:00"}
        self.assertTrue(set(CLOCK.findall(reply)) <= sources, reply)

    def test_a_named_destination_needs_no_question(self):
        reply, _, _ = self.turn([user(TWO_TIMETABLES.replace("gets me there", "gets me to York"))])
        self.assertIn("It gets to York at 08:47", reply)
        self.assertNotIn("?", reply)

    def test_an_answer_that_names_neither_goes_to_the_model(self):
        reply, tools, engine = self.turn([user(TWO_TIMETABLES), assistant(QUESTION), user("what's the weather like?")],
                                         model_reply="It's sunny.")
        self.assertTrue(engine.bodies)
        self.assertNotIn(TOOL, tools)


class NoTrainInTime(TimetableTurnCase):
    def test_none_in_time_says_so_and_offers_the_nearest(self):
        reply, tools, engine = self.turn([user(NO_TRAIN_IN_TIME), assistant(QUESTION), user("York")])
        self.assertIn("None of the trains in the tables gets to York by 09:00.", reply)
        self.assertIn("The nearest is the 08:32 from Leeds (TransPennine), arriving at 09:05, 5 minutes after 09:00.", reply)
        self.assertEqual(quoted_lines(reply), ["Hi [name], I'm on the 08:32 train from Leeds, arriving in York at 09:05."])
        self.assertEqual(engine.bodies, [])
        self.assertEqual(tools, [TOOL])


class ChangedDeparture(TimetableTurnCase):
    def test_a_changed_departure_uses_the_newer_table(self):
        reply, _, engine = self.turn([user(CHANGED_DEPARTURE), assistant(QUESTION), user("York")])
        self.assertIn("Take the 08:12 train from Leeds (Northern timetable (updated 16 Dec)). It gets to York at 08:54", reply)
        self.assertIn("changes this train's departure from 08:05 to 08:12", reply)
        self.assertEqual(quoted_lines(reply), ["Hi [name], I'm on the 08:12 train from Leeds, arriving in York at 08:54."])
        self.assertEqual(engine.bodies, [])

    def test_the_newer_table_wins_whichever_order_they_come_in(self):
        swapped = f"{REQUEST}\n\n{NEWER_TABLE}\n\n{OLDER_TABLE}"
        reply, _, _ = self.turn([user(swapped), assistant(QUESTION), user("York")])
        self.assertIn("Take the 08:12 train", reply)
        self.assertNotIn("Take the 08:05", reply)


class ModelRepliesAreChecked(TimetableTurnCase):
    def test_a_model_reply_quoting_a_time_not_in_the_table_is_corrected(self):
        chat = [user(TWO_TIMETABLES), assistant(QUESTION), user("York"), assistant("Take the 08:10."),
                user("what time does the TransPennine one get in again?")]
        reply, _, engine = self.turn(chat, model_reply="The 08:10 from Leeds arrives in York at 08:50.")
        self.assertEqual(len(engine.bodies), 1)
        self.assertEqual(reply, "The 08:10 from Leeds arrives in York at 08:47.")

    def test_a_time_with_no_row_to_correct_it_from_is_flagged(self):
        chat = [user(TWO_TIMETABLES), assistant(QUESTION), user("York"), assistant("Take the 08:10."),
                user("is there a later one to York?")]
        reply, _, _ = self.turn(chat, model_reply="Yes, there's the 08:41 from Leeds to York.")
        self.assertEqual(reply, "Yes, there's the 08:41 (not in the timetable) from Leeds to York.")

    def test_nothing_wrong_goes_out_early_while_the_reply_may_be_corrected(self):
        sent = []
        chat = [user(TWO_TIMETABLES), assistant(QUESTION), user("York"), assistant("Take the 08:10."),
                user("what time does the TransPennine one get in again?")]
        reply, _, _ = self.turn(chat, model_reply="The 08:10 from Leeds arrives in York at 08:50. Enjoy the trip.",
                                on_text=sent.append)
        self.assertNotIn("08:50", "".join(sent))
        self.assertEqual(reply, "The 08:10 from Leeds arrives in York at 08:47. Enjoy the trip.")

    def test_a_chat_without_tables_reaches_the_user_unchanged(self):
        reply, _, _ = self.turn([user("what time is sunset usually in June?")], model_reply="Around 21:30 in London.")
        self.assertEqual(reply, "Around 21:30 in London.")


class OneModelAndSeveral(TimetableTurnCase):
    def test_one_model_asks_then_finishes_without_calling_it(self):
        config = {**connections.load_config(), "one_model": True}
        asked, _, first = self.turn([user(TWO_TIMETABLES)], config=config)
        finished, tools, second = self.turn([user(TWO_TIMETABLES), assistant(asked), user("York")], config=config)
        self.assertEqual(asked, QUESTION)
        self.assertIn("arriving in York at 08:47", finished)
        self.assertEqual((first.bodies, second.bodies, tools), ([], [], [TOOL]))


class SeveralModels(unittest.TestCase):
    def setUp(self):
        run_offline(self)

    def test_arty_auto_and_a_picked_model_ask_and_finish_the_same_way(self):
        for requested in ("auto", "Arty", "arty/coder:9b"):
            with self.subTest(requested=requested):
                self.engine.bodies.clear()
                asked, _, _, _ = brain.run_turn([user(TWO_TIMETABLES)], requested)
                finished, tools, _, _ = brain.run_turn([user(TWO_TIMETABLES), assistant(asked), user("York")], requested)
                self.assertEqual(asked, QUESTION)
                self.assertIn("Take the 08:10 train from Leeds (TransPennine). It gets to York at 08:47", finished)
                self.assertEqual(tools, [TOOL])
                self.assertEqual(self.engine.bodies, [])


if __name__ == "__main__":
    unittest.main()
