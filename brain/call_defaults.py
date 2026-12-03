import logging
import threading
import urllib.error

import main_calls

log = logging.getLogger("brain")

JSON_TEMPERATURE = 0.2
CUT_OFF = "length"
REFUSED_STATUS = 400
TOOLS_BESIDE_A_FORMAT_REFUSALS = ("failed to parse grammar", "failed to initialize samplers")
refusal_noted = threading.Event()


def is_a_written_call(url: str, body) -> bool:
    return isinstance(body, dict) and main_calls.is_generation_call(url) and ("messages" in body or "prompt" in body)


def with_call_defaults(url: str, body):
    if not is_a_written_call(url, body):
        return body
    shaped = body if body.get("think") is not None else {**body, "think": False}
    options = shaped.get("options") or {}
    if shaped.get("format") is None or "temperature" in options:
        return shaped
    return {**shaped, "options": {**options, "temperature": JSON_TEMPERATURE}}


def is_a_refusal_of_tools_beside_a_format(body, error: Exception) -> bool:
    if not isinstance(body, dict) or body.get("format") is None or not body.get("tools"):
        return False
    if isinstance(error, urllib.error.HTTPError) and error.code != REFUSED_STATUS:
        return False
    said = main_calls.said_by(error).lower()
    return any(refusal in said for refusal in TOOLS_BESIDE_A_FORMAT_REFUSALS)


def note_the_refusal_once(model: str):
    if refusal_noted.is_set():
        return
    refusal_noted.set()
    log.warning("the engine refused tools beside a format (it is older than this brain); JSON jobs on %s are asked "
                "again without tools, so they can't reuse the chat's prompt until the engine is updated", model)


def sent_without_tools_if_refused(body, send):
    try:
        return send(body)
    except (urllib.error.HTTPError, RuntimeError) as error:
        if not is_a_refusal_of_tools_beside_a_format(body, error):
            raise
        note_the_refusal_once(str(body.get("model") or ""))
        return send({key: value for key, value in body.items() if key != "tools"})


def ran_out_while_thinking(body: dict, reply) -> bool:
    message = reply.get("message") if isinstance(reply, dict) else None
    if not body.get("think") or not isinstance(message, dict) or reply.get("done_reason") != CUT_OFF:
        return False
    return not str(message.get("content") or "").strip() and not message.get("tool_calls")


def written_again_if_cut_off(body, send):
    reply = send(body)
    if not isinstance(body, dict) or not ran_out_while_thinking(body, reply):
        return reply
    log.warning("%s spent its whole reply on thinking; asking again without thinking", body.get("model"))
    return send({**body, "think": False})
