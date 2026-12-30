import home_engine
import online_models

from engine_bridge import billions_in
from home_engine import Engine, EngineError

TRIAL_SECONDS = 300
TRIAL_WORDS = 256
SHOWN_CHARS = 200
EMBEDDING_MARK = "embed"
HELLO = "Answer with one short sentence: which colour is a clear sky at noon?"
TOOL_WISH = "Use the tool to look up the opening hours of the made-up library called Quillmere."
TOOL_NAME = "opening_hours"
TOOL = {"type": "function", "function": {"name": TOOL_NAME, "description": "Looks up when a library is open",
                                         "parameters": {"type": "object", "properties": {"library": {"type": "string"}}, "required": ["library"]}}}
WROTE_NOTHING = "the engine answered, but the model wrote nothing"


def body_for(model: str, words: str, tools: list | None = None) -> dict:
    body = {"model": model, "messages": [{"role": "user", "content": words}], "stream": False, "think": False,
            "options": {"temperature": 0.0, "num_predict": TRIAL_WORDS}}
    return {**body, "tools": tools} if tools else body


def message_from(engine: Engine, body: dict) -> dict:
    answer = home_engine.whole_chat(engine, body, TRIAL_SECONDS)
    message = answer.get("message") if isinstance(answer, dict) else None
    return message if isinstance(message, dict) else {}


def said(engine: Engine, model: str) -> str:
    text = message_from(engine, body_for(model, HELLO)).get("content")
    return " ".join(text.split()) if isinstance(text, str) else ""


def calls_a_tool(engine: Engine, model: str) -> bool:
    try:
        calls = message_from(engine, body_for(model, TOOL_WISH, [TOOL])).get("tool_calls") or []
        return any((call.get("function") or {}).get("name") == TOOL_NAME for call in calls)
    except (EngineError, AttributeError, TypeError):
        return False


def tried(engine: Engine, model: str, context_tokens: int = 0) -> dict:
    text = said(engine, model)
    if not text:
        raise EngineError(502, WROTE_NOTHING)
    return {"said": text[:SHOWN_CHARS], "tools": calls_a_tool(engine, model), "context_tokens": context_tokens}


def looked_over(engine: Engine) -> list[dict]:
    return [{**model, "billions": billions_in(model["name"])} for model in home_engine.listed(engine)
            if EMBEDDING_MARK not in model["name"].lower()]


def online_engine(address: str, key: str) -> Engine:
    cleaned = online_models.cleaned_address(address, online_models.CHAT_STYLE)
    return Engine(cleaned, home_engine.CHAT, online_models.cleaned_key(key, cleaned))
