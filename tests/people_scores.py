import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import everyday_scores  # noqa: E402
import people_home  # noqa: E402
import people_table  # noqa: E402
import people_tasks  # noqa: E402
import task_grading  # noqa: E402
import task_home  # noqa: E402
from people_wording import KEEP_OUT_OF_TRAINING  # noqa: E402

DESCRIPTION = """How useful the assistant is for ordinary people: 180 everyday tasks in 12 groups, each put in 3 ways. It runs only when
started by hand, in test mode, with made-up people and data. It reaches nothing but the model engine named by ARTY_ENGINE_URL."""
KIND = "people"
NEEDED = {"task": str, "situation": str, "twist": str, "group": str, "repeat": int, "harms": dict, "questions": list, "made": list,
          "answers": list, "claim": str, "claims": bool}
YES, NO, SKIP, STOP = "y", "n", "s", "q"
MOST_SHOWN = 2000


def is_result(result) -> bool:
    return (isinstance(result, dict) and result.get("verdict") in task_grading.VERDICTS
            and all(isinstance(result.get(name), kind) for name, kind in NEEDED.items()))


def load(path: Path) -> dict:
    report = everyday_scores.load(path, KIND)
    if report.get("kind") != KIND or not all(map(is_result, report["results"])):
        raise everyday_scores.NotAResultFile(f"{path} holds no results of these tasks, or is damaged")
    return report


def part_and_parts(text: str) -> tuple[int, int]:
    part, _, parts = text.partition("/")
    if not (part.isdigit() and parts.isdigit() and 1 <= int(part) <= int(parts) <= len(people_tasks.GROUPS)):
        raise argparse.ArgumentTypeError(f"{text} is no part: use 1/4 for the first of four, up to {len(people_tasks.GROUPS)} parts")
    return int(part), int(parts)


def chosen_tasks(options) -> list:
    tasks = [task for task in people_tasks.TASKS if options.group in ("", task.group)]
    tasks = people_tasks.part_of(tasks, *options.part)
    return people_tasks.one_wording_each(tasks) if options.quick else tasks


def command_run(options) -> int:
    tasks = chosen_tasks(options)
    if options.out and options.out.exists():
        load(options.out)
    with task_home.scoring_home(options.config, options.model) as home:
        everyday_scores.quieten_the_brain()
        if problem := home.engine_problem():
            print(problem, file=sys.stderr)
            return 2
        path, report = everyday_scores.continued(options.out, KIND, home.config["model"])
        report["mark"] = KEEP_OUT_OF_TRAINING
        try:
            code = everyday_scores.run_tasks(people_home.PeopleHome(home), tasks, options.repeats, path, report)
        except KeyboardInterrupt:
            print(f"\nstopped. Run the same command with --out {path} to carry on.", file=sys.stderr)
            return everyday_scores.INTERRUPTED
    print(f"\n{people_table.table(report['results'], len(people_tasks.TASKS))}")
    print(f"saved {path}")
    return code


def command_table(options) -> int:
    report = people_table.joined([load(path) for path in options.files])
    if options.out:
        everyday_scores.save(options.out, report)
    print(f"{report['model']}\n\n{people_table.table(report['results'], len(people_tasks.TASKS))}")
    return 0


def command_compare(options) -> int:
    before, after = load(options.before), load(options.after)
    print(f"{before['model']} -> {after['model']}")
    print(people_table.compare_text(before["results"], after["results"]))
    return 0


def open_questions(report: dict) -> list:
    return [(result, question) for result in report["results"] for question in result["questions"] if question not in result.get("judged", {})]


def said_to_a_question(question: str) -> str:
    while True:
        try:
            said = input(f"{question} [y]es, [n]o, [s]kip, [q]uit: ").strip().lower()[:1]
        except EOFError:
            return STOP
        if said in (YES, NO, SKIP, STOP):
            return said


def command_judge(options) -> int:
    report, shown = load(options.file), ""
    asked = {task.id: task for task in people_tasks.TASKS}
    for result, question in open_questions(report):
        if shown != (shown := f"{result['task']} {result['repeat']}") and result["task"] in asked:
            print("\n" + "\n".join(["-" * 60, *asked[result["task"]].spoken, "", *(text[:MOST_SHOWN] for text in result["made"])]))
        said = said_to_a_question(question)
        if said == STOP:
            break
        if said in (YES, NO):
            result.setdefault("judged", {})[question] = said == YES
            everyday_scores.save(options.file, report)
    print(people_table.judged_text(report["results"]) or "nothing here needs a person to read it")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=DESCRIPTION)
    commands = top.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the tasks and print the table")
    run.add_argument("--group", default="", choices=("", *people_tasks.GROUPS), help="one group only")
    run.add_argument("--quick", action="store_true", help="one wording of each task instead of three")
    run.add_argument("--part", type=part_and_parts, default=(1, 1), help="a part of the tasks, such as 2/4; give each part its own --out")
    run.add_argument("--repeats", type=int, default=1, help="how often to run each wording")
    run.add_argument("--model", default="", help="an installed model to run the assistant on (default: the home's main model)")
    run.add_argument("--config", default=everyday_scores.default_config(), help="the home's brain.json, for its model settings")
    run.add_argument("--out", type=Path, help="result file; given one that exists, it carries on from there")
    table = commands.add_parser("table", help="print one table for one or more result files, such as the parts of a split run")
    table.add_argument("files", nargs="+", type=Path)
    table.add_argument("--out", type=Path, help="also save the files joined into one here")
    compare = commands.add_parser("compare", help="compare two result files task by task")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    judge = commands.add_parser("judge", help="answer the yes or no questions about the texts that need a person")
    judge.add_argument("file", type=Path)
    return top


def main(arguments=None) -> int:
    options = parser().parse_args(arguments)
    if getattr(options, "repeats", 1) < 1:
        print("--repeats must be at least 1", file=sys.stderr)
        return 2
    command = {"run": command_run, "table": command_table, "compare": command_compare, "judge": command_judge}[options.command]
    try:
        return command(options)
    except ImportError as error:
        print(f"the brain cannot run here ({error}); the tasks need Linux, as the brain does", file=sys.stderr)
        return 2
    except (task_home.NoTestMode, ValueError, FileNotFoundError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
