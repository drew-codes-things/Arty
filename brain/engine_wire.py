import json

import online_wire

DATA_START = "data:"
THINKING_FIELDS = ("reasoning_content", "reasoning")
SAME_NAME_OPTIONS = ("temperature", "top_p", "presence_penalty", "frequency_penalty", "seed", "stop")
EXTRA_OPTIONS = ("top_k", "min_p", "repeat_penalty")
IMAGE_STARTS = {"/9j/": "image/jpeg", "iVBOR": "image/png", "R0lG": "image/gif", "UklG": "image/webp"}
USUAL_IMAGE_TYPE = "image/jpeg"
ANY_JSON = "json"
SCHEMA_NAME = "answer"


def image_type(data: str) -> str:
    return next((kind for start, kind in IMAGE_STARTS.items() if data.startswith(start)), USUAL_IMAGE_TYPE)


def content_of(message: dict):
    text, images = online_wire.text_of(message.get("content")), message.get("images") or []
    if not images:
        return text
    shown = [{"type": "image_url", "image_url": {"url": f"data:{image_type(image)};base64,{image}"}} for image in images]
    return [{"type": "text", "text": text}, *shown]


def called(call: online_wire.Call) -> dict:
    return {"id": call.id, "type": "function",
            "function": {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)}}


def unanswered(waiting: list[online_wire.Call]) -> list[dict]:
    return [online_wire.chat_message(said) for said in online_wire.results_for(waiting)]


def calls_in(message: dict, made: int) -> list[online_wire.Call]:
    functions = [call.get("function") or {} for call in message.get("tool_calls") or []]
    return [online_wire.Call(f"call_{made + number}", function.get("name") or "unknown",
                             online_wire.arguments_of(function.get("arguments") or {}))
            for number, function in enumerate(functions, start=1)]


def chat_messages(messages: list[dict]) -> list[dict]:
    system, written, waiting, made = [], [], [], 0
    for message in messages:
        role = message.get("role")
        if role == "system":
            system.append(online_wire.text_of(message.get("content")))
            continue
        if role == "tool" and (call := online_wire.answered_call(waiting, message.get("tool_name") or "")):
            written.append({"role": "tool", "tool_call_id": call.id, "content": online_wire.text_of(message.get("content"))})
            continue
        written += unanswered(waiting)
        waiting = calls_in(message, made) if role == "assistant" else []
        made += len(waiting)
        said = {"role": "assistant" if role == "assistant" else "user", "content": content_of(message)}
        written.append({**said, "content": said["content"] or None, "tool_calls": [called(call) for call in waiting]} if waiting else said)
    joined = "\n\n".join(part for part in system if part)
    opening = [{"role": "system", "content": joined}] if joined else []
    return [*opening, *written, *unanswered(waiting)]


def response_format(asked) -> dict:
    if asked == ANY_JSON:
        return {"type": "json_object"}
    return {"type": "json_schema", "json_schema": {"name": SCHEMA_NAME, "schema": asked}}


def extras_for(body: dict) -> dict:
    options = body.get("options") or {}
    extras = {name: options[name] for name in EXTRA_OPTIONS if name in options}
    if isinstance(body.get("think"), bool):
        extras["chat_template_kwargs"] = {"enable_thinking": body["think"]}
    return extras


def chat_request(body: dict, streams: bool, has_extras: bool) -> dict:
    options = body.get("options") or {}
    asked = {"model": body.get("model"), "messages": chat_messages(body.get("messages") or []), "stream": streams,
             **{name: options[name] for name in SAME_NAME_OPTIONS if name in options}}
    if online_wire.is_count(options.get("num_predict")) and options["num_predict"] > 0:
        asked["max_tokens"] = options["num_predict"]
    if body.get("tools"):
        asked["tools"] = [{"type": "function", "function": tool["function"]} for tool in body["tools"]]
    if body.get("format"):
        asked["response_format"] = response_format(body["format"])
    if streams:
        asked["stream_options"] = {"include_usage": True}
    return {**asked, **extras_for(body)} if has_extras else asked


def thinking_in(piece) -> str:
    found = (piece.get(name) for name in THINKING_FIELDS) if isinstance(piece, dict) else ()
    return next((text for text in found if isinstance(text, str) and text), "")


def whole_answer(raw: dict, model: str) -> dict:
    reader = online_wire.ChatReader()
    reader.read_whole(raw)
    answer = reader.reply.raw(model)
    if thinking := thinking_in(raw["choices"][0]["message"]):
        answer["message"]["thinking"] = thinking
    return answer


def line_of(model: str, text: str = "", thinking: str = "") -> dict:
    message = {"role": "assistant", "content": text, **({"thinking": thinking} if thinking else {})}
    return {"model": model, "message": message, "done": False}


def thinking_in_event(data: str) -> str:
    event = json.loads(data)
    pieces = [answer.get("delta") for answer in (event.get("choices") or [])[:1]] if isinstance(event, dict) else []
    return thinking_in(pieces[0]) if pieces else ""


def streamed_answer(events, model: str, tools=()):
    reader = online_wire.ChatReader(tools)
    for data in events:
        text = reader.read_event(data)
        thinking = "" if data == online_wire.STREAM_END else thinking_in_event(data)
        if text or thinking:
            yield line_of(model, text, thinking)
        if data == online_wire.STREAM_END:
            break
    last = reader.reply.raw(model)
    last["message"]["content"] = ""
    yield last


def reported_context(listed: dict) -> int:
    meta = listed.get("meta") if isinstance(listed.get("meta"), dict) else {}
    found = (listed.get("max_model_len"), listed.get("context_length"), meta.get("n_ctx"), meta.get("n_ctx_train"))
    return next((size for size in found if online_wire.is_count(size) and size > 0), 0)


def models_in(raw) -> list[dict]:
    listed = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(listed, list):
        raise online_wire.BadReply("the engine's model list can't be read")
    return [{"name": model["id"], "context_tokens": reported_context(model)}
            for model in listed if isinstance(model, dict) and isinstance(model.get("id"), str) and model["id"]]


def embed_request(body: dict) -> dict:
    return {"model": body.get("model"), "input": body.get("input")}


def embed_answer(raw: dict, model: str) -> dict:
    rows = sorted(raw["data"], key=lambda row: row.get("index", 0))
    return {"model": model, "embeddings": [row["embedding"] for row in rows]}
