import contextlib
import json
import sys
import threading
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from quick_first_cases import CARE, DOUBLE_MEANING, EARLIER_CARE, HELP_LINES  # noqa: E402
from test_quick_first import ASK, JOB_SECONDS, PLAIN_QUESTION, REPLY, WEB_CALL, FakeTime, QuickTurns  # noqa: E402
from test_reply_tags_turns import text_of  # noqa: E402
from tool_result_cases import DID_NOT_WORK, EVERY_TOOL_CAN_SAY, READ_IN_PART, WORKED  # noqa: E402

import agent_loop  # noqa: E402
import app_actions  # noqa: E402
import brain  # noqa: E402
import tool_result_cases  # noqa: E402
import busy_voice  # noqa: E402
import attachments  # noqa: E402
import connections  # noqa: E402
import docs_reading  # noqa: E402
import drafts  # noqa: E402
import fact_check  # noqa: E402
import file_reading  # noqa: E402
import held_actions  # noqa: E402
import native_calls  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import policy  # noqa: E402
import quick_first  # noqa: E402
import reckon  # noqa: E402
import reply_rules  # noqa: E402
import research  # noqa: E402
import shopping  # noqa: E402
import tool_success  # noqa: E402
import safety  # noqa: E402
import turn_trace  # noqa: E402
import weather  # noqa: E402
import web_pages  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

BUSY = {"arty_spoken": True, "arty_quick_first": None, "arty_busy_voice": True}
RESULTS = ("1. All about lists\n   https://one.example/lists\n   python lists\n2. More lists\n   https://two.example/lists\n   python lists\n"
           "3. Lists again\n   https://three.example/lists\n   python lists")
FOUR_SECONDS = 4.0
PAGE_TEXT = "A python list holds things in order. " * 40
FETCH_CALL = {"function": {"name": "fetch__fetch", "arguments": {"url": "https://one.example/lists"}}}
CHEERFUL = ("great", "exciting", "awesome", "!", "hang tight", "almost", "nearly", "soon", "%", "minute", "second left", "promise")


def lines_in(chunks) -> list[str]:
    return [chunk["arty"]["busy_line"]["text"] for chunk in chunks if "busy_line" in (chunk.get("arty") or {})]


class Spoken:
    def __init__(self, tells_progress=True, others_may_hear=False):
        self.time, self.lines = FakeTime(), []
        self.tells_progress, self.others_may_hear = tells_progress, others_may_hear

    def say(self, line):
        self.lines.append((round(self.time.now - 1000.0, 1), line))

    def __enter__(self):
        self.patches = [unittest.mock.patch.object(busy_voice, "clock", self.time.clock),
                        unittest.mock.patch.object(busy_voice, "start_timer", self.time.start_timer)]
        for patch in self.patches:
            patch.start()
        self.voice = busy_voice.Voice(self.tells_progress, self.others_may_hear, self.say)
        self.turn = busy_voice.for_turn(self.voice)
        self.turn.__enter__()
        return self

    def __exit__(self, *error):
        self.turn.__exit__(*error)
        for patch in self.patches:
            patch.stop()

    def run(self, kind, seconds, result=None):
        with busy_voice.step(kind) as step:
            self.time.pass_by(seconds)
            if result is None:
                step.state = busy_voice.DONE
            else:
                step.came_back(result)

    def use(self, tool, seconds, result):
        with busy_voice.tool(tool) as step:
            self.time.pass_by(seconds)
            if isinstance(result, Exception):
                raise result
            step.came_back(result)

    def said(self) -> list[str]:
        return [line for _, line in self.lines]


class WhatIsSaid(unittest.TestCase):
    def test_pages_are_counted_as_they_are_read(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 1)
            turn.run(busy_voice.PAGE, 3)
            turn.run(busy_voice.PAGE, 3)
            turn.run(busy_voice.PAGE, 9)
        self.assertEqual(turn.lines, [(8.0, "I've read two of the pages and I'm on the third.")])

    def test_one_page_or_the_last_page_is_not_said_to_be_one_of_more(self):
        with Spoken() as turn:
            turn.run(busy_voice.PAGE, 7)
            turn.run(busy_voice.PAGE, 3)
            turn.time.pass_by(20)
        self.assertEqual(turn.said(), ["I've read one page and I'm on the second.",
                                       "I've read two pages and I'm still working on the answer."])

    def test_a_finished_search_is_told_while_the_results_are_read(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 2)
            turn.time.pass_by(7)
        self.assertEqual(turn.lines, [(8.0, "The search is done, I'm reading the results now.")])

    def test_the_first_page_and_a_page_that_did_not_open(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 7)
            turn.run(busy_voice.PAGE, 2, "Couldn't read it: refused.")
            turn.run(busy_voice.PAGE, 20)
            turn.run(busy_voice.PAGE, 60)
        self.assertEqual(turn.said(), ["The search is done and I'm reading the first page.",
                                       "One page couldn't be read and I'm on the next one.",
                                       "I've read one page, another couldn't be read and I'm on the next one.",
                                       "That's taking longer than usual, I'm still waiting for it."])
        with Spoken() as turn:
            turn.run(busy_voice.PAGE, 3)
            turn.run(busy_voice.PAGE, 3, "Couldn't read it: refused.")
            turn.run(busy_voice.PAGE, 3)
        self.assertEqual(turn.said(), ["I've read one page, another couldn't be read and I'm on the next one."])

    def test_failed_empty_held_waiting_and_stopped_are_said_as_that(self):
        for kind, result, line in (
                (busy_voice.SEARCH, "tool error 500: down", "The search didn't work, but I'm still working on the answer."),
                (busy_voice.SEARCH, "search is unavailable just now", "The search didn't work, but I'm still working on the answer."),
                (busy_voice.SEARCH, "No results about: lists", "The search found nothing, but I'm still working on the answer."),
                (busy_voice.kind_of("calendar_events"), "Couldn't reach the calendar.",
                 "Looking at your calendar didn't work, but I'm still working on the answer."),
                (busy_voice.STEP, held_actions.HELD_RESULT.format(summary="email Sam", seconds="10", verb="goes"), busy_voice.ON_HOLD),
                (busy_voice.STEP, "unknown tool: x", "One step didn't work, but I'm still working on the answer.")):
            with self.subTest(line=line), Spoken() as turn:
                turn.run(kind, 1, result)
                turn.time.pass_by(8)
                self.assertEqual(turn.said(), [line])
        with Spoken() as turn:
            busy_voice.waits_for_an_ok("workspace__gmail_send")
            turn.time.pass_by(8)
            self.assertEqual(turn.said(), [busy_voice.NEEDS_YOUR_OK])
        with Spoken() as turn:
            with self.assertRaises(turn_trace.StoppedByTheUser), busy_voice.step(busy_voice.STEP):
                raise turn_trace.StoppedByTheUser()
            turn.time.pass_by(8)
            self.assertEqual(turn.said(), ["One step was stopped, but I'm still working on the answer."])
        with Spoken() as turn:
            with self.assertRaises(ValueError), busy_voice.step(busy_voice.SEARCH):
                raise ValueError("broke")
            turn.time.pass_by(8)
            self.assertEqual(turn.said(), ["The search didn't work, but I'm still working on the answer."])

    def test_a_tool_that_hangs_is_waited_for_aloud_at_growing_distances(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 900)
        self.assertEqual(turn.lines, [(8.0, "I'm searching the web."),
                                      (23.0, "That's taking longer than usual, I'm still waiting for it."),
                                      (48.0, "I'm still here, give me a moment.")])

    def test_nothing_is_called_longer_than_usual_when_its_usual_time_is_not_known(self):
        with Spoken() as turn:
            turn.run(busy_voice.STEP, 900)
        self.assertEqual(turn.said(), ["I'm working on that now.", "That step is still running, and I'm waiting for it.",
                                       "I'm still here, give me a moment."])

    def test_at_most_four_lines_and_never_the_same_twice(self):
        with Spoken() as turn:
            for _ in range(40):
                turn.run(busy_voice.PAGE, 7)
        self.assertEqual(len(turn.said()), 4)
        self.assertEqual(len(set(turn.said())), 4)
        moments = [moment for moment, _ in turn.lines]
        gaps = [after - before for before, after in zip([0.0, *moments], moments)]
        self.assertEqual(gaps, [8.0, 15.0, 25.0, 40.0])
        self.assertEqual(turn.time.waiting(), [])

    def test_a_turn_without_a_tool_says_nothing_before_the_quiet_line(self):
        with Spoken() as turn:
            turn.time.pass_by(14.9)
            self.assertEqual(turn.lines, [])
            turn.time.pass_by(300)
        self.assertEqual([line for _, line in turn.lines], [busy_voice.STILL_HERE])

    def test_a_careful_turn_hears_only_the_quiet_line_once(self):
        with Spoken(tells_progress=False) as turn:
            turn.run(busy_voice.SEARCH, 12)
            turn.run(busy_voice.PAGE, 300)
        self.assertEqual(turn.lines, [(15.0, busy_voice.STILL_HERE)])

    def test_private_things_are_not_named_when_others_may_hear(self):
        for tool in quick_first.TOOL_LINES:
            for result in (None, "Couldn't do it."):
                kind = busy_voice.kind_of(tool)
                with self.subTest(tool=tool, result=result), Spoken(others_may_hear=True) as turn:
                    turn.run(kind, 9, result)
                    turn.time.pass_by(30)
                    spoken = " ".join(turn.said()).lower()
                    self.assertTrue(spoken)
                    for own in ("calendar", "email", "file", "list", "reminder", "server", "chats", "your "):
                        self.assertNotIn(own, spoken)

    def test_a_second_search_is_said_to_be_one(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 2)
            turn.run(busy_voice.SEARCH, 7)
        self.assertEqual(turn.said(), ["The search is done and I'm searching the web again."])

    def test_only_a_finished_step_is_ever_called_finished(self):
        for kind in (busy_voice.SEARCH, busy_voice.PAGE, busy_voice.STEP, *busy_voice.KIND_OF_LINE.values()):
            for state in (busy_voice.EMPTY, busy_voice.FAILED, busy_voice.STOPPED, busy_voice.WAITING, busy_voice.HELD):
                steps = [busy_voice.Step(kind, 0.0, state), busy_voice.Step(busy_voice.SEARCH, 0.0)]
                for line in [*busy_voice.true_lines(steps, 1.0), *busy_voice.true_lines(steps[:1], 1.0)]:
                    with self.subTest(line=line):
                        self.assertNotIn("I've", line)
                        self.assertNotIn("is done", line)

    def test_every_sentence_is_short_plain_and_promises_nothing(self):
        kinds = [busy_voice.SEARCH, busy_voice.PAGE, busy_voice.STEP, *busy_voice.KIND_OF_LINE.values()]
        states = (busy_voice.RUNNING, busy_voice.DONE, busy_voice.EMPTY, busy_voice.FAILED, busy_voice.STOPPED, busy_voice.WAITING,
                  busy_voice.HELD)
        lines = {busy_voice.STILL_HERE}
        for before in kinds:
            for ended in states[1:]:
                for kind in kinds:
                    for state in states:
                        steps = [busy_voice.Step(before, 0.0, ended)] * 2 + [busy_voice.Step(kind, 0.0, state)]
                        lines.update([*busy_voice.true_lines(steps, 1.0), *busy_voice.true_lines(steps, 100.0),
                                      *busy_voice.true_lines(steps[-1:], 1.0)])
        self.assertGreater(len(lines), 100)
        for line in sorted(lines):
            with self.subTest(line=line):
                self.assertLessEqual(len(line.split()), 18)
                self.assertRegex(line, r"^[A-Z][^.!?]*\.$")
                self.assertFalse([word for word in CHEERFUL if word in line.lower()])
                self.assertIsNone(reply_rules.PROMISE.search(line))


class OnlyWhatWorkedIsDone(unittest.TestCase):
    def lines_after(self, tool, result, others_may_hear=False):
        with Spoken(others_may_hear=others_may_hear) as turn:
            with contextlib.suppress(ValueError, TimeoutError):
                turn.use(tool, 1, result)
            turn.time.pass_by(7)
            turn.run(busy_voice.STEP, 60)
        return turn.said()

    def test_every_tool_with_a_done_line_has_a_shape_for_what_worked_or_is_never_told_as_done(self):
        spoken_of = set(quick_first.TOOL_LINES) | busy_voice.PAGE_TOOLS | {busy_voice.READS_THE_OPEN_PAGE}
        self.assertEqual(spoken_of - set(tool_success.WORKED), {"convert_file", "research__read_document", "workspace__read_file"})
        self.assertEqual(set(tool_success.WORKED), set(WORKED))
        self.assertEqual(spoken_of, set(DID_NOT_WORK))

    def test_a_result_that_worked_is_told_as_done(self):
        for tool, results in WORKED.items():
            for result in results:
                with self.subTest(tool=tool, result=result[:60]):
                    line = self.lines_after(tool, result)[0]
                    self.assertTrue("I've " in line or "is done" in line, line)

    def test_a_part_of_something_is_never_told_as_all_of_it(self):
        for tool, results in READ_IN_PART.items():
            for result in results:
                with self.subTest(tool=tool, result=result[-90:]):
                    self.assertFalse(tool_success.says_it_worked(tool, result))
                    line = self.lines_after(tool, result)[0]
                    self.assertRegex(line, r"^I've (?:read part of|looked through part of) ")
                    self.assertNotIn("I've read one page", line)
                    in_company = self.lines_after(tool, result, others_may_hear=True)[0]
                    self.assertRegex(in_company, r"^I've (?:read part of one page|done part of one step) ")

    def test_parts_of_pages_are_counted_as_parts(self):
        one, two = (f"Contents of https://{name}.example/:\nLists hold things." for name in ("one", "two"))
        more = "\n\n<error>Content truncated. Call the fetch tool with a start_index of 5000 to get more content.</error>"
        for results, line in (((one + more, two), "I've read parts of two pages and I'm still working on the answer."),
                              ((one + more, one + more), "I've read part of one page and I'm still working on the answer."),
                              ((one, one + more), "I've read one page and I'm still working on the answer."),
                              ((one + more, "Couldn't read https://two.example/: refused."),
                               "I've read part of one page, another couldn't be read, but I'm still working on the answer.")):
            with self.subTest(line=line), Spoken() as turn:
                for result in results:
                    turn.use("fetch__fetch", 1, result)
                turn.time.pass_by(8)
                self.assertEqual(turn.said(), [line])

    def test_a_failure_an_empty_result_a_timeout_and_an_exception_are_never_told_as_done(self):
        for tool, results in DID_NOT_WORK.items():
            for result in (*results, *EVERY_TOOL_CAN_SAY, TimeoutError("timed out"), ValueError("broke")):
                for others_may_hear in (False, True):
                    with self.subTest(tool=tool, result=str(result)[:80]):
                        lines = self.lines_after(tool, result, others_may_hear)
                        self.assertTrue(lines)
                        self.assertNotRegex(" ".join(lines), r"I've|is done|reading the results")

    def test_the_tools_own_words_for_a_success_are_known(self):
        forecast = {"current": {"temperature_2m": 9, "weather_code": 0, "wind_speed_10m": 5}}
        made = {"calculate": reckon.calculate("12 * 15"), "convert_units": reckon.convert_units(5, "miles", "km")}
        with unittest.mock.patch.object(weather, "get_json", return_value=forecast):
            made["weather"] = weather.forecast(1)
        with unittest.mock.patch.object(weather, "get_json", return_value={}):
            self.assertFalse(tool_success.says_it_worked("weather", weather.forecast(1)))
        for tool, text in made.items():
            with self.subTest(tool=tool, text=text):
                self.assertTrue(tool_success.says_it_worked(tool, text))

    def told_after_reading(self, name, text):
        tool, result = "read_attached_file", native_calls.capped_tool_result(file_reading.marked(text))
        self.assertIn(name, result)
        return self.lines_after(tool, result)[0].partition(" and ")[0]

    def test_a_document_is_told_as_read_only_when_the_reader_gave_all_of_it(self):
        meta = {"path": "x", "name": "notes.docx"}
        for length, told in ((40, "I've read the file"), (file_reading.WORD_CHARS_PER_READ - 5, "I've read part of the file"),
                             (198_889, "I've read part of the file")):
            document = unittest.mock.Mock(text="a" * length, cut_off=False)
            with self.subTest(length=length), unittest.mock.patch.object(file_reading.word_files, "read_word_file", return_value=document):
                self.assertEqual(self.told_after_reading("notes.docx", file_reading.read_word(meta, None)), told)
        document = unittest.mock.Mock(text="a" * 90, cut_off=True)
        with unittest.mock.patch.object(file_reading.word_files, "read_word_file", return_value=document):
            self.assertEqual(self.told_after_reading("notes.docx", file_reading.read_word(meta, None)), "I've read part of the file")
        document.cut_off = False
        with unittest.mock.patch.object(file_reading.word_files, "read_word_file", return_value=document):
            self.assertEqual(self.told_after_reading("notes.docx", file_reading.read_word(meta, 50)), "I've read part of the file")

    def test_a_scan_that_the_vision_model_said_nothing_about_was_not_read(self):
        described = "The scan is a bill for three lists."
        nothing = "(the vision model gave no description)"
        for looks, told in (([described, described], "I've read the file"), ([described, nothing], "I've read part of the file"),
                            ([nothing, described], "I've read part of the file"), ([nothing, nothing], "I'm still working on the answer.")):
            with self.subTest(looks=looks), unittest.mock.patch.object(file_reading.pdf_reader, "page_count", return_value=len(looks)), \
                    unittest.mock.patch.object(file_reading.pdf_reader, "page_texts", return_value=[""] * len(looks)), \
                    unittest.mock.patch.object(file_reading, "scanned_text", side_effect=looks):
                text = file_reading.read_pdf({"path": "x", "name": "notes.pdf"}, None, True, max_scanned=len(looks))[0]
                self.assertEqual(self.told_after_reading("notes.pdf", text), told)
        with unittest.mock.patch.object(connections, "http_json", return_value={"message": {"content": ""}}), \
                unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(attachments, "vision_model", return_value={"name": "seer:9b"}), \
                unittest.mock.patch.object(attachments.models, "make_room"), \
                unittest.mock.patch.object(attachments.models, "for_runner", side_effect=lambda _config, body: body):
            self.assertEqual(attachments.look([], "What is it?"), nothing)

    def test_a_pdf_is_told_as_read_only_when_every_page_was(self):
        page, scan = "Lists hold things in order.", ""
        for pages, told in (([page] * 2, "I've read the file"), ([page, scan], "I've read part of the file"),
                            ([scan, page], "I've read part of the file"), ([page] * 7, "I've read part of the file"),
                            ([page * 700], "I've read part of the file")):
            with self.subTest(pages=len(pages)), unittest.mock.patch.object(file_reading.pdf_reader, "page_count", return_value=len(pages)), \
                    unittest.mock.patch.object(file_reading.pdf_reader, "page_texts", side_effect=lambda _path, first, last: pages[first - 1:last]):
                self.assertEqual(self.told_after_reading("notes.pdf", file_reading.read_pdf({"path": "x", "name": "notes.pdf"}, None, None)[0]), told)

    def told_after_a_page(self, tool, read, html, **arguments):
        page = web_pages.Page(self.ADDRESS, self.ADDRESS, 200, html, datetime.now().astimezone(), arguments.pop("cut_short", False))
        fetcher = unittest.mock.Mock(**{"fetch.return_value": page})
        return self.lines_after(tool, read({"url": self.ADDRESS, **arguments}, fetcher))[0].partition(" and ")[0]

    ADDRESS = "https://one.example/lists"

    def test_a_page_is_told_as_read_only_when_all_of_its_text_came_back(self):
        short, long = "Lists hold things in order. " * 20, "Lists hold things in order.\n" * 900

        def read_page(given, fetcher):
            return shopping.read_web_page(given["url"], "lists", fetcher=fetcher)
        whole, part = "I've read one page", "I've read part of one page"
        for tool, read in (("fetch__fetch", shopping.fetch_tool_text), ("read_web_page", read_page)):
            with self.subTest(tool=tool):
                self.assertEqual(self.told_after_a_page(tool, read, short), whole)
                self.assertEqual(self.told_after_a_page(tool, read, long), part)
                self.assertEqual(self.told_after_a_page(tool, read, short, cut_short=True), part)
        self.assertEqual(self.told_after_a_page("fetch__fetch", shopping.fetch_tool_text, long, max_length=90_000), whole)
        self.assertEqual(self.told_after_a_page("fetch__fetch", shopping.fetch_tool_text, short, start_index=200), part)

    def test_a_long_email_says_that_it_was_cut(self):
        item = {"uid": 7, "name": "Sam", "address": "sam@one.example", "date": "Monday", "subject": "Hello"}
        for length, told in ((40, "I've looked through your email"), (9000, "I've looked through part of your email")):
            with self.subTest(length=length), unittest.mock.patch.object(app_actions, "_mail_settings"), \
                    unittest.mock.patch.object(app_actions.mail_box, "message", return_value={**item, "body": "a" * length}):
                self.assertEqual(self.lines_after("email_read", app_actions.email_read({"message": 7}))[0].partition(" and ")[0], told)

    def test_a_result_nobody_can_judge_says_nothing_about_being_done(self):
        with Spoken() as turn:
            turn.use("research__read_document", 1, "Chapter one. It was a dark night.")
            turn.time.pass_by(8)
        self.assertEqual(turn.said(), ["I'm still working on the answer."])
        with Spoken() as turn:
            turn.use("workspace__browser_open", 1, "<html>")
            turn.run(busy_voice.PAGE, 8)
        self.assertEqual(turn.said(), ["I'm reading another page."])
        with Spoken() as turn:
            with busy_voice.tool("calendar_events"):
                turn.time.pass_by(1)
            turn.time.pass_by(8)
        self.assertEqual(turn.said(), ["I'm still working on the answer."])

    def test_a_page_that_only_says_why_it_could_not_be_read_is_not_read(self):
        long_link = "https://one.example/" + "a" * 500
        self.assertEqual(busy_voice.page_state(f"Couldn't read {long_link}: the site answered with error 404."), busy_voice.FAILED)
        self.assertEqual(busy_voice.page_state(PAGE_TEXT), busy_voice.DONE)


def opened(address):
    return f"{tool_result_cases.WEB_PAGE}\n\nLists | {address}\n\nPage text:\nLists hold things."


class OnePageIsOnePage(unittest.TestCase):
    ONE, TWO = "https://one.example/lists", "https://two.example/lists"

    def test_opening_a_page_and_then_reading_it_is_one_page(self):
        with Spoken() as turn:
            turn.use("workspace__browser_open", 1, opened(self.ONE))
            turn.use("workspace__browser_read", 1, opened(self.ONE + "#part"))
            turn.time.pass_by(8)
        self.assertEqual(turn.said(), ["I've read one page and I'm still working on the answer."])

    def test_the_same_page_through_another_tool_is_one_page(self):
        with Spoken() as turn:
            turn.use("workspace__browser_open", 1, opened(self.ONE))
            turn.use("fetch__fetch", 1, f"Contents of {self.ONE}/:\nLists hold things.")
            turn.use("read_web_page", 1, tool_result_cases.WORKED["read_web_page"][0])
            turn.run(busy_voice.PAGE, 8)
        self.assertEqual(turn.said(), ["I've read one page and I'm on the second."])

    def test_two_pages_that_were_opened_and_read_are_two(self):
        with Spoken() as turn:
            for address in (self.ONE, self.TWO):
                turn.use("workspace__browser_open", 1, opened(address))
                turn.use("workspace__browser_read", 1, opened(address))
            turn.time.pass_by(8)
        self.assertEqual(turn.said(), ["I've read two pages and I'm still working on the answer."])

    def test_the_open_page_that_is_being_read_is_not_called_the_next_one(self):
        with Spoken() as turn:
            turn.use("workspace__browser_open", 1, opened(self.ONE))
            turn.use("workspace__browser_read", 8, opened(self.ONE))
        self.assertEqual(turn.said(), ["I've read one page and I'm reading the page that's open."])

    def test_an_open_page_that_could_not_be_read_again_is_not_another_page_that_did_not_open(self):
        with Spoken() as turn:
            turn.use("workspace__browser_open", 1, opened(self.ONE))
            turn.use("workspace__browser_read", 1, "browser error: gone")
            turn.time.pass_by(8)
        self.assertEqual(turn.said(), ["Reading the page that's open didn't work, but I'm still working on the answer."])


class WhenItStaysQuiet(unittest.TestCase):
    def heard(self, turn, text="Lists hold things."):
        busy_voice.hearing(lambda _: None)(text)

    def test_the_answer_drops_what_was_still_to_come(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 7.9)
            self.heard(turn)
            turn.time.pass_by(300)
            self.assertEqual(turn.lines, [])
            self.assertEqual(turn.time.waiting(), [])

    def test_a_tool_after_a_first_piece_of_the_answer_may_be_told_again(self):
        with Spoken() as turn:
            turn.time.pass_by(5)
            self.heard(turn)
            turn.time.pass_by(20)
            turn.run(busy_voice.SEARCH, 3)
        self.assertEqual(turn.lines, [(25.0, "I'm searching the web.")])

    def test_an_answer_that_is_being_written_is_not_talked_over(self):
        with Spoken() as turn:
            draft = drafts.Draft(lambda _: None, str, lambda _: None)
            busy_voice.writes_with(draft)
            turn.run(busy_voice.SEARCH, 1)
            draft.start_round(True)
            draft.feed("Python lists hold", lambda _: False)
            turn.time.pass_by(60)
            self.assertEqual(turn.lines, [])

    def test_after_a_stop_and_after_the_end_nothing_is_said(self):
        trace = turn_trace.TurnTrace()
        with turn_trace.tracing(trace), Spoken() as turn:
            with busy_voice.step(busy_voice.SEARCH):
                turn.time.pass_by(9)
                self.assertEqual(turn.voice.shown()["busy_line"]["text"], "I'm searching the web.")
                trace.cancel()
                self.assertEqual(turn.voice.shown(), {})
                turn.time.pass_by(300)
        turn.time.pass_by(300)
        self.assertEqual(len(turn.lines), 1)
        turn.voice.speak_if_still_silent()
        self.assertEqual(len(turn.lines), 1)

    def test_after_the_end_nothing_is_said_even_without_a_stop(self):
        with Spoken() as turn:
            turn.voice.started(busy_voice.SEARCH)
            turn.time.pass_by(1)
        turn.time.now += 300
        turn.voice.speak_if_still_silent()
        self.assertEqual((turn.lines, turn.voice.said, turn.time.waiting()), ([], [], []))

    def test_a_poll_no_longer_shows_a_line_once_the_answer_has_started(self):
        with Spoken() as turn, busy_voice.step(busy_voice.SEARCH):
            turn.time.pass_by(8)
            self.assertIn("busy_line", turn.voice.shown())
            turn.voice.heard(lambda _: None, "Lists hold things.")
            self.assertEqual(turn.voice.shown(), {})

    def test_a_step_inside_a_step_is_not_told_as_another_one(self):
        with Spoken() as turn:
            with busy_voice.step(busy_voice.SEARCH) as outer:
                turn.run(busy_voice.PAGE, 1)
                self.assertEqual([step.kind for step in turn.voice.steps], [busy_voice.SEARCH])
                turn.time.pass_by(8)
                outer.state = busy_voice.DONE
            turn.run(busy_voice.PAGE, 1)
        self.assertEqual(turn.said(), ["I'm searching the web."])
        self.assertEqual([step.kind for step in turn.voice.steps], [busy_voice.SEARCH, busy_voice.PAGE])

    def test_a_line_is_shown_to_a_poll_only_while_it_is_fresh(self):
        with Spoken() as turn, busy_voice.step(busy_voice.SEARCH):
            self.assertEqual(turn.voice.shown(), {})
            turn.time.pass_by(8)
            self.assertEqual(turn.voice.shown(), {"busy_line": {"id": 1, "text": "I'm searching the web."}})
            turn.time.pass_by(busy_voice.SHOWN_SECONDS + 1)
            self.assertEqual(turn.voice.shown(), {})

    def test_the_first_line_counts_as_a_sound_but_not_as_the_answer(self):
        with Spoken() as turn:
            with unittest.mock.patch.object(quick_first, "is_speaking", return_value=True):
                turn.time.pass_by(1)
                self.heard(turn, quick_first.LOOK_UP_LINE)
            turn.run(busy_voice.SEARCH, 9)
        self.assertEqual(turn.lines, [(9.0, "I'm searching the web.")])

    def test_a_line_waits_when_the_first_line_took_the_turn_to_speak(self):
        opening = quick_first.Opening()
        with unittest.mock.patch.object(quick_first, "clock", busy_voice.clock), quick_first.for_turn(opening), Spoken() as turn:
            turn.time.pass_by(7)
            opening.turns_to_speak.take(busy_voice.clock())
            turn.run(busy_voice.SEARCH, 9)
        self.assertEqual(turn.lines, [(12.0, "I'm searching the web.")])

    def test_a_draft_begun_after_a_line_knows_it(self):
        with Spoken() as turn:
            turn.run(busy_voice.SEARCH, 9)
            draft = drafts.Draft(lambda _: None, str, lambda _: None)
            busy_voice.writes_with(draft)
        self.assertEqual(draft.heard_while_waiting, {"I'm searching the web."})

    def test_without_a_voice_the_steps_and_the_text_pass_straight_through(self):
        def send(_):
            return None
        self.assertIs(busy_voice.hearing(send), send)
        with busy_voice.step(busy_voice.SEARCH) as step:
            self.assertEqual(step.came_back("Found it."), "Found it.")
        busy_voice.waits_for_an_ok("weather")

    def test_the_answer_does_not_repeat_a_line_or_add_holding_words(self):
        for opening in ("I'm searching the web. ", "One moment. ", "Checking the weather now. "):
            with self.subTest(opening=opening):
                sent, draft = [], drafts.Draft(lambda text: sent.append(text), str, lambda _: None)
                draft.heard_while_waiting.add("I'm searching the web.")
                draft.start_round(True)
                draft.feed(f"{opening}{REPLY} ", lambda _: False)
                self.assertTrue("".join(sent).startswith("They hold hands."))
                self.assertEqual(draft.finish(f"{opening}{REPLY}"), REPLY)


class BusyTurns(QuickTurns):
    def setUp(self):
        super().setUp()
        self.config["lookups"] = []
        for patch in (unittest.mock.patch.object(busy_voice, "clock", self.time.clock),
                      unittest.mock.patch.object(busy_voice, "start_timer", self.time.start_timer)):
            patch.start()
            self.addCleanup(patch.stop)

    def busy(self, text=PLAIN_QUESTION, before=(), **fields):
        return self.spoken(text, before, **{**BUSY, **fields})

    def tools_take(self, seconds, answers=()):
        waiting = list(answers)

        def call(*_args, **_named):
            self.time.pass_by(seconds)
            return waiting.pop(0) if waiting else PAGE_TEXT
        return unittest.mock.patch.object(connections.hub, "call", side_effect=call)


class ASpokenTurn(BusyTurns):
    def test_the_lines_go_out_beside_the_reply_and_never_in_it(self):
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        self.before_writing = [0.0, 10.0]
        with self.tools_take(1, [RESULTS]):
            chunks = self.busy()
        self.assertEqual(lines_in(chunks), ["The search is done, I'm reading the results now."])
        self.assertEqual(text_of(chunks), REPLY)
        self.assertEqual(self.kept(), [REPLY])
        told = json.dumps(self.engine.main_bodies())
        self.assertNotIn("reading the results", told)
        first_text = next(index for index, chunk in enumerate(chunks) if chunk["choices"] and chunk["choices"][0]["delta"].get("content"))
        self.assertLess(next(index for index, chunk in enumerate(chunks) if lines_in([chunk])), first_text)

    def test_nothing_changes_without_the_field_or_out_of_a_spoken_turn(self):
        for fields in ({"arty_busy_voice": None}, {"arty_busy_voice": False}, {"arty_busy_voice": "yes"}, {"arty_spoken": None},
                       {"response_format": {"type": "json_object"}}):
            with self.subTest(fields=fields):
                self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
                self.before_writing = [0.0, 100.0]
                with self.tools_take(100, [RESULTS]):
                    self.assertEqual(lines_in(self.busy(**fields)), [])
                self.assertEqual(self.time.waiting(), [])

    def test_the_request_to_the_model_is_the_same_with_the_field(self):
        sent = []
        for asked in (True, False):
            self.engine.bodies.clear()
            self.raw_chat(arty_spoken=True, arty_busy_voice=asked)
            sent.append(json.dumps(self.engine.bodies))
        self.assertEqual(*sent)

    def test_a_message_that_may_need_care_gets_only_the_quiet_line(self):
        for text in ("My wife left me yesterday.", "Je veux mourir.", "How tall is a tower?", "Find me the best phone and compare them"):
            with self.subTest(text=text):
                self.engine.replies, self.before_writing = [REPLY], [60.0]
                is_answered_at_once = safety.check(text) is not None
                self.assertEqual(lines_in(self.busy(text)), [] if is_answered_at_once else [busy_voice.STILL_HERE])
                self.assertIn(lines_in(self.busy("What is the capital of France?", [{"role": "user", "content": text}])),
                              ([busy_voice.STILL_HERE], []))

    def test_only_ordinary_messages_are_told_progress(self):
        def tells(*texts):
            return brain.voice_while_busy(BUSY, [{"role": "user", "content": text} for text in texts], True).tells_progress
        self.assertTrue(tells(ASK))
        self.assertTrue(tells("Thanks", PLAIN_QUESTION))
        self.assertEqual([text for text in CARE + HELP_LINES + EARLIER_CARE + DOUBLE_MEANING if tells(text) or tells(text, ASK)], [])

    def test_a_group_or_a_passed_on_message_counts_as_others_listening(self):
        group = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": ASK}]
        self.assertTrue(brain.voice_while_busy(BUSY, group, True).others_may_hear)
        self.assertFalse(brain.voice_while_busy(BUSY, group[1:], True).others_may_hear)

    def test_words_passed_on_from_someone_else_count_as_others_listening(self):
        asked = {"role": "user", "content": ASK}
        noted = [{"role": "system", "content": person_memory.OTHER_PERSON_NOTE}, asked]
        quoted = [asked, {"role": "user", "content": f"{passed_on.HEADING}\n> {ASK}"}]
        for messages in (noted, quoted):
            self.assertFalse(person_memory.is_shared_place(messages))
            self.assertTrue(brain.voice_while_busy(BUSY, messages, True).others_may_hear)

    def test_an_agent_turn_has_no_voice(self):
        for headers, has_a_voice in (({}, True), ({"X-Arty-Client-Tools": "1", "X-Arty-Agent": "1"}, False)):
            with self.subTest(headers=headers), unittest.mock.patch.object(busy_voice, "for_turn", wraps=busy_voice.for_turn) as begun:
                self.busy(headers=headers)
                self.assertEqual([call.args[0] is not None for call in begun.call_args_list], [has_a_voice])

    def test_only_the_job_that_answers_has_a_voice_not_one_that_follows_it(self):
        for resumed in (False, True):
            jobs, voice = brain.ChatJobs(), busy_voice.Voice(True)
            claimed = brain.turn_records.TurnRecord("", 0.0), resumed
            with self.subTest(resumed=resumed), unittest.mock.patch.object(brain.turn_records.records, "claim", return_value=claimed), \
                    unittest.mock.patch.object(brain, "threading"):
                job_id = jobs.start([{"role": "user", "content": ASK}], "Arty", voice=voice)
            self.assertEqual(jobs.voices, {} if resumed else {job_id: voice})

    def slow_check(self, answer, *_rest):
        self.time.pass_by(120)
        return answer

    def test_no_line_follows_the_start_of_the_answer_while_it_is_checked(self):
        self.engine.replies = [f"{REPLY}\n"]
        with unittest.mock.patch.object(brain, "be_honest", side_effect=self.slow_check):
            self.assertEqual(lines_in(self.busy()), [])
            said = []
            voice = busy_voice.Voice(True, say=said.append)
            jobs, record = brain.ChatJobs(), brain.turn_records.TurnRecord("", 0.0)
            jobs.voices["job"] = voice
            jobs._answer_job("job", [{"role": "user", "content": PLAIN_QUESTION}], "Arty", "voice", False, brain.NO_CALLER, record,
                             None, None, True)
        self.assertEqual((record.answer, said), (REPLY, []))

    def test_a_long_first_sentence_that_is_being_written_is_not_interrupted(self):
        self.engine.replies, self.piece_seconds = ["Python lists hold things " + "in order and " * 20 + "that is all."], 3.0
        chunks = self.busy()
        self.assertEqual((lines_in(chunks), text_of(chunks)), ([], self.engine.replies[0]))

    def test_an_approval_card_ends_the_wait(self):
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        with self.tools_take(1), unittest.mock.patch.object(agent_loop.policy, "web_read_reason", return_value="search for lists"):
            chunks = self.busy()
        self.time.pass_by(300)
        self.assertEqual(lines_in(chunks), [])
        self.assertIn(policy.QUESTION_START, text_of(chunks))

    def test_a_tool_held_for_an_ok_is_told_as_that_until_the_card_is_out(self):
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        card_out = brain.approval_reply

        def slow_card(*given):
            self.time.pass_by(9)
            return card_out(*given)
        with self.tools_take(1), unittest.mock.patch.object(agent_loop.policy, "web_read_reason", return_value="search for lists"), \
                unittest.mock.patch.object(brain, "approval_reply", side_effect=slow_card):
            self.assertEqual(lines_in(self.busy()), [busy_voice.NEEDS_YOUR_OK])

    def test_a_calendar_that_fails_is_told_as_that(self):
        self.config["lookups"] = [{"pattern": "calendar", "tool": "calendar_events", "arguments": {"days": 7}}]
        self.before_writing = [14.0]
        with unittest.mock.patch.object(native_calls, "run_native", return_value=("Couldn't reach the calendar.", None)):
            self.assertEqual(lines_in(self.busy("Is anything on my calendar?")),
                             ["Looking at your calendar didn't work, but I'm still working on the answer."])

    def test_a_refused_tool_is_never_told_as_run(self):
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        self.before_writing = [0.0, 20.0]
        with self.tools_take(1) as called, unittest.mock.patch.object(agent_loop.tool_sandbox, "refusal", return_value="Refused: no."):
            self.assertEqual(lines_in(self.busy()), [busy_voice.STILL_HERE])
        called.assert_not_called()

    def test_quick_web_research_counts_its_pages(self):
        results = RESULTS.replace("python lists", "who won the world cup")

        def slow_page(*_args):
            self.time.pass_by(9)
            return PAGE_TEXT
        with self.tools_take(1, [results]), unittest.mock.patch.object(research, "read_page", side_effect=slow_page):
            chunks = self.busy("Who won the World Cup?")
        self.assertEqual(lines_in(chunks), ["The search is done and I'm reading the first page."])
        self.assertNotIn("reading the first page", text_of(chunks))

    def test_both_fields_together_say_the_first_line_and_then_the_progress(self):
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        with self.tools_take(9.5, [RESULTS]):
            chunks = self.busy(arty_quick_first=True)
        self.assertEqual(text_of(chunks), f"{quick_first.LOOK_UP_LINE}\n\n{REPLY}")
        self.assertEqual(lines_in(chunks), ["I'm searching the web."])

    def lines_with_a_tool_call_at(self, moment):
        self.time.now, heard = 1000.0, []
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        self.before_writing = [moment, 0.0]
        say_busy, say_first = busy_voice.Voice.say_line, drafts.Draft.say_first

        def noting(say):
            def said(speaker, line):
                heard.append((self.time.now - 1000.0, line))
                return say(speaker, line)
            return said
        with self.tools_take(20, [RESULTS]), unittest.mock.patch.object(busy_voice.Voice, "say_line", noting(say_busy)), \
                unittest.mock.patch.object(drafts.Draft, "say_first", noting(say_first)):
            chunks = self.busy(arty_quick_first=True)
        return heard, text_of(chunks)

    def test_two_spoken_lines_are_never_closer_than_four_seconds(self):
        for tenths in range(0, 420, 5):
            with self.subTest(moment=tenths / 10):
                heard, _ = self.lines_with_a_tool_call_at(tenths / 10)
                moments = [moment for moment, _ in heard]
                self.assertTrue(moments)
                self.assertTrue(all(after - before >= FOUR_SECONDS for before, after in zip(moments, moments[1:])), heard)

    def test_the_later_line_is_dropped_and_not_kept_as_said(self):
        for moment in (16.0, 16.2, 16.5):
            with self.subTest(moment=moment):
                heard, text = self.lines_with_a_tool_call_at(moment)
                self.assertEqual(heard[0], (16.0, busy_voice.STILL_HERE))
                self.assertNotIn(quick_first.LOOK_UP_LINE, [line for _, line in heard])
                self.assertEqual(text, REPLY)
        heard, text = self.lines_with_a_tool_call_at(20.0)
        self.assertEqual([line for _, line in heard][:2], [busy_voice.STILL_HERE, quick_first.LOOK_UP_LINE])
        self.assertEqual(text, f"{quick_first.LOOK_UP_LINE}\n\n{REPLY}")

    def test_a_stop_while_a_tool_hangs_ends_the_lines(self):
        turn = {"turn_id": "turn-busy-0001", "chat_id": "chat-busy-0001"}
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]

        def hangs(*_args, **_named):
            self.time.pass_by(9)
            self.request("POST", f"/v1/chat/turns/{turn['turn_id']}/stop", body={"chat_id": turn["chat_id"]})
            self.time.pass_by(800)
            return RESULTS
        with unittest.mock.patch.object(connections.hub, "call", side_effect=hangs):
            chunks = self.busy(**turn)
        self.assertEqual(lines_in(chunks), ["I'm searching the web."])
        self.assertEqual(text_of(chunks), agent_loop.USER_STOPPED_ANSWER)

    def test_a_chat_job_shows_the_line_until_the_answer_starts(self):
        self.engine.replies = [{"content": "", "tool_calls": [WEB_CALL]}, REPLY]
        polled, may_go_on = threading.Event(), threading.Event()

        def slow(*_args, **_named):
            self.time.pass_by(8)
            polled.set()
            may_go_on.wait(JOB_SECONDS)
            return RESULTS
        with unittest.mock.patch.object(connections.hub, "call", side_effect=slow), \
                unittest.mock.patch.object(brain, "threading", threading):
            _, body = self.request("POST", "/v1/chat/jobs", body={"messages": [{"role": "user", "content": PLAIN_QUESTION}], **BUSY})
            job_id = json.loads(body)["id"]
            self.assertTrue(polled.wait(JOB_SECONDS))
            job = json.loads(self.request("GET", f"/v1/chat/jobs/{job_id}")[1])
            self.assertEqual(job["busy_line"], {"id": 1, "text": "I'm searching the web."})
            self.assertEqual(job.get("partial", ""), "")
            may_go_on.set()
            until = time.monotonic() + JOB_SECONDS
            while job["status"] == "running" and time.monotonic() < until:
                job = json.loads(self.request("GET", f"/v1/chat/jobs/{job_id}")[1])
        self.assertEqual((job["answer"], "busy_line" in job), (REPLY, False))
        self.assertEqual(brain.chat_jobs.voices, {})


class StepsOfTheOtherPlaces(unittest.TestCase):
    def test_a_docs_page_is_read_only_when_it_gave_a_usable_text(self):
        address = "https://docs.python.org/3/tutorial/datastructures.html"
        found = f"1. Python lists\n   {address}\n   python lists"
        for page, state in ((f"Contents of {address}:\n{PAGE_TEXT}", busy_voice.DONE), ("", busy_voice.FAILED), ("Too short.", busy_voice.FAILED),
                            (f"Couldn't read {address}: {'it took too long, ' * 40}", busy_voice.FAILED)):
            with self.subTest(page=page[:40]), Spoken() as turn, \
                    unittest.mock.patch.object(docs_reading, "page_to_read", return_value=address):
                docs_reading.read_top_page(found, "How do python lists work?", lambda _: page, lambda _: [])
                self.assertEqual([(step.kind, step.state) for step in turn.voice.steps], [(busy_voice.PAGE, state)])

    def test_a_docs_page_that_is_longer_than_what_was_fetched_is_read_in_part(self):
        address = "https://docs.python.org/3/tutorial/datastructures.html"
        page = f"Contents of {address}:\n{PAGE_TEXT}{shopping.FETCH_MORE_NOTE.format(start=30000)}"
        with Spoken() as turn, unittest.mock.patch.object(docs_reading, "page_to_read", return_value=address):
            docs_reading.read_top_page(f"1. Python lists\n   {address}\n   python lists", "How do python lists work?", lambda _: page, lambda _: [])
        self.assertEqual([step.state for step in turn.voice.steps], [busy_voice.PART])

    def test_a_fact_search_is_done_empty_or_failed_as_it_really_went(self):
        for found, state in ((fact_check.Found(RESULTS), busy_voice.DONE), (fact_check.Found("", fact_check.FOUND_NOTHING), busy_voice.EMPTY),
                             (fact_check.Found("", fact_check.TOO_SLOW), busy_voice.FAILED),
                             (fact_check.Found("", fact_check.NOT_WORKING), busy_voice.FAILED),
                             (fact_check.Found("<html>"), busy_voice.UNSURE)):
            check = unittest.mock.Mock(decision=unittest.mock.Mock(unclear=False, query="lists"), seconds_left=9.0, spoken=True, pieces=[])
            with self.subTest(found=found), Spoken() as turn, unittest.mock.patch.object(fact_check, "search", return_value=found):
                fact_check.TurnFacts.search_first(check)
                self.assertEqual([(step.kind, step.state) for step in turn.voice.steps], [(busy_voice.SEARCH, state)])

    def test_an_app_action_is_one_step_and_is_never_told_as_done(self):
        def slow(*_args):
            turn.time.pass_by(9)
            return "Sent to Sam."
        asked = unittest.mock.Mock(chat_approved=None, **{"run.background": False})
        with Spoken() as turn, unittest.mock.patch.object(agent_loop.app_actions, "prepare", return_value=unittest.mock.Mock(card="email Sam", needs_own_words=())), \
                unittest.mock.patch.object(agent_loop, "typed_by_user", return_value=[]), \
                unittest.mock.patch.object(agent_loop, "with_auto_ask", return_value="email Sam"), \
                unittest.mock.patch.object(agent_loop, "holds_for_approval", return_value=False), \
                unittest.mock.patch.object(agent_loop, "is_asked_here", return_value=False), \
                unittest.mock.patch.object(held_actions, "hold_or_run", side_effect=slow):
            self.assertEqual(agent_loop.run_app_action(asked, {}, [], "email_send", {"to": "sam@example.org", "subject": "x", "body": "y"}), ("Sent to Sam.", None))
            turn.time.pass_by(16)
        self.assertEqual([(step.kind, step.state) for step in turn.voice.steps], [(busy_voice.STEP, busy_voice.UNSURE)])
        self.assertEqual(turn.said(), ["I'm working on that now.", "I'm still working on the answer."])


class ResearchSteps(unittest.TestCase):
    def test_a_page_that_gave_nothing_is_not_counted_as_read(self):
        seen = []

        def call(name, arguments, *_rest):
            if name == "research__web_search":
                return RESULTS
            seen.append([(step.kind, step.state) for step in busy_voice_turn.voice.steps])
            return "" if "two.example" in arguments["url"] else PAGE_TEXT
        with Spoken() as busy_voice_turn:
            research.gather("python lists", call, lambda *_: "note", 3, False)
            states = [step.state for step in busy_voice_turn.voice.steps]
        self.assertEqual(states, ["done", "done", "failed", "done"])
        self.assertEqual(seen[-1][-1], (busy_voice.PAGE, busy_voice.RUNNING))

    def test_a_page_that_research_cut_is_read_in_part(self):
        pages = {"one": PAGE_TEXT * 9, "two": f"{PAGE_TEXT}\n... [900 characters cut] ...\n{PAGE_TEXT}", "three": PAGE_TEXT}

        def call(name, arguments, *_rest):
            if name == "research__web_search":
                return RESULTS
            return next(text for site, text in pages.items() if f"{site}.example" in arguments["url"])
        with Spoken() as turn:
            research.gather("python lists", call, lambda *_: "note", 3, False)
        self.assertEqual([step.state for step in turn.voice.steps], ["done", busy_voice.PART, busy_voice.PART, "done"])


if __name__ == "__main__":
    unittest.main()
