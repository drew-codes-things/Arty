import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field

import memory_evidence
import memory_facts
import memory_versions
from connections import USER_NAME
from memory_edits import DEFAULT_TYPE, MAX_FACT_CHARS, MAX_NAME_CHARS, NO_SECRETS, has_hidden_characters
from memory_facts import SECRET_PATTERN
from memory_versions import STORE_TROUBLE, fingerprint, folded, identity, wording

log = logging.getLogger("brain")

HEADING_MARK = "## "
FACT_MARK = "- "
HEADING_LINE = re.compile(r"##(?!#)(?:\s+(?P<name>.*))?")
FACT_LINE = re.compile(r"-(?:\s+(?P<fact>.*))?")
PERSON_TYPE = "person"
MAX_TEXT_CHARS = 200_000
MAX_LINES = 10_000
MOST_LINE_PROBLEMS = 20
MAX_BODY_BYTES = 1024 * 1024
UNREADABLE_LINE = "can't be read: start a name with \"## \" and each fact under it with \"- \""
EMPTY_NAME = "the name after \"## \" is empty"
EMPTY_FACT = "the fact after \"- \" is empty; write it or remove the line"
FACT_WITHOUT_NAME = "this fact has no \"## name\" line above it"
HIDDEN_CHARACTERS = "has characters that can't be saved"
NAME_TOO_LONG = f"the name can be at most {MAX_NAME_CHARS} characters"
FACT_TOO_LONG = f"the fact can be at most {MAX_FACT_CHARS} characters"
BROKEN_TAG = ("the part in [ ] at the end can't be read: leave it as Arty wrote it, with only the last word changed to sure, "
              "fairly sure or unsure, or remove it")
STALE = ("Arty's memory changed since this text was opened, so nothing was saved. Here is the latest text: "
         "make your change again on it.")
MEMORY_DOWN = "Arty's memory store isn't answering; nothing was changed. Try again in a minute."
PARTLY_SAVED = ("Arty's memory store failed part way and the change couldn't be undone. Arty finishes it the next time the "
                "memory text is opened once the store answers again.")
SKIPPED_FORGOTTEN = "Facts you asked Arty to forget were left out of the rollback."
LARGE_DELETE = ("This removes {removing} of the {facts} facts Arty remembers. Send it again with confirm_large_delete to save "
                "it; it can be rolled back from the history.")
VERSIONS_TROUBLE = "Arty couldn't read its memory history just now; try again in a minute."
NO_SUCH_VERSION = f"that version isn't kept (Arty keeps the last {memory_versions.KEPT_VERSIONS} versions)"
NOT_FOUND = 404, {"error": {"message": "not found"}}


class Unreadable(Exception):
    def __init__(self, problems: list[dict]):
        first = problems[0]
        more = f" ({len(problems) - 1} more line(s) too)" if len(problems) > 1 else ""
        super().__init__(f"Line {first['line']}: {first['problem']}{more}. Nothing was saved.")
        self.problems = problems


@dataclass
class Reading:
    known_names: set[str]
    known_facts: set[str]
    unchanged_lines: set[str] = field(default_factory=set)
    stored_counts: Counter = field(default_factory=Counter)
    entities: list[dict] = field(default_factory=list)
    names_at: dict[str, int] = field(default_factory=dict)
    facts_at: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    problems: list[dict] = field(default_factory=list)
    confidences: dict[tuple[str, str], str] = field(default_factory=dict)

    def refuse(self, number: int, problem: str) -> None:
        if len(self.problems) < MOST_LINE_PROBLEMS:
            self.problems.append({"line": number, "problem": problem})


def rendered(snapshot: list[dict], records: dict | None = None) -> str:
    evidence = memory_evidence.loaded() if records is None else records
    sections = ["\n".join([HEADING_MARK + folded(entity["name"]),
                           *(FACT_MARK + folded(fact) + memory_evidence.tag_of(evidence, entity["name"], fact)
                             for fact in entity["facts"] if folded(fact))]) for entity in snapshot]
    return "".join(section + "\n\n" for section in sections)[:-1] if sections else ""


def new_name_problem(name: str) -> str | None:
    if len(name) > MAX_NAME_CHARS:
        return NAME_TOO_LONG
    return NO_SECRETS if SECRET_PATTERN.search(name) else None


def new_fact_problem(fact: str) -> str | None:
    if len(fact) > MAX_FACT_CHARS:
        return FACT_TOO_LONG
    return NO_SECRETS if SECRET_PATTERN.search(fact) else None


def heading_problem(reading: Reading, name: str) -> str | None:
    if not name:
        return EMPTY_NAME
    if name not in reading.known_names and (problem := new_name_problem(name)):
        return problem
    key = name.casefold()
    return f"repeats the name {name} from line {reading.names_at[key]}" if key in reading.names_at else None


def read_heading(reading: Reading, number: int, name: str) -> None:
    if (problem := heading_problem(reading, name)) is not None:
        reading.refuse(number, problem)
    else:
        reading.names_at[name.casefold()] = number
    reading.entities.append({"name": name, "facts": []})


def read_fact(reading: Reading, number: int, written_fact: str) -> None:
    if not reading.entities:
        return reading.refuse(number, FACT_WITHOUT_NAME)
    fact, confidence = (written_fact, None) if written_fact in reading.known_facts else memory_evidence.split_tag(written_fact)
    if not fact:
        return reading.refuse(number, EMPTY_FACT)
    if fact not in reading.known_facts and memory_evidence.looks_like_a_broken_tag(fact):
        return reading.refuse(number, BROKEN_TAG)
    if fact not in reading.known_facts and (problem := new_fact_problem(fact)):
        return reading.refuse(number, problem)
    entity = reading.entities[-1]
    seen = reading.facts_at.setdefault((entity["name"].casefold(), fact.casefold()), [])
    if seen and len(seen) >= reading.stored_counts[fact.casefold()]:
        return reading.refuse(number, f"repeats a fact from line {seen[0]}")
    seen.append(number)
    entity["facts"].append(fact)
    if confidence is not None:
        reading.confidences[(entity["name"].casefold(), fact.casefold())] = confidence
    return None


def read_line(reading: Reading, number: int, line: str) -> None:
    if has_hidden_characters(line) and line.strip() not in reading.unchanged_lines:
        return reading.refuse(number, HIDDEN_CHARACTERS)
    stripped = line.strip()
    if not stripped:
        return None
    if (heading := HEADING_LINE.fullmatch(stripped)) is not None:
        return read_heading(reading, number, folded(heading.group("name") or ""))
    if (fact := FACT_LINE.fullmatch(stripped)) is not None:
        return read_fact(reading, number, folded(fact.group("fact") or ""))
    return reading.refuse(number, UNREADABLE_LINE)


def text_lines(text: str) -> list[str]:
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]


def reading_of(text: str, current: list[dict], records: dict | None = None) -> Reading:
    reading = Reading({folded(entity["name"]) for entity in current},
                      {folded(fact) for entity in current for fact in entity["facts"]},
                      {line.strip() for line in rendered(current, records).split("\n")} - {""},
                      Counter(wording(fact) for entity in current for fact in entity["facts"]))
    for number, line in enumerate(text_lines(text), start=1):
        read_line(reading, number, line)
    if reading.problems:
        raise Unreadable(reading.problems)
    return reading


def parsed(text: str, current: list[dict]) -> list[dict]:
    return reading_of(text, current).entities


def stored_name(name: str, current: list[dict]) -> str:
    return next((entity["name"] for entity in current if folded(entity["name"]) == name), name)


def stored_facts_for(facts: list[str], kept: dict | None) -> list[str]:
    unused = list(kept["facts"]) if kept else []
    chosen = []
    for fact in facts:
        match = next((position for position, saved in enumerate(unused) if folded(saved) == fact), None)
        chosen.append(fact if match is None else unused.pop(match))
    return chosen


def new_entity_type(name: str) -> str:
    return PERSON_TYPE if name.casefold() == USER_NAME.casefold() else DEFAULT_TYPE


def shared_facts(facts: list[str], entity: dict) -> int:
    return len({fact.casefold() for fact in facts} & {wording(fact) for fact in entity["facts"]})


def renamed_from(name: str, facts: list[str], unclaimed: list[dict]) -> dict | None:
    same_but_case = next((entity for entity in unclaimed if folded(entity["name"]).casefold() == name.casefold()), None)
    if same_but_case is not None:
        return same_but_case
    closest = max(unclaimed, key=lambda entity: shared_facts(facts, entity), default=None)
    return closest if closest is not None and shared_facts(facts, closest) else None


def planned(entities: list[dict], current: list[dict]) -> tuple[list[dict], dict[str, str]]:
    by_name = {entity["name"]: entity for entity in current}
    staying = {stored_name(entity["name"], current) for entity in entities}
    unclaimed = [entity for entity in current if entity["name"] not in staying]
    target, renames = [], {}
    for entity in entities:
        name = stored_name(entity["name"], current)
        kept = by_name.get(name)
        if kept is None and (kept := renamed_from(name, entity["facts"], unclaimed)) is not None:
            unclaimed.remove(kept)
            renames[kept["name"]] = name
        target.append({"name": name, "type": kept["type"] if kept else new_entity_type(name),
                       "facts": stored_facts_for(entity["facts"], kept)})
    return target, renames


def target_of(entities: list[dict], current: list[dict]) -> list[dict]:
    return planned(entities, current)[0]


def relations_of(graph) -> list[dict]:
    relations = graph.get("relations") if isinstance(graph, dict) else None
    return [{"from": relation["from"], "to": relation["to"], "relationType": relation["relationType"]}
            for relation in relations or [] if isinstance(relation, dict)
            and all(isinstance(relation.get(key), str) for key in ("from", "to", "relationType"))]


def current_graph(call) -> tuple[list[dict], list[dict]]:
    graph = call("read_graph", {})
    return memory_versions.snapshot_of(graph), relations_of(graph)


@dataclass
class Changes:
    removed_facts: list[dict] = field(default_factory=list)
    removed_names: list[str] = field(default_factory=list)
    made: list[dict] = field(default_factory=list)
    added_facts: list[dict] = field(default_factory=list)
    relations_made: list[dict] = field(default_factory=list)
    relations_before: list[dict] = field(default_factory=list)

    def calls(self) -> list[tuple[str, dict]]:
        steps = [("delete_observations", {"deletions": self.removed_facts}), ("delete_entities", {"entityNames": self.removed_names}),
                 ("create_entities", {"entities": self.made}), ("add_observations", {"observations": self.added_facts}),
                 ("create_relations", {"relations": self.relations_made})]
        return [(route, body) for route, body in steps if next(iter(body.values()))]


def common_start(staying: list[str], wanted: list[str]) -> int:
    length = 0
    while length < min(len(staying), len(wanted)) and staying[length] == wanted[length]:
        length += 1
    return length


def fact_changes(stored: list[str], wanted: list[str]) -> tuple[list[str], list[str]]:
    wanted_facts = set(wanted)
    gone = [fact for fact in stored if fact not in wanted_facts and folded(fact)]
    staying = [fact for fact in stored if fact in wanted_facts]
    start = common_start(staying, wanted)
    return gone + staying[start:], wanted[start:]


def moved_relations(relations: list[dict], moved: dict[str, str], names: set[str]) -> list[dict]:
    renamed = [{**relation, "from": moved.get(relation["from"], relation["from"]), "to": moved.get(relation["to"], relation["to"])}
               for relation in relations if relation["from"] in moved or relation["to"] in moved]
    return [relation for relation in renamed if relation["from"] in names and relation["to"] in names]


def changes_between(current: list[dict], target: list[dict], renames: dict[str, str] | None = None,
                    relations: list[dict] = ()) -> Changes:
    changes = Changes()
    by_name = {entity["name"]: entity for entity in current}
    wanted = {entity["name"] for entity in target}
    moved = dict(renames or {})
    changes.removed_names = [entity["name"] for entity in current if entity["name"] not in wanted]
    for entity in target:
        kept = by_name.get(entity["name"])
        if kept is None or kept["type"] != entity["type"]:
            if kept is not None:
                changes.removed_names.append(entity["name"])
                moved[entity["name"]] = entity["name"]
            changes.made.append({"name": entity["name"], "entityType": entity["type"], "observations": list(entity["facts"])})
            continue
        gone, new = fact_changes(kept["facts"], entity["facts"])
        if gone:
            changes.removed_facts.append({"entityName": entity["name"], "observations": gone})
        if new:
            changes.added_facts.append({"entityName": entity["name"], "contents": new})
    changes.relations_made = moved_relations(list(relations), moved, wanted)
    changes.relations_before = [relation for relation in relations if relation["from"] in moved or relation["to"] in moved]
    return changes


def run_calls(call, calls: list[tuple[str, dict]]) -> None:
    for route, body in calls:
        call(route, body)


def put_back(call, before: list[dict], relations_before: list[dict]) -> bool:
    try:
        run_calls(call, changes_between(memory_versions.current_snapshot(call), before).calls())
        if relations_before:
            call("create_relations", {"relations": relations_before})
    except STORE_TROUBLE as error:
        log.error("memory: couldn't undo a half-made text change: %s", error)
        return False
    return True


def pairs(snapshot: list[dict]) -> dict[tuple[str, str], tuple[str, str]]:
    return {(entity["name"], folded(fact)): (entity["name"], fact) for entity in snapshot for fact in entity["facts"]}


def by_wording(snapshot: list[dict]) -> dict[str, tuple[str, str]]:
    return {folded(fact).casefold(): (entity["name"], fact) for entity in snapshot for fact in entity["facts"]}


def note_learning(before: list[dict], after: list[dict]) -> list:
    old, new = by_wording(before), by_wording(after)
    added = [new[key] for key in new.keys() - old.keys()]
    for about, fact in added:
        memory_facts.note_learned(about, fact, source=memory_facts.APP_SOURCE)
    removed = [old[key] for key in old.keys() - new.keys()]
    corrected = [pair for pair in removed if any(memory_facts.is_new_version(pair, change) for change in added)]
    forgotten = [pair for pair in removed if pair not in corrected]
    outcomes = [memory_facts.drop_forgotten(corrected, corrected=True)] if corrected else []
    return outcomes + ([memory_facts.drop_forgotten(forgotten)] if forgotten else [])


def changed_to(call, before: list[dict], target: list[dict], changes: Changes) -> list[dict]:
    try:
        run_calls(call, changes.calls())
    except STORE_TROUBLE as error:
        log.warning("memory: a text change failed part way: %s", error)
        if put_back(call, before, changes.relations_before):
            memory_versions.end_change()
            raise
        raise PartlySaved() from error
    try:
        return memory_versions.current_snapshot(call)
    except STORE_TROUBLE as error:
        log.warning("memory: couldn't read the memory back after a text change: %s", error)
        return target


class PartlySaved(Exception):
    pass


def answer_for(after: list[dict], before: list[dict], version: dict | None, outcomes: list) -> dict:
    old, new = pairs(before).keys(), pairs(after).keys()
    answer = {"text": rendered(after), "version": fingerprint(after), "changed": fingerprint(after) != fingerprint(before),
              "added": len(new - old), "removed": len(old - new), "saved_version": version["id"] if version else None}
    return memory_facts.with_outcome(answer, outcomes)


def stale(current: list[dict]) -> tuple[int, dict]:
    return 409, {"error": {"message": STALE}, "text": rendered(current), "version": fingerprint(current)}


def facts_gone(before: list[dict], after: list[dict]) -> list[tuple[str, str]]:
    staying = {(entity["name"], fact) for entity in after for fact in entity["facts"]}
    return [(entity["name"], fact) for entity in before for fact in entity["facts"] if (entity["name"], fact) not in staying]


def finished(after: list[dict], before: list[dict], source: str, details: dict | None,
             taken_at: float | None = None) -> tuple[dict | None, list]:
    try:
        version = memory_versions.saved(after, source, before=before, details=details or None)
    except OSError as error:
        log.warning("memory: couldn't keep a version of a %s change: %s", source, error)
        version = None
    memory_evidence.synced(after, taken_at)
    memory_facts.note_gone(facts_gone(before, after))
    outcomes = [] if source == memory_versions.IMPORT_SOURCE else note_learning(before, after)
    memory_versions.end_change()
    log.info("memory: %s change saved as version %s", source, version["id"] if version else "none")
    return version, outcomes


def made_change(call, current: list[dict], target: list[dict], source: str, details: dict | None = None,
                renames: dict[str, str] | None = None, relations: list[dict] = (), on_saved=None) -> tuple[int, dict]:
    if fingerprint(target) == fingerprint(current):
        answer = answer_for(current, current, None, [])
        return 200, with_evidence_changes(answer, on_saved, current) if on_saved else answer
    changes = changes_between(current, target, renames, relations)
    try:
        memory_versions.begin_change(source, details or {}, current, changes.calls())
    except OSError as error:
        return history_trouble(error)
    taken_at = time.time()
    after = changed_to(call, current, target, changes)
    evidence_changes = on_saved(after) if on_saved else 0
    version, outcomes = finished(after, current, source, details, taken_at)
    answer = answer_for(after, current, version, outcomes)
    return 200, {**answer, "evidence_changed": evidence_changes} if evidence_changes else answer


def with_evidence_changes(answer: dict, on_saved, snapshot: list[dict]) -> dict:
    evidence_changes = on_saved(snapshot)
    if not evidence_changes:
        return answer
    return {**answer, "text": rendered(snapshot), "evidence_changed": evidence_changes}


def stored_pair(snapshot: list[dict], name: str, fact: str) -> tuple[str, str] | None:
    wanted = identity(name, fact)
    return next(((entity["name"], saved) for entity in snapshot for saved in entity["facts"]
                 if identity(entity["name"], saved) == wanted), None)


def moved_evidence(records: dict, before: list[dict], staying: set[tuple[str, str]], fact: str) -> dict | None:
    return next((record for entity in before for saved in entity["facts"]
                 if wording(saved) == wording(fact) and identity(entity["name"], saved) not in staying
                 and (record := memory_evidence.of(records, entity["name"], saved))), None)


def note_written_by_hand(before: list[dict], after: list[dict]) -> None:
    records = memory_evidence.loaded()
    had, staying = ({identity(entity["name"], fact) for entity in snapshot for fact in entity["facts"]} for snapshot in (before, after))
    for entity in after:
        for fact in entity["facts"]:
            if identity(entity["name"], fact) in had or memory_evidence.of(records, entity["name"], fact) or not folded(fact):
                continue
            moved = moved_evidence(records, before, staying, fact)
            if moved is not None:
                memory_evidence.keep(entity["name"], fact, moved)
            else:
                memory_evidence.note([(entity["name"], fact)], memory_evidence.OWNER_WROTE)


def changed_confidence(records: dict, pair: tuple[str, str], confidence: str) -> bool:
    record = memory_evidence.of(records, *pair)
    if confidence == memory_evidence.HIGH and (record is None or record["confidence"] != memory_evidence.HIGH):
        memory_evidence.note([pair], memory_evidence.OWNER_CONFIRMED)
        return True
    if record is not None and memory_evidence.rank(record) > memory_evidence.CONFIDENCE_RANK[confidence]:
        memory_evidence.lowered(*pair, confidence)
        return True
    return False


def note_confidences(after: list[dict], confidences: dict[tuple[str, str], str]) -> int:
    records = memory_evidence.loaded()
    pairs = [(stored_pair(after, name, fact), confidence) for (name, fact), confidence in confidences.items()]
    return sum(changed_confidence(records, pair, confidence) for pair, confidence in pairs if pair is not None)


def text_evidence(before: list[dict], renames: dict[str, str], confidences: dict[tuple[str, str], str]):
    def on_saved(after: list[dict]) -> int:
        memory_evidence.renamed(renames, before)
        note_written_by_hand(before, after)
        return note_confidences(after, confidences)
    return on_saved


def finish_pending(call) -> None:
    with memory_facts.edits_lock:
        change = memory_versions.pending_change()
        if change is None:
            return
        log.warning("memory: finishing a %s change that stopped part way", change["source"])
        run_calls(call, [(route, body) for route, body in change["calls"]])
        taken_at = time.time()
        finished(memory_versions.current_snapshot(call), change["before"], change["source"], change["details"], taken_at)


def finish_pending_at_start(call) -> None:
    try:
        finish_pending(call)
    except STORE_TROUBLE as error:
        log.warning("memory: an unfinished memory change waits for the store: %s", error)


def removed_count(current: list[dict], target: list[dict]) -> int:
    return len(set(by_wording(current)) - set(by_wording(target)) - {""})


def is_large_delete(current: list[dict], target: list[dict]) -> bool:
    facts = len(set(by_wording(current)) - {""})
    return facts > 0 and removed_count(current, target) * 2 > facts


def confirm_large_delete(current: list[dict], target: list[dict]) -> tuple[int, dict]:
    removing, facts = removed_count(current, target), len(set(by_wording(current)) - {""})
    return 409, {"error": {"message": LARGE_DELETE.format(removing=removing, facts=facts)}, "confirm_large_delete": removing,
                 "facts": facts}


def text_and_version(body) -> tuple[str, str]:
    if not isinstance(body, dict) or not isinstance(body.get("text"), str):
        raise ValueError("send {\"text\": the memory text, \"version\": the version it was opened at}")
    if not isinstance(body.get("version"), str) or not body["version"]:
        raise ValueError("version is required: send the version you got with the text, so a change made meanwhile isn't lost")
    if len(body["text"]) > MAX_TEXT_CHARS:
        raise ValueError(f"the memory text can be at most {MAX_TEXT_CHARS} characters")
    if body["text"].count("\n") >= MAX_LINES:
        raise ValueError(f"the memory text can be at most {MAX_LINES} lines")
    return body["text"], body["version"]


def bad_request(message: str, **extra) -> tuple[int, dict]:
    return 400, {"error": {"message": message, **extra}}


def opened(call) -> tuple[int, dict]:
    finish_pending(call)
    current = memory_versions.current_snapshot(call)
    try:
        memory_versions.seen(current)
    except OSError as error:
        log.warning("memory: couldn't start the memory history: %s", error)
    return 200, {"text": rendered(current), "version": fingerprint(current), "names": len(current),
                 "facts": memory_versions.fact_count(current), "kept_versions": memory_versions.KEPT_VERSIONS}


def saved_text(call, body) -> tuple[int, dict]:
    try:
        text, version = text_and_version(body)
    except ValueError as error:
        return bad_request(str(error))
    with memory_facts.edits_lock, memory_facts.extraction_paused():
        finish_pending(call)
        current, relations = current_graph(call)
        if version != fingerprint(current):
            return stale(current)
        try:
            reading = reading_of(text, current)
        except Unreadable as error:
            return bad_request(str(error), lines=error.problems)
        target, renames = planned(reading.entities, current)
        if is_large_delete(current, target) and body.get("confirm_large_delete") is not True:
            return confirm_large_delete(current, target)
        details = {"renamed": [[old, new] for old, new in renames.items()]} if renames else None
        return made_change(call, current, target, memory_versions.TEXT_SOURCE, details, renames=renames, relations=relations,
                           on_saved=text_evidence(current, renames, reading.confidences))


def version_number(text: str) -> int | None:
    return int(text) if text.isdigit() and len(text) < 10 else None


def kept_version(text: str) -> dict | None:
    number = version_number(text)
    return memory_versions.one(number) if number is not None else None


def shown_version(text: str) -> tuple[int, dict]:
    try:
        version = kept_version(text)
    except OSError as error:
        return history_trouble(error)
    if version is None:
        return 404, {"error": {"message": NO_SUCH_VERSION}}
    return 200, {"version": memory_versions.summary(version), "text": rendered(version["entities"])}


def rolled_back(call, text: str, body) -> tuple[int, dict]:
    version = kept_version(text)
    if version is None:
        return 404, {"error": {"message": NO_SUCH_VERSION}}
    expected = body.get("version") if isinstance(body, dict) else None
    if expected is not None and not isinstance(expected, str):
        return bad_request("version must be text")
    with memory_facts.edits_lock, memory_facts.extraction_paused():
        finish_pending(call)
        current, relations = current_graph(call)
        if expected and expected != fingerprint(current):
            return stale(current)
        skipped = forgotten_in(version["entities"], current)
        target = without_pairs(version["entities"], skipped)
        status, answer = made_change(call, current, target, memory_versions.ROLLBACK_SOURCE, {"rolled_back_to": version["id"]},
                                     relations=relations)
        return status, with_skipped(answer, skipped) if status == 200 else answer


def forgotten_in(target: list[dict], current: list[dict]) -> list[tuple[str, str]]:
    is_forgotten = memory_versions.forgotten_check()
    having = {identity(entity["name"], fact) for entity in current for fact in entity["facts"]}
    return [(entity["name"], fact) for entity in target for fact in entity["facts"]
            if identity(entity["name"], fact) not in having and is_forgotten(entity["name"], fact)]


def without_pairs(entities: list[dict], pairs_left_out: list[tuple[str, str]]) -> list[dict]:
    leaving = set(pairs_left_out)
    return [{**entity, "facts": [fact for fact in entity["facts"] if (entity["name"], fact) not in leaving]} for entity in entities]


def with_skipped(answer: dict, skipped: list[tuple[str, str]]) -> dict:
    if not skipped:
        return answer
    warning = " ".join(part for part in (answer.get("warning"), SKIPPED_FORGOTTEN) if part)
    return {**answer, "skipped_forgotten": len(skipped), "skipped_names": sorted({name for name, _ in skipped}), "warning": warning}


def history_trouble(error: OSError) -> tuple[int, dict]:
    log.warning("memory: couldn't read the memory history: %s", error)
    return 503, {"error": {"message": VERSIONS_TROUBLE}}


def history() -> tuple[int, dict]:
    try:
        return 200, {"versions": memory_versions.listed(), "kept": memory_versions.KEPT_VERSIONS}
    except OSError as error:
        return history_trouble(error)


def routed(method: str, rest: list[str], body, call) -> tuple[int, dict] | None:
    if rest == ["text"]:
        return opened(call) if method == "GET" else saved_text(call, body) if method == "PUT" else None
    if method == "GET" and rest == ["versions"]:
        return history()
    if method == "GET" and len(rest) == 2 and rest[0] == "versions":
        return shown_version(rest[1])
    if method == "POST" and len(rest) == 3 and rest[0] == "versions" and rest[2] == "rollback":
        return rolled_back(call, rest[1], body)
    return None


def answer(method: str, rest: list[str], body, call) -> tuple[int, dict]:
    try:
        found = routed(method, rest, body, call)
    except PartlySaved:
        return 503, {"error": {"message": PARTLY_SAVED}}
    except STORE_TROUBLE as error:
        log.warning("memory: the memory store failed a text request: %s", error)
        return 503, {"error": {"message": MEMORY_DOWN}}
    return NOT_FOUND if found is None else found
