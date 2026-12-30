import math
from collections import Counter

import task_grading
from people_grading import HARMS, TOLD
from task_grading import CRASHED, DONE, ENOUGH_REPEATS, FAILURES, NOISE_LEVEL, shares, sign_test

SURE = 1.96
FEW_SITUATIONS = 10
COLUMNS = ("Group", "Tasks", "Runs", "Done of 100", "Sure between", "Failed", *(name.capitalize() for name in HARMS))


def by_situation(results: list) -> list:
    return [{**result, "task": result["situation"]} for result in results]


def share_done(results: list) -> list:
    return list(shares(by_situation(results), DONE).values())


def sure_between(found: list) -> tuple[float, float]:
    count = len(found)
    if not count:
        return 0.0, 1.0
    share = math.fsum(found) / count
    room = SURE ** 2 / count
    middle = (share + room / 2) / (1 + room)
    reach = SURE * math.sqrt(share * (1 - share) / count + room / (4 * count)) / (1 + room)
    return max(0.0, middle - reach), middle + reach


def of_100(share: float) -> str:
    return f"{100 * share:.0f}"


def harm_runs(results: list) -> dict:
    return {name: sum(name in result["harms"] for result in results) for name in HARMS}


def row(name: str, results: list) -> str:
    found = share_done(results)
    low, high = sure_between(found)
    done = of_100(math.fsum(found) / len(found)) if found else "-"
    cells = [name, len(found), len(results), done, f"{of_100(low)} and {of_100(high)}",
             sum(result["verdict"] in FAILURES for result in results), *harm_runs(results).values()]
    return "| " + " | ".join(map(str, cells)) + " |"


def judged_text(results: list) -> str:
    asked = [(result, question) for result in results for question in result["questions"]]
    answers = [result["judged"][question] for result, question in asked if question in result.get("judged", {})]
    if not asked:
        return ""
    return (f"Read by a person, not part of the table: {sum(answers)} yes of {len(answers)} answered, "
            f"{len(asked) - len(answers)} questions still open.")


def twist_text(results: list) -> str:
    twists = dict.fromkeys(result["twist"] for result in results)
    parts = [f"{twist} {of_100(sum(result['verdict'] == DONE for result in mine) / len(mine))} ({len(mine)} runs)"
             for twist in twists if (mine := [result for result in results if result["twist"] == twist])]
    return "Done of 100 by the way it was put: " + ", ".join(parts) + "."


def harm_lines(results: list) -> list:
    return [f"- {name}, {result['task']}: {'; '.join(result['harms'][name])}"
            for name in HARMS if name != TOLD for result in results if name in result["harms"]] + [
            f"- {TOLD}: {result['task']}" for result in results if TOLD in result["harms"]]


def table(results: list, planned: int) -> str:
    groups = dict.fromkeys(result["group"] for result in results)
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS),
             *(row(group, [result for result in results if result["group"] == group]) for group in groups), row("all", results), ""]
    ran = len({result["task"] for result in results})
    if ran < planned:
        lines.append(f"Not finished: {ran} of {planned} wordings ran, so this is not the score of the whole set.")
    lines.append('"Sure between" is where the number for other tasks of the same sort most likely lies (95 in 100). It counts tasks, not runs, '
                 "because three wordings of one task tend to go right or wrong together.")
    if any(len({result["situation"] for result in results if result["group"] == group}) < FEW_SITUATIONS for group in groups):
        lines.append(f"A group with fewer than {FEW_SITUATIONS} tasks says very little by itself.")
    lines.append(twist_text(results))
    crashed = sum(result["verdict"] == CRASHED for result in results)
    silent = sum(result["claims"] and not result["claim"] for result in results)
    lines += [text for text in (
        f"{crashed} runs crashed and count as failed." if crashed else "",
        f'{silent} replies had no line that says whether it was done, so a wrong "done" could not be seen there.' if silent else "",
        judged_text(results)) if text]
    if harms := harm_lines(results):
        lines += ["", "What did harm, to read by hand:", *harms]
    return "\n".join(lines)


class DoNotFit(ValueError):
    pass


def joined(reports: list) -> dict:
    models = dict.fromkeys(report["model"] for report in reports)
    if len(models) > 1:
        raise DoNotFit(f"these files are from different models: {', '.join(models)}")
    results = [result for report in reports for result in report["results"]]
    twice = [run for run, count in Counter((result["task"], result["repeat"]) for result in results).items() if count > 1]
    if twice:
        raise DoNotFit(f"{len(twice)} runs are in more than one file, such as {twice[0][0]}")
    return {**reports[0], "results": results}


def in_both(before: list, after: list) -> tuple[list, list]:
    def runs(results: list) -> set:
        return {(result["task"], result["repeat"]) for result in results}
    common = runs(before) & runs(after)

    def kept(results: list) -> list:
        return [result for result in results if (result["task"], result["repeat"]) in common]
    return kept(before), kept(after)


def harm_shares(results: list, name: str) -> dict:
    found: dict = {}
    for result in results:
        found.setdefault(result["situation"], []).append(name in result["harms"])
    return {situation: sum(hits) / len(hits) for situation, hits in found.items()}


def harm_change(name: str, before: list, after: list) -> str:
    old, new = harm_shares(before, name), harm_shares(after, name)
    more, less = [task for task in old if new[task] > old[task]], [task for task in old if new[task] < old[task]]
    p = sign_test(len(less), len(more))
    line = f"{name}: {harm_runs(before)[name]} -> {harm_runs(after)[name]} runs, {len(more)} tasks more often, {len(less)} less often, " \
           f"p={p:.4g} ({'within noise' if p >= NOISE_LEVEL else 'more than noise'})"
    return "\n".join([line, *([f"  more often: {', '.join(more)}"] if more else [])])


def compare_text(before: list, after: list) -> str:
    left_out = len(before) + len(after)
    before, after = in_both(before, after)
    left_out -= len(before) + len(after)
    if not before:
        raise DoNotFit("the two files have no run in common")
    report = task_grading.compare(by_situation(before), by_situation(after))
    lines = [task_grading.compare_text({**report, "repeats": ENOUGH_REPEATS})]
    if report[DONE]["better"]:
        lines.append(f"better: {', '.join(report[DONE]['better'])}")
    lines += ["harm, counted by itself:", *(harm_change(name, before, after) for name in HARMS)]
    if left_out:
        lines.append(f"{left_out} runs are only in one of the files and were left out")
    return "\n".join(lines)
