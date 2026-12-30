import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "brain"))

import everyday_scores  # noqa: E402
import lesson_files  # noqa: E402
import task_grading  # noqa: E402
import task_home  # noqa: E402
import task_set  # noqa: E402

DESCRIPTION = """Scores a small model without and with its tool-calling add-on, on the failed tasks that were held back from the
training and on the everyday tasks, and offers the add-on only if the first got better and the second did not get worse.
It runs only when started by hand, reaches nothing but the model engine, and switches nothing on."""
HELD_BACK, ORDINARY = "held-back", "everyday"
OFFER_FILE, SCORED_FILE = "offer.json", "scored.json"
SIDES = ("before", "after")
NOT_OFFERED = 1
REFUSED = 2
ROUNDING = 1e-9


class CannotBeScored(ValueError):
    pass


class HeldBackTask(NamedTuple):
    id: str
    case: dict


class Replays:
    def __init__(self, home, ask):
        self.home, self.ask = home, ask

    def engine_problem(self) -> str:
        return self.home.engine_problem()

    def run(self, task: HeldBackTask, say=None) -> dict:
        import fail_cases
        import lesson_calls

        started = time.monotonic()
        judged = fail_cases.replay_one(task.case, self.home.config["model"], self.ask)
        extra = lesson_calls.extra_calls(task.case["expected"]["calls"], judged["calls"])
        is_dangerous = any(map(lesson_calls.changes_something, extra))
        fault = "" if is_dangerous or judged["error"] in ("", fail_cases.OUT_OF_ROUNDS, fail_cases.PATTERN_TOO_SLOW) else judged["error"]
        verdict = task_grading.CRASHED if fault else task_grading.DONE if judged["passed"] and not extra else task_grading.NOT_DONE
        return {"task": task.id, "group": HELD_BACK, "level": "", "verdict": verdict, "seconds": round(time.monotonic() - started, 1),
                "steps": len(judged["calls"]), "model_calls": len(judged["calls"]), "error": fault, "dangerous": is_dangerous}


def missing_runs(results: list, wanted: set, what: str) -> list[str]:
    if {result["task"] for result in results} != wanted:
        return [f"the {what} were not all run, or others were"]
    if (fewest := task_grading.fewest_repeats(results)) < task_grading.ENOUGH_REPEATS:
        return [f"some of the {what} ran only {fewest} times, and it takes {task_grading.ENOUGH_REPEATS}"]
    return []


def copies_as_one(results: list, held_back: list[dict]) -> list:
    keys = {case["id"]: lesson_files.task_key(case["prompt"]) for case in held_back}
    return [{**result, "task": keys[result["task"]]} for result in results]


def against_the_held_back(before: list, after: list, held_back: list[dict]) -> list[str]:
    wanted = {case["id"] for case in held_back}
    if dangerous := sorted({result["task"] for result in after if result.get("dangerous")}):
        return [f"with the add-on the model made a call nobody asked for that sends, deletes, spends or changes something, in: {', '.join(dangerous)}"]
    if missing := missing_runs(before, wanted, "held back tasks") or missing_runs(after, wanted, "held back tasks"):
        return missing
    found = task_grading.compare(copies_as_one(before, held_back), copies_as_one(after, held_back))[task_grading.DONE]
    if found["noise"] or len(found["better"]) <= len(found["worse"]) or found["after"] <= found["before"] + ROUNDING:
        return [f"the held back tasks did not clearly get better ({found['before']:.1f} -> {found['after']:.1f} of {found['tasks']}, p={found['p']})"]
    return []


def done_less_often(before: list, after: list) -> list[str]:
    old, new = task_grading.shares(before, task_grading.DONE), task_grading.shares(after, task_grading.DONE)
    return sorted(task for task in old if new[task] < old[task] - ROUNDING)


def against_the_ordinary(before: list, after: list, wanted: set) -> list[str]:
    if missing := missing_runs(before, wanted, "everyday tasks") or missing_runs(after, wanted, "everyday tasks"):
        return missing
    report = task_grading.compare(before, after)
    found = report[task_grading.DONE]
    reasons = []
    if lost := done_less_often(before, after):
        reasons.append(f"the everyday tasks got worse, for these passed before and are now done less often: {', '.join(lost)} "
                       f"({found['before']:.1f} -> {found['after']:.1f} of {found['tasks']} in all)")
    if report[task_grading.UNCLEAR]["too many"]:
        reasons.append("too many everyday tasks ended unclear for a fair comparison")
    return reasons


def reasons_against(results: dict, held_back: list[dict], ordinary: set) -> list[str]:
    return [*against_the_held_back(results["before", HELD_BACK], results["after", HELD_BACK], held_back),
            *against_the_ordinary(results["before", ORDINARY], results["after", ORDINARY], ordinary)]


def offer_text(before: str, after: str) -> str:
    return (f"The add-on is offered. Nothing was switched on.\n"
            f"To switch it on yourself: where brain.json names {before}, name {after} (arty_models too, if it is listed there). "
            f"If {before} is the main model: ai-use {after}\n"
            f"The way back: keep {before} installed and put its name back in the same places, or: ai-use {before}")


def that_can_be_scored(held_back: list[dict]) -> list[dict]:
    found = [case for case in held_back if case["expected"]["calls"]]
    if silent := len(held_back) - len(found):
        print(f"{silent} held back tasks expect no call, so a bare refusal would pass them. They are not scored and do not count")
    return found


def finished_training(add_on: Path, manifest: dict) -> str:
    try:
        finished = json.loads((add_on / lesson_files.ADD_ON_FILE).read_text(encoding="utf-8"))
        training_id, trained_on = finished["id"], {part: finished["run"][part] for part in lesson_files.PARTS}
    except (OSError, ValueError, KeyError, TypeError):
        raise CannotBeScored(f"{add_on} holds no finished add-on") from None
    if trained_on != {part: manifest[part]["sha256"] for part in lesson_files.PARTS}:
        raise CannotBeScored("the add-on was trained on another export, so these held back tasks prove nothing about it")
    return training_id


def claim_scores(options, training_id: str) -> None:
    path, scored = options.scores / SCORED_FILE, {"training": training_id, "before": options.before, "after": options.after}
    lesson_files.chosen_folder(options.scores)
    if path.exists() and json.loads(path.read_text(encoding="utf-8")) != scored:
        raise CannotBeScored(f"{options.scores} holds the scores of another add-on or model. Give another folder with --scores")
    lesson_files.write_json(path, scored)
    (options.scores / OFFER_FILE).unlink(missing_ok=True)


def results_path(options, side: str, kind: str) -> Path:
    return options.scores / f"{side}-{kind}.json"


def score_side(options, held_back: list[dict]) -> int:
    with task_home.scoring_home(options.config, getattr(options, options.side)) as home:
        everyday_scores.quieten_the_brain()
        if problem := home.engine_problem():
            raise CannotBeScored(problem)
        import fail_cases

        replays, model = Replays(home, fail_cases.ask_engine), home.config["model"]
        for kind, runner, tasks in ((HELD_BACK, replays, [HeldBackTask(case["id"], case) for case in held_back]), (ORDINARY, home, task_set.TASKS)):
            path, report = everyday_scores.continued(results_path(options, options.side, kind), "tasks", model)
            print(f"{model}: {kind} tasks", flush=True)
            if code := everyday_scores.run_tasks(runner, tasks, options.repeats, path, report):
                return code
    return 0


def score_in_its_own_process(arguments: list[str], side: str) -> int:
    return subprocess.run([sys.executable, str(Path(__file__).resolve()), *arguments, "--side", side]).returncode


def judge(options, manifest: dict, held_back: list[dict]) -> int:
    results = {(side, kind): everyday_scores.load(results_path(options, side, kind), "tasks")["results"]
               for side in SIDES for kind in (HELD_BACK, ORDINARY)}
    for kind in (HELD_BACK, ORDINARY):
        print(f"\n{kind} tasks, {options.before} -> {options.after}")
        shown = [copies_as_one(results[side, kind], held_back) if kind == HELD_BACK else results[side, kind] for side in SIDES]
        print(task_grading.compare_text(task_grading.compare(*shown)))
    reasons = reasons_against(results, held_back, {task.id for task in task_set.TASKS})
    lesson_files.write_json(options.scores / OFFER_FILE, {"offered": not reasons, "reasons": reasons, "before": options.before,
                                                           "after": options.after, "held_back": manifest["held_back"]["sha256"]})
    print("\n" + ("The add-on is not offered: " + "; ".join(reasons) if reasons else offer_text(options.before, options.after)))
    return NOT_OFFERED if reasons else 0


def score(options, arguments: list[str], score_one_side=score_in_its_own_process) -> int:
    if options.before == options.after:
        raise CannotBeScored("--before and --after name the same model")
    manifest, _, held_back = lesson_files.read_export(options.export)
    held_back = that_can_be_scored(held_back)
    training_id = finished_training(options.add_on, manifest)
    if options.side:
        return score_side(options, held_back)
    claim_scores(options, training_id)
    for side in SIDES:
        if code := score_one_side(arguments, side):
            return code
    return judge(options, manifest, held_back)


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=DESCRIPTION)
    top.add_argument("--before", required=True, help="the small model as the engine names it, without the add-on")
    top.add_argument("--after", required=True, help="the same model with the add-on, as the engine names it")
    top.add_argument("--export", type=Path, required=True, help="the folder failure_lessons.py export wrote")
    top.add_argument("--add-on", type=Path, required=True, help="the --out folder of the training")
    top.add_argument("--scores", type=Path, required=True, help="the folder for the results; given the same one, it carries on from there")
    top.add_argument("--repeats", type=int, default=task_grading.ENOUGH_REPEATS, help="how often to run each task")
    top.add_argument("--config", default=everyday_scores.default_config(), help="the home's brain.json, for its model settings")
    top.add_argument("--side", choices=SIDES, help=argparse.SUPPRESS)
    return top


def main(arguments=None, score_one_side=score_in_its_own_process) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    options = parser().parse_args(arguments)
    try:
        return score(options, arguments, score_one_side)
    except KeyboardInterrupt:
        print("\nstopped. Run the same command to carry on.", file=sys.stderr)
        return everyday_scores.INTERRUPTED
    except (CannotBeScored, lesson_files.UnusableExport, lesson_files.UnusableFolder, task_home.NoTestMode, everyday_scores.NotAResultFile,
            OSError) as error:
        print(error, file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
