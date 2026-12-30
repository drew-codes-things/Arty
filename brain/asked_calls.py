import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

import allow_cards
import archive
import auto_ask
import calendar_feed
import leak_guard
import policy
import store
import turn_sources

log = logging.getLogger("brain")
MOST_CHANGES_IN_A_ROW = 3
MOST_NAMED_CHANGES = 4
PLAIN_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_ -]{0,39}")
OTHER_NUMBER_OF_STEPS, OTHER_TOOL, UNNAMED_DETAIL = "how many steps there are", "the tool", "a detail"
LEFT_OUT, OTHER_MEANING = "a detail was left out", "what it is about now"
NOTE_PARTS = frozenset({"mark", "item_mark", "calls", "changes", "asked_at"})
ASKED_AGAIN = "I'm asking again, because "
CANT_FIND_IT = (ASKED_AGAIN + "I can't find what your yes was about: the start of this chat was cut off or edited, or I asked more "
                "than a day ago.")
IT_CHANGED = ASKED_AGAIN + "this isn't exactly what you said yes to. What changed: {what}."
TIME_HAS_PASSED = ASKED_AGAIN + "the time you said yes to has passed: {when}."
NEEDS_A_NEW_TIME = "I haven't done that, because the time you said yes to has passed: {when}. What time should it be instead?"
NOTHING_DONE = "I haven't done that, and I've stopped asking: "
STILL_CANT_FIND_IT = (NOTHING_DONE + "I asked again and still can't find what your yes was about, because the start of this chat keeps "
                      "changing. Please ask for it again in a new chat.")
KEEPS_CHANGING = (NOTHING_DONE + "the step changed {count} times in a row after you said yes. The last time it was this: {what}. "
                  "Please tell me again exactly what to do.")


@dataclass(frozen=True)
class AskedAgain:
    why: str
    changes: int = 0
    is_the_end: bool = False


def shown_action(question: str | None) -> str | None:
    return auto_ask.action_on(leak_guard.as_shown(auto_ask.in_sight(question))) if question else question


def chat_of(messages: list[dict]) -> str:
    first = next((turn_sources.text_of(message) for message in messages if message.get("role") == "user"), "")
    return archive.current_chat.get() or turn_sources.plain_request(first)


def place_of(question: str, messages: list[dict]) -> str:
    return turn_sources.key_of(json.dumps([chat_of(messages), policy.same_words(shown_action(question))]))


def mark_of(question: str, calls: list[tuple[str, dict]], context: dict) -> str:
    asked = [[auto_ask.call_key(name, arguments), policy.what_a_call_is_about(name, arguments, context)] for name, arguments in calls]
    return turn_sources.key_of(json.dumps([shown_action(question), asked]))


def item_mark_of(question: str, calls: list[tuple[str, dict]], context: dict) -> str:
    numbers = [policy.only_item(name, arguments, context) for name, arguments in calls]
    if not all(numbers):
        return ""
    return mark_of(question, [(name, {**arguments, "target": number}) for (name, arguments), number in zip(calls, numbers)], context)


def prints_of(calls: list[tuple[str, dict]]) -> list:
    return [[turn_sources.key_of(name), [auto_ask.call_key(label, value) for label, value in arguments.items()]] for name, arguments in calls]


def note(question: str, calls: list[tuple[str, dict]], messages: list[dict], context: dict, changes: int = 0,
         asked_at: float | None = None) -> None:
    now = time.time()
    noted = json.dumps({"mark": mark_of(question, calls, context), "item_mark": item_mark_of(question, calls, context),
                        "calls": prints_of(calls), "changes": changes, "asked_at": asked_at or now})
    try:
        store.keep_asked_calls(place_of(question, messages), noted, now, forget_before=now - allow_cards.CHAT_CARD_SECONDS)
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't note which call a question was about, so its yes will be asked for again: %s", error)


def noted_for(approved: str, messages: list[dict]) -> dict | None:
    try:
        noted = json.loads(store.asked_calls_of(place_of(approved, messages)) or "null")
    except (sqlite3.Error, OSError, ValueError) as error:
        log.warning("couldn't read which call a yes was about, so it is asked for again: %s", error)
        return None
    return noted if isinstance(noted, dict) and NOTE_PARTS <= noted.keys() else None


def covers(approved: str | None, question: str, calls: list[tuple[str, dict]], messages: list[dict], context: dict) -> bool:
    if not calls or not policy.covers(shown_action(approved), shown_action(question)):
        return False
    noted = noted_for(approved, messages)
    if noted is None:
        return False
    item_mark = item_mark_of(question, calls, context)
    return noted["mark"] == mark_of(question, calls, context) or bool(item_mark) and noted["item_mark"] == item_mark


def asked_at(approved: str | None, calls: list[tuple[str, dict]], messages: list[dict]) -> float | None:
    noted = noted_for(approved, messages) if approved else None
    return noted["asked_at"] if noted and noted["calls"] == prints_of(calls) else None


def time_that_passed(calls: list[tuple[str, dict]], since: float, zone: tzinfo) -> str:
    asked, now = (datetime.fromtimestamp(moment, zone).replace(tzinfo=None) for moment in (since, time.time()))
    for _, arguments in calls:
        try:
            start, is_all_day, repeats = calendar_feed.parse_when(str(arguments.get("when") or ""), asked)
        except (ValueError, OverflowError):
            continue
        if not repeats and asked < start + timedelta(days=is_all_day) <= now:
            return f"{start:%a %d %b %Y}" if is_all_day else f"{start:%a %d %b %Y, %H:%M}"
    return ""


def time_passed_since_asked(approved: str | None, calls: list[tuple[str, dict]], messages: list[dict], zone: tzinfo) -> str:
    since = asked_at(approved, calls, messages)
    return time_that_passed(calls, since, zone) if since else ""


def shown_label(label: str) -> str:
    return label.replace("_", " ") if PLAIN_LABEL.fullmatch(label) else UNNAMED_DETAIL


def changes_in(before: list, name: str, arguments: dict) -> list[str]:
    tool, details = before
    if tool != turn_sources.key_of(name):
        return [OTHER_TOOL]
    changed = [shown_label(str(label)) for label, value in arguments.items() if auto_ask.call_key(label, value) not in details]
    return [*changed[:MOST_NAMED_CHANGES], *([LEFT_OUT] if len(details) > len(arguments) else [])]


def what_changed(before: list, calls: list[tuple[str, dict]]) -> str:
    if len(before) != len(calls):
        return OTHER_NUMBER_OF_STEPS
    changed = [change for asked, (name, arguments) in zip(before, calls) for change in changes_in(asked, name, arguments)]
    return ", ".join(dict.fromkeys(changed)) or OTHER_MEANING


def asked_again(approved: str, calls: list[tuple[str, dict]], messages: list[dict], last_reply: str) -> AskedAgain:
    noted = noted_for(approved, messages)
    if noted is None:
        was_asked_again = ASKED_AGAIN in policy.same_words(last_reply)
        return AskedAgain(STILL_CANT_FIND_IT, is_the_end=True) if was_asked_again else AskedAgain(CANT_FIND_IT)
    changes, what = noted["changes"] + 1, what_changed(noted["calls"], calls)
    if changes >= MOST_CHANGES_IN_A_ROW:
        return AskedAgain(KEEPS_CHANGING.format(count=changes, what=what), changes, is_the_end=True)
    return AskedAgain(IT_CHANGED.format(what=what), changes)
