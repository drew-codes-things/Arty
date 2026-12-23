import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import everyday_scores  # noqa: E402
import site_grading  # noqa: E402
import task_grading  # noqa: E402
import task_set  # noqa: E402


class StandInRuns:
    def __init__(self, stop_after=None, problem="", error=""):
        self.ran, self.stop_after, self.problem, self.error = [], stop_after, problem, error

    def run(self, task, say=None):
        if self.stop_after is not None and len(self.ran) >= self.stop_after:
            raise KeyboardInterrupt
        self.ran.append(task.id)
        verdict = "crashed" if self.error else task_grading.NOT_DONE if self.problem else task_grading.DONE
        return {"task": task.id, "group": task.group, "level": task.level, "verdict": verdict, "seconds": 0.0, "steps": 1,
                "model_calls": 1, "error": self.error}

    def engine_problem(self):
        return self.problem


class TheCommand(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.folder / "results.json"
        self.tasks = list(task_set.TASKS[:3])
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def run_tasks(self, home, repeats=1):
        path, report = everyday_scores.continued(self.out, "tasks", "a-model")
        return everyday_scores.run_tasks(home, self.tasks, repeats, path, report)

    def saved(self):
        return [(result["task"], result["repeat"]) for result in json.loads(self.out.read_text(encoding="utf-8"))["results"]]

    def test_a_stopped_run_carries_on_where_it_was(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_tasks(StandInRuns(stop_after=2), repeats=2)
        rest = StandInRuns()
        self.assertEqual(self.run_tasks(rest, repeats=2), 0)
        ids = [task.id for task in self.tasks]
        self.assertEqual(rest.ran, [ids[2], *ids])
        self.assertEqual(self.saved(), [(task, repeat) for repeat in (1, 2) for task in ids])

    def test_a_silent_engine_stops_the_run_and_records_nothing(self):
        self.assertEqual(self.run_tasks(StandInRuns(problem="the engine is gone")), 1)
        self.assertFalse(self.out.exists())
        self.assertIn("carry on", self.errors.getvalue())

    def test_a_task_that_could_not_run_is_tried_again(self):
        self.run_tasks(StandInRuns(error="ValueError"))
        again = StandInRuns()
        self.run_tasks(again)
        self.assertEqual(len(again.ran), 3)
        self.assertEqual(len(self.saved()), 3)

    def test_results_of_another_model_are_not_mixed_in(self):
        self.run_tasks(StandInRuns())
        with self.assertRaisesRegex(SystemExit, "not tasks results for another"):
            everyday_scores.continued(self.out, "tasks", "another")

    def test_compare_reads_two_files(self):
        self.run_tasks(StandInRuns())
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(everyday_scores.main(["compare", str(self.out), str(self.out)]), 0)
        self.assertIn("within noise", printed.getvalue())

    def test_a_file_that_is_no_result_file_gets_one_plain_line(self):
        self.run_tasks(StandInRuns())
        good = json.loads(self.out.read_text(encoding="utf-8"))
        bad = self.folder / "bad.json"
        for text in ("", "[]", "{", '{"kind": "tasks"}', '{"kind": "tasks", "model": "m", "results": [{}]}',
                     '{"kind": "tasks", "model": "m", "results": [{"task": "a", "verdict": "claimed done but not"}]}',
                     json.dumps({**good, "results": [1]}), json.dumps({**good, "results": None}), "\x00"):
            with self.subTest(text=text[:40]):
                bad.write_text(text, encoding="utf-8")
                self.errors.truncate(0)
                self.errors.seek(0)
                self.assertEqual(everyday_scores.main(["compare", str(self.out), str(bad)]), 2)
                self.assertEqual(len(self.errors.getvalue().strip().splitlines()), 1)
                self.assertIn("bad.json", self.errors.getvalue())
        self.assertEqual(everyday_scores.main(["compare", str(self.out), str(self.folder)]), 2)

    def test_compare_counts_crashed_runs(self):
        self.run_tasks(StandInRuns())
        crashed = self.folder / "crashed.json"
        path, report = everyday_scores.continued(crashed, "tasks", "a-model")
        everyday_scores.run_tasks(StandInRuns(error="ValueError"), self.tasks, 1, path, report)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(everyday_scores.main(["compare", str(self.out), str(crashed)]), 0)
        self.assertIn("done: 3.0 -> 0.0 of 3 tasks", printed.getvalue())
        self.assertIn("crashed: 0 -> 3 runs", printed.getvalue())

    def test_the_summary_counts_crashes_and_names_replies_to_read_by_hand(self):
        result = {"group": "g", "seconds": 1.0, "steps": 0, "model_calls": 1}
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            everyday_scores.print_summary([{**result, "task": "a", "verdict": "crashed", "error": "KeyError"},
                                           {**result, "task": "b", "verdict": "not done", "error": "", "unread": True}])
        self.assertIn("| all | 2 | 0 | 0 | 0 | 1 | 1 |", printed.getvalue())
        self.assertIn("counted as not done, run again to retry: a", printed.getvalue())
        self.assertIn("read these by hand: b", printed.getvalue())

    def test_a_website_that_could_not_be_graded_is_graded_on_the_next_run(self):
        report = {"kind": "sites", "model": "m", "results": [{"site": name, "works": works, "files": {"index.html": "x"}}
                                                             for name, works in (("a", "not graded"), ("b", "works"), ("c", "BROKEN"))]}
        options = everyday_scores.parser().parse_args(["sites", "--no-opinion"])
        with unittest.mock.patch.object(site_grading, "grade_site", return_value={"works": "works"}) as graded:
            everyday_scores.grade_made_sites(options, self.out, report, "", "")
        self.assertEqual((graded.call_count, [result["works"] for result in report["results"]]), (1, ["works", "works", "BROKEN"]))

    def test_a_slow_website_is_graded_again_on_the_next_run(self):
        report = {"kind": "sites", "model": "m", "results": [{"site": "a", "works": site_grading.SLOW, "files": {"index.html": "x"}}]}
        options = everyday_scores.parser().parse_args(["sites", "--no-opinion"])
        with unittest.mock.patch.object(site_grading, "grade_site", return_value={"works": "works"}) as graded:
            everyday_scores.grade_made_sites(options, self.out, report, "", "")
        self.assertEqual((graded.call_count, report["results"][0]["works"]), (1, "works"))

    def test_wrong_input_is_refused_in_one_line(self):
        self.assertEqual(everyday_scores.main(["grade", str(self.folder / "missing")]), 2)
        self.assertEqual(everyday_scores.main(["run", "--repeats", "0"]), 2)


if __name__ == "__main__":
    unittest.main()
