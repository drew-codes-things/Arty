import sys
import time
import unittest
import unittest.mock
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import archive  # noqa: E402
import calendar_feed  # noqa: E402
import held_actions  # noqa: E402
import kept_changes  # noqa: E402
import known_tools  # noqa: E402
import made_things  # noqa: E402
import owner_named  # noqa: E402
import personal  # noqa: E402
import reminder_replies  # noqa: E402
import schedules  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import undo  # noqa: E402

TABLES = [table for table, _, _ in undo.KINDS]
HOUR = 3600


def first_id(table):
    with store.connect() as connection:
        return connection.execute(f"SELECT id FROM {table} ORDER BY id LIMIT 1").fetchone()["id"]


def add_card():
    with store.write_lock, store.connect() as connection:
        personal.insert_card(connection, "Rome", "Who?", "Augustus")


def set_reminder():
    return schedules.create_schedule({"reminder_text": "Tidy up", "when": "tomorrow at 5pm"}, zone=ZoneInfo("Europe/London"))


STEPS = {
    "list_add": lambda: personal.list_add("shopping", ["wine", "tea"]), "list_done": lambda: personal.list_done("shopping", ["soap", "milk"]),
    "list_clear": lambda: personal.list_clear("shopping"), "note_save": lambda: personal.note_save("a new note"),
    "note_delete": lambda: personal.note_delete(first_id("notes")), "deadline_add": lambda: personal.deadline_add("Essay two", "in 3 days"),
    "deadline_done": lambda: personal.deadline_done(first_id("deadlines")), "card_add": add_card,
    "calendar_add": lambda: calendar_feed.add("Dinner", "tomorrow at 7pm"),
    "calendar_change": lambda: calendar_feed.change(first_id("events"), title="Dentist", when="in 5 days at 16:00", duration_minutes=30, location="Leeds"),
    "calendar_remove": lambda: calendar_feed.remove(first_id("events")), "schedule_task": set_reminder,
    "cancel_scheduled": lambda: schedules.cancel_active(first_id("schedules"))}
KEPT_BY_OTHER_PARTS = {
    "keep_add", "tasks_add", "read_later_add", "email_draft", "workspace__email_draft_link", "start_background_task", "homelab__snapshot_desktop", "homelab_plan_make",
    "voice_note", "send_screenshot", "send_screen_recording", "start_screen_recording", "workspace__browser_download", "system_wifi", "system_bluetooth", "system_lock",
    "system_do_not_disturb", "computer_open", "open_url", "chrome_open", "memory__create_entities", "memory__create_relations", "memory__add_observations",
    "memory__delete_entities", "memory__delete_observations", "memory__delete_relations", "pause_job", "resume_job", "delete_job", "cancel_task", "move_task_first"}


class Undoing(unittest.TestCase):
    def setUp(self):
        store.init()
        personal.init()
        with store.write_lock, store.connect() as connection:
            for table in (*TABLES, "made_by", "kept_changes"):
                connection.execute(f"DELETE FROM {table}")
        personal.list_add("shopping", ["soap", "milk", "bread"])
        personal.note_save("the spare key")
        personal.deadline_add("Essay", "in 3 days")
        calendar_feed.add("The vet", "in 4 days at 10:00", location="York")
        store.create_schedule("Call Sam", "", "0 9 * * *", "daily", time.time() + HOUR, message="Call Sam")
        self.make_all_older(HOUR)

    def make_all_older(self, seconds):
        with store.write_lock, store.connect() as connection:
            for table in (*TABLES, "made_by"):
                connection.execute(f"UPDATE {table} SET created = created - ?", (seconds,))
            connection.execute("UPDATE kept_changes SET changed = changed - ?", (seconds,))

    def everything(self):
        with store.connect() as connection:
            return {table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY id")] for table in TABLES}

    def test_every_kind_of_step_that_runs_without_a_question_goes_back_in_one_step(self):
        runs_unasked = (known_tools.STAYS_AT_HOME - known_tools.CHANGES_NOTHING_KEPT - known_tools.TELLS_THE_OWNER) | owner_named.CHANGES_WHAT_IS_KEPT
        self.assertEqual(set(STEPS), runs_unasked - KEPT_BY_OTHER_PARTS)
        self.assertEqual(set(STEPS), shortcuts.MAKING_TOOLS | shortcuts.CHANGING_TOOLS)
        for name, step in STEPS.items():
            with self.subTest(name=name):
                before = self.everything()
                with made_things.made_for("phone", f"the turn of {name}"):
                    step()
                self.assertNotEqual(self.everything(), before)
                last = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "tools": [name], archive.MADE_IN: f"the turn of {name}"}
                with unittest.mock.patch.object(shortcuts, "archive_records", return_value=iter([last])):
                    self.assertTrue(shortcuts.undo_last_turn({}).startswith("Undone: I "))
                self.assertEqual(self.everything(), before)

    def test_the_reply_says_what_went_back(self):
        for name, told in (("list_done", 'put "soap", "milk" back on the shopping list'), ("calendar_change", 'changed the calendar event "The vet" back'),
                           ("calendar_remove", 'put the calendar event "The vet" back'), ("cancel_scheduled", 'put the reminder "Call Sam" back'),
                           ("list_add", 'removed "wine", "tea" from the shopping list')):
            with self.subTest(name=name), made_things.made_for("phone"):
                STEPS[name]()
                self.assertEqual(undo.undo_last(), f"Undone: I {told}.")

    def test_a_correction_of_two_steps_goes_back_as_one(self):
        before = self.everything()
        with made_things.made_for("phone"):
            personal.list_done("shopping", ["soap"])
            personal.list_add("shopping", ["shampoo"])
            calendar_feed.change(first_id("events"), title="Dentist")
            calendar_feed.change(first_id("events"), title="Doctor")
        undo.undo_last()
        self.assertEqual(self.everything(), before)

    def test_a_reminder_moved_by_a_correction_moves_back_and_stays(self):
        before = self.everything()
        with made_things.made_for("phone"):
            store.change_reminder(first_id("schedules"), cron=None, description="once", next_run=time.time() + 60)
        self.assertEqual(undo.undo_last(), 'Undone: I changed the reminder "Call Sam" back.')
        self.assertEqual(self.everything(), before)

    def test_only_the_last_turn_goes_back(self):
        with made_things.made_for("phone"):
            personal.list_done("shopping", ["soap"])
        between = self.everything()
        with made_things.made_for("phone"):
            personal.list_done("shopping", ["milk"])
        undo.undo_last()
        self.assertEqual(self.everything(), between)

    def test_what_was_changed_again_since_is_left_alone(self):
        personal.list_done("shopping", ["soap"])
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM list_items WHERE item = 'soap'")
        before = self.everything()
        self.assertIn('I left "soap" on the shopping list as it is', undo.undo_last())
        self.assertEqual(self.everything(), before)

    def test_a_removed_thing_never_takes_the_place_of_a_new_one(self):
        personal.note_delete(first_id("notes"))
        with store.write_lock, store.connect() as connection:
            connection.execute("INSERT INTO notes (text, created) VALUES ('a newer one', 1)")
        undo.undo_last()
        self.assertEqual(sorted(row[1] for row in self.everything()["notes"]), ["a newer one", "the spare key"])

    def test_a_removal_that_waited_out_its_time_still_belongs_to_its_turn(self):
        self.assertGreaterEqual(undo.LONGEST_HELD_BACK_SECONDS, held_actions.MOST_SECONDS)
        holding = held_actions.Holding(start=lambda work, name: None)
        holding.write_waiting = lambda: None
        before = self.everything()
        with made_things.made_for("phone"):
            held = holding.hold("note_delete", held_actions.DELETE, "the note", STEPS["note_delete"], 10)
            personal.list_done("shopping", ["soap"])
        holding.run_now(held)
        self.assertNotEqual(self.everything()["notes"], before["notes"])
        now = time.time()
        undo.undo_last(now + 100, made_between=(now - 60, now - 30))
        self.assertEqual(self.everything(), before)

    def test_in_a_private_chat_the_step_goes_back_too(self):
        before = self.everything()
        ticking = [{"role": "user", "content": "tick the soap off"}]
        with made_things.made_for("phone"), reminder_replies.for_turn("a chat", ticking) as turn:
            personal.list_done("shopping", ["soap"])
            turn.keep("Done.")
        undoing = [*ticking, {"role": "assistant", "content": "Done."}, {"role": "user", "content": "undo that"}]
        with unittest.mock.patch.object(turn_limits, "is_private", return_value=True), reminder_replies.for_turn("a chat", undoing):
            shortcuts.undo_last_turn({})
        self.assertEqual(self.everything(), before)

    def test_an_edit_made_since_is_kept(self):
        event = first_id("events")
        with made_things.made_for("chat"):
            calendar_feed.change(event, title="Dentist")
        with store.connect() as connection:
            connection.execute("UPDATE events SET title = 'Doctor' WHERE id = ?", (event,))
        self.assertIn("because that has changed since", undo.undo_last())
        self.assertEqual(store.get_event(event)["title"], "Doctor")

    def test_old_changes_are_forgotten_and_never_undone(self):
        personal.note_delete(first_id("notes"))
        self.make_all_older(kept_changes.KEPT_SECONDS + 1)
        self.assertIn("nothing recent", undo.undo_last())
        store.forget_old_changes()
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM kept_changes").fetchone()[0], 0)

    def test_a_database_from_before_gets_the_new_column(self):
        with store.connect() as connection:
            connection.executescript("DROP TABLE made_by; CREATE TABLE made_by (kind TEXT NOT NULL, item INTEGER NOT NULL, created REAL NOT NULL, "
                                     "caller TEXT NOT NULL DEFAULT '', PRIMARY KEY (kind, item)); DROP TABLE kept_changes;")
        store.init()
        personal.note_save("one more")
        self.assertEqual(undo.undo_last(), 'Undone: I removed the note "one more".')


if __name__ == "__main__":
    unittest.main()
