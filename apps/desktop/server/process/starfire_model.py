import json
import queue
import re
import threading
import time

import requests

from process import config
from process.parts_setup import UNREACHABLE

ARTYS_OWN_MODEL = "Arty"
NO_MODEL, NO_ANSWER = "nomodel", "noanswer"
NOTHING_LISTED = "starfire offers no model for this app key. Choose at least one model for the key in starfire, then save again."
NONE_CAN_CHAT = "None of the models starfire offers for this app key can chat right now. Check them in starfire, then save again."
DID_NOT_ANSWER = "starfire's model {model} didn't answer when Arty asked it for a word. Check it in starfire, then save again."
CANNOT_CHAT = re.compile(r"embed|rerank|whisper|transcribe|tts|dall-e|moderation", re.I)
ASKED_FOR_A_WORD = [{"role": "user", "content": "Answer with one word: ready."}]
EVENT_START = b"data: "
OK_STATUS = 200
LIST_SECONDS = 8
CONNECT_SECONDS = 10
ANSWER_SECONDS = 80
MOST_MODELS_ASKED = 5


class NoModel(Exception):
    def __init__(self, why, words=""):
        super().__init__(words or why)
        self.why = why
        self.words = words


def _key_header(home):
    return {"Authorization": f"Bearer {home.api_key}"}


def _listed_models(home):
    try:
        response = requests.get(f"{home.base_url}/models", headers=_key_header(home), timeout=LIST_SECONDS)
        listed = response.json().get("data")
    except (requests.RequestException, ValueError, AttributeError):
        listed = None
    if not isinstance(listed, list):
        raise NoModel(UNREACHABLE)
    return [entry for entry in listed if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"]]


def _can_chat(entry):
    return entry.get("available") is not False and not CANNOT_CHAT.search(entry["id"])


def _models_to_ask(listed):
    chosen = config.setting("brain", "model")
    marked = [entry["id"] for entry in listed if entry["id"] == chosen] or [
        entry["id"] for entry in listed if entry.get("default") is True]
    return marked[:1] or [entry["id"] for entry in listed if _can_chat(entry)][:MOST_MODELS_ASKED]


def _has_a_word(line):
    if not line.startswith(EVENT_START):
        return False
    try:
        words = json.loads(line.removeprefix(EVENT_START))["choices"][0]["delta"]["content"]
    except (ValueError, LookupError, TypeError):
        return False
    return isinstance(words, str) and bool(words.strip())


def _says_a_word(home, model, deadline):
    body = {"model": model, "messages": ASKED_FOR_A_WORD, "stream": True}
    try:
        with requests.post(f"{home.base_url}/chat/completions", json=body, headers=_key_header(home), stream=True,
                           timeout=(CONNECT_SECONDS, ANSWER_SECONDS)) as response:
            if response.status_code != OK_STATUS:
                print(f"[parts] the model {model!r} was refused with {response.status_code}", flush=True)
                return False
            for line in response.iter_lines():
                if _has_a_word(line):
                    return True
                if time.monotonic() > deadline:
                    break
    except requests.RequestException as error:
        print(f"[parts] the model {model!r} could not be asked: {type(error).__name__}", flush=True)
    return False


def _answers_in_time(home, model, deadline):
    answers = queue.SimpleQueue()
    threading.Thread(target=lambda: answers.put(_says_a_word(home, model, deadline)), name="ask-model", daemon=True).start()
    try:
        return answers.get(timeout=max(0.0, deadline - time.monotonic()))
    except queue.Empty:
        return False


def _model_that_answers(home, listed):
    models = _models_to_ask(listed)
    if not models:
        raise NoModel(NO_MODEL, NONE_CAN_CHAT if listed else NOTHING_LISTED)
    deadline = time.monotonic() + ANSWER_SECONDS
    for model in models:
        if _answers_in_time(home, model, deadline):
            return model
    raise NoModel(NO_ANSWER, DID_NOT_ANSWER.format(model=models[0]) if len(models) == 1 else NONE_CAN_CHAT)


def settle(home):
    listed = _listed_models(home)
    offered = {entry["id"] for entry in listed}
    if ARTYS_OWN_MODEL in offered:
        return
    model = _model_that_answers(home, listed)
    config.hold_in_memory("brain", {"model": model, "standard_fields_only": True})
    if config.setting("vision", "model") not in offered:
        config.hold_in_memory("vision", {"model": model})
