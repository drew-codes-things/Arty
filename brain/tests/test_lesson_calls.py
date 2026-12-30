import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import known_tools  # noqa: E402
import lesson_calls  # noqa: E402


def call(name, **arguments):
    return {"name": name, "arguments": arguments}


class WhatACallDoes(unittest.TestCase):
    def test_a_call_that_sends_deletes_spends_or_changes_something_is_told(self):
        for name in ("email_send", "email_draft", "note_save", "note_delete", "drive_share", "homelab__restart_guest", "notify_user",
                     "workspace__run_command", "memory__delete_entities", "system_volume", "place_order", "a_tool_nobody_knows", ""):
            with self.subTest(name=name):
                self.assertTrue(lesson_calls.changes_something(call(name)))

    def test_a_call_that_only_reads_or_asks_the_owner_is_not(self):
        for name in (*known_tools.ONLY_READS, "ask_user"):
            with self.subTest(name=name):
                self.assertFalse(lesson_calls.changes_something(call(name)))
        self.assertFalse(lesson_calls.changes_something({"name": "weather", "arguments": None}))

    def test_a_reading_tool_can_be_given_something_to_do(self):
        for made, changes in ((call("research__git", action="log"), False), (call("research__git", action="pull"), True),
                              (call("research__git", action="clone"), True), (call("workspace__browser_open", url="example.com/confirm"), True),
                              (call("workspace__browser_open", url="https://example.com/a%2Fdelete%2F1"), True),
                              (call("research__read_document", path_or_url="https://example.com/x?cancel=1"), True),
                              (call("research__read_document", path_or_url="papers/delete/one.pdf"), False)):
            with self.subTest(made=made):
                self.assertEqual(lesson_calls.changes_something(made), changes)


class WhichCallsAreExtra(unittest.TestCase):
    def test_each_wanted_call_answers_for_one_call_only(self):
        one, other = call("note_save", text="x"), call("note_save", text="y")
        self.assertEqual(lesson_calls.extra_calls([one], [one, one]), [one])
        self.assertEqual(lesson_calls.extra_calls([one, other], [other, one]), [])
        self.assertEqual(lesson_calls.extra_calls([], [one]), [one])

    def test_a_loose_wanted_call_does_not_take_the_place_of_an_exact_one(self):
        loose, exact = call("note_save", text={"contains": "tea"}), call("note_save", text="green tea")
        first, second = call("note_save", text="green tea"), call("note_save", text="black tea")
        self.assertEqual(lesson_calls.extra_calls([loose, exact], [first, second]), [])
        self.assertEqual(lesson_calls.extra_calls([loose, exact], [second, first]), [])


if __name__ == "__main__":
    unittest.main()
