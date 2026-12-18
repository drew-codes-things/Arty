import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_timetable_turns import QUESTION, REQUEST, TRANSPENNINE, TWO_TIMETABLES, assistant, user  # noqa: E402

import deadlines  # noqa: E402
import media  # noqa: E402
import one_question  # noqa: E402
import time_check  # noqa: E402
import timetable_task  # noqa: E402
import timetables  # noqa: E402

CSV_FILE = "Train,From,To,Departs,Arrives\n2C01,Leeds,York,08:15,08:52\n2C02,Leeds,Hull,08:01,08:44\n"
SPACED = "Trains to York\nDeparts    Duration    Platform\n08:02      41 min      3\n08:25      0:38        1\n"
NO_TITLE = "Departs\tArrives\tTo\n8:05am\t8:47am\tYork\n"
NINE = 9 * 60


def rows_of(text):
    return [row for table in timetables.tables_in(text) for row in table.rows]


def times(rows):
    return [(timetables.clock(row.departs), timetables.clock(row.arrives)) for row in rows]


class ReadingTables(unittest.TestCase):
    def test_csv_and_markdown_tables_are_read_with_their_titles(self):
        tables = timetables.tables_in(TWO_TIMETABLES)
        self.assertEqual([table.title for table in tables], ["Northern", "TransPennine"])
        self.assertEqual(times(tables[1].rows), [("08:10", "08:47"), ("08:15", "09:20")])
        self.assertEqual({row.destination for table in tables for row in table.rows}, {"York", "Hull"})

    def test_a_spaced_table_takes_its_destination_from_the_title_and_works_out_arrivals(self):
        rows = rows_of(SPACED)
        self.assertEqual(times(rows), [("08:02", "08:43"), ("08:25", "09:03")])
        self.assertEqual({row.destination for row in rows}, {"York"})
        self.assertTrue(all(row.derived for row in rows))

    def test_twelve_hour_cells_and_an_untitled_table(self):
        tables = timetables.tables_in(NO_TITLE)
        self.assertEqual(tables[0].title, "table 1")
        self.assertEqual(times(tables[0].rows), [("08:05", "08:47")])

    def test_text_without_a_timetable_has_no_tables(self):
        for text in ("Meet at 08:05 and leave by 08:47", "Name,Age\nSam,40", "", "Departs\nsoon"):
            with self.subTest(text=text):
                self.assertEqual(timetables.tables_in(text), [])

    def test_an_attached_csv_file_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data"
            path.write_text(CSV_FILE)
            meta = {"id": "f1", "name": "coastal-updated.csv", "mime": "text/csv", "path": str(path)}
            with unittest.mock.patch.object(media, "get", return_value=meta):
                tables = timetables.tables_in_messages([user([{"type": "text", "text": REQUEST},
                                                              {"type": "file", "file": {"file_id": "f1"}}])])
        self.assertEqual(tables[0].title, "coastal-updated")
        self.assertEqual(times(tables[0].rows), [("08:15", "08:52"), ("08:01", "08:44")])

    def test_files_that_are_not_text_or_cannot_be_found_are_left_alone(self):
        part = user([{"type": "file", "file": {"file_id": "f1"}}])
        for meta in (None, {"id": "f1", "name": "photo.png", "mime": "image/png", "path": "/nowhere"},
                     {"id": "f1", "name": "gone.csv", "mime": "text/csv", "path": "/nowhere/gone.csv"}, {"kind": "video"}):
            with self.subTest(meta=meta), unittest.mock.patch.object(media, "get", return_value=meta):
                self.assertEqual(timetables.tables_in_messages([part]), [])

    def test_the_request_is_read_without_the_tables(self):
        prose = timetables.without_tables(TWO_TIMETABLES)
        self.assertEqual(prose.strip(), REQUEST)


class NewerTables(unittest.TestCase):
    def table(self, title, message_index=0, index=0):
        return timetables.Table(title, index, message_index, timetables.written_of(title), ())

    def test_a_later_date_is_newer_than_an_earlier_one(self):
        self.assertTrue(timetables.newer_than(self.table("from 16 Dec"), self.table("from 1 Dec", message_index=3)))
        self.assertFalse(timetables.newer_than(self.table("2026-11-30"), self.table("2026-12-01")))

    def test_without_dates_the_later_message_is_newer_and_words_do_not_count(self):
        self.assertTrue(timetables.newer_than(self.table("Times", 2), self.table("Revised times", 1)))
        self.assertIsNone(timetables.explicitly_newer(self.table("Latest", 0, 1), self.table("Old", 0, 0)))
        self.assertTrue(timetables.newer_than(self.table("Mine", 0, 1), self.table("Latest", 0, 0)))

    def test_without_train_numbers_rows_link_only_across_messages_of_the_same_route(self):
        older = "Leeds to York\nDeparts,Arrives\n08:05,08:47"
        newer = "Leeds to York\nDeparts,Arrives\n08:09,08:47"
        tables = timetables.tables_in(older) + timetables.tables_in(newer, first_index=1, message_index=1)
        rows, changes = timetables.current_rows(tables)
        self.assertEqual(times(rows), [("08:09", "08:47")])
        self.assertEqual(len(changes), 1)
        rows, changes = timetables.current_rows(timetables.tables_in(f"{older}\n\n{newer}"))
        self.assertEqual(len(rows), 2)
        self.assertEqual(changes, [])


class Deadlines(unittest.TestCase):
    def test_spoken_and_written_deadlines(self):
        cases = {"by nine": ("09:00", True), "by 9": ("09:00", True), "by 9am": ("09:00", True), "by 9 a.m.": ("09:00", True),
                 "by 09:00": ("09:00", True), "by 21:00": ("21:00", True), "by nine pm": ("21:00", True),
                 "by 9 tonight": ("21:00", True), "before nine": ("09:00", False), "no later than 9.30": ("09:30", True),
                 "by half eight": ("08:30", True), "by half past eight": ("08:30", True),
                 "by quarter to nine": ("08:45", True), "by nine o'clock": ("09:00", True), "by noon": ("12:00", True)}
        for words, (clock, inclusive) in cases.items():
            with self.subTest(words=words):
                deadline = deadlines.deadline_in(f"get me there {words} please", [])
                self.assertEqual((timetables.clock(deadline.minutes), deadline.inclusive), (clock, inclusive))

    def test_words_that_only_look_like_deadlines(self):
        for words in ("by ninety percent", "by train", "by 2026", "", "nine trains"):
            with self.subTest(words=words):
                self.assertEqual(deadlines.deadline_readings(words, []), [])

    def test_an_evening_timetable_reads_a_bare_hour_as_evening(self):
        rows = rows_of("Departs,Arrives,To\n20:10,20:50,York")
        self.assertEqual(deadlines.deadline_in("by nine", rows).minutes, 21 * 60)

    def test_by_includes_the_minute_and_before_does_not(self):
        self.assertTrue(deadlines.Deadline(NINE, True).met_by(NINE))
        self.assertFalse(deadlines.Deadline(NINE, False).met_by(NINE))


class QuotedTimesAreChecked(unittest.TestCase):
    tables = timetables.tables_in(TWO_TIMETABLES)

    def checked(self, reply, said=("by nine",)):
        rows = [row for table in self.tables for row in table.rows]
        return time_check.checked_reply(reply, self.tables, time_check.times_said(list(said), rows))

    def test_a_wrong_arrival_is_corrected_from_the_row_the_sentence_cites(self):
        self.assertEqual(self.checked("The 08:10 arrives in York at 08:50."), "The 08:10 arrives in York at 08:47.")

    def test_a_wrong_departure_of_a_numbered_train_is_corrected(self):
        self.assertEqual(self.checked("1T01 departs Leeds at 08:12."), "1T01 departs Leeds at 08:10.")

    def test_a_time_with_no_row_is_flagged(self):
        self.assertEqual(self.checked("There's also the 08:41 from Leeds to York."),
                         "There's also the 08:41 (not in the timetable) from Leeds to York.")

    def test_twelve_hour_quotes_of_table_times_pass(self):
        self.assertEqual(self.checked("York at 8:47am, from Leeds at 8.10 am."), "York at 8:47am, from Leeds at 8.10 am.")

    def test_the_users_own_deadline_and_times_pass(self):
        self.assertEqual(self.checked("York by 09:00 and Hull by 09:30.", said=("by nine", "or Hull by 09:30")),
                         "York by 09:00 and Hull by 09:30.")

    def test_a_worked_out_arrival_passes(self):
        tables = timetables.tables_in(SPACED)
        self.assertEqual(time_check.checked_reply("The 08:02 gets to York at 08:43.", tables, set()),
                         "The 08:02 gets to York at 08:43.")

    def test_a_reply_that_does_not_cite_the_tables_is_left_alone(self):
        self.assertEqual(self.checked("Your alarm is set for 06:30."), "Your alarm is set for 06:30.")

    def test_prices_and_dates_are_not_times(self):
        self.assertEqual(self.checked("The 08:10 to York costs £8.50 on 16/12."), "The 08:10 to York costs £8.50 on 16/12.")


class OneQuestion(unittest.TestCase):
    def test_the_question_names_every_option_once(self):
        self.assertEqual(one_question.ask("destination", ["York", "Hull"]), QUESTION)
        self.assertEqual(one_question.ask("destination", ["York", "Hull", "Leeds"]),
                         "Which destination do you mean: York, Hull or Leeds?")

    def test_a_question_needs_two_options(self):
        with self.assertRaises(ValueError):
            one_question.ask("destination", ["York"])

    def test_only_the_same_question_counts_as_asked(self):
        self.assertTrue(one_question.was_asked(QUESTION, "destination", ["York", "Hull"]))
        self.assertFalse(one_question.was_asked(QUESTION, "destination", ["Hull", "York"]))
        self.assertFalse(one_question.was_asked(QUESTION, "file", ["York", "Hull"]))

    def test_answers_by_name_or_position(self):
        options = ["York", "Hull", "Leeds"]
        cases = {"York": "York", "hull please": "Hull", "the second one": "Hull", "last": "Leeds", "3": "Leeds",
                 "the first": "York", "York or Hull": None, "no idea": None, "second or third": None,
                 " ".join(["York"] + ["word"] * one_question.MOST_ANSWER_WORDS): None}
        for said, expected in cases.items():
            with self.subTest(said=said):
                self.assertEqual(one_question.chosen(said, options), expected)
        self.assertEqual(one_question.chosen("the latter", ["York", "Hull"]), "Hull")


class Drafts(unittest.TestCase):
    def finished(self, request, answer="York"):
        return timetable_task.turn_reply([user(f"{request}\n\n{TRANSPENNINE}"), assistant(QUESTION), user(answer)], answer)

    def test_a_named_recipient_is_greeted_and_needs_no_fill_in(self):
        reply = timetable_task.turn_reply([user(f"pick a train to York by nine and draft a message to Sam\n\n{TRANSPENNINE}")],
                                          "pick a train to York by nine and draft a message to Sam")
        self.assertIn("> Hi Sam, I'm on the 08:10 train from Leeds, arriving in York at 08:47.", reply)
        self.assertNotIn("Fill in", reply)

    def test_no_draft_unless_one_is_asked_for(self):
        reply = self.finished("which train gets me there by nine?")
        self.assertIn("Take the 08:10 train", reply)
        self.assertNotIn("> ", reply)

    def test_a_bus_timetable_talks_about_buses(self):
        reply = self.finished("which bus gets me there by nine? draft an email with the time")
        self.assertIn("Take the 08:10 bus", reply)
        self.assertIn("Here's a draft email.", reply)

    def test_before_leaves_out_an_arrival_on_the_minute(self):
        table = "Leeds to York\nDeparts,Arrives\n08:20,09:00\n08:05,08:40"
        by = timetable_task.turn_reply([user(f"which train gets me there by nine?\n\n{table}")], "which train gets me there by nine?")
        before = timetable_task.turn_reply([user(f"which train gets me there before nine?\n\n{table}")],
                                           "which train gets me there before nine?")
        self.assertIn("Take the 08:20", by)
        self.assertIn("Take the 08:05", before)

    def test_a_destination_with_no_trains_says_which_places_the_tables_cover(self):
        rows, changes = timetables.current_rows(timetables.tables_in(TRANSPENNINE))
        task = timetable_task.task_in("which train gets me there by nine?", rows)
        self.assertEqual(timetable_task.finished(task, rows, changes, "Hull Paragon", deadlines.Deadline(NINE, True)),
                         "The tables have no trains to Hull Paragon. They go to York or Hull.")

    def test_without_tables_nothing_is_answered(self):
        self.assertIsNone(timetable_task.turn_reply([user(REQUEST)], REQUEST))


if __name__ == "__main__":
    unittest.main()
