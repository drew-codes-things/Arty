import json
import logging
import os
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import look_alikes
import memory_recall
import memory_versions
import tryout_places
from memory_versions import folded, identity, name_key

log = logging.getLogger("brain")

EVIDENCE_FILE_SETTING = "MEMORY_EVIDENCE_FILE"
LIVE_EVIDENCE_FILE = "/srv/ai/brain/state/memory-evidence.json"
MOST_RECORDS = 20000
MOST_RETIRED = 5000
REF_CHARS = 120
KEY_JOIN = "\n"

OWNER_SAID = "owner_said"
OWNER_WROTE = "owner_wrote"
OWNER_CONFIRMED = "owner_confirmed"
INFERRED = "inferred"
TOOL = "tool"
WEB = "web"
DOCUMENT = "document"
OTHER_PERSON = "other_person"
IMPORTED = "imported"
HIGH = "high"
MEDIUM = "medium"
LOW = "low"
OWNER_SOURCES = frozenset({OWNER_SAID, OWNER_WROTE, OWNER_CONFIRMED})
SOURCE_CONFIDENCE = {OWNER_SAID: HIGH, OWNER_WROTE: HIGH, OWNER_CONFIRMED: HIGH, INFERRED: MEDIUM, TOOL: LOW, WEB: LOW,
                     DOCUMENT: LOW, OTHER_PERSON: LOW, IMPORTED: LOW}
CONFIDENCE_RANK = {LOW: 0, MEDIUM: 1, HIGH: 2}
SOURCE_WORDS = {OWNER_SAID: "you said", OWNER_WROTE: "you wrote", OWNER_CONFIRMED: "you confirmed", INFERRED: "I worked it out",
                TOOL: "from a tool", WEB: "from a web page", DOCUMENT: "from a document", OTHER_PERSON: "from someone else",
                IMPORTED: "from an imported file"}
HEARD_WORDS = {OWNER_SAID: "you said", OWNER_WROTE: "you wrote", OWNER_CONFIRMED: "you said", INFERRED: "you mentioned",
               TOOL: "a tool said", WEB: "a web page said", DOCUMENT: "a document said", OTHER_PERSON: "someone else said",
               IMPORTED: "an imported file said"}
FROM_A_FILE = f" ({SOURCE_WORDS[IMPORTED]})"
CONFIDENCE_WORDS = {HIGH: "sure", MEDIUM: "fairly sure", LOW: "unsure"}
CONFIDENCE_OF_WORDS = {words: confidence for confidence, words in CONFIDENCE_WORDS.items()}
TAG = re.compile(rf"\s+\[(?P<source>{'|'.join(SOURCE_WORDS.values())}), (?P<day>\d{{1,2}} [a-z]{{3}} \d{{4}}), "
                 r"(?P<confidence>sure|fairly sure|unsure)\]\s*$", re.IGNORECASE | re.ASCII)


def spelled(words: str) -> str:
    return r"(?<!\w)" + r"\W+".join(re.findall(r"\w+", words.lower())) + r"(?!\w)"


ANY_SOURCE = "(?:" + "|".join(spelled(words) for words in SOURCE_WORDS.values()) + ")"
ANY_CONFIDENCE = "(?:" + "|".join(spelled(words) for words in ("fairly sure", "unsure", "sure")) + ")"
ANY_DAY = r"(?:\d{1,2}\W*[^\W\d_]{3,9}\W*\d{4}|\d{4}\W\d{1,2}\W\d{1,2}|\d{1,2}\W\d{1,2}\W\d{4})"
TAG_SIGNALS = tuple(re.compile(signal) for signal in (ANY_SOURCE, ANY_DAY, ANY_CONFIDENCE))
FEWEST_SIGNALS = 2
MOST_TAG_LAYERS = 5
ANY_OPENER = re.compile(r"[\[(]")
IN_BRACKETS = re.compile(r"\[(?P<inner>[^\[\]]*)\]|\((?P<round>[^()]*)\)")
ENDS_IN_CONFIDENCE = re.compile(rf"(?:^|[,;:|/-])\s*{ANY_CONFIDENCE}\W*$")
UNCLOSED_TAG = re.compile(rf"[\[(][^\w\[(]*{ANY_SOURCE}\W+{ANY_DAY}\W+{ANY_CONFIDENCE}")
SENTENCE_MARKS = frozenset(".,;:!?\u3002\u3001")
WEB_TOOL_WORDS = ("web", "fetch", "browser", "page", "price", "youtube", "linkedin", "research__git")
DOCUMENT_TOOL_WORDS = ("file", "document", "attach", "spreadsheet", "library", "nextcloud", "clipboard", "image_text",
                       "gmail", "email", "note_search")
_lock = threading.Lock()


def evidence_file() -> Path:
    return tryout_places.place(Path(os.environ.get(EVIDENCE_FILE_SETTING) or LIVE_EVIDENCE_FILE))


def key(name: str, fact: str) -> str:
    return KEY_JOIN.join(identity(name, fact))


def confidence_of(source: str) -> str:
    return SOURCE_CONFIDENCE.get(source, LOW)


def made(source: str, ref: str = "", tool: str = "", now: float | None = None) -> dict:
    if source not in SOURCE_CONFIDENCE:
        raise ValueError(f"unknown memory evidence source: {source}")
    record = {"source": source, "confidence": confidence_of(source), "time": now or time.time()}
    if ref:
        record["ref"] = str(ref)[:REF_CHARS]
    if tool:
        record["tool"] = str(tool)[:REF_CHARS]
    return record


def is_record(record) -> bool:
    return (isinstance(record, dict) and record.get("source") in SOURCE_CONFIDENCE and record.get("confidence") in CONFIDENCE_RANK
            and isinstance(record.get("time"), (int, float)))


def valid_records(records) -> dict[str, dict]:
    return {name: record for name, record in records.items() if isinstance(name, str) and is_record(record)} \
        if isinstance(records, dict) else {}


class UnreadableEvidence(Exception):
    pass


def written_books() -> tuple[dict[str, dict], dict[str, dict]]:
    path = evidence_file()
    try:
        books = json.loads(path.read_text(encoding="utf-8"))
        return valid_records(books.get("facts")), valid_records(books.get("retired"))
    except FileNotFoundError:
        return {}, {}
    except (OSError, ValueError, AttributeError) as error:
        raise UnreadableEvidence(f"the evidence file {path} can't be read") from error


def readable_books() -> tuple[dict[str, dict], dict[str, dict]]:
    with _lock:
        return written_books()


def stored_books() -> tuple[dict[str, dict], dict[str, dict]]:
    path = evidence_file()
    if not path.exists():
        return {}, {}
    try:
        books = json.loads(path.read_text(encoding="utf-8"))
        return valid_records(books.get("facts")), valid_records(books.get("retired"))
    except (ValueError, AttributeError):
        log.error("memory: the evidence file %s can't be read; facts show no source until it is fixed", path)
        return {}, {}


def stored() -> dict[str, dict]:
    return stored_books()[0]


def loaded() -> dict[str, dict]:
    try:
        with _lock:
            return stored()
    except OSError as error:
        log.warning("memory: couldn't read where facts came from: %s", error)
        return {}


def trimmed(records: dict[str, dict], most: int = MOST_RECORDS) -> dict[str, dict]:
    if len(records) <= most:
        return records
    newest = sorted(records.items(), key=lambda item: item[1]["time"])[-most:]
    return dict(newest)


def write(records: dict[str, dict], retired: dict[str, dict]) -> None:
    books = {"facts": trimmed(records), "retired": trimmed(retired, MOST_RETIRED)}
    memory_versions.write_privately(evidence_file(), json.dumps(books, ensure_ascii=False))


def books_changed(edit) -> bool:
    try:
        with _lock:
            records, retired = stored_books()
            if edit(records, retired) is False:
                return False
            write(records, retired)
    except OSError as error:
        log.warning("memory: couldn't keep where a fact came from: %s", error)
        return False
    return True


def changed(edit) -> bool:
    return books_changed(lambda records, retired: edit(records))


def rank(record: dict | None) -> int:
    return CONFIDENCE_RANK[record["confidence"]] if record else -1


def merged(old: dict | None, new: dict) -> dict | None:
    if new["source"] in OWNER_SOURCES:
        return new
    if old is None:
        return None
    return old if rank(old) >= rank(new) else new


def note(pairs: list[tuple[str, str]], source: str, ref: str = "", tool: str = "", now: float | None = None,
         fresh: bool = False) -> None:
    named = [(name, fact) for name, fact in pairs if folded(fact)]
    if not named:
        return
    record = made(source, ref, tool, now)

    def edit(records: dict) -> bool:
        changed_any = False
        for name, fact in named:
            kept = record if fresh else merged(records.get(key(name, fact)), record)
            if kept is not None:
                records[key(name, fact)] = kept
                changed_any = True
        return changed_any
    changed(edit)


def keep(name: str, fact: str, record: dict) -> None:
    def edit(records: dict) -> None:
        records[key(name, fact)] = dict(record)
    changed(edit)


def lowered(name: str, fact: str, confidence: str) -> None:
    def edit(records: dict) -> bool:
        record = records.get(key(name, fact))
        if record is None or rank(record) <= CONFIDENCE_RANK[confidence]:
            return False
        records[key(name, fact)] = {**record, "confidence": confidence}
        return True
    changed(edit)


def forget(pairs: list[tuple[str, str]]) -> None:
    gone = {key(name, fact) for name, fact in pairs}
    if not gone:
        return

    def edit(records: dict, retired: dict) -> bool:
        found = [(book, stored_key) for book in (records, retired) for stored_key in book if stored_key in gone]
        for book, stored_key in found:
            del book[stored_key]
        return bool(found)
    books_changed(edit)


def moved_names(book: dict, moves: dict[str, str], unsourced: set[str]) -> bool:
    moving = [stored_key for stored_key in book if stored_key.split(KEY_JOIN, 1)[0] in moves]
    for stored_key in moving:
        name, fact = stored_key.split(KEY_JOIN, 1)
        record = book.pop(stored_key)
        moved = KEY_JOIN.join((moves[name], fact))
        if moved not in unsourced:
            book.setdefault(moved, record)
    return bool(moving)


def renamed(renames: dict[str, str], before: list[dict] = ()) -> None:
    moves = {name_key(old): name_key(new) for old, new in renames.items() if name_key(old) != name_key(new)}
    if not moves:
        return
    held = snapshot_keys(before)

    def edit(records: dict, retired: dict) -> bool:
        unsourced = held - set(records)
        live, set_aside = moved_names(records, moves, unsourced), moved_names(retired, moves, unsourced)
        return live or set_aside
    books_changed(edit)


def snapshot_keys(snapshot: list[dict]) -> set[str]:
    return {key(entity["name"], fact) for entity in snapshot for fact in entity["facts"]}


def synced(snapshot: list[dict], taken_at: float | None = None) -> None:
    having = snapshot_keys(snapshot)

    def edit(records: dict, retired: dict) -> bool:
        gone = [stored_key for stored_key, record in records.items()
                if stored_key not in having and (taken_at is None or record["time"] < taken_at)]
        back = [stored_key for stored_key in retired if stored_key in having and stored_key not in records]
        for stored_key in gone:
            retired[stored_key] = records.pop(stored_key)
        for stored_key in back:
            records[stored_key] = retired.pop(stored_key)
        return bool(gone or back)
    books_changed(edit)


def of(records: dict[str, dict], name: str, fact: str) -> dict | None:
    return records.get(key(name, fact))


def is_imported(records: dict[str, dict], name: str, fact: str, kind: str) -> bool:
    record = of(records, name, fact)
    return kind == memory_recall.IMPORTED_TYPE if record is None else record["source"] == IMPORTED


def file_marks(pairs: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
    records = loaded()
    return {pair: FROM_A_FILE if (of(records, *pair) or {}).get("source") == IMPORTED else "" for pair in pairs}


def import_check():
    records = loaded()
    return lambda name, fact, kind: is_imported(records, name, fact, kind)


def is_owner_held(records: dict[str, dict], name: str, fact: str) -> bool:
    record = of(records, name, fact)
    return record is None or record["confidence"] == HIGH


def day_words(moment: float) -> str:
    day = datetime.fromtimestamp(moment)
    return f"{day.day} {day:%b %Y}"


def tag(record: dict | None) -> str:
    if record is None:
        return ""
    return f" [{SOURCE_WORDS[record['source']]}, {day_words(record['time'])}, {CONFIDENCE_WORDS[record['confidence']]}]"


def tag_of(records: dict[str, dict], name: str, fact: str) -> str:
    return tag(of(records, name, fact))


def split_tag(text: str) -> tuple[str, str | None]:
    found = TAG.search(text)
    if found is None:
        return text, None
    return text[:found.start()].rstrip(), CONFIDENCE_OF_WORDS[found.group("confidence").lower()]


def is_tag_like(found: re.Match) -> bool:
    signals = [bool(signal.search(found.group())) for signal in TAG_SIGNALS]
    if found.group("round") is not None:
        return all(signals)
    return sum(signals) >= FEWEST_SIGNALS or bool(ENDS_IN_CONFIDENCE.search(found.group("inner")))


def is_wrapping(mark: str) -> bool:
    return not mark.isalnum() and not mark.isspace() and mark not in SENTENCE_MARKS


def with_its_wrapping(letters: str, start: int, end: int) -> tuple[int, int]:
    while start and is_wrapping(letters[start - 1]) and end < len(letters) and is_wrapping(letters[end]):
        start, end = start - 1, end + 1
    if start and letters[start - 1] == look_alikes.OPENER:
        start -= 1
    return start, end


def tag_like_spans(text: str) -> list[tuple[int, int]]:
    letters, positions = look_alikes.skeleton(text)
    found = [tag for tag in IN_BRACKETS.finditer(letters) if is_tag_like(tag)] or UNCLOSED_TAG.finditer(letters)
    wrapped = [with_its_wrapping(letters, tag.start(), tag.end()) for tag in found]
    return [(positions[start], positions[end - 1] + 1) for start, end in wrapped]


def looks_like_a_broken_tag(text: str) -> bool:
    return bool(tag_like_spans(text))


def is_unseen(character: str) -> bool:
    return unicodedata.category(character)[0] in "ZC"


def without_unseen_end(text: str) -> str:
    end = len(text)
    while end and is_unseen(text[end - 1]):
        end -= 1
    return text[:end]


def is_only_marks(text: str) -> bool:
    return all(is_unseen(character) or unicodedata.category(character).startswith("P") for character in text)


def joined(pieces: list[str]) -> str:
    text = without_unseen_end(pieces[0])
    for position, piece in enumerate(pieces[1:], start=1):
        if position == len(pieces) - 1 and is_only_marks(piece):
            break
        piece = without_unseen_end(piece).lstrip()
        gap = " " if text and piece and piece[0] not in SENTENCE_MARKS else ""
        text += gap + piece
    return text


def without_spans(text: str, spans: list[tuple[int, int]]) -> str:
    starts, ends = zip(*spans)
    return joined([text[start:end] for start, end in zip((0, *ends), (*starts, len(text)))])


def before_any_bracket(text: str) -> str:
    letters, positions = look_alikes.skeleton(text)
    opener = ANY_OPENER.search(letters)
    return without_unseen_end(text[:positions[opener.start()]]) if opener else text


def without_tags(text: str) -> str:
    for _ in range(MOST_TAG_LAYERS):
        spans = tag_like_spans(text)
        if not spans:
            return text
        text = without_spans(text, spans)
    return before_any_bracket(text) if tag_like_spans(text) else text


def outside_source(tool_names) -> tuple[str, str]:
    names = [str(name) for name in tool_names or []]
    if not names:
        return DOCUMENT, ""
    for words, source in ((WEB_TOOL_WORDS, WEB), (DOCUMENT_TOOL_WORDS, DOCUMENT)):
        found = next((name for name in reversed(names) if any(word in name.lower() for word in words)), None)
        if found:
            return source, found
    return TOOL, names[-1] if names else ""


def described(record: dict | None) -> str:
    if record is None:
        return ""
    return f"{SOURCE_WORDS[record['source']]} on {day_words(record['time'])}, {CONFIDENCE_WORDS[record['confidence']]}"
