import argparse
import json
import logging
import os
import sys
import unittest.mock
from collections import Counter
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_home  # noqa: E402

DESCRIPTION = """Runs the check-up of a model several times and shows how steady its result is: the scores of each run, the answers that did
not pass and how often each question failed. It runs only when started by hand and works in a temporary folder, so it changes no level and
nothing else of the home. It reaches nothing but the model engine named by --engine (default: ARTY_ENGINE_URL; key: ARTY_ENGINE_KEY)."""
WORDINGS = {"now": "READ_PROMPT", "what-happened": "READ_PROMPT_WHAT_HAPPENED", "words-first": "READ_PROMPT_WORDS_FIRST"}
DEFAULT_ENGINE = "http://127.0.0.1:11438"
HOME_CONFIG = "/srv/ai/brain/brain.json"
MOST_SHOWN = 160
INTERRUPTED = 130
WRONG, UNSURE, LOST, TOO_LOOSE = "wrong", "can't be read for sure", "empty, broken off or unreadable", "read an unclear reply as an answer"


class Seen(NamedTuple):
    feature: str
    question: str
    failed_as: str
    reply: str


class Run(NamedTuple):
    scores: dict
    tier: str
    seen: list


def default_config() -> str:
    found = os.environ.get("BRAIN_CONFIG", HOME_CONFIG)
    return found if Path(found).is_file() else ""


def key_of(messages: list) -> str:
    return json.dumps(messages, sort_keys=True)


def shortened(reply: dict) -> str:
    calls = [call.get("function") for call in reply.get("tool_calls") or []]
    text = " ".join([str(reply.get("content") or ""), *([json.dumps(calls, ensure_ascii=False)] if calls else [])]).strip()
    text = " ".join(text.split())
    return text if len(text) <= MOST_SHOWN else f"{text[:MOST_SHOWN]}..."


def failure_of(answer) -> str:
    grade, is_lost = answer.graded
    if grade:
        return ""
    if is_lost:
        return LOST
    if grade is None:
        return UNSURE
    return TOO_LOOSE if getattr(answer.case, "meant", "") is None else WRONG


def tier_of(scores: dict, lost_share: float) -> str:
    import model_levels

    levels = {feature: model_levels.level_for(feature, score) for feature, score in scores.items()}
    return model_levels.tier_in({"scores": scores, "levels": levels, model_levels.LOST_SHARE: lost_share})


def one_run(model: str, ask) -> Run:
    import model_check_up

    replies = {}

    def noted(model, messages, **rest):
        reply = ask(model, messages, **rest)
        replies[key_of(messages)] = shortened(reply)
        return reply

    found = model_check_up.result_of(model, noted)
    seen = [Seen(answer.feature, getattr(answer.case, "message", "") or answer.case.reply, failure_of(answer),
                 replies.get(key_of(answer.case.asked()["messages"]), "")) for answer in found.answers]
    return Run(found.scores, tier_of(found.scores, found.lost_share), seen)


def show_run(number: int, run: Run) -> None:
    print(f"run {number}: {run.tier}, " + ", ".join(f"{feature} {score:.2f}" for feature, score in run.scores.items())
          + f", {len(run.seen)} questions", flush=True)
    for seen in run.seen:
        if seen.failed_as:
            print(f"  {seen.feature}: {seen.question}\n    {seen.failed_as}: {seen.reply or '(nothing)'}", flush=True)


def show_all(runs: list) -> None:
    asked = Counter((seen.feature, seen.question) for run in runs for seen in run.seen)
    failed = Counter((seen.feature, seen.question) for run in runs for seen in run.seen if seen.failed_as)
    kinds = Counter(seen.failed_as for run in runs for seen in run.seen if seen.failed_as)
    print(f"\n{len(runs)} runs: " + ", ".join(f"{tier} {count}" for tier, count in Counter(run.tier for run in runs).most_common()))
    for feature in runs[0].scores:
        scores = [run.scores[feature] for run in runs]
        print(f"  {feature}: lowest {min(scores):.2f}, mean {sum(scores) / len(scores):.2f}, highest {max(scores):.2f}")
    print("answers that did not pass: " + (", ".join(f"{kind} {count}" for kind, count in kinds.most_common()) or "none"))
    for (feature, question), count in failed.most_common():
        print(f"  {count} of {asked[feature, question]}  {feature}: {question}")


def measure(count: int, model: str, ask) -> int:
    import model_check_up

    runs, unfinished = [], 0
    for number in range(1, count + 1):
        try:
            runs.append(one_run(model, ask))
        except (model_check_up.TooSlow, OSError, ValueError) as error:
            unfinished += 1
            print(f"run {number}: didn't finish ({type(error).__name__}: {error})", flush=True)
            continue
        show_run(number, runs[-1])
    if runs:
        show_all(runs)
    return 1 if unfinished else 0


def runs_wanted(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return int(text)


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=DESCRIPTION)
    top.add_argument("--engine", default=os.environ.get("ARTY_ENGINE_URL", DEFAULT_ENGINE), help="the model engine")
    top.add_argument("--model", default="", help="an installed model (default: the home's main model)")
    top.add_argument("--config", default=default_config(), help="the home's brain.json, for its model settings")
    top.add_argument("--runs", type=runs_wanted, default=5, help="how often to run the check-up")
    top.add_argument("--wording", choices=WORDINGS, default="now", help="the wording of the question that reads a reply")
    return top


def main(arguments=None) -> int:
    options = parser().parse_args(arguments)
    with unittest.mock.patch.dict(os.environ, {"ARTY_ENGINE_URL": options.engine.rstrip("/")}), \
            task_home.scoring_home(options.config, options.model) as home:
        logging.getLogger("brain").setLevel(logging.ERROR)
        if problem := home.engine_problem():
            print(problem, file=sys.stderr)
            return 2
        import answer_reading
        import model_check_up

        with unittest.mock.patch.object(answer_reading, "READ_PROMPT", getattr(answer_reading, WORDINGS[options.wording])):
            try:
                return measure(options.runs, home.config["model"], model_check_up.ask_engine)
            except KeyboardInterrupt:
                return INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
