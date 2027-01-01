import base64
import contextvars
import functools
import logging
import mimetypes
import re
import urllib.error
from contextlib import contextmanager

import beside_files
import connections
import file_reading
import media
import models
import online_typed
import passed_on
import reply_steps
import step_words
import unseen

from api_support import ApiError
from archive import message_text
from settings import ARTY_ENGINE_URL
from steering import parse_arguments
from model_choice import session_keep_alive

log = logging.getLogger("brain")
NOTHING_DESCRIBED = "(the vision model gave no description)"
SPOKEN_AT = re.compile(r"^\[\d+:\d{2}\] ", re.MULTILINE)


# ---------- attachments ----------

def sees_with_the_main(config: dict) -> bool:
    return (config.get("one_model") is True and bool(config.get("model")) and config.get("vision_model") == config.get("model")
            and bool(seeing_model(config["model"])))


_turn_model: contextvars.ContextVar[str] = contextvars.ContextVar("attachments_turn_model", default="")


@contextmanager
def describing_for_the_turn():
    earlier = _turn_model.get()
    try:
        yield
    finally:
        _turn_model.set(earlier)


def turn_runs_on(model: str) -> None:
    _turn_model.set(model)


def seeing_model(name: str):
    model = models.find(name) if name and not models.is_remote(name) else None
    return model if model and model["vision"] else None


def looker_for_a_picked_model(config: dict):
    picked = _turn_model.get()
    if not picked or picked == config.get("model"):
        return None
    if own_eyes := seeing_model(picked):
        return own_eyes
    return None if sees_with_the_main(config) else next(filter(None, map(seeing_model, models.helper_models())), None)


def vision_model(wanted: str = ""):
    config = connections.load_config()
    if picked_looker := looker_for_a_picked_model(config):
        return picked_looker
    looker = config.get("vision_model", "")
    for name in ((looker,) if sees_with_the_main(config) else (wanted, looker)):
        model = models.find(name) if name and not models.is_remote(name) else None
        if model and model["vision"]:
            return model
    model = next((m for m in models.installed() if m["vision"] and models.in_arty(m) and not models.is_separate(m)
                  and not models.kept_solo(m) and not models.is_remote(m["name"])), None)
    if model is None:
        raise ApiError(400, "No vision model is installed. Install one with ai-pull <name> --from hf.co/<owner>/<repo>:<quant> "
                            "and name it as vision_model in brain.json")
    return model


def look(images: list[str], prompt: str, keep_alive=0, answers_json: bool = False, seconds: float | None = None) -> str:
    """Asks the vision model about base64 images."""
    config = connections.load_config()
    options = {k: v for k, v in config.get("options", {}).items() if k == "num_predict"}
    shape = {"format": "json"} if answers_json else {}
    options = {**options, "temperature": 0} if answers_json else options
    patience = {"timeout": seconds} if seconds is not None else {}
    looker = vision_model()["name"]
    models.make_room(looker, models.vram_budget(config))
    kept = config.get("keep_alive", keep_alive) if looker == config.get("model") else session_keep_alive(looker, keep_alive)
    with reply_steps.step(step_words.LOOKS_AT_PICTURE):
        raw = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=models.for_runner(config, {
            "model": looker, "stream": False, "think": False, "options": options, "keep_alive": kept,
            "messages": [{"role": "user", "content": prompt, "images": images}], **shape}), **patience)
    return ((raw or {}).get("message") or {}).get("content", "").strip() or NOTHING_DESCRIBED


def audio_model_name() -> str:
    return str(connections.load_config().get("audio_model") or "").strip()


def listen(audio: list[str], prompt: str, keep_alive=0) -> str:
    config = connections.load_config()
    name = audio_model_name()
    model = models.find(name) if name else None
    if model is None or not model.get("audio"):
        raise ApiError(400, f"{name or 'no audio model'} isn't an installed model that reports it can listen to audio")
    options = {k: v for k, v in config.get("options", {}).items() if k == "num_predict"}
    models.make_room(name, models.vram_budget(config))
    with reply_steps.step(step_words.LISTENS):
        raw = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=models.for_runner(config, {
            "model": name, "stream": False, "think": False, "options": options, "keep_alive": session_keep_alive(name, keep_alive),
            "messages": [{"role": "user", "content": prompt, "audio": audio}]}))
    return ((raw or {}).get("message") or {}).get("content", "").strip() or "(the listening model gave no description)"


def stored_attachment(part: dict) -> dict | None:
    """Stores (or finds) the file behind one content part: image_url data URIs, input_audio, or an uploaded file id."""
    kind = part.get("type")
    if kind == "image_url":
        url = (part.get("image_url") or {}).get("url", "")
        if not url.startswith("data:") or "," not in url:
            return None
        header, data = url.split(",", 1)
        mime = header[5:].split(";", 1)[0] or "image/png"
        return media.save_bytes(base64.b64decode(data), f"image{mimetypes.guess_extension(mime) or '.png'}", mime, "chat")
    if kind == "input_audio":
        audio = part.get("input_audio") or {}
        extension = str(audio.get("format") or "wav")
        return media.save_bytes(base64.b64decode(audio.get("data", "")), f"audio.{extension}", "", "chat")
    if kind == "file":
        return media.get(str((part.get("file") or {}).get("file_id", "")))
    return None


def is_picture_part(part) -> bool:
    if not isinstance(part, dict):
        return False
    if part.get("type") == "image_url":
        return str((part.get("image_url") or {}).get("url", "")).startswith("data:image/")
    if part.get("type") == "file":
        stored = media.get(str((part.get("file") or {}).get("file_id", "")))
        return bool(stored) and stored.get("kind") == "image"
    return False


def is_document_part(part: dict) -> bool:
    if part.get("type") != "file":
        return False
    stored = media.get(str((part.get("file") or {}).get("file_id", "")))
    return bool(stored) and stored.get("kind") == "other" and (bool(file_reading.kind_of_file(stored["name"])) or media.is_plain_text(stored))


def has_own_words_attached(message: dict) -> bool:
    content = message.get("content")
    attached = [part for part in content if isinstance(part, dict) and part.get("type") != "text"] if isinstance(content, list) else []
    return not all(is_picture_part(part) or is_document_part(part) for part in attached)


def has_new_picture(messages: list[dict]) -> bool:
    latest = next((message for message in reversed(messages) if message.get("role") == "user"), None)
    content = latest.get("content") if latest else None
    return isinstance(content, list) and any(is_picture_part(part) for part in content)


def typed_texts(messages: list[dict]) -> list[str]:
    said = [message_text(message) for message in messages if message.get("role") == "user"]
    return [text for text in said[:-1] if not passed_on.is_quoted(text)] + said[-1:]


def described(images: list[str], prompt: str, keep_alive=0) -> str:
    seen = look(images, prompt, keep_alive=keep_alive)
    if seen == NOTHING_DESCRIBED:
        raise media.MediaError("the model that looks at pictures gave no description")
    return seen


def why_not(error: Exception) -> str:
    if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
        return "the model that looks at pictures took too long"
    return "the model that looks at pictures didn't answer" if isinstance(error, urllib.error.URLError) else str(error)


def note_that_only_words_are_read(messages: list[dict], asks_about_an_earlier_photo: bool = False) -> None:
    is_about_a_photo = has_new_picture(messages) or asks_about_an_earlier_photo
    unseen.note([unseen.ONLY_WORDS] if messages[-1].get("role") == "user" and is_about_a_photo else [])


def expand_attachments(messages: list[dict], look_keep_alive=0) -> tuple[list[dict], bool]:
    """Replaces attachments in user messages with text the chat model can use: what's in them, and the
    file id for convert_file. Returns (messages, whether there were any)."""
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    found = False
    expanded = []
    not_seen, read = [], 0
    for index, message in enumerate(messages):
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            expanded.append(message)
            continue
        question = message_text(message)
        notes, spoken, shown, kept = [], [], [], []
        for part in content:
            if not isinstance(part, dict) or part.get("type") == "text":
                continue
            found = True
            try:
                meta = stored_attachment(part)
            except (ValueError, OSError) as error:
                log.warning("could not open an attachment: %s", error)
                notes.append(f"[An attachment couldn't be read. {unseen.told_to_the_model()}]")
                not_seen += [unseen.GONE] if index == last_user else []
                continue
            if meta is None:
                notes.append("[An attachment has expired or couldn't be read; ask the user to attach it again if you need it]")
                not_seen += [unseen.GONE] if index == last_user else []
                continue
            # Plain sentences: small models copy bracket/link-like notes back into their replies as fake links.
            heading = f'(The user attached a{"n" if meta["kind"][0] in "aeiou" else ""} {meta["kind"]} file called {meta["name"]}, {meta["size"] // 1024} KB, file id {meta["id"]}.)'
            if index != last_user and not meta.get("analysis"):
                notes.append(f"{heading}\n({unseen.NOT_LOOKED_AT})" if meta["kind"] in unseen.SEEN_AS else heading)
                kept.append(heading)
                continue
            looks = described if meta["kind"] == "image" else look
            try:
                analysis = media.analyse(meta, question, functools.partial(looks, keep_alive=look_keep_alive))
                notes.append(f"{heading}\nWhat's in it: {analysis}")
                kept.append(notes[-1])
                transcript = str((media.get(meta["id"]) or {}).get("transcript") or "") if meta["kind"] == "audio" else ""
                spoken += [transcript] if transcript else []
                shown += [] if transcript else [beside_files.contents_alone(analysis, meta["id"])]
                read += index == last_user
            except (media.MediaError, ApiError, urllib.error.URLError, TimeoutError) as error:
                log.warning("could not analyse %s: %s", meta["id"], error)
                is_to_be_seen = meta["kind"] in unseen.SEEN_AS
                notes.append(f"{heading}\n(Couldn't look inside it: {error}{'. ' + unseen.told_to_the_model() if is_to_be_seen else ''})")
                kept.append(heading)
                if index == last_user:
                    not_seen += [unseen.line_for(meta, why_not(error))] if is_to_be_seen else []
                    read += not is_to_be_seen
        text = "\n\n".join(notes + ([question] if question.strip() else []))
        expanded.append(beside_files.marked(message, text, "\n".join(filter(None, [*spoken, question.strip()])), shown, kept))
    unseen.note(not_seen if last_user == len(messages) - 1 else [], is_all_there_was=not read)
    return expanded, found


def recorded_words(message: dict) -> str:
    content = message.get("content")
    parts = content if isinstance(content, list) else []
    recordings = [stored_attachment(part) or {} for part in parts
                  if isinstance(part, dict) and part.get("type") == "file" and part.get(online_typed.VOUCHED_FOR) is True]
    return " ".join(SPOKEN_AT.sub("", "\n".join(found.get("transcript", "") for found in recordings)).split())


def to_engine_messages(messages):
    names, out = {}, []
    for message in messages:
        role = message.get("role")
        if role == "assistant" and message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                function = call.get("function", {})
                names[call.get("id", "")] = function.get("name", "")
                engine_call = {"function": {"name": function.get("name", ""), "arguments": parse_arguments(function.get("arguments"))}}
                calls.append({"id": call["id"], **engine_call} if call.get("id") else engine_call)
            out.append({"role": "assistant", "content": message_text(message), "tool_calls": calls})
        elif role == "tool":
            engine_result = {"role": "tool", "content": message_text(message),
                             "tool_name": message.get("tool_name") or names.get(message.get("tool_call_id", ""), "")}
            out.append({**engine_result, "tool_call_id": message["tool_call_id"]} if message.get("tool_call_id") else engine_result)
        else:
            out.append({**online_typed.without_the_mark(message), "content": message_text(message)})
    return out
