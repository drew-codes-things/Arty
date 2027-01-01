from collections.abc import Callable
from dataclasses import dataclass

import allow_cards
import cut_text
import store
import turn_records

FOLLOW = "follow"
EARLIER_MESSAGES = 40
EARLIER_CHARS = 40_000
ASKED_CHARS = 200_000
SAID_IN_A_CHAT = ("user", "assistant")


@dataclass(frozen=True)
class PickUp:
    turn_id: str
    chat_id: str
    began_on: str
    asked: str
    earlier: tuple = ()


def earlier_words(messages: list, text_of: Callable[[dict], str]) -> tuple:
    said = [{"role": message["role"], "content": text_of(message)} for message in messages if message.get("role") in SAID_IN_A_CHAT]
    kept, size = [], 0
    for message in reversed([message for message in said if message["content"]][-EARLIER_MESSAGES:]):
        size += len(message["content"])
        if size > EARLIER_CHARS:
            break
        kept.insert(0, message)
    return tuple(kept)


def pick_up(turn_id: str, chat_id: str, began_on: str, messages: list, text_of: Callable[[dict], str]) -> PickUp | None:
    if not turn_id or not chat_id or messages[-1].get("role") != "user":
        return None
    return PickUp(turn_id, chat_id, began_on, cut_text.within(text_of(messages[-1]), ASKED_CHARS), earlier_words(messages[:-1], text_of))


def listed(records: turn_records.TurnRecords) -> list[dict]:
    asking = store.turns_with_a_waiting_card(allow_cards.CHAT_KIND)
    found = [record for record in records.with_a_pick_up() if (record.is_running and not record.stopped) or record.key in asking]
    return [{"turn_id": record.pick_up.turn_id, "chat_id": record.pick_up.chat_id, "began_on": record.pick_up.began_on,
             "asked": record.pick_up.asked, "state": record.state, "needs_yes": record.key in asking, "created": record.created_wall}
            for record in sorted(found, key=lambda record: record.created_wall)]


def is_over(record: turn_records.TurnRecord) -> bool:
    return record.stopped or not record.is_running


def words_after(record: turn_records.TurnRecord, after: int) -> dict:
    shown = record.shown_text()
    whole = record.answer if record.state == turn_records.DONE and not record.stopped else shown
    goes_on = after <= len(shown) and whole.startswith(shown[:after])
    return {"text": whole[after:] if goes_on else whole, "replaces": not goes_on, "next": len(whole)}


def chat_card(record: turn_records.TurnRecord) -> dict | None:
    card = store.newest_turn_card(record.key)
    return allow_cards.public(card) if card is not None else None


def follow(record: turn_records.TurnRecord, after: int, wait: float) -> dict:
    with record.changed:
        record.changed.wait_for(lambda: is_over(record) or len(record.shown_text()) != after, wait)
        over = is_over(record)
        found = {"turn_id": record.pick_up.turn_id, "state": record.state, "stopped": record.stopped, "over": over,
                 **words_after(record, after), "finish_reason": record.finish_reason if record.state == turn_records.DONE else "",
                 **turn_records.timeline_field(record)}
    if after == 0:
        found |= {"asked": record.pick_up.asked, "earlier": list(record.pick_up.earlier)}
    return found | ({"allow_card": chat_card(record)} if over else {})
