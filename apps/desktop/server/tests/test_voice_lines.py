import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server
from process import brain
from process.text_func.speech import SentenceSplitter

LINE = "Let me check your calendar."
BUSY = "I'm searching the web."


def text(content):
    return {"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]}


def busy(line):
    return {"choices": [], "arty": {"busy_line": {"text": line}}}


class FakeStream:
    status_code = 200

    def __init__(self, events):
        self.events = events

    def iter_lines(self, decode_unicode=False):
        for event in self.events:
            yield "data: " + json.dumps(event)
        yield "data: [DONE]"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def ask(monkeypatch, tmp_path):
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain.tools, "definitions", lambda request_text=None: [])
    monkeypatch.setattr(arty_server, "synthesize", lambda words: (words.encode(), []))
    sent = []

    def asked(events, speak=True):
        def post(*args, **kwargs):
            sent.append(kwargs["json"])
            return FakeStream(events)

        monkeypatch.setattr(brain.requests, "post", post)
        return [json.loads(line) for line in arty_server._stream_reply("What's on today?", speak=speak)]

    asked.sent = sent
    return asked


def kinds(events):
    return [event["type"] for event in events if event["type"] in ("busy", "chunk")]


def test_a_spoken_turn_asks_for_the_quick_first_words_and_the_busy_lines(ask):
    ask([text("Nothing today.")])
    assert (ask.sent[0]["arty_quick_first"], ask.sent[0]["arty_busy_voice"]) == (True, True)


def test_a_silent_turn_asks_for_neither(ask):
    ask([text("Nothing today.")], speak=False)
    assert not {"arty_quick_first", "arty_busy_voice"} & set(ask.sent[0])


def test_the_quick_first_words_go_out_before_the_rest_of_the_answer_is_there(ask, monkeypatch):
    seen = []

    def reply(*args, **kwargs):
        yield LINE
        seen.append("the brain was asked for more")
        yield "\n\nYou have two meetings."

    monkeypatch.setattr(brain, "llm_stream", reply)
    for line in arty_server._stream_reply("What's on today?"):
        event = json.loads(line)
        if event["type"] == "chunk":
            seen.append(event["speech"])
    assert seen == [LINE, "the brain was asked for more", "You have two meetings."]
    assert brain.load_history()[-1]["content"] == f"{LINE}\n\nYou have two meetings."


@pytest.mark.parametrize("piece", ["Let me", "It costs about 3.", "Here is the list (short.", "> A draft to copy.", "Hm."])
def test_only_a_whole_first_sentence_goes_out_early(piece):
    assert SentenceSplitter().feed_whole_sentence(piece) == []


def test_a_later_piece_waits_as_before():
    splitter = SentenceSplitter()
    assert splitter.feed_whole_sentence(LINE) == [LINE]
    assert splitter.feed_whole_sentence("\n\nYou have two meetings.") == []


def test_a_busy_line_is_spoken_and_never_kept(ask):
    events = ask([busy(BUSY), text("Two meetings today.")])
    assert kinds(events) == ["busy", "chunk"]
    spoken = next(event for event in events if event["type"] == "busy")
    assert spoken["audio"] and set(spoken) == {"type", "audio"}
    assert BUSY not in json.dumps([event for event in events if event is not spoken])
    assert events[-1]["reply"] == "Two meetings today." and events[-1]["chunks"] == 1
    assert BUSY not in json.dumps(brain.load_history())


def test_a_busy_line_never_follows_the_quick_first_words(ask):
    assert kinds(ask([text(LINE), busy(BUSY), text("\n\nYou have two meetings.")])) == ["chunk", "chunk"]


def test_a_busy_line_never_follows_the_beginning_of_an_answer_that_is_not_spoken_yet(ask):
    assert kinds(ask([text("You have"), busy(BUSY), text(" two meetings.")])) == ["chunk"]


@pytest.mark.parametrize("line", [None, 7, "", "   ", {"text": BUSY}])
def test_a_busy_line_without_words_is_nothing(ask, line):
    assert kinds(ask([busy(line), text("Two meetings today.")])) == ["chunk"]


def test_a_busy_line_that_has_no_voice_is_left_out(ask, monkeypatch):
    def broken(words):
        if words == BUSY:
            raise arty_server.TTSError("no voice")
        return words.encode(), []

    monkeypatch.setattr(arty_server, "synthesize", broken)
    assert kinds(ask([busy(BUSY), text("Two meetings today.")])) == ["chunk"]


def test_a_busy_line_does_not_cost_the_reply_its_numbers(ask):
    numbers = {"choices": [], "arty": {"model": "small", "steps": 1}}
    events = ask([text("Two meetings today."), numbers, busy(BUSY)])
    assert next(event for event in events if event["type"] == "numbers")["arty"]["model"] == "small"
