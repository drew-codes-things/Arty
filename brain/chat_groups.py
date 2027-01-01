import threading
from collections import OrderedDict

import held_actions
import tryout_places
import turn_limits

MOST_CHATS = 200
_lock = threading.Lock()
_shown: OrderedDict[str, tuple[str, ...]] = OrderedDict()
_shown_in_tests = tryout_places.KeptInMemory(OrderedDict)


def has_an_earlier_reply(messages: list) -> bool:
    return any(message.get("role") == "assistant" and not message.get("tool_calls") for message in messages)


def shown_before(messages: list) -> tuple[str, ...] | None:
    chat = held_actions.conversation()
    if not chat or not has_an_earlier_reply(messages):
        return None
    with _lock:
        return _shown_in_tests.here(_shown).get(chat)


def note(groups: list[str]) -> None:
    chat = held_actions.conversation()
    if not chat or turn_limits.is_private():
        return
    with _lock:
        shown = _shown_in_tests.here(_shown)
        shown[chat] = tuple(groups)
        shown.move_to_end(chat)
        while len(shown) > MOST_CHATS:
            shown.popitem(last=False)


def forget(chat: str) -> None:
    with _lock:
        _shown_in_tests.here(_shown).pop(chat, None)
