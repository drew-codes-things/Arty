import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_timetable_turns import assistant, user  # noqa: E402
from test_timetable_updates import ask, later  # noqa: E402

import timetable_task  # noqa: E402

NIGHT_TRAINS = """York to Leeds
Departs,Arrives
22:30,23:10
23:40,00:20
00:15,00:50
00:40,01:20"""
EVENING_ONLY = """York to Leeds
Departs,Arrives
22:30,23:10
23:40,00:20"""
SMALL_HOURS_ONLY = """York to Leeds
Departs,Arrives
00:10,00:45
04:00,04:40"""
FULL_LEEDS = """Trains to Leeds
Departs,Arrives
08:05,08:45
08:15,08:55
08:25,09:10"""
CHANGE_TODAY = """Change today
To,Departs,Arrives
Leeds,08:15,09:05"""
DELAYS_TODAY = """Delays today
To,Departs,Arrives
Leeds,08:20,09:00"""
FOUR_TO_LEEDS = """Trains to Leeds
Departs,Arrives
08:05,08:45
08:15,08:55
08:25,09:40
08:45,09:50"""
UPDATED_TWO = """Updated.
To,Departs,Arrives
Leeds,07:40,08:30
Leeds,08:50,09:45"""
PLAIN_ONE_ROW = """Leeds
To,Departs,Arrives
Leeds,08:15,09:05"""
REQUEST = "Here are the trains."


class DeadlinesAfterMidnight(unittest.TestCase):
    def test_by_1am_counts_the_late_evening_and_after_midnight_trains(self):
        reply = ask("which train gets me there by 1am?", NIGHT_TRAINS)
        self.assertIn("Take the 00:15 train from York (York to Leeds). It gets to Leeds at 00:50, 10 minutes before 01:00", reply)
        self.assertNotIn("None of the", reply)

    def test_by_1am_with_only_evening_trains_takes_the_last_one(self):
        reply = ask("which train gets me there by 1am?", EVENING_ONLY)
        self.assertIn("Take the 23:40 train from York (York to Leeds). It gets to Leeds at 00:20, 40 minutes before 01:00", reply)
        self.assertNotIn("hours after", reply)

    def test_by_1_tonight_is_the_coming_early_morning(self):
        self.assertIn("Take the 00:15 train", ask("which train gets me there by 1 tonight?", NIGHT_TRAINS))

    def test_a_24_hour_deadline_after_midnight(self):
        self.assertIn("Take the 00:15 train", ask("which train gets me there by 01:00?", NIGHT_TRAINS))

    def test_half_past_midnight_takes_the_last_evening_train_in_time(self):
        reply = ask("which train gets me there by 12:30am?", NIGHT_TRAINS)
        self.assertIn("Take the 23:40 train from York (York to Leeds). It gets to Leeds at 00:20, 10 minutes before 00:30", reply)

    def test_an_after_midnight_train_arriving_late_is_not_in_time(self):
        reply = ask("which train gets me there before 00:50?", NIGHT_TRAINS)
        self.assertIn("Take the 23:40 train", reply)

    def test_a_bare_hour_asks_between_the_coming_night_and_the_afternoon(self):
        question = ask("which train gets me there by 1?", NIGHT_TRAINS)
        self.assertEqual("Which time do you mean: 01:00 or 13:00?", question)
        said = f"which train gets me there by 1?\n\n{NIGHT_TRAINS}"
        messages = [user(said), assistant(question), user("1am")]
        self.assertIn("Take the 00:15 train", timetable_task.turn_reply(messages, "1am"))

    def test_a_changed_train_after_midnight_reports_only_the_real_change(self):
        change = "Change today\nTo,Departs,Arrives\nLeeds,00:15,00:55"
        reply = later(NIGHT_TRAINS, "which train gets me to Leeds by 1am?", change)
        self.assertIn("Take the 00:15 train", reply)
        self.assertIn("changes this train's arrival from 00:50 to 00:55", reply)
        self.assertNotIn("departure from", reply)

    def test_a_small_hours_table_keeps_its_own_morning(self):
        self.assertIn("Take the 00:10 train", ask("which train gets me there by 1am?", SMALL_HOURS_ONLY))


class PartialUnnumberedUpdates(unittest.TestCase):
    def test_a_one_row_change_keeps_the_other_trains(self):
        reply = later(FULL_LEEDS, "which train gets me to Leeds by 9?", CHANGE_TODAY)
        self.assertIn("Take the 08:05 train", reply)
        self.assertNotIn("Using your updated table", reply)

    def test_the_changed_row_takes_the_newer_times(self):
        reply = later(FULL_LEEDS, "which train gets me to Leeds by 9:05?", CHANGE_TODAY)
        self.assertIn("Take the 08:15 train", reply)
        self.assertIn("It gets to Leeds at 09:05", reply)
        self.assertIn("changes this train's arrival from 08:55 to 09:05", reply)

    def test_a_shorter_updated_table_still_replaces_the_route(self):
        reply = later(FOUR_TO_LEEDS, "which train gets me to Leeds by 9:30?", UPDATED_TWO)
        self.assertIn("Take the 07:40 train", reply)
        self.assertIn("Using your updated table (table 2) over the earlier one.", reply)
        self.assertNotIn("matches no", reply)
        self.assertNotIn("Trains to Leeds", reply)

    def test_the_message_can_word_a_plain_table_as_a_change(self):
        reply = later(FULL_LEEDS, "the 08:15 is delayed today, which train gets me to Leeds by 9?", PLAIN_ONE_ROW)
        self.assertIn("Take the 08:05 train", reply)
        self.assertNotIn("Using your updated table", reply)

    def test_a_plain_one_row_table_replaces_the_route(self):
        reply = later(FULL_LEEDS, "which train gets me to Leeds by 9?", PLAIN_ONE_ROW)
        self.assertIn("Using your updated table", reply)

    def test_a_change_matching_no_departure_keeps_both_and_says_so(self):
        reply = later(FULL_LEEDS, "which train gets me to Leeds by 8:58?", DELAYS_TODAY)
        self.assertIn("Take the 08:15 train", reply)
        self.assertIn("Delays today also lists the 08:20 train, which matches no earlier departure, so I kept the earlier "
                      "trains too.", reply)
        self.assertEqual(1, reply.count("Trains to Leeds"))

    def test_a_full_replacement_still_replaces_the_route(self):
        newer = "Trains to Leeds\nDeparts,Arrives\n07:05,07:45\n07:15,07:55\n07:25,08:10"
        reply = later(FULL_LEEDS, "which train gets me to Leeds by 9?", newer)
        self.assertIn("Take the 07:25 train", reply)
        self.assertIn("Using your updated table", reply)


if __name__ == "__main__":
    unittest.main()
