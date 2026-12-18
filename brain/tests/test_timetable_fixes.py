import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_timetable_turns import TWO_TIMETABLES, TimetableTurnCase, assistant, quoted_lines, user  # noqa: E402

import media  # noqa: E402
import one_question  # noqa: E402
import timetable_task  # noqa: E402
import timetables  # noqa: E402

MORNING = """Leeds to York
Departs,Arrives
08:15,09:02
10:40,11:20"""
MIXED = """Leeds to York
Departs,Arrives
05:20,05:55
17:10,17:50
19:00,19:40"""
ROTA = """Rota
Name,Arrive,Leave
Sam,09:00,17:00
Alex,08:00,16:00"""
DEPLOY_LOG = """Deploy steps
Step,dep,mins
build,08:00,12
test,08:12,30"""
AIRPORT = """Airport buses
No.,From,To,Departs,Arrives
1,Centre,Airport,17:00,17:40
2,Centre,Airport,18:00,18:40"""
TOWN = """Town buses
No.,From,To,Departs,Arrives
1,Centre,Town,17:10,17:30
2,Centre,Town,18:00,18:20"""
TIME_QUESTION = "Which time do you mean: 06:00 or 18:00?"
BIG_ROWS = 6000


def ask(request, tables):
    said = f"{request}\n\n{tables}"
    return timetable_task.turn_reply([user(said)], said)


def answer(request, tables, question, reply):
    return timetable_task.turn_reply([user(f"{request}\n\n{tables}"), assistant(question), user(reply)], reply)


def model_checked(reply, tables=TWO_TIMETABLES, said="which train gets me to York by nine?"):
    messages = [user(f"{said}\n\n{tables}"), assistant("Take the 08:10."), user("and the times again?")]
    return timetable_task.checked_model_reply(reply, messages, timetables.tables_in_messages(messages))


def big_table(destination):
    rows = "\n".join(f"{index},Leeds,{destination},{(index // 60) % 24:02d}:{index % 60:02d},"
                     f"{((index + 40) // 60) % 24:02d}:{(index + 40) % 60:02d}" for index in range(BIG_ROWS))
    return f"{destination} trains\nTrain,From,To,Departs,Arrives\n{rows}"


class DeadlineHours(unittest.TestCase):
    def test_by_twelve_with_morning_trains_means_noon(self):
        self.assertIn("Take the 10:40 train", ask("which train gets me there by 12?", MORNING))

    def test_by_twelve_thirty_means_half_past_noon(self):
        self.assertIn("Take the 10:40 train", ask("which train gets me there by 12:30?", MORNING))

    def test_an_hour_both_halves_of_the_table_fit_is_asked_once(self):
        self.assertEqual(ask("which train gets me there by 6?", MIXED), TIME_QUESTION)

    def test_the_answer_to_the_time_question_finishes_the_task(self):
        reply = answer("which train gets me there by 6?", MIXED, TIME_QUESTION, "6pm")
        self.assertIn("Take the 17:10 train from Leeds", reply)

    def test_the_evening_in_the_request_settles_it(self):
        self.assertIn("Take the 17:10 train", ask("which train gets me there by 6 this evening?", MIXED))


class TheTimeCheckLeavesCorrectTimesAlone(unittest.TestCase):
    def test_the_users_own_plan_is_not_a_train_time(self):
        reply = "Leave home by 07:30 to catch the 07:50 from Leeds."
        self.assertEqual(model_checked(reply), reply)

    def test_a_journey_length_is_not_a_clock_time(self):
        reply = "The 08:10 to York takes 0:37."
        self.assertEqual(model_checked(reply), reply)

    def test_a_staff_rota_is_not_a_timetable(self):
        self.assertEqual(timetables.tables_in(ROTA), [])
        reply = "Sam arrives at 09:00 and has lunch at 12:30."
        self.assertEqual(model_checked(reply, ROTA, "when does Sam arrive?"), reply)

    def test_times_in_sentences_about_other_things_are_left_alone(self):
        for reply in ("The 08:10 from Leeds gets to York at 08:47, and your meeting is at 15:30 in Paris.",
                      "Take the 08:10 to York and read John 3:16 on the way."):
            with self.subTest(reply=reply):
                self.assertEqual(model_checked(reply), reply)

    def test_a_wrong_arrival_for_one_named_train_is_still_corrected(self):
        self.assertEqual(model_checked("The 08:10 from Leeds arrives in York at 08:50."),
                         "The 08:10 from Leeds arrives in York at 08:47.")

    def test_an_unsure_match_is_flagged_not_rewritten(self):
        self.assertEqual(model_checked("Take the 08:12 from Leeds, it gets to York at 08:47."),
                         "Take the 08:12 (not in the timetable) from Leeds, it gets to York at 08:47.")

    def test_the_reported_sentences_come_back_unchanged(self):
        tables = "York to Leeds\nTrain,From,To,Departs,Arrives\n1L1,York,Leeds,08:15,09:45\n1L2,York,Leeds,08:45,10:10"
        for reply in ("Leave home by 08:30 to catch the 08:45.", "The 08:15 to Leeds takes 1:30."):
            with self.subTest(reply=reply):
                self.assertEqual(model_checked(reply, tables, "which train gets me to Leeds by ten?"), reply)

    def test_a_deploy_log_is_not_a_timetable(self):
        self.assertEqual(timetables.tables_in(DEPLOY_LOG), [])


class RowNumbersNeverLinkTables(unittest.TestCase):
    def test_two_bus_routes_sharing_numbers_stay_apart(self):
        reply = ask("which bus gets me to Town by 6pm?", f"{AIRPORT}\n\n{TOWN}")
        self.assertIn("Take the 17:10 bus from Centre (Town buses). It gets to Town at 17:30", reply)
        self.assertNotIn("changes", reply)
        airport = ask("which bus gets me to Airport by 6pm?", f"{AIRPORT}\n\n{TOWN}")
        self.assertIn("Take the 17:00 bus from Centre (Airport buses)", airport)


class ClearAnswersOnly(TimetableTurnCase):
    def test_questions_refusals_and_negations_are_not_picks(self):
        for said in ("First, what's the weather like tomorrow?", "I'll decide at the last minute",
                     "Forget it, not going to York now"):
            with self.subTest(said=said):
                self.assertIsNone(one_question.chosen(said, ["Leeds", "York"]))

    def test_a_cancelled_question_goes_to_the_model(self):
        question = "Which destination do you mean: York or Hull?"
        reply, tools, engine = self.turn([user(TWO_TIMETABLES), assistant(question), user("Forget it, not going to York now")],
                                         model_reply="No problem.")
        self.assertEqual(reply, "No problem.")
        self.assertTrue(engine.bodies)
        self.assertNotIn(timetable_task.TOOL, tools)


class TableWorkOnlyWhenTheTurnIsAboutIt(TimetableTurnCase):
    def test_an_unrelated_turn_never_reads_the_tables(self):
        chat = [user(f"{big_table('York')}\n\n{big_table('Hull')}"), assistant("Got them."), user("capital of France?")]
        with unittest.mock.patch.object(timetables, "tables_in_messages", side_effect=AssertionError("read the tables")):
            reply, _, _ = self.turn(chat, model_reply="Paris.")
        self.assertEqual(reply, "Paris.")

    def test_big_tables_are_capped_and_answered_quickly(self):
        tables = f"{big_table('York')}\n\n{big_table('Hull')}"
        started = time.monotonic()
        reply = ask("which train gets me to York by 9am?", tables)
        self.assertLess(time.monotonic() - started, 10)
        self.assertIn("It gets to York at", reply)
        self.assertLess(sum(len(table.rows) for table in timetables.tables_in(tables)), 2 * BIG_ROWS)

    def test_the_same_chat_is_read_once(self):
        messages = [user(TWO_TIMETABLES)]
        with unittest.mock.patch.object(timetables, "tables_in", wraps=timetables.tables_in) as reading:
            timetables.tables_in_messages(messages)
            timetables.tables_in_messages([dict(message) for message in messages])
        self.assertLessEqual(reading.call_count, 1)


class WhichTableIsNewer(unittest.TestCase):
    def test_a_later_paste_beats_a_file_called_latest(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data"
            path.write_text("Train,From,To,Departs,Arrives\n1N10,Leeds,York,08:05,08:47\n")
            meta = {"id": "f9", "name": "LATEST.csv", "mime": "text/csv", "path": str(path)}
            pasted = "Train,From,To,Departs,Arrives\n1N10,Leeds,York,08:12,08:54"
            said = "which train gets me to York by nine?"
            messages = [user([{"type": "text", "text": "here's the timetable"}, {"type": "file", "file": {"file_id": "f9"}}]),
                        assistant("Got it."), user(f"{said}\n\nnow it says\n{pasted}")]
            with unittest.mock.patch.object(media, "get", return_value=meta):
                reply = timetable_task.turn_reply(messages, messages[-1]["content"])
        self.assertIn("Take the 08:12 train", reply)

    def test_new_in_a_place_name_does_not_make_a_table_newer(self):
        first = "New York coaches\nNo,From,To,Departs,Arrives\nC1,Boston,New York,07:00,11:00"
        second = "Boston coaches\nNo,From,To,Departs,Arrives\nC1,Boston,New York,07:30,11:40"
        said = "which coach gets me to New York by noon?"
        messages = [user(first), assistant("Got it."), user(f"{said}\n\n{second}")]
        reply = timetable_task.turn_reply(messages, messages[-1]["content"])
        self.assertIn("Take the 07:30 coach", reply)


class PlaceNames(unittest.TestCase):
    def test_a_place_with_a_comma_is_one_option(self):
        tables = 'Train,From,To,Departs,Arrives\n1A,Leeds,"Newport, Wales",07:00,08:40\n1B,Leeds,York,07:10,07:50'
        request = "which train gets me there by nine?"
        question = ask(request, tables)
        self.assertEqual(question, "Which destination do you mean: Newport, Wales or York?")
        self.assertIn("It gets to Newport, Wales at 08:40", answer(request, tables, question, "Newport, Wales"))

    def test_new_york_named_is_not_also_york(self):
        tables = "Train,From,To,Departs,Arrives\n1A,Boston,New York,07:00,11:00\n1B,Leeds,York,07:10,07:50"
        reply = ask("which train gets me to New York by noon?", tables)
        self.assertIn("It gets to New York at 11:00", reply)


class DraftsStillWork(unittest.TestCase):
    def test_the_draft_after_a_time_question_quotes_the_chosen_train(self):
        reply = answer("which train gets me there by 6? draft a message", MIXED, TIME_QUESTION, "evening")
        self.assertEqual(quoted_lines(reply), ["Hi [name], I'm on the 17:10 train from Leeds, arriving in York at 17:50."])


if __name__ == "__main__":
    unittest.main()
