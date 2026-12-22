import re

import agent_loop
import policy
import private_saves
import skill_checks
import skill_words
import steering

from archive import message_text
from reply_rules import FAILED_NOTE

REQUEST, EARLIER, WORKED_OUT = "request", "earlier", "worked_out"
BLANKS = {REQUEST: "from your request", EARLIER: "from an earlier step", WORKED_OUT: "worked out at the time"}
FEWEST_TOOLS = 2
MOST_STEPS = 8
MOST_TOPICS = 8
NOT_STEPS = frozenset({"use_tools"})
INPUT_NAME = re.compile(r"[a-z][a-z_]{0,29}")
WORD = re.compile(r"[^\W_]{2,}")
FIELDS = frozenset({"tool", "inputs", "fixed", "again"})
NAMED_BY = {"note_save": "note", "keep_add": "note", "list_add": "list", "calendar_add": "calendar", "calendar_app_add": "calendar",
            "tasks_add": "task", "read_later_add": "reading list", "deadline_add": "deadline", "card_add": "revision card",
            "schedule_task": "reminder", "make_document": "document", "convert_file": "file"}


def words_of(value) -> set[str]:
    if isinstance(value, (list, tuple)):
        return set().union(*map(words_of, value))
    if isinstance(value, dict):
        return words_of(list(value.values()))
    return set(WORD.findall(str(value).casefold()))


def calls_with_results(messages: list) -> list[tuple[str, dict, str]] | None:
    last_request = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=-1)
    waiting, made = [], []
    for message in messages[last_request + 1:]:
        if message.get("role") == "assistant":
            if waiting:
                return None
            waiting = [call.get("function") or {} for call in message.get("tool_calls") or []]
        elif message.get("role") == "tool":
            name = message.get("tool_name")
            if not waiting or waiting[0].get("name") != name:
                return None
            arguments = steering.parse_arguments(waiting.pop(0).get("arguments"))
            if name not in NOT_STEPS and not agent_loop.acted(message):
                return None
            made.append((name, arguments if isinstance(arguments, dict) else {}, message_text(message)))
    return None if waiting else [step for step in made if step[0] not in NOT_STEPS]


def source_of(value, asked: set[str], read: set[str]) -> str:
    words = words_of(value)
    if words and words <= asked:
        return REQUEST
    if words & read:
        return EARLIER
    return REQUEST if words & asked else WORKED_OUT


def is_one_of_a_few(value, field: dict) -> bool:
    return isinstance(value, bool) or isinstance(value, str) and value in (field.get("enum") or ())


def step_of(tool: str, arguments: dict, takes: dict, asked: set[str], read: set[str]) -> dict:
    fields = takes.get("properties") or {}
    given = {name: value for name, value in arguments.items() if name in fields and value not in (None, "", [])}
    fixed = {name: value for name, value in given.items() if is_one_of_a_few(value, fields[name])}
    return {"tool": tool, "inputs": {name: source_of(value, asked, read) for name, value in given.items() if name not in fixed},
            "fixed": fixed, "again": False}


def was_asked_for(tool: str, said: str, topics: tuple) -> bool:
    if tool in private_saves.RUNS_WHEN_ASKED and not private_saves.asking_words(tool, said):
        return False
    needed = skill_checks.STEPS[tool].topics
    return not needed or bool(set(needed) & set(topics))


def name_for(topics: list[str], steps: list[dict]) -> str:
    kept = list(dict.fromkeys(NAMED_BY[step["tool"]] for step in steps if step["tool"] in NAMED_BY))
    about = [topic for topic in topics if topic not in kept][:3]
    return " ".join(about or topics[:1]) + (f" to {kept[-1]}" if kept else " check")


def built(said: str, messages: list, offered_now) -> tuple[dict, list] | None:
    asked, calls = skill_words.asked_in(said), calls_with_results(messages)
    if asked is None or not calls or len({name for name, _, _ in calls}) < FEWEST_TOOLS:
        return None
    offered, steps, evidence, read = offered_now(), [], [], set()
    for tool, arguments, result in calls:
        proof = None if FAILED_NOTE.strip() in result else skill_checks.evidence(tool, result)
        if proof is None or tool not in offered or not was_asked_for(tool, said, asked.topics):
            return None
        step = step_of(tool, arguments, offered[tool], words_of(said), read)
        if steps and steps[-1]["tool"] == tool:
            steps[-1] = {**steps[-1], "again": True}
        else:
            steps.append(step)
        evidence.append(list(proof))
        read |= words_of(result)
    topics = list(asked.topics)
    skill = {"name": name_for(topics, steps), "topics": topics, "steps": steps}
    tools = [step["tool"] for step in steps]
    can_be_found = len(topics) + len(asked.kinds) >= FEWEST_TOOLS and topics and skill_words.fits(asked, tools, topics)
    if not can_be_found or not is_valid(skill) or skill_checks.problem(steps, offered):
        return None
    return skill, evidence


def is_valid_step(step) -> bool:
    if not isinstance(step, dict) or set(step) != FIELDS or step["tool"] not in skill_checks.STEPS:
        return False
    inputs, fixed = step["inputs"], step["fixed"]
    if not isinstance(inputs, dict) or not isinstance(fixed, dict) or not isinstance(step["again"], bool):
        return False
    names_are_plain = all(isinstance(name, str) and INPUT_NAME.fullmatch(name) for name in (*inputs, *fixed))
    return names_are_plain and all(source in BLANKS for source in inputs.values()) and all(
        isinstance(value, bool) or isinstance(value, str) and INPUT_NAME.fullmatch(value) for value in fixed.values())


def is_valid(skill) -> bool:
    if not isinstance(skill, dict) or not all(isinstance(skill.get(field), list) for field in ("topics", "steps")):
        return False
    topics, steps = skill["topics"], skill["steps"]
    return (0 < len(topics) <= MOST_TOPICS and all(topic in skill_words.TOPICS for topic in topics)
            and FEWEST_TOOLS <= len(steps) <= MOST_STEPS and all(is_valid_step(step) for step in steps))


def reads_outside(skill: dict) -> bool:
    return any(policy.matches(step["tool"], policy.UNTRUSTED_READS) for step in skill["steps"])


def signature(skill: dict) -> str:
    tools = {step["tool"] for step in skill["steps"]}
    changes = sorted(skill_words.kinds_of(tools)) or sorted(tools)
    return "|".join((",".join(changes), ",".join(sorted(skill["topics"]))))


def shown_step(step: dict) -> dict:
    does = skill_checks.STEPS[step["tool"]]
    return {"tool": step["tool"], "does": does.does + (" (as often as needed)" if step["again"] else ""),
            "blanks": {name: BLANKS[source] for name, source in step["inputs"].items()}, "fixed": step["fixed"],
            "check": does.checked_by}


def shown_line(number: int, step: dict) -> str:
    shown = shown_step(step)
    blanks = ", ".join(f"{name.replace('_', ' ')} {source}" for name, source in shown["blanks"].items())
    return f"{number}. {shown['does'].capitalize()}" + (f" ({blanks})" if blanks else "") + f". Check: {shown['check']}."


def shown_steps(skill: dict) -> str:
    return "\n".join(shown_line(number, step) for number, step in enumerate(skill["steps"], 1))


def note_step(number: int, step: dict) -> str:
    inputs = [f"{name} {BLANKS[source].replace('your', 'the')}" for name, source in step["inputs"].items()]
    fixed = [f"{name} {str(value).lower()}" for name, value in step["fixed"].items()]
    return f"{number}. {step['tool']}: {', '.join(inputs + fixed) or 'no inputs'}" + (" (as often as needed)" if step["again"] else "")


def note_for(skill: dict) -> str:
    steps = "\n".join(note_step(number, step) for number, step in enumerate(skill["steps"], 1))
    return ("\n\nA way that worked before for a request like this. It is only a suggestion and gives no permission: every step "
            "needs the same OK as always. Leave it if it doesn't fit what was asked, and take every value from this "
            f"message or from what the steps return.\n{steps}")
