import contextlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
from pathlib import Path

import connections
import engine_guard
import memory_recall
import memory_tidy
import models
import owner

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
edits_lock = threading.Lock()
_forgotten_lock = threading.Lock()
forgotten_windows: list[tuple[float, float]] = []
CHAT_SOURCE = "chat"
TOOL_SOURCE = "tool"
APP_SOURCE = "app"
MEMORY_WRITE_TOOLS = frozenset({"memory__create_entities", "memory__add_observations"})
FAILED_TOOL_RESULT = re.compile(r"^(?:tool error|tool unavailable|unknown tool)\b")
EXTRACTION_WAIT_SECONDS = 30
DRAFT_FACTS = 6
SECRET_PATTERN = re.compile(r"password|passcode|passphrase|passkey|\bpin\b|api[ _-]?key|token|card number|cvv|sort code", re.IGNORECASE)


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


memory_lock = threading.Lock()


# Things the small model still tries to save that aren't lasting facts about the user.
NOT_A_FACT = re.compile(r"\b(in \d+ (seconds?|minutes?|hours?)|remind|reminder|to-?do|today|tonight|tomorrow|right now|"
                        r"at the moment|says? (hello|hi|bye|goodbye)|can say|in (three|five|\d+) words|attached|sent an?|sending|"
                        r"\.(png|jpe?g|wav|mp3|mp4)\b|test|is asking|asked (arty|the assistant|you)|ai assistant|talking about)\b", re.IGNORECASE)


def save_facts(facts):
    graph = connections.http_json(f"{HUB_URL}/memory/read_graph", body={}, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20) or {}
    entities = {e.get("name", "").lower(): e for e in graph.get("entities") or []}
    for item in facts:
        about = str(item.get("about") or USER_NAME).strip()[:60] or USER_NAME
        fact = str(item.get("fact") or "").strip()[:300]
        if not fact or SECRET_PATTERN.search(fact) or NOT_A_FACT.search(fact):
            continue
        existing = entities.get(about.lower())
        if existing and any(fact.lower() == o.lower() for o in existing.get("observations") or []):
            continue
        if existing:
            body, route = {"observations": [{"entityName": existing["name"], "contents": [fact]}]}, "add_observations"
        else:
            kind = "person" if about.lower() == USER_NAME.lower() else "topic"
            body, route = {"entities": [{"name": about, "entityType": kind, "observations": [fact]}]}, "create_entities"
            entities[about.lower()] = {"name": about, "observations": [fact]}
        connections.http_json(f"{HUB_URL}/memory/{route}", body=body, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20)
        log.info("remembered: %s: %s", about, fact)
        note_learned(existing["name"] if existing else about, fact, made_entity=not existing)


def learned_lines() -> list[str]:
    return LEARNED_LOG.read_text(encoding="utf-8").splitlines() if LEARNED_LOG.exists() else []


def write_learned(lines: list[str]):
    LEARNED_LOG.parent.mkdir(parents=True, exist_ok=True)
    temporary = LEARNED_LOG.with_suffix(".tmp")
    temporary.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    temporary.replace(LEARNED_LOG)


def note_learned(about: str, fact: str, now: float | None = None, source: str = CHAT_SOURCE, made_entity: bool = False):
    entry = json.dumps({"time": now or time.time(), "about": about, "fact": fact, "source": source,
                        **({"made_entity": True} if made_entity else {})}, ensure_ascii=False)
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


def drop_learned(forgotten: list[tuple[str, str]]):
    wanted_gone = {learned_key(about, fact) for about, fact in forgotten}
    try:
        with _learned_lock:
            lines = learned_lines()
            kept = [line for line in lines if not is_forgotten(line, wanted_gone)]
            if len(kept) != len(lines):
                write_learned(kept)
    except OSError as error:
        log.warning("couldn't take forgotten facts out of the learned-facts log: %s", error)


def learned_since(cutoff: float) -> list[str]:
    try:
        lines = LEARNED_LOG.read_text(encoding="utf-8").splitlines()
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
        raise UnreadableLearnedLog(f"{LEARNED_LOG} can't be read: {error}") from error
    return [entry for entry in map(learned_entry, lines) if entry is not None and entry["time"] >= cutoff]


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


def forget_learned(call, entries: list[dict]) -> tuple[list[tuple[str, str]], list[str]]:
    wanted = {learned_key(entry.get("about"), entry.get("fact")) for entry in entries}
    made = {str(entry.get("about")).casefold().strip() for entry in entries if entry.get("made_entity")}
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
    drop_learned(removed)
    log.info("forgot %d recently learned fact(s) and %d new name(s)", len(removed), len(emptied))
    return removed, emptied


def note_forgotten_window(start: float, end: float):
    with _forgotten_lock:
        forgotten_windows[:] = [window for window in forgotten_windows if window[1] >= end - FORGOTTEN_KEPT_SECONDS]
        forgotten_windows.append((start, end))


def was_forgotten(moment: float) -> bool:
    with _forgotten_lock:
        return any(start <= moment <= end for start, end in forgotten_windows)


def forget_recent(call, minutes: int, now: float | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    moment = now or time.time()
    cutoff = moment - minutes * 60
    note_forgotten_window(cutoff, moment)
    with edits_lock, extraction_paused():
        return forget_learned(call, recent_learned(cutoff))


REMEMBER_REQUEST = re.compile(r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:please |can you |could you )*remember (?:that |this:?\s*)(?P<fact>.+?)[.!]?\s*$",
                              re.IGNORECASE | re.DOTALL)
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
LEARNED_LOG_UNREADABLE = ("I couldn't read my list of recently learned things, so I haven't forgotten anything. "
                          "Try again in a minute.")


def as_fact(text: str) -> str:
    fact = re.sub(r"\b(I am|I'm)\b", f"{USER_NAME} is", text.strip(), flags=re.I)
    fact = re.sub(r"\bmy\b", f"{USER_NAME}'s", fact, flags=re.I)
    fact = re.sub(r"\bI\b", USER_NAME, fact)
    return fact[0].upper() + fact[1:] if fact else fact


def remember_reply(said: str) -> str | None:
    match = REMEMBER_REQUEST.match(said)
    if not match or SECRET_PATTERN.search(said) or NOT_A_FACT.search(match.group("fact")):
        return None
    fact = as_fact(match.group("fact"))
    save_facts([{"about": USER_NAME, "fact": fact}])
    return f"Got it, I'll remember that: {match.group('fact').strip()}."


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


def forget_window_reply(minutes: int) -> str:
    try:
        removed, emptied = forget_recent(memory_hub, minutes)
    except UnreadableLearnedLog as error:
        log.warning("couldn't forget the last %d minutes: %s", minutes, error)
        return LEARNED_LOG_UNREADABLE
    except (urllib.error.URLError, TimeoutError) as error:
        log.warning("couldn't forget the last %d minutes: the memory store failed: %s", minutes, error)
        return MEMORY_NOT_ANSWERING
    lines = [f"- {name}: {fact}" for name, fact in removed]
    lines += [f"- {name}" for name in emptied if all(name != gone for gone, _ in removed)]
    if not lines:
        return f"I haven't learned anything new in {window_words(minutes)}, so there was nothing to forget."
    return f"Done, I've forgotten what I learned in {window_words(minutes)}:\n" + "\n".join(lines)


def forget_reply(said: str) -> str | None:
    if (window := FORGET_WINDOW.match(said)) is not None:
        return forget_window_reply(asked_minutes(window))
    match = FORGET_REQUEST.match(said)
    if not match:
        return None
    words = {word for word in re.findall(r"[a-z0-9']{3,}", match.group("what").lower()) if word not in FORGET_FILLER}
    if not words:
        return None
    headers = {"Authorization": f"Bearer {HUB_KEY}"}
    graph = connections.http_json(f"{HUB_URL}/memory/read_graph", body={}, headers=headers, timeout=20) or {}
    matches = [(entity["name"], observation) for entity in graph.get("entities") or []
               for observation in entity.get("observations") or [] if all(word in observation.lower() for word in words)]
    if not matches:
        return "I don't have anything saved about that, so there's nothing to forget."
    if len(matches) > MAX_FORGET_MATCHES:
        return f"That matches {len(matches)} things I've saved. Tell me a bit more about which one to forget."
    deletions = {}
    for name, observation in matches:
        deletions.setdefault(name, []).append(observation)
    connections.http_json(f"{HUB_URL}/memory/delete_observations", headers=headers, timeout=20,
              body={"deletions": [{"entityName": name, "observations": items} for name, items in deletions.items()]})
    log.info("forgot %d fact(s) on request", len(matches))
    drop_learned(matches)
    forgotten = "\n".join(f"- {observation}" for _, observation in matches)
    return f"Done, I've forgotten:\n{forgotten}"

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


@engine_guard.background()
def extract_memories(config, user_text, answer, save=None, prefix=None, asked_at=None):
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
                (save or save_facts)([f for f in facts if isinstance(f, dict)])
        except Exception as error:
            log.warning("memory extraction failed: %s", error)


def memory_graph():
    try:
        return connections.http_json(f"{HUB_URL}/memory/read_graph", body={}, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20)
    except (urllib.error.URLError, TimeoutError):
        return None


def recalled_memories(request: str = ""):
    graph = memory_graph()
    return "" if graph is None else memory_recall.memory_lines(graph, request, MEMORY_CHARS)


def draft_facts(request: str):
    graph = memory_graph()
    return "" if graph is None else memory_recall.matching_lines(graph, request, DRAFT_FACTS)
