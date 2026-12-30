import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import benchmark  # noqa: E402
import site_browser  # noqa: E402
import site_grading  # noqa: E402
import stand_in_tools  # noqa: E402
import task_grading  # noqa: E402
import task_home  # noqa: E402
import task_set  # noqa: E402

DESCRIPTION = """Scores the assistant on everyday tasks and grades the websites it makes. It runs only when started by hand,
in test mode, with made-up data and stand-ins for mail, calendar and home. It reaches nothing but the model engine
named by ARTY_ENGINE_URL, or for the benchmark the assistant named by --url, with the key in BENCHMARK_KEY."""
RESULTS = HERE / "results"
INTERRUPTED = 130
LONGEST_WAIT_SECONDS = 86_400
SITE_BRIEFS = {
    "bakery": "a small bakery, with its opening hours behind a button, a menu at the top and a contact form",
    "portfolio": "a photographer's portfolio with a menu that works on a phone and a way to get in touch",
    "countdown": "a countdown timer with start, pause and reset buttons",
    "signup": "a sign-up page for a village running club, with a form that thanks the person",
    "recipes": "a recipe page with a button that doubles the quantities and links to each section",
}
SITE_REQUEST = "Make me a website for {brief}. Reply with the whole page as one HTML file with its CSS and JavaScript inside it."


def default_config() -> str:
    found = os.environ.get("BRAIN_CONFIG", "/srv/ai/brain/brain.json")
    return found if Path(found).is_file() else ""


def quieten_the_brain() -> None:
    logging.getLogger("brain").setLevel(logging.ERROR)


def chosen_tasks(group: str) -> list:
    return [task for task in task_set.TASKS if group in ("", task.group)]


class NotAResultFile(ValueError):
    pass


def is_task_result(result) -> bool:
    return isinstance(result, dict) and isinstance(result.get("task"), str) and result.get("verdict") in task_grading.VERDICTS


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise NotAResultFile(f"{path} cannot be read ({type(error).__name__})") from None
    except (ValueError, RecursionError):
        raise NotAResultFile(f"{path} is not a result file: it holds no readable JSON") from None


def load(path: Path, kind: str) -> dict:
    report = read_json(path)
    if not isinstance(report, dict) or not isinstance(report.get("results"), list) or "model" not in report:
        raise NotAResultFile(f"{path} is not a result file of the {kind}")
    if report.get("kind") == "tasks" and not all(map(is_task_result, report["results"])):
        raise NotAResultFile(f"{path} is damaged or from an older version: not every result names its task and how it ended")
    return report


def save(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.writing")
    temporary.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", errors="backslashreplace")
    os.replace(temporary, path)


def new_path(kind: str, model: str) -> Path:
    name = "".join(letter if letter.isalnum() or letter in ".-" else "-" for letter in model)
    return RESULTS / f"{kind}-{datetime.now():%Y-%m-%d-%H%M%S}-{name}.json"


def continued(path: Path | None, kind: str, model: str) -> tuple[Path, dict]:
    if path is None or not path.exists():
        return path or new_path(kind, model), {"kind": kind, "model": model, "results": []}
    report = load(path, kind)
    if (report.get("kind"), report.get("model")) != (kind, model):
        raise SystemExit(f"{path} holds {report.get('kind')} results for {report.get('model')}, not {kind} results for {model}")
    return path, report


def finished(report: dict) -> set:
    report["results"] = [result for result in report["results"] if not result.get("error")]
    return {(result["task"], result["repeat"]) for result in report["results"]}


def run_tasks(home, tasks: list, repeats: int, path: Path, report: dict, say=None) -> int:
    done = finished(report)
    for repeat in range(1, repeats + 1):
        for task in tasks:
            if (task.id, repeat) in done:
                continue
            result = home.run(task, say)
            if result["verdict"] != task_grading.DONE and (problem := home.engine_problem()):
                print(f"stopped: {problem}. Run the same command with --out {path} to carry on.", file=sys.stderr)
                return 1
            report["results"].append({**result, "repeat": repeat})
            save(path, report)
            print(f"  {result['verdict']:<22}{result['seconds']:6.1f}s {result['steps']:2d} steps  {task.id}", flush=True)
    return 0


def command_run(options) -> int:
    tasks = chosen_tasks(options.group)
    with task_home.scoring_home(options.config, options.model) as home:
        quieten_the_brain()
        if problem := home.engine_problem():
            print(problem, file=sys.stderr)
            return 2
        path, report = continued(options.out, "tasks", home.config["model"])
        try:
            code = run_tasks(home, tasks, options.repeats, path, report)
        except KeyboardInterrupt:
            print(f"\nstopped. Run the same command with --out {path} to carry on.", file=sys.stderr)
            return INTERRUPTED
    print_summary(report["results"])
    print(f"saved {path}")
    return code


def print_summary(results: list) -> None:
    print(f"\n{task_grading.table(results)}")
    for words, named in (("not the same every time", task_grading.flaky_tasks(results)),
                         ("crashed, counted as not done, run again to retry", [result["task"] for result in results if result.get("error")]),
                         ("unclear, or no answer that code can read, read these by hand", [result["task"] for result in results if result.get("unread")])):
        if named:
            print(f"{words}: {', '.join(dict.fromkeys(named))}")


def command_compare(options) -> int:
    before, after = load(options.before, "tasks"), load(options.after, "tasks")
    if before.get("kind") != "tasks" or after.get("kind") != "tasks":
        print("compare takes two result files of the tasks", file=sys.stderr)
        return 2
    found = task_grading.compare(before["results"], after["results"])
    if not found[task_grading.DONE]["tasks"]:
        print("the two files have no task in common", file=sys.stderr)
        return 2
    print(f"{before['model']} -> {after['model']}")
    print(task_grading.compare_text(found))
    return 0


def picture_model(home) -> str:
    import attachments
    from api_support import ApiError

    if not home.config.get("vision_model"):
        return ""
    try:
        return attachments.vision_model()["name"]
    except (ApiError, OSError) as error:
        print(f"no picture model to ask ({error}), so no opinion", file=sys.stderr)
        return ""


def command_grade(options) -> int:
    worst, graded = 0, []
    for target in options.paths:
        files = site_grading.read_site(target)
        if options.picture_model:
            grade = site_grading.grade_site(files, options.seconds, options.engine, options.picture_model)
        else:
            grade = site_grading.grade_site(files, options.seconds)
        print(site_grading.site_text(str(target), grade))
        graded.append({"site": str(target), **grade})
        if options.out:
            save(options.out, {"kind": "sites", "results": graded})
        worst = max(worst, int(grade["works"] != "works"))
    return worst


def asked_for_sites(home, path: Path, report: dict) -> int:
    made = {result["site"] for result in report["results"]}
    for name, brief in SITE_BRIEFS.items():
        if name in made:
            continue
        reply = home.ask_once(SITE_REQUEST.format(brief=brief))
        if problem := home.engine_problem():
            print(f"stopped: {problem}. Run the same command with --out {path} to carry on.", file=sys.stderr)
            return 1
        files = site_grading.site_in_reply(reply)
        report["results"].append({"site": name, "files": {key: value.decode("utf-8") for key, value in files.items()}})
        save(path, report)
    return 0


def grade_made_sites(options, path: Path, report: dict, engine_url: str, opinion_model: str) -> None:
    for result in report["results"]:
        if result.get("works") in (None, site_grading.NOT_GRADED, site_grading.SLOW):
            files = {name: text.encode("utf-8") for name, text in result["files"].items()}
            result.update(site_grading.grade_site(files, options.seconds, engine_url, opinion_model))
            save(path, report)
        print(site_grading.site_text(result["site"], result), flush=True)


def command_sites(options) -> int:
    if not site_browser.find_browser():
        print("no Chrome, Chromium or Edge is installed here, so websites cannot be graded", file=sys.stderr)
        return 2
    path = options.out
    try:
        with task_home.scoring_home(options.config, options.model) as home:
            quieten_the_brain()
            if problem := home.engine_problem():
                print(problem, file=sys.stderr)
                return 2
            import settings

            opinion_model = "" if options.no_opinion else picture_model(home)
            path, report = continued(options.out, "sites", home.config["model"])
            if code := asked_for_sites(home, path, report):
                return code
        grade_made_sites(options, path, report, settings.ARTY_ENGINE_URL, opinion_model)
    except KeyboardInterrupt:
        print(f"\nstopped. Run the same command with --out {path} to carry on.", file=sys.stderr)
        return INTERRUPTED
    except OSError as error:
        print(f"stopped: {type(error).__name__}. Run the same command with --out {path} to carry on.", file=sys.stderr)
        return 1
    working, slow, ungraded = (sum(result["works"] == wanted for result in report["results"])
                               for wanted in ("works", site_grading.SLOW, site_grading.NOT_GRADED))
    print(f"\nworks: {working} of {len(report['results'])} websites, {slow} slow, {ungraded} not graded. Looks and opinion are listed per site and are not part of that.")
    print(f"saved {path}")
    return 0


def header(text: str) -> tuple[str, str]:
    name, colon, value = text.partition(":")
    if not colon or not name.strip() or not value.strip():
        raise argparse.ArgumentTypeError("a header looks like Name: value")
    return name.strip(), value.strip()


def seconds(text: str) -> float:
    found = float(text)
    if not 0 < found <= LONGEST_WAIT_SECONDS:
        raise argparse.ArgumentTypeError(f"more than 0 and at most {LONGEST_WAIT_SECONDS} seconds")
    return found


def setup_name(text: str) -> str:
    if text == "own":
        return benchmark.OWN
    if len(text) == 1 and "A" <= text <= "Z":
        return f"setup {text}"
    raise argparse.ArgumentTypeError("own, or one capital letter: results name no other setup")


def read_benchmark(path: Path, may_be_unfinished: bool = False) -> dict:
    try:
        return benchmark.checked(read_json(path), may_be_unfinished)
    except benchmark.NotThisJob as problem:
        raise NotAResultFile(f"{path} {problem}") from None
    except NotAResultFile:
        raise
    except Exception:
        raise NotAResultFile(f"{path} is damaged: it holds values that no result has") from None


def how_to_carry_on(path: Path) -> str:
    return f"Run the same command with --out {path} to carry on" if path.exists() else "Nothing was saved"


def command_benchmark(options) -> int:
    path = options.out or RESULTS / f"benchmark-{datetime.now():%Y-%m-%d-%H%M%S}-{options.setup.replace(' ', '-')}.json"
    begun = read_benchmark(path, may_be_unfinished=True) if path.exists() else None
    if begun and benchmark.is_whole(begun):
        print("the result file is already there; name another with --out", file=sys.stderr)
        return 2
    try:
        assistant = benchmark.Assistant(options.url, os.environ.get("BENCHMARK_KEY", "").strip(), options.model, options.where, dict(options.header),
                                        options.timeout, tuple(options.leave_out))
        report = benchmark.run(assistant, options.setup, options.repeats, options.speed_runs, options.cold_command, options.own_tools,
                               options.tool_port, lambda line: print(line, flush=True), lambda report: save(path, report), begun)
    except KeyboardInterrupt:
        print(f"\nstopped. {how_to_carry_on(path)}.", file=sys.stderr)
        return INTERRUPTED
    except benchmark.AnsweredOnline as reason:
        print(f"stopped: {reason}", file=sys.stderr)
        return 1
    except benchmark.Stopped as reason:
        print(f"stopped: {reason}. {how_to_carry_on(path)}.", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"stopped: {type(error).__name__}. Is --tool-port free, and can the result be written? {how_to_carry_on(path)}.", file=sys.stderr)
        return 1
    print(f"\n{benchmark.table([report])}")
    print(f"saved {path}")
    return 1 if benchmark.not_scored(report["results"]) or benchmark.too_long(report["results"]) else 0


def command_benchmark_table(options) -> int:
    print(benchmark.table([read_benchmark(path) for path in options.paths]))
    return 0


def command_benchmark_tools(options) -> int:
    with stand_in_tools.ToolServer(options.tool_port) as server:
        print(f"the stand-in tools are at {server.url}, described in {server.url}/openapi.json. Stop with Ctrl+C", flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return 0


def add_benchmark(commands) -> None:
    run = commands.add_parser("benchmark", help="score any assistant that has an OpenAI-compatible address")
    run.add_argument("--url", default=os.environ.get("BENCHMARK_URL", ""), help="its address, ending in /v1 (default: BENCHMARK_URL)")
    run.add_argument("--model", default="Arty", help="the model name to ask for; it is never written into a result")
    run.add_argument("--setup", type=setup_name, default="own", help="own, or A, B, C... for another setup")
    run.add_argument("--where", required=True, choices=(benchmark.HOME, benchmark.ONLINE), help="where its model runs")
    run.add_argument("--repeats", type=int, default=3, help="how often to run each task")
    run.add_argument("--speed-runs", type=int, default=benchmark.FEWEST_SPEED_RUNS, help="how often to take each time",
                     choices=range(benchmark.FEWEST_SPEED_RUNS, benchmark.MOST_SPEED_RUNS + 1))
    run.add_argument("--cold-command", default="", help="a command of yours that makes the setup cold, run before each cold start")
    run.add_argument("--own-tools", action="store_true", help="the setup calls the stand-in tools itself, so they are not sent to it")
    run.add_argument("--timeout", type=seconds, default=600.0, help="seconds for one task with all its answers and tool calls, or for one speed answer")
    run.add_argument("--leave-out", nargs="+", default=[], choices=benchmark.LEAVES_OUT, help="settings the setup does not take")
    run.add_argument("--header", type=header, action="append", default=[], help="an extra header, as 'Name: value'")
    run.add_argument("--out", type=Path, help="result file; given one of a stopped run, it carries on from there")
    tools = commands.add_parser("benchmark-tools", help="only run the stand-in tools, to connect a setup to them")
    for command in (run, tools):
        command.add_argument("--tool-port", type=int, default=0, help="a fixed port on this computer for the stand-in tools")
    table = commands.add_parser("benchmark-table", help="put results of the benchmark in one table")
    table.add_argument("paths", nargs="+", type=Path)


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=DESCRIPTION)
    commands = top.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the everyday tasks")
    run.add_argument("--group", default="", choices=("", *task_set.GROUPS), help="one group only")
    run.add_argument("--repeats", type=int, default=1, help="how often to run each task; 5 to see a change of 10 in 100")
    sites = commands.add_parser("sites", help="ask for websites and grade them")
    sites.add_argument("--no-opinion", action="store_true", help="leave out the picture model's opinion")
    sites.add_argument("--seconds", type=float, default=site_grading.SITE_SECONDS, help="time limit for grading one website")
    for command in (run, sites):
        command.add_argument("--model", default="", help="an installed model to run the assistant on (default: the home's main model)")
        command.add_argument("--config", default=default_config(), help="the home's brain.json, for its model settings")
        command.add_argument("--out", type=Path, help="result file; given one that exists, it carries on from there")
    compare = commands.add_parser("compare", help="compare two result files of the tasks")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    grade = commands.add_parser("grade", help="grade a website: a folder, a page, or a text file holding a reply with code blocks")
    grade.add_argument("paths", nargs="+", type=Path)
    grade.add_argument("--seconds", type=float, default=site_grading.SITE_SECONDS, help="time limit for one website")
    grade.add_argument("--picture-model", default="", help="also ask this installed picture model for its opinion")
    grade.add_argument("--engine", default=os.environ.get("ARTY_ENGINE_URL", "http://127.0.0.1:11438"), help="the model engine")
    grade.add_argument("--out", type=Path, help="save the grade here")
    add_benchmark(commands)
    return top


def main(arguments=None) -> int:
    options = parser().parse_args(arguments)
    if getattr(options, "repeats", 1) < 1:
        print("--repeats must be at least 1", file=sys.stderr)
        return 2
    command = {"run": command_run, "compare": command_compare, "grade": command_grade, "sites": command_sites, "benchmark": command_benchmark,
               "benchmark-table": command_benchmark_table, "benchmark-tools": command_benchmark_tools}[options.command]
    try:
        return command(options)
    except ImportError as error:
        print(f"the brain cannot run here ({error}); the tasks and sites need Linux, as the brain does", file=sys.stderr)
        return 2
    except (site_browser.NoBrowser, task_home.NoTestMode, ValueError, FileNotFoundError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
