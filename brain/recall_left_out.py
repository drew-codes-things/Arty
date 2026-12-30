import functools
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import tempfile
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import memory_recall
import secret_scrub
import tryout_places

log = logging.getLogger("brain")

LEFT_OUT_FILE_SETTING = "RECALL_LEFT_OUT_FILE"
KEY_FILE_SETTING = "RECALL_KEY_FILE"
LIVE_LEFT_OUT_FILE = "/srv/ai/brain/state/left-out-of-recall.json"
LIVE_KEY_FILE = "/srv/ai/secrets/recall-left-out.key"
KEY_BYTES = 32
KEY_FILE_MODE = 0o600
KEY_CHECK_TEXT = b"left out of recall"
MOST_MARKS = 5000
MOST_FACTS = 2000
MARK_CHARS = 32
WORD_MARK_CHARS = 16
FEWEST_MARKED_WORDS = 3
FEWEST_SIGNATURE_WORDS = 2
FEWEST_LOOSE_WORDS = 3
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
MENTION_SHARE = 0.75
WORD_MARKS_CACHED = 200_000
SIGNATURE_ID_BYTES = 8
MEMORY_CONTROL_TOOL = "memory_control"
FORGET_TOOL = "memory__delete_observations"
ADD_TOOL = "memory__add_observations"
DELETE_NAMES_TOOL = "memory__delete_entities"
MODEL_DELETE_TOOLS = frozenset({FORGET_TOOL, DELETE_NAMES_TOOL})
FORGETTING_TOOLS = frozenset({MEMORY_CONTROL_TOOL, *MODEL_DELETE_TOOLS})
_lock = threading.Lock()


class UnreadableLeftOut(Exception):
    pass


class KeyUnavailable(Exception):
    pass


@dataclass(frozen=True)
class LeftOut:
    marks: frozenset[str] = frozenset()
    facts: tuple[frozenset[str], ...] = ()
    unreadable: bool = False
    recent_cutoff: datetime | None = None
    key: bytes = field(default=b"", repr=False)

    @functools.cached_property
    def signatures_by_word(self) -> dict[str, list[int]]:
        index: dict[str, list[int]] = {}
        for position, signature in enumerate(self.facts):
            for mark in signature:
                index.setdefault(mark, []).append(position)
        return index

    @functools.cached_property
    def words_needed(self) -> tuple[int, ...]:
        return tuple(math.ceil(len(signature) * MENTION_SHARE) for signature in self.facts)


@dataclass(frozen=True)
class Outcome:
    applied: bool = True
    older_unchecked: bool = False
    signature_ids: tuple[str, ...] = ()


def left_out_file() -> Path:
    return tryout_places.place(Path(os.environ.get(LEFT_OUT_FILE_SETTING) or LIVE_LEFT_OUT_FILE))


def key_file() -> Path:
    return Path(os.environ.get(KEY_FILE_SETTING) or LIVE_KEY_FILE)


def message_mark(text: str) -> str:
    return mark_of_words(secret_scrub.scrubbed_for_saving(text or ""))


def marks_of_saved(text: str) -> frozenset[str]:
    return frozenset((mark_of_words(text), message_mark(text)))


def mark_of_words(text: str) -> str:
    normalised = " ".join(str(text or "").split())
    if len(memory_recall.query_terms(normalised)) < FEWEST_MARKED_WORDS:
        return ""
    return hashlib.sha256(normalised.encode()).hexdigest()[:MARK_CHARS]


def read_key() -> bytes:
    path = key_file()
    try:
        key = path.read_text(encoding="utf-8").strip().encode()
    except FileNotFoundError as error:
        raise KeyUnavailable(f"there is no recall key file at {path}") from error
    except OSError as error:
        raise KeyUnavailable(f"couldn't read the recall key file {path}: {type(error).__name__}") from error
    if not key:
        raise KeyUnavailable(f"the recall key file {path} is empty")
    return key


def created_key() -> bytes:
    path = key_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".new")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(secrets.token_hex(KEY_BYTES))
                file.flush()
                os.fsync(file.fileno())
            os.chmod(temporary, KEY_FILE_MODE)
            os.link(temporary, path)
            log.info("made a new key for the words left out of recall")
        except FileExistsError:
            pass
        finally:
            Path(temporary).unlink(missing_ok=True)
    except OSError as error:
        raise KeyUnavailable(f"couldn't make the recall key file {path}: {type(error).__name__}") from error
    return read_key()


def key_for_writing(state: dict) -> bytes:
    if signatures_in(state.get("facts")):
        return verified_key(state)
    try:
        return read_key()
    except KeyUnavailable:
        if key_file().exists():
            raise
    return created_key()


def key_check(key: bytes) -> str:
    return hmac.new(key, KEY_CHECK_TEXT, hashlib.sha256).hexdigest()[:WORD_MARK_CHARS]


@functools.lru_cache(maxsize=WORD_MARKS_CACHED)
def word_mark(key: bytes, word: str) -> str:
    return hmac.new(key, word.encode(), hashlib.sha256).hexdigest()[:WORD_MARK_CHARS]


def word_marks(key: bytes, text: str) -> frozenset[str]:
    return frozenset(word_mark(key, word) for word in memory_recall.stems(text))


def fact_signature(key: bytes, about: str, fact: str) -> list[str]:
    signature = sorted(word_marks(key, fact) - word_marks(key, about))
    return signature if len(signature) >= FEWEST_SIGNATURE_WORDS else []


def saved() -> dict:
    path = left_out_file()
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise UnreadableLeftOut(f"couldn't read the messages left out of recall from {path}: {error}") from error
    if not isinstance(state, dict):
        raise UnreadableLeftOut(f"the messages left out of recall in {path} are not a JSON object")
    return state


def strings_in(value) -> list[str]:
    return [item for item in value if isinstance(item, str) and item] if isinstance(value, list) else []


def signatures_in(value) -> list[list[str]]:
    signatures = [strings_in(item) for item in value] if isinstance(value, list) else []
    return [signature for signature in signatures if signature]


def signature_entries(state: dict) -> list[tuple[str, list[str]]]:
    facts = state.get("facts") if isinstance(state.get("facts"), list) else []
    ids = state.get("fact_ids")
    ids = ids if isinstance(ids, list) and len(ids) == len(facts) else [""] * len(facts)
    return [(signature_id if isinstance(signature_id, str) else "", signature)
            for signature_id, item in zip(ids, facts) if (signature := strings_in(item))]


def utc_moment(text) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment.astimezone(timezone.utc)


@functools.lru_cache(maxsize=None)
def say_once_signatures_unchecked(reason: str) -> None:
    log.error("%s; forgotten facts' words can't be checked, so only their source messages and the cut-off apply", reason)


def verified_key(state: dict) -> bytes:
    key = read_key()
    if state.get("key_check") != key_check(key):
        raise KeyUnavailable(f"the recall key in {key_file()} is not the one the left-out words were made with")
    return key


def left_out() -> LeftOut:
    try:
        with _lock:
            state = saved()
    except UnreadableLeftOut as error:
        log.error("%s; leaving all past chats out of recall until it is fixed", error)
        return LeftOut(unreadable=True)
    marks = frozenset(strings_in(state.get("marks")))
    cutoff = utc_moment(state["recent_cutoff"]) if isinstance(state.get("recent_cutoff"), str) else None
    signatures = signatures_in(state.get("facts"))
    if not signatures:
        return LeftOut(marks, recent_cutoff=cutoff)
    try:
        key = verified_key(state)
    except KeyUnavailable as error:
        say_once_signatures_unchecked(str(error))
        return LeftOut(marks, recent_cutoff=cutoff)
    return LeftOut(marks, tuple(frozenset(signature) for signature in signatures), recent_cutoff=cutoff, key=key)


def write_state(state: dict) -> None:
    path = left_out_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(state, file)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Signatures:
    kept: list[tuple[str, list[str]]]
    added: list[tuple[str, list[str]]]
    key_check: str | None
    applied: bool = True
    older_unchecked: bool = False
    checked: bool = False
    ids_by_fact: tuple[str, ...] = ()


def new_signature_id() -> str:
    return secrets.token_hex(SIGNATURE_ID_BYTES)


def signatures_after(earlier: dict, forgotten: list[tuple[str, str]]) -> Signatures:
    kept = signature_entries(earlier)
    if not forgotten:
        return Signatures(kept, [], earlier.get("key_check"))
    try:
        key = key_for_writing(earlier)
    except KeyUnavailable as error:
        log.error("%s; %d forgotten fact(s) keep only their source messages and the cut-off, and %d older one(s) are kept "
                  "unchecked until the key is back", error, len(forgotten), len(kept))
        return Signatures(kept, [], earlier.get("key_check"), applied=False, older_unchecked=bool(kept))
    made = [fact_signature(key, about, fact) for about, fact in forgotten]
    ids = tuple(new_signature_id() if signature else "" for signature in made)
    room = max(MOST_FACTS - len(kept), 0)
    entries = [(signature_id, signature) for signature_id, signature in zip(ids, made) if signature]
    added = entries[:room]
    unstored = {signature_id for signature_id, _ in entries[room:]}
    if unstored:
        log.error("%d forgotten fact(s) did not fit in the %d signatures kept; the older ones stay protected, so these keep only "
                  "their source messages and the cut-off", len(unstored), MOST_FACTS)
    ids = tuple("" if signature_id in unstored else signature_id for signature_id in ids)
    return Signatures(kept, added, key_check(key), applied=not unstored, checked=True, ids_by_fact=ids)


def unverifiable_since(earlier: dict, signatures: Signatures) -> str | None:
    marked = earlier.get("unverifiable_since") if isinstance(earlier.get("unverifiable_since"), str) else None
    if signatures.older_unchecked:
        return marked or now_utc()
    return None if signatures.checked else marked


def written_state(earlier: dict, marks: list[str], signatures: Signatures, cut: bool) -> dict:
    entries = [*signatures.kept, *signatures.added][-MOST_FACTS:]
    state = {"marks": list(dict.fromkeys([*strings_in(earlier.get("marks")), *marks]))[-MOST_MARKS:],
             "facts": [signature for _, signature in entries], "fact_ids": [signature_id for signature_id, _ in entries],
             "key_check": signatures.key_check}
    cutoff = now_utc() if cut else earlier.get("recent_cutoff")
    if isinstance(cutoff, str):
        state["recent_cutoff"] = cutoff
    if (since := unverifiable_since(earlier, signatures)) is not None:
        state["unverifiable_since"] = since
    return state


def leave_out(new_marks, forgotten_facts=(), cut_recent: bool = False) -> Outcome:
    wanted = [mark for mark in new_marks if isinstance(mark, str) and mark]
    forgotten = list(forgotten_facts)
    if not wanted and not forgotten and not cut_recent:
        return Outcome()
    try:
        with _lock:
            earlier = saved()
            signatures = signatures_after(earlier, forgotten)
            cut = cut_recent or not signatures.applied
            write_state(written_state(earlier, wanted, signatures, cut))
    except UnreadableLeftOut as error:
        log.error("%s; not overwriting it, so %d forgotten message(s) and %d fact(s) were not added",
                  error, len(wanted), len(forgotten))
        return Outcome(applied=False)
    except OSError as error:
        log.error("couldn't note %d forgotten message(s) to leave out of recall: %s", len(wanted), error)
        return Outcome(applied=False)
    return Outcome(applied=signatures.applied, older_unchecked=signatures.older_unchecked,
                   signature_ids=signatures.ids_by_fact)


def correct_instead(signature_ids: list[str], cut_recent: bool = True) -> None:
    taken_back = {signature_id for signature_id in signature_ids if signature_id}
    try:
        with _lock:
            earlier = saved()
            kept = [entry for entry in signature_entries(earlier) if entry[0] not in taken_back]
            write_state(written_state(earlier, [], Signatures(kept, [], earlier.get("key_check")), cut=cut_recent))
    except (UnreadableLeftOut, OSError) as error:
        log.error("couldn't turn %d model forget(s) into corrections, so they stay forgotten: %s", len(signature_ids), error)


def forgotten_in_tool_call(arguments) -> list[tuple[str, str]]:
    deletions = arguments.get("deletions") if isinstance(arguments, dict) else None
    items = [item for item in deletions if isinstance(item, dict)] if isinstance(deletions, list) else []
    return [(str(item.get("entityName") or ""), fact) for item in items for fact in strings_in(item.get("observations"))]


def names_in_tool_call(arguments) -> set[str]:
    return set(strings_in(arguments.get("entityNames"))) if isinstance(arguments, dict) else set()


def added_in_tool_call(arguments) -> list[tuple[str, str]]:
    observations = arguments.get("observations") if isinstance(arguments, dict) else None
    items = [item for item in observations if isinstance(item, dict)] if isinstance(observations, list) else []
    return [(str(item.get("entityName") or ""), fact) for item in items for fact in strings_in(item.get("contents"))]


def is_left_out(record: dict, left: LeftOut) -> bool:
    return bool(left.marks) and not left.marks.isdisjoint(marks_of_saved(record.get("user", "")))


def is_said_in_one_sentence(signature: frozenset[str], text: str, key: bytes) -> bool:
    return any(signature <= word_marks(key, sentence) for sentence in SENTENCE_BREAK.split(text))


def mentions_a_forgotten_fact(record: dict, left: LeftOut) -> bool:
    if not left.facts:
        return False
    text = f"{record.get('user', '')}\n{record.get('assistant', '')}"
    shared: Counter[int] = Counter()
    for mark in word_marks(left.key, text):
        shared.update(left.signatures_by_word.get(mark, ()))
    matched = [left.facts[position] for position, count in shared.items() if count >= left.words_needed[position]]
    return any(len(signature) >= FEWEST_LOOSE_WORDS or is_said_in_one_sentence(signature, text, left.key)
               for signature in matched)


def is_a_forgetting_turn(record: dict) -> bool:
    tools = record.get("tools")
    return isinstance(tools, list) and any(tool in FORGETTING_TOOLS for tool in tools)


def is_forgotten(record: dict, left: LeftOut) -> bool:
    return (left.unreadable or is_a_forgetting_turn(record) or is_left_out(record, left)
            or mentions_a_forgotten_fact(record, left))


def is_from_before_a_forget(record: dict, left: LeftOut) -> bool:
    if left.recent_cutoff is None:
        return False
    moment = utc_moment(record.get("time", ""))
    return moment is None or moment < left.recent_cutoff
