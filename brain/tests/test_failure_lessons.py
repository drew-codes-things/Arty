import contextlib
import io
import json
import os
import re
import socket
import stat
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_fail_cases import EMAIL, HOME_TOWN, OWNER, PERSONAL, WithStore  # noqa: E402

import archive  # noqa: E402
import connections  # noqa: E402
import fail_cases  # noqa: E402
import failure_lessons  # noqa: E402
import lesson_files  # noqa: E402
import passed_on  # noqa: E402
import persona_settings  # noqa: E402
import person_memory  # noqa: E402
import ratings  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import turn_sources  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"
SUBJECTS = ("apples bread", "tyres garage", "violin lesson", "passport photo", "garden hose", "library books", "dentist visit", "oven timer",
            "parcel depot", "bike chain", "candles cake", "printer ink", "curtain rail", "football boots", "window cleaner", "piano tuner",
            "kettle descaler", "train ticket", "wallpaper paste", "compost bin", "map route", "poem draft", "chess puzzle", "yoga mat")
CHAT = "chat-of-the-owner"
OWNER_SETTINGS = failure_lessons.owner_settings


def call(name="note_save", **arguments):
    return {"name": name, "arguments": arguments}


class Lessons(WithStore):
    def setUp(self):
        super().setUp()
        self.chats = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = {"user_name": OWNER, "weather": {"place": HOME_TOWN}, "model": "bonsai", "conversations_dir": str(self.chats),
                       failure_lessons.SWITCH: True}
        self.enterContext(unittest.mock.patch.object(failure_lessons, "owner_settings", lambda: self.config))
        self.printed = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def archived(self, **fields):
        record = {"time": "2026-12-10T21:00:00", "user": "note the fern", "assistant": "Done.", "tools": [], "model": "bonsai", **fields}
        with open(self.chats / "2026-12.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        return record

    def task_case(self, said, expected=None, source="api", chat="", calls=(), confirm=True):
        task = store.create_task("a task", said, source, chat=chat)
        messages = [{"role": "user", "content": said}]
        for made, result in calls:
            messages += [{"role": "assistant", "content": "", "tool_calls": [{"function": made}]},
                         {"role": "tool", "tool_name": made["name"], "content": result}]
        store.update_task(task["id"], status="failed", history={"messages": messages}, result="failed")
        body = {"task_id": task["id"], "check": {"kind": "contains", "text": "saved"},
                "expected_calls": [call(text=said)] if expected is None else expected}
        return fail_cases.export(self.config, body if confirm else {"task_id": task["id"]})[1]

    def rating_case(self, **fields):
        rating_id = ratings.saved(self.archived(**fields), ratings.DOWN, "", "test")[1]["id"]
        return fail_cases.export(self.config, {"rating_id": rating_id, "check": {"kind": "contains", "text": "saved"},
                                               "expected_calls": [call(text="fern")]})[1]

    def found(self, names=()):
        return failure_lessons.found_lessons(self.config, list(names))

    def reason_for(self, case):
        lessons, left_out = self.found()
        self.assertEqual(case["id"] in left_out, case["id"] not in {lesson.id for lesson in lessons})
        return left_out.get(case["id"], "")

    def lesson_of(self, case):
        return next(lesson for lesson in self.found()[0] if lesson.id == case["id"])

    def approved_tasks(self, subjects=SUBJECTS):
        cases = [self.task_case(subject) for subject in subjects]
        for lesson in self.found()[0]:
            failure_lessons.decide(lesson, failure_lessons.APPROVED)
        return cases


class WhichTasks(Lessons):
    def test_a_confirmed_task_of_the_owner_is_used_and_an_unconfirmed_one_is_not(self):
        self.assertEqual(self.reason_for(self.task_case("apples bread")), "")
        self.assertEqual(self.reason_for(self.task_case("violin lesson", confirm=False)), failure_lessons.NOT_CONFIRMED)

    def test_the_owners_own_reply_is_used(self):
        self.assertEqual(self.reason_for(self.rating_case()), "")

    def test_words_of_guests_are_left_out(self):
        for fields in ({"user": "from a shared chat", archive.SHARED_PLACE: True}, {"user": passed_on.quoted("note the fern")},
                       {"user": "read it out", "tools": [turn_sources.PASSED_ON]}, {"user": "again", "tools": [turn_sources.OTHER_WORDS]}):
            with self.subTest(fields=fields):
                self.assertEqual(self.reason_for(self.rating_case(**fields)), failure_lessons.NOT_ONLY_YOURS)

    def test_a_turn_that_leaned_on_words_with_no_record_is_left_out(self):
        self.assertEqual(self.reason_for(self.rating_case(tools=[turn_sources.NO_RECORD])), failure_lessons.NOT_ONLY_YOURS)

    def test_one_quoted_turn_makes_the_whole_chat_not_the_owners(self):
        own = self.task_case("apples bread", source="chat", chat=CHAT)
        self.archived(chat=CHAT)
        self.archived(chat=CHAT, user=passed_on.quoted("buy a drum"))
        self.assertEqual(self.reason_for(own), failure_lessons.NOT_ONLY_YOURS)

    def test_the_source_of_a_task_counts_even_in_a_chat_of_the_owner(self):
        self.archived(chat=CHAT)
        for source, reason in (("chat", ""), ("api", ""), ("schedule", failure_lessons.WRITER_UNKNOWN), ("self-heal", failure_lessons.WRITER_UNKNOWN),
                               ("private chat", failure_lessons.WRITER_UNKNOWN)):
            with self.subTest(source=source):
                self.assertEqual(self.reason_for(self.task_case("apples bread", source=source, chat=CHAT)), reason)

    def test_a_note_about_other_people_anywhere_in_a_task_leaves_it_out(self):
        for note in (person_memory.SHARED_PLACE_NOTE, person_memory.OTHER_PERSON_NOTE, passed_on.quoted("buy a drum")):
            with self.subTest(note=note):
                self.assertEqual(self.reason_for(self.task_case(f"look at this\n{note}")), failure_lessons.NOT_ONLY_YOURS)

    def test_a_task_from_a_chat_is_used_only_when_the_whole_chat_was_the_owners(self):
        self.archived(chat=CHAT)
        own = self.task_case("apples bread", source="chat", chat=CHAT)
        self.assertEqual(self.reason_for(own), "")
        self.archived(chat=CHAT, user="hello from a guest", **{archive.SHARED_PLACE: True})
        self.assertEqual(self.reason_for(own), failure_lessons.NOT_ONLY_YOURS)

    def test_a_task_nobody_can_tell_the_writer_of_is_left_out(self):
        for source, chat in (("chat", "a-chat-that-is-gone"), ("chat", ""), ("schedule", ""), ("self-heal", ""), ("private chat", "")):
            with self.subTest(source=source, chat=chat):
                self.assertEqual(self.reason_for(self.task_case("apples bread", source=source, chat=chat)), failure_lessons.WRITER_UNKNOWN)

    def test_a_reply_that_is_gone_from_the_history_is_left_out(self):
        case = self.rating_case()
        (self.chats / "2026-12.jsonl").unlink()
        self.assertEqual(self.reason_for(case), failure_lessons.WRITER_UNKNOWN)

    def test_an_answer_of_an_online_model_is_left_out(self):
        self.assertEqual(self.reason_for(self.rating_case(model="remote/big")), failure_lessons.REMOTE_ANSWER)

    def test_a_task_that_expects_no_call_can_not_be_scored_and_is_left_out(self):
        self.assertEqual(self.reason_for(self.task_case("apples bread", [])), failure_lessons.NO_CALL_TO_SCORE)
        rating_id = ratings.saved(self.archived(tools=["note_save"]), ratings.DOWN, "", "test")[1]["id"]
        case = fail_cases.export(self.config, {"rating_id": rating_id})[1]
        fail_cases.changed_check(case["id"], {"confirm": True})
        self.assertEqual(self.reason_for(case), failure_lessons.NO_CALL_TO_SCORE)

    def test_the_cases_that_ship_with_arty_are_never_used(self):
        self.assertEqual(self.found(), ([], {}))


class WhatIsLearned(Lessons):
    def test_the_exact_call_is_taught_in_the_shape_the_replay_uses(self):
        lesson = self.lesson_of(self.task_case("apples bread", [call(text="apples")]))
        self.assertEqual(lesson.messages[:2], fail_cases.opening_messages(lesson.case))
        self.assertEqual(lesson.messages[2:], [{"role": "assistant", "content": "", "tool_calls": [
            {"type": "function", "function": {"name": "note_save", "arguments": {"text": "apples"}}}]}])

    def test_later_calls_follow_the_recorded_result_of_the_one_before(self):
        read, add = call("read_it", path="a.txt"), call("add_it", line="eggs")
        lesson = self.lesson_of(self.task_case("eggs please", [read, add], calls=[(read, "milk")]))
        self.assertEqual([message["role"] for message in lesson.messages], ["system", "user", "assistant", "tool", "assistant"])
        self.assertEqual(lesson.messages[3]["content"], "milk")

    def test_a_call_after_one_with_no_result_is_not_taught(self):
        lesson = self.lesson_of(self.task_case("eggs please", [call("read_it", path="a.txt"), call("add_it", line="eggs")]))
        self.assertEqual([message["role"] for message in lesson.messages], ["system", "user", "assistant"])

    def test_a_pattern_is_taught_by_a_recorded_call_that_fits_it(self):
        wanted = [call(text={"contains": "bread"})]
        lesson = self.lesson_of(self.task_case("apples bread", wanted, calls=[(call(text="bread and more"), "ok")]))
        self.assertEqual(lesson.messages[2]["tool_calls"][0]["function"]["arguments"], {"text": "bread and more"})

    def test_a_pattern_no_call_fits_and_a_call_without_a_needed_argument_are_for_the_test_only(self):
        for expected in ([call(text={"contains": "bread"})], [call()]):
            with self.subTest(expected=expected):
                self.assertFalse(self.lesson_of(self.task_case("apples bread", expected)).is_teachable)


class PrivateData(Lessons):
    def test_what_was_saved_before_a_name_was_known_is_scrubbed_again(self):
        case = self.task_case("apples for Zebedee")
        path = fail_cases.case_path(case["id"])
        case["prompt"] += f" {EMAIL}"
        case["tools"][0]["function"]["description"] = f"Notes of {OWNER}"
        fail_cases.write_private(path, case)
        written = json.dumps(self.found(["Zebedee"])[0])
        for detail in ("Zebedee", *PERSONAL):
            self.assertNotIn(detail, written)
        self.assertIn('"note_save"', written)

    def test_the_note_and_number_of_the_rating_stay_behind(self):
        self.assertEqual(self.lesson_of(self.rating_case()).case["source"], {"kind": "rating"})

    def test_no_connection_is_opened(self):
        self.approved_tasks()
        brain = Path(failure_lessons.__file__).parent
        config = {**json.loads((brain / "brain.json").read_text(encoding="utf-8")), **self.config, "system_prompt_file": str(brain / "system-prompt.md")}
        path = self.chats / "brain.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        with unittest.mock.patch.object(settings, "CONFIG_FILE", str(path)), \
                unittest.mock.patch.object(connections, "CONFIG_FILE", str(path)), \
                unittest.mock.patch.object(failure_lessons, "owner_settings", OWNER_SETTINGS), \
                unittest.mock.patch.object(socket.socket, "connect", side_effect=AssertionError("a connection was opened")):
            self.assertEqual(failure_lessons.main(["export"]), 0)


class Deciding(Lessons):
    def answers(self, *given):
        waiting, said = list(given), []
        failure_lessons.review(self.found()[0], lambda question: waiting.pop(0), said.append)
        return "\n".join(said)

    def decisions(self):
        made = failure_lessons.read_decisions()
        return {lesson.id: failure_lessons.decision_on(lesson, made) for lesson in self.found()[0]}

    def test_each_task_is_shown_in_full_and_decided_by_the_owner(self):
        first, second = sorted((self.task_case("apples bread", calls=[(call(text="pears"), "Saved pears.")]), self.task_case("violin lesson")),
                               key=lambda case: case["id"])
        said = self.answers("x", "a", "r")
        for words in ("Request: apples bread", "Request: violin lesson", "Saved pears.", "Type a, r, l or q.", "Tools offered"):
            self.assertIn(words, said)
        self.assertEqual(self.decisions(), {first["id"]: failure_lessons.APPROVED, second["id"]: failure_lessons.REMOVED})

    def test_the_files_the_right_call_and_what_is_learned_are_shown(self):
        self.enterContext(unittest.mock.patch.dict(os.environ, {"COLUMNS": "300"}))
        read, add = call("read_file", path="a.txt"), call("add_it", line="eggs")
        shown = failure_lessons.shown(self.lesson_of(self.task_case("eggs please", [read, add], calls=[(read, "milk\ntea")]))).split("\n")
        quote, mark = failure_lessons.QUOTE, failure_lessons.CHANGES_MARK
        for lines in (["File: a.txt", f"{quote}milk", f"{quote}tea"], [f"Right call: {json.dumps(read)}"], [f"Right call{mark}: {json.dumps(add)}"],
                      [f"Learns to call: {json.dumps(read)}"], [f"Learns to call{mark}: {json.dumps(add)}"],
                      [f"Call that was made: {json.dumps(read)}"], ["Result: milk", f"{quote}tea"]):
            with self.subTest(lines=lines):
                self.assertIn(lines, [shown[place:place + len(lines)] for place in range(len(shown))])

    def test_text_of_a_page_can_not_fake_a_line_of_the_review(self):
        width = failure_lessons.shutil.get_terminal_size().columns
        fakes = [f"{start}Learns to call: {{}}" for start in ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x85", "\u2028", "\u2029", "\x1b[1G", "\x1b[2K\n",
                                                             " " * width, " " * (width - len("Request: ")), "\u3000" * width, "\u6f22" * (width // 2))]
        for fake in fakes:
            with self.subTest(fake=fake):
                made = call("read_file", path=f"a{fake}", note=fake)
                case = self.task_case(f"apples{fake}", [call(text=f"b{fake}")], calls=[(made, f"milk{fake}")])
                shown = failure_lessons.shown(self.lesson_of(case))
                started = [line for line in shown.split("\n") if line.startswith("Learns to call")]
                self.assertEqual(len(started), 1, shown)
                self.assertTrue(started[0].startswith(f"Learns to call{failure_lessons.CHANGES_MARK}: "))
                self.assertTrue(all(letter.isprintable() or letter == "\n" for letter in shown))
                self.assertLessEqual(max(map(failure_lessons.columns_of, shown.split("\n"))), width)

    def test_deciding_later_and_stopping_decide_nothing(self):
        self.task_case("apples bread"), self.task_case("violin lesson")
        self.answers("l", "q")
        self.assertEqual(set(self.decisions().values()), {failure_lessons.UNDECIDED})

    def test_a_task_changed_after_the_yes_needs_a_new_yes(self):
        case = self.task_case("apples bread")
        self.answers("a")
        fail_cases.changed_check(case["id"], {"expected_calls": [call(text="something else")]})
        self.assertEqual(self.decisions(), {case["id"]: failure_lessons.UNDECIDED})

    def test_hidden_letters_can_not_change_what_the_owner_sees(self):
        case = self.task_case("apples \x1b[2K\u202e bread")
        self.assertIn("Request: apples \\x1b[2K\\u202e bread", failure_lessons.shown(self.lesson_of(case)))


class TheFiles(Lessons):
    def exported(self):
        self.assertEqual(failure_lessons.main(["export"]), 0, self.errors.getvalue())
        return lesson_files.read_export(failure_lessons.export_folder())

    def test_only_approved_tasks_are_written_and_each_to_one_file(self):
        cases = self.approved_tasks()
        undecided = self.task_case("trombone polish")
        removed = next(lesson for lesson in self.found()[0] if lesson.id == cases[0]["id"])
        failure_lessons.decide(removed, failure_lessons.REMOVED)
        manifest, training, held_back = self.exported()
        written = [entry["id"] for entry in (*training, *held_back)]
        self.assertEqual(sorted(written), sorted(case["id"] for case in cases[1:]))
        self.assertNotIn(undecided["id"], written)
        self.assertEqual((manifest["training"]["count"], manifest["held_back"]["count"]), (17, 6))

    def test_tasks_that_are_alike_end_up_on_the_same_side(self):
        cases = self.approved_tasks((*SUBJECTS, *(f"{subject} please" for subject in SUBJECTS)))
        _, training, held_back = self.exported()
        sides = {entry["id"]: side for side, entries in enumerate((training, held_back)) for entry in entries}
        self.assertEqual([sides[case["id"]] for case in cases[:24]], [sides[case["id"]] for case in cases[24:]])
        self.assertGreaterEqual(len(held_back), 12)

    def test_copies_of_one_request_count_once(self):
        copies = ("Water the fern", "water the fern!", "WATER  the\nfern 7", "Water-the-fern", "wa ter the fern", "\uff37ater the fern 12:30")
        self.approved_tasks((*copies, *SUBJECTS[:12]))
        self.assertEqual(failure_lessons.main(["export"]), 2)
        self.assertRegex(self.errors.getvalue(), r"Too few approved tasks: \d+ to learn from and \d+ for the test")
        self.assertFalse(failure_lessons.export_folder().exists())

    def test_copies_stay_together_and_different_tasks_make_up_the_number(self):
        copies = ("Water the fern", "water the fern!", "WATER  the\nfern 7", "Water-the-fern", "wa ter the fern", "waterthefern")
        cases = self.approved_tasks((*copies, *SUBJECTS[:17]))
        _, training, held_back = self.exported()
        sides = {entry["id"]: side for side, entries in enumerate((training, held_back)) for entry in entries}
        self.assertEqual((len({sides[case["id"]] for case in cases[:6]}), len(sides)), (1, 23))
        different = [{lesson_files.task_key(entry["prompt"]) for entry in entries} for entries in (training, held_back)]
        self.assertEqual(list(map(len, different)), [12, 6])

    def test_one_request_written_two_ways_is_an_overlap(self):
        for one, other in (("don't forget", "dont forget"), ("e-mail Sam 3 times", "Email  sam, 4 times!"), ("caf\u00e9 list", "cafe\u0301 list")):
            with self.subTest(one=one):
                self.assertTrue(lesson_files.are_alike(one, other))
                self.assertEqual(lesson_files.task_key(one), lesson_files.task_key(other))
        self.assertNotEqual(lesson_files.task_key("apples"), lesson_files.task_key("apples please"))

    def test_a_task_with_no_exact_call_is_held_back(self):
        self.approved_tasks()
        case = self.task_case("trombone polish", [call(text={"contains": "polish"})])
        failure_lessons.decide(self.lesson_of(case), failure_lessons.APPROVED)
        self.assertIn(case["id"], {entry["id"] for entry in self.exported()[2]})

    def test_tasks_with_no_exact_call_never_enter_the_training_however_many_there_are(self):
        self.approved_tasks(SUBJECTS[:12])
        loose = {self.task_case(subject, [call(text={"contains": "polish"})])["id"] for subject in SUBJECTS[12:]}
        for lesson in self.found()[0]:
            failure_lessons.decide(lesson, failure_lessons.APPROVED)
        _, training, held_back = self.exported()
        self.assertEqual({entry["id"] for entry in held_back}, loose)
        self.assertTrue(all(entry["messages"][-1]["tool_calls"] for entry in training))

    def test_a_write_that_breaks_off_leaves_the_file_before_it_whole(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kept.json"
        lesson_files.write_json(path, "first")
        for broken in ("fsync", "replace"):
            with self.subTest(broken=broken), unittest.mock.patch.object(lesson_files.os, broken, side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    lesson_files.write_json(path, "second")
                self.assertEqual((json.loads(path.read_text(encoding="utf-8")), list(path.parent.iterdir())), ("first", [path]))

    def test_the_folder_and_its_files_are_private(self):
        self.approved_tasks()
        self.exported()
        folder = failure_lessons.export_folder()
        self.assertTrue(folder.is_relative_to(isolated_state.FOLDER))
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in folder.iterdir()}, {0o600})
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in (folder, folder.parent)}, {0o700})

    def test_too_few_tasks_write_nothing(self):
        self.approved_tasks(SUBJECTS[:17])
        self.assertEqual(failure_lessons.main(["export"]), 2)
        self.assertIn("Too few approved tasks: 11 to learn from and 6", self.errors.getvalue())
        self.assertFalse(failure_lessons.export_folder().exists())

    def test_an_export_is_only_replaced_when_asked(self):
        self.approved_tasks()
        self.exported()
        self.assertEqual(failure_lessons.main(["export"]), 2)
        self.assertEqual(failure_lessons.main(["export", "--replace"]), 0)

    def test_an_overlap_is_refused_when_written_and_when_read(self):
        self.approved_tasks()
        _, training, held_back = self.exported()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        twin = {**held_back[0], "id": "case-twin", "prompt": held_back[0]["prompt"].upper() + " 7"}
        with self.assertRaises(lesson_files.UnusableExport):
            lesson_files.write_export(folder / "new", [*training, twin], held_back)
        self.assertFalse((folder / "new").exists())
        with unittest.mock.patch.object(lesson_files, "overlapping", lambda *parts: []):
            lesson_files.write_export(folder / "old", [*training, twin], held_back)
        with self.assertRaisesRegex(lesson_files.UnusableExport, "case-twin"):
            lesson_files.read_export(folder / "old")

    def test_a_file_changed_after_the_export_is_refused(self):
        self.approved_tasks()
        self.exported()
        path = failure_lessons.export_folder() / lesson_files.HELD_BACK_FILE
        path.write_text(path.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
        with self.assertRaisesRegex(lesson_files.UnusableExport, "changed after the export"):
            lesson_files.read_export(path.parent)


class TheCommand(Lessons):
    def test_it_is_off_until_the_owner_turns_it_on(self):
        self.approved_tasks()
        for value in (None, False, "yes", 1):
            self.config[failure_lessons.SWITCH] = value
            for command in ("list", "review", "export"):
                with self.subTest(value=value, command=command):
                    self.assertEqual(failure_lessons.main([command]), 2)
        self.assertIn(failure_lessons.SWITCHED_OFF, self.errors.getvalue())
        self.assertFalse(failure_lessons.export_folder().exists())

    def test_the_switch_never_leaves_with_a_shared_persona(self):
        self.assertIn(failure_lessons.SWITCH, persona_settings.KEPT_HOME)

    def test_the_brain_never_starts_it(self):
        users = [path.name for path in Path(failure_lessons.__file__).parent.glob("*.py")
                 if re.search(r"^\s*(?:import|from) (?:failure_lessons|train_add_on|add_on_trainer)\b", path.read_text(encoding="utf-8"), re.MULTILINE)]
        self.assertEqual(set(users) - {"train_add_on.py"}, set())

    def test_the_list_names_each_task_and_why_others_are_left_out(self):
        used, left = self.task_case("apples bread"), self.task_case("violin lesson", confirm=False)
        self.assertEqual(failure_lessons.main(["list"]), 0)
        for words in (f"{used['id']}  {failure_lessons.UNDECIDED}  apples bread", f"{left['id']}  left out: {failure_lessons.NOT_CONFIRMED}"):
            self.assertIn(words, self.printed.getvalue())
        self.assertNotIn("violin", self.printed.getvalue())

    def test_review_asks_only_about_undecided_tasks_or_the_ones_named(self):
        case = self.task_case("apples bread")
        with unittest.mock.patch("builtins.input", side_effect=["a", "r"]) as asked:
            for arguments in (["review"], ["review"], ["review", case["id"]]):
                self.assertEqual(failure_lessons.main(arguments), 0)
        self.assertEqual(asked.call_count, 2)
        self.assertEqual(failure_lessons.main(["review", "case-unknown"]), 2)

    def test_a_review_that_is_broken_off_keeps_what_was_decided(self):
        self.task_case("apples bread"), self.task_case("violin lesson")
        with unittest.mock.patch("builtins.input", side_effect=["a", KeyboardInterrupt]):
            self.assertEqual(failure_lessons.main(["review"]), 130)
        self.assertEqual(len(failure_lessons.read_decisions()), 1)

    def test_clearing_removes_the_export_and_the_decisions_and_keeps_the_cases(self):
        cases = self.approved_tasks()
        failure_lessons.main(["export"])
        self.assertEqual(failure_lessons.main(["clear"]), 0)
        self.assertFalse(failure_lessons.lessons_folder().exists())
        self.assertEqual(len(fail_cases.saved_cases()), len(cases))

    def test_the_page_names_the_switch_the_commands_and_the_limits(self):
        page = (DOCS / "learning-from-failures.md").read_text(encoding="utf-8")
        for words in (f'"{failure_lessons.SWITCH}": true', "failure_lessons.py list", "failure_lessons.py review", "failure_lessons.py export",
                      "failure_lessons.py clear", f"at least {failure_lessons.FEWEST_TRAINING}", f"{failure_lessons.FEWEST_HELD_BACK} held back"):
            with self.subTest(words=words):
                self.assertIn(words, page)


if __name__ == "__main__":
    unittest.main()
