import json
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-resumed-dates-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

from test_later_queue import FixedBusy  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import gpu_wait  # noqa: E402
import later_queue  # noqa: E402
import notify  # noqa: E402
import scheduler  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402

DAY = 24 * 3600
THREE_DAYS = 3 * DAY
BOOKING = "Book a table at Luigi's for tomorrow at 7pm"
BOOKING_OFFER = "Shall I book Luigi's for tomorrow at 7pm?"
MODEL_REPLY = "Sure, done."
CONTEXT = "CONTEXT"
LONDON = ZoneInfo("Europe/London")
KEPT_THREE_DAYS = {"later_queue": {"expire_hours": 72}}
REAL_SEND = notify.send
DAILY_AT_EIGHT = "0 8 * * *"


def timed(role, content, sent):
    return {"role": role, "content": content, "time": sent}


def user_messages(body):
    return [message["content"] for message in body["messages"] if message["role"] == "user"]


class TurnCase(unittest.TestCase):
    def setUp(self):
        offline_turns(self)
        store.init()
        later_queue.init()
        for target, name, value in ((gpu_wait, "busy_check", FixedBusy(None)), (gpu_wait, "reply_times", gpu_wait.ReplyTimes()),
                                    (agent_loop, "current_context", unittest.mock.Mock(return_value=CONTEXT))):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def turn(self, conversation):
        engine = TimedEngine(answer(MODEL_REPLY), answer(MODEL_REPLY))
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine):
            reply, tools, _, _ = brain.run_turn([dict(message) for message in conversation])
        return reply, tools, engine


class ResumedChats(TurnCase):
    def booking_chat(self, asked_at, now):
        return [timed("user", BOOKING, asked_at), timed("assistant", BOOKING_OFFER, asked_at + 5), timed("user", "yes", now)]

    def test_a_yes_days_after_a_dated_offer_asks_to_reschedule_and_does_nothing(self):
        now = time.time()
        reply, tools, engine = self.turn(self.booking_chat(now - THREE_DAYS, now))
        self.assertEqual(engine.bodies, [])
        self.assertIn("has passed", reply)
        self.assertIn("Do you still want it?", reply)
        self.assertIn("tomorrow at 7pm", reply)
        self.assertEqual(tools, ["stale_date"])

    def test_the_reschedule_question_names_the_day_it_was_for(self):
        now = time.time()
        asked = now - THREE_DAYS
        reply, _, _ = self.turn(self.booking_chat(asked, now))
        meant = datetime.fromtimestamp(asked + DAY, LONDON)
        self.assertIn(f"{meant:%A} {meant.day} {meant:%B}, 19:00", reply)

    def test_a_yes_within_minutes_goes_to_the_model_as_before(self):
        now = time.time()
        reply, tools, engine = self.turn(self.booking_chat(now - 60, now))
        self.assertEqual(len(engine.bodies), 1)
        self.assertNotEqual(tools, ["stale_date"])

    def test_a_resumed_dated_chat_tells_the_model_when_each_date_was_said(self):
        now = time.time()
        conversation = [timed("user", BOOKING, now - THREE_DAYS), timed("assistant", "Which Luigi's do you mean?", now - THREE_DAYS),
                        timed("user", "the one on King Street", now)]
        _, _, engine = self.turn(conversation)
        latest = user_messages(engine.bodies[0])[-1]
        sent = datetime.fromtimestamp(now - THREE_DAYS, LONDON)
        self.assertIn(f"\"tomorrow at 7pm\" in a message sent {sent:%a} {sent.day} {sent:%b %H:%M}", latest)
        self.assertIn(": passed.", latest)
        self.assertIn("ask whether to reschedule", latest)
        self.assertIn("without remarking on the time between messages or welcoming the user back", latest)

    def test_an_undated_chat_reaches_the_model_exactly_as_it_did_without_times(self):
        now = time.time()
        words = [("user", "what's a good name for a cat?"), ("assistant", "How about Miso?"), ("user", "and for a dog?")]
        sent_at = (now - THREE_DAYS, now - THREE_DAYS + 5, now)
        _, _, with_times = self.turn([timed(role, text, sent) for (role, text), sent in zip(words, sent_at)])
        _, _, without = self.turn([{"role": role, "content": text} for role, text in words])
        self.assertEqual(json.dumps(with_times.bodies, sort_keys=True), json.dumps(without.bodies, sort_keys=True))

    def test_message_times_never_reach_the_model(self):
        now = time.time()
        conversation = [timed("user", BOOKING, now - THREE_DAYS), timed("assistant", "Which Luigi's do you mean?", now - THREE_DAYS),
                        timed("user", "the one on King Street", now)]
        _, _, engine = self.turn(conversation)
        self.assertFalse(any("time" in message for message in engine.bodies[0]["messages"]))


class QueuedQuestions(TurnCase):
    def setUp(self):
        super().setUp()
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM later")

    def test_a_question_answered_on_a_later_day_carries_when_it_was_asked(self):
        question = "help me plan what to pack for tomorrow's trip to the coast"
        item, _ = later_queue.add({}, question, [], "android")
        asked = time.time() - 2 * DAY
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE later SET created = ? WHERE id = ?", (asked, item["id"]))
        engine = TimedEngine(answer(MODEL_REPLY))
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(notify, "send"):
            self.assertEqual(later_queue.step(KEPT_THREE_DAYS, brain.run_turn, lambda: False), later_queue.DONE)
        latest = user_messages(engine.bodies[0])[-1]
        sent = datetime.fromtimestamp(asked, LONDON)
        self.assertIn(f"\"tomorrow\" in a message sent {sent:%a} {sent.day} {sent:%b %H:%M}", latest)
        self.assertIn(question, latest)


    def test_a_yes_days_later_to_the_answer_later_offer_keeps_when_the_question_was_asked(self):
        question = "what will the weather be like in Leeds tomorrow afternoon"
        asked, now = time.time() - THREE_DAYS, time.time()
        offer = later_queue.OFFER.format(why="The GPU is busy", wait="")
        reply, tools, engine = self.turn([timed("user", question, asked), timed("assistant", offer, asked + 5), timed("user", "yes", now)])
        self.assertEqual((engine.bodies, tools), ([], [later_queue.QUEUED_TOOL]))
        answered = TimedEngine(answer(MODEL_REPLY))
        with unittest.mock.patch.object(connections, "http_json", side_effect=answered), \
                unittest.mock.patch.object(notify, "send"):
            self.assertEqual(later_queue.step(KEPT_THREE_DAYS, brain.run_turn, lambda: False), later_queue.DONE)
        sent = datetime.fromtimestamp(asked, LONDON)
        self.assertIn(f"\"tomorrow afternoon\" in a message sent {sent:%a} {sent.day} {sent:%b %H:%M}",
                      user_messages(answered.bodies[0])[-1])


class MissedSchedules(unittest.TestCase):
    def setUp(self):
        store.init()
        self.sent = []
        patchers = (unittest.mock.patch.object(notify, "send", side_effect=lambda title, message, *_, **__: self.sent.append((title, message))),
                    unittest.mock.patch.object(scheduler.connections, "load_config", return_value={"time_zone": "Europe/London"}))
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def one_off(self, due, message=None):
        created = store.create_schedule("Email Sam the notes", "Email Sam the meeting notes", None, "once", due, message)
        return store.get_schedule(created["id"])

    def test_a_task_whose_day_has_passed_is_not_run_and_asks_to_reschedule(self):
        schedule = self.one_off(time.time() - 2 * DAY)
        before = len(store.list_tasks())
        scheduler.run_schedule(schedule, datetime.now(LONDON))
        self.assertEqual(len(store.list_tasks()), before)
        self.assertEqual([title for title, _ in self.sent], ["Not done: its day passed"])
        self.assertIn("rescheduled", self.sent[0][1])
        self.assertIn("Email Sam the notes", self.sent[0][1])

    def test_a_task_a_little_late_on_its_own_day_still_runs(self):
        now = datetime.now(LONDON).replace(hour=12, minute=0, second=0, microsecond=0)
        schedule = self.one_off(now.timestamp() - 600)
        before = len(store.list_tasks())
        scheduler.run_schedule(schedule, now)
        self.assertEqual(len(store.list_tasks()), before + 1)
        self.assertEqual(self.sent, [])

    def test_a_missed_one_off_is_kept_until_the_owner_can_be_told(self):
        due = time.time() - 2 * DAY
        schedule = self.one_off(due)
        with unittest.mock.patch.object(notify, "send", REAL_SEND), unittest.mock.patch.object(notify, "listeners", []), \
                self.assertLogs("brain", "WARNING") as logged:
            scheduler.run_schedule(schedule, datetime.now(LONDON))
        kept = store.get_schedule(schedule["id"])
        self.assertEqual((kept["enabled"], kept["next_run"]), (1, due))
        self.assertIn("couldn't be told", "\n".join(logged.output))
        scheduler.run_schedule(kept, datetime.now(LONDON) + timedelta(seconds=scheduler.MISSED_RETRY_SECONDS[0]))
        self.assertEqual([title for title, _ in self.sent], ["Not done: its day passed"])
        self.assertEqual(store.get_schedule(schedule["id"])["enabled"], 0)

    def test_a_missed_one_off_is_told_again_with_growing_gaps(self):
        due = time.time() - 2 * DAY
        schedule = self.one_off(due)
        started = datetime.now()
        tries = []
        with unittest.mock.patch.object(notify, "send", side_effect=lambda *_, **__: tries.append(1) or notify.NOT_DELIVERED):
            scheduler.run_schedule(schedule, started)
            for seconds in (10, 20, 35, 60, 90):
                scheduler.run_schedule(store.get_schedule(schedule["id"]), started + timedelta(seconds=seconds))
        self.assertEqual(len(tries), 2)
        kept = store.get_schedule(schedule["id"])
        self.assertEqual((kept["enabled"], kept["next_run"], kept["attempts"]), (1, due, 2))

    def test_a_reminder_that_reaches_no_one_is_kept_and_tried_again(self):
        created = store.create_schedule("Bins", "Take the bins out", None, "once", time.time() - 60, "take the bins out")
        with unittest.mock.patch.object(notify, "send", return_value=notify.NOT_DELIVERED), \
                self.assertLogs("brain", "WARNING") as logged:
            schedules.send_reminder(store.get_schedule(created["id"]), datetime.now())
        kept = store.get_schedule(created["id"])
        self.assertEqual((kept["enabled"], kept["attempts"]), (1, 1))
        self.assertIn("wasn't delivered", "\n".join(logged.output))

    def test_a_late_reminder_tried_again_still_says_when_it_was_due(self):
        due = time.time() - 2 * DAY
        schedule = self.one_off(due, "take the bins out")
        started = datetime.now()
        with unittest.mock.patch.object(notify, "send", return_value=notify.NOT_DELIVERED):
            scheduler.run_schedule(schedule, started)
        scheduler.run_schedule(store.get_schedule(schedule["id"]), started + timedelta(seconds=61))
        moment = datetime.fromtimestamp(due, LONDON)
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0][1].endswith(f"(This was due {moment:%A} {moment.day} {moment:%B} at {moment:%H:%M}.)"))
        self.assertEqual(self.sent[0][1].count("(This was due"), 1)

    def test_a_repeating_job_that_comes_due_days_late_still_runs(self):
        created = store.create_schedule("Email Sam the notes", "Email Sam the meeting notes", DAILY_AT_EIGHT, "daily 08:00",
                                        time.time() - 2 * DAY, None)
        before = len(store.list_tasks())
        scheduler.run_schedule(store.get_schedule(created["id"]), datetime.now())
        self.assertEqual(len(store.list_tasks()), before + 1)
        self.assertEqual(self.sent, [])

    def test_a_reminder_whose_day_has_passed_says_when_it_was_due(self):
        due = time.time() - 2 * DAY
        schedule = self.one_off(due, "take the bins out")
        scheduler.run_schedule(schedule, datetime.now(LONDON))
        moment = datetime.fromtimestamp(due, LONDON)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Take the bins out", self.sent[0][1])
        self.assertIn(f"(This was due {moment:%A} {moment.day} {moment:%B} at {moment:%H:%M}.)", self.sent[0][1])


if __name__ == "__main__":
    unittest.main()
