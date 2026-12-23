import contextlib
import contextvars
import hashlib
import json
import logging
import re
import sqlite3
from collections import OrderedDict
from dataclasses import dataclass, field

import main_calls
import models
import store
import tryout_places
import turn_limits

from online_typed import LEADS_BEFORE_TYPED_WORDS, is_an_app_cue, without_context_blocks, words_of
from reply_rules import NOTES_HEADER

log = logging.getLogger("brain.online_sharing")

LEFT_OUT = "(Something was left out here: it stays on the home server.)"
KEPT_BACK = ("({kinds} came with this message but stayed on the home server, so you can't see it. Say so if it matters and don't "
             "guess what is in it.)")
ATTACHED = re.compile(r"\(The user attached an? (\w+) file called |<(file)\b|\[An (attachment) (?:couldn't|has expired)", re.IGNORECASE)
KINDS = {"image": "picture", "image_url": "picture", "audio": "recording", "input_audio": "recording", "video": "video"}
OTHER_KIND = "file"
SCREEN_NOTE = "<screen>"
BATTERY_NOTE_SENT = re.compile(r"\n\n<context>the phone is at \d{1,3}% battery(?: and charging|, not charging)</context>")
WRAPPERS = (f"<notes>\n{NOTES_HEADER}", "</notes>", *LEADS_BEFORE_TYPED_WORDS)
NOTE_START = "\n\n("
LEFT_OUT_END = " as private things stay at home.)"
OWN_MODEL_START = " Your own model "
REFUSED_ENDS = (" pick it and ask again.)", " ask again then.)")
PICKED_AGAINST_A_RULE = "One of your rules keeps this topic at home, but you picked an online model for it.)"
NOTE_ENDS = (", so I finished this on the home model.)", " answered this one.)", LEFT_OUT_END, PICKED_AGAINST_A_RULE, *REFUSED_ENDS)
WRITTEN_AT_HOME = ""
MOST_REMEMBERED_REPLIES = 20_000
MOST_PRIVATE_REPLIES = 2_000
_private_replies: OrderedDict[tuple[str, str], None] = OrderedDict()
_private_replies_in_tests = tryout_places.KeptInMemory(OrderedDict)
KEPT_HOME = "one of the owner's rules keeps this at home"
SCHEMA = """CREATE TABLE IF NOT EXISTS shareable_replies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reply TEXT NOT NULL,
  model TEXT NOT NULL,
  UNIQUE (reply, model)
)"""


class MustStayHome(ValueError):
    pass


class ClearedBody(dict):
    asks_something = True


@dataclass
class Sharing:
    typed: list = field(default_factory=list)
    allowed: set = field(default_factory=lambda: set(WRAPPERS))
    made_here: list = field(default_factory=list)
    model: str = ""
    left_out: bool = False
    kept_back: list = field(default_factory=list)
    home_wrote: bool = False
    home_read_private: bool = False
    refused: str = ""
    said: list = field(default_factory=list)
    allowed_model: str = ""


_sharing: contextvars.ContextVar = contextvars.ContextVar("online_sharing", default=None)


@contextlib.contextmanager
def for_turn():
    sharing = Sharing()
    token = _sharing.set(sharing)
    try:
        yield sharing
    finally:
        _sharing.reset(token)


def person_typed(pieces_in_each_message: list[list[str]]) -> None:
    if (sharing := _sharing.get()) is not None:
        sharing.typed = pieces_in_each_message


def rules_let_it_go_to(model: str) -> None:
    if (sharing := _sharing.get()) is not None:
        sharing.allowed_model = model


def allow(*texts: str) -> None:
    if (sharing := _sharing.get()) is not None:
        sharing.allowed.update(text.strip() for text in texts if text and text.strip())


def tell_the_person(refused: str) -> None:
    if (sharing := _sharing.get()) is not None:
        sharing.refused = refused


def made_this_turn(message: dict) -> None:
    if (sharing := _sharing.get()) is not None:
        sharing.made_here.append(message)


def stand_in_for(stand_ins: list[tuple[dict, dict]]) -> None:
    if (sharing := _sharing.get()) is not None:
        made_here = set(map(id, sharing.made_here))
        sharing.made_here.extend(shorter for whole, shorter in stand_ins if id(whole) in made_here)


def text_in(message: dict) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else ""


def carries_more_than_text(message: dict) -> bool:
    content = message.get("content")
    return bool(message.get("images") or message.get("audio") or message.get("tool_calls") or content and not isinstance(content, str))


def kinds_attached(message: dict) -> list[str]:
    content = message.get("content")
    parts = content if isinstance(content, list) else []
    found = [str(part.get("type")) for part in parts if isinstance(part, dict) and part.get("type") != "text"]
    found += [next(filter(None, match.groups())).lower() for match in ATTACHED.finditer(text_in(message))]
    found += [kind for key, kind in (("images", "image"), ("audio", "audio")) if message.get(key)]
    return list(dict.fromkeys(KINDS.get(kind, OTHER_KIND) for kind in found))


def listed(kinds: list[str], article: str) -> str:
    return " and ".join(f"{article} {kind}" for kind in kinds)


def typed_in(text: str, typed: list[list[str]]) -> list[str]:
    whole = [pieces for pieces in typed if pieces and all(piece in text for piece in pieces)]
    return max(whole, key=lambda pieces: sum(map(len, pieces)), default=[])


def last_free_span(text: str, piece: str, taken: list[tuple[int, int]]) -> tuple[int, int] | None:
    start = text.rfind(piece)
    while start >= 0:
        end = start + len(piece)
        if all(end <= first or start >= last for first, last in taken):
            return start, end
        start = text.rfind(piece, 0, end - 1)
    return None


def spans_of(text: str, typed: list[str], allowed: set) -> list[tuple[int, int]]:
    taken = []
    for piece in sorted([*typed, *allowed], key=len, reverse=True):
        if span := last_free_span(text, piece, taken):
            taken.append(span)
    return sorted(taken)


def only_what_may_go(text: str, typed: list[str], allowed: set) -> tuple[str, bool]:
    kept, rest, at = [], [], 0
    for start, end in spans_of(text, typed, allowed):
        rest.append(text[at:start])
        kept.append(text[start:end])
        at = end
    rest.append(text[at:])
    left_out = bool(BATTERY_NOTE_SENT.sub("", "".join(rest)).strip())
    return "\n\n".join(kept), left_out


def fingerprint(question: str, reply: str) -> str:
    return hashlib.sha256(json.dumps([question.strip(), reply.strip()]).encode("utf-8", "surrogatepass")).hexdigest()


def private_replies() -> list[tuple[str, str]]:
    with store.write_lock:
        return list(_private_replies_in_tests.here(_private_replies))


def is_known_reply(question: str, reply: str, model: str | None) -> bool:
    if not question or not reply.strip():
        return False
    written = fingerprint(question, reply)
    if any(kept == written and (model is None or writer in (model, WRITTEN_AT_HOME)) for kept, writer in private_replies()):
        return True
    try:
        with store.write_lock, store.connect() as connection:
            connection.execute(SCHEMA)
            rows = connection.execute("SELECT model FROM shareable_replies WHERE reply = ?", (written,)).fetchall()
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't check who wrote an earlier reply, so it stays home: %s", type(error).__name__)
        return False
    return any(model is None or row["model"] in (model, WRITTEN_AT_HOME) for row in rows)


def remember_until_a_restart(written: tuple[str, str]) -> None:
    with store.write_lock:
        replies = _private_replies_in_tests.here(_private_replies)
        replies[written] = None
        while len(replies) > MOST_PRIVATE_REPLIES:
            replies.popitem(last=False)


def remember_reply(answer: str, tools_are_harmless) -> None:
    sharing = _sharing.get()
    if sharing is None or not (sharing.model or sharing.home_wrote) or not sharing.typed or not (answer or "").strip():
        return
    if sharing.home_wrote and sharing.home_read_private or not tools_are_harmless():
        return
    question = "\n".join(sharing.typed[-1])
    if not question:
        return
    written = (fingerprint(question, answer), sharing.model or WRITTEN_AT_HOME)
    if turn_limits.is_private():
        remember_until_a_restart(written)
        return
    try:
        with store.write_lock, store.connect() as connection:
            connection.execute(SCHEMA)
            connection.execute("INSERT OR IGNORE INTO shareable_replies (reply, model) VALUES (?, ?)",
                               written)
            connection.execute("DELETE FROM shareable_replies WHERE id <= (SELECT MAX(id) FROM shareable_replies) - ?",
                               (MOST_REMEMBERED_REPLIES,))
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't note who wrote a reply, so it stays home from now on: %s", type(error).__name__)


def without_notes_to_the_person(text: str) -> str:
    before, start, note = text.rpartition(NOTE_START)
    return without_notes_to_the_person(before) if start and note.endswith(NOTE_ENDS) else text


def without_the_own_model_s_name(reply: str) -> str:
    refusal, start, advice = reply.rpartition(OWN_MODEL_START)
    return refusal if start and f"{advice})".endswith(REFUSED_ENDS) else reply


@dataclass
class Filtered:
    messages: list = field(default_factory=list)
    withheld: bool = False
    of_the_person: bool = False
    kept_back: list = field(default_factory=list)
    asks_something: bool = False

    def leave_out(self, is_the_person_s: bool) -> None:
        self.withheld = True
        self.of_the_person = self.of_the_person or is_the_person_s


def cleared_reply(message: dict, question: str, model: str | None) -> dict | None:
    reply = without_notes_to_the_person(text_in(message))
    if carries_more_than_text(message) or not is_known_reply(question, reply, model):
        return None
    return {"role": "assistant", "content": without_the_own_model_s_name(reply)}


def cleared_text(message: dict, sharing: Sharing, kept: Filtered) -> tuple[dict, list[str] | None]:
    role, text = message["role"], text_in(message)
    is_a_question = role == "user"
    typed = typed_in(text, sharing.typed) if is_a_question else []
    shown, lost = only_what_may_go(text, typed, sharing.allowed)
    kinds = kinds_attached(message) if is_a_question else []
    lost = lost or carries_more_than_text(message)
    if lost:
        without_app_notes = without_context_blocks(BATTERY_NOTE_SENT.sub("", text))
        is_the_person_s = is_a_question and (not kinds or SCREEN_NOTE in text) and not is_an_app_cue(text) \
            and (carries_more_than_text(message) or only_what_may_go(without_app_notes, typed, sharing.allowed)[1])
        kept.leave_out(is_the_person_s)
    if is_a_question and (typed or lost):
        if kept.kept_back:
            kept.of_the_person = True
        kept.asks_something, kept.kept_back = bool(typed), kinds
    marks = [LEFT_OUT if lost else "", KEPT_BACK.format(kinds=listed(kinds, "a").capitalize()) if kinds else ""]
    return {"role": role, "content": "\n\n".join(part for part in (shown, *marks) if part)}, typed if typed or lost else None


def filtered(messages: list[dict], sharing: Sharing, model: str | None) -> Filtered:
    kept, question, follows_a_cue = Filtered(), "", False
    for message in messages:
        role = message.get("role")
        if any(message is made for made in sharing.made_here):
            kept.messages.append(message)
        elif role == "assistant":
            if reply := cleared_reply(message, question, model):
                kept.messages.append(reply)
                continue
            kept.leave_out(is_the_person_s=not follows_a_cue)
            if not kept.messages or kept.messages[-1].get("content") != LEFT_OUT:
                kept.messages.append({"role": role, "content": LEFT_OUT})
        elif role in ("system", "user"):
            cleared, typed = cleared_text(message, sharing, kept)
            kept.messages.append(cleared)
            if role == "user":
                question = question if typed is None else "\n".join(typed)
                follows_a_cue = is_an_app_cue(text_in(message))
        else:
            kept.leave_out(is_the_person_s=True)
    return kept


def a_rule_keeps_it_home(body: dict, sharing: Sharing) -> bool:
    import connections
    import online_choice

    if sharing.allowed_model == body["model"]:
        return False
    try:
        config = connections.load_config()
    except (OSError, ValueError, KeyError) as error:
        log.warning("couldn't read the owner's rules, so this stays home: %s", type(error).__name__)
        return True
    asked = [{"role": "user", "content": text} for text in sharing.said]
    return online_choice.a_rule_keeps_it_home(config, [*asked, *body["messages"]])


def cleared_for(body: dict, sharing: Sharing) -> ClearedBody:
    if body.get("prompt"):
        raise MustStayHome("a prompt written out whole can't be checked, so it stays home")
    if "messages" not in body:
        return ClearedBody(body)
    if a_rule_keeps_it_home(body, sharing):
        raise MustStayHome(KEPT_HOME)
    kept = filtered(body["messages"], sharing, body["model"])
    sharing.model, sharing.left_out = body["model"], sharing.left_out or kept.of_the_person
    sharing.kept_back = list(dict.fromkeys([*sharing.kept_back, *kept.kept_back]))
    cleared = ClearedBody({**body, "messages": kept.messages})
    cleared.asks_something = kept.asks_something
    return cleared


def note_what_home_reads(body: dict, sharing: Sharing) -> None:
    if not main_calls.is_a_reply():
        return
    sharing.home_wrote = True
    if not sharing.home_read_private:
        sharing.home_read_private = bool(body.get("prompt")) or filtered(body.get("messages") or [], sharing, None).withheld


def on_its_way_out(url: str, body):
    if not isinstance(body, dict) or isinstance(body, ClearedBody) or not main_calls.is_generation_call(url):
        return body
    sharing = _sharing.get()
    if models.is_remote(str(body.get("model") or "")):
        return cleared_for(body, sharing or Sharing())
    if sharing is not None:
        note_what_home_reads(body, sharing)
    return body


def earlier_replies_may_go(messages: list[dict], model: str) -> bool:
    question = ""
    for message in messages:
        if message.get("role") == "user":
            question = "\n".join(words_of(message))
        elif message.get("role") == "assistant" and cleared_reply(message, question, model) is None:
            return False
    return True
