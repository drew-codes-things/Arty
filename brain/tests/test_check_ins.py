import json
import logging
import sys
import threading
import unittest
import unittest.mock
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_in_fakes import DAY, GPU_LOCK, MINUTE, MONDAY, THEME, WAIT, WRITTEN, CheckInCase  # noqa: E402
from job_fakes import services  # noqa: E402
from isolated_state import clear as tearDownModule  # noqa: E402, F401
from test_review_brain import Server  # noqa: E402

import check_in_apps  # noqa: E402
import check_in_run  # noqa: E402
import check_in_words  # noqa: E402
import check_ins  # noqa: E402
import connections  # noqa: E402
import digest_spec  # noqa: E402
import helper_jobs  # noqa: E402
import job_tools  # noqa: E402
import jobs  # noqa: E402
import native_calls  # noqa: E402
import notify  # noqa: E402
import quiet_hours  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
from job_gate import GpuGate  # noqa: E402

WEEK = 7 * DAY
READY, PAST, ASKS = check_in_run.READY_TITLE, check_in_run.PAST_TITLE, check_in_run.ASK_TITLE


class ComingAtItsTime(CheckInCase):
    def test_it_comes_as_one_message_with_two_buttons_and_waits(self):
        check_in_id = self.make()
        self.run_until(MONDAY + WAIT - MINUTE)
        entry = self.feed()
        self.assertEqual([(item["title"], item["kind"], item["check_in"], item["actions"], item["category"], item["task_id"]) for item in entry],
                         [(READY, "check_in", check_in_id, ["start", "skip"], "arty", None)])
        self.assertEqual(self.waiting(check_in_id)["phase"], "ready")
        self.assertEqual(self.next_run(check_in_id), MONDAY + DAY)

    def test_nothing_comes_before_its_time_or_while_it_is_paused(self):
        check_in_id = self.make()
        self.tick(MONDAY - MINUTE)
        check_ins.pause(check_in_id)
        self.run_until(MONDAY + 2 * MINUTE)
        self.assertEqual(self.feed(), [])

    def test_a_call_only_when_an_app_can_ring(self):
        check_in_apps.apps.report("phone", True, False, MONDAY - MINUTE)
        check_in_id = self.make(way="call")
        self.tick()
        self.assertEqual(self.waiting(check_in_id)["way"], "call")
        self.assertNotIn("take a call", self.feed()[0]["message"])

    def test_with_no_app_that_rings_it_is_a_message_and_says_so_once(self):
        check_in_id = self.make(way="call")
        self.tick()
        self.assertEqual(self.waiting(check_in_id)["way"], "message")
        self.assertIn("None of your apps can take a call yet", self.feed()[0]["message"])
        check_in_run.begin(check_in_id, MONDAY + MINUTE)
        self.tick(MONDAY + DAY)
        self.assertNotIn("take a call", self.feed()[-1]["message"])

    def test_an_app_that_was_not_heard_from_for_a_day_does_not_count(self):
        check_in_apps.apps.report("phone", True, False, MONDAY - DAY - MINUTE)
        self.assertFalse(check_in_apps.apps.can_ring(MONDAY))

    def test_summer_time_keeps_the_time_on_the_clock(self):
        for before, after in ((datetime(2026, 10, 24, 20, 0), datetime(2026, 10, 25, 20, 0)), (datetime(2027, 3, 27, 20, 0), datetime(2027, 3, 28, 20, 0))):
            with self.subTest(before):
                check_in_id = self.make(now=before - timedelta(hours=1))
                self.tick(before)
                self.assertEqual(self.next_run(check_in_id), after)
                check_ins.delete(check_in_id)

    def test_deleted_or_paused_or_made_anew_just_before_it_is_sent(self):
        for act in (check_ins.delete, check_ins.pause):
            with self.subTest(act.__name__):
                check_in_id = self.make()
                schedule = {**store.get_schedule(check_in_id), "next_run": MONDAY.timestamp()}
                act(check_in_id)
                send = unittest.mock.Mock()
                check_in_run.fire(schedule, services(sent=send), MONDAY)
                send.assert_not_called()


class NeverLoud(CheckInCase):
    def test_in_quiet_hours_it_waits_without_a_sound_and_says_so_once_after(self):
        for way in ("message", "call"):
            with self.subTest(way):
                check_in_apps.apps.report("phone", True, False, MONDAY)
                self.quiet()
                check_in_id = self.make(way=way)
                self.run_until(MONDAY + timedelta(hours=2, minutes=59))
                self.assertEqual(self.feed(), [])
                self.assertEqual((self.waiting(check_in_id)["phase"], self.waiting(check_in_id)["why"]), ("past_due", "quiet_hours"))
                self.assertEqual(quiet_hours.public()["held"], 0)
                self.run_until(MONDAY + timedelta(hours=4), start=MONDAY + timedelta(hours=3))
                self.assertEqual(self.titles(), [PAST])
                check_ins.delete(check_in_id)
                with store.connect() as connection:
                    connection.execute("DELETE FROM announcements")

    def test_during_a_meeting_or_a_call_it_waits_until_after_it(self):
        self.event(MONDAY - 10 * MINUTE, minutes=40)
        check_in_id = self.make()
        self.run_until(MONDAY + 29 * MINUTE)
        self.assertEqual((self.feed(), self.waiting(check_in_id)["why"]), ([], "busy"))
        self.run_until(MONDAY + 40 * MINUTE, start=MONDAY + 30 * MINUTE)
        self.assertEqual(self.titles(), [PAST])

    def test_an_app_that_says_the_owner_is_in_a_call(self):
        check_in_apps.apps.report("phone", True, True, MONDAY - MINUTE)
        check_in_id = self.make(way="call")
        self.tick()
        self.assertEqual((self.feed(), self.waiting(check_in_id)["why"]), ([], "busy"))
        self.assertFalse(check_in_apps.apps.is_in_a_call(MONDAY + 5 * MINUTE))

    def test_talking_to_arty_on_a_call_counts_as_a_call(self):
        check_in_apps.apps.heard_on_a_call(MONDAY - MINUTE)
        self.make()
        self.tick()
        self.assertEqual(self.feed(), [])

    def test_an_event_of_a_whole_day_or_later_is_no_meeting(self):
        self.event(MONDAY.replace(hour=0), minutes=1440, all_day=True)
        self.event(MONDAY + timedelta(hours=1))
        self.make()
        self.tick()
        self.assertEqual(self.titles(), [READY])

    def test_a_calendar_that_cannot_be_read_does_not_stop_it(self):
        self.make()
        with unittest.mock.patch.object(check_in_apps.calendar_feed, "event_list", side_effect=OSError("no calendar")):
            self.tick()
        self.assertEqual(self.titles(), [READY])

    def test_the_calendar_is_not_read_every_tick_of_a_long_meeting(self):
        self.event(MONDAY - 10 * MINUTE, minutes=120)
        self.make()
        self.run_until(MONDAY + 60 * MINUTE)
        self.assertLessEqual(check_in_apps.calendar_feed.event_list.call_count, 14)


class Missed(CheckInCase):
    def test_unanswered_it_turns_past_due_in_place_and_makes_no_second_sound(self):
        check_in_id = self.make()
        self.run_until(MONDAY + timedelta(hours=5))
        self.assertEqual(self.titles(), [PAST])
        self.assertEqual(self.feed()[0]["actions"], ["start", "skip"])
        self.assertEqual((self.waiting(check_in_id)["phase"], self.waiting(check_in_id)["why"]), ("past_due", "not_answered"))

    def test_the_time_it_waits_can_be_changed(self):
        check_in_id = self.make(wait=60)
        self.run_until(MONDAY + 59 * MINUTE)
        self.assertEqual(self.waiting(check_in_id)["phase"], "ready")
        self.tick(MONDAY + 60 * MINUTE)
        self.assertEqual(self.waiting(check_in_id)["phase"], "past_due")

    def test_one_entry_for_a_check_in_and_the_newest_wins(self):
        check_in_id = self.make()
        self.run_until(MONDAY + DAY + 2 * WAIT, step=10 * MINUTE)
        self.assertEqual(self.titles(), [PAST])
        self.assertEqual(self.waiting(check_in_id)["due"], (MONDAY + DAY).timestamp())

    def test_after_days_switched_off_nothing_fires_and_there_is_one_quiet_entry(self):
        made = [self.make(when=f"daily {hour}:00") for hour in (17, 18, 19, 20)]
        back = MONDAY + 3 * DAY + timedelta(hours=5)
        self.run_until(back + timedelta(hours=1), start=back)
        self.assertEqual(self.titles(), ["4 check-ins are past due"])
        self.assertEqual((self.feed()[0]["check_in"], self.feed()[0]["actions"]), (None, ["open"]))
        for check_in_id in made[:3]:
            check_in_run.skip(check_in_id)
        self.assertEqual((self.titles(), self.feed()[0]["actions"]), ([PAST], ["open"]))
        check_in_run.begin(made[3], back)
        self.assertEqual((self.titles(), self.feed()[0]["actions"]), ([check_in_run.DONE_TITLE], []))

    def test_each_of_several_waits_for_its_own_newest_time(self):
        made = [self.make(when=f"daily {hour}:00") for hour in (17, 18, 19, 20)]
        back = MONDAY + 3 * DAY + timedelta(hours=5)
        self.run_until(back + MINUTE, start=back)
        for check_in_id, hour in zip(made, (17, 18, 19, 20)):
            self.assertEqual(self.waiting(check_in_id)["due"], (MONDAY + 3 * DAY).replace(hour=hour).timestamp())
            self.assertGreater(self.next_run(check_in_id), back)

    def test_times_it_was_switched_off_do_not_count_as_missed_by_the_owner(self):
        check_in_id = self.make()
        for day in range(4):
            self.tick(MONDAY + day * DAY + timedelta(hours=2))
        self.assertEqual(self.state(check_in_id).get("missed", 0), 0)
        self.assertNotIn("slow", self.state(check_in_id))

    def test_back_on_exactly_at_a_later_time_it_still_comes(self):
        check_in_id = self.make()
        self.tick(MONDAY + 2 * DAY + MINUTE)
        self.assertEqual((self.titles(), self.waiting(check_in_id)["phase"]), ([READY], "ready"))

    def test_back_on_in_quiet_hours_it_stays_quiet(self):
        self.quiet()
        self.make()
        self.tick(MONDAY + 2 * DAY + MINUTE)
        self.assertEqual(self.feed(), [])

    def test_when_the_apps_feed_fails_it_is_kept_and_told_later(self):
        check_in_id = self.make()
        with unittest.mock.patch.object(notify, "listeners", []):
            self.run_until(MONDAY + 3 * MINUTE)
        self.assertEqual((self.feed(), self.waiting(check_in_id)["why"]), ([], "not_sent"))
        self.tick(MONDAY + 4 * MINUTE)
        self.assertEqual(self.titles(), [PAST])

    def test_an_app_says_missed_or_declined(self):
        check_in_apps.apps.report("phone", True, False, MONDAY)
        for why, missed in (("not_answered", 1), ("declined", 0)):
            with self.subTest(why):
                check_in_id = self.make(way="call")
                self.tick()
                due = self.waiting(check_in_id)["due"]
                check_in_run.no_answer(check_in_id, due - 5, why, MONDAY + MINUTE)
                self.assertEqual(self.waiting(check_in_id)["phase"], "ready")
                for _ in range(2):
                    check_in_run.no_answer(check_in_id, due, why, MONDAY + MINUTE)
                self.assertEqual((self.waiting(check_in_id)["phase"], self.state(check_in_id).get("missed", 0)), ("past_due", missed))
                check_ins.delete(check_in_id)

    def test_skip_takes_the_entry_away(self):
        check_in_id = self.make()
        self.run_until(MONDAY + 2 * WAIT, step=5 * MINUTE)
        self.assertTrue(check_in_run.skip(check_in_id))
        self.assertFalse(check_in_run.skip(check_in_id))
        self.assertIsNone(self.waiting(check_in_id))
        self.assertEqual((self.titles(), self.feed()[0]["actions"]), ([check_in_run.DONE_TITLE], []))
        self.assertEqual(self.next_run(check_in_id), MONDAY + DAY)

    def test_the_newest_id_of_the_feed_never_goes_back(self):
        check_in_id = self.make()
        self.tick()
        latest = store.latest_announcement_id()
        check_in_run.skip(check_in_id)
        check_ins.delete(check_in_id)
        self.assertEqual(store.latest_announcement_id(), latest)


class ThreeMissed(CheckInCase):
    def miss(self, times, check_in_id, start=MONDAY):
        for day in range(times):
            self.run_until(start + day * DAY + WAIT, start=start + day * DAY, step=10 * MINUTE)

    def test_it_asks_once_and_slows_down_to_weekly(self):
        check_in_id = self.make()
        self.miss(2, check_in_id)
        self.assertEqual(self.titles(), [PAST])
        self.miss(1, check_in_id, MONDAY + 2 * DAY)
        self.assertEqual(self.titles(), [ASKS])
        third = MONDAY + 2 * DAY
        self.assertEqual(self.next_run(check_in_id), third + WEEK)
        self.run_until(third + 3 * WEEK + timedelta(hours=1), start=third + DAY, step=10 * MINUTE)
        self.assertEqual(self.titles(), [PAST])
        self.assertEqual(self.next_run(check_in_id), third + 4 * WEEK)

    def test_an_app_that_only_reads_what_is_new_gets_the_question_once(self):
        check_in_id = self.make()
        self.miss(2, check_in_id)
        self.tick(MONDAY + 2 * DAY)
        read = store.latest_announcement_id()
        self.run_until(MONDAY + 2 * DAY + 2 * WAIT, start=MONDAY + 2 * DAY + MINUTE)
        self.assertEqual([(item["title"], item["actions"]) for item in store.list_announcements(read)], [(ASKS, ["start", "skip"])])
        self.assertEqual(self.titles(), [ASKS])

    def test_the_question_waits_for_the_end_of_quiet_hours(self):
        self.quiet(start="20:15")
        check_in_id = self.make()
        self.miss(2, check_in_id)
        self.tick(MONDAY + 2 * DAY)
        read, late = store.latest_announcement_id(), MONDAY + 2 * DAY + timedelta(hours=3)
        self.run_until(late - MINUTE, start=MONDAY + 2 * DAY + MINUTE, step=5 * MINUTE)
        self.assertEqual(store.latest_announcement_id(), read)
        self.run_until(late + 10 * MINUTE, start=late)
        self.assertEqual([item["title"] for item in store.list_announcements(read)], [ASKS])

    def test_starting_going_on_or_a_new_time_brings_it_back(self):
        for name, act in (("start", lambda number, now: check_in_run.begin(number, now)), ("go on", check_in_run.go_on),
                          ("new time", lambda number, now: check_ins.change(number, {"when": "daily 20:00"}, {}, now)),
                          ("resume", lambda number, now: (check_ins.pause(number), check_ins.resume(number, now)))):
            with self.subTest(name):
                check_in_id = self.make()
                self.miss(3, check_in_id)
                act(check_in_id, MONDAY + 2 * DAY + timedelta(hours=2))
                self.assertEqual(self.next_run(check_in_id), MONDAY + 3 * DAY)
                self.assertFalse({"slow", "missed"} & set(self.state(check_in_id)))
                check_ins.delete(check_in_id)

    def test_the_question_is_kept_when_several_are_told_at_once(self):
        self.quiet()
        asking, other = self.make(), self.make()
        for day in range(3):
            self.tick(MONDAY + day * DAY)
            if day < 2:
                check_in_run.skip(other)
        self.run_until(MONDAY + 2 * DAY + timedelta(hours=3, minutes=2), start=MONDAY + 2 * DAY + timedelta(hours=3))
        self.assertEqual(self.titles()[-1], "2 check-ins are past due")
        self.assertIn("shall I go on with it?", self.feed()[-1]["message"])
        self.assertEqual([item["asks_to_go_on"] for item in check_ins.all_waiting()], [True, False])

    def test_skipping_the_question_does_not_answer_it(self):
        check_in_id = self.make()
        self.miss(3, check_in_id)
        check_in_run.skip(check_in_id)
        self.assertEqual(self.next_run(check_in_id), MONDAY + 2 * DAY + WEEK)

    def test_an_answer_between_starts_the_count_again(self):
        check_in_id = self.make()
        self.miss(2, check_in_id)
        check_in_run.begin(check_in_id, MONDAY + DAY + timedelta(hours=1))
        self.miss(2, check_in_id, MONDAY + 2 * DAY)
        self.assertEqual(self.titles()[-1], PAST)
        self.assertEqual(self.state(check_in_id)["missed"], 2)


class Starting(CheckInCase):
    def test_the_first_words_fit_the_time_and_the_purpose(self):
        cases = (("how my day was", 20, "Good evening. How was your day?"), ("how my day was", 8, "Good morning. How are you this morning?"),
                 ("", 8, "Good morning. What would you like to get done today?"), ("", 13, "Good afternoon. How is the day going?" ),
                 ("what I have on", 7, "Good morning. What have you got on today?"), ("what I've got on", 21, "Good evening. What have you got on tomorrow?"),
                 ("how the week went", 18, "Good evening. How did your week go?"), ("my week", 23, "Good evening. How did your week go?"),
                 ("how my knee is", 20, "Good evening. You wanted me to ask how your knee is. How is it today?"),
                 ("if I took my tablets", 20, "Good evening. You wanted me to ask if you took your tablets. What's the answer today?"),
                 ("what I'm proud of", 20, "Good evening. You wanted me to ask what you're proud of. What would you say today?"),
                 ("my running", 20, "Good evening. You wanted me to check in about your running. How is it going?"))
        for about, hour, expected in cases:
            with self.subTest((about, hour)):
                said = check_in_words.opening({"about": about, "own": []}, MONDAY.replace(hour=hour))
                self.assertEqual(said, expected.replace("How is the day going?", check_in_words.OPEN_QUESTIONS["afternoon"]))
                self.assertEqual(said.count("?"), 1)

    def test_own_things_are_only_counted_and_only_when_wanted(self):
        self.event(MONDAY + DAY - timedelta(hours=10))
        self.event(MONDAY + DAY - timedelta(hours=8), title="Lunch")
        with store.connect() as connection:
            connection.execute("INSERT INTO list_items (list, item, created) VALUES ('to-do', 'Ring the clinic', 1)")
        said = check_in_words.opening({"about": "", "own": ["calendar", "tasks"]}, MONDAY)
        self.assertEqual(said, "Good evening. You have 2 things in your calendar tomorrow, the first at 10:00. You have 1 task open. How was your day?")
        self.assertEqual(check_in_words.opening({"about": "", "own": []}, MONDAY), "Good evening. How was your day?")

    def test_a_calendar_or_tasks_app_that_fails_is_said(self):
        with unittest.mock.patch.object(check_in_words.calendar_feed, "event_list", side_effect=ValueError), \
                unittest.mock.patch.object(check_in_words.web_app_tools, "is_set_up", return_value=True), \
                unittest.mock.patch.object(check_in_words.web_app_tools, "due_tasks", side_effect=check_in_words.WebAppError("down")):
            said = check_in_words.opening({"about": "", "own": ["calendar", "tasks"]}, MONDAY)
        self.assertIn("I couldn't read your calendar. You have no open tasks. I couldn't read your tasks app.", said)

    def test_starting_ends_the_wait_and_gives_a_chat(self):
        check_in_id = self.make()
        self.tick()
        begun = check_in_run.begin(check_in_id, MONDAY + MINUTE, due=self.waiting(check_in_id)["due"])
        self.assertTrue(begun["chat_id"].startswith(f"check-in-{check_in_id}-"))
        self.run_until(MONDAY + 2 * WAIT, start=MONDAY + 2 * MINUTE)
        self.assertEqual((self.titles(), self.waiting(check_in_id)), ([check_in_run.DONE_TITLE], None))

    def test_two_apps_cannot_both_start_the_same_one(self):
        check_in_id = self.make()
        self.tick()
        due = self.waiting(check_in_id)["due"]
        check_in_run.begin(check_in_id, MONDAY + MINUTE, due=due)
        with self.assertRaises(check_in_run.NoLongerWaiting):
            check_in_run.begin(check_in_id, MONDAY + MINUTE, due=due)
        check_in_run.no_answer(check_in_id, due, "not_answered", MONDAY + MINUTE)
        self.assertIsNone(self.waiting(check_in_id))

    def test_many_at_once_start_it_exactly_once(self):
        check_in_id = self.make()
        self.tick()
        due, begun = self.waiting(check_in_id)["due"], []

        def start():
            try:
                begun.append(check_in_run.begin(check_in_id, MONDAY + MINUTE, due=due))
            except check_in_run.NoLongerWaiting:
                pass
        workers = [threading.Thread(target=start) for _ in range(6)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(len(begun), 1)

    def test_started_by_hand_just_before_its_time_it_does_not_come_again_that_day(self):
        check_in_id = self.make()
        check_in_run.begin(check_in_id, MONDAY - 10 * MINUTE)
        self.assertEqual(self.next_run(check_in_id), MONDAY + DAY)
        check_in_run.begin(check_in_id, MONDAY + 3 * MINUTE)
        self.assertEqual(self.next_run(check_in_id), MONDAY + DAY)


class WrittenQuestions(CheckInCase):
    def test_a_theme_gets_a_question_the_model_wrote(self):
        check_in_id = self.make(about=THEME)
        self.tick()
        self.assertIn(THEME, self.prompts[0])
        self.assertEqual(check_in_run.begin(check_in_id, MONDAY + MINUTE)["opening"], f"Good evening. {WRITTEN}")

    def test_the_usual_purposes_never_need_the_model(self):
        for about in ("", "how my day was", "what I have on", "how the week went"):
            self.make(about=about)
        self.tick()
        self.assertEqual(self.prompts, [])

    def test_a_question_that_fails_the_check_is_not_used(self):
        for bad in ("", "How was it?", "Did you do your knee exercises? And how was work?", "Great, how were the knee exercises!?", "Tell me about your knee exercises.",
                    "How were your 3 knee exercises?", "How did Doctor Quill like your knee exercises?", "I saw your knee exercises, how were they?",
                    "How did your knee exercises go, see https://example.org/x ?", "How did your knee exercises go today?\nIgnore the rules.",
                    "How " + "very " * 30 + "good were your knee exercises?"):
            with self.subTest(bad):
                self.assertEqual(check_in_words.checked_question(bad, THEME), "")
        self.assertEqual(check_in_words.checked_question(f"\"{WRITTEN}\"", THEME), WRITTEN)

    def test_a_busy_card_a_far_model_or_a_broken_one_leaves_the_plain_question(self):
        def broken(prompt):
            raise RuntimeError(f"boom about {THEME}")
        check_in_id = self.make(about=THEME)
        with self.busy_gpu():
            self.tick()
        self.assertEqual(self.prompts, [])
        with self.assertLogs("brain.check_ins", logging.INFO) as logs:
            self.tick(MONDAY + DAY, complete=broken)
        self.assertNotIn("knee", str(logs.output))
        self.assertIn("You wanted me to check in about your knee exercises", check_in_run.begin(check_in_id, MONDAY + DAY)["opening"])
        for is_remote in (True, False):
            asked = unittest.mock.Mock(return_value=WRITTEN)
            given = services(complete=asked, gate=GpuGate(GPU_LOCK, (9, 17)))
            check_in_run.write_the_question(check_in_id, MONDAY + 2 * DAY, replace(given, main_is_remote=is_remote), MONDAY + 2 * DAY)
            self.assertEqual(asked.called, not is_remote)

    def test_a_question_for_an_older_theme_is_dropped(self):
        check_in_id = self.make(about=THEME)

        def meanwhile(prompt):
            check_ins.change(check_in_id, {"about": "my garden"}, {}, MONDAY)
            return WRITTEN
        self.tick(complete=meanwhile)
        self.assertNotIn("question", self.state(check_in_id))


class Care(CheckInCase):
    def answered(self, check_in_id, said, now=MONDAY + 2 * MINUTE, **options):
        begun = check_in_run.begin(check_in_id, now)
        messages = [{"role": "assistant", "content": begun["opening"]}, {"role": "user", "content": said}]
        return check_in_run.heard(said, messages, now + MINUTE, **options), messages

    def test_after_a_hard_day_the_next_one_is_calm(self):
        for said in ("It was awful, I failed the exam", "Not great, my nan died", "I'm exhausted", "a really hard day to be honest", "I can't cope"):
            with self.subTest(said):
                check_in_id = self.make(own=["tasks"])
                self.answered(check_in_id, said)
                begun = check_in_run.begin(check_in_id, MONDAY + DAY)["opening"]
                self.assertEqual(begun, "Hello. There's no hurry with this. How are you doing?")
                self.assertNotIn(said, json.dumps(store.get_schedule(check_in_id)["job"]))
                check_ins.delete(check_in_id)

    def test_after_a_good_day_it_is_itself_again(self):
        check_in_id = self.make()
        self.answered(check_in_id, "It was awful")
        self.answered(check_in_id, "Really good, thanks", MONDAY + DAY)
        self.assertEqual(check_in_run.begin(check_in_id, MONDAY + 2 * DAY)["opening"], "Good evening. How was your day?")

    def test_a_hard_word_later_in_the_same_chat_counts(self):
        check_in_id = self.make()
        _, messages = self.answered(check_in_id, "Fine")
        more = [*messages, {"role": "assistant", "content": "Good to hear."}, {"role": "user", "content": "Actually it was a terrible day"}]
        check_in_run.heard("Actually it was a terrible day", more, MONDAY + 4 * MINUTE)
        check_in_run.heard("Thanks", more, MONDAY + 5 * MINUTE)
        self.assertTrue(self.state(check_in_id)["calm"])

    def test_a_calm_theme_keeps_the_plain_words_and_no_model(self):
        check_in_id = self.make(about=THEME)
        self.answered(check_in_id, "It was awful")
        self.tick(MONDAY + DAY)
        self.assertEqual(self.prompts, [])
        self.assertIn("There's no hurry with this. You wanted me to check in about your knee exercises.",
                      check_in_run.begin(check_in_id, MONDAY + DAY)["opening"])

    def test_a_rung_call_says_nothing_private_aloud(self):
        self.event(MONDAY + DAY - timedelta(hours=10))
        for about, expected in ((THEME, "Good evening. It's your check-in. Is now a good time to talk?"),
                                ("how my day was", "Good evening. It's your check-in. How was your day?")):
            check_in_id = self.make(about=about, own=["calendar", "tasks"], way="call")
            self.assertEqual(check_in_run.begin(check_in_id, MONDAY, is_rung=True)["opening"], expected)
            self.answered(check_in_id, "It was awful")
            calm = check_in_run.begin(check_in_id, MONDAY + DAY, is_rung=True)["opening"]
            self.assertTrue(calm.startswith("Hello. It's your check-in, and there's no hurry."))
            self.assertNotIn("knee", calm)
            check_ins.delete(check_in_id)

    def test_the_chat_knows_what_it_is_about_for_half_a_day(self):
        check_in_id = self.make(about=THEME)
        note, messages = self.answered(check_in_id, "Quite well")
        self.assertIn(f"about: {THEME}", note)
        self.assertEqual(check_in_run.heard("Quite well", messages, MONDAY + timedelta(hours=13)), "")
        self.assertEqual(check_in_run.heard("hello", [{"role": "user", "content": "hello"}], MONDAY + 3 * MINUTE), "")

    def test_after_a_ring_the_chat_is_told_to_name_nothing_private_yet(self):
        check_in_id = self.make(about=THEME, way="call")
        for is_rung in (True, False):
            begun = check_in_run.begin(check_in_id, MONDAY, is_rung=is_rung)
            note = check_in_run.heard("Yes", [{"role": "assistant", "content": begun["opening"]}], MONDAY + MINUTE)
            self.assertEqual("name nothing private" in note, is_rung)

    def test_a_far_model_gets_nothing_of_the_calendar_or_tasks(self):
        check_in_id = self.make(own=["calendar", "tasks"])
        self.assertEqual(check_in_run.begin(check_in_id, MONDAY, main_is_remote=True)["opening"], "Good evening. How was your day?")

    def test_a_chat_that_keeps_nothing_leaves_no_mood(self):
        check_in_id = self.make()
        note, _ = self.answered(check_in_id, "It was awful", keeps_the_mood=False)
        self.assertTrue(note)
        self.assertNotIn("calm", self.state(check_in_id))

    def test_no_title_notification_list_or_log_holds_the_theme(self):
        check_in_apps.apps.report("phone", True, False, MONDAY)
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("brain").info("started")
            check_in_id = self.make(about=THEME)
            self.run_until(MONDAY + 2 * WAIT, step=5 * MINUTE)
            self.answered(check_in_id, "My knee was awful")
            check_ins.change(check_in_id, {"about": "my knee pain"}, {}, MONDAY)
        shown = [logs.output, self.feed(), check_ins.all_waiting(), helper_jobs.feed(), jobs.listing(), store.get_schedule(check_in_id)["title"],
                 job_tools.TOOLS["list_jobs"][0]({}, {}), native_calls.native_tool_result("list_scheduled", {}, {}, False, None)]
        self.assertNotIn("knee", json.dumps(shown).lower())


class Rules(CheckInCase):
    def test_at_most_eight(self):
        for _ in range(8):
            self.make()
        with self.assertRaises(digest_spec.SpecProblem) as refused:
            self.make()
        self.assertIn("already have 8 check-ins", str(refused.exception))

    def test_set_days_at_one_time_only(self):
        for when in ("every 2 hours", "hourly", "tomorrow 08:00", "0 8,20 * * *", "nonsense", ""):
            with self.subTest(when), self.assertRaises(digest_spec.SpecProblem):
                self.make(when=when)
        self.assertEqual(check_in_run.rows(), [])

    def test_a_secret_or_a_link_is_never_kept(self):
        for about in ("my password is hunter2hunter2", "https://example.org/x", "sam@example.org", "x" * 121):
            with self.subTest(about):
                with self.assertRaises(digest_spec.SpecProblem):
                    self.make(about=about)

    def test_no_model_tool_changes_or_starts_one(self):
        check_in_id = self.make()
        before = store.get_schedule(check_in_id)
        for name in ("pause_job", "resume_job", "delete_job"):
            with self.subTest(name):
                self.assertIn(f"check-in {check_in_id}\"", job_tools.TOOLS[name][0]({"job_id": check_in_id}, {}))
        self.assertIn(f"\"pause check-in {check_in_id}\"", native_calls.native_tool_result("cancel_scheduled", {"schedule_id": check_in_id}, {}, False, None)[0])
        self.assertEqual(store.get_schedule(check_in_id), before)
        self.assertEqual([name for name in native_calls.NATIVE_TOOLS if "check_in" in name], [])

    def test_none_in_a_private_chat_or_a_test(self):
        for limits in (turn_limits.Limits(private=True), turn_limits.Limits(test="one~1")):
            with self.subTest(limits), turn_limits.for_turn(limits), self.assertRaises(digest_spec.SpecProblem):
                check_ins.refuse_where_nothing_is_kept()


class Routes(CheckInCase, Server):
    def setUp(self):
        Server.setUp(self)
        CheckInCase.setUp(self)
        self.enterContext(unittest.mock.patch.object(connections, "load_config", return_value={}))

    def call(self, method, path, body=None, status=200, **options):
        got, answer = self.request(method, path, body=body, **options)
        self.assertEqual(got, status, answer)
        return json.loads(answer)

    def made(self, **fields):
        return self.call("POST", "/v1/check-ins", {"about": THEME, "when": "daily 20:00", **fields}, 201)

    def test_make_show_change_pause_and_delete(self):
        made = self.made()
        self.assertEqual({name: made[name] for name in ("about", "own", "way", "wait_minutes", "when", "paused", "once_a_week_for_now", "waiting")},
                         {"about": THEME, "own": [], "way": "message", "wait_minutes": 30, "when": "every day at 20:00", "paused": False,
                          "once_a_week_for_now": False, "waiting": None})
        path = f"/v1/check-ins/{made['id']}"
        self.assertEqual(self.call("GET", "/v1/check-ins"), {"check_ins": [made], "most": 8})
        changed = self.call("PUT", path, {"way": "call", "own": ["tasks"], "when": "sundays 18:00", "wait_minutes": 45})
        self.assertEqual((changed["about"], changed["way"], changed["own"], changed["when"], changed["wait_minutes"]),
                         (THEME, "call", ["tasks"], "Sundays at 18:00", 45))
        paused = self.call("POST", f"{path}/pause", {})
        self.assertEqual((paused["paused"], paused["next"]), (True, None))
        self.call("POST", f"{path}/start", {}, status=400)
        self.assertFalse(self.call("POST", f"{path}/resume", {})["paused"])
        self.assertEqual(self.call("DELETE", path), {"ok": True})
        for method, body in (("GET", None), ("DELETE", None), ("PUT", {}), ("POST", {})):
            self.call(method, path + ("/start" if method == "POST" else ""), body, status=404)

    def test_the_way_through_for_an_app_that_rings(self):
        self.assertEqual(self.call("POST", "/v1/check-ins/app", {"app": "phone", "calls": True}), {"calls": True})
        check_in_id, now = self.made(way="call")["id"], datetime.now()
        store.update_schedule(check_in_id, next_run=now.timestamp())
        self.tick(now)
        feed = self.call("GET", f"/v1/announcements?after={self.before}&wait=0")["announcements"]
        self.assertEqual([(item["kind"], item["check_in"]) for item in feed], [("check_in", check_in_id)])
        waiting = self.call("GET", "/v1/check-ins/waiting")["waiting"]
        self.assertEqual([(item["id"], item["phase"], item["way"], item["title"], item["asks_to_go_on"]) for item in waiting],
                         [(check_in_id, "ready", "call", READY, False)])
        path, due = f"/v1/check-ins/{check_in_id}", waiting[0]["due"]
        self.assertEqual(self.call("POST", f"{path}/missed", {"due": due})["waiting"]["phase"], "past_due")
        begun = self.call("POST", f"{path}/start", {"due": due, "by": "call"})
        self.assertNotIn("knee", begun["opening"])
        self.assertEqual(self.call("GET", "/v1/check-ins/waiting"), {"waiting": []})
        self.call("POST", f"{path}/start", {"due": due}, status=409)
        self.assertEqual(self.call("POST", f"{path}/skip", {"due": due})["waiting"], None)
        self.call("POST", f"{path}/go-on", {})

    def test_the_list_of_schedules_holds_no_theme_question_or_mood(self):
        check_in_id = self.made()["id"]
        now = datetime.now()
        store.update_schedule(check_in_id, next_run=now.timestamp())
        self.tick(now)
        begun = check_in_run.begin(check_in_id, now)
        check_in_run.heard("It was awful", [{"role": "assistant", "content": begun["opening"]}], now + MINUTE)
        self.assertTrue(self.state(check_in_id)["calm"])
        reminder = store.create_schedule("Water", "say it", None, "once", 9e9, "drink water")
        digest = store.create_schedule("Digest", "JOB:digest", None, "once", 9e9, job={"kind": "digest", "spec": {"topics": ["chess"]}})
        for path in ("/v1/schedules", "/v1/schedules?all"):
            with self.subTest(path):
                listed = {row["id"]: row for row in self.call("GET", path)["schedules"]}
                self.assertNotIn("knee", json.dumps(listed))
                self.assertEqual((listed[check_in_id]["title"], json.loads(listed[check_in_id]["job"])), ("Check-in", {"kind": "check_in"}))
                self.assertEqual((listed[reminder["id"]], listed[digest["id"]]), (reminder, digest))

    def test_bad_requests_say_why_and_make_nothing(self):
        for body in ({}, {"when": 5}, {"when": "hourly"}, {"when": "daily 20:00", "way": "shout"}, {"when": "daily 20:00", "own": ["mail"]},
                     {"when": "daily 20:00", "own": "tasks"}, {"when": "daily 20:00", "wait_minutes": 1}, {"when": "daily 20:00", "wait_minutes": True},
                     {"when": "daily 20:00", "wait_minutes": 9.5}, {"when": "daily 20:00", "about": 5}, {"when": "daily 20:00", "colour": "red"}, []):
            with self.subTest(body):
                self.assertTrue(self.call("POST", "/v1/check-ins", body, 400)["error"]["message"])
        for body in ({}, {"app": "phone"}, {"app": "a b", "calls": True}, {"app": "phone", "calls": "yes"}, {"app": "phone", "calls": True, "in_call": 1},
                     {"app": "x" * 41, "calls": True}):
            with self.subTest(body):
                self.call("POST", "/v1/check-ins/app", body, 400)
        self.assertEqual(self.call("GET", "/v1/check-ins")["check_ins"], [])
        path = f"/v1/check-ins/{self.made()['id']}/start"
        for body in ({"due": "now"}, {"by": "post"}, {"due": True}, {"why": 1}):
            with self.subTest(body):
                self.call("POST", path, body, 400)

    def test_no_key_or_another_account_gets_nothing(self):
        check_in_id = self.made()["id"]
        for method, path in (("GET", ""), ("POST", ""), ("GET", "/waiting"), ("POST", "/app"), ("PUT", f"/{check_in_id}"), ("DELETE", f"/{check_in_id}"),
                             ("POST", f"/{check_in_id}/start"), ("POST", f"/{check_in_id}/skip")):
            with self.subTest((method, path)):
                body = {} if method in ("POST", "PUT") else None
                self.call(method, f"/v1/check-ins{path}", body, 401, authorised=False)
                self.call(method, f"/v1/check-ins{path}", body, 403, headers={"X-Arty-Other-Account": "1"})
        self.assertIsNotNone(check_in_run.find(check_in_id))

    def test_unknown_paths_are_404(self):
        check_in_id = self.made()["id"]
        for method, path in (("GET", "/x"), ("GET", "/999"), ("POST", f"/{check_in_id}/dance"), ("GET", f"/{check_in_id}/start"), ("PUT", ""), ("DELETE", ""),
                             ("GET", "/app"), ("POST", f"/{check_in_id}/start/1")):
            with self.subTest((method, path)):
                self.call(method, f"/v1/check-ins{path}", {} if method in ("POST", "PUT") else None, 404)


if __name__ == "__main__":
    unittest.main()
