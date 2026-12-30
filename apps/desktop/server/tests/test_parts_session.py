import hashlib
import hmac
import io
import json
import threading

import pytest
from parts_parent import HELLO, SECRET
from process.allowed import NotAllowed
from process.parts_session import MAX_LINE_BYTES, Session, lines_from
from process.parts_uses import Uses

SETUP = {"type": "setup", "address": "http://arty-server:8081/v1", "key": "k", "voice": "bf_emma", "data": "/data"}
READY = {"type": "ready", "version": 2, "proof": hmac.new(SECRET.encode(), b"starfire-arty-parts:ready", hashlib.sha256).hexdigest()}


def allow(use="listen", mode="until-stopped", number=2):
    return {"type": "allow", "use": use, "mode": mode, "id": number}


def stop(use="listen", number=2):
    return {"type": "stop", "use": use, "id": number}


def stopped(use="listen", number=2):
    return {"type": "stopped", "use": use, "id": number}


class Conversation:
    def __init__(self):
        self.answers = []
        self.said, self.begun, self.setups, self.closed = [], [], [], []
        self.uses = Uses(self.said.append, self.begun.append, self.closed.append)
        self.session = Session(self.said.append, self.uses, self._set_up, lambda *answer: self.answers.append(answer),
                               lambda *wait: self.answers.append(wait))

    def _set_up(self, settings, answer):
        self.setups.append(settings)
        answer()

    def take(self, message):
        line = message if isinstance(message, bytes) else json.dumps(message).encode()
        before = len(self.said)
        return self.session.take(line), self.said[before:]

    def seen(self):
        return len(self.begun), len(self.setups), len(self.closed), len(self.answers), self.uses.is_open("listen"), dict(self.uses._last)


STATES = {
    "before hello": [],
    "greeted": [HELLO],
    "set up": [HELLO, SETUP],
    "listening": [HELLO, SETUP, allow()],
    "stopped": [HELLO, SETUP, allow(), stop()],
}
AFTER_HELLO = [name for name in STATES if name != "before hello"]


def in_state(name):
    conversation = Conversation()
    for message in STATES[name]:
        assert conversation.take(message)[0]
    return conversation


WRONG = {
    "not json": b"allow listen",
    "empty": b"",
    "not utf-8": b'{"type":"ping\xff"}',
    "a list": b"[]",
    "a number": b"1",
    "deep": b"[" * 60000,
    "no type": {"use": "listen"},
    "type is a list": {"type": ["ping"]},
    "unknown type": {"type": "shutdown"},
    "a python name": {"type": "__init__"},
    "a program's line": {"type": "used", "use": "listen", "id": 2},
    "ping with more": {"type": "ping", "id": 1},
    "a name twice": b'{"type":"allow","use":"look","use":"listen","mode":"once","id":9}',
    "allow without mode": {"type": "allow", "use": "listen", "id": 9},
    "allow with more": {**allow(number=9), "seconds": 600},
    "allow unknown use": allow(use="camera", number=9),
    "allow unknown mode": allow(mode="forever", number=9),
    "allow id zero": allow(number=0),
    "allow id true": allow(number=True),
    "allow id text": allow(number="9"),
    "allow id fraction": allow(number=9.0),
    "allow id too big": allow(number=2 ** 53),
    "allow use list": allow(use=["listen"], number=9),
    "answer without ask": {"type": "answer", "allowed": True},
    "answer without allowed": {"type": "answer", "ask": 1},
    "answer with more": {"type": "answer", "ask": 1, "allowed": True, "always": True},
    "answer of 1": {"type": "answer", "ask": 1, "allowed": 1},
    "answer as text": {"type": "answer", "ask": 1, "allowed": "true"},
    "answer of null": {"type": "answer", "ask": 1, "allowed": None},
    "answer to text": {"type": "answer", "ask": "1", "allowed": True},
    "answer to zero": {"type": "answer", "ask": 0, "allowed": True},
    "answer to true": {"type": "answer", "ask": True, "allowed": True},
    "answer to a list": {"type": "answer", "ask": [1], "allowed": True},
    "answer twice in one": b'{"type":"answer","ask":1,"allowed":false,"allowed":true}',
    "the program's question": {"type": "ask", "ask": 1, "use": "press", "id": 1, "title": "a", "words": "b", "until": 5},
    "the program's withdraw": {"type": "withdraw", "ask": 1},
    "the program's words": {"type": "told", "kind": "note", "words": "a"},
    "stop unknown use": stop(use="camera"),
    "stop without id": {"type": "stop", "use": "listen"},
    "setup without key": {name: value for name, value in SETUP.items() if name != "key"},
    "setup without data": {name: value for name, value in SETUP.items() if name != "data"},
    "setup with more": {**SETUP, "remote": "https://a"},
    "hello of another version": {**HELLO, "version": 1},
    "hello version true": {**HELLO, "version": True},
    "hello short secret": {**HELLO, "secret": "00"},
    "hello capital secret": {**HELLO, "secret": SECRET.upper()},
}


@pytest.mark.parametrize("message", WRONG.values(), ids=WRONG)
@pytest.mark.parametrize("state", AFTER_HELLO)
def test_a_wrong_line_changes_nothing_and_gets_no_answer(state, message):
    conversation = in_state(state)
    before = conversation.seen()
    assert conversation.take(message) == (True, [])
    assert conversation.seen() == before


@pytest.mark.parametrize("message", [*WRONG.values(), SETUP, {"type": "ping"}, allow(), stop()])
def test_a_first_line_that_is_not_hello_ends_the_program_without_an_answer(message):
    conversation = in_state("before hello")
    assert conversation.take(message) == (False, [])
    assert conversation.seen()[:3] == (0, 0, 0)


RIGHT = {
    "hello": (HELLO, {state: [] for state in AFTER_HELLO}),
    "ping": ({"type": "ping"}, {state: [{"type": "pong"}] for state in AFTER_HELLO}),
    "setup": (SETUP, {"greeted": [{"type": "set"}], "set up": [], "listening": [], "stopped": []}),
    "allow": (allow(), {state: [] for state in AFTER_HELLO}),
    "allow, newer": (allow(number=3), {state: [] for state in AFTER_HELLO}),
    "allow, older": (allow(number=1), {"listening": [], "stopped": []}),
    "stop": (stop(), {"greeted": [], "set up": [], "listening": [stopped()], "stopped": [stopped()]}),
    "stop, earlier use": (stop(number=1), {"greeted": [], "set up": [], "listening": [stopped(number=1)], "stopped": [stopped(number=1)]}),
    "stop, use never allowed": (stop(number=7), {state: [] for state in AFTER_HELLO}),
    "stop, other use": (stop(use="look"), {state: [] for state in AFTER_HELLO}),
}


@pytest.mark.parametrize("name,state", [(name, state) for name, (_message, states) in RIGHT.items() for state in states])
def test_every_message_in_every_state_gets_its_answer(name, state):
    message, answers = RIGHT[name]
    assert in_state(state).take(message) == (True, answers[state])


def test_hello_is_answered_with_the_proof():
    assert in_state("before hello").take(HELLO) == (True, [READY])


@pytest.mark.parametrize("state,message,begins", [
    ("greeted", allow(), 1), ("set up", allow(), 1), ("listening", allow(), 0), ("listening", allow(number=3), 0),
    ("stopped", allow(), 0), ("stopped", allow(number=1), 0), ("stopped", allow(number=3), 1), ("listening", allow(use="look", number=1), 1)])
def test_only_a_new_allow_of_a_closed_use_begins_one(state, message, begins):
    conversation = in_state(state)
    before = len(conversation.begun)
    conversation.take(message)
    assert len(conversation.begun) - before == begins


def test_settings_are_taken_once():
    conversation = in_state("set up")
    conversation.take({**SETUP, "address": "http://elsewhere/v1"})
    assert conversation.setups == [{name: value for name, value in SETUP.items() if name != "type"}]


@pytest.mark.parametrize("name,values", [
    ("address", ["http://a b", "", 1, "a" * 2001]), ("key", ["a\nb", "", None, "k" * 4097]),
    ("voice", ["../bf_emma", "bf_emma\n", ["bf_emma"], "emma"]), ("data", ["/a\nb", "/a\u202eb", 1, "/" * 4097])])
def test_a_wrong_setting_is_named_and_a_right_one_may_follow(name, values):
    for value in values:
        conversation = in_state("greeted")
        assert conversation.take({**SETUP, name: value})[1] == [{"type": "unset", "why": name}]
        assert conversation.setups == []
        assert conversation.take(SETUP)[1] == [{"type": "set"}]


def test_settings_after_the_first_allow_are_not_taken():
    conversation = in_state("greeted")
    conversation.take(allow())
    assert conversation.take(SETUP) == (True, [])
    assert conversation.setups == []


def test_no_second_setup_is_taken_while_the_first_is_checked():
    conversation, waiting = in_state("greeted"), []
    conversation.session._set_up = lambda settings, answer: waiting.append(answer)
    assert conversation.take(SETUP) == conversation.take(SETUP) == (True, [])
    waiting.pop()("unreachable")
    assert waiting == []
    assert conversation.said[-1] == {"type": "unset", "why": "unreachable"}
    conversation.take(SETUP)
    assert len(waiting) == 1


def test_an_earlier_stop_leaves_the_newer_use_open():
    conversation = in_state("listening")
    conversation.take(stop(number=1))
    assert conversation.uses.is_open("listen")


def test_a_line_over_64_kb_is_one_wrong_line_and_the_next_is_read():
    longest = b"x" * MAX_LINE_BYTES + b"\n"
    sent = longest + b"y" * (MAX_LINE_BYTES + 1) + b"\n" + b"z" * (MAX_LINE_BYTES * 5) + b"\nnext\n" + b"cut off"
    assert list(lines_from(io.BytesIO(sent))) == [longest, b"", b"", b"next\n", b""]


def test_stopped_is_said_only_when_nothing_holds_the_use():
    conversation = in_state("listening")
    with conversation.uses.held(conversation.begun[0]):
        assert conversation.take(stop()) == (True, [])
        assert conversation.take(stop()) == (True, [])
        with pytest.raises(NotAllowed), conversation.uses.held(conversation.begun[0]):
            pass
    assert conversation.said[-1:] == [stopped()]
    assert conversation.said.count(stopped()) == 1


def test_one_use_ends_by_itself():
    said, over = [], threading.Event()
    uses = Uses(lambda message: (said.append(message), over.set()), lambda use: None, lambda use: None, seconds=0.05)
    uses.allow("press", "once", 1)
    assert over.wait(5)
    assert said == [{"type": "used", "use": "press", "id": 1}]
    assert not uses.is_open("press")


def test_one_use_is_one_step():
    conversation = in_state("set up")
    conversation.take(allow(use="press", mode="once"))
    with conversation.uses.step(["press"]):
        with pytest.raises(NotAllowed), conversation.uses.step(["press"]):
            pass
    assert conversation.said[-1] == {"type": "used", "use": "press", "id": 2}
    with pytest.raises(NotAllowed), conversation.uses.step(["press"]):
        pass


def test_a_step_of_one_use_does_not_run_under_the_next():
    conversation = in_state("set up")
    conversation.take(allow(use="look"))
    with conversation.uses.step(["look"]):
        conversation.take(stop(use="look"))
        conversation.take(allow(use="look", number=3))
        with pytest.raises(NotAllowed), conversation.uses.gate("look"):
            pass


def test_no_other_thread_borrows_a_step():
    conversation = in_state("set up")
    conversation.take(allow(use="look"))
    refused = []

    def borrow():
        try:
            conversation.uses.gate("look")
        except NotAllowed:
            refused.append(True)

    with conversation.uses.step(["look"]):
        thread = threading.Thread(target=borrow)
        thread.start()
        thread.join()
    assert refused == [True]
