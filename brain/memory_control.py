import logging
import re
import urllib.error
from datetime import datetime

import memory_evidence
import memory_facts
import memory_recall
import memory_versions
import passed_on
import recall_left_out
from archive import archive_records, message_text
from connections import USER_NAME

log = logging.getLogger("brain")

MOST_REASONS = 3
FROM_THE_OWNERS_WORDS = memory_evidence.OWNER_SOURCES | {memory_evidence.INFERRED}
MIN_SHARED_WORDS = 2
EXCERPT_CHARS = 160
ARCHIVE_SEARCHED = 5000
MEMORY_LEFT_OUT = "memory_left_out"
CHAT_ONLY_NOTES = "chat_only_notes"
CHAT_ONLY_HEADING = ("\n\nJUST FOR THIS CHAT (the user said these here and asked that they not be saved; they win over any saved "
                     "fact that disagrees, in this chat only):\n")

ARTY_START = r"^\W*(?:(?:hey |hi )?arty,?\s*)?"
WHY_REQUEST = re.compile(
    ARTY_START + r"(?:but |and |so |ok(?:ay)?,?\s*)?(?:"
    r"(?:why|how) (?:do|did) you (?:think|say|believe|assume|know|remember) (?:that|this|so) about me"
    r"|what makes you (?:think|say) (?:that|so) about me"
    r"|why (?:do|did) you remember (?:that|this)"
    r"|(?:is|was) (?:that|this) (?:something )?(?:from|in) your memory"
    r"|did you (?:get|take) (?:that|this) from (?:your )?memory"
    r"|what (?:do|did) you (?:remember|have saved|have in (?:your )?memory) that (?:makes|made) you (?:think|say) (?:that|this|so)"
    r"|(?:what|which) (?:saved )?(?:facts?|memor(?:y|ies)) (?:is|are|was|were) (?:that|this) (?:based on|from))"
    r"\W*$", re.IGNORECASE)
FORGET_THAT = re.compile(
    ARTY_START + r"(?:ok(?:ay)?,?\s*|then,?\s*)?(?:please )?(?:forget (?:that|those|them)|remove (?:that|those|them|it) from (?:your )?memory"
    r"|stop (?:using|remembering) (?:that|those|them|it))(?: (?:then|please|for good))?\W*$", re.IGNORECASE)
CHANGE_THAT = re.compile(
    ARTY_START + r"(?:no,?\s*|actually,?\s*)?(?:please )?(?:change|correct|update) (?:that|it)(?: to| so it says)?\s*:?\s+(?P<new>\S.*?)[.!]?\s*$",
    re.IGNORECASE | re.DOTALL)
CHAT_ONLY_FIRST = re.compile(r"^\W*(?:ok(?:ay)?,?\s*)?(?:just |only )?(?:for|in) this (?:chat|conversation)(?: only)?\s*[,:]\s*(?P<what>\S.*?)\s*$",
                             re.IGNORECASE | re.DOTALL)
CHAT_ONLY_LAST = re.compile(r"^\W*(?P<what>\S.*?)[,;]?\s+(?:but )?(?:just |only )(?:for|in) this (?:chat|conversation)(?: only)?\W*$",
                            re.IGNORECASE | re.DOTALL)
SCOPED_TO_SOMETHING = re.compile(
    r"\b(?:in|for|on|to|with) (?:this|that|these|the current) (?:file|files|thread|chat|conversation|document|doc|project|repo|"
    r"repository|script|code|function|class|module|email|message|draft|answer|reply|essay|post|page|spreadsheet|sheet|task|"
    r"story|letter|list|branch|notebook)s?\b(?!\s*,?\s*(?:or|and) (?:in )?(?:any|every|all) other)", re.IGNORECASE)
EVERY_CHAT_SCOPE = re.compile(
    r"(?:(?<!\s)\s*,\s*|(?<!\s)\s+)?\b(?:in|for) this (?:chat|conversation) (?:or|and) (?:in )?(?:any|every|all) others?(?: ones?| chats?| conversations?)?"
    r"\s*,?\s*", re.IGNORECASE)
FROM_NOW_ON = re.compile(ARTY_START + r"(?:please )?(?:from now on|going forward|in future)", re.IGNORECASE)
MOST_LASTING_CHARS = 20_000
STATEMENT_START = re.compile(r"^(?:i|i'm|i am|my)\b", re.IGNORECASE)

WHY_HEADING = "This is what I have saved that matches what I said:\n"
WHY_CHOICES = ('\n\nSay "forget that" and I\'ll stop using it, "change that to ..." to correct it for future chats and every '
               'device, or start a message with "just for this chat," to change it here only.')
MEMORY_DOWN = "My memory store isn't answering just now, so I haven't checked or changed anything. Try again in a minute."
WHICH_ONE = ('That rests on {count} saved facts, so I can\'t tell which one to change. Say "forget that" to drop them all, '
             "or change the one you mean on the memory page.")
ALREADY_SAVED = "That's already what I have saved: {fact}"
SAVED_FOR_EVERY_CHAT = ('Saved for every chat from now on, on every device: "{fact}". You can change or remove it on the '
                        "memory page, or ask me why I think it.")
CANT_SAVE = "I can't save that one: it reads like a password or code, or like a one-off rather than something lasting."


def user_text(message: dict) -> str:
    return message_text(message).strip()


def last_reply_before(messages: list, index: int) -> str:
    return next((user_text(message) for message in reversed(messages[:index]) if message.get("role") == "assistant"), "")


def user_positions(messages: list) -> list[int]:
    return [position for position, message in enumerate(messages) if message.get("role") == "user"]


def is_why_request(text: str) -> bool:
    return bool(WHY_REQUEST.match(text or ""))


def explained_before(messages: list, index: int) -> str | None:
    earlier = [position for position in user_positions(messages) if position < index]
    if not earlier or not is_why_request(user_text(messages[earlier[-1]])):
        return None
    return last_reply_before(messages, earlier[-1]) or None


def leans_on(fact: memory_recall.Fact, reply_stems: set[str]) -> bool:
    return len(memory_recall.stems(fact.text) & reply_stems) >= MIN_SHARED_WORDS


def leaned_on(graph: dict, reply: str) -> list[memory_recall.Fact]:
    facts, reply_stems = memory_recall.graph_facts(graph), memory_recall.stems(reply)
    ranked = [facts[position] for position in memory_recall.relevant_positions(facts, reply)]
    return [fact for fact in ranked if leans_on(fact, reply_stems)][:MOST_REASONS]


def said_excerpt(config: dict, mark: str) -> str:
    if not mark:
        return ""
    for _, record in zip(range(ARCHIVE_SEARCHED), archive_records(config)):
        if mark in recall_left_out.marks_of_saved(record["user"]):
            text = " ".join(record["user"].split())
            return text if len(text) <= EXCERPT_CHARS else text[:EXCERPT_CHARS].rstrip() + "..."
    return ""


def day_words(moment: float) -> str:
    day = datetime.fromtimestamp(moment)
    return f"{day.day} {day:%B %Y}"


def source_words(config: dict, entry: dict | None, record: dict | None = None) -> str:
    if record is not None:
        excerpt = said_excerpt(config, record.get("ref", "")) if record["source"] in FROM_THE_OWNERS_WORDS else ""
        said = f', when you said: "{excerpt}"' if excerpt else ""
        return f"{memory_evidence.described(record)}{said}"
    if entry is None:
        return "saved over a week ago: I only keep where a fact came from for eight days"
    when = day_words(entry["time"])
    if entry.get("source") == memory_facts.APP_SOURCE:
        return f"added or changed {when} on a memory page"
    if entry.get("source") == memory_facts.TOOL_SOURCE:
        return f"saved {when} by my memory tool during a chat"
    excerpt = said_excerpt(config, entry["said"]) if isinstance(entry.get("said"), str) else ""
    return f'saved {when} from a chat, when you said: "{excerpt}"' if excerpt else f"saved {when} from a chat"


def fact_source(config: dict, details: dict, records: dict, fact: memory_recall.Fact) -> str:
    entry = details.get(memory_facts.learned_key(fact.entity, fact.text))
    return source_words(config, entry, memory_evidence.of(records, fact.entity, fact.text))


def why_reply(config: dict, said: str, messages: list) -> str | None:
    if not is_why_request(said):
        return None
    positions = user_positions(messages)
    explained = last_reply_before(messages, positions[-1]) if positions else ""
    if not explained:
        return None
    graph = memory_facts.memory_graph()
    if graph is None:
        return MEMORY_DOWN
    facts = leaned_on(graph, explained)
    if not facts:
        return None
    details, records = memory_facts.learned_details(), memory_evidence.loaded()
    lines = [f"- {fact.entity}: {fact.text} ({fact_source(config, details, records, fact)})" for fact in facts]
    return WHY_HEADING + "\n".join(lines) + WHY_CHOICES


def facts_explained(messages: list) -> tuple[dict, list[memory_recall.Fact]] | None:
    positions = user_positions(messages)
    explained = explained_before(messages, positions[-1]) if positions else None
    if explained is None:
        return None
    graph = memory_facts.memory_hub("read_graph", {}) or {}
    return graph, leaned_on(graph, explained)


def saved_wording(graph_entity: dict, fact: memory_recall.Fact) -> str:
    return next((saved for saved in graph_entity.get("observations") or [] if " ".join(str(saved).split()) == fact.text), fact.text)


def stored_pairs(graph: dict, facts: list[memory_recall.Fact]) -> list[tuple[str, str]]:
    entities = {entity.get("name"): entity for entity in graph.get("entities") or [] if isinstance(entity, dict)}
    return [(fact.entity, saved_wording(entities.get(fact.entity) or {}, fact)) for fact in facts]


def delete_facts(pairs: list[tuple[str, str]], corrected: bool = False) -> recall_left_out.Outcome:
    grouped: dict[str, list[str]] = {}
    for entity, fact in pairs:
        grouped.setdefault(entity, []).append(fact)
    memory_facts.memory_hub("delete_observations",
                            {"deletions": [{"entityName": entity, "observations": facts} for entity, facts in grouped.items()]})
    return memory_facts.drop_forgotten(pairs, corrected)


def forget_that_reply(said: str, messages: list) -> str | None:
    if not FORGET_THAT.match(said or ""):
        return None
    with memory_facts.edits_lock:
        memory_facts.finish_edits(memory_facts.memory_hub)
        explained = facts_explained(messages)
        if explained is None:
            return None
        graph, facts = explained
        if not facts:
            return None
        pairs = stored_pairs(graph, facts)
        marks = memory_evidence.file_marks(pairs)
        outcome = delete_facts(pairs)
        memory_facts.forget_in_history(pairs)
        memory_facts.keep_version(memory_versions.FORGET_SOURCE)
    log.info("forgot %d fact(s) after explaining where they came from", len(pairs))
    listed = "\n".join(f"- {entity}: {fact}{marks[entity, fact]}" for entity, fact in pairs)
    return memory_facts.forgotten_reply("Done, I won't use these any more, in this chat or any other:", listed, outcome)


def is_savable(fact: str) -> bool:
    return not (memory_facts.SECRET_PATTERN.search(fact) or memory_facts.NOT_A_FACT.search(fact) or memory_facts.is_one_off(fact))


def change_that_reply(said: str, messages: list) -> str | None:
    match = CHANGE_THAT.match(said or "")
    if not match:
        return None
    with memory_facts.edits_lock:
        explained = facts_explained(messages)
        if explained is None:
            return None
        graph, facts = explained
        if not facts:
            return None
        if len(facts) > 1:
            return WHICH_ONE.format(count=len(facts))
        new = memory_facts.as_fact(match.group("new"))
        if not is_savable(new):
            return CANT_SAVE
        entity, old = stored_pairs(graph, facts)[0]
        mark = memory_evidence.file_marks([(entity, old)])[entity, old]
        if new == old:
            return ALREADY_SAVED.format(fact=new)
        memory_facts.memory_hub("add_observations", {"observations": [{"entityName": entity, "contents": [new]}]})
        outcome = delete_facts([(entity, old)], corrected=True)
        memory_facts.note_learned(entity, new, said_mark=recall_left_out.message_mark(said))
        memory_evidence.note([(entity, new)], memory_evidence.OWNER_SAID, ref=recall_left_out.message_mark(said))
        memory_facts.keep_version(memory_versions.CHAT_SOURCE)
    log.info("changed a fact on request after explaining where it came from")
    partly = "" if outcome.applied else f"\n\n{memory_facts.PARTLY_FORGOTTEN}"
    return (f"Done. From now on, in every chat and on every device, I'll go by: {new}\nI've stopped using: {old}{mark}{partly}"
            f"\n\n{memory_facts.HISTORY_NOTE}")


def lasting_fact(what: str) -> str:
    return memory_facts.as_fact(what) if STATEMENT_START.match(what) else f"Wants this from now on: {what}"


def wanted_from_now_on(said: str) -> str:
    match = FROM_NOW_ON.match(said or "")
    if not match or "?" in said[match.end():]:
        return ""
    what = said[match.end():].strip()
    what = what[1:].lstrip() if what[:1] in (",", ":") else what
    return (what[:-1] if what[-1:] in (".", "!") else what).strip(" ,")


def is_scoped_instruction(said: str) -> bool:
    return bool(SCOPED_TO_SOMETHING.search(wanted_from_now_on(said)))


def lasting_to_save(said: str) -> str:
    said = EVERY_CHAT_SCOPE.sub(" ", said or "")
    what = wanted_from_now_on(said)
    if not what or len(what) > MOST_LASTING_CHARS or is_scoped_instruction(said) or memory_facts.SECRET_PATTERN.search(said) or memory_facts.is_one_off(said):
        return ""
    fact = lasting_fact(what)
    return fact if is_savable(fact) else ""


def save_lasting(said: str) -> str:
    fact = lasting_to_save(said)
    if not fact:
        return ""
    try:
        memory_facts.save_facts([{"about": USER_NAME, "fact": fact}], recall_left_out.message_mark(said), memory_evidence.OWNER_SAID)
    except (urllib.error.URLError, TimeoutError) as error:
        log.warning("couldn't save a lasting preference: %s", error)
        return ""
    log.info("saved a lasting preference the user asked for")
    return fact


def saved_earlier_in_the_turn(said: str) -> str:
    fact = lasting_to_save(said)
    return fact if fact and memory_facts.stored_among([(USER_NAME, fact)]) else ""


def saved_note(fact: str) -> str:
    return SAVED_FOR_EVERY_CHAT.format(fact=fact)


def memory_reply(config: dict, said: str, messages: list) -> str | None:
    try:
        return why_reply(config, said, messages) or forget_that_reply(said, messages) or change_that_reply(said, messages)
    except (urllib.error.URLError, TimeoutError) as error:
        log.warning("a memory request couldn't reach the memory store: %s", error)
        return MEMORY_DOWN


def chat_only_words(text: str) -> str:
    match = CHAT_ONLY_FIRST.match(text or "") or CHAT_ONLY_LAST.match(text or "")
    return match.group("what").strip() if match else ""


def is_chat_only(text: str) -> bool:
    return bool(chat_only_words(text))


def is_for_now_only(text: str) -> bool:
    return is_chat_only(text) or is_scoped_instruction(text) or memory_facts.is_one_off(text)


def chat_view(messages: list) -> tuple[frozenset, list[str]]:
    notes, explained = [], []
    for position in user_positions(messages):
        said = user_text(messages[position])
        words = chat_only_words(said)
        if not words or passed_on.is_quoted(said):
            continue
        notes.append(words)
        reply = explained_before(messages, position)
        if reply:
            explained.append(reply)
    if not explained:
        return frozenset(), notes
    graph = memory_facts.memory_graph()
    if graph is None:
        return frozenset(), notes
    return frozenset((fact.entity, fact.text) for reply in explained for fact in leaned_on(graph, reply)), notes


def turn_config(config: dict, messages: list) -> dict:
    if "own_memories" in config:
        return config
    hidden, notes = chat_view(messages)
    if not hidden and not notes:
        return config
    return {**config, MEMORY_LEFT_OUT: hidden, CHAT_ONLY_NOTES: notes}


def chat_only_lines(config: dict) -> str:
    notes = config.get(CHAT_ONLY_NOTES) or []
    return CHAT_ONLY_HEADING + "\n".join(f"- {note}" for note in notes) if notes else ""
