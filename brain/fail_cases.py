import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import case_scrub
import connections
import engine_guard
import leak_guard
import model_choice
import models
import ratings
import secret_scrub
import store
import turn_records
from agent_loop import RESULT_ROLES, called_tools, readable_arguments, role_of
from api_support import ApiError
from archive import message_text
from native_tools import NATIVE_TOOLS
from settings import ARTY_ENGINE_URL
from steering import with_thinking

log = logging.getLogger("brain")

CASES_DIR_SETTING = "FAIL_CASES_DIR"
LIVE_CASES_DIR = "/srv/ai/brain/state/fail-cases"
SEEDS_FILE = Path(__file__).with_name("fail_case_seeds.json")
FOLDER_MODE = 0o700
FILE_MODE = 0o600
CASE_SUFFIX = ".json"
REPLAY_SUFFIX = ".replay.json"
CASE_VERSION = 1
CASE_FIELDS = frozenset({"id", "version", "created", "source", "prompt", "files", "tools", "recorded_calls", "expected", "check"})
CASE_ID = re.compile(r"(?:case|seed)-[a-z0-9-]{1,64}")
SAVED_PREFIX, SEED_PREFIX = "case-", "seed-"
FAILED_TASK_STATES = ("failed", "cancelled")
CHECK_KINDS = ("contains", "absent", "matches")
ARGUMENT_TESTS = ("contains", "matches")
PATH_ARGUMENTS = ("path", "file", "file_path", "filename", "filepath")
READING_WORDS = ("read", "open", "view", "show", "get", "cat")
MAX_ROUNDS = 8
MODELS_PER_REPLAY = 2
MAX_TEXT_CHARS = 20_000
MAX_RESULT_CHARS = 4000
MAX_FILES = 20
MAX_NAMES = 50
MAX_NAME_CHARS = 100
MAX_PATTERN_CHARS = 200
MAX_EXPECTED_CALLS = 30
MAX_MODEL_NAME_CHARS = 200
OFFERS_LISTED = 30
PROMPT_PREVIEW_CHARS = 200
REPLAY_SECONDS = 600
RUNNING, DONE, FAILED = "running", "done", "failed"
NEEDS_MAIN_KEY = "Saved failure cases need the main key, not a device key."
NOT_FOUND = 404, {"error": {"message": "not found"}}
NO_RECORDED_RESULT = "error: no result was recorded for this call in the saved case"
NOT_REPLAYED = "this case has not been replayed yet"
OUT_OF_ROUNDS = f"the model was still calling tools after {MAX_ROUNDS} rounds"
SEEDS_ARE_FIXED = "Seed cases ship with Arty and can't be changed or deleted."
ONE_SOURCE = "send rating_id (a thumbs-down reply) or task_id (a failed or cancelled task), not both"
REPLAY_BUSY = "A replay is already running; models replay one after the other on the one GPU. Try again when it ends."
TWO_LOCAL_MODELS = f"models must be {MODELS_PER_REPLAY} names of models on this server (no remote models)"
REPLAY_SYSTEM = "You are Arty, a helpful assistant. Use the tools offered when they help, then answer the user plainly."
FILES_HEADING = "\n\nFiles at the start:"
REPLAY_KEEP_ALIVE = 0
PATTERN_RUNNER = Path(__file__).with_name("pattern_check.py")
PATTERN_SECONDS = 2
PATTERN_TOO_SLOW = (f"a check pattern ran past its {PATTERN_SECONDS} second limit, so this run fails; "
                    "write a simpler pattern for this case")
QUANTIFIED_GROUP = re.compile(r"\)(?:[*+]|\{\d*,?\d*\})")
REPEATED_GROUP = "a pattern may not repeat a group, such as (a+)+ or (x|y)*: it could run for a very long time"

class PatternTooSlow(Exception):
    pass


replay_running = threading.Lock()
export_lock = threading.Lock()


def cases_dir() -> Path:
    return Path(os.environ.get(CASES_DIR_SETTING) or LIVE_CASES_DIR)


def start_thread(work) -> None:
    threading.Thread(target=leak_guard.on_its_own(work), name="fail-case-replay", daemon=True).start()


def make_room(model: str) -> None:
    models.make_room(model, models.vram_budget(connections.load_config()))


def bring_main_back(main_config: dict) -> None:
    model_choice.schedule_main_reload(main_config)


def ask_engine(model: str, messages: list, tools: list) -> dict:
    config = connections.load_config()
    body = models.for_runner(config, with_thinking({"model": model, "messages": messages, "tools": tools, "stream": False,
                                                    "options": models.agent_options(config, model, False),
                                                    "keep_alive": REPLAY_KEEP_ALIVE}, False))
    with engine_guard.background():
        return connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=body, timeout=REPLAY_SECONDS).get("message") or {}


def private_folder() -> Path:
    folder = cases_dir()
    folder.mkdir(mode=FOLDER_MODE, parents=True, exist_ok=True)
    os.chmod(folder, FOLDER_MODE)
    return folder


def write_private(path: Path, data: dict) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    try:
        os.fchmod(descriptor, FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise ApiError(500, f"the saved file {path.name} could not be read: {error}") from None


def case_path(case_id: str) -> Path:
    return cases_dir() / f"{case_id}{CASE_SUFFIX}"


def replay_path(case_id: str) -> Path:
    return cases_dir() / f"{case_id}{REPLAY_SUFFIX}"


def tool_schema(name: str, argument_names) -> dict:
    if name in NATIVE_TOOLS:
        return NATIVE_TOOLS[name]
    known = {tool["function"]["name"]: tool for tool in connections.hub.tools if isinstance(tool, dict) and "function" in tool}
    if name in known:
        return {key: value for key, value in known[name].items() if key in ("type", "function")}
    properties = {argument: {"type": "string"} for argument in sorted(argument_names)}
    return {"type": "function", "function": {"name": name, "description": f"The {name} tool.",
                                             "parameters": {"type": "object", "properties": properties, "required": []}}}


def offered_tools(calls: list, expected: list, names=()) -> list:
    argument_names: dict[str, set] = {name: set() for name in names}
    for call in [*calls, *expected]:
        found = argument_names.setdefault(call["name"], set())
        if isinstance(call.get("arguments"), dict):
            found.update(call["arguments"])
    return [tool_schema(name, arguments) for name, arguments in argument_names.items()]


def seed_cases() -> dict[str, dict]:
    seeds = json.loads(SEEDS_FILE.read_text(encoding="utf-8"))
    return {seed["id"]: {**seed, "tools": offered_tools(seed["recorded_calls"], seed["expected"]["calls"], seed["tools"])}
            for seed in seeds}


SEED_IDS = tuple(seed["id"] for seed in json.loads(SEEDS_FILE.read_text(encoding="utf-8")))


def loaded(case_id: str) -> dict | None:
    if case_id.startswith(SEED_PREFIX):
        return seed_cases().get(case_id)
    return read_json(case_path(case_id))


def found_case(case_id: str) -> dict:
    case = loaded(case_id)
    if case is None:
        raise ApiError(404, "no such failure case")
    return case


def readable_case(path: Path) -> tuple[dict | None, str]:
    try:
        case = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, f"could not be read: {error}"
    if not isinstance(case, dict) or not CASE_FIELDS <= set(case):
        return None, "is not a whole failure case"
    return case, ""


def saved_cases_and_skipped() -> tuple[list[dict], list[dict]]:
    folder = cases_dir()
    if not folder.is_dir():
        return [], []
    paths = sorted(path for path in folder.glob(f"{SAVED_PREFIX}*{CASE_SUFFIX}") if not path.name.endswith(REPLAY_SUFFIX))
    cases, skipped = [], []
    for path in paths:
        case, problem = readable_case(path)
        if case is None:
            log.warning("skipped the failure case file %s: it %s", path.name, problem)
            skipped.append({"file": path.name, "note": f"skipped: it {problem}"})
        else:
            cases.append(case)
    return cases, skipped


def saved_cases() -> list[dict]:
    return saved_cases_and_skipped()[0]


def summary(case: dict) -> dict:
    return {"id": case["id"], "created": case["created"], "source": case["source"], "seed": case["id"].startswith(SEED_PREFIX),
            "prompt": case["prompt"][:PROMPT_PREVIEW_CHARS], "confirmed": is_confirmed(case),
            "replayed": replay_path(case["id"]).exists()}


def listed() -> dict:
    cases, skipped = saved_cases_and_skipped()
    cases.sort(key=lambda case: case["created"], reverse=True)
    return {"cases": [summary(case) for case in [*cases, *seed_cases().values()]], "skipped": skipped}


def saved_sources() -> dict[tuple, str]:
    return {(case["source"].get("kind"), case["source"].get("id")): case["id"] for case in saved_cases()}


def offers() -> dict:
    taken = saved_sources()
    scrubber = scrubber_for(connections.load_config(), [])
    down = ratings.listed({"rating": [ratings.DOWN], "limit": [str(OFFERS_LISTED)]})["ratings"]
    found = [{"source": "rating", "rating_id": rating["id"], "message": scrubber.text(rating["turn"]["message"]),
              "reply": scrubber.text(rating["turn"]["reply"])}
             for rating in down if ("rating", rating["id"]) not in taken]
    for state in FAILED_TASK_STATES:
        found += [{"source": "task", "task_id": task["id"], "title": scrubber.text(task["title"]), "status": task["status"]}
                  for task in store.list_tasks(state, OFFERS_LISTED) if ("task", task["id"]) not in taken]
    return {"offers": found}


def scrubber_for(config: dict, names: list) -> case_scrub.Scrubber:
    home = (config.get("weather") or {}).get("place")
    return case_scrub.Scrubber(names=[config.get("user_name") or "", *names], homes=[home] if home else [])


def given_id(body: dict, field: str) -> int | None:
    value = body.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ApiError(400, f"{field} must be a whole number")
    return value


def given_names(body: dict) -> list[str]:
    names = body.get("names", [])
    if not isinstance(names, list) or len(names) > MAX_NAMES or not all(
            isinstance(name, str) and 0 < len(name) <= MAX_NAME_CHARS for name in names):
        raise ApiError(400, f"names must be a list of up to {MAX_NAMES} names")
    return names


def given_files(body: dict) -> list[dict]:
    files = body.get("files", [])
    if not isinstance(files, list) or len(files) > MAX_FILES or not all(
            isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("content"), str)
            and len(item["content"]) <= MAX_TEXT_CHARS for item in files):
        raise ApiError(400, f"files must be a list of up to {MAX_FILES} {{\"path\", \"content\"}} entries")
    return [{"path": item["path"], "content": item["content"]} for item in files]


def compiled(pattern: str) -> re.Pattern:
    if len(pattern) > MAX_PATTERN_CHARS:
        raise ApiError(400, f"a pattern can be at most {MAX_PATTERN_CHARS} characters")
    if QUANTIFIED_GROUP.search(pattern):
        raise ApiError(400, REPEATED_GROUP)
    try:
        return re.compile(pattern)
    except re.error as error:
        raise ApiError(400, f"the pattern does not compile: {error}") from None


def given_check(value) -> dict:
    if not isinstance(value, dict) or value.get("kind") not in CHECK_KINDS:
        raise ApiError(400, f"check must be {{\"kind\": {' | '.join(CHECK_KINDS)}, \"text\": \"...\"}}")
    text = value.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
        raise ApiError(400, "check text must be some text")
    if value["kind"] == "matches":
        compiled(text)
    return {"kind": value["kind"], "text": text}


def given_argument(value):
    if isinstance(value, dict) and len(value) == 1 and next(iter(value)) in ARGUMENT_TESTS:
        test, wanted = next(iter(value.items()))
        if not isinstance(wanted, str):
            raise ApiError(400, f"{test} needs text")
        if test == "matches":
            compiled(wanted)
    return value


def given_expected(value) -> list[dict]:
    if not isinstance(value, list) or len(value) > MAX_EXPECTED_CALLS:
        raise ApiError(400, f"expected_calls must be a list of up to {MAX_EXPECTED_CALLS} calls")
    calls = []
    for call in value:
        if not isinstance(call, dict) or not isinstance(call.get("name"), str) or not isinstance(call.get("arguments", {}), dict):
            raise ApiError(400, "each expected call needs a name and an arguments object")
        calls.append({"name": call["name"], "arguments": {key: given_argument(item) for key, item in call.get("arguments", {}).items()}})
    return calls


def capped(text) -> str | None:
    return None if text is None else str(text)[:MAX_RESULT_CHARS]


def recorded_calls(messages: list) -> list[dict]:
    calls, open_calls = [], []
    for message in messages if isinstance(messages, list) else []:
        role = role_of(message)
        if role == "assistant":
            for call_id, name, raw in called_tools(message):
                call = {"name": name, "arguments": readable_arguments(raw), "result": None}
                calls.append(call)
                open_calls.append((call_id, call))
        elif role in RESULT_ROLES:
            answered(open_calls, message)
    return calls


def answered(open_calls: list, message: dict) -> None:
    call_id = message.get("tool_call_id") if isinstance(message.get("tool_call_id"), str) else ""
    name = str(message.get("tool_name") or message.get("name") or "")
    for index, (waiting_id, call) in enumerate(open_calls):
        if (call_id and waiting_id == call_id) or (not call_id and call["name"] == name):
            call["result"] = capped(message_text(message))
            del open_calls[index]
            return


def calls_from_steps(steps) -> list[dict]:
    return [{"name": step.name, "arguments": step.arguments, "result": capped(step.result)} for step in steps]


def reads_a_file(name: str) -> bool:
    return any(word in name.casefold() for word in READING_WORDS)


def touched_files(calls: list) -> list[dict]:
    files: dict[str, str | None] = {}
    for call in calls:
        arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
        for key in PATH_ARGUMENTS:
            path = arguments.get(key)
            if isinstance(path, str) and files.get(path) is None:
                files[path] = call.get("result") if reads_a_file(call["name"]) else None
    return [{"path": path, "content": content} for path, content in files.items()]


def first_line(text: str) -> str:
    return next((line.strip() for line in str(text or "").splitlines() if line.strip()), "")


def canonical(arguments) -> str:
    return json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)


def unique_calls(calls: list) -> list[dict]:
    seen, kept = set(), []
    for call in calls:
        if not isinstance(call.get("arguments"), dict):
            continue
        mark = (call["name"], canonical(call["arguments"]))
        if mark not in seen:
            seen.add(mark)
            kept.append({"name": call["name"], "arguments": call["arguments"]})
    return kept


def kept_steps(row: dict, turn_key: str) -> list | None:
    if not turn_key or ratings.is_private_record(row):
        return None
    record = turn_records.records.get(turn_key)
    if record is None or record.state != turn_records.DONE or ratings.saved_words(record.answer) != ratings.saved_words(row["assistant"]):
        return None
    with record.changed:
        return list(record.steps)


def from_rating(rating_id: int, turn_key: str) -> dict:
    row = ratings.stored(rating_id)
    if row is None:
        raise ApiError(404, "no such rating")
    if row["rating"] != ratings.DOWN:
        raise ApiError(409, "Only a thumbs-down reply can be saved as a failure case.")
    steps = kept_steps(row, turn_key)
    names = [name for name in json.loads(row["tools"] or "[]") if isinstance(name, str)]
    calls = calls_from_steps(steps) if steps else [{"name": name, "arguments": None, "result": None} for name in names]
    source = {"kind": "rating", "id": rating_id, "reason": "thumbs down", "steps_kept": bool(steps),
              **({"note": row["note"]} if row["note"] else {})}
    return {"source": source, "prompt": row["user"], "reply": row["assistant"], "calls": calls}


def opening_request(task: dict) -> str:
    messages = (task.get("history") or {}).get("messages") or []
    first = next((message for message in messages if role_of(message) == "user"), None)
    return message_text(first) if first else task["instructions"]


def from_task(task_id: int) -> dict:
    task = store.get_task(task_id)
    if task is None:
        raise ApiError(404, "no such task")
    if task["status"] not in FAILED_TASK_STATES:
        raise ApiError(409, f"Only a failed or cancelled task can be saved as a failure case (this one is {task['status']}).")
    messages = (task.get("history") or {}).get("messages") or []
    return {"source": {"kind": "task", "id": task_id, "reason": task["status"]}, "prompt": opening_request(task),
            "reply": task.get("result") or "", "calls": recorded_calls(messages)}


def proposed_check(reply: str) -> dict | None:
    line = first_line(reply)
    return {"kind": "absent", "text": line[:MAX_PATTERN_CHARS]} if line else None


def chosen_source(body: dict, turn_key: str) -> dict:
    rating_id, task_id = given_id(body, "rating_id"), given_id(body, "task_id")
    if (rating_id is None) == (task_id is None):
        raise ApiError(400, ONE_SOURCE)
    return from_rating(rating_id, turn_key) if rating_id is not None else from_task(task_id)


def export(config: dict, body: dict, turn_key: str = "") -> tuple[int, dict]:
    if not isinstance(body, dict):
        raise ApiError(400, ONE_SOURCE)
    names, files = given_names(body), given_files(body)
    check = given_check(body["check"]) if "check" in body else None
    expected = given_expected(body["expected_calls"]) if "expected_calls" in body else None
    failure = chosen_source(body, turn_key)
    with export_lock:
        return saved_once(config, failure, names, files, check, expected)


def saved_once(config: dict, failure: dict, names: list, files: list, check: dict | None, expected: list | None) -> tuple[int, dict]:
    source_key = (failure["source"]["kind"], failure["source"]["id"])
    taken = saved_sources()
    if source_key in taken:
        raise ApiError(409, f"That failure is already saved as {taken[source_key]}.")
    scrubber = scrubber_for(config, names)
    calls = failure["calls"]
    started_with = {item["path"]: item["content"] for item in touched_files(calls)} | {item["path"]: item["content"] for item in files}
    proposed = proposed_check(failure["reply"]) if check is None else None
    case = scrubber.value({
        "id": f"{SAVED_PREFIX}{secrets.token_hex(6)}", "version": CASE_VERSION, "created": time.time(),
        "source": failure["source"], "prompt": failure["prompt"][:MAX_TEXT_CHARS],
        "files": [{"path": path, "content": content} for path, content in started_with.items()][:MAX_FILES],
        "recorded_calls": calls,
        "expected": {"calls": expected if expected is not None else unique_calls(calls), "confirmed": expected is not None},
        "check": {**(check or proposed or {"kind": "contains", "text": ""}), "confirmed": check is not None},
    })
    case["tools"] = offered_tools(case["recorded_calls"], case["expected"]["calls"])
    write_private(private_folder() / f"{case['id']}{CASE_SUFFIX}", case)
    return 201, case


def is_confirmed(case: dict) -> bool:
    return bool(case["check"].get("confirmed") and case["check"].get("text") and case["expected"].get("confirmed"))


def changed_check(case_id: str, body) -> tuple[int, dict]:
    if case_id.startswith(SEED_PREFIX):
        raise ApiError(409, SEEDS_ARE_FIXED)
    case = found_case(case_id)
    body = body if isinstance(body, dict) else {}
    scrubber = scrubber_for(connections.load_config(), given_names(body))
    if "check" in body:
        case["check"] = {**scrubber.value(given_check(body["check"])), "confirmed": True}
    if "expected_calls" in body:
        case["expected"] = {"calls": scrubber.value(given_expected(body["expected_calls"])), "confirmed": True}
    if body.get("confirm") is True:
        if not case["check"].get("text"):
            raise ApiError(409, "This case has no proposed check yet; send one as check.")
        case["check"]["confirmed"] = case["expected"]["confirmed"] = True
    case["tools"] = offered_tools(case["recorded_calls"], case["expected"]["calls"])
    write_private(private_folder() / f"{case_id}{CASE_SUFFIX}", case)
    return 200, case


def deleted(case_id: str) -> tuple[int, dict]:
    if case_id.startswith(SEED_PREFIX):
        raise ApiError(409, SEEDS_ARE_FIXED)
    found = case_path(case_id).exists()
    case_path(case_id).unlink(missing_ok=True)
    replay_path(case_id).unlink(missing_ok=True)
    return (200 if found else 404), {"ok": found}


def opening_messages(case: dict) -> list[dict]:
    request = case["prompt"]
    if case["files"]:
        request += FILES_HEADING + "".join(f"\n--- {item['path']} ---\n{item['content'] or ''}" for item in case["files"])
    return [{"role": "system", "content": REPLAY_SYSTEM}, {"role": "user", "content": request}]


class RecordedResults:
    def __init__(self, calls: list):
        self.calls = [call for call in calls if call.get("result") is not None]

    def result(self, name: str, arguments) -> str:
        exact = [call for call in self.calls if call["name"] == name and canonical(call["arguments"]) == canonical(arguments)]
        same_tool = [call for call in self.calls if call["name"] == name]
        chosen = (exact or same_tool or [None])[0]
        return chosen["result"] if chosen else NO_RECORDED_RESULT


def folded(value) -> str:
    return " ".join(str(value).split()).casefold()


def argument_fits(wanted, given) -> bool:
    if isinstance(wanted, dict) and len(wanted) == 1 and next(iter(wanted)) in ARGUMENT_TESTS:
        test, text = next(iter(wanted.items()))
        if given is None:
            return False
        if test == "contains":
            return folded(text) in folded(given)
        return pattern_found(text, str(given))
    if isinstance(wanted, str) and isinstance(given, str):
        return folded(wanted) == folded(given)
    return wanted == given


def call_fits(expected: dict, call: dict) -> bool:
    arguments = call["arguments"] if isinstance(call["arguments"], dict) else {}
    return expected["name"] == call["name"] and all(
        key in arguments and argument_fits(wanted, arguments[key]) for key, wanted in expected["arguments"].items())


def duplicate_calls(calls: list) -> list[dict]:
    counted: dict[tuple, dict] = {}
    for call in calls:
        mark = (call["name"], canonical(call["arguments"]))
        counted.setdefault(mark, {"name": call["name"], "arguments": call["arguments"], "times": 0})["times"] += 1
    return [found for found in counted.values() if found["times"] > 1]


def wrong_arguments(expected: list, calls: list) -> list[dict]:
    wrong = []
    for call in calls:
        same_tool = [wanted for wanted in expected if wanted["name"] == call["name"]]
        if same_tool and not any(call_fits(wanted, call) for wanted in same_tool):
            wrong.append({"name": call["name"], "arguments": call["arguments"],
                          "expected": [wanted["arguments"] for wanted in same_tool]})
    return wrong


def check_passed(check: dict, final: str) -> bool | None:
    text = check.get("text")
    if not text:
        return None
    if check["kind"] == "contains":
        return folded(text) in folded(final)
    if check["kind"] == "absent":
        return folded(text) not in folded(final)
    return pattern_found(text, final)


def pattern_found(pattern: str, text: str) -> bool:
    compiled(pattern)
    asked = json.dumps({"pattern": pattern, "text": text[:MAX_TEXT_CHARS]})
    try:
        done = subprocess.run([sys.executable, "-I", str(PATTERN_RUNNER)], input=asked, capture_output=True, text=True,
                              timeout=PATTERN_SECONDS, check=True, env={})
    except subprocess.TimeoutExpired:
        raise PatternTooSlow(pattern) from None
    except (subprocess.CalledProcessError, OSError) as error:
        raise RuntimeError(f"the pattern check could not run: {error}") from None
    return bool(json.loads(done.stdout)["found"])


def call_findings(expected: list, calls: list) -> dict:
    return {"wrong_arguments": wrong_arguments(expected, calls),
            "missing_calls": [wanted for wanted in expected if not any(call_fits(wanted, call) for call in calls)]}


def judged(case: dict, model: str, calls: list, final: str, error: str) -> dict:
    expected = case["expected"]["calls"]
    findings = {"duplicate_calls": duplicate_calls(calls), "wrong_arguments": [], "missing_calls": []}
    try:
        findings.update(call_findings(expected, calls))
        passed_check = check_passed(case["check"], final)
    except PatternTooSlow:
        passed_check, error = False, PATTERN_TOO_SLOW
    passed = None
    if is_confirmed(case):
        passed = bool(passed_check) and not error and not any(findings.values())
    return {"model": model, "final_text": final, "calls": calls, **findings, "check_passed": passed_check,
            "passed": passed, "error": error}


def model_calls(reply: dict) -> list[dict]:
    return [{"name": name, "arguments": readable_arguments(raw)} for _, name, raw in called_tools(reply)]


def replay_one(case: dict, model: str, ask) -> dict:
    messages, results, calls = opening_messages(case), RecordedResults(case["recorded_calls"]), []
    for _ in range(MAX_ROUNDS):
        try:
            reply = ask(model, messages, case["tools"])
        except Exception as error:  # noqa: BLE001
            return judged(case, model, calls, "", f"the model call failed: {secret_scrub.error_text(error)}")
        asked = model_calls(reply if isinstance(reply, dict) else {})
        text = message_text(reply) if isinstance(reply, dict) else ""
        if not asked:
            return judged(case, model, calls, text, "")
        messages.append({"role": "assistant", "content": text, "tool_calls": reply.get("tool_calls") or []})
        for call in asked:
            calls.append(call)
            messages.append({"role": "tool", "tool_name": call["name"], "content": results.result(call["name"], call["arguments"])})
    return judged(case, model, calls, "", OUT_OF_ROUNDS)


def replay(case: dict, names: list[str], ask) -> dict:
    main_config, results = dict(connections.load_config()), []
    try:
        for name in names:
            make_room(name)
            results.append(replay_one(case, name, ask))
    finally:
        bring_main_back(main_config)
    return {"case": case["id"], "state": DONE, "finished": time.time(), "models": results}


def replay_models(body) -> list[str]:
    names = body.get("models") if isinstance(body, dict) else None
    if not isinstance(names, list) or len(names) != MODELS_PER_REPLAY or not all(
            isinstance(name, str) and 0 < len(name) <= MAX_MODEL_NAME_CHARS and not models.is_remote(name) for name in names):
        raise ApiError(400, TWO_LOCAL_MODELS)
    return names


def replay_report_of(case: dict, names: list[str]) -> dict:
    try:
        return replay(case, names, ask_engine)
    except Exception as error:  # noqa: BLE001
        log.exception("replaying failure case %s broke", case["id"])
        return {"case": case["id"], "state": FAILED, "finished": time.time(), "error": secret_scrub.error_text(error)}


def replayed_and_saved(case: dict, names: list[str]) -> None:
    try:
        write_private(private_folder() / f"{case['id']}{REPLAY_SUFFIX}", replay_report_of(case, names))
    finally:
        replay_running.release()


def started_replay(case_id: str, body) -> tuple[int, dict]:
    case = found_case(case_id)
    names = replay_models(body)
    if not replay_running.acquire(blocking=False):
        raise ApiError(409, REPLAY_BUSY)
    began = threading.Event()

    def work():
        began.set()
        replayed_and_saved(case, names)

    try:
        write_private(private_folder() / f"{case_id}{REPLAY_SUFFIX}",
                      {"case": case_id, "state": RUNNING, "started": time.time(), "models": names})
        start_thread(work)
    except BaseException:
        if not began.is_set():
            replay_running.release()
        raise
    return 202, {"case": case_id, "state": RUNNING, "models": names}


def replay_report(case_id: str) -> tuple[int, dict]:
    found_case(case_id)
    report = read_json(replay_path(case_id))
    if report is None:
        return 404, {"error": {"message": NOT_REPLAYED}}
    return 200, report


def answer(method: str, rest: list[str], body, turn_key: str = "") -> tuple[int, dict]:
    if method == "GET" and not rest:
        return 200, listed()
    if method == "GET" and rest == ["offers"]:
        return 200, offers()
    if method == "POST" and not rest:
        return export(connections.load_config(), body if body is not None else {}, turn_key)
    if not rest or not CASE_ID.fullmatch(rest[0]) or len(rest) > 2:
        return NOT_FOUND
    case_id, action = rest[0], rest[1:]
    if method == "GET" and not action:
        case = loaded(case_id)
        return (200, case) if case is not None else NOT_FOUND
    if method == "DELETE" and not action:
        return deleted(case_id)
    if method == "POST" and action == ["check"]:
        return changed_check(case_id, body)
    if method == "POST" and action == ["replay"]:
        return started_replay(case_id, body)
    if method == "GET" and action == ["replay"]:
        return replay_report(case_id)
    return NOT_FOUND
