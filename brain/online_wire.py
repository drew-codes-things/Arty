import json
from dataclasses import dataclass, field

import online_models

from online_budget import Usage
from streamed_calls import CUT_OFF_REASONS, StreamedCalls, arguments_text, is_blank, may_leave_out_arguments, tools_needing_arguments

DEFAULT_REPLY_TOKENS = 2048
NO_RESULT = "(no result)"
EARLIER_CHAT = "(the conversation so far)"
NO_PARAMETERS = {"type": "object", "properties": {}}
STREAM_END = "[DONE]"


class BadReply(ValueError):
    pass


class ReportedError(Exception):
    pass


@dataclass
class Call:
    id: str
    name: str
    arguments: dict


@dataclass
class Said:
    role: str
    text: str = ""
    calls: list = field(default_factory=list)
    call_id: str = ""


@dataclass
class WrittenCall:
    name: str = ""
    arguments: str = ""


@dataclass
class Reply:
    text: str = ""
    calls: dict = field(default_factory=dict)
    reason: str = ""
    finished: bool = False
    usage: Usage | None = None
    answered_as: str = ""

    def written_bytes(self) -> int:
        calls = [f"{call.name}{call.arguments if isinstance(call.arguments, str) else json.dumps(call.arguments)}"
                 for call in self.calls.values()]
        return len("".join([self.text, *calls]).encode("utf-8", "surrogatepass"))

    def raw(self, name: str) -> dict:
        if not self.finished:
            raise BadReply("the reply never finished")
        calls = [{"function": {"name": named(call.name), "arguments": self.arguments_for(call)}}
                 for _, call in sorted(self.calls.items())]
        counts = {"prompt_eval_count": self.usage.prompt, "eval_count": self.usage.written} if self.usage else {}
        return {"model": name, "message": {"role": "assistant", "content": self.text, "tool_calls": calls}, "done": True,
                "done_reason": "length" if self.reason in CUT_OFF_REASONS else "stop", **counts}


    def arguments_for(self, call: WrittenCall) -> dict:
        if not isinstance(call.arguments, str) or not is_blank(call.arguments):
            return arguments_of(call.arguments)
        if not may_leave_out_arguments(self.reason):
            raise BadReply("a tool call was cut off before its arguments")
        return {}


def named(name) -> str:
    if not isinstance(name, str) or not name:
        raise BadReply("a tool call has no name")
    return name


def arguments_of(written) -> dict:
    found = json.loads(written) if isinstance(written, str) else written
    if not isinstance(found, dict):
        raise BadReply("a tool call's arguments aren't an object")
    return found


def text_of(content) -> str:
    if isinstance(content, list):
        return "".join(part.get("text") or "" for part in content if isinstance(part, dict))
    return content if isinstance(content, str) else ""


def is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def usage_of(prompt, written) -> Usage | None:
    return Usage(prompt, written) if is_count(prompt) and is_count(written) and prompt + written > 0 else None


def reply_tokens(body: dict) -> int:
    asked = (body.get("options") or {}).get("num_predict")
    return asked if is_count(asked) and asked > 0 else DEFAULT_REPLY_TOKENS


def results_for(waiting: list[Call]) -> list[Said]:
    return [Said("tool", NO_RESULT, call_id=call.id) for call in waiting]


def answered_call(waiting: list[Call], name: str) -> Call | None:
    found = next((call for call in waiting if call.name == name), waiting[0] if waiting else None)
    if found:
        waiting.remove(found)
    return found


def conversation(messages: list[dict]) -> tuple[str, list[Said]]:
    system, said, waiting, made = [], [], [], 0
    for message in messages:
        role, text = message.get("role"), text_of(message.get("content"))
        if role == "system":
            system.append(text)
            continue
        if role == "tool" and (call := answered_call(waiting, message.get("tool_name") or "")):
            said.append(Said("tool", text, call_id=call.id))
            continue
        said += results_for(waiting)
        waiting = []
        if role == "assistant":
            for call in message.get("tool_calls") or []:
                made += 1
                function = call.get("function") or {}
                waiting.append(Call(f"call_{made}", function.get("name") or "unknown", arguments_of(function.get("arguments") or {})))
        said.append(Said("assistant" if role == "assistant" else "user", text, calls=list(waiting)))
    return "\n\n".join(part for part in system if part), said + results_for(waiting)


def chat_message(said: Said) -> dict:
    if said.role == "tool":
        return {"role": "tool", "tool_call_id": said.call_id, "content": said.text}
    if not said.calls:
        return {"role": said.role, "content": said.text}
    return {"role": said.role, "content": said.text or None, "tool_calls": [
        {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)}}
        for call in said.calls]}


def chat_request(choice, body: dict, streams: bool) -> dict:
    system, said = conversation(body["messages"])
    opening = [{"role": "system", "content": system}] if system else []
    asked = {"model": choice.model, "messages": opening + [chat_message(message) for message in said],
             choice.reply_limit_field: reply_tokens(body), "stream": streams}
    if body.get("tools"):
        asked["tools"] = [{"type": "function", "function": tool["function"]} for tool in body["tools"]]
    return {**asked, "stream_options": {"include_usage": True}} if streams else asked


def blocks_of(said: Said) -> list[dict]:
    if said.role == "tool":
        return [{"type": "tool_result", "tool_use_id": said.call_id, "content": said.text or NO_RESULT}]
    text = [{"type": "text", "text": said.text}] if said.text.strip() else []
    return text + [{"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments} for call in said.calls]


def block_messages(said: list[Said]) -> list[dict]:
    joined = []
    for message in said:
        role, blocks = "assistant" if message.role == "assistant" else "user", blocks_of(message)
        if not blocks:
            continue
        if joined and joined[-1]["role"] == role:
            joined[-1]["content"] += blocks
        else:
            joined.append({"role": role, "content": blocks})
    if not joined or joined[0]["role"] != "user":
        joined.insert(0, {"role": "user", "content": [{"type": "text", "text": EARLIER_CHAT}]})
    return joined


def messages_request(choice, body: dict, streams: bool) -> dict:
    system, said = conversation(body["messages"])
    asked = {"model": choice.model, "messages": block_messages(said), "max_tokens": reply_tokens(body), "stream": streams}
    if system:
        asked["system"] = system
    if body.get("tools"):
        asked["tools"] = [{"name": tool["function"]["name"], "description": tool["function"].get("description") or "",
                           "input_schema": tool["function"].get("parameters") or NO_PARAMETERS} for tool in body["tools"]]
    return asked


def chat_usage(raw) -> Usage | None:
    return usage_of(raw.get("prompt_tokens"), raw.get("completion_tokens")) if isinstance(raw, dict) else None


def messages_usage(raw) -> Usage | None:
    if not isinstance(raw, dict):
        return None
    cached = [raw.get(name) or 0 for name in ("cache_creation_input_tokens", "cache_read_input_tokens")]
    prompt = raw.get("input_tokens")
    if not all(map(is_count, [prompt, *cached])):
        return None
    return usage_of(prompt + sum(cached), raw.get("output_tokens"))


def model_in(raw) -> str:
    name = raw.get("model") if isinstance(raw, dict) else None
    return name if isinstance(name, str) else ""


def refuse_a_reported_error(raw) -> None:
    if not isinstance(raw, dict):
        raise BadReply("the reply isn't an object")
    if raw.get("error"):
        raise ReportedError(json.dumps(raw["error"], ensure_ascii=False))


class ChatReader:
    def __init__(self, tools=()):
        self.reply = Reply()
        self.needing_arguments = tools_needing_arguments(tools)
        self.streamed = StreamedCalls()

    def read_whole(self, raw) -> Reply:
        refuse_a_reported_error(raw)
        self.reply.usage, self.reply.answered_as = chat_usage(raw.get("usage")), model_in(raw)
        answer = raw["choices"][0]
        message = answer["message"]
        self.reply.text = text_of(message.get("content"))
        for index, call in enumerate(message.get("tool_calls") or []):
            self.reply.calls[index] = WrittenCall(call["function"]["name"], arguments_text(call["function"].get("arguments")))
        self.reply.reason, self.reply.finished = answer.get("finish_reason") or "", True
        return self.reply

    def read_event(self, data: str) -> str:
        if data == STREAM_END:
            self.reply.finished = True
            self.note_calls()
            return ""
        event = json.loads(data)
        refuse_a_reported_error(event)
        self.reply.usage = chat_usage(event.get("usage")) or self.reply.usage
        self.reply.answered_as = model_in(event) or self.reply.answered_as
        text = ""
        for answer in (event.get("choices") or [])[:1]:
            delta = answer.get("delta") or {}
            text = text_of(delta.get("content"))
            self.streamed.add_event(delta.get("tool_calls") or [])
            if answer.get("finish_reason"):
                self.reply.reason, self.reply.finished = answer["finish_reason"], True
            self.note_calls()
        self.reply.text += text
        return text

    def note_calls(self) -> None:
        calls = (self.streamed.finished(may_leave_out_arguments(self.reply.reason), self.needing_arguments) if self.reply.finished
                 else self.streamed.in_order())
        self.reply.calls = dict(enumerate(calls))


class MessagesReader:
    def __init__(self, _tools=()):
        self.reply = Reply()
        self.counted: dict = {}

    def count(self, usage) -> None:
        self.counted.update({name: value for name, value in (usage or {}).items() if value is not None})

    def read_whole(self, raw) -> Reply:
        refuse_a_reported_error(raw)
        self.reply.usage, self.reply.answered_as = messages_usage(raw.get("usage")), model_in(raw)
        for index, block in enumerate(raw["content"]):
            if block["type"] == "text":
                self.reply.text += block["text"]
            elif block["type"] == "tool_use":
                self.reply.calls[index] = WrittenCall(block["name"], block.get("input") or "")
        self.reply.reason, self.reply.finished = raw.get("stop_reason") or "", True
        return self.reply

    def read_event(self, data: str) -> str:
        event = json.loads(data)
        refuse_a_reported_error(event)
        kind, text = event.get("type"), ""
        if kind == "message_start":
            self.count(event["message"].get("usage"))
            self.reply.answered_as = model_in(event["message"])
        elif kind == "content_block_start":
            text = self.start_block(event["index"], event["content_block"])
        elif kind == "content_block_delta":
            text = self.add_piece(event["index"], event["delta"])
        elif kind == "message_delta":
            self.count(event.get("usage"))
            if event["delta"].get("stop_reason"):
                self.finish(event["delta"]["stop_reason"])
        elif kind == "message_stop":
            self.finish(self.reply.reason)
        self.reply.text += text
        return text

    def finish(self, reason: str) -> None:
        self.reply.reason, self.reply.finished, self.reply.usage = reason, True, messages_usage(self.counted)

    def start_block(self, index: int, block: dict) -> str:
        if block["type"] == "tool_use":
            self.reply.calls[index] = WrittenCall(block["name"], json.dumps(block["input"]) if block.get("input") else "")
        return block.get("text") or "" if block["type"] == "text" else ""

    def add_piece(self, index: int, delta: dict) -> str:
        if delta["type"] == "input_json_delta":
            self.reply.calls[index].arguments += delta["partial_json"]
        return delta["text"] if delta["type"] == "text_delta" else ""


REQUESTS = {online_models.CHAT_STYLE: chat_request, online_models.MESSAGES_STYLE: messages_request}
READERS = {online_models.CHAT_STYLE: ChatReader, online_models.MESSAGES_STYLE: MessagesReader}


def request_for(choice, body: dict, streams: bool) -> dict:
    return REQUESTS[choice.style](choice, body, streams)


def reader_for(choice, tools=()):
    return READERS[choice.style](tools)


def key_headers(choice) -> dict:
    if not choice.key:
        return {}
    if choice.style == online_models.MESSAGES_STYLE:
        return {"x-api-key": choice.key}
    return {"Authorization": f"Bearer {choice.key}"}
