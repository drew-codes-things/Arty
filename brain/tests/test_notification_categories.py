import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_scratch = tempfile.mkdtemp(prefix="arty-categories-")
os.environ.setdefault("BRAIN_DB", os.path.join(_scratch, "arty.db"))

import announcements  # noqa: E402
import lectures  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402

EXPECTED_CATEGORIES = ("email", "server", "tasks", "approvals", "reminders", "calendar", "lectures", "arty", "other")


class StopWorker(Exception):
    pass


def captured_sends(target, name="send"):
    sent = []
    return sent, mock.patch.object(target, name, lambda title, message, *rest, **options: sent.append((title, options.get("category"))))


class Categories(unittest.TestCase):
    def test_the_category_list_is_fixed_and_ordered(self):
        self.assertEqual(notify.CATEGORIES, EXPECTED_CATEGORIES)

    def test_an_unknown_or_missing_category_is_other(self):
        for value in ("", None, "spam", 7, "EMAIL "):
            expected = "email" if value == "EMAIL " else "other"
            self.assertEqual(notify.known_category(value), expected, value)
        for category in EXPECTED_CATEGORIES:
            self.assertEqual(notify.known_category(category), category)

    def test_listeners_are_told_the_category(self):
        received = []
        with mock.patch.object(notify, "listeners", [lambda *item: received.append(item)]):
            notify.send("📧 Important email", "Sam: lunch?", category=notify.EMAIL)
            notify.send("Arty", "hi", category="made up")
        self.assertEqual(received, [("📧 Important email", "Sam: lunch?", [], False, "email"), ("Arty", "hi", [], False, "other")])


class Feed(unittest.TestCase):
    def setUp(self):
        store.init()

    def test_the_feed_keeps_the_category_beside_the_old_kind(self):
        announcements.record_announcement("⏰ Reminder", "Stretch.", [], False, "reminders")
        newest = store.list_announcements(0)[-1]
        self.assertEqual((newest["kind"], newest["category"]), ("reminder", "reminders"))

    def test_an_approval_keeps_kind_approval_whatever_its_category(self):
        buttons = [{"label": "Fix", "callback": "t:41:approve"}, {"label": "Ignore", "callback": "t:41:deny"}]
        announcements.record_announcement("🛠 Plex is down", "Restart it?", buttons, True, "server")
        newest = store.list_announcements(0)[-1]
        self.assertEqual((newest["kind"], newest["category"], newest["task_id"], newest["actions"]),
                         ("approval", "server", 41, ["approve", "deny"]))

    def test_a_question_too_long_for_the_feed_says_it_is_cut_and_offers_no_approve(self):
        buttons = [{"label": "Allow", "callback": "t:42:approve"}, {"label": "Deny", "callback": "t:42:deny"}]
        for extra, actions in ((0, ["approve", "deny"]), (1, ["deny"])):
            message = "x" * (store.MOST_QUESTION_CHARS + extra)
            announcements.record_announcement("Allow this?", message, buttons, True, "approvals")
            newest = store.list_announcements(0)[-1]
            with self.subTest(extra=extra):
                self.assertEqual(newest["actions"], actions)
                self.assertEqual(newest["message"].endswith(store.QUESTION_CUT_MARK), bool(extra))
                self.assertEqual(len(newest["message"]), store.MOST_QUESTION_CHARS)

    def test_any_other_long_message_says_it_is_cut(self):
        announcements.record_announcement("Arty: task #3 done", "x" * (store.MOST_ANNOUNCED_CHARS + 1), [], False, "tasks")
        newest = store.list_announcements(0)[-1]
        self.assertTrue(newest["message"].endswith(store.CUT_MARK))
        self.assertEqual(len(newest["message"]), store.MOST_ANNOUNCED_CHARS)

    def test_an_old_style_client_still_reads_every_field_it_knew(self):
        announcements.record_announcement("Arty: task #3 failed", "boom", [], False, "tasks")
        newest = store.list_announcements(0)[-1]
        self.assertLessEqual({"id", "kind", "title", "message", "task_id", "actions", "created"}, set(newest))
        self.assertEqual(newest["kind"], "message")

    def test_a_database_made_before_categories_gains_the_column(self):
        old_db = os.path.join(tempfile.mkdtemp(prefix="arty-old-db-"), "arty.db")
        with mock.patch.object(store, "DB_FILE", old_db):
            with store.connect() as connection:
                connection.execute("CREATE TABLE announcements (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, "
                                   "message TEXT NOT NULL, task_id INTEGER, actions TEXT, created REAL NOT NULL)")
                connection.execute("INSERT INTO announcements (kind, title, message, created) VALUES ('reminder', 'old', '', 1)")
            store.init()
            store.add_announcement("alert", "new", "", category="server")
            rows = store.list_announcements(0)
        self.assertEqual([(row["title"], row["category"]) for row in rows], [("old", "other"), ("new", "server")])


class Schedules(unittest.TestCase):
    def test_a_reminder_is_a_reminder(self):
        sent, patch = captured_sends(schedules.notify)
        with patch:
            schedules.send_reminder({"id": 1, "cron": None, "message": "drink water", "attempts": 0}, datetime(2026, 11, 13, 9, 0))
        self.assertEqual(sent, [("⏰ Reminder", "reminders")])

    def test_calendar_events_and_deadlines_are_told_apart(self):
        sent, patch = captured_sends(schedules.notify)
        with patch, mock.patch.object(schedules.calendar_feed, "due_reminders", return_value=[{"title": "Dentist"}]), \
                mock.patch.object(schedules.calendar_feed, "reminder_text", return_value="Dentist at 3"), \
                mock.patch.object(schedules.personal, "due_deadline_reminders", return_value=["Essay due Friday"]):
            schedules.send_calendar_and_deadline_reminders()
        self.assertEqual(sent, [("📅 Coming up", "calendar"), ("⏰ Deadline", "reminders")])


class Lectures(unittest.TestCase):
    def run_one(self, outcome):
        sent = []
        lecture = {"id": 5, "title": "Networks 3"}
        with mock.patch.object(lectures, "next_queued", side_effect=[lecture, StopWorker()]), \
                mock.patch.object(lectures, "process", return_value=outcome), mock.patch.object(lectures, "_update"):
            with self.assertRaises(StopWorker):
                lectures.worker(None, lambda title, message, **options: sent.append(options.get("category")))
        return sent

    def test_finished_and_failed_lectures_are_lectures(self):
        self.assertEqual(self.run_one({"status": "done", "cards": 4}), ["lectures"])
        self.assertEqual(self.run_one({"status": "failed", "error": "no audio"}), ["lectures"])


class ModelSwitches(unittest.TestCase):
    def pull(self, found, usable=True):
        sent = []
        with mock.patch.object(models, "_engine"), mock.patch.object(models, "find", return_value=found), \
                mock.patch.object(models, "installed", return_value=[]), mock.patch.object(models, "usable", return_value=usable), \
                mock.patch.object(models, "_write_main_model"), mock.patch.object(models, "describe", return_value="qwen3:8b"):
            models._pull_then_switch("qwen3:8b", "qwen3:14b", lambda title, message, **options: sent.append(options.get("category")))
        return sent

    def test_every_model_switch_outcome_is_an_arty_notice(self):
        self.assertEqual(self.pull({"name": "qwen3:8b"}), ["arty"])
        self.assertEqual(self.pull({"name": "qwen3:8b"}, usable=False), ["arty"])
        self.assertEqual(self.pull(None), ["arty"])

    def pull_while_the_settings_say(self, *outcomes):
        sent = []
        with mock.patch.object(models, "_engine"), mock.patch.object(models, "find", return_value={"name": "qwen3:8b"}), \
                mock.patch.object(models, "usable", return_value=True), mock.patch.object(models, "describe", return_value="qwen3:8b"), \
                mock.patch.object(models, "SECONDS_BETWEEN_SWITCH_TRIES", 0), mock.patch.object(models, "SECONDS_TO_TRY_THE_SWITCH", 0.2), \
                mock.patch.object(models, "tell_pick_listeners") as told, \
                mock.patch.object(models.settings_file, "change", side_effect=outcomes if len(outcomes) > 1 else outcomes[0]) as tried:
            models._pull_then_switch("qwen3:8b", "qwen3:14b", lambda title, message, **options: sent.append((title, message, options.get("category"))))
        return sent, tried.call_count, told.called

    def test_a_busy_settings_file_is_tried_again_after_a_download(self):
        busy = models.settings_file.BusySettingsFile(models.settings_file.BUSY)
        sent, tries, is_told = self.pull_while_the_settings_say(busy, busy, {})
        self.assertEqual((sent, tries, is_told), ([("Arty: model switched", "Now running on qwen3:8b (was qwen3:14b).", "arty")], 3, True))

    def test_a_switch_that_never_worked_after_a_download_says_what_to_press(self):
        for error in (models.settings_file.BusySettingsFile(models.settings_file.BUSY), models.settings_file.UnreadableSettingsFile(models.settings_file.UNREADABLE)):
            with self.subTest(type(error).__name__), self.assertLogs("brain", "ERROR"):
                sent, tries, is_told = self.pull_while_the_settings_say(error)
                self.assertEqual([(title, category) for title, _, category in sent], [("Arty: model not switched", "arty")])
                for words in ("qwen3:8b is downloaded", "still running on qwen3:14b", str(error).rstrip("."), 'say "switch to qwen3:8b"', "More > Arty's settings > Models"):
                    self.assertIn(words, sent[0][1])
                self.assertFalse(is_told)
                self.assertEqual(tries > 1, isinstance(error, models.settings_file.BusySettingsFile))


if __name__ == "__main__":
    unittest.main()
