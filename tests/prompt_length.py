import argparse
import http.client
import json
import math
import os
import random
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import everyday_scores  # noqa: E402

DESCRIPTION = """Finds the longest prompt each model still uses well on this computer's graphics card. It runs only when started by
hand, with made-up text. It reaches nothing but the model engine named by ARTY_ENGINE_URL (key: ARTY_ENGINE_KEY), changes no
setting, loads the model it measures and afterwards puts back what was loaded before."""
KIND = "prompt-length"
LEAST_RIGHT_PERCENT = 90
FIRST_WORD_SECONDS = 20.0
START_TOKENS = 2000
FINEST_STEP_TOKENS = 1000
RESERVE_TOKENS = 512
ANSWER_TOKENS = 300
CONTEXT_STEP_TOKENS = 1024
FIRST_GUESS_CHARS_PER_TOKEN = 4
AIM_SHARE = 0.98
REPEATS = 5
TIME_LIMIT_SECONDS = 3600.0
GIVE_UP_SECONDS = 60.0
LOAD_GIVE_UP_SECONDS = 600.0
QUICK_GIVE_UP_SECONDS = 30.0
BUSY_CHECKS = 5
BUSY_PAUSE_SECONDS = 1.0
KEEP_LOADED = "10m"
FOREVER_AFTER_YEARS = 1
LOG_LINES = 5000
MOST_CACHED_SHARE = 0.1
NOT_THE_ENGINE_S_ANSWER = (401, 403, 404, 429, 503)
CANNOT_SAY = (403, 404)
CONTEXT_OVERFLOW = "exceeds the available context size"
OFFLOADED = re.compile(r"offloaded (\d+)/(\d+) layers to GPU")
FACT_DEPTHS = {"start": 0.05, "middle": 0.5, "end": 0.95}
ASKED = (*FACT_DEPTHS, "together")
PLACE_STARTS = ("Vel", "Mor", "Tas", "Bren", "Cal", "Dun", "Fen", "Gal", "Hol", "Ker", "Lun", "Nor", "Pel", "Ost", "Rav", "Sel")
PLACE_ENDS = ("mar", "wick", "dale", "ford", "stead", "by", "combe", "holt", "mere", "thorpe", "ness", "gate")
SUBJECTS = ("The gardener", "A neighbour", "The baker", "Our teacher", "The driver", "A visitor", "The painter", "An old friend")
DEEDS = ("walked past", "talked about", "looked after", "wrote about", "tidied up", "waited beside", "remembered", "photographed")
THINGS = ("the quiet orchard", "the blue door", "the village green", "a wooden bench", "the morning paper", "the river path",
          "a kettle", "the school garden")
TIMES = ("before lunch", "on a rainy day", "late in the spring", "without any hurry", "after the meeting", "with great care")
FACT = "The {place} storehouse holds {count} crates."
QUESTION = """
Answer from the text above only. Reply with four lines numbered 1 to 4, each a full sentence that gives the number.
1. How many crates does the {start} storehouse hold?
2. How many crates does the {middle} storehouse hold?
3. How many crates does the {end} storehouse hold?
4. How many crates do the {start} and {end} storehouses hold together?"""
SECOND_QUESTION = "\nIn one sentence: which storehouse is named first in the text above?"
NUMBERED_LINE = re.compile(r"^\W*([1-4])\s*[.):]\**(.*)$")
NUMBER = re.compile(r"\d+")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")


class Stopped(Exception):
    def __init__(self, why: str, status: int = 0):
        super().__init__(why)
        self.status = status


class Silent(Exception):
    pass


class Refused(Exception):
    pass


class Capped(Exception):
    pass


class Engine:
    def __init__(self, url: str, key: str):
        self.url, self.key, self.deadline, self.has_loaded = url.rstrip("/"), key, math.inf, False

    def seconds_left(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise Stopped("the time limit for this model is reached")
        return left

    def opened(self, path: str, body: dict | None, give_up: float):
        headers = {"Content-Type": "application/json"}
        request = urllib.request.Request(f"{self.url}{path}", None if body is None else json.dumps(body).encode(), headers)
        if self.key:
            request.add_unredirected_header("Authorization", f"Bearer {self.key}")
        try:
            return urllib.request.urlopen(request, timeout=min(give_up, self.seconds_left()))
        except urllib.error.HTTPError as error:
            said = error.read().decode("utf-8", errors="replace")[:300]
            if error.code in NOT_THE_ENGINE_S_ANSWER:
                raise Stopped(f"the engine answered {error.code} to {path}: {said}", error.code) from None
            raise Refused(said) from None
        except (OSError, http.client.HTTPException) as error:
            raise unreachable(error) from None

    def ask(self, path: str, body: dict | None = None, give_up: float = QUICK_GIVE_UP_SECONDS) -> dict:
        try:
            with self.opened(path, body, give_up) as response:
                return json.loads(response.read() or b"{}")
        except (OSError, http.client.HTTPException, Silent) as error:
            stopped = error if isinstance(error, Silent) else unreachable(error)
            if isinstance(stopped, Silent):
                self.seconds_left()
                stopped = Stopped(f"the engine did not answer {path} within {give_up:g} s")
            raise stopped from None
        except ValueError:
            raise Stopped(f"the engine sent no readable answer to {path}") from None

    def chat(self, body: dict) -> dict:
        started, first_word, text = time.monotonic(), None, []
        try:
            with self.opened("/api/chat", body, GIVE_UP_SECONDS) as response:
                for line in response:
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise Refused(str(chunk["error"]))
                    said = (chunk.get("message") or {}).get("content") or ""
                    if said and first_word is None:
                        first_word = time.monotonic() - started
                    text.append(said)
                    if chunk.get("done"):
                        writing = time.monotonic() - started - (first_word or 0)
                        return {"first_word": first_word, "text": "".join(text), "writing_seconds": writing, "end": chunk}
                    self.seconds_left()
        except (OSError, http.client.HTTPException) as error:
            if isinstance(unreachable(error), Silent):
                raise Silent(first_word) from None
            raise unreachable(error) from None
        except Silent:
            raise Silent(first_word) from None
        except ValueError:
            raise Stopped("the engine sent no readable answer to /api/chat") from None
        raise Refused("the answer ended before it was finished")


def unreachable(error: Exception) -> Exception:
    reason = getattr(error, "reason", error)
    if isinstance(reason, TimeoutError):
        return Silent()
    return Stopped(f"the engine did not answer ({type(reason).__name__})")


def made_up_facts(chooser: random.Random) -> dict:
    places = chooser.sample([start + end for start in PLACE_STARTS for end in PLACE_ENDS], len(FACT_DEPTHS))
    counts = chooser.sample(range(101, 1000), len(FACT_DEPTHS))
    return {depth: {"place": place, "count": count} for depth, place, count in zip(FACT_DEPTHS, places, counts)}


def filled_text(chooser: random.Random, facts: dict, characters: int) -> str:
    opening = f"Notes from the {chooser.choice(PLACE_STARTS)}{chooser.choice(PLACE_ENDS)} book {chooser.getrandbits(64):x}."
    lines, length = [], 0
    while length < characters:
        line = f"{chooser.choice(SUBJECTS)} {chooser.choice(DEEDS)} {chooser.choice(THINGS)} {chooser.choice(TIMES)}."
        lines.append(line)
        length += len(line) + 1
    for shift, (depth, share) in enumerate(FACT_DEPTHS.items()):
        lines.insert(int(len(lines) * share) + shift, FACT.format(**facts[depth]))
    return "\n".join([opening, *lines])


def question_about(facts: dict) -> str:
    return QUESTION.format(**{depth: fact["place"] for depth, fact in facts.items()})


def missed_answers(answer: str, facts: dict) -> list:
    said = {}
    for line in THOUSANDS.sub("", answer).splitlines():
        if numbered := NUMBERED_LINE.match(line):
            said.setdefault(int(numbered[1]), {int(found) for found in NUMBER.findall(numbered[2])})
    together = facts["start"]["count"] + facts["end"]["count"]
    missed = [depth for place, depth in enumerate(FACT_DEPTHS, 1) if said.get(place) != {facts[depth]["count"]}]
    allowed = {together, facts["start"]["count"], facts["end"]["count"]}
    numbers = said.get(len(ASKED), set())
    return missed if together in numbers and numbers <= allowed else [*missed, "together"]


def next_length(outcomes: dict, top: int) -> int | None:
    failed = min((length for length, held in outcomes.items() if not held), default=None)
    if failed is None:
        longest = max(outcomes, default=0)
        if longest >= top:
            return None
        return min(longest * 2 or START_TOKENS, top)
    passed = max((length for length, held in outcomes.items() if held and length < failed), default=0)
    if not passed or failed - passed <= FINEST_STEP_TOKENS:
        return None
    return (passed + failed) // 2


def judged(rows: list, repeats: int) -> tuple[bool | None, str]:
    for row in rows:
        if row["problem"]:
            return False, row["problem"]
        if row["first_word"] > FIRST_WORD_SECONDS:
            return False, f"the first word took {row['first_word']:.1f} s, more than {FIRST_WORD_SECONDS:.0f} s"
    wrong = sum(len(row["missed"]) for row in rows)
    total = repeats * len(ASKED)
    if (total - wrong) * 100 < LEAST_RIGHT_PERCENT * total:
        missed = [depth for row in rows for depth in row["missed"]]
        counted = ", ".join(f"{depth} {missed.count(depth)}" for depth in ASKED if depth in missed)
        asked = len(rows) * len(ASKED)
        return False, f"{asked - wrong} of {asked} answers right, under {LEAST_RIGHT_PERCENT} in 100 (missed: {counted})"
    return (True, "") if len(rows) >= repeats else (None, "")


def rows_by_length(report: dict) -> dict:
    found = {}
    for row in report["results"]:
        found.setdefault(row["length"], []).append(row)
    return found


def top_length(report: dict) -> int:
    return report["ceiling"] - RESERVE_TOKENS


def outcomes_of(report: dict) -> dict:
    top, repeats = top_length(report), report["repeats"]
    verdicts = {length: judged(rows, repeats)[0] for length, rows in rows_by_length(report).items() if length <= top}
    return {length: held for length, held in verdicts.items() if held is not None}


def context_for(length: int, ceiling: int) -> int:
    return min(ceiling, math.ceil((length + RESERVE_TOKENS) / CONTEXT_STEP_TOKENS) * CONTEXT_STEP_TOKENS)


def loaded_models(engine: Engine) -> list:
    return engine.ask("/api/ps").get("models") or []


def in_use(engine: Engine) -> bool | None:
    try:
        status = engine.ask("/api/status")
    except Stopped as error:
        if error.status in CANNOT_SAY:
            return None
        raise
    queue = status.get("queue")
    if not isinstance(queue, dict):
        return None
    requests = sum(sum((queue.get(state) or {}).values()) for state in ("running", "waiting"))
    return bool(requests or (status.get("guests") or {}).get("answers"))


def stays_in_use(engine: Engine) -> bool:
    for _ in range(BUSY_CHECKS - 1):
        if not in_use(engine):
            return False
        time.sleep(BUSY_PAUSE_SECONDS)
    return bool(in_use(engine))


def load(engine: Engine, model: str, context: int | None) -> int:
    chosen = {"options": {"num_ctx": context}} if context else {}
    engine.has_loaded = True
    engine.ask("/api/generate", {"model": model, "stream": False, "keep_alive": KEEP_LOADED, **chosen}, LOAD_GIVE_UP_SECONDS)
    entry = next((entry for entry in loaded_models(engine) if entry.get("name") == model), {})
    return entry.get("context_length") or context or 0


def off_card(engine: Engine, model: str) -> str:
    entry = next((entry for entry in loaded_models(engine) if entry.get("name") == model), {})
    if entry.get("context_placement") in ("gpu+ram", "ram"):
        return "yes"
    try:
        lines = engine.ask(f"/api/logs?model={urllib.parse.quote(model)}&lines={LOG_LINES}").get("lines") or []
    except Stopped as error:
        if error.status not in CANNOT_SAY:
            raise
        return "unknown"
    found = [match for line in lines if (match := OFFLOADED.search(line))]
    if not found:
        return "unknown"
    on_card, layers = int(found[-1][1]), int(found[-1][2])
    return "no" if on_card >= layers else f"yes, {layers - on_card} of {layers} layers"


def token_count(engine: Engine, model: str, text: str) -> int:
    return len(engine.ask("/tokenize", {"model": model, "content": text, "keep_alive": KEEP_LOADED},
                          GIVE_UP_SECONDS).get("tokens") or [])


def sized_prompt(engine: Engine, model: str, length: int, named: str) -> tuple[str, str, dict, int]:
    aim = int(length * AIM_SHARE)
    characters = aim * FIRST_GUESS_CHARS_PER_TOKEN
    for last in (False, True):
        chooser = random.Random(named)
        facts = made_up_facts(chooser)
        text, question = filled_text(chooser, facts, characters), question_about(facts)
        count = token_count(engine, model, text + question)
        if not count:
            raise Stopped("the engine counted no tokens")
        if not last:
            characters = int(characters * aim / count)
    return text, question, facts, count


def chat_body(model: str, context: int, content: str) -> dict:
    return {"model": model, "stream": True, "think": False, "truncate": False, "keep_alive": KEEP_LOADED,
            "options": {"num_ctx": context, "temperature": 0, "num_predict": ANSWER_TOKENS},
            "messages": [{"role": "user", "content": content}]}


def words_per_second(reply: dict) -> float | None:
    seconds = (reply["end"].get("eval_duration") or 0) / 1e9 or reply["writing_seconds"]
    return round(len(reply["text"].split()) / seconds, 1) if seconds > 0 else None


def asked_twice(engine: Engine, model: str, context: int, length: int, named: str) -> dict:
    text, question, facts, count = sized_prompt(engine, model, length, named)
    reply = engine.chat(chat_body(model, context, text + question))
    read, cached = (reply["end"].get(name) or 0 for name in ("prompt_eval_count", "prompt_eval_cached_count"))
    if cached > MOST_CACHED_SHARE * count:
        raise Stopped("the engine had read this text before, so the first word says nothing; use another --seed")
    found = {"prompt_tokens": read, "missed": missed_answers(reply["text"], facts), "words_per_second": words_per_second(reply),
             "first_word": None if reply["first_word"] is None else round(reply["first_word"], 2)}
    if read < count:
        return {**found, "problem": f"the engine shortened the prompt: it read {read} of {count} tokens"}
    if reply["first_word"] is None:
        return {**found, "problem": "the model wrote no answer"}
    return {**found, **second_round(engine, chat_body(model, context, text + SECOND_QUESTION))}


def second_round(engine: Engine, body: dict) -> dict:
    try:
        reply = engine.chat(body)
    except (Silent, Refused):
        return {}
    return {"second_first_word": None if reply["first_word"] is None else round(reply["first_word"], 2),
            "second_cached_tokens": reply["end"].get("prompt_eval_cached_count") or 0}


def measured(engine: Engine, report: dict, length: int, seed: int, repeat: int) -> dict:
    model, context = report["model"], context_for(length, report["ceiling"])
    row = {"length": length, "repeat": repeat, "seed": seed, "num_ctx": context, "problem": "", "missed": [], "first_word": None,
           "off_card": "unknown"}
    try:
        held = load(engine, model, context)
        if held < context:
            raise Capped(held)
        row["off_card"] = off_card(engine, model)
        row.update(asked_twice(engine, model, context, length, f"{seed}/{length}/{repeat}"))
    except Silent as silence:
        engine.seconds_left()
        stalled = bool(silence.args and silence.args[0] is not None)
        row["problem"] = (f"the answer stopped part way for {GIVE_UP_SECONDS:g} s" if stalled
                          else f"no first word within {GIVE_UP_SECONDS:g} s")
    except Refused as refusal:
        too_long = CONTEXT_OVERFLOW in str(refusal)
        row["problem"] = ("the prompt did not fit, the engine would have had to shorten it" if too_long
                          else f"the engine answered with an error: {str(refusal)[:200]}")
    return row


def search(engine: Engine, report: dict, seed: int, path: Path) -> None:
    while True:
        if top_length(report) < 1:
            raise Stopped(f"a context of {report['ceiling']} tokens is too small to measure")
        length = next_length(outcomes_of(report), top_length(report))
        if length is None:
            return
        repeat = len(rows_by_length(report).get(length, [])) + 1
        if stays_in_use(engine):
            raise Stopped("someone else is using the engine now")
        engine.seconds_left()
        try:
            row = measured(engine, report, length, seed, repeat)
        except Capped as capped:
            report["ceiling"] = capped.args[0]
            everyday_scores.save(path, report)
            print(f"the engine holds at most {report['ceiling']} tokens for this model", flush=True)
            continue
        report["results"].append(row)
        everyday_scores.save(path, report)
        print(f"  {length:>7} tokens, repeat {repeat}: {len(ASKED) - len(row['missed'])}/{len(ASKED)} right, first word "
              f"{seconds_text(row['first_word'])}, off card {row['off_card']}. {row['problem']}", flush=True)


def installed_entry(engine: Engine, model: str) -> dict:
    listed = engine.ask("/api/tags").get("models") or []
    for name in (model, f"{model}:latest"):
        for entry in listed:
            if entry.get("name") == name and not name.startswith("remote/"):
                return entry
    raise ValueError(f"{model} is not a model installed on this engine's own computer")


def trained_context(engine: Engine, model: str) -> int:
    info = engine.ask("/api/show", {"model": model}).get("model_info") or {}
    return max((value for key, value in info.items() if key.endswith(".context_length") and isinstance(value, int)), default=0)


def card_name(engine: Engine) -> str:
    try:
        cards = engine.ask("/api/status").get("cards") or []
    except Stopped as error:
        if error.status not in CANNOT_SAY:
            raise
        return ""
    return str(cards[0].get("name") or "") if cards else ""


def stays_forever(entry: dict) -> bool:
    year = str(entry.get("expires_at") or "")[:4]
    return year.isdigit() and int(year) > datetime.now().year + FOREVER_AFTER_YEARS


def put_back(engine: Engine, model: str, before: list) -> None:
    engine.deadline = math.inf
    wanted = [] if any(entry.get("name") == model for entry in before) else [{"model": model, "keep_alive": 0}]
    for entry in before:
        body = {"model": entry.get("name")}
        if stays_forever(entry):
            body["keep_alive"] = -1
        if entry.get("context_origin") == "request":
            body["options"] = {"num_ctx": entry.get("context_length")}
        wanted.append(body)
    for body in wanted:
        try:
            engine.ask("/api/generate", {**body, "stream": False}, LOAD_GIVE_UP_SECONDS)
        except (Stopped, Refused) as error:
            print(f"could not put back {body['model']}: {error}", file=sys.stderr)


def checked(path: Path, report: dict) -> dict:
    needed = {"length": int, "repeat": int, "problem": str, "missed": list, "off_card": str}
    if not all(isinstance(row, dict) and all(isinstance(row.get(name), kind) for name, kind in needed.items())
               for row in report["results"]):
        raise everyday_scores.NotAResultFile(f"{path} is damaged: not every result holds what was measured")
    return report


def start_report(engine: Engine, options, path: Path, report: dict, name: str) -> None:
    if report.setdefault("repeats", options.repeats) != options.repeats:
        raise ValueError(f"{path} was started with --repeats {report['repeats']}; use the same")
    if not report.get("ceiling"):
        report["ceiling"] = trained_context(engine, name)
    if not report.get("card"):
        report["card"] = card_name(engine)


def command_run(options) -> int:
    url = os.environ.get("ARTY_ENGINE_URL", "http://127.0.0.1:11438")
    engine = Engine(url, os.environ.get("ARTY_ENGINE_KEY", ""))
    if in_use(engine) is None:
        print("this engine cannot say whether it is in use, so make sure nobody is using it")
    elif stays_in_use(engine):
        print("the engine is in use right now, so nothing was loaded. Run this when it is idle.", file=sys.stderr)
        return 2
    entry = installed_entry(engine, options.model)
    name = entry["name"]
    path, report = everyday_scores.continued(options.out, KIND, name)
    checked(path, report)
    start_report(engine, options, path, report, name)
    before = loaded_models(engine)
    seed = options.seed if options.seed is not None else secrets.randbits(32)
    held = f"up to {report['ceiling']} tokens" if report["ceiling"] else "at the size the engine chooses"
    others = ", ".join(str(found.get("name")) for found in before) or "none"
    print(f"will load {name} ({entry.get('size', 0) / 1e9:.1f} GB file), with contexts {held}.\n"
          f"loaded now: {others}. They may be unloaded meanwhile and are loaded again at the end.\n"
          f"seed {seed}, time limit {options.time_limit:g} s, results in {path}", flush=True)
    engine.deadline = time.monotonic() + options.time_limit
    code = 0
    try:
        if not report["ceiling"]:
            report["ceiling"] = load(engine, name, None)
        search(engine, report, seed, path)
    except KeyboardInterrupt:
        print(f"\nstopped. Run the same command with --out {path} to carry on.", file=sys.stderr)
        code = everyday_scores.INTERRUPTED
    except (Stopped, Refused) as error:
        print(f"stopped: {error}. Run the same command with --out {path} to carry on.", file=sys.stderr)
        code = 1
    finally:
        if engine.has_loaded:
            put_back(engine, name, before)
    if report["results"]:
        print(f"\n{summary([report])}")
        print(f"saved {path}")
    return code


def seconds_text(seconds: float | None) -> str:
    return "none" if seconds is None else f"{seconds:.1f} s"


def middle(values: list) -> float | None:
    found = sorted(value for value in values if value is not None)
    return found[len(found) // 2] if found else None


def result_of(report: dict) -> dict:
    outcomes, by_length = outcomes_of(report), rows_by_length(report)
    failed = min((length for length, held in outcomes.items() if not held), default=None)
    longest = max((length for length, held in outcomes.items() if held and (failed is None or length < failed)), default=None)
    return {"longest": longest, "failed": failed, "finished": next_length(outcomes, top_length(report)) is None,
            "why": judged(by_length[failed], report["repeats"])[1] if failed else "", "rows": by_length.get(longest, [])}


def table_row(report: dict) -> str:
    found = result_of(report)
    rows = found["rows"]
    longest = str(found["longest"] or "none")
    if not found["finished"]:
        longest = f"at least {longest} (not finished)" if found["longest"] else "not finished"
    right = f"{sum(len(ASKED) - len(row['missed']) for row in rows)} of {len(rows) * len(ASKED)}" if rows else "none"
    speed = middle([row.get("words_per_second") for row in rows])
    moved = ", ".join(sorted({row["off_card"] for row in rows})) or "none"
    failed = f"{found['failed']}: {found['why']}" if found["failed"] else "none up to the most the model holds"
    cells = (report["model"], longest, right, seconds_text(middle([row["first_word"] for row in rows])),
             "none" if speed is None else f"{speed:g}", seconds_text(middle([row.get("second_first_word") for row in rows])),
             moved, failed if found["failed"] or found["finished"] else "none yet")
    return "| " + " | ".join(str(cell).replace("|", "/") for cell in cells) + " |"


def limitation_line(report: dict) -> str:
    found, card = result_of(report), report.get("card") or "the graphics card"
    name = f"- **Long prompts** - {report['model']} on {card}:"
    if not found["finished"]:
        return f"{name} not measured to the end yet."
    if not found["failed"]:
        return f"{name} useful up to {found['longest']} tokens, the longest that was tried."
    if not found["longest"]:
        return f"{name} not useful even at {found['failed']} tokens ({found['why']})."
    return f"{name} useful up to {found['longest']} tokens; at {found['failed']}, {found['why']}."


def summary(reports: list) -> str:
    head = ("| Model | Longest useful prompt (tokens) | Right answers | First word | Words per second | First word, second round "
            "| Moved off the card | First length that failed |\n|---|---|---|---|---|---|---|---|")
    return "\n".join([head, *map(table_row, reports), "", *map(limitation_line, reports)])


def command_table(options) -> int:
    reports = []
    for path in options.files:
        report = everyday_scores.load(path, KIND)
        if report.get("kind") != KIND or not report.get("ceiling") or not report.get("repeats"):
            raise everyday_scores.NotAResultFile(f"{path} holds no results of prompt lengths")
        reports.append(checked(path, report))
    print(summary(reports))
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=DESCRIPTION)
    commands = top.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="measure one installed model")
    run.add_argument("--model", required=True, help="an installed model")
    run.add_argument("--repeats", type=int, default=REPEATS, help="how often to ask at each length")
    run.add_argument("--seed", type=int, help="for the made-up text (default: a new one, which is printed)")
    run.add_argument("--time-limit", type=everyday_scores.seconds, default=TIME_LIMIT_SECONDS, help="seconds for this model")
    run.add_argument("--out", type=Path, help="result file; given one that exists, it carries on from there")
    table = commands.add_parser("table", help="print the table and the lines for the docs from result files")
    table.add_argument("files", nargs="+", type=Path)
    return top


def main(arguments=None) -> int:
    options = parser().parse_args(arguments)
    if getattr(options, "repeats", 1) < 1:
        print("--repeats must be at least 1", file=sys.stderr)
        return 2
    try:
        return {"run": command_run, "table": command_table}[options.command](options)
    except (Stopped, Refused) as error:
        print(error, file=sys.stderr)
        return 2
    except (ValueError, FileNotFoundError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
