import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server
from process import brain

CARD = {"id": "0123456789abcdef", "call_id": "call_git1", "tool": "computer_run_command", "kind": "diff", "title": "Changes",
        "text": "--- a/app.py\n+++ b/app.py\n-print('hi')\n+print('hello')", "cut": False}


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


def text_chunk(text):
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}


def streamed(monkeypatch, events, **options):
    sent = {}

    def record(*args, **kwargs):
        sent.update(kwargs["json"])
        return FakeStream(events)

    monkeypatch.setattr(brain.requests, "post", record)
    return list(brain._stream([{"role": "user", "content": "what changed?"}], None, **options)), sent


def events_of(stream):
    return [json.loads(line) for line in stream]


def test_a_spoken_reply_tells_the_brain_and_a_typed_one_does_not(monkeypatch):
    _, spoken = streamed(monkeypatch, [text_chunk("Hi.")], spoken=True)
    _, typed = streamed(monkeypatch, [text_chunk("Hi.")])
    assert spoken[brain.SPOKEN_FIELD] is True
    assert brain.SPOKEN_FIELD not in typed


def test_a_card_from_the_brain_comes_through_before_the_words(monkeypatch):
    pieces, _ = streamed(monkeypatch, [{"choices": [{"index": 0, "delta": {}, "finish_reason": None}], "arty_result_card": CARD},
                                       text_chunk("Two lines changed.")], spoken=True)
    cards = [piece for piece in pieces if isinstance(piece, brain.ResultCard)]
    assert [card.card for card in cards] == [CARD]
    assert pieces.index(cards[0]) < pieces.index("Two lines changed.")
    assert "".join(pieces) == "Two lines changed."


def test_the_window_gets_the_card_and_it_is_kept_out_of_the_spoken_words(monkeypatch):
    saved = []
    asked = {}

    def reply(user_text, note="", arty_started=False, spoken=False):
        asked["spoken"] = spoken
        yield brain.ResultCard(CARD)
        yield "Two lines changed."

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append((args, kwargs)))
    monkeypatch.setattr(arty_server, "synthesize", lambda text: (b"", []))
    events = events_of(arty_server._stream_reply("what changed in my project?"))
    assert asked["spoken"] is True
    assert {"type": "result_card", "card": CARD} in events
    assert saved[0][0][1] == "Two lines changed."


def test_a_typed_reply_does_not_ask_for_cards(monkeypatch):
    asked = []

    def reply(user_text, note="", arty_started=False, **options):
        asked.append(options)
        yield "Done."

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: None)
    events_of(arty_server._stream_reply("what changed?", speak=False))
    assert asked == [{}]


def test_a_step_that_was_not_run_shows_no_card_with_the_note_for_the_model(monkeypatch):
    for note in (brain.DECLINED_STEP, brain.WITHDRAWN_STEP, brain.UNANSWERED_STEP):
        monkeypatch.setattr(brain.requests, "post", lambda *args, **kwargs: FakeStream([{"arty_result_card": CARD}, text_chunk("Fine.")]))
        asked = [{"role": "user", "content": "what changed?"}, {"role": "tool", "tool_call_id": CARD["call_id"], "content": note}]
        assert [str(piece) for piece in brain._stream(asked, None)] == ["Fine."]
        ran = [asked[0], {**asked[1], "content": "two lines"}]
        assert any(isinstance(piece, brain.ResultCard) for piece in brain._stream(ran, None))
