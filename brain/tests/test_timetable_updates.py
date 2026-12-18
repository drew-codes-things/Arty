import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_timetable_turns import assistant, user  # noqa: E402

import timetable_task  # noqa: E402
import timetables  # noqa: E402

OLD_NORTHERN = """Northern
Train,From,To,Departs,Arrives
1N03,York,Leeds,08:20,09:00
1N06,York,Hull,08:30,09:25"""
NORTHERN_UPDATE = """Northern update
Train,From,To,Departs,Arrives
1N03,York,Leeds,08:40,09:20"""
OLD_LEEDS = """Trains to Leeds
Departs,Arrives
08:15,08:55
08:25,09:10"""
NEW_LEEDS = """Trains to Leeds
Departs,Arrives
08:20,09:01
08:50,09:40"""
WEEKDAY = """York to Leeds (weekdays)
Train,Departs,Arrives
1N03,08:20,09:00"""
SATURDAY = """York to Leeds (Saturdays)
Train,Departs,Arrives
1N03,08:40,09:20"""
LATE_NIGHT = """York to Leeds
Departs,Arrives
22:30,23:10
23:05,23:50
23:40,00:20"""
DAY_QUESTION = "Which day do you mean: weekdays or Saturday?"


def later(first, request, second):
    messages = [user(first), assistant("Got it."), user(f"{request}\n\n{second}")]
    return timetable_task.turn_reply(messages, messages[-1]["content"])


def ask(request, tables):
    said = f"{request}\n\n{tables}"
    return timetable_task.turn_reply([user(said)], said)


def model_checked(reply, tables, said):
    messages = [user(f"{said}\n\n{tables}"), assistant("Got it."), user("and the times again?")]
    return timetable_task.checked_model_reply(reply, messages, timetables.tables_in_messages(messages))


class Updates(unittest.TestCase):
    def test_a_partial_update_replaces_only_the_trains_it_lists(self):
        reply = later(OLD_NORTHERN, "which train gets me to Leeds by 9:15?", NORTHERN_UPDATE)
        self.assertIn("None of the trains in the tables gets to Leeds by 09:15.", reply)
        self.assertIn("The nearest is the 08:40 from York (Northern update)", reply)
        hull = later(OLD_NORTHERN, "which train gets me to Hull by 9:30?", NORTHERN_UPDATE)
        self.assertIn("Take the 08:30 train from York (Northern)", hull)

    def test_a_newer_table_without_numbers_replaces_the_route_and_says_so(self):
        reply = later(OLD_LEEDS, "which train gets me there by 9:30?", NEW_LEEDS)
        self.assertIn("Take the 08:20 train", reply)
        self.assertIn("Using your updated table (Trains to Leeds) over the earlier one.", reply)

    def test_two_tables_on_one_route_name_the_table_the_pick_came_from(self):
        tables = "Northern\nTrain,From,To,Departs,Arrives\n1N1,York,Leeds,08:05,08:50\n\n" \
                 "TransPennine\nTrain,From,To,Departs,Arrives\n1T1,York,Leeds,08:10,08:40"
        self.assertIn("Take the 08:05 train from York (Northern)", ask("which train gets me to Leeds by nine?", tables))


class Punctuation(unittest.TestCase):
    tables = "York to Leeds\nTrain,From,To,Departs,Arrives\n1T01,York,Leeds,17:40,18:20\n1T02,York,Leeds,07:40,08:47"
    said = "which train gets me to Leeds by 7pm?"

    def test_a_twelve_hour_fix_keeps_its_style_and_the_full_stop(self):
        self.assertEqual(model_checked("The 1T01 gets to Leeds at 6:25pm.", self.tables, self.said),
                         "The 1T01 gets to Leeds at 6:20pm.")

    def test_a_twenty_four_hour_fix_keeps_its_style(self):
        self.assertEqual(model_checked("The 1T02 arrives in Leeds at 8:50.", self.tables, self.said),
                         "The 1T02 arrives in Leeds at 8:47.")


class LateNight(unittest.TestCase):
    def test_by_twelve_tonight_means_midnight(self):
        self.assertIn("Take the 23:05 train", ask("which train gets me there by 12 tonight?", LATE_NIGHT))

    def test_by_midnight(self):
        self.assertIn("Take the 23:05 train", ask("which train gets me there by midnight?", LATE_NIGHT))


class Titles(unittest.TestCase):
    def test_a_title_that_reads_like_a_sentence_still_names_the_route(self):
        reply = ask("which train gets me there by 9?", "My trains to Leeds:\nDeparts,Arrives\n08:15,08:55")
        self.assertIn("Take the 08:15 train (My trains to Leeds). It gets to Leeds at 08:55", reply)

    def test_an_untitled_later_table_beats_an_earlier_titled_one_in_the_same_message(self):
        tables = "LATEST\nTrain,From,To,Departs,Arrives\n1N10,Leeds,York,08:20,08:58\n\n" \
                 "Train,From,To,Departs,Arrives\n1N10,Leeds,York,08:05,08:47"
        self.assertIn("Take the 08:05 train", ask("which train gets me to York by nine?", tables))


class Days(unittest.TestCase):
    def test_a_saturday_table_does_not_replace_the_weekday_one(self):
        self.assertIn("Take the 08:20 train", later(WEEKDAY, "which train gets me to Leeds by 9:15 on Monday?", SATURDAY))

    def test_the_day_asked_picks_its_table(self):
        reply = later(WEEKDAY, "which train gets me to Leeds by 9:30 on Saturday?", SATURDAY)
        self.assertIn("Take the 08:40 train", reply)

    def test_an_unknown_day_with_both_tables_is_asked(self):
        self.assertEqual(later(WEEKDAY, "which train gets me to Leeds by 9:30?", SATURDAY), DAY_QUESTION)

    def test_the_day_answer_finishes_the_task(self):
        messages = [user(WEEKDAY), assistant("Got it."), user(f"which train gets me to Leeds by 9:30?\n\n{SATURDAY}"),
                    assistant(DAY_QUESTION), user("Saturday")]
        self.assertIn("Take the 08:40 train", timetable_task.turn_reply(messages, "Saturday"))


if __name__ == "__main__":
    unittest.main()
