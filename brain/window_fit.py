import json
import re
from dataclasses import dataclass
from typing import Callable

import models
import online_sharing

CHARS_PER_TOKEN = 3
MESSAGE_OVERHEAD_TOKENS = 8
IMAGE_TOKENS = 768
WINDOW_MARGIN_TOKENS = 512
LEFT_OUT_NOTE = "(Some earlier messages in this conversation were left out to fit the context window.)"
LEFT_OUT_ASK = ("\n\n(Earlier parts of this conversation were left out to fit. If the answer to this was in them, say you can "
                "no longer see that part of the conversation; don't guess.)")
ROOMY_WINDOW_TOKENS = 24576
LEAST_REPLY_TOKENS = 512
SHORT_RESULT_CHARS = 1500
LEAST_RESULT_CHARS = 600
RESULT_END_CHARS = 400
LEAST_HEADER_CHARS = 200
START_MARK_WITHIN_CHARS = 4000
START_MARK = re.compile(r"\[[^\[\]]{0,400}\b(?:not|never) (?:as )?instructions\b[^\[\]]{0,400}\]")
SHORTENED_NOTE = ("\n\n(The middle of this result was left out to fit the context window: {left_out} of its {total} characters. "
                  "If the answer may be in that part, say you couldn't read all of it; don't guess, and don't make the same "
                  "call again to get it.)\n\n")


def text_tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def message_tokens(message: dict) -> int:
    images = message.get("images") or []
    rest = {key: value for key, value in message.items() if key != "images"}
    return MESSAGE_OVERHEAD_TOKENS + text_tokens(json.dumps(rest, ensure_ascii=False)) + IMAGE_TOKENS * len(images)


def blocks_tokens(blocks: list[list[dict]]) -> int:
    return sum(message_tokens(message) for block in blocks for message in block)


def reply_room(body: dict) -> int:
    asked = (body.get("options") or {}).get("num_predict")
    return asked if isinstance(asked, int) and asked > 0 else models.DEFAULT_REPLY_TOKENS


def prompt_budget(config: dict, body: dict) -> int:
    tools = text_tokens(json.dumps(body.get("tools") or [], ensure_ascii=False))
    return models.context_tokens(config, body.get("model", "")) - reply_room(body) - tools - WINDOW_MARGIN_TOKENS


def turn_blocks(messages: list[dict]) -> list[list[dict]]:
    blocks = []
    for message in messages:
        answers_last_call = message.get("role") == "tool" and bool(blocks) and bool(blocks[-1][0].get("tool_calls"))
        if answers_last_call:
            blocks[-1].append(message)
        else:
            blocks.append([message])
    return blocks


def newest_that_fit(blocks: list[list[dict]], room: int) -> list[list[dict]]:
    kept = []
    for block in reversed(blocks):
        size = blocks_tokens([block])
        if size > room:
            break
        kept.insert(0, block)
        room -= size
    return kept


def latest_user_block(blocks: list[list[dict]]) -> int:
    return max((index for index, block in enumerate(blocks) if block[0].get("role") == "user"), default=len(blocks) - 1)


def with_left_out_ask(block: list[dict]) -> list[dict]:
    request = block[0]
    if not isinstance(request.get("content"), str):
        return block
    return [{**request, "content": request["content"] + LEFT_OUT_ASK}, *block[1:]]


def fitted_messages(messages: list[dict], budget: int) -> tuple[list[dict], int]:
    pinned = [message for message in messages if message.get("role") == "system"]
    blocks = turn_blocks([message for message in messages if message.get("role") != "system"])
    if not blocks or blocks_tokens([pinned] + blocks) <= budget:
        return messages, 0
    anchor = latest_user_block(blocks)
    note = {"role": "user", "content": LEFT_OUT_NOTE}
    room = budget - blocks_tokens([pinned, [note], blocks[anchor]])
    newer = newest_that_fit(blocks[anchor + 1:], room)
    older = newest_that_fit(blocks[:anchor], room - blocks_tokens(newer))
    kept = older + [with_left_out_ask(blocks[anchor])] + newer
    left_out = sum(len(block) for block in blocks) - sum(len(block) for block in kept)
    if not left_out:
        return messages, 0
    return pinned + [note] + [message for block in kept for message in block], left_out


def fit_to_window(config: dict, body: dict) -> tuple[dict, int]:
    messages, left_out = fitted_messages(body.get("messages") or [], prompt_budget(config, body))
    if not left_out:
        return body, 0
    return {**body, "messages": messages}, left_out


@dataclass(frozen=True)
class SpareTools:
    groups: list[list[str]]
    others: list[str]


@dataclass(frozen=True)
class Essentials:
    question: list[int]
    newest_call: list[int]
    last_note: list[int]

    def positions(self) -> set[int]:
        return {*self.question, *self.newest_call, *self.last_note}


WithoutTools = Callable[[dict, frozenset, bool], dict]


def body_tokens(body: dict) -> int:
    tools = text_tokens(json.dumps(body.get("tools") or [], ensure_ascii=False))
    return tools + sum(map(message_tokens, body.get("messages") or []))


def room_left(config: dict, body: dict) -> int:
    return prompt_budget(config, body) - sum(map(message_tokens, body.get("messages") or []))


def position_blocks(messages: list[dict]) -> list[list[int]]:
    positions = iter([index for index, message in enumerate(messages) if message.get("role") != "system"])
    blocks = turn_blocks([message for message in messages if message.get("role") != "system"])
    return [[next(positions) for _ in block] for block in blocks]


def essentials_of(messages: list[dict], question: int) -> Essentials:
    later = [block for block in position_blocks(messages) if block[0] > question]
    calls = [block for block in later if messages[block[0]].get("tool_calls")]
    notes = [block for block in later if messages[block[0]].get("role") == "user"]
    return Essentials([question], calls[-1] if calls else [], notes[-1] if notes else [])


def with_only(body: dict, question: int, kept: set[int]) -> dict:
    messages = body["messages"]
    system = [index for index, message in enumerate(messages) if message.get("role") == "system"]
    if len(kept | set(system)) == len(messages):
        return body
    asked = with_left_out_ask([messages[question]])[0]
    rest = [asked if index == question else messages[index] for index in sorted(kept - set(system))]
    return {**body, "messages": [*(messages[index] for index in system), {"role": "user", "content": LEFT_OUT_NOTE}, *rest]}


def only_essentials(body: dict, question: int) -> dict:
    return with_only(body, question, essentials_of(body["messages"], question).positions())


def with_the_messages_that_fit(config: dict, body: dict, question: int) -> dict:
    if room_left(config, body) >= 0:
        return body
    messages = body["messages"]
    kept = essentials_of(messages, question).positions()
    others = [block for block in position_blocks(messages) if not kept & set(block)]
    room = room_left(config, with_only(body, question, kept))
    for block in reversed(others):
        room -= sum(message_tokens(messages[index]) for index in block)
        if room < 0:
            break
        kept.update(block)
    return with_only(body, question, kept)


def start_kept(text: str, most: int) -> str:
    mark = START_MARK.search(text, 0, START_MARK_WITHIN_CHARS)
    if mark is None or mark.end() <= most:
        return text[:most]
    header = text[:mark.start()][:max(most - len(mark.group()), LEAST_HEADER_CHARS)]
    return header + mark.group()


def shortened(text: str, most: int) -> str:
    start = start_kept(text, most - RESULT_END_CHARS)
    left_out = len(text) - len(start) - RESULT_END_CHARS
    note = SHORTENED_NOTE.format(left_out=left_out, total=len(text))
    return text if left_out <= len(note) else start + note + text[-RESULT_END_CHARS:]


def short_result(message: dict, most: int) -> dict:
    if message.get("role") != "tool" or not isinstance(message.get("content"), str):
        return message
    content = shortened(message["content"], most)
    return message if content == message["content"] else {**message, "content": content}


def with_short_results(body: dict, positions: list[int], most: int) -> dict:
    messages, stand_ins = list(body["messages"]), []
    for index in positions:
        whole, messages[index] = messages[index], short_result(messages[index], most)
        if messages[index] is not whole:
            stand_ins.append((whole, messages[index]))
    online_sharing.stand_in_for(stand_ins)
    return {**body, "messages": messages}


def with_older_results_short(config: dict, body: dict, question: int) -> dict:
    messages, room, older = body["messages"], room_left(config, body), []
    newest = essentials_of(messages, question).newest_call
    for block in position_blocks(messages):
        if block == newest or room >= 0:
            break
        if messages[block[0]].get("tool_calls"):
            older.extend(block)
            room += sum(message_tokens(messages[index]) - message_tokens(short_result(messages[index], SHORT_RESULT_CHARS))
                        for index in block)
    return with_short_results(body, older, SHORT_RESULT_CHARS) if older else body


def with_newest_results_short(config: dict, body: dict, question: int) -> dict:
    newest = essentials_of(body["messages"], question).newest_call
    results = [body["messages"][index] for index in newest[1:]]
    room = room_left(config, only_essentials(body, question))
    if not results or room >= 0:
        return body
    room_for_results = room + sum(map(message_tokens, results))

    def has_room(most: int) -> bool:
        return sum(message_tokens(short_result(result, most)) for result in results) <= room_for_results

    longest = max(len(str(result.get("content") or "")) for result in results)
    least, most = max(SHORT_RESULT_CHARS // len(results), LEAST_RESULT_CHARS), longest
    while least < most:
        middle = (least + most + 1) // 2
        least, most = (middle, most) if has_room(middle) else (least, middle - 1)
    return with_short_results(body, newest, least)


def conversation_tokens(body: dict) -> int:
    return sum(map(message_tokens, body["messages"][1:]))


def with_fewer_tools(config: dict, body: dict, question: int, spare: SpareTools, without: WithoutTools) -> dict:
    whole, least = conversation_tokens(body), conversation_tokens(only_essentials(body, question))

    def room_beside(conversation: int, smaller: dict) -> int:
        return prompt_budget(config, smaller) - message_tokens(smaller["messages"][0]) - conversation

    left_out, offers_groups, smaller = frozenset(), True, body
    for group in spare.groups:
        if room_beside(whole, smaller) >= 0:
            break
        left_out |= set(group)
        smaller = without(body, left_out, offers_groups)
    if room_beside(whole, smaller) <= room_beside(whole, body):
        left_out, offers_groups, smaller = frozenset(), False, body
    for name in [name for group in spare.groups for name in group] + spare.others:
        if room_beside(least, smaller) >= 0:
            break
        left_out |= {name}
        smaller = without(body, left_out, offers_groups)
    return smaller


def with_a_reply_that_fits(config: dict, body: dict) -> dict:
    over = -room_left(config, body)
    if over <= 0:
        return body
    reply = min(reply_room(body), max(reply_room(body) - over, LEAST_REPLY_TOKENS))
    return {**body, "options": {**(body.get("options") or {}), "num_predict": reply}}


def keeps_the_newest(config: dict, body: dict, fitted: dict, question: int) -> bool:
    messages = body["messages"]
    if body_tokens(fitted) + reply_room(fitted) > models.context_tokens(config, body.get("model", "")):
        return False
    newest_request = max(index for index, message in enumerate(messages) if message.get("role") == "user")
    needed = essentials_of(messages, question).positions() - {newest_request}
    return all(any(message is messages[index] for message in fitted["messages"]) for index in needed)


def fit_turn(config: dict, body: dict, question: int, spare: SpareTools, without: WithoutTools) -> dict:
    if models.context_tokens(config, body.get("model", "")) >= ROOMY_WINDOW_TOKENS:
        fitted, _ = fit_to_window(config, body)
        if keeps_the_newest(config, body, fitted, question):
            return fitted
    if room_left(config, body) >= 0:
        return body
    body = with_fewer_tools(config, body, question, spare, without)
    body = with_older_results_short(config, body, question)
    body = with_newest_results_short(config, body, question)
    return with_a_reply_that_fits(config, with_the_messages_that_fit(config, body, question))


def is_full_without(config: dict, body: dict, request: str) -> bool:
    return body_tokens(body) + reply_room(body) - text_tokens(request) > models.context_tokens(config, body.get("model", ""))
