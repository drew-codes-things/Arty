import json
import sqlite3
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import held_actions  # noqa: E402
import made_things  # noqa: E402
import personal  # noqa: E402
import store  # noqa: E402
import undo  # noqa: E402
import undo_list  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
TABLES = [table for table, _, _ in undo.KINDS]
HOUR = 3600


def add_card(question):
    with store.write_lock, store.connect() as connection:
        personal.insert_card(connection, "Rome", question, "Augustus")


ADD = {"notes": personal.note_save, "list_items": lambda item: personal.list_add("shopping", [item]),
       "deadlines": lambda title: personal.deadline_add(title, "in 3 days"), "cards": add_card,
       "events": lambda title: store.add_event(title, time.time() + HOUR, time.time() + 2 * HOUR, False, None),
       "schedules": lambda title: store.create_schedule(title, "", None, "once", time.time() + HOUR, message=title)}


class UndoList(Server):
    def setUp(self):
        super().setUp()
        with store.write_lock, store.connect() as connection:
            for table in (*TABLES, "made_by", "digest_issues"):
                connection.execute(f"DELETE FROM {table}")
        self.holding = held_actions.Holding(start=lambda work, name: None)
        self.holding.write_waiting = lambda: None
        patcher = unittest.mock.patch.object(held_actions, "holding", self.holding)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.phone = brain.make_device_key("Sam's phone", "127.0.0.1")["api_key"]
        self.tablet = brain.make_device_key("Robin's tablet", "127.0.0.1")["api_key"]

    def call(self, method, path, key=None, body=None):
        headers = {"Authorization": f"Bearer {key}"} if key else None
        status, reply = self.request(method, path, body=body, headers=headers, authorised=key is None)
        return status, json.loads(reply)

    def items(self, key=None):
        status, answer = self.call("GET", "/v1/undo", key)
        self.assertEqual(status, 200)
        return answer["items"]

    def whats(self, key=None):
        return [item["what"] for item in self.items(key)]

    def made_by(self, key):
        return made_things.made_for(held_actions.key_caller(f"Bearer {key}") if key else "")

    def hold(self, key, summary="sending a message to Robin"):
        with held_actions.turn("chat", held_actions.key_caller(f"Bearer {key}") if key else ""):
            return self.holding.hold("email_send", held_actions.SEND, summary, lambda: "Sent.", 10)

    def test_every_kind_of_thing_is_listed_in_words_and_goes_in_one_call(self):
        now = time.time()
        with self.made_by(self.phone):
            personal.note_save("the spare key is with Robin")
            personal.list_add("shopping", ["milk", "eggs"])
            personal.deadline_add("Essay", "in 3 days")
            store.add_event("Dentist", now + 3600, now + 7200, False, None)
            store.create_schedule("Call Sam", "", None, "once", now + 3600, message="Call Sam")
            with store.write_lock, store.connect() as connection:
                personal.insert_card(connection, "Rome", "Who was first?", "Augustus")
                personal.insert_card(connection, "Rome", "Who was last?", "Romulus")
        listed = {item["kind"]: item for item in self.items(self.phone)}
        self.assertEqual({kind: item["what"] for kind, item in listed.items()}, {
            "notes": 'The note "the spare key is with Robin"', "list_items": '"milk", "eggs" on the shopping list',
            "deadlines": 'The deadline "Essay"', "events": 'The calendar event "Dentist"', "schedules": 'The reminder "Call Sam"',
            "cards": "2 revision cards on rome"})
        self.assertTrue(all(item["can_undo"] for item in listed.values()))
        for kind, item in listed.items():
            with self.subTest(kind=kind):
                status, answer = self.call("POST", f"/v1/undo/{item['id']}", self.phone, {})
                self.assertEqual((status, answer["undone"]), (200, True))
                self.assertTrue(answer["message"].startswith("Undone. Arty removed "), answer["message"])
                self.assertEqual(self.call("POST", f"/v1/undo/{item['id']}", self.phone, {})[0], 404)
        self.assertEqual(self.items(self.phone), [])
        with store.connect() as connection:
            self.assertEqual([connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES], [0] * len(TABLES))

    def test_only_the_things_added_together_go_together(self):
        with self.made_by(self.phone):
            personal.list_add("shopping", ["jam"])
            with store.write_lock, store.connect() as connection:
                connection.execute("UPDATE list_items SET created = created - 60")
                connection.execute("UPDATE made_by SET created = created - 60")
            personal.list_add("shopping", ["milk"])
            personal.list_add("packing", ["socks"])
        newest = next(item for item in self.items(self.phone) if "milk" in item["what"])
        self.call("POST", f"/v1/undo/{newest['id']}", self.phone, {})
        self.assertEqual(sorted(self.whats(self.phone)), ['"jam" on the shopping list', '"socks" on the packing list'])

    def test_a_second_device_sees_and_undoes_only_its_own(self):
        with self.made_by(self.phone):
            personal.note_save("Sam's note")
        with self.made_by(self.tablet):
            personal.note_save("Robin's note")
        with self.made_by(None):
            personal.note_save("a background job's note")
        self.assertEqual(self.whats(self.phone), ['The note "Sam\'s note"'])
        self.assertEqual(self.whats(self.tablet), ['The note "Robin\'s note"'])
        self.assertEqual(len(self.items()), 3)
        theirs = self.items(self.tablet)[0]["id"]
        self.assertEqual(self.call("POST", f"/v1/undo/{theirs}", self.phone, {})[0], 404)
        self.assertEqual(self.whats(self.tablet), ['The note "Robin\'s note"'])
        self.assertEqual(self.call("POST", f"/v1/undo/{theirs}", body={})[0], 200)

    def test_two_devices_adding_to_one_list_at_once_stay_apart(self):
        with self.made_by(self.phone):
            personal.list_add("shopping", ["milk"])
        with self.made_by(self.tablet):
            personal.list_add("shopping", ["tea"])
        self.assertEqual(self.whats(self.phone), ['"milk" on the shopping list'])
        self.assertEqual(sorted(self.whats()), ['"milk" on the shopping list', '"tea" on the shopping list'])

    def test_a_reused_number_never_passes_to_the_earlier_device(self):
        with self.made_by(self.phone):
            personal.note_save("Sam's note")
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM notes")
            connection.execute("INSERT INTO notes (text, created) VALUES ('a meeting', ?)", (time.time() + 1,))
        self.assertEqual((self.items(self.phone), self.items()), ([], []))

    def rows(self, query):
        with store.connect() as connection:
            return [tuple(row) for row in connection.execute(query)]

    def test_an_old_id_never_removes_a_new_thing_that_got_its_number(self):
        self.assertEqual(set(ADD), set(TABLES))
        for table, add in ADD.items():
            with self.subTest(table=table), self.made_by(self.phone):
                add("the first one")
                stale = next(item["id"] for item in self.items(self.phone) if item["kind"] == table)
                number = self.rows(f"SELECT id FROM {table}")
                self.assertEqual(self.call("POST", f"/v1/undo/{stale}", self.phone, {})[0], 200)
                add("the second one")
                kept = self.rows(f"SELECT * FROM {table}")
                self.assertEqual([row[:1] for row in kept], number)
                status, answer = self.call("POST", f"/v1/undo/{stale}", self.phone, {})
                self.assertEqual((status, answer), (404, {"error": {"message": undo_list.GONE}}))
                self.assertEqual(self.rows(f"SELECT * FROM {table}"), kept)

    def test_an_id_never_takes_along_what_its_entry_did_not_hold(self):
        personal.list_add("shopping", ["milk"])
        personal.list_add("packing", ["socks"])
        personal.list_add("shopping", ["eggs"])
        stale = {item["what"]: item["id"] for item in self.items()}
        self.assertEqual(self.call("POST", f"/v1/undo/{stale['"socks" on the packing list']}", body={})[0], 200)
        self.assertEqual(self.call("POST", f"/v1/undo/{stale['"eggs" on the shopping list']}", body={})[0], 404)
        self.assertEqual(self.whats(), ['"milk", "eggs" on the shopping list'])

    def test_a_thing_changed_after_it_was_shown_is_not_removed_by_the_old_id(self):
        changes = {"events": "title = 'Dentist moved'", "list_items": "done = 1", "notes": "text = 'another text'",
                   "deadlines": "due = due + 60", "cards": "answer = 'Romulus'", "schedules": "message = 'Call Robin'"}
        self.assertEqual(set(changes), set(TABLES))
        for table, change in changes.items():
            with self.subTest(table=table), self.made_by(self.phone):
                ADD[table]("the first one")
                shown = self.items(self.phone)[0]["id"]
                with store.write_lock, store.connect() as connection:
                    connection.execute(f"UPDATE {table} SET {change}")
                kept = self.rows(f"SELECT * FROM {table}")
                self.assertEqual(self.call("POST", f"/v1/undo/{shown}", self.phone, {}),
                                 (404, {"error": {"message": undo_list.CHANGED}}))
                self.assertEqual(self.rows(f"SELECT * FROM {table}"), kept)
                again = self.items(self.phone)[0]["id"]
                self.assertEqual(self.call("POST", f"/v1/undo/{again}", self.phone, {})[0], 200)
                self.assertEqual(self.items(self.phone), [])

    def test_one_ticked_item_keeps_all_that_was_added_with_it(self):
        personal.list_add("shopping", ["milk", "eggs"])
        shown = self.items()[0]["id"]
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE list_items SET done = 1 WHERE item = 'milk'")
        self.assertEqual(self.call("POST", f"/v1/undo/{shown}", body={}), (404, {"error": {"message": undo_list.CHANGED}}))
        self.assertEqual(self.rows("SELECT item, done FROM list_items ORDER BY id"), [("milk", 1), ("eggs", 0)])

    def test_the_older_of_two_things_goes_by_its_own_id(self):
        personal.note_save("the older note")
        personal.note_save("the newer note")
        older = next(item["id"] for item in self.items() if "older" in item["what"])
        self.assertEqual(self.call("POST", f"/v1/undo/{older}", body={})[0], 200)
        self.assertEqual(self.whats(), ['The note "the newer note"'])

    def test_a_thing_recorded_before_ids_were_exact_is_listed_and_goes_by_its_new_id_only(self):
        made = time.time() - 60
        with store.write_lock, store.connect() as connection:
            connection.execute("INSERT INTO notes (id, text, created) VALUES (7, 'from before', ?)", (made,))
            connection.execute("INSERT INTO made_by (kind, item, created, caller) VALUES ('notes', 7, ?, '')", (made,))
        item = self.items()[0]
        self.assertEqual((item["what"], self.call("POST", "/v1/undo/notes-7", body={})[0]), ('The note "from before"', 404))
        self.assertEqual(self.whats(), ['The note "from before"'])
        self.assertEqual(self.call("POST", f"/v1/undo/{item['id']}", body={})[0], 200)
        self.assertEqual(self.items(), [])

    def test_nothing_can_change_between_the_check_and_the_removal(self):
        personal.note_save("the spare key")
        found, tried = undo_list.made_lately, []

        def while_another_writes(*asked):
            groups = found(*asked)
            other = sqlite3.connect(store.DB_FILE, timeout=0)
            try:
                other.execute("DELETE FROM notes")
                other.commit()
                tried.append("written")
            except sqlite3.OperationalError as error:
                tried.append(str(error))
            finally:
                other.close()
            return groups

        item = self.items()[0]["id"]
        with unittest.mock.patch.object(undo_list, "made_lately", while_another_writes):
            self.assertEqual(self.call("POST", f"/v1/undo/{item}", body={})[0], 200)
        self.assertEqual(tried, ["database is locked"])

    def test_the_saved_issues_of_a_digest_go_with_it(self):
        made = store.create_schedule("Rugby", "", "0 9 * * 0", "Sundays", time.time() + HOUR, job={"kind": "digest"})
        kept = store.create_schedule("Chess", "", "0 9 * * 1", "Mondays", time.time() + HOUR, job={"kind": "digest"})
        for schedule in (made, kept):
            self.assertTrue(store.add_digest_issue(schedule["id"], schedule["created"], time.time(), "Issue 1", "words", []))
        item = next(item["id"] for item in self.items() if "Rugby" in item["what"])
        self.assertEqual(self.call("POST", f"/v1/undo/{item}", body={})[0], 200)
        self.assertEqual(self.rows("SELECT schedule_id FROM digest_issues"), [(kept["id"],)])

    def test_old_things_and_reminders_that_are_off_are_left_alone(self):
        with self.made_by(self.phone):
            personal.note_save("long ago")
            made = store.create_schedule("Call Sam", "", None, "once", time.time() + 60, message="Call Sam")
        old = self.items()[-1]["id"]
        store.update_schedule(made["id"], enabled=0)
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE notes SET created = created - ?", (undo.UNDO_WINDOW_SECONDS + 1,))
            connection.execute("UPDATE made_by SET created = created - ? WHERE kind = 'notes'", (undo.UNDO_WINDOW_SECONDS + 1,))
        self.assertEqual(self.items(), [])
        self.assertEqual(self.call("POST", f"/v1/undo/{old}", body={})[0], 404)

    def test_a_held_send_is_stopped_and_stays_listed_as_undone(self):
        held = self.hold(self.phone)
        item = self.items(self.phone)[0]
        self.assertEqual((item["what"], item["state"], item["can_undo"]), ("Sending a message to Robin", "Not sent yet", True))
        self.assertGreater(item["seconds_left"], 0)
        status, answer = self.call("POST", f"/v1/undo/{item['id']}", self.phone, {})
        self.assertEqual((status, answer["message"]), (200, "Undone. This didn't happen: sending a message to Robin"))
        self.assertEqual(held.state, held_actions.CANCELLED)
        after = self.items(self.phone)[0]
        self.assertEqual((after["state"], after["can_undo"]), ("Undone", False))

    def test_a_send_that_went_through_says_it_is_too_late(self):
        held = self.hold(self.phone)
        self.holding.run_now(held)
        self.assertEqual(self.call("POST", f"/v1/undo/held-{held.id}", self.phone, {})[0], 409)
        self.assertEqual(self.items(self.phone)[0]["state"], "Done, too late to undo")

    def test_another_device_neither_sees_nor_stops_a_held_send(self):
        for key in (self.phone, None):
            held = self.hold(key)
            with self.subTest(key=bool(key)):
                self.assertEqual(self.items(self.tablet), [])
                self.assertEqual(self.call("POST", f"/v1/undo/held-{held.id}", self.tablet, {})[0], 404)
                self.assertEqual(held.state, held_actions.COUNTING)

    def test_nobody_else_gets_in_and_odd_ids_are_refused(self):
        self.assertEqual(self.request("GET", "/v1/undo", authorised=False)[0], 401)
        self.assertEqual(self.request("GET", "/v1/undo", headers={"X-Arty-Other-Account": "1"})[0], 403)
        for odd in ("notes-x", "tasks-1", "held-", "made_by-1", "notes-1%20OR%201", "notes", "notes-1-", "-"):
            with self.subTest(odd=odd):
                self.assertEqual(self.call("POST", f"/v1/undo/{odd}", body={})[0], 404)

    def test_what_an_app_adds_belongs_to_its_device(self):
        with unittest.mock.patch.object(brain.connections, "load_config", return_value={}):
            self.call("POST", "/v1/tools/note_save", self.phone, {"arguments": {"text": "from the phone"}})
        self.assertEqual(self.whats(self.phone), ['The note "from the phone"'])
        self.assertEqual(self.whats(self.tablet), [])

    def test_a_turn_adds_things_for_the_device_that_asked(self):
        caller = brain.caller_identity(f"Bearer {self.phone}", {"chat_id": "one"})
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=lambda *args: (personal.note_save("in a chat"), [], {}, None)), \
                unittest.mock.patch.object(brain.connections, "load_config", return_value={}):
            brain.run_turn([{"role": "user", "content": "note this down: in a chat"}], caller=caller)
        self.assertEqual(self.whats(self.phone), ['The note "in a chat"'])
        self.assertEqual(self.whats(self.tablet), [])

    def test_the_docs_describe_the_routes(self):
        docs = API_DOCS.read_text(encoding="utf-8")
        for needle in ("`GET /v1/undo`", "`POST /v1/undo/{id}`"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
