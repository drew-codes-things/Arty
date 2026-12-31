import re

import asked_calls
import connections
import message_source
import policy
import turn_sources
import unseen
import who_typed
import yes_covers

from archive import message_text
from native_tools import NATIVE_TOOLS
from short_yes import ANSWERS_ANOTHER, has_letters_like_others, only_says_to_send, plain_words

MAIL, MESSAGE, POST = "mail", "message", "post"
ANY_KIND = frozenset((MAIL, MESSAGE, POST))
KINDS_OF_WORDS = {
    "send": ANY_KIND, "share": ANY_KIND, "forward": frozenset((MAIL, MESSAGE)), "email": frozenset((MAIL,)), "text": frozenset((MESSAGE,)),
    "message": frozenset((MESSAGE,)), "post": frozenset((POST,)), "publish": frozenset((POST,))}
ACTION = "|".join(KINDS_OF_WORDS)
NAMES_AN_ACTION = re.compile(rf"{unseen.LEAD}(?P<action>{ACTION})\s+it{unseen.TAIL}", re.IGNORECASE)
NAMED_ACTION = re.compile(rf"\b(?:{ACTION})\b", re.IGNORECASE)
AN_OFFER = re.compile(rf"(?P<action>{ACTION})\s+(?:it|(?:(?:the|that|this|your|my)\s+)?(?P<thing>e-?mail|message|text|post|reply))(?:\s+(?:to|with)\s+{unseen.SOMEONE})?", re.IGNORECASE)
KINDS_OF_THINGS = {"email": MAIL, "e-mail": MAIL, "message": MESSAGE, "text": MESSAGE, "post": POST}
SENDS = frozenset("send forward reply dm publish post tweet".split())
WORDS_OF_A_KIND = {MAIL: frozenset("email mail gmail".split()), POST: frozenset("post publish tweet blog forum".split()),
                   MESSAGE: frozenset("message msg text sms dm whatsapp telegram discord signal slack".split())}
SAYS_NO_MORE = frozenset("a the to new direct inbox computer chat channel".split())


def kinds_of_action(action: str) -> frozenset:
    return KINDS_OF_WORDS.get(action.lower(), frozenset())


def kinds_named(said: str) -> frozenset:
    if has_letters_like_others(said):
        return frozenset()
    if only_says_to_send(said):
        return frozenset().union(*map(kinds_of_action, NAMED_ACTION.findall(plain_words(said))))
    found = NAMES_AN_ACTION.fullmatch(said.replace("\u2019", "'"))
    return kinds_of_action(found["action"]) if found else frozenset()


def kinds_offered(reply: str) -> frozenset:
    found = AN_OFFER.fullmatch(yes_covers.offer_in(reply))
    if not found:
        return frozenset()
    kinds, thing = kinds_of_action(found["action"]), (found["thing"] or "").lower()
    return kinds & {KINDS_OF_THINGS[thing]} if thing in KINDS_OF_THINGS else kinds


def words_of_a_step(name: str) -> set[str]:
    words = message_source.name_words(name)
    return words | message_source.name_words(name.rpartition("__")[0]) if len(words) == 1 else words


def kinds_of_step(name: str, definition: dict | None) -> frozenset:
    words = words_of_a_step(name)
    kinds = frozenset(kind for kind, own in WORDS_OF_A_KIND.items() if words & own)
    has_other_words = words - SENDS - SAYS_NO_MORE - frozenset().union(*WORDS_OF_A_KIND.values())
    is_unclear = has_other_words or MAIL in kinds and len(kinds) > 1
    return kinds if not is_unclear and words & SENDS and message_source.is_sending_tool(name, definition) else frozenset()


def reply_answered(messages: list[dict]) -> str:
    chat = [message for message in messages if message.get("role") in ("user", "assistant")]
    if len(chat) < 2 or chat[-1].get(ANSWERS_ANOTHER) is True or [message["role"] for message in chat[-2:]] != ["assistant", "user"]:
        return ""
    return message_text(chat[-2])


def is_about(asked: str, names: frozenset, conversation: list[dict]) -> bool:
    noted, prints = asked_calls.noted_for(asked, conversation), set(map(turn_sources.key_of, names))
    return bool(noted and noted["calls"]) and all(name in prints for name, *_ in noted["calls"])


def steps_answered(messages: list[dict], conversation: list[dict], client_tools: list[dict] | None) -> frozenset:
    typed, reply = who_typed.in_each(messages), reply_answered(messages)
    asked = policy.asked_reason(reply)
    kinds = kinds_named(typed[-1]) if typed and reply else frozenset()
    if not asked:
        kinds = kinds & kinds_offered(reply)
    if not kinds:
        return frozenset()
    connections.tool_list.refresh()
    tools = (tool["function"] for tool in [*connections.tool_list.tools, *NATIVE_TOOLS.values(), *(client_tools or [])])
    names = frozenset(tool["name"] for tool in tools if kinds_of_step(tool["name"], tool) & kinds)
    return names if names and (not asked or is_about(asked, names, conversation)) else frozenset()
