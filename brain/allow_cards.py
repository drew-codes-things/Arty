import logging
import re
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

import announcements
import notify
import remote_sessions
import store
import tryout_places
import turn_limits

from reply_rules import NOT_RUN

OWNER = "owner"
TASK_KIND = "task"
CHAT_KIND = "chat"
PENDING = store.CARD_PENDING
ALLOWED = "allowed"
DENIED = "denied"
WITHDRAWN = store.CARD_WITHDRAWN
EXPIRED = store.CARD_EXPIRED
CARD_ID_BYTES = 8
CARD_ID = re.compile(r"[0-9a-f]{16}")
TASK_CARD_SECONDS = 30 * 24 * 3600
CHAT_CARD_SECONDS = 24 * 3600
STOPPED_TURNS_KEPT = 500
PRIVATE_CARDS_KEPT = 500
PRIVATE_CARD_TEXT = "a private chat is waiting for your answer there"
SURFACES = {"telegram": "Telegram", "discord": "Discord", "whatsapp": "WhatsApp", "iphone": "the iPhone app", "android": "the Android app",
            "desktop": "Arty Desktop", "voice": "voice", "web": "the web page"}
NOT_AN_ANSWER_SOURCE = ("Only a tap in one of Arty's apps or bots, or a spoken or typed yes, answers an Allow card. A "
                        "camera, a gesture or an unnamed source never does, so nothing was done.")
MAIN_KEY_LABEL = "Arty's own key"
NOTIFICATION_LINK_LABEL = "a notification link"
CHAT_YES_LABEL = "a yes in the chat"
CHAT_YES_ON_A_DEVICE = CHAT_YES_LABEL + " on {device}"
CLOSED_TITLE = "Allow card answered"
OUTSIDE_WORDS = "Everything below was written by whoever made it, and I have not checked it:"
CLOSED_LINES = {ALLOWED: "Allowed by {who}", DENIED: "Denied by {who}", WITHDRAWN: "Withdrawn", EXPIRED: "Expired"}
NO_SUCH_CARD = "There's no such Allow card. It may be for another account, or too old to answer."
WITHDRAWN_MESSAGE = "That request was withdrawn, so it can't be allowed now. Nothing was done."
EXPIRED_MESSAGE = "That request expired, so it can't be answered now. Nothing was done."
ALREADY_ANSWERED = "That Allow card was already {verb} by {who}, so this answer changed nothing."
WITHDRAWN_REPLY = ("That request was withdrawn when you interrupted, so I haven't done it and nothing was sent or changed. "
                   "Ask me again if you still want it.")
EXPIRED_REPLY = "That request expired, so I haven't done it and nothing was sent or changed. Ask me again if you still want it."
ANSWERED_REPLY = "That request was already answered ({line}), so this yes changed nothing."
NO_OPEN_CARD_REPLY = ("I don't have that request open any more, so I haven't done it and nothing was sent or changed. "
                      "Ask me again if you still want it.")
SPOKEN_YES_REPLY = ("I don't take a spoken yes for that, because a recording of your voice could say it too. Nothing was done. Ask me for it in "
                    "one of your apps and allow it there.")
UNPROVEN_YES_REPLY = ("I can't tell whether that yes was typed or spoken, or by whom, so I don't count it. Nothing was done. Ask me for it in one of "
                      "your apps and allow it there.")
REFUSED_YES_REPLIES = (WITHDRAWN_REPLY, EXPIRED_REPLY, ANSWERED_REPLY, NO_OPEN_CARD_REPLY, SPOKEN_YES_REPLY, UNPROVEN_YES_REPLY)
WITHDRAWN_TOOL = "allow_card_withdrawn"
WITHDRAWN_RESULT = "Not run: the user interrupted, so this request was withdrawn and nothing was done."
EXPIRED_RESULT = "Not run: nobody answered the Allow card before it expired, so nothing was done."
RAN_OUT_RESULT = "Not run: the user's approval ran out before this could start, so nothing was done."
NOT_RUN_RESULTS = (WITHDRAWN_RESULT, EXPIRED_RESULT, RAN_OUT_RESULT)
EXPIRED_TASK_RESULT = "Not done: nobody answered its Allow card before it expired, so nothing was changed."
RAN_OUT_TASK_RESULT = "Not done: its approval ran out before its turn came, so nothing was changed. Ask again if you still want it."

log = logging.getLogger("brain.allow_cards")
changed = threading.Condition()
_stopped_lock = threading.Lock()
_stopped_turns: OrderedDict[str, None] = OrderedDict()
_private_lock = threading.Lock()
_private_cards: OrderedDict[str, tuple[str, str]] = OrderedDict()
_private_cards_in_tests = tryout_places.KeptInMemory(OrderedDict)


@dataclass(frozen=True)
class Answer:
    status: int
    message: str
    card: dict | None


def new_card_id() -> str:
    return secrets.token_hex(CARD_ID_BYTES)


def is_card_id(value) -> bool:
    return isinstance(value, str) and CARD_ID.fullmatch(value) is not None


def tell_followers() -> None:
    with changed:
        changed.notify_all()


def hold_task_on_card(task_id: int, waiting: dict, only_while: str = "", lasts_seconds: float = TASK_CARD_SECONDS, **task_fields) -> str:
    card_id = new_card_id()
    held = {**task_fields, "waiting": {**waiting, "card": card_id}}
    card = store.add_task_card(card_id, OWNER, TASK_KIND, str(waiting.get("message", "")), time.time() + lasts_seconds, task_id, held,
                               only_while)
    tell_followers()
    return card_id if card is not None else ""


def not_run_history(task: dict, result: str) -> dict | None:
    waiting = task["waiting"] or {}
    history = task["history"]
    if waiting.get("kind") != "approval" or not isinstance(history, dict):
        return None
    calls = [waiting.get("call") or {}, *waiting.get("also", [])]
    messages = [*history.get("messages", []),
                *({"role": "tool", "content": result, "tool_name": call.get("name", "ask_user"), NOT_RUN: True} for call in calls)]
    return {**history, "messages": messages}


def expired_history(task: dict) -> dict | None:
    return not_run_history(task, EXPIRED_RESULT)


def has_run_out(waiting: dict) -> bool:
    if not is_card_id(waiting.get("card")):
        return False
    card = store.get_allow_card(waiting["card"])
    return card is None or card["expires"] <= time.time()


def expire_due() -> None:
    for card in store.expire_allow_cards(expired_history, EXPIRED_TASK_RESULT):
        announce_closed(card)


def keep_private_text(card_id: str, owner: str, text: str) -> None:
    with _private_lock:
        cards = _private_cards_in_tests.here(_private_cards)
        cards[card_id] = (owner, text)
        while len(cards) > PRIVATE_CARDS_KEPT:
            cards.popitem(last=False)


def newest_chat_card(owner: str, text: str) -> dict | None:
    with _private_lock:
        cards = _private_cards_in_tests.here(_private_cards)
        private = next((card_id for card_id in reversed(cards) if cards[card_id] == (owner, text)), None)
    found = [store.get_allow_card(private) if private else None, store.newest_card_for(owner, CHAT_KIND, text)]
    return max((card for card in found if card), key=lambda card: card["created"], default=None)


def raise_chat_card(owner: str, turn: str, text: str) -> str:
    card_id, shown = new_card_id(), text
    if turn_limits.is_private():
        shown = PRIVATE_CARD_TEXT
        keep_private_text(card_id, owner, text)
    card = store.add_allow_card(card_id, owner, CHAT_KIND, shown, time.time() + CHAT_CARD_SECONDS, turn=turn)
    if was_stopped(turn):
        store.withdraw_turn_cards(turn)
    tell_followers()
    return card["id"]


def was_stopped(turn: str) -> bool:
    with _stopped_lock:
        return bool(turn) and turn in _stopped_turns


def note_stopped(turn: str) -> None:
    with _stopped_lock:
        _stopped_turns.pop(turn, None)
        _stopped_turns[turn] = None
        while len(_stopped_turns) > STOPPED_TURNS_KEPT:
            _stopped_turns.popitem(last=False)


def withdraw_turn(turn: str) -> int:
    if not turn:
        return 0
    note_stopped(turn)
    withdrawn = store.withdraw_turn_cards(turn)
    if withdrawn:
        log.info("withdrew %d Allow card(s) when the turn was stopped", withdrawn)
        tell_followers()
    return withdrawn


def withdraw_chat_cards(owner: str) -> int:
    withdrawn = store.withdraw_owner_cards(owner, CHAT_KIND)
    if withdrawn:
        tell_followers()
    return withdrawn


def closed_line(card: dict) -> str:
    return CLOSED_LINES.get(card["state"], "").format(who=card.get("answered_by") or "someone")


def refusal(card: dict | None) -> Answer:
    if card is None:
        return Answer(404, NO_SUCH_CARD, None)
    state = card["state"]
    if state == PENDING and card["expires"] <= time.time():
        return Answer(410, EXPIRED_MESSAGE, card)
    if state == WITHDRAWN:
        return Answer(409, WITHDRAWN_MESSAGE, card)
    if state == EXPIRED:
        return Answer(410, EXPIRED_MESSAGE, card)
    if state in (ALLOWED, DENIED):
        return Answer(409, ALREADY_ANSWERED.format(verb=state, who=card["answered_by"] or "someone"), card)
    return Answer(409, NO_SUCH_CARD, card)


def owned_card(card_id: str, owner: str) -> dict | None:
    card = store.get_allow_card(card_id) if is_card_id(card_id) else None
    return card if card is not None and secrets.compare_digest(card["owner"], owner) else None


def answer_task_card(task_id: int, card_id: str, allow: bool, by: str, waiting: dict) -> Answer:
    state = ALLOWED if allow else DENIED
    if store.answer_task_card(task_id, card_id, OWNER, state, by, waiting):
        card = store.get_allow_card(card_id)
        announce_closed(card)
        return Answer(200, "", card)
    return refusal(owned_card(card_id, OWNER))


def announce_closed(card: dict | None) -> None:
    tell_followers()
    if card is None or card["kind"] != TASK_KIND:
        return
    try:
        store.add_announcement("answered", CLOSED_TITLE, f"{closed_line(card)}: {card['text']}", card["task_id"],
                               category=notify.APPROVALS)
    except Exception:
        log.exception("couldn't add the answered Allow card to the apps' feed")
        return
    with announcements.announced:
        announcements.announced.notify_all()


def announce_task_withdrawn(task_id: int) -> None:
    card = store.newest_task_card(task_id)
    if card is not None and card["state"] == WITHDRAWN:
        announce_closed(card)
    else:
        tell_followers()


def refuses_a_yes(reply: str) -> bool:
    starts = [refusal.partition("{line}")[0].rstrip(". ") for refusal in REFUSED_YES_REPLIES]
    paragraphs = [" ".join(part.split()).rstrip(".\u2026 ") for part in reply.split("\n\n")]
    return any(start in said or start.startswith(said) for said in filter(None, paragraphs) for start in starts)


def use_chat_yes(owner: str, reason: str, answer_key: str, by: str = CHAT_YES_LABEL) -> str | None:
    card = newest_chat_card(owner, reason)
    if card is None:
        return NO_OPEN_CARD_REPLY
    if store.close_allow_card(card["id"], owner, ALLOWED, by, answer_key):
        tell_followers()
        return None
    card = store.get_allow_card(card["id"])
    if card["state"] == ALLOWED and card["answer_key"] and secrets.compare_digest(card["answer_key"], answer_key):
        return None
    if card["state"] == WITHDRAWN:
        return WITHDRAWN_REPLY
    if card["state"] in (EXPIRED, PENDING):
        return EXPIRED_REPLY
    return ANSWERED_REPLY.format(line=closed_line(card))


def is_answer_source(via) -> bool:
    return isinstance(via, str) and via in SURFACES


def answer_label(caller: remote_sessions.Caller, via) -> str:
    surface = SURFACES.get(via) if isinstance(via, str) else None
    is_main_key = caller.key_id == remote_sessions.MAIN_KEY_ID
    if surface is None:
        return MAIN_KEY_LABEL if is_main_key else caller.name
    return surface if is_main_key else f"{surface} ({caller.name})"


def without_outside_words(text: str) -> str:
    own, heading, _ = text.partition(f"\n{OUTSIDE_WORDS}\n")
    return own if heading else ""


def public(card: dict) -> dict:
    return {"id": card["id"], "kind": card["kind"], "task_id": card["task_id"], "text": card["text"],
            "short": without_outside_words(card["text"]), "state": card["state"],
            "answered_by": card["answered_by"], "line": closed_line(card), "created": card["created"],
            "closed": card["closed"], "expires": card["expires"], "version": card["version"]}


def feed(owner: str, after: int, wait: float) -> tuple[list[dict], int]:
    expire_due()
    deadline = time.time() + announcements.wait_seconds(wait)
    with changed:
        while True:
            found = store.allow_cards_after(after, owner)
            remaining = deadline - time.time()
            if found or remaining <= 0:
                last = found[-1]["version"] if found else max(after, store.latest_allow_card_version())
                return [public(card) for card in found], last
            changed.wait(remaining)

