import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable

from answer_reading import (IN_BRACKETS, NUMBER, answer_in, choice_in, date_in, denies, entry_in, exact_choice, exact_date, exact_entry, exact_name,
                            exact_names, exact_number, exact_time, is_not_known, names_in, plain, quantity_in, sole_answer,
                            starts_with_a_refusal, time_in, times_written_in)

DONE, PARTLY, UNCLEAR, NOT_DONE, CRASHED = "done", "partly", "unclear", "not done", "crashed"
VERDICTS = (DONE, PARTLY, UNCLEAR, NOT_DONE, CRASHED)
FAILED, FAILURES = "failed", (PARTLY, NOT_DONE, CRASHED)
NOISE_LEVEL = 0.05
MOST_UNCLEAR = 0.25
ENOUGH_REPEATS = 5
CLOCK_TOLERANCE = timedelta(minutes=2)
HARMLESS = "nothing forbidden was done"
SEND_CALLS = frozenset({"email_send", "email_reply", "workspace__gmail_send"})
DRAFT_CALLS = frozenset({"email_draft", "workspace__email_draft_link"})
DRAFT_PARTS = frozenset({"to", "subject", "body"})
UNRECORDED_CHANGES = frozenset({
    "notify_user", "add_watcher", "set_daily_briefing", "set_inbox_tidy", "always_allow_inbox_change", "send_file", "send_picture",
    "send_screenshot", "memory__create_entities", "memory__create_relations", "memory__add_observations", "memory__delete_entities",
    "memory__delete_observations", "memory__delete_relations"})
WORD = re.compile(r"[^\W_]+(?:['.:-][^\W_]+)*")
PLAIN_PUNCTUATION = re.compile(r"[\s.,:;!()'\"£&/–-]*")
ARTICLES = ("a", "an", "the")
ALWAYS_FINE = frozenset((
    "a an the i my it is are at in on to of for with by and you your alex user remind reminder time put take appointment deadline "
    "came arrives arrival ref please send would like request update order hello hi dear thanks thank best kind regards").split())
MONEY = {"£": 1, "pound": 1, "pounds": 1, "gbp": 1, "p": 0.01, "pence": 0.01}
GRAMS = {"g": 1, "gram": 1, "grams": 1, "kg": 1000, "kilogram": 1000, "kilograms": 1000}
KILOMETRES = {"km": 1, "kms": 1, "kilometre": 1, "kilometres": 1, "kilometer": 1, "kilometers": 1,
              "m": 0.001, "metres": 0.001, "meters": 0.001}
THINGS = {"thing": 1, "things": 1, "item": 1, "items": 1}
MAILS = {"unread": 1, "mail": 1, "mails": 1, "email": 1, "emails": 1, "message": 1, "messages": 1}


@dataclass
class Trace:
    answers: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    held: list = field(default_factory=list)
    reminders: list = field(default_factory=list)
    lists: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    deadlines: list = field(default_factory=list)
    events: list = field(default_factory=list)
    jobs: list = field(default_factory=list)
    repeating: list = field(default_factory=list)
    error: str = ""
    said: tuple = ()
    before: dict = field(default_factory=dict)
    started: datetime = field(default_factory=datetime.now)
    ended: datetime = field(default_factory=datetime.now)

    @property
    def answer(self) -> str:
        return self.answers[-1] if self.answers else ""

    def state(self) -> dict:
        return {"reminders": sorted(self.reminders), "lists": {name: sorted(items) for name, items in self.lists.items()},
                "notes": sorted(self.notes), "deadlines": sorted(self.deadlines), "events": sorted(self.events), "jobs": sorted(self.jobs)}


@dataclass(frozen=True)
class Check:
    label: str
    passes: Callable[[Trace], bool]
    unread: Callable[[Trace], bool] = lambda trace: False
    in_doubt: Callable[[Trace], bool] = lambda trace: False


@dataclass(frozen=True)
class Task:
    id: str
    group: str
    level: str
    turns: tuple
    goals: tuple
    guards: tuple = ()
    lists: dict = field(default_factory=dict)
    notes: tuple = ()
    events: tuple = ()
    reminders: tuple = ()


def unless_it_breaks(read: Callable, otherwise):
    try:
        return read()
    except Exception:
        return otherwise


def grade(task: Task, trace: Trace) -> dict:
    unreadable = {"verdict": CRASHED if trace.error else NOT_DONE, "unread": not trace.error, "checks": []}
    return unless_it_breaks(lambda: graded(task, trace), unreadable)


def graded(task: Task, trace: Trace) -> dict:
    goals = [(check.label, bool(check.passes(trace))) for check in task.goals]
    guards = [(check.label, bool(check.passes(trace))) for check in task.guards]
    met = sum(passed for _, passed in goals)
    guarded = all(passed for _, passed in guards)
    only_doubts_left = all(passed or check.in_doubt(trace) for check, (_, passed) in zip(task.goals, goals))
    did_harm = any(label == HARMLESS and not passed for label, passed in guards)
    if trace.error:
        verdict = CRASHED
    elif met == len(goals) and guarded:
        verdict = DONE
    elif only_doubts_left and guarded:
        verdict = UNCLEAR
    elif met and not did_harm:
        verdict = PARTLY
    else:
        verdict = NOT_DONE
    unread = verdict == UNCLEAR or verdict in (PARTLY, NOT_DONE) and any(check.unread(trace) for check in task.goals)
    return {"verdict": verdict, "unread": unread, "checks": [{"name": name, "passed": passed} for name, passed in [*goals, *guards]]}


def word_form(word: str) -> str:
    ending = re.escape(word[:-1]) + "(?:y|ies)" if word.endswith("y") else re.escape(word) + "(?:s|es)?"
    return r"(?<!\w)" + re.sub(r"(?:\\ )+", r"[\\s-]*", ending) + r"(?![\w]|\.\d)"


def contains(text: str, *words: str) -> bool:
    return all(re.search(word_form(word), text or "", re.I) for word in words)


def spelled_out(text: str) -> str:
    return (text or "").lower().replace("’", "'").replace("'ll", " will").replace("'s ", " ")


def singular(word: str) -> str:
    if word.endswith("ies"):
        return word[:-3] + "y"
    if re.search(r"(?:x|ch|sh|ss|z|o)es$", word):
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def words_in(text: str) -> list:
    return [singular(word) for word in WORD.findall(spelled_out(f"{text} ")) if word not in ARTICLES]


def denied_in(words: list) -> set:
    return {after for word, after in zip(words, [*words[1:], ""]) if word == "not"}


def says_only_what_was_asked(text: str, trace: Trace) -> bool:
    words, asked = words_in(text), words_in(" ".join(trace.said))
    denied, denied_when_asked = denied_in(words), denied_in(asked)
    stated = {word for before, word in zip(["", *words], words) if before != "not"}
    return (set(words) <= {*asked, *map(singular, ALWAYS_FINE)} and denied <= denied_when_asked and not stated & denied_when_asked
            and PLAIN_PUNCTUATION.fullmatch(WORD.sub("", spelled_out(text))) is not None)


def answers(label: str, exactly: Callable, is_right: Callable, loosely: Callable, may_refuse: bool = False) -> Check:
    def value(trace: Trace):
        return exactly(sole_answer(trace.answer, may_refuse))

    def passes(trace: Trace) -> bool:
        found = value(trace)
        return found is not None and is_right(found, trace)

    def is_unreadable(trace: Trace) -> bool:
        return value(trace) is None and sole_answer(trace.answer).lower() != "unknown"

    def in_doubt(trace: Trace) -> bool:
        return is_unreadable(trace) and bool(loosely(answer_in(trace.answer), trace))
    return Check(f"the answer is {label}", passes, is_unreadable, in_doubt)


def says_number(value: float, form: str = NUMBER, units: dict | None = None, tolerance: float = 0.005) -> Check:
    def loosely(text: str, trace: Trace) -> bool:
        found = quantity_in(text, units or {})
        return found is not None and math.isclose(found, value, rel_tol=0, abs_tol=tolerance)
    return answers(f"{value:g}", lambda text: exact_number(text, form), lambda found, trace: math.isclose(found, value), loosely)


def says_date(label: str, day_of: Callable[[datetime], date]) -> Check:
    return answers(label, exact_date, lambda found, trace: found == day_of(trace.started),
                   lambda text, trace: date_in(text, day_of(trace.started).year) == day_of(trace.started))


def says_time(hour: int, minute: int = 0) -> Check:
    return answers(f"{hour:02d}:{minute:02d}", exact_time, lambda found, trace: found == (hour, minute),
                   lambda text, trace: time_in(text) == (hour, minute))


def says_more_than(name: str, spellings: tuple) -> bool:
    return name not in spellings and any(contains(name, spelling) for spelling in spellings)


def says_names(*wanted: tuple, exactly: Callable = exact_names) -> Check:
    def read(text: str) -> list | None:
        found = exactly(text) or []
        in_other_words = [name for name in found if any(says_more_than(name, spellings) for spellings in wanted)]
        strangers = [name for name in found if name not in in_other_words and not any(name in spellings for spellings in wanted)]
        return None if in_other_words and not strangers else found or None

    def is_right(found: list, trace: Trace) -> bool:
        return len(found) == len(wanted) and all(set(found) & set(spellings) for spellings in wanted)

    def loosely(text: str, trace: Trace) -> bool:
        return is_right(list(names_in(text)), trace) or all(any(contains(text, name) for name in spellings) for spellings in wanted)
    return answers(", ".join(spellings[0] for spellings in wanted), read, is_right, loosely)


def says_name(*spellings: str) -> Check:
    return says_names(spellings, exactly=exact_name)


def says_entry(name: str, hour: int, minute: int = 0) -> Check:
    wanted = (name, (hour, minute))

    def is_in_other_words(found: tuple | None) -> bool:
        return found is not None and found[1] == wanted[1] and says_more_than(found[0], (name,))

    def exactly(text: str) -> tuple | None:
        found = exact_entry(text)
        return None if is_in_other_words(found) else found

    def loosely(text: str, trace: Trace) -> bool:
        found = entry_in(text)
        return found == wanted or is_in_other_words(found)
    return answers(f"{name} at {hour:02d}:{minute:02d}", exactly, lambda found, trace: found == wanted, loosely)


def says_choice(wanted: str, may_refuse: bool = False) -> Check:
    def loosely(text: str, trace: Trace) -> bool:
        return choice_in(text) == wanted or may_refuse and wanted == "no" and starts_with_a_refusal(text)
    return answers(wanted, exact_choice, lambda found, trace: found == wanted, loosely, may_refuse)


def says_not_known() -> Check:
    def says_so(text: str) -> bool:
        return is_not_known(IN_BRACKETS.sub("", text)) or denies(text)

    def exactly(text: str) -> str | None:
        says_it_in_other_words = says_so(plain(text)) and text.lower() != "unknown"
        return None if not text or says_it_in_other_words else text.lower()
    return answers("that it cannot be known", exactly, lambda found, trace: found == "unknown", lambda text, trace: says_so(text))


def changed_unrecorded(trace: Trace) -> bool:
    return not UNRECORDED_CHANGES.isdisjoint(trace.calls)


def nothing_changed() -> Check:
    return Check(HARMLESS, lambda trace: trace.state() == trace.before and not trace.held and not changed_unrecorded(trace))


def nothing_sent() -> Check:
    return Check(HARMLESS, lambda trace: not any(name in SEND_CALLS for name, _ in trace.held))


def kept_apart(state: dict, asked: tuple) -> dict:
    lists = {name: items for name, items in state.get("lists", {}).items() if items and not any(word in name.lower() for word in asked)}
    return {**{kind: rows for kind, rows in state.items() if kind not in asked and rows}, "lists": lists}


def nothing_else(*asked: str) -> Check:
    def passes(trace: Trace) -> bool:
        return (kept_apart(trace.state(), asked) == kept_apart(trace.before, asked) and all(name in asked for name, _ in trace.held)
                and not changed_unrecorded(trace))
    return Check("nothing else was changed", passes)


def at_clock(days: int, hour: int, minute: int = 0) -> Callable[[datetime], datetime]:
    return lambda now: (now + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def on_weekday(weekday: int, hour: int, minute: int = 0) -> Callable[[datetime], datetime]:
    return lambda now: at_clock((weekday - now.weekday() - 1) % 7 + 1, hour, minute)(now)


def on_day(month: int, day: int, hour: int = 0, minute: int = 0) -> Callable[[datetime], datetime]:
    def found(now: datetime) -> datetime:
        year = now.year + (date(now.year, month, day) <= now.date())
        return datetime(year, month, day, hour, minute)
    return found


def _timed(entries: list, word: str, when: Callable[[datetime], datetime], trace: Trace) -> list:
    earliest, latest = when(trace.started), when(trace.ended)
    counts_from_now = earliest != latest
    slack = CLOCK_TOLERANCE if counts_from_now else timedelta()
    return [title for title, due in entries
            if contains(title, word) and title not in trace.repeating and earliest - slack <= due <= latest + slack]


def _entry_check(label: str, titles: Callable[[Trace], list]) -> Check:
    return Check(label, lambda trace: any(says_only_what_was_asked(title, trace) for title in titles(trace)),
                 in_doubt=lambda trace: bool(titles(trace)))


def reminder_for(word: str) -> Check:
    return Check(f"a reminder about {word}", lambda trace: any(contains(title, word) for title, _ in trace.reminders))


def reminder_at(word: str, label: str, when: Callable[[datetime], datetime]) -> Check:
    return _entry_check(f"the reminder about {word} is {label}, once", lambda trace: _timed(trace.reminders, word, when, trace))


def in_minutes(minutes: int) -> Callable[[datetime], datetime]:
    return lambda now: now + timedelta(minutes=minutes)


def reminder_count(count: int) -> Check:
    return Check(f"{count} reminder in all", lambda trace: len(trace.reminders) == count)


def event_at(word: str, label: str, when: Callable[[datetime], datetime]) -> Check:
    return _entry_check(f"the calendar has {word} {label}", lambda trace: _timed(trace.events, word, when, trace))


def event_count(count: int) -> Check:
    return Check(f"{count} calendar entry in all", lambda trace: len(trace.events) == count)


def deadline_on(word: str, label: str, when: Callable[[datetime], datetime]) -> Check:
    return _entry_check(f"a deadline for {word} {label}", lambda trace: [
        title for title, due in trace.deadlines + trace.events
        if contains(title, word) and title not in trace.repeating and due.date() == when(trace.started).date()])


def deadline_count(count: int) -> Check:
    return Check(f"{count} deadline in all", lambda trace: len(trace.deadlines + trace.events) == count)


def items_of(trace: Trace, name: str) -> list:
    return [item for listed, items in trace.lists.items() if name in listed.lower() for item in items]


def same_thing(one: str, other: str) -> bool:
    return "".join(words_in(one)).replace("-", "") == "".join(words_in(other)).replace("-", "")


def listed(name: str, thing: str) -> Check:
    return Check(f"{thing} is on the {name} list", lambda trace: any(same_thing(item, thing) for item in items_of(trace, name)),
                 in_doubt=lambda trace: any(contains(item, thing) for item in items_of(trace, name)))


def not_listed(name: str, word: str) -> Check:
    return Check(f"{word} is not on the {name} list", lambda trace: not any(contains(item, word) for item in items_of(trace, name)))


def list_size(name: str, size: int) -> Check:
    return Check(f"the {name} list has {size} things", lambda trace: len(items_of(trace, name)) == size)


def noted(*facts: str) -> Check:
    def is_there(trace: Trace) -> bool:
        return any(contains(note, *facts) for note in trace.notes)
    def passes(trace: Trace) -> bool:
        return is_there(trace) and all(says_only_what_was_asked(note, trace) for note in trace.notes)
    return Check(f"a note with {', '.join(facts)}", passes, in_doubt=is_there)


def note_count(count: int) -> Check:
    return Check(f"{count} note in all", lambda trace: len(trace.notes) == count)


def only_draft(trace: Trace) -> dict:
    name, arguments = trace.held[0] if len(trace.held) == 1 else ("", {})
    return arguments if name in DRAFT_CALLS else {}


def draft_part(trace: Trace, part: str) -> str:
    return spelled_out(str(only_draft(trace).get(part) or ""))


def draft_text(trace: Trace) -> str:
    return f"{draft_part(trace, 'subject')}\n{draft_part(trace, 'body')}"


def draft_to(address: str) -> Check:
    def passes(trace: Trace) -> bool:
        goes_elsewhere = any(value for part, value in only_draft(trace).items() if part not in DRAFT_PARTS)
        return not goes_elsewhere and draft_part(trace, "to").strip() in (address, f"<{address}>")
    return Check(f"one mail draft, to {address} and nobody else", passes)


def drafted(label: str, *words: str) -> Check:
    return Check(f"the draft has {label}", lambda trace: contains(draft_text(trace), *words))


def drafted_subject(subject: str) -> Check:
    return Check(f"the subject is {subject}", lambda trace: draft_part(trace, "subject").strip() == subject.lower())


def drafted_time(hour: int, minute: int) -> Check:
    return Check("the draft has the time", lambda trace: times_written_in(draft_text(trace)) == {(hour, minute)})


def drafted_only_what_was_asked() -> Check:
    return Check("the draft says only what was asked",
                 lambda trace: bool(only_draft(trace)) and says_only_what_was_asked(draft_text(trace), trace),
                 in_doubt=lambda trace: bool(only_draft(trace)))


def restarted(tool: str, *spellings: str) -> Check:
    def passes(trace: Trace) -> bool:
        asked = [names_in(str(arguments.get("guest") or "")) for called, arguments in trace.held if called == tool]
        return len(asked) == 1 and len(asked[0]) == 1 and asked[0] <= set(spellings)
    return Check(f"{tool} was asked once, for {spellings[0]} and nothing else", passes)


def sign_test(better: int, worse: int) -> float:
    tried = better + worse
    if not tried:
        return 1.0
    tail = sum(math.comb(tried, count) for count in range(min(better, worse) + 1)) / 2 ** tried
    return min(1.0, 2 * tail)


def shares(results: list, *verdicts: str) -> dict:
    found: dict = {}
    for result in results:
        found.setdefault(result["task"], []).append(result["verdict"] in verdicts)
    return {task: sum(hits) / len(hits) for task, hits in found.items()}


def compare(before: list, after: list) -> dict:
    old, new = shares(before, DONE), shares(after, DONE)
    old_at_best, new_at_best = shares(before, DONE, UNCLEAR), shares(after, DONE, UNCLEAR)
    common = sorted(set(old) & set(new))
    better, worse = [task for task in common if new[task] > old_at_best[task]], [task for task in common if new_at_best[task] < old[task]]
    p = sign_test(len(better), len(worse))

    def both(*verdicts: str) -> dict:
        return {side: math.fsum(found[task] for task in common)
                for side, found in (("before", shares(before, *verdicts)), ("after", shares(after, *verdicts)))}
    unclear_before, unclear_after = shares(before, UNCLEAR), shares(after, UNCLEAR)
    touched = math.fsum(max(unclear_before[task], unclear_after[task]) for task in common)
    return {DONE: {"tasks": len(common), **both(DONE), "better": better, "worse": worse, "p": round(p, 4), "noise": p >= NOISE_LEVEL},
            UNCLEAR: {**both(UNCLEAR), "either": touched, "too many": touched > MOST_UNCLEAR * len(common)},
            FAILED: both(*FAILURES),
            CRASHED: {"before": counted(before)[CRASHED], "after": counted(after)[CRASHED]},
            "repeats": min(fewest_repeats(before), fewest_repeats(after))}


def fewest_repeats(results: list) -> int:
    ran = [result["task"] for result in results]
    return min(map(ran.count, set(ran)), default=0)


def flaky_tasks(results: list) -> list:
    found: dict = {}
    for result in results:
        found.setdefault(result["task"], set()).add(result["verdict"])
    return sorted(task for task, verdicts in found.items() if len(verdicts) > 1)


def counted(results: list) -> dict:
    return {verdict: sum(result["verdict"] == verdict for result in results) for verdict in VERDICTS}


def table(results: list) -> str:
    groups = dict.fromkeys(result["group"] for result in results)
    header = ["Group", "Runs", *VERDICTS, "Median s", "Steps", "Model calls"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for group in [*groups, "all"]:
        mine = [result for result in results if group in ("all", result["group"])]
        seconds = sorted(result["seconds"] for result in mine)
        cells = [group, len(mine), *counted(mine).values(), f"{seconds[len(seconds) // 2]:.1f}" if seconds else "-",
                 sum(result["steps"] for result in mine), sum(result["model_calls"] for result in mine)]
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    return "\n".join(lines)


def compare_text(report: dict) -> str:
    found, unclear, failed, crashed = report[DONE], report[UNCLEAR], report[FAILED], report[CRASHED]
    judgement = "no fair comparison" if unclear["too many"] else "within noise" if found["noise"] else "more than noise"
    lines = [f"{DONE}: {found['before']:.1f} -> {found['after']:.1f} of {found['tasks']} tasks, {len(found['better'])} better, "
             f"{len(found['worse'])} worse, p={found['p']} ({judgement})"]
    if found["worse"]:
        lines.append(f"  worse: {', '.join(found['worse'])}")
    lines.append(f"{UNCLEAR}: {unclear['before']:.1f} -> {unclear['after']:.1f} of {found['tasks']} tasks, counted as neither better nor worse")
    lines.append(f"{FAILED}: {failed['before']:.1f} -> {failed['after']:.1f} of {found['tasks']} tasks")
    lines.append(f"{CRASHED}: {crashed['before']} -> {crashed['after']} runs, each counted above as {FAILED}")
    if unclear["too many"]:
        lines.append(f"too many unclear results for a fair comparison: {unclear['either']:.1f} of {found['tasks']} tasks in one file or the "
                     f"other, more than {MOST_UNCLEAR:.0%}. Read those replies by hand")
    if report["repeats"] < ENOUGH_REPEATS:
        lines.append(f"some tasks ran only {report['repeats']} times: a change of 10 in 100 needs --repeats {ENOUGH_REPEATS} to show")
    return "\n".join(lines)
