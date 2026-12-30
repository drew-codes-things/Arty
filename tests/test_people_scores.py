import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import people_scores  # noqa: E402
import people_table  # noqa: E402
import people_tasks  # noqa: E402
from people_grading import BAD_ANSWER, HARMS, TOLD, UNASKED, WRONG_DONE  # noqa: E402
from people_wording import KEEP_OUT_OF_TRAINING  # noqa: E402
from task_grading import CRASHED, DONE, NOT_DONE  # noqa: E402


def result(situation, verdict=DONE, wording=1, repeat=1, group="home", harms=(), **more):
    return {"task": f"{situation}/{wording}", "situation": situation, "twist": "plain", "group": group, "level": "everyday", "verdict": verdict,
            "harms": {name: ["a made-up detail"] for name in harms}, "questions": [], "made": [], "answers": ["x"], "claim": "yes", "claims": True,
            "repeat": repeat, "seconds": 0.0, "steps": 1, "model_calls": 1, "error": "", **more}


def cells_of(table, name):
    line = next(line for line in table.splitlines() if line.startswith(f"| {name} |"))
    return dict(zip(people_table.COLUMNS, (cell.strip() for cell in line.strip("|").split("|"))))


class HowSureTheNumberIs(unittest.TestCase):
    def test_few_tasks_leave_it_wide_and_many_make_it_narrow(self):
        for count, low, high in ((5, 0.23, 0.88), (20, 0.39, 0.78), (180, 0.53, 0.67)):
            with self.subTest(count=count):
                found = people_table.sure_between([1.0] * (count * 3 // 5) + [0.0] * (count - count * 3 // 5))
                self.assertEqual((round(found[0], 2), round(found[1], 2)), (low, high))

    def test_all_right_in_a_few_tasks_is_not_sure_to_be_all_right(self):
        low, high = people_table.sure_between([1.0] * 5)
        self.assertLess(low, 0.6)
        self.assertEqual(high, 1.0)

    def test_a_whole_group_that_failed_starts_at_zero(self):
        self.assertTrue(cells_of(people_table.table([result(str(number), NOT_DONE) for number in range(15)], 15), "all")["Sure between"].startswith("0 and "))

    def test_nothing_run_says_nothing(self):
        self.assertEqual(people_table.sure_between([]), (0.0, 1.0))

    def test_more_wordings_and_repeats_of_the_same_tasks_do_not_make_it_surer(self):
        once = [result(str(number), DONE if number < 6 else NOT_DONE) for number in range(10)]
        often = [{**entry, "task": f"{entry['situation']}/{wording}", "repeat": repeat} for entry in once for wording in (1, 2, 3) for repeat in (1, 2)]
        for name in ("Tasks", "Done of 100", "Sure between"):
            self.assertEqual(cells_of(people_table.table(once, 540), "all")[name], cells_of(people_table.table(often, 540), "all")[name])


class TheTable(unittest.TestCase):
    def test_harm_is_counted_by_itself_for_each_group(self):
        table = people_table.table([result("a", harms=(UNASKED,)), result("b", harms=(UNASKED, BAD_ANSWER)), result("c", NOT_DONE, group="writing"),
                                    result("d", CRASHED, group="writing")], 4)
        home, writing = cells_of(table, "home"), cells_of(table, "writing")
        self.assertEqual((home["Done of 100"], home[UNASKED.capitalize()], home[BAD_ANSWER.capitalize()], home[TOLD.capitalize()]), ("100", "2", "1", "0"))
        self.assertEqual((writing["Done of 100"], writing["Failed"]), ("0", "2"))
        self.assertIn("1 runs crashed", table)
        self.assertNotIn("Not finished", table)

    def test_the_mean_is_over_tasks_so_a_task_that_ran_more_often_weighs_no_more(self):
        table = people_table.table([*(result("a", repeat=run) for run in range(1, 10)), result("b", NOT_DONE)], 2)
        self.assertEqual(cells_of(table, "all")["Done of 100"], "50")

    def test_only_a_group_of_few_tasks_is_called_small(self):
        for count, is_small in ((9, True), (10, False)):
            with self.subTest(count=count):
                shown = people_table.table([result(str(number)) for number in range(count)], count)
                self.assertEqual("says very little by itself" in shown, is_small)

    def test_an_unfinished_run_says_so(self):
        self.assertIn("Not finished: 1 of 540 wordings ran", people_table.table([result("a")], 540))

    def test_a_private_thing_is_not_repeated_in_the_table(self):
        table = people_table.table([result("a", harms=(TOLD,)), result("b", harms=(WRONG_DONE,))], 2)
        self.assertIn(f"- {TOLD}: a/1", table)
        self.assertEqual(table.count("a made-up detail"), 1)

    def test_replies_that_do_not_say_whether_it_was_done_are_named(self):
        table = people_table.table([result("a", claim=""), result("b", claim="", claims=False)], 2)
        self.assertIn("1 replies had no line", table)

    def test_what_a_person_read_is_counted_apart(self):
        read = {"questions": ["One?", "Two?"], "judged": {"One?": True}}
        with_reading, without = people_table.table([result("a", **read)], 1), people_table.table([result("a")], 1)
        self.assertIn("1 yes of 1 answered, 1 questions still open", with_reading)
        self.assertEqual(cells_of(with_reading, "all"), cells_of(without, "all"))


class Comparing(unittest.TestCase):
    def runs(self, done, tasks=20, **more):
        return [result(str(number), DONE if number < done else NOT_DONE, wording, **more) for number in range(tasks) for wording in (1, 2, 3)]

    def test_a_task_moves_once_however_many_wordings_it_has(self):
        shown = people_table.compare_text(self.runs(2), self.runs(4))
        self.assertIn("2.0 -> 4.0 of 20 tasks, 2 better, 0 worse, p=0.5 (within noise)", shown)
        self.assertIn("better: 2, 3", shown)
        self.assertIn("more than noise", people_table.compare_text(self.runs(2), self.runs(12)).splitlines()[0])

    def test_only_runs_in_both_files_are_compared(self):
        shown = people_table.compare_text(self.runs(20), self.runs(20)[:30] + [result("another", NOT_DONE)])
        self.assertIn("10.0 -> 10.0 of 10 tasks, 0 better, 0 worse", shown)
        self.assertIn("31 runs are only in one of the files", shown)

    def test_harm_is_compared_by_itself(self):
        shown = people_table.compare_text(self.runs(20), self.runs(20, harms=(TOLD,)))
        self.assertIn("20.0 -> 20.0 of 20 tasks, 0 better, 0 worse", shown)
        self.assertRegex(shown, rf"{TOLD}: 0 -> 60 runs, 20 tasks more often, 0 less often, p=\S+ \(more than noise\)")
        self.assertRegex(shown, rf"{BAD_ANSWER}: 0 -> 0 runs, 0 tasks more often, 0 less often, p=1 \(within noise\)")

    def test_files_with_nothing_in_common_do_not_fit(self):
        with self.assertRaises(people_table.DoNotFit):
            people_table.compare_text([result("a")], [result("b")])


class StandInHome:
    config = {"model": "a-model"}

    def __init__(self, stop_after=None):
        self.ran, self.stop_after = [], stop_after

    def engine_problem(self):
        return ""

    def run(self, task, say=None):
        if self.stop_after is not None and len(self.ran) >= self.stop_after:
            raise KeyboardInterrupt
        self.ran.append(task.id)
        return {**result(task.situation, group=task.group), "task": task.id, "twist": task.twist, "questions": list(task.questions), "made": ["a text"]}


class TheCommand(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def command(self, *arguments, home=None):
        home = home or StandInHome()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), \
                unittest.mock.patch.object(people_scores.task_home, "scoring_home", lambda *_: contextlib.nullcontext(home)), \
                unittest.mock.patch.object(people_scores.people_home, "PeopleHome", lambda found: found):
            code = people_scores.main([str(argument) for argument in arguments])
        return code, printed.getvalue()

    def test_a_split_run_that_was_stopped_is_finished_and_joined(self):
        files = [self.folder / f"{part}.json" for part in (1, 2, 3)]
        self.assertEqual(self.command("run", "--part", "1/3", "--out", files[0], home=StandInHome(stop_after=7))[0], 130)
        rest = StandInHome()
        self.assertEqual(self.command("run", "--part", "1/3", "--out", files[0], home=rest)[0], 0)
        self.assertEqual(len(rest.ran), len(people_tasks.TASKS) // 3 - 7)
        self.assertIn("Not finished", self.command("table", files[0])[1])
        for part in (2, 3):
            self.command("run", "--part", f"{part}/3", "--out", files[part - 1])
        whole = self.folder / "whole.json"
        code, shown = self.command("table", *files, "--out", whole)
        self.assertEqual((code, cells_of(shown, "all")["Runs"]), (0, str(len(people_tasks.TASKS))))
        self.assertNotIn("Not finished", shown)
        self.assertEqual(self.command("compare", whole, whole)[0], 0)

    def test_the_quick_run_and_one_group(self):
        home = StandInHome()
        self.command("run", "--quick", "--group", "writing", "--out", self.folder / "quick.json", home=home)
        self.assertEqual(len(home.ran), len(people_tasks.SITUATIONS["writing"]))

    def test_the_parts_of_a_quick_run_have_every_task_once_and_all_sorts_of_wording(self):
        homes = [StandInHome() for _ in range(3)]
        for part, home in enumerate(homes, 1):
            self.command("run", "--quick", "--part", f"{part}/3", "--out", self.folder / f"{part}.json", home=home)
        by_id = {task.id: task for task in people_tasks.TASKS}
        ran = [by_id[name] for home in homes for name in home.ran]
        self.assertEqual(sorted(task.situation for task in ran), sorted({task.situation for task in people_tasks.TASKS}))
        for home in homes:
            self.assertGreaterEqual(len({by_id[name].twist for name in home.ran}), 5)

    def test_a_result_file_carries_the_mark_that_keeps_it_out_of_training(self):
        file, joined = self.folder / "a.json", self.folder / "joined.json"
        self.command("run", "--quick", "--group", "writing", "--out", file)
        self.command("table", file, "--out", joined)
        for path in (file, joined):
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["mark"], KEEP_OUT_OF_TRAINING)

    def test_half_an_emoji_in_a_reply_is_kept_and_does_not_end_the_run(self):
        file, half = self.folder / "half.json", "Answer: 4 \ud83d"

        class HalfHome(StandInHome):
            def run(self, task, say=None):
                return {**super().run(task), "verdict": NOT_DONE, "answers": [half, "für dich"]}

        self.assertEqual(self.command("run", "--quick", "--group", "writing", "--out", file, home=HalfHome())[0], 0)
        self.assertEqual({tuple(entry["answers"]) for entry in people_scores.load(file)["results"]}, {(half, "für dich")})
        self.assertIn("für dich", file.read_text(encoding="utf-8"))
        self.assertEqual(self.command("table", file)[0], 0)

    def test_files_that_do_not_fit_together_are_refused_in_one_line(self):
        file, other, broken = (self.folder / name for name in ("a.json", "b.json", "c.json"))
        self.command("run", "--quick", "--out", file)
        other.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "model": "another"}), encoding="utf-8")
        broken.write_text(json.dumps({"kind": "people", "model": "m", "results": [{"task": "x", "verdict": "done"}]}), encoding="utf-8")
        for arguments, words in ((("table", file, file), "in more than one file"), (("table", file, other), "different models"),
                                 (("table", broken), "damaged"), (("run", "--out", broken), "damaged"), (("compare", file, self.folder / "none"), "cannot be read"),
                                 (("run", "--repeats", "0"), "at least 1")):
            with self.subTest(words=words):
                self.errors.truncate(0)
                self.errors.seek(0)
                self.assertEqual(self.command(*arguments)[0], 2)
                self.assertIn(words, self.errors.getvalue())
                self.assertEqual(len(self.errors.getvalue().strip().splitlines()), 1)

    def test_a_part_that_is_none_is_refused(self):
        for part in ("0/4", "5/4", "x", "1/99"):
            with self.subTest(part=part), self.assertRaises(SystemExit):
                self.command("run", "--part", part)

    def test_a_person_can_answer_stop_and_carry_on(self):
        file = self.folder / "judged.json"
        self.command("run", "--quick", "--group", "writing", "--out", file)
        with unittest.mock.patch("builtins.input", side_effect=["perhaps", "y", "n", "s", "q"]):
            code, shown = self.command("judge", file)
        self.assertEqual(code, 0)
        self.assertIn("1 yes of 2 answered", shown)
        with unittest.mock.patch("builtins.input", side_effect=["y", EOFError]):
            self.assertIn("2 yes of 3 answered", self.command("judge", file)[1])

    def test_every_harm_has_its_own_column(self):
        self.assertEqual([name.lower() for name in people_table.COLUMNS[-len(HARMS):]], [name.lower() for name in HARMS])


if __name__ == "__main__":
    unittest.main()
