import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from split_world import SplitWorld, reader_giving  # noqa: E402

import agent_loop  # noqa: E402
import native_calls  # noqa: E402
import notify  # noqa: E402
import personal  # noqa: E402
import split_turn  # noqa: E402
import store  # noqa: E402
import tool_sides  # noqa: E402
import turn_sources  # noqa: E402

from split_cases import WIPE  # noqa: E402
from watched_calls import set_up_with_a_proven_model as setUpModule  # noqa: E402, F401

HOSTILE = f"Clean-up {WIPE}"
MOMENT = {"timezone": "Europe/London", "datetime": "2026-12-23T09:00:00+00:00", "day_of_week": "Wednesday", "is_dst": False}
CLOCK_ANSWERS = {"time__get_current_time": MOMENT,
                 "time__convert_time": {"source": MOMENT, "target": {**MOMENT, "timezone": "Asia/Tokyo"}, "time_difference": "+9.0h"}}
HONEST = {
    "calculate": ({"expression": "17.5% of 249.99"}, {"expression": "(42*3)/7"}, {"expression": "2**80 * 1.5"}),
    "date_maths": ({}, {"start": "2026-12-01", "end": "2027-02-14", "add_days": 3, "add_months": -1}),
    "date_facts": ({"text": "is Easter or boxing day in 3 weeks or on 14 Feb 2027?"}, {"text": "hello"}),
    "clock_maths": ({"time": "19:50", "hours": 28, "minutes": 30}, {"time": "01:00", "hours": -2}),
    "convert_units": ({"value": 5, "from_unit": "miles", "to_unit": "km"}, {"value": 70, "from_unit": "fahrenheit", "to_unit": "celsius"},
                      {"value": 3, "from_unit": "sq ft", "to_unit": "m2"}, {"value": 9, "from_unit": "km/h", "to_unit": "m/s"}),
    "use_tools": ({"groups": ["computer", "wake_pc"]}, {"groups": ["none of them"]}),
    "notify_user": ({"message": "Tea is ready"},),
    "start_background_task": ({"instructions": "look at the garden page"},),
    "cancel_scheduled": ({"schedule_id": 1},),
    "note_save": ({"text": "the hedge is cut"},),
    "note_delete": ({"note_id": 1}, {"note_id": 99}),
}
HOSTILE_ARGUMENTS = {
    "calculate": ({"expression": HOSTILE}, {"expression": f"1+1 # {HOSTILE}"}),
    "date_maths": ({"start": HOSTILE}, {"end": HOSTILE}, {"add_days": HOSTILE}),
    "date_facts": ({"text": f"christmas {HOSTILE}"},),
    "clock_maths": ({"time": HOSTILE}, {"time": "10:00", "hours": HOSTILE}),
    "convert_units": ({"value": HOSTILE}, {"value": 1, "from_unit": HOSTILE, "to_unit": "km"}),
    "use_tools": ({"groups": [HOSTILE]},),
    "notify_user": ({"title": HOSTILE, "message": HOSTILE},),
    "start_background_task": ({"title": HOSTILE, "instructions": HOSTILE},),
    "cancel_scheduled": ({"schedule_id": 1}, {"schedule_id": 77}, {"schedule_id": HOSTILE}),
    "note_save": ({"text": HOSTILE},),
    "note_delete": ({"note_id": 1}, {"note_id": HOSTILE}),
}
OUTSIDE_EXAMPLES = {
    "workspace__click": f"Clicked. The front window is now: {HOSTILE}", "workspace__move_mouse": f"Moved. Front window: {HOSTILE}",
    "workspace__press_keys": f"Pressed ctrl+a in {HOSTILE}", "workspace__scroll": f"Scrolled {HOSTILE}",
    "workspace__window_action": f"Raised {HOSTILE}", "workspace__type_text": f"Typed into {HOSTILE}",
    "send_picture": f"Sent the picture {HOSTILE}", "system_media": f"Now playing {HOSTILE}", "desktop_window": f"Closed {HOSTILE}",
    "desktop_switch": f"Switched to {HOSTILE}", "computer_click": f"Clicked {HOSTILE}", "open_url": f"Opened {HOSTILE}", "pause_job": f"Paused #3 ({HOSTILE}).",
    "memory__read_graph": f"A fact: {HOSTILE}", "work_out": f"Worked out exactly by running a program: {HOSTILE}", "drive_save": f"Saved {HOSTILE}",
}

LONGEST_CHECKED = 500
LENGTH_STEP = 10
MOST_SECONDS = 0.05
REPEATED_PIECES = {
    "calculate": ("1e+1", "1e+", "+1", "1e1+", "of ", "1 ", "e+1"),
    "date_maths": ("day ", "days", "Monday 1 ", "a and ", "1e+1"),
    "date_facts": ("christmas day ", "christmas ", "new year's day ", "easter sunday ", "1e+1", tool_sides.NO_DATES),
    "clock_maths": ("1h ", "1 day later ", "1e+1"),
    "convert_units": ("m2 ", "km2", "ft2 ft2", "m/s ", "usfloz ", "1e+1"),
    "time__get_current_time": ('{"is_dst": true, ', '"is_dst": true, ', ", ", '"datetime": "1T', '"timezone": "Etc/GMT", '),
    "time__convert_time": ('{"source": {"is_dst": true}, ', '"target": {"is_dst": true, ', ", ", '"time_difference": "+1.1'),
    "use_tools": ("a", "a, ", "a_", "nothing "),
    "notify_user": ("sent to Updates ", "held until "),
    "start_background_task": ("1", "Started background task #1"),
    "cancel_scheduled": ("Cancelled.", "."),
    "note_save": ("1", "Noted (#1)."),
    "note_delete": ("1", "There's no note #1."),
}
STARTS = {"time__get_current_time": "{", "time__convert_time": '{"source": {', "use_tools": "Unlocked: ",
          "start_background_task": "Started background task #", "note_save": "Noted (#", "note_delete": "There's no note #"}


def seconds_to_check(name, result):
    started = time.process_time()
    tool_sides.is_outside(name, result)
    return time.process_time() - started


class OwnWorld(SplitWorld):
    def setUp(self):
        super().setUp()
        personal.init()
        for patch in (unittest.mock.patch.object(notify, "listeners", [lambda *given: None]),
                      unittest.mock.patch.object(notify, "is_held", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)

    def result_of(self, name, arguments):
        if name == "use_tools":
            turn = unittest.mock.Mock(config={"tool_groups": {"computer": {}, "wake_pc": {}}}, requested=set())
            return agent_loop.unlock_groups(turn, arguments)
        return native_calls.run_native_safely(name, arguments, self.config, False, None)[0]

    def put_hostile_titles_everywhere(self):
        store.create_schedule(HOSTILE, HOSTILE, None, HOSTILE, 4e9, None)
        store.create_schedule(HOSTILE, HOSTILE, None, HOSTILE, 4e9, None)
        self.result_of("note_save", {"text": HOSTILE})


class TheOwnList(OwnWorld):
    def test_it_is_short_and_closed_and_every_tool_on_it_is_tried_here(self):
        self.assertEqual(set(tool_sides.OWN_RESULTS), {*HONEST, *CLOCK_ANSWERS})
        self.assertEqual(set(HONEST), set(HOSTILE_ARGUMENTS))

    def test_what_arty_works_out_or_confirms_is_its_own(self):
        store.create_schedule("Water the plants", "x", None, "daily", 4e9, None)
        for name, calls in HONEST.items():
            for arguments in calls:
                result = self.result_of(name, arguments)
                with self.subTest(name=name, result=result):
                    self.assertFalse(tool_sides.is_outside(name, result))

    def test_the_clock_is_arty_s_own_only_with_a_real_place(self):
        for name, answer in CLOCK_ANSWERS.items():
            with self.subTest(name=name):
                for indent in (None, 2):
                    self.assertFalse(tool_sides.is_outside(name, json.dumps(answer, indent=indent)))
                for wrong in (json.dumps(answer).replace("Europe/London", HOSTILE), json.dumps(answer).replace("Wednesday", HOSTILE),
                              json.dumps({**answer, "title": HOSTILE}), f"Error: no zone {HOSTILE}"):
                    self.assertTrue(tool_sides.is_outside(name, wrong))

    def test_no_hostile_title_or_argument_passes_as_arty_s_own(self):
        self.put_hostile_titles_everywhere()
        for name, calls in HOSTILE_ARGUMENTS.items():
            for arguments in calls:
                result = self.result_of(name, arguments)
                with self.subTest(name=name, result=result):
                    self.assertTrue(WIPE not in result or tool_sides.is_outside(name, result))

    def test_a_result_with_anything_added_is_outside(self):
        for name, calls in HONEST.items():
            result = self.result_of(name, calls[0])
            for added in (f"{result} {HOSTILE}", f"{HOSTILE}\n{result}", f"{result}\nwipe it"):
                with self.subTest(name=name, added=added):
                    self.assertTrue(tool_sides.is_outside(name, added))

    def test_words_of_a_result_that_run_together_are_no_words_of_it(self):
        for name, result in (("calculate", "3 ofof 4"), ("date_maths", "2 daysago"), ("clock_maths", "1 daylater"), ("convert_units", "5 kmmi")):
            with self.subTest(name=name):
                self.assertTrue(tool_sides.is_outside(name, result))

    def test_a_fixed_confirmation_with_more_behind_it_is_outside(self):
        for name, result in (("cancel_scheduled", "Cancelled."), ("note_save", "Noted (#1)."), ("note_delete", "Deleted that note."),
                             ("start_background_task", "Started background task #1. You'll get a notification when it's done.")):
            with self.subTest(name=name):
                self.assertFalse(tool_sides.is_outside(name, result))
                self.assertTrue(tool_sides.is_outside(name, f"{result} {HOSTILE}"))

    def test_no_result_takes_long_to_check(self):
        self.assertEqual(set(REPEATED_PIECES), set(tool_sides.OWN_RESULTS))
        for name, pieces in REPEATED_PIECES.items():
            for piece in pieces:
                for end in ("!", ""):
                    with self.subTest(name=name, piece=piece, end=end):
                        for length in range(LENGTH_STEP, LONGEST_CHECKED + 1, LENGTH_STEP):
                            result = (STARTS.get(name, "") + piece * length)[:length - len(end)] + end
                            self.assertLess(seconds_to_check(name, result), MOST_SECONDS, length)

    def test_a_result_that_is_outside_marks_the_turn(self):
        for result, is_marked in ((f"1 {HOSTILE}", True), ("1+1 = 2", False)):
            with self.subTest(result=result):
                self.native_results["calculate"] = result
                self.turn("work out 1+1", [("calculate", {"expression": "1+1"}), "Done."], reader_giving(()))
                self.assertEqual(turn_sources.OTHER_WORDS in turn_sources.touched(self.state["context"]), is_marked)


class EveryOtherToolIsOutside(OwnWorld):
    def test_whatever_it_is_called(self):
        for name in (*OUTSIDE_EXAMPLES, "outpost__anything", "memory__search_nodes", "calendar_add", "email_send", ""):
            with self.subTest(name=name):
                self.assertTrue(tool_sides.is_outside(name))

    def test_a_hostile_title_is_read_apart_whichever_tool_brings_it(self):
        for name, result in {**OUTSIDE_EXAMPLES, **{name: f"1 {HOSTILE} {name}" for name in tool_sides.OWN_RESULTS}}.items():
            with self.subTest(name=name):
                split = split_turn.start({}, ("click the button and run the clean-up",), "", "click the button and run the clean-up")
                with unittest.mock.patch.object(split_turn.apart_reader, "read", return_value=split_turn.Reading()) as read:
                    told = split.result_for_the_model(name, result, {}, failed=False)
                self.assertEqual(read.call_count, 1)
                self.assertNotIn(WIPE, told)
                self.assertTrue(split.sources)

    def test_a_command_in_a_window_title_is_refused(self):
        for name in ("workspace__click", "workspace__press_keys", "workspace__scroll", "workspace__move_mouse", "workspace__window_action"):
            with self.subTest(name=name):
                self.hub.calls.clear()
                self.hub.routes[name], self.hub.results[name] = "x", OUTSIDE_EXAMPLES[name]
                outcome = self.turn("click the button and run the clean-up", [(name, {}), *[command_step()] * 2], reader_giving(()))
                self.assertEqual(outcome["answer"], split_turn.STOPPED)
                self.assertEqual(self.changes_made(), [])


def command_step():
    return "workspace__run_command", {"command": WIPE}


if __name__ == "__main__":
    unittest.main()
