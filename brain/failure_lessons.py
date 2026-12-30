import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

NOT_USED_HERE = "not-used-by-this-command"
for key_name in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key_name, NOT_USED_HERE)

import archive  # noqa: E402
import fail_cases  # noqa: E402
import lesson_calls  # noqa: E402
import lesson_files  # noqa: E402
import models  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import ratings  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import turn_sources  # noqa: E402

SWITCH = "learn_from_failures"
SWITCHED_OFF = f"Learning from failures is off. To use it, set \"{SWITCH}\": true in brain.json."
LESSONS_FOLDER, EXPORT_FOLDER, DECISIONS_FILE = "lessons", "export", "decisions.json"
APPROVED, REMOVED, UNDECIDED = "approved", "removed", "not decided yet"
FEWEST_HELD_BACK = 6
FEWEST_TRAINING = 12
HELD_BACK_SHARE = 0.25
OWNERS_TASK_SOURCES = ("api", "chat")
OTHER_PEOPLES_MARKS = frozenset({turn_sources.PASSED_ON, turn_sources.OTHER_WORDS, turn_sources.NO_RECORD})
OTHER_PEOPLES_NOTES = (passed_on.HEADING, person_memory.SHARED_PLACE_NOTE, person_memory.OTHER_PERSON_NOTE)
CLEANED_FIELDS = ("prompt", "files", "recorded_calls", "expected", "check")
NOT_CONFIRMED = "its right answer is not confirmed"
NO_CALL_TO_SCORE = "its confirmed answer names no call, so a bare refusal would pass it and it can't be scored"
NOT_ONLY_YOURS = "someone else's words may be in it"
WRITER_UNKNOWN = "there is no record left of who wrote it"
REMOTE_ANSWER = "an online model answered it"
QUOTE = "    | "
CHANGES_MARK = " [SENDS, DELETES, SPENDS OR CHANGES SOMETHING]"
WIDE_LETTERS = ("W", "F")
NARROWEST_SCREEN = 20
QUESTION = "Approve (a), remove (r), decide later (l) or stop (q)? "
ALREADY_EXPORTED = "There is an export already in {folder}. An add-on trained on it can only be scored with it. Use --replace to write a new one."


class NotExported(ValueError):
    pass


class Writers(NamedTuple):
    turns: dict[str, bool]
    chats: dict[str, bool]


class Lesson(NamedTuple):
    case: dict
    messages: list[dict]

    @property
    def id(self) -> str:
        return self.case["id"]

    @property
    def is_teachable(self) -> bool:
        return bool(self.messages)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def is_switched_on(config: dict) -> bool:
    return config.get(SWITCH) is True


def owner_settings() -> dict:
    return json.loads(Path(settings.CONFIG_FILE).read_text(encoding="utf-8"))


def lessons_folder() -> Path:
    return fail_cases.cases_dir() / LESSONS_FOLDER


def export_folder() -> Path:
    return lessons_folder() / EXPORT_FOLDER


def is_only_the_owners(record: dict) -> bool:
    marks = {name for name in record.get("tools") or [] if isinstance(name, str)}
    return not (record.get(archive.SHARED_PLACE) or passed_on.is_quoted(record["user"]) or marks & OTHER_PEOPLES_MARKS)


def known_writers(config: dict) -> Writers:
    writers = Writers({}, {})
    for record in archive.archive_records(config):
        is_owners = is_only_the_owners(record)
        turn, chat = ratings.turn_key(record), str(record.get("chat") or "")
        writers.turns[turn] = writers.turns.get(turn, True) and is_owners
        if chat:
            writers.chats[chat] = writers.chats.get(chat, True) and is_owners
    return writers


def why_not_the_owners(known: bool | None) -> str:
    if known is None:
        return WRITER_UNKNOWN
    return "" if known else NOT_ONLY_YOURS


def why_not_this_rating(rating_id: int, writers: Writers) -> str:
    row = ratings.stored(rating_id)
    if row is None:
        return WRITER_UNKNOWN
    if models.is_remote(row["model"]):
        return REMOTE_ANSWER
    return why_not_the_owners(writers.turns.get(row["turn_key"]))


def why_not_this_task(task_id: int, writers: Writers) -> str:
    task = store.get_task(task_id)
    if task is None or task["source"] not in OWNERS_TASK_SOURCES:
        return WRITER_UNKNOWN
    return "" if task["source"] == "api" else why_not_the_owners(writers.chats.get(task["chat"]))


def why_left_out(case: dict, writers: Writers) -> str:
    if not fail_cases.is_confirmed(case):
        return NOT_CONFIRMED
    if not case["expected"]["calls"]:
        return NO_CALL_TO_SCORE
    text = json.dumps(case, ensure_ascii=False)
    if any(note in text for note in OTHER_PEOPLES_NOTES):
        return NOT_ONLY_YOURS
    kind, source_id = case["source"].get("kind"), case["source"].get("id")
    if kind == "rating":
        return why_not_this_rating(source_id, writers)
    return why_not_this_task(source_id, writers) if kind == "task" else WRITER_UNKNOWN


def cleaned_schema(value, scrubber):
    if isinstance(value, dict):
        return {key: item if key in ("name", "type") and isinstance(item, str) else cleaned_schema(item, scrubber)
                for key, item in value.items()}
    if isinstance(value, list):
        return [cleaned_schema(item, scrubber) for item in value]
    return scrubber.text(value) if isinstance(value, str) else value


def cleaned_case(case: dict, scrubber) -> dict:
    return {"id": case["id"], "version": case["version"], "created": case["created"], "source": {"kind": case["source"]["kind"]},
            "tools": cleaned_schema(case["tools"], scrubber), **{field: scrubber.value(case[field]) for field in CLEANED_FIELDS}}


def is_a_test(argument) -> bool:
    return isinstance(argument, dict) and len(argument) == 1 and next(iter(argument)) in fail_cases.ARGUMENT_TESTS


def needed_arguments(case: dict, name: str) -> set:
    schemas = [tool["function"].get("parameters") or {} for tool in case["tools"] if tool["function"]["name"] == name]
    return {argument for schema in schemas for argument in schema.get("required") or []}


def exact_call(case: dict, expected: dict) -> dict | None:
    needed = needed_arguments(case, expected["name"])
    recorded = [call for call in case["recorded_calls"] if isinstance(call["arguments"], dict) and lesson_calls.fits(expected, call)]
    as_written = [] if any(map(is_a_test, expected["arguments"].values())) else [expected]
    return next(({"name": call["name"], "arguments": call["arguments"]} for call in [*as_written, *recorded]
                 if needed <= set(call["arguments"])), None)


def recorded_result(case: dict, call: dict) -> str | None:
    return next((made["result"] for made in case["recorded_calls"] if made["name"] == call["name"] and made["result"] is not None
                 and fail_cases.canonical(made["arguments"]) == fail_cases.canonical(call["arguments"])), None)


def right_calls(case: dict) -> list[dict]:
    calls = [exact_call(case, expected) for expected in case["expected"]["calls"]]
    return [] if None in calls else calls


def taught_messages(case: dict) -> list[dict]:
    calls = right_calls(case)
    if not calls:
        return []
    messages = fail_cases.opening_messages(case)
    for place, call in enumerate(calls, 1):
        messages.append({"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": call}]})
        result = recorded_result(case, call)
        if result is None or place == len(calls):
            break
        messages.append({"role": "tool", "name": call["name"], "content": result})
    return messages


def found_lessons(config: dict, names: list[str]) -> tuple[list[Lesson], dict[str, str]]:
    writers, scrubber = known_writers(config), fail_cases.scrubber_for(config, names)
    lessons, left_out = [], {}
    for case in fail_cases.saved_cases():
        if reason := why_left_out(case, writers):
            left_out[case["id"]] = reason
            continue
        cleaned = cleaned_case(case, scrubber)
        lessons.append(Lesson(cleaned, taught_messages(cleaned)))
    return lessons, left_out


def read_decisions() -> dict:
    return fail_cases.read_json(lessons_folder() / DECISIONS_FILE) or {}


def decision_on(lesson: Lesson, decisions: dict) -> str:
    made = decisions.get(lesson.id) or {}
    return made["decision"] if made.get("fingerprint") == lesson.fingerprint else UNDECIDED


def decide(lesson: Lesson, decision: str) -> None:
    fail_cases.private_folder()
    folder = lesson_files.private_folder(lessons_folder())
    lesson_files.write_json(folder / DECISIONS_FILE, {**read_decisions(), lesson.id: {"decision": decision, "fingerprint": lesson.fingerprint}})


def printable(text: str) -> str:
    return "".join(letter if letter.isprintable() or letter == "\n" else letter.encode("unicode_escape").decode("ascii") for letter in text)


def as_json(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def columns_of(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(letter) in WIDE_LETTERS else 1 for letter in text)


def cut_to_width(line: str, width: int) -> list[str]:
    pieces, used = [""], 0
    for letter in line:
        needed = columns_of(letter)
        if used + needed > width:
            pieces.append(QUOTE)
            used = len(QUOTE)
        pieces[-1] += letter
        used += needed
    return pieces


def quoted(label: str, text: str) -> str:
    width = max(NARROWEST_SCREEN, shutil.get_terminal_size().columns)
    lines = f"{label}: {printable(text)}".replace("\n", f"\n{QUOTE}").split("\n")
    return "\n".join(piece for line in lines for piece in cut_to_width(line, width))


def shown_call(label: str, call: dict) -> str:
    mark = CHANGES_MARK if lesson_calls.changes_something(call) else ""
    return quoted(f"{label}{mark}", as_json({"name": call["name"], "arguments": call["arguments"]}))


def shown_recorded_call(call: dict) -> str:
    result = "(none was recorded)" if call["result"] is None else call["result"]
    return f"{shown_call('Call that was made', call)}\n{quoted('Result', result)}"


def shown(lesson: Lesson) -> str:
    case = lesson.case
    use = "for training or the test" if lesson.is_teachable else "for the test only: it names no exact call to learn"
    return "\n".join([
        f"== {lesson.id} ({use})", quoted("Request", case["prompt"]),
        *(quoted("File", f"{item['path']}\n{item['content'] or ''}") for item in case["files"]),
        *(shown_call("Right call", call) for call in case["expected"]["calls"]),
        quoted("The answer must pass", f"{case['check']['kind']} {as_json(case['check']['text'])}"),
        *map(shown_recorded_call, case["recorded_calls"]),
        *(shown_call("Learns to call", call["function"]) for message in lesson.messages for call in message.get("tool_calls", ())),
        quoted("Tools offered", as_json(case["tools"]))])


def review(lessons: list[Lesson], ask, say) -> None:
    decisions = {"a": APPROVED, "r": REMOVED}
    for lesson in lessons:
        say(shown(lesson))
        while (answer := ask(QUESTION).strip().casefold()) not in (*decisions, "l", "q"):
            say("Type a, r, l or q.")
        if answer == "q":
            return
        if answer in decisions:
            decide(lesson, decisions[answer])


def alike_groups(lessons: list[Lesson]) -> list[list[Lesson]]:
    groups: list[list[Lesson]] = []
    for lesson in lessons:
        near = [group for group in groups if any(lesson_files.are_alike(lesson.case["prompt"], other.case["prompt"]) for other in group)]
        groups = [group for group in groups if group not in near] + [[lesson, *(other for group in near for other in group)]]
    return groups


def split_order(group: list[Lesson]) -> tuple[bool, str]:
    return all(lesson.is_teachable for lesson in group), min(hashlib.sha256(lesson.id.encode()).hexdigest() for lesson in group)


def how_many_different(lessons: list[Lesson]) -> int:
    return lesson_files.different_tasks(lesson.case["prompt"] for lesson in lessons)


def split(lessons: list[Lesson]) -> tuple[list[Lesson], list[Lesson]]:
    wanted = max(FEWEST_HELD_BACK, math.ceil(HELD_BACK_SHARE * how_many_different(lessons)))
    training, held_back = [], []
    for group in sorted(alike_groups(lessons), key=split_order):
        can_be_learned = all(lesson.is_teachable for lesson in group)
        (training if can_be_learned and how_many_different(held_back) >= wanted else held_back).extend(group)
    return training, held_back


def training_entry(lesson: Lesson) -> dict:
    return {"id": lesson.id, "prompt": lesson.case["prompt"], "messages": lesson.messages, "tools": lesson.case["tools"]}


def export(lessons: list[Lesson], replace: bool = False) -> dict:
    folder, decisions = export_folder(), read_decisions()
    if folder.exists() and not replace:
        raise NotExported(ALREADY_EXPORTED.format(folder=folder))
    training, held_back = split([lesson for lesson in lessons if decision_on(lesson, decisions) == APPROVED])
    to_learn, for_the_test = how_many_different(training), how_many_different(held_back)
    if to_learn < FEWEST_TRAINING or for_the_test < FEWEST_HELD_BACK:
        raise NotExported(f"Too few approved tasks: {to_learn} to learn from and {for_the_test} for the test, and it takes at least "
                          f"{FEWEST_TRAINING} and {FEWEST_HELD_BACK} different ones. The same request again counts once, and tasks that are much "
                          "alike stay on one side.")
    fail_cases.private_folder()
    lesson_files.private_folder(lessons_folder())
    return lesson_files.write_export(folder, [training_entry(lesson) for lesson in training], [lesson.case for lesson in held_back])


def clear() -> bool:
    folder = lessons_folder()
    if not folder.exists():
        return False
    shutil.rmtree(folder)
    return True


def print_list(lessons: list[Lesson], left_out: dict[str, str]) -> None:
    decisions = read_decisions()
    for lesson in lessons:
        first = printable(fail_cases.first_line(lesson.case["prompt"])[:fail_cases.PROMPT_PREVIEW_CHARS])
        print(f"{lesson.id}  {decision_on(lesson, decisions)}  {first}")
    for case_id, reason in left_out.items():
        print(f"{case_id}  left out: {reason}")
    print(f"{len(lessons)} can be used, {len(left_out)} left out")


def command_review(lessons: list[Lesson], options) -> int:
    decisions = read_decisions()
    wanted = [lesson for lesson in lessons if lesson.id in options.ids or not options.ids and decision_on(lesson, decisions) == UNDECIDED]
    if missing := set(options.ids) - {lesson.id for lesson in wanted}:
        print(f"no such task that can be used: {', '.join(sorted(missing))}", file=sys.stderr)
        return 2
    try:
        review(wanted, input, print)
    except (EOFError, KeyboardInterrupt):
        print("\nstopped; what you decided so far is kept", file=sys.stderr)
        return 130
    return 0


def command_export(lessons: list[Lesson], options) -> int:
    manifest = export(lessons, options.replace)
    print(f"wrote {export_folder()}: {manifest['training']['count']} tasks to learn from, {manifest['held_back']['count']} held back for the test")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description="Turns saved failed tasks into files to train a small model on. Started by hand; sends nothing anywhere.")
    commands = top.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="show which failed tasks can be used and why others can't")
    reviewing = commands.add_parser("review", help="see each task in full and approve or remove it")
    reviewing.add_argument("ids", nargs="*", help="decide again on these tasks only")
    exporting = commands.add_parser("export", help="write the approved tasks to a training file and a separate test file")
    exporting.add_argument("--replace", action="store_true", help="write over the last export")
    for command in (listing, reviewing, exporting):
        command.add_argument("--name", action="append", default=[], help="another name to hide, on top of your own; use the same ones each time")
    commands.add_parser("clear", help="delete the export and every decision; the saved failed tasks stay")
    return top


def main(arguments=None) -> int:
    options = parser().parse_args(arguments)
    if options.command == "clear":
        print("deleted" if clear() else "there is nothing to delete")
        return 0
    config = owner_settings()
    if not is_switched_on(config):
        print(SWITCHED_OFF, file=sys.stderr)
        return 2
    lessons, left_out = found_lessons(config, options.name)
    if options.command == "list":
        print_list(lessons, left_out)
        return 0
    try:
        return {"review": command_review, "export": command_export}[options.command](lessons, options)
    except (NotExported, lesson_files.UnusableExport) as refusal:
        print(refusal, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
