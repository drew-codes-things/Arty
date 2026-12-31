import json
import time
from pathlib import Path

import pytest
from parts_parent import HELLO, Parent, StandInBrain, unpacked_parts

SET = {"type": "set"}
LISTEN = {"type": "allow", "use": "listen", "mode": "once", "id": 1}
LISTENED = {"type": "used", "use": "listen", "id": 1}
STANDARD_FIELDS = {"model", "messages", "stream", "tools"}
STANDARD_MESSAGE_FIELDS = {"role", "content", "tool_calls", "tool_call_id"}


def unset(why):
    return {"type": "unset", "why": why}


def offered(name, **more):
    return {"id": f"home/{name}", "object": "model", "created": 0, "owned_by": "starfire", "available": True, **more}


@pytest.fixture
def folder(tmp_path):
    return unpacked_parts(tmp_path / "parts")


@pytest.fixture
def starfire(folder):
    opened = []

    def start(*listed, chosen=None, silent=(), replies=(), **more):
        brain, parent = StandInBrain(*replies), Parent(folder, **more)
        brain.listed, brain.silent = list(listed), {f"home/{name}" for name in silent}
        opened.append((parent, brain))
        if chosen:
            (Path(parent.data) / "arty_config.yaml").write_text(f"brain:\n  model: {json.dumps(chosen)}\n")
        parent.send(HELLO, brain.setup(parent.data))
        assert parent.next()["type"] == "ready"
        return parent, brain

    yield start
    for parent, brain in opened:
        parent.close()
        brain.close()


def asked_models(brain):
    return [body["model"] for _key, body in brain.requests]


@pytest.mark.parametrize("chosen,listed,model", [
    ("home/second", [offered("first"), offered("second"), offered("third", default=True)], "home/second"),
    (None, [offered("first"), offered("second", default=True)], "home/second"),
    ("home/gone", [offered("first"), offered("second", default=True)], "home/second"),
    (None, [offered("nomic-embed-text"), offered("off", available=False), offered("first"), offered("second")], "home/first"),
    (None, [offered("Arty")], "home/Arty")])
def test_the_chosen_model_then_the_standard_one_then_the_first_that_can_chat(starfire, chosen, listed, model):
    parent, brain = starfire(*listed, chosen=chosen)
    assert parent.next() == SET
    assert asked_models(brain) == [model]
    parent.send(LISTEN)
    assert parent.next() == LISTENED
    assert set(asked_models(brain)) == {model}
    assert ("answer", "All is well.") in parent.told


def test_the_next_model_is_taken_when_the_first_does_not_answer(starfire):
    parent, brain = starfire(offered("first"), offered("second"), silent=["first"])
    assert parent.next() == SET
    assert asked_models(brain) == ["home/first", "home/second"]


@pytest.mark.parametrize("listed,chosen", [
    ([offered("first", default=True), offered("second")], None), ([offered("first"), offered("second")], "home/first")])
def test_a_chosen_or_standard_model_that_does_not_answer_is_named_and_no_other_is_taken(starfire, listed, chosen):
    parent, brain = starfire(*listed, chosen=chosen, silent=["first"])
    assert parent.next() == unset("noanswer")
    assert asked_models(brain) == ["home/first"]
    assert len(parent.told) == 1 and "starfire's model home/first didn't answer" in parent.told[0][1]
    brain.silent = set()
    parent.send(brain.setup(parent.data))
    assert parent.next() == SET


@pytest.mark.parametrize("answer", ["", "   ", {"reasoning_content": "Hm."}, {"content": None}])
def test_an_answer_without_a_word_fails_the_setup(starfire, answer):
    parent, _brain = starfire(offered("first", default=True), replies=[answer])
    assert parent.next() == unset("noanswer")


@pytest.mark.parametrize("listed,words", [
    ([], "offers no model for this app key"), ([{"id": 5}, "x"], "offers no model for this app key"),
    ([offered("nomic-embed-text"), offered("off", available=False)], "None of the models")])
def test_no_model_at_all_is_said_in_plain_words(starfire, listed, words):
    parent, brain = starfire(*listed)
    assert parent.next() == unset("nomodel")
    assert [kind for kind, _words in parent.told] == ["note"] and words in parent.told[0][1]
    assert brain.requests == []


def test_starfire_gets_the_standard_fields_only(starfire):
    parent, brain = starfire(offered("first"))
    assert parent.next() == SET
    for number in (1, 2):
        parent.send({**LISTEN, "id": number})
        assert parent.next() == {**LISTENED, "id": number}
    assert len(brain.requests) == 3
    for _key, body in brain.requests:
        assert set(body) <= STANDARD_FIELDS
        assert all(set(message) <= STANDARD_MESSAGE_FIELDS for message in body["messages"])


def test_artys_own_brain_is_asked_nothing_more_and_gets_what_it_got_before(starfire):
    parent, brain = starfire({"id": "Arty"}, {"id": "arty/other"})
    assert parent.next() == SET
    assert brain.requests == []
    parent.send(LISTEN)
    assert parent.next() == LISTENED
    (_key, body), = brain.requests
    assert body["model"] == "Arty"
    assert {"client", "chat_id", "features"} <= set(body) and "time" in body["messages"][-1]


@pytest.mark.parametrize("listed,seen_by", [([{"id": "Arty"}], "qwen2.5vl:7b"), ([offered("first")], "home/first")])
def test_the_picture_goes_to_a_model_that_is_there(folder, listed, seen_by):
    brain, parent = StandInBrain(), Parent.with_a_screen(folder)
    brain.listed = listed
    parent.send(HELLO, brain.setup(parent.data), {"type": "ping"})
    while parent.next() != SET:
        continue
    parent.send({"type": "allow", "use": "look", "mode": "once", "id": 1})
    assert parent.next() == {"type": "used", "use": "look", "id": 1}
    assert f"picture sent to {seen_by}\n" in parent.all_notes()
    parent.close()
    brain.close()


def test_a_model_that_keeps_the_line_open_ends_in_time(monkeypatch):
    from process import starfire_model
    from process.connection import Connection

    brain = StandInBrain(delay=2.0)
    brain.listed = [offered("first")]
    monkeypatch.setattr(starfire_model, "ANSWER_SECONDS", 0.2)
    with pytest.raises(starfire_model.NoModel) as problem:
        starfire_model.settle(Connection(brain.setup("")["address"], "key"))
    assert problem.value.why == "noanswer"
    brain.close()


def test_a_list_that_cannot_be_read_is_not_called_empty():
    from process import starfire_model
    from process.connection import Connection

    with pytest.raises(starfire_model.NoModel) as problem:
        starfire_model.settle(Connection("http://127.0.0.1:9/v1", "key"))
    assert problem.value.why == "unreachable"


def test_the_log_names_neither_address_nor_key_when_a_model_cannot_be_reached(capsys):
    from process import starfire_model
    from process.connection import Connection

    home = Connection("http://127.0.0.1:9/v1", "a-key-for-the-examples")
    assert starfire_model._says_a_word(home, "home/first", time.monotonic() + 5) is False
    told = capsys.readouterr().out
    assert "'home/first' could not be asked: ConnectionError" in told
    assert not any(private in told for private in ("127.0.0.1", "port=9", home.api_key))
