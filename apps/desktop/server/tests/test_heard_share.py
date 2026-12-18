import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server

FIRST = "The first sentence is short."
SECOND = "The second sentence is much longer and keeps going for a good while before it stops."
THIRD = "This last sentence is never reached by the person listening to the answer at all."
HALF = 0.5


def interrupted_reply(monkeypatch, chunks, share):
    saved = []

    def reply(user_text, note="", arty_started=False):
        yield f"{FIRST} "
        yield f"{SECOND} "
        yield "This "
        arty_server.interrupt(arty_server.InterruptIn(chunks=chunks, share=share))
        yield THIRD[len("This "):]

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(args))
    events = [json.loads(line) for line in arty_server._stream_reply("tell me", speak=False)]
    return events, saved[0][1]


def test_the_sentence_cut_off_keeps_only_the_words_that_were_played(monkeypatch):
    events, heard = interrupted_reply(monkeypatch, 1, HALF)
    second_words = SECOND.split()
    assert events[-1]["type"] == "interrupted"
    assert heard == f"{FIRST} {' '.join(second_words[:len(second_words) // 2])}..."
    assert events[-1]["reply"] == heard


def test_without_a_share_only_whole_sentences_count_as_before(monkeypatch):
    _, heard = interrupted_reply(monkeypatch, 1, 0.0)
    assert heard == f"{FIRST}..."


def test_a_share_of_nothing_before_the_first_sentence_keeps_nothing(monkeypatch):
    _, heard = interrupted_reply(monkeypatch, 0, 0.0)
    assert heard == ""


def test_the_share_must_be_a_fraction_of_one_sentence():
    with pytest.raises(ValidationError):
        arty_server.InterruptIn(chunks=1, share=1.5)
    with pytest.raises(ValidationError):
        arty_server.InterruptIn(chunks=1, share=-0.1)
    assert arty_server.InterruptIn(chunks=2).share == 0.0
