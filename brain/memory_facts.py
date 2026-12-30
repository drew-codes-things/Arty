import contextlib
import contextvars
import math
import json
import logging
import os
import re
import threading
import time
import urllib.error
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

import coach_store
import connections
import crisis_known
import crisis_words
import engine_guard
import group_memory
import memory_doubts
import memory_evidence
import memory_fact_ids
import memory_recall
import memory_tidy
import memory_versions
import models
import mood_notes
import notify
import owner
import recall_left_out
import reply_steps
import step_words
import tryout_places
import turn_limits

from environment import HUB_KEY
from settings import HUB_URL, ARTY_ENGINE_URL
from connections import USER_NAME

log = logging.getLogger("brain")


MEMORY_CHARS = 4000
LEARNED_LOG = Path(os.environ.get("LEARNED_LOG", "/srv/ai/brain/state/learned.jsonl"))
LEARNED_KEPT_SECONDS = 8 * 24 * 3600
LEARNED_MOST_LINES = 5000
FORGOTTEN_KEPT_SECONDS = 24 * 3600
_learned_lock = threading.Lock()
edits_lock = connections.MEMORY_WRITES_LOCK
_forgotten_lock = threading.Lock()
forgotten_windows: list[tuple[float, float, str]] = []
gone_listeners: list = []
finishers_of_edits: list = []
CHAT_SOURCE = "chat"
TOOL_SOURCE = "tool"
APP_SOURCE = "app"
MEMORY_WRITE_TOOLS = frozenset({"memory__create_entities", "memory__add_observations"})
MEMORY_CHANGE_TOOLS = MEMORY_WRITE_TOOLS | {"memory__delete_entities", "memory__delete_observations"}
FORGET_VERB = re.compile(r"\b(?:forget|erase|wipe|delete)\b", re.IGNORECASE)
CLAUSE_BREAK = re.compile(r"[.!?;:,\n]")
QUOTED_TEXT = re.compile(r'"[^"\n]*"|\u201c[^\u201d]*\u201d|^[ \t]*>.*$', re.MULTILINE)
NEGATED_BEFORE = re.compile(r"\b(?:don'?t|do not|never|not|won'?t|wouldn'?t|shouldn'?t|mustn'?t|didn'?t|doesn'?t|no need to)"
                            r"(?:\s+\w+){0,2}\s*$", re.IGNORECASE)
NOT_A_FORGET_OBJECT = re.compile(r"^(?:to\b|it\W*$)", re.IGNORECASE)
REFERS_BACK = re.compile(r"^(?:that|this|it|those|them|what (?:you|i) (?:just )?(?:said|told you|wrote))\b", re.IGNORECASE)
FORGET_OBJECT_FILLER = frozenset(memory_recall.stem(word) for word in (
    "said", "told", "wrote", "mentioned", "remember", "remembered", "saved", "memory", "everything", "anything", "fact", "facts",
    "thing", "things", "know", "knew", "note", "notes", "stuff", "bit", "part", "just", "please", "again"))
SHORTEST_SHARED_STEM = 3
FAILED_TOOL_RESULT = re.compile(r"^(?:tool error|tool unavailable|unknown tool)\b")
EXTRACTION_WAIT_SECONDS = 30
DRAFT_FACTS = 6
SECRET_PATTERN = re.compile(r"password|passcode|passphrase|passkey|\bpin\b|api[ _-]?key|token|card number|cvv|sort code", re.IGNORECASE)
FOR_THIS_CHAT_WORDS = r"(?:just |only )?(?:for|in) this (?:chat|conversation)(?: only)?|this (?:chat|conversation) only"
FOR_NOW_WORDS = (r"(?:just )?this once|(?:just|only) this time|this time only|for now|for the time being|(?:just |only )?for today"
                 r"|(?:just|only) today|today only|this week(?:end)?|at the moment")


STARTED_VERBS = (r"started|began|moved|joined|switched|became|bought|found|met|married|finished|graduated|retired|quit|"
                 r"adopted|opened|launched|signed|passed|won|took|went|made")
TELLS_WHAT_HAPPENED = (rf",?\s+(?:(?:i|we)\s+(?:{STARTED_VERBS})\b|i(?:'m| am)\s+an?\s+(?!(?:bit|little)\b)\w)")


def as_a_clause(words: str, unless_after: str = "") -> re.Pattern:
    unless = f"(?!{unless_after})" if unless_after else ""
    return re.compile(rf"(?:(?:^|[,.;:!?(]\s*)(?:{words})\b{unless}|(?<=\w\s)(?:{words})(?=\s*(?:[,.;:!?)]|$)))",
                      re.IGNORECASE)


FOR_THIS_CHAT = as_a_clause(FOR_THIS_CHAT_WORDS)
FOR_NOW = as_a_clause(FOR_NOW_WORDS, TELLS_WHAT_HAPPENED)
HISTORY_NOTE = ("Your chat history still has what you said, word for word: forgetting takes a fact out of my memory, "
                "not out of past chats. New chats also stop getting the message I learned it from, when I know which one it was.")
PARTLY_FORGOTTEN_TITLE = "Not fully forgotten"
SHORTEST_PAIRING_SECONDS = 10.0
NEW_VERSION_SHARE = 0.75
TAKES_IT_BACK_WORDS = frozenset({"no", "not", "never", "anymore", "forget", "forgets", "forgot", "forgotten", "cannot", "dont",
                                 "cant", "wont", "doesnt", "didnt", "isnt", "arent", "wasnt", "remove", "removed", "removes",
                                 "delete", "deleted", "deletes", "erase", "erased", "erases", "drop", "dropped", "private",
                                 "outdated", "recall"})
MENTIONS_ONLY_AT_THE_START = frozenset({"ask", "asks", "asked", "request", "requested", "mention", "mentioned", "mentioning"})
NEGATED_WORD_ENDING = "n't"
WORD_IN_A_NOTE = re.compile(r"[a-z0-9']+")
NOTE_START_WORDS = 2
WORDS_NEAR_THE_FACT = 3
PARTLY_FORGOTTEN = ("It's out of my memory, but I couldn't fully update the list of past chats to leave out, so "
                    "earlier chats may still bring it up in search, the recaps or new chats until that is fixed.")
OLDER_UNCHECKED = ("Things you asked me to forget earlier can't be checked word by word right now, because the key for that "
                   "list is missing or has changed. I've kept them for when it is fixed, and new chats won't get the "
                   "conversations from before now as background.")


EXTRACT_PROMPT = owner.fill("""You extract lasting facts that OWNER states about their own life, so their assistant can remember them.

Example
OWNER said: "My sister Ella starts uni in Cardiff next month. Anyway, what's 2+2?"
Answer: {"facts": [{"about": "Ella", "fact": "OWNER's sister, starting university in Cardiff"}]}

Example
OWNER said: "Can you check the weather?"
Answer: {"facts": []}

Example
OWNER said: "Remind me to check the oven in 5 minutes, and say hi in three words"
Answer: {"facts": []}

Example
OWNER said: "I've switched to Linux on my laptop for good, I'm done with Windows"
Answer: {"facts": [{"about": "OWNER", "fact": "Uses Linux on their laptop and has stopped using Windows"}]}

Only include facts that will still be true and useful in a month: who OWNER is, their people, belongings, lasting
projects and preferences. Never include: requests or tasks for the assistant, reminders, what they're doing right now or
in the next few hours, how they are feeling today, test messages, files or pictures they sent, or passwords and secrets.
Most messages contain no such fact: then answer {"facts": []}. Answer with JSON only.

OWNER said: "%s"
Answer:""", USER_NAME)


FACT_WORDS = "called has is likes lives named owns uses wants works"
memory_lock = threading.Lock()


# Things the small model still tries to save that aren't lasting facts about the user.
NOT_A_FACT = re.compile(r"\b(in \d+ (seconds?|minutes?|hours?)|remind|reminder|to-?do|today|tonight|tomorrow|right now|"
                        r"at the moment|says? (hello|hi|bye|goodbye)|can say|in (three|five|\d+) words|attached|sent an?|sending|"
                        r"\.(png|jpe?g|wav|mp3|mp4)\b|test|is asking|asked (arty|the assistant|you)|ai assistant|talking about)\b", re.IGNORECASE)


def is_one_off(text: str) -> bool:
    words = (text or "").strip()
    return bool(FOR_THIS_CHAT.search(words) or FOR_NOW.search(words))


def is_for_this_chat(text: str) -> bool:
    return bool(FOR_THIS_CHAT.search((text or "").strip()))


def save_facts(facts, said_mark: str = "", source: str = memory_evidence.INFERRED):
    graph = connections.http_json(f"{HUB_URL}/memory/read_graph", body={}, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20) or {}
    entities = {e.get("name", "").lower(): e for e in graph.get("entities") or []}
    saved_any = False
    for item in facts:
        about = str(item.get("about") or USER_NAME).strip()[:60] or USER_NAME
        fact = str(item.get("fact") or "").strip()[:MOST_FACT_CHARS]
        if source not in memory_evidence.OWNER_SOURCES:
            fact = memory_evidence.without_tags(fact)
        if not fact or SECRET_PATTERN.search(fact) or NOT_A_FACT.search(fact):
            continue
        existing = entities.get(about.lower())
        known = [o for o in existing.get("observations") or [] if isinstance(o, str)] if existing else []
        same = next((o for o in known if fact.lower() == o.lower()), None)
        if same is not None:
            memory_evidence.note([(existing["name"], same)], source, ref=said_mark)
            continue
        clash = memory_doubts.first_clash(known, fact)
        if clash is not None and source not in memory_evidence.OWNER_SOURCES:
            memory_doubts.hold(existing["name"], clash, memory_evidence.made(source, said_mark))
            continue
        if existing:
            body, route = {"observations": [{"entityName": existing["name"], "contents": [fact]}]}, "add_observations"
        else:
            kind = "person" if about.lower() == USER_NAME.lower() else "topic"
            body, route = {"entities": [{"name": about, "entityType": kind, "observations": [fact]}]}, "create_entities"
            entities[about.lower()] = {"name": about, "observations": [fact]}
        connections.http_json(f"{HUB_URL}/memory/{route}", body=body, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20)
        log.info("remembered: %s: %s", turn_limits.for_the_log(about), turn_limits.for_the_log(fact))
        name = existing["name"] if existing else about
        memory_evidence.note([(name, fact)], source, ref=said_mark, fresh=True)
        if clash is not None:
            replace_said(existing, clash.old)
        note_learned(name, fact, made_entity=not existing, said_mark=said_mark)
        saved_any = True
    if saved_any:
        keep_version(memory_versions.CHAT_SOURCE)


def replace_said(entity: dict, old: str) -> None:
    connections.http_json(f"{HUB_URL}/memory/delete_observations", headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20,
                          body={"deletions": [{"entityName": entity["name"], "observations": [old]}]})
    entity["observations"] = [fact for fact in entity.get("observations") or [] if fact != old]
    drop_forgotten([(entity["name"], old)], corrected=True)
    log.info("the owner said something new about %s, so the fact it replaces is gone", turn_limits.for_the_log(entity["name"]))


def keep_version(source: str, call=None) -> None:
    memory_versions.record(source, call or memory_hub, on_snapshot=memory_evidence.synced)


def version_tool_change(name: str, arguments, result) -> None:
    if name in MEMORY_CHANGE_TOOLS and not FAILED_TOOL_RESULT.match(str(result or "")):
        keep_version(memory_versions.TOOL_SOURCE)


def learned_log() -> Path:
    return tryout_places.place(LEARNED_LOG)


def learned_lines() -> list[str]:
    return learned_log().read_text(encoding="utf-8").splitlines() if learned_log().exists() else []


def write_learned(lines: list[str]):
    learned_log().parent.mkdir(parents=True, exist_ok=True)
    temporary = learned_log().with_suffix(".tmp")
    temporary.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    temporary.replace(learned_log())


def note_learned(about: str, fact: str, now: float | None = None, source: str = CHAT_SOURCE, made_entity: bool = False,
                 said_mark: str = ""):
    entry = json.dumps({"time": now or time.time(), "about": about, "fact": fact, "source": source,
                        **({"made_entity": True} if made_entity else {}), **({"said": said_mark} if said_mark else {})},
                       ensure_ascii=False)
    try:
        with _learned_lock:
            write_learned([*still_kept(learned_lines(), now or time.time()), entry])
    except OSError as error:
        log.warning("couldn't add to the learned-facts log for the weekly recap: %s", error)


def still_kept(lines: list[str], now: float) -> list[str]:
    cutoff = now - LEARNED_KEPT_SECONDS
    kept = [line for line in lines if (entry := learned_entry(line)) is None or entry["time"] >= cutoff]
    return kept[-(LEARNED_MOST_LINES - 1):]


def is_forgotten(line: str, forgotten: set[tuple[str, str]]) -> bool:
    try:
        entry = json.loads(line)
    except ValueError:
        return False
    return isinstance(entry, dict) and learned_key(entry.get("about"), entry.get("fact")) in forgotten


def learned_key(about, fact) -> tuple[str, str]:
    return str(about).casefold().strip(), " ".join(str(fact).split()).casefold()


def said_mark_in(entry: dict | None) -> str:
    mark = entry.get("said") if entry else None
    return mark if isinstance(mark, str) else ""


def said_mark_of(line: str) -> str:
    return said_mark_in(learned_entry(line))


def note_gone(pairs: list[tuple[str, str]]) -> None:
    if not pairs:
        return
    memory_fact_ids.retire(pairs)
    for listener in gone_listeners:
        listener(pairs)


def drop_learned_lines(forgotten: list[tuple[str, str]]) -> list[str] | None:
    note_gone(forgotten)
    wanted_gone = {learned_key(about, fact) for about, fact in forgotten}
    try:
        with _learned_lock:
            lines = learned_lines()
            kept = [line for line in lines if not is_forgotten(line, wanted_gone)]
            if len(kept) != len(lines):
                write_learned(kept)
    except OSError as error:
        log.error("couldn't take forgotten facts out of the learned-facts log: %s", error)
        return None
    return [line for line in lines if is_forgotten(line, wanted_gone)]


def drop_learned(forgotten: list[tuple[str, str]]) -> list[str]:
    return [mark for line in drop_learned_lines(forgotten) or [] if (mark := said_mark_of(line))]


def marked_keys(lines: list[str]) -> set[tuple[str, str]]:
    entries = [entry for line in lines if said_mark_of(line) and (entry := learned_entry(line))]
    return {learned_key(entry.get("about"), entry.get("fact")) for entry in entries}


def drop_forgotten(forgotten: list[tuple[str, str]], corrected: bool = False) -> recall_left_out.Outcome:
    if not forgotten:
        return recall_left_out.Outcome()
    dropped = drop_learned_lines(forgotten)
    marks = [mark for line in dropped or [] if (mark := said_mark_of(line))]
    if corrected:
        outcome = recall_left_out.leave_out(marks, cut_recent=True)
    else:
        marked = marked_keys(dropped or [])
        unmarked = any(learned_key(about, fact) not in marked for about, fact in forgotten)
        outcome = recall_left_out.leave_out(marks, forgotten, cut_recent=unmarked)
    return replace(outcome, applied=False) if dropped is None else outcome


@dataclass(frozen=True)
class ForgetAsk:
    named: tuple[frozenset, ...]
    earlier: str | None

    def covers(self, about: str, fact: str) -> bool:
        saved = memory_recall.stems(f"{about} {fact}")
        if any(all(shares_stem(word, saved) for word in words) for words in self.named):
            return True
        return self.earlier is not None and is_stated_in(fact, self.earlier)


def shares_stem(word: str, stems: set[str]) -> bool:
    return any(word == stem or (min(len(word), len(stem)) >= SHORTEST_SHARED_STEM and (word.startswith(stem) or stem.startswith(word)))
               for stem in stems)


def is_stated_in(fact: str, earlier: str) -> bool:
    words, stated = memory_recall.stems(fact) - FORGET_OBJECT_FILLER, memory_recall.stems(earlier)
    shared = [word for word in words if shares_stem(word, stated)]
    return bool(words) and len(shared) >= math.ceil(len(words) * NEW_VERSION_SHARE)


def forget_objects(said: str) -> list[str]:
    text = QUOTED_TEXT.sub(".", said.replace("\u2019", "'"))
    objects = []
    for verb in FORGET_VERB.finditer(text):
        clause_start = max((found.end() for found in CLAUSE_BREAK.finditer(text, 0, verb.start())), default=0)
        if NEGATED_BEFORE.search(text[clause_start:verb.start()]):
            continue
        rest = text[verb.end():]
        object_text = rest[:next((found.start() for found in CLAUSE_BREAK.finditer(rest)), len(rest))].strip()
        if object_text and not NOT_A_FORGET_OBJECT.match(object_text):
            objects.append(object_text)
    return objects


def forget_ask(said: str, earlier: str) -> ForgetAsk | None:
    named, refers_back = [], False
    for object_text in forget_objects(str(said or "")):
        words = frozenset(memory_recall.stems(object_text) - FORGET_OBJECT_FILLER)
        if words:
            named.append(words)
        elif REFERS_BACK.match(object_text):
            refers_back = True
    if not named and not refers_back:
        return None
    return ForgetAsk(tuple(named), str(earlier or "") if refers_back else None)


def forget_in_history(forgotten: list[tuple[str, str]]) -> None:
    memory_evidence.forget(forgotten)
    memory_doubts.forget(forgotten)
    try:
        memory_versions.forget(forgotten)
    except OSError as error:
        log.error("memory: couldn't take %d forgotten fact(s) out of the memory history: %s", len(forgotten), error)


def outcome_notes(outcome: recall_left_out.Outcome) -> list[str]:
    notes = [] if outcome.applied else [PARTLY_FORGOTTEN]
    return notes + ([OLDER_UNCHECKED] if outcome.older_unchecked else [])


def with_outcome(answer: dict, outcomes: list[recall_left_out.Outcome]) -> dict:
    notes = [note for outcome in outcomes for note in outcome_notes(outcome)]
    return {**answer, "warning": " ".join(dict.fromkeys(notes))} if notes else answer


def forgotten_reply(heading: str, listed: str, outcome: recall_left_out.Outcome) -> str:
    shown = heading if outcome.applied else "I've taken these out of my memory, but not everything worked:"
    return "\n\n".join([f"{shown}\n{listed}", *outcome_notes(outcome), HISTORY_NOTE])


def stored_pairs() -> list[tuple[str, str]] | None:
    graph = memory_graph()
    if graph is None:
        return None
    return [(str(entity.get("name") or ""), fact) for entity in graph.get("entities") or [] if isinstance(entity, dict)
            for fact in entity.get("observations") or [] if isinstance(fact, str)]


def stored_among(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    stored_now = stored_pairs()
    if stored_now is None:
        return pairs
    stored = {learned_key(about, fact) for about, fact in stored_now}
    return [(about, fact) for about, fact in pairs if learned_key(about, fact) in stored]


def stored_under(names: set[str]) -> list[tuple[str, str]] | None:
    stored_now = stored_pairs()
    return None if stored_now is None else [(about, fact) for about, fact in stored_now if about in names]


class ModelForget(NamedTuple):
    moment: float
    about: str
    fact: str
    signature_id: str


@dataclass
class ModelChanges:
    added: list[tuple[float, str, str]] = field(default_factory=list)
    forgotten: list[ModelForget] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pairing_seconds: float = SHORTEST_PAIRING_SECONDS
    in_reply: bool = True
    forget_ask: ForgetAsk | None = None
    read_outside: bool = False
    others_words: bool = False
    outside_tools: tuple = ()
    said_mark: str = ""
    approved: bool = False
    may_ask: bool = False


_model_changes: contextvars.ContextVar = contextvars.ContextVar("memory_model_changes", default=None)


@contextlib.contextmanager
def changes_in_turn():
    changes = ModelChanges()
    token = _model_changes.set(changes)
    try:
        yield changes
    finally:
        changes.in_reply = False
        _model_changes.reset(token)


def current_changes() -> ModelChanges:
    return _model_changes.get() or ModelChanges(in_reply=False)


def note_words(text: str) -> list[str]:
    return WORD_IN_A_NOTE.findall(text.casefold().replace("\u2019", "'"))


def is_a_taking_back_word(word: str, following: str) -> bool:
    if word == "no":
        return not following.isdigit()
    return word in TAKES_IT_BACK_WORDS or word.endswith(NEGATED_WORD_ENDING)


def takes_it_back(fact: str, new_fact: str) -> bool:
    old_words, words = set(note_words(fact)), note_words(new_fact)
    fact_stems = memory_recall.stems(fact)
    near = {index + offset for index, word in enumerate(words) if memory_recall.stem(word) in fact_stems
            for offset in range(-WORDS_NEAR_THE_FACT, WORDS_NEAR_THE_FACT + 1)}
    for index, word in enumerate(words):
        if word in old_words:
            continue
        at_the_start = index < NOTE_START_WORDS
        if word in MENTIONS_ONLY_AT_THE_START:
            if at_the_start:
                return True
            continue
        if is_a_taking_back_word(word, words[index + 1] if index + 1 < len(words) else "") and (at_the_start or index in near):
            return True
    return False


def is_new_version(old: tuple[str, str], new: tuple[str, str]) -> bool:
    (about, fact), (new_about, new_fact) = old, new
    if learned_key(about, "") != learned_key(new_about, "") or learned_key(about, fact) == learned_key(new_about, new_fact):
        return False
    if takes_it_back(fact, new_fact):
        return False
    old_words = memory_recall.stems(fact) - memory_recall.stems(about)
    kept = old_words & memory_recall.stems(new_fact)
    return bool(old_words) and len(kept) >= math.ceil(len(old_words) * NEW_VERSION_SHARE)


def send_update(notes: list[str]) -> None:
    if notes:
        notify.send(PARTLY_FORGOTTEN_TITLE, " ".join(notes), category=notify.ARTY)


def warn(changes: ModelChanges, notes: list[str]) -> None:
    if changes.in_reply:
        changes.warnings.extend(note for note in notes if note not in changes.warnings)
        return
    send_update(notes)


def with_warnings(changes: ModelChanges, answer: str) -> str:
    missing = [note for note in changes.warnings if note not in answer]
    return "\n\n".join([answer, *missing]) if missing else answer


def drop_deleted_by_the_model(deleted: list[tuple[str, str]], changes: ModelChanges) -> list[str]:
    replacements = [(about, fact) for _, about, fact in changes.added]
    corrected = [pair for pair in deleted if any(is_new_version(pair, new) for new in replacements)]
    forgotten = [pair for pair in deleted if pair not in corrected]
    corrected_outcome, forgotten_outcome = drop_forgotten(corrected, corrected=True), drop_forgotten(forgotten)
    if changes.forget_ask is not None:
        forget_in_history([pair for pair in forgotten if changes.forget_ask.covers(*pair)])
    moment = time.monotonic()
    ids = forgotten_outcome.signature_ids or ("",) * len(forgotten)
    changes.forgotten.extend(ModelForget(moment, about, fact, signature_id) for (about, fact), signature_id in zip(forgotten, ids))
    notes = list(dict.fromkeys(note for outcome in (corrected_outcome, forgotten_outcome) for note in outcome_notes(outcome)))
    warn(changes, notes)
    return notes


def warn_deleted_unchecked(changes: ModelChanges) -> list[str]:
    outcome = recall_left_out.leave_out([], cut_recent=True)
    notes = list(dict.fromkeys([PARTLY_FORGOTTEN, *outcome_notes(outcome)]))
    warn(changes, notes)
    return notes


def note_added_by_the_model(added: list[tuple[str, str]], changes: ModelChanges) -> None:
    moment = time.monotonic()
    changes.added.extend((moment, about, fact) for about, fact in added)
    recent = [entry for entry in changes.forgotten if moment - entry.moment <= changes.pairing_seconds]
    replaced = [entry for entry in recent if any(is_new_version((entry.about, entry.fact), new) for new in added)]
    if not replaced:
        return
    changes.forgotten[:] = [entry for entry in changes.forgotten if entry not in replaced]
    recall_left_out.correct_instead([entry.signature_id for entry in replaced])


def learned_since(cutoff: float) -> list[str]:
    try:
        lines = learned_log().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError as error:
        log.warning("couldn't read the learned-facts log: %s", error)
        return []
    learned = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and float(entry.get("time") or 0) >= cutoff and str(entry.get("fact") or "").strip():
            learned.append(f"{entry.get('about')}: {entry.get('fact')}")
    return learned


def learned_entry(line: str) -> dict | None:
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict):
        return None
    try:
        entry["time"] = float(entry.get("time") or 0)
    except (TypeError, ValueError):
        return None
    return entry


class UnreadableLearnedLog(Exception):
    pass


def recent_learned(cutoff: float) -> list[dict]:
    try:
        with _learned_lock:
            lines = learned_lines()
    except OSError as error:
        raise UnreadableLearnedLog(f"{learned_log()} can't be read: {error}") from error
    return [entry for entry in map(learned_entry, lines) if entry is not None and entry["time"] >= cutoff]


def learned_from_messages(marks: set[str]) -> list[dict]:
    wanted = {mark for mark in marks if mark}
    if not wanted:
        return []
    try:
        entries = recent_learned(0)
    except UnreadableLearnedLog as error:
        log.warning("couldn't list the facts learned from a deleted chat: %s", error)
        return []
    return [entry for entry in entries if entry.get("said") in wanted and not is_written_by_hand(entry)]


def is_written_by_hand(entry: dict) -> bool:
    return entry.get("source") == APP_SOURCE


def learned_among(pairs: list[tuple[str, str]]) -> list[dict]:
    wanted = {learned_key(about, fact) for about, fact in pairs}
    entries = [entry for entry in recent_learned(0) if learned_key(entry.get("about"), entry.get("fact")) in wanted]
    by_hand = {learned_key(entry.get("about"), entry.get("fact")) for entry in entries if is_written_by_hand(entry)}
    return [entry for entry in entries if learned_key(entry.get("about"), entry.get("fact")) not in by_hand]


def learned_details() -> dict[tuple[str, str], dict]:
    try:
        entries = recent_learned(0)
    except UnreadableLearnedLog as error:
        log.warning("couldn't read the learned-facts log for the memory page: %s", error)
        return {}
    return {learned_key(entry.get("about"), entry.get("fact")): entry for entry in entries}


def parsed_result(result):
    for _ in range(2):
        if not isinstance(result, str):
            return result
        try:
            result = json.loads(result)
        except ValueError:
            return None
    return result


def made_by_create(arguments: dict, result) -> list[tuple[str, str, bool]]:
    store_answered = isinstance(result, list) and all(isinstance(item, dict) and "name" in item for item in result)
    made = result if store_answered else (arguments or {}).get("entities") or []
    written = []
    for entity in (entity for entity in made if isinstance(entity, dict)):
        facts = [fact for fact in entity.get("observations") or [] if isinstance(fact, str) and fact.strip()]
        written += [(str(entity.get("name") or ""), fact, store_answered) for fact in facts or [""]]
    return written


def added_by_observations(arguments: dict, result) -> list[tuple[str, str, bool]]:
    if isinstance(result, list) and all(isinstance(item, dict) and "addedObservations" in item for item in result):
        return [(str(item.get("entityName") or ""), str(fact), False) for item in result
                for fact in item.get("addedObservations") or [] if isinstance(fact, str)]
    return [(str(item.get("entityName") or ""), str(fact), False) for item in (arguments or {}).get("observations") or []
            if isinstance(item, dict) for fact in item.get("contents") or [] if isinstance(fact, str)]


def written_by_tool(name: str, arguments, result) -> list[tuple[str, str, bool]]:
    arguments = arguments if isinstance(arguments, dict) else {}
    parsed = parsed_result(result)
    written = made_by_create(arguments, parsed) if name.endswith("create_entities") else added_by_observations(arguments, parsed)
    return [(about, fact, made) for about, fact, made in written if about.strip() and (fact.strip() or made)]


def note_tool_writes(name: str, arguments, result, now: float | None = None):
    if name not in MEMORY_WRITE_TOOLS or FAILED_TOOL_RESULT.match(str(result or "")):
        return
    for about, fact, made in written_by_tool(name, arguments, result):
        note_learned(about, fact, now, TOOL_SOURCE, made)


@contextlib.contextmanager
def extraction_paused():
    held = memory_lock.acquire(timeout=EXTRACTION_WAIT_SECONDS)
    if not held:
        log.warning("a memory extraction still running after %d s; forgetting without waiting for it", EXTRACTION_WAIT_SECONDS)
    try:
        yield
    finally:
        if held:
            memory_lock.release()


def finish_edits(call) -> None:
    for finish in finishers_of_edits:
        finish(call)


def forget_learned(call, entries: list[dict], outcomes: list | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    wanted = {learned_key(entry.get("about"), entry.get("fact")) for entry in entries}
    made = {str(entry.get("about")).casefold().strip() for entry in entries if entry.get("made_entity")}
    finish_edits(call)
    removed, deletions, emptied = [], {}, []
    for entity in (call("read_graph", {}) or {}).get("entities") or []:
        name = str(entity.get("name", ""))
        facts = [fact for fact in entity.get("observations") or [] if isinstance(fact, str)]
        gone = [fact for fact in facts if learned_key(name, fact) in wanted]
        if gone:
            deletions[name] = gone
            removed += [(name, fact) for fact in gone]
        if name.casefold().strip() in made and len(gone) == len(facts):
            emptied.append(name)
    if deletions:
        call("delete_observations", {"deletions": [{"entityName": name, "observations": facts} for name, facts in deletions.items()]})
    if emptied:
        call("delete_entities", {"entityNames": emptied})
    outcome = drop_forgotten(removed)
    forget_in_history(removed)
    if outcomes is not None:
        outcomes.append(outcome)
    if removed or emptied:
        keep_version(memory_versions.FORGET_SOURCE, call)
    log.info("forgot %d recently learned fact(s) and %d new name(s)", len(removed), len(emptied))
    return removed, emptied


def note_forgotten_window(start: float, end: float):
    with _forgotten_lock:
        forgotten_windows[:] = [window for window in forgotten_windows if window[1] >= end - FORGOTTEN_KEPT_SECONDS]
        forgotten_windows.append((start, end, turn_limits.test_mark()))


def was_forgotten(moment: float) -> bool:
    with _forgotten_lock:
        return any(start <= moment <= end and mark == turn_limits.test_mark() for start, end, mark in forgotten_windows)


def forget_recent(call, minutes: int, now: float | None = None, outcomes: list | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    moment = now or time.time()
    cutoff = moment - minutes * 60
    note_forgotten_window(cutoff, moment)
    with edits_lock, extraction_paused():
        return forget_learned(call, recent_learned(cutoff), outcomes)


REMEMBER_REQUEST = re.compile(r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:please |can you |could you )*remember (?:that |this:?\s*)(?P<fact>.+?)[.!]?\s*$",
                              re.IGNORECASE | re.DOTALL)
POLITE_END = re.compile(r"(?:^|[\s,]+)(?:please|thanks|thank you)\s*(?=:?$)", re.IGNORECASE)
MOST_FACT_CHARS = 300
SHORTENED_TO_REMEMBER = "That was too long to keep whole, so I shortened it to the first {most} characters: {kept}"
FORGET_REQUEST = re.compile(r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:please |can you |could you )*forget (?!it\b|i said)(?:about |that )?(?P<what>.+?)[.!?]?\s*$",
                            re.IGNORECASE | re.DOTALL)
FORGET_FILLER = {"the", "that", "fact", "about", "what", "said", "told", "you", "your", "know", "thing", "facts", "and", "for",
                 "this", "with", "from", "have", "saved", "remembered", "anything", "everything", "please"}
MAX_FORGET_MATCHES = 3
FORGET_WINDOW = re.compile(
    r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:please |can you |could you )*forget (?:everything |anything |all |what )?"
    r"(?:(?:you(?:'ve| have)? (?:learned|learnt|saved|remembered|noted)|i(?:'ve| have)? (?:said|told you)) )?"
    r"(?:(?:in|from|over|during) )?(?:the )?(?:last|past) (?:(?P<number>\d{1,4}|an?|one|two|three|five|ten|fifteen|twenty|thirty) )?"
    r"(?P<unit>minutes?|mins?|hours?)[.!?]?\s*$", re.IGNORECASE)
WINDOW_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}
DEFAULT_FORGET_MINUTES = 10
MOST_FORGET_MINUTES = 24 * 60
MINUTES_IN_HOUR = 60
MEMORY_NOT_ANSWERING = "My memory store isn't answering just now, so I haven't forgotten anything. Try again in a minute."
FROM_GROUPS = "- What people said about themselves in group chats ({count} saved)"
MOOD_NOTES_GONE = "- My notes on how you said you were on those days"
LEARNED_LOG_UNREADABLE = ("I couldn't read my list of recently learned things, so I haven't forgotten anything. "
                          "Try again in a minute.")


def as_fact(text: str, name: str | None = None) -> str:
    name = name or USER_NAME
    fact = re.sub(r"\b(I am|I'm)\b", f"{name} is", text.strip(), flags=re.I)
    fact = re.sub(r"\bmy\b", f"{name}'s", fact, flags=re.I)
    fact = re.sub(r"\bI\b", name, fact)
    return fact[0].upper() + fact[1:] if fact else fact


def without_a_polite_end(what: str) -> str:
    return POLITE_END.sub("", what)


def points_at_a_quote(what: str) -> bool:
    return what.endswith(":") or bool(re.fullmatch(r"\w+", what))


def with_the_quote(what: str, quote: str) -> str:
    return ": ".join(filter(None, [what.rstrip(": "), quote]))


def remember_reply(said: str, quote: str = "") -> str | None:
    match = REMEMBER_REQUEST.match(said)
    if not match or SECRET_PATTERN.search(said) or NOT_A_FACT.search(match.group("fact")) or is_for_this_chat(said):
        return None
    what, plain = match.group("fact").strip(), without_a_polite_end(match.group("fact").strip())
    kept = quote if not plain or points_at_a_quote(plain) else ""
    if not plain and not kept or kept and (SECRET_PATTERN.search(kept) or NOT_A_FACT.search(kept)):
        return None
    fact = with_the_quote(as_fact(plain), kept) if kept else as_fact(what)
    save_facts([{"about": USER_NAME, "fact": fact}], recall_left_out.message_mark(said), memory_evidence.OWNER_SAID)
    if len(fact) > MOST_FACT_CHARS:
        return SHORTENED_TO_REMEMBER.format(most=MOST_FACT_CHARS, kept=fact[:MOST_FACT_CHARS].strip())
    return f"Got it, I'll remember that: {with_the_quote(plain, kept) if kept else what}."


def asked_minutes(window: re.Match) -> int:
    number = (window.group("number") or "").lower()
    count = int(number) if number.isdigit() else WINDOW_NUMBERS.get(number)
    plural = window.group("unit").lower().endswith("s")
    if count is None:
        count = DEFAULT_FORGET_MINUTES if plural and window.group("unit").lower().startswith("m") else 1
    minutes = count * (MINUTES_IN_HOUR if window.group("unit").lower().startswith("h") else 1)
    return max(1, min(minutes, MOST_FORGET_MINUTES))


def window_words(minutes: int) -> str:
    if minutes % MINUTES_IN_HOUR == 0:
        hours = minutes // MINUTES_IN_HOUR
        return "the last hour" if hours == 1 else f"the last {hours} hours"
    return "the last minute" if minutes == 1 else f"the last {minutes} minutes"


RULES_STILL_THERE = "The coach rules you gave me in that time are still there: {listed}. Say \"delete rule {id}\" if you want one gone, and I'll ask before I delete it."
RULES_NOT_FORGOTTEN = "I couldn't open your rules for our chats just now, so any you gave me in that time are still there. Try again in a minute."


def rules_left_alone(minutes: int) -> str:
    try:
        rules = coach_store.made_lately(minutes)
    except OSError as error:
        log.warning("couldn't open the coaching rules: %s", type(error).__name__)
        return RULES_NOT_FORGOTTEN
    listed = ", ".join(f"#{rule['id']} \"{rule['words']}\"" for rule in rules)
    return RULES_STILL_THERE.format(listed=listed, id=rules[0]["id"]) if rules else ""


def forget_window_reply(minutes: int) -> str:
    outcomes: list[recall_left_out.Outcome] = []
    try:
        removed, emptied = forget_recent(memory_hub, minutes, outcomes=outcomes)
    except UnreadableLearnedLog as error:
        log.warning("couldn't forget the last %d minutes: %s", minutes, error)
        return LEARNED_LOG_UNREADABLE
    except (urllib.error.URLError, TimeoutError) as error:
        log.warning("couldn't forget the last %d minutes: the memory store failed: %s", minutes, error)
        return MEMORY_NOT_ANSWERING
    from_groups = group_memory.forget_recent(minutes)
    lines = [f"- {name}: {fact}" for name, fact in removed]
    lines += [f"- {name}" for name in emptied if all(name != gone for gone, _ in removed)]
    lines += [FROM_GROUPS.format(count=from_groups)] if from_groups else []
    lines += [MOOD_NOTES_GONE] if mood_notes.forget_recent(minutes) else []
    about_rules = rules_left_alone(minutes)
    if not lines and about_rules == RULES_NOT_FORGOTTEN:
        return RULES_NOT_FORGOTTEN
    if not lines:
        nothing = f"I haven't learned anything new in {window_words(minutes)}, so there was nothing to forget."
        return f"{nothing}\n\n{about_rules}".strip()
    outcome = outcomes[-1] if outcomes else recall_left_out.Outcome()
    told = forgotten_reply(f"Done, I've forgotten what I learned in {window_words(minutes)}:", "\n".join(lines), outcome)
    return f"{told}\n\n{about_rules}".strip()


def forget_reply(said: str) -> str | None:
    if (window := FORGET_WINDOW.match(said)) is not None:
        return forget_window_reply(asked_minutes(window))
    match = FORGET_REQUEST.match(said)
    if not match:
        return None
    words = {word for word in re.findall(r"[a-z0-9']{3,}", match.group("what").lower()) if word not in FORGET_FILLER}
    if not words:
        return None
    with edits_lock:
        finish_edits(memory_hub)
        return forget_what_matches(words)


def forget_what_matches(words: set[str]) -> str:
    graph = memory_hub("read_graph", {}) or {}
    matches = [(entity["name"], observation) for entity in graph.get("entities") or []
               for observation in entity.get("observations") or [] if all(word in observation.lower() for word in words)]
    if not matches:
        return "I don't have anything saved about that, so there's nothing to forget."
    if len(matches) > MAX_FORGET_MATCHES:
        return f"That matches {len(matches)} things I've saved. Tell me a bit more about which one to forget."
    marks = memory_evidence.file_marks(matches)
    deletions = {}
    for name, observation in matches:
        deletions.setdefault(name, []).append(observation)
    memory_hub("delete_observations", {"deletions": [{"entityName": name, "observations": items} for name, items in deletions.items()]})
    log.info("forgot %d fact(s) on request", len(matches))
    keep_version(memory_versions.FORGET_SOURCE)
    outcome = drop_forgotten(matches)
    forget_in_history(matches)
    forgotten = "\n".join(f"- {observation}{marks[name, observation]}" for name, observation in matches)
    return forgotten_reply("Done, I've forgotten:", forgotten, outcome)

def memory_hub(route: str, body: dict):
    return connections.http_json(f"{HUB_URL}/memory/{route}", body=body, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20)


def restore_memory_reply(said: str) -> str | None:
    if not memory_tidy.is_restore_request(said):
        return None
    return memory_tidy.restore_last_run(memory_hub)


def prefix_for(model: str, prefix) -> dict:
    if not prefix or prefix.get("model", model) != model:
        return {}
    return prefix


def only_typed(facts: list[dict], typed: str) -> list[dict]:
    kept = [fact for fact in facts if not memory_recall.new_words(f"{fact.get('about') or ''} {fact.get('fact') or ''}",
                                                                  f"{typed} {USER_NAME} {FACT_WORDS}")]
    if len(kept) < len(facts):
        log.info("left out %d fact(s) that say more than the user typed", len(facts) - len(kept))
    return kept


@engine_guard.background()
def extract_memories(config, user_text, answer, save=None, prefix=None, asked_at=None, typed=None):
    if crisis_known.is_known(user_text) or crisis_words.level(user_text):
        log.info("words about danger or despair: nothing from them is saved to memory")
        return
    if is_one_off(user_text):
        log.info("a one-off request: nothing from it is saved to memory")
        return
    asked_at = asked_at or time.time()
    shared = prefix_for(config["model"], prefix)
    body = {"model": config["model"], "stream": False, "format": "json", "think": False, "options": {"temperature": 0, "num_predict": 512},
            "messages": [*(shared.get("messages") or []), {"role": "user", "content": EXTRACT_PROMPT % user_text[:2000]}]}
    if shared.get("tools"):
        body["tools"] = shared["tools"]
    try:
        engine_guard.wait_for_manual_rpc(config["model"])
    except engine_guard.TurnStopped as error:
        log.warning("memory extraction skipped: %s", error)
        return
    with memory_lock:
        try:
            reply = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=models.for_runner(config, body))
            facts = json.loads(reply["message"]["content"]).get("facts") or []
            if facts and was_forgotten(asked_at):
                log.info("dropped facts from a turn the user has since asked Arty to forget")
                return
            if isinstance(facts, list) and facts:
                found = [f for f in facts if isinstance(f, dict)]
                found = found if typed is None else only_typed(found, typed)
                if save:
                    save(found)
                else:
                    save_facts(found, recall_left_out.message_mark(user_text))
        except Exception as error:
            log.warning("memory extraction failed: %s", error)


def memory_graph():
    import leak_guard
    try:
        with reply_steps.step(step_words.LOOKS_IN_MEMORY):
            graph = connections.http_json(f"{HUB_URL}/memory/read_graph", body={}, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20)
    except (urllib.error.URLError, TimeoutError):
        return None
    leak_guard.hear(graph)
    return graph


def without_facts(graph: dict, left_out) -> dict:
    if not left_out:
        return graph
    hidden = {(entity, " ".join(fact.split())) for entity, fact in left_out}
    entities = [dict(entity, observations=[fact for fact in entity.get("observations") or []
                                           if (entity.get("name"), " ".join(str(fact).split())) not in hidden])
                for entity in graph.get("entities") or [] if isinstance(entity, dict)]
    return {**graph, "entities": entities}


def recalled_memories(request: str = "", left_out=frozenset()):
    graph = memory_graph()
    return "" if graph is None else memory_recall.memory_lines(without_facts(graph, left_out), request, MEMORY_CHARS,
                                                                       memory_evidence.import_check())


def draft_facts(request: str):
    graph = memory_graph()
    return "" if graph is None else memory_recall.matching_lines(graph, request, DRAFT_FACTS, memory_evidence.import_check())
