import hashlib
import hmac
import json
import re

VERSION = 2
MAX_LINE_BYTES = 64 * 1024
READY_CONTEXT = b"starfire-arty-parts:ready"
KINDS = ("listen", "look", "press")
ONCE = "once"
MODES = (ONCE, "until-stopped")
MAX_ID = 2 ** 53 - 1
MAX_WAIT_SECONDS = 60
MAX_ADDRESS_CHARS = 2000
MAX_KEY_CHARS = 4096
MAX_FOLDER_CHARS = 4096
SECRET = re.compile(r"[0-9a-f]{64}")
VOICE = re.compile(r"[a-z]{2}_[a-z]{1,30}")
ONE_WORD = re.compile(r"[!-~]+")


def _is_word(value, most):
    return isinstance(value, str) and len(value) <= most and ONE_WORD.fullmatch(value) is not None


def _is_id(value):
    return type(value) is int and 1 <= value <= MAX_ID


def _is_one_of(names):
    return lambda value: isinstance(value, str) and value in names


SETTINGS = {
    "address": lambda value: _is_word(value, MAX_ADDRESS_CHARS), "key": lambda value: _is_word(value, MAX_KEY_CHARS),
    "voice": lambda value: isinstance(value, str) and VOICE.fullmatch(value) is not None,
    "data": lambda value: isinstance(value, str) and len(value) <= MAX_FOLDER_CHARS and value.isprintable()}
SHAPES = {
    "hello": {"version": lambda value: type(value) is int and value == VERSION,
              "secret": lambda value: isinstance(value, str) and SECRET.fullmatch(value) is not None},
    "setup": dict.fromkeys(SETTINGS, lambda _value: True),
    "ping": {},
    "allow": {"use": _is_one_of(KINDS), "mode": _is_one_of(MODES), "id": _is_id},
    "answer": {"ask": _is_id, "allowed": lambda value: isinstance(value, bool)},
    "wait": {"ask": _is_id, "seconds": lambda value: type(value) is int and 1 <= value <= MAX_WAIT_SECONDS},
    "stop": {"use": _is_one_of(KINDS), "id": _is_id},
}


def _each_name_once(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("a name is there twice")
    return fields


def message_in(line):
    try:
        message = json.loads(line.decode("utf-8"), object_pairs_hook=_each_name_once)
    except (ValueError, RecursionError):
        return None
    kind = message.get("type") if isinstance(message, dict) else None
    shape = SHAPES.get(kind) if isinstance(kind, str) else None
    if shape is None or set(message) != {"type", *shape}:
        return None
    return message if all(is_right(message[name]) for name, is_right in shape.items()) else None


def lines_from(stream):
    while line := stream.readline(MAX_LINE_BYTES + 1):
        if line.endswith(b"\n"):
            yield line
            continue
        while line and not line.endswith(b"\n"):
            line = stream.readline(MAX_LINE_BYTES)
        yield b""


def proof_for(secret):
    return hmac.new(secret.encode(), READY_CONTEXT, hashlib.sha256).hexdigest()


class Session:
    def __init__(self, say, uses, set_up, answer, wait):
        self._say = say
        self._uses = uses
        self._set_up = set_up
        self._answer = answer
        self._wait = wait
        self._is_greeted = False
        self._is_set_up = False

    def take(self, line):
        message = message_in(line)
        if not self._is_greeted:
            return self._greet(message)
        if message is not None:
            getattr(self, f"_on_{message['type']}")(message)
        return True

    def _greet(self, message):
        if message is None or message["type"] != "hello":
            return False
        self._is_greeted = True
        self._say({"type": "ready", "version": VERSION, "proof": proof_for(message["secret"])})
        return True

    def _on_hello(self, _message):
        return

    def _on_ping(self, _message):
        self._say({"type": "pong"})

    def _on_setup(self, message):
        if self._is_set_up or self._uses.were_ever_allowed():
            return
        self._is_set_up = True
        wrong = next((name for name, is_right in SETTINGS.items() if not is_right(message[name])), None)
        if wrong:
            self._answer_setup(wrong)
        else:
            self._set_up({name: message[name] for name in SETTINGS}, self._answer_setup)

    def _answer_setup(self, wrong=None):
        self._is_set_up = wrong is None
        self._say({"type": "unset", "why": wrong} if wrong else {"type": "set"})

    def _on_allow(self, message):
        self._uses.allow(message["use"], message["mode"], message["id"])

    def _on_answer(self, message):
        self._answer(message["ask"], message["allowed"])

    def _on_wait(self, message):
        self._wait(message["ask"], message["seconds"])

    def _on_stop(self, message):
        self._uses.stop(message["use"], message["id"])
