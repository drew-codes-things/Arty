import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server
from process import brain
from process import reply_steps


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def step(number, state="done", label="Searched the web", kind="search", **more):
    return {"id": number, "kind": kind, "label": label, "state": state, "start_ms": 0, "ms": 1200, **more}


class FakeResponse:
    status_code = 200

    def __init__(self, events):
        self.events = events

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def iter_lines(self, decode_unicode=False):
        yield from (f"data: {json.dumps(event)}" for event in self.events)
        yield "data: [DONE]"


def answering(monkeypatch, *events):
    sent = []

    def post(url, json=None, **options):
        sent.append(json)
        return FakeResponse(events)

    monkeypatch.setattr(brain.requests, "post", post)
    monkeypatch.setattr(brain.route, "base", lambda: "http://brain.example/v1")
    monkeypatch.setattr(brain.route, "access_headers", lambda: {})
    monkeypatch.setattr(brain, "chat_id", lambda: "a" * 24)
    return sent


def drained(generator):
    pieces = []
    while True:
        try:
            pieces.append(next(generator))
        except StopIteration as finished:
            return pieces, finished.value


def test_the_brain_is_asked_for_steps_and_they_stay_out_of_the_report(monkeypatch):
    timeline = {"steps": [step(1)], "ms": 1300}
    sent = answering(monkeypatch,
                     {"choices": [], "arty": {"step": step(1, "running")}},
                     {"choices": [{"delta": {"content": "Found it."}}]},
                     {"choices": [{"delta": {}}], "arty": {"model": "example", "timeline": timeline}})
    pieces, message = drained(brain._stream([{"role": "user", "content": "find it"}], None))
    assert sent[0]["arty_steps"] is True
    assert [piece.step["state"] for piece in pieces if isinstance(piece, brain.StepNews)] == ["running"]
    assert [piece.timeline for piece in pieces if isinstance(piece, brain.RoundSteps)] == [timeline]
    assert message["arty"] == {"model": "example"}


def test_an_older_brain_adds_nothing_to_the_stream(monkeypatch):
    answering(monkeypatch, {"choices": [{"delta": {"content": "Hello."}}], "arty": {"model": "example"}})
    pieces, message = drained(brain._stream([{"role": "user", "content": "hi"}], None))
    assert pieces == ["Hello."]
    assert message["arty"] == {"model": "example"}


def test_steps_of_later_rounds_follow_the_earlier_ones():
    steps = reply_steps.ReplySteps()
    first = steps.take(step(1, "running"))
    steps.end_round({"steps": [step(1)], "ms": 5})
    second = steps.take(step(1, label="Read a page", kind="read"))
    assert second["id"] > first["id"]
    assert [kept["label"] for kept in steps.finished()["steps"]] == ["Searched the web", "Read a page"]


def test_late_repeated_unnumbered_and_broken_steps_are_harmless():
    steps = reply_steps.ReplySteps()
    assert steps.take(step(2, label="Second"))
    assert steps.take(step(1, label="First"))
    assert steps.take(step(1, label="First")) is None
    for broken in (None, "step", [], {}, {"label": 7}, {"label": "   "}):
        assert steps.take(broken) is None
    unnumbered = {"label": "No number", "kind": "mystery", "state": "done", "ms": float("inf"), "results": True}
    assert steps.take(unnumbered)["state"] == "done"
    assert steps.take(unnumbered) is None
    kept = steps.finished()["steps"]
    assert [one["label"] for one in kept] == ["First", "Second", "No number"]
    assert kept[2]["ms"] is None and "results" not in kept[2]


def test_a_step_that_lost_its_words_replaces_what_was_shown():
    steps = reply_steps.ReplySteps()
    steps.take(step(1, "running", detail="tallest lighthouse"))
    emptied = steps.take({"id": 1, "kind": "search", "state": "running", "start_ms": 0, "ms": None})
    assert emptied == {"id": 1, "kind": "search", "label": "", "state": "running", "ms": None}
    assert "lighthouse" not in json.dumps(steps.finished())


def read_again(state, label="Reading a page", **more):
    return step(1, state, label=label, kind="read", **more)


def test_a_step_that_runs_again_is_running_again_and_a_stop_interrupts_it():
    steps = reply_steps.ReplySteps()
    steps.take(read_again("running"))
    steps.take(read_again("done", "Read a page"))
    again = steps.take(read_again("running", count=2))
    assert (again["state"], again["label"], again["count"]) == ("running", "Reading a page", 2)
    kept = steps.finished()["steps"]
    assert [(one["state"], one["label"], one["count"]) for one in kept] == [("failed", "Reading a page", 2)]


def test_a_lost_connection_during_a_second_run_is_kept_as_interrupted(monkeypatch):
    def pieces(clock):
        yield brain.StepNews(read_again("running"))
        yield brain.StepNews(read_again("done", "Read a page"))
        yield brain.StepNews(read_again("running", count=2))
        raise brain.BrainError("Lost the connection.")

    events, saved = run_reply(monkeypatch, pieces)
    assert [event["step"]["state"] for event in events if event["type"] == "step"] == ["running", "done", "running"]
    assert [one["state"] for one in saved[0]["timeline"]["steps"]] == ["failed"]


def test_a_step_in_an_unknown_state_is_never_shown_as_done():
    steps = reply_steps.ReplySteps()
    for state in ("odd", None, "DONE", 3):
        assert steps.take(step(1, state)) is None
    assert steps.finished() is None
    steps.take(step(1, "running"))
    assert steps.take(step(1, "cancelled")) is None
    assert [one["state"] for one in steps.finished()["steps"]] == ["failed"]


def test_thousands_of_steps_are_capped_and_stored_within_a_limit():
    steps = reply_steps.ReplySteps()
    pages = [{"title": "t" * 500, "url": "https://example.com/" + "p" * 400}] * 50
    accepted = [steps.take(step(number, label="l" * 500, detail="d" * 500, pages=pages)) for number in range(5000)]
    assert sum(1 for one in accepted if one) == reply_steps.MAX_STEPS
    kept = steps.finished()
    assert len(kept["steps"]) == reply_steps.MAX_STEPS
    assert len(kept["steps"][0]["label"]) == reply_steps.LABEL_CHARS
    assert len(json.dumps(kept)) <= reply_steps.MAX_STORED_CHARS + reply_steps.MAX_STEPS * 100


def test_a_broken_character_from_the_brain_can_still_be_saved():
    steps = reply_steps.ReplySteps()
    steps.take(step(1, label="bad \ud800 text", detail="\udfff"))
    json.dumps(steps.finished(), ensure_ascii=False).encode("utf-8")


def test_a_step_left_running_is_settled():
    steps = reply_steps.ReplySteps()
    steps.take(step(1, "running", kind="thinking", label="Thinking"))
    steps.take(step(2, "running"))
    assert [one["state"] for one in steps.finished()["steps"]] == ["done", "failed"]


def run_reply(monkeypatch, pieces, clock=None):
    saved = []

    def reply(user_text, note="", arty_started=False):
        yield from pieces(clock)

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(kwargs))
    if clock:
        monkeypatch.setattr(arty_server.reply_steps.ReplySteps.__init__, "__defaults__", (clock,))
    events = [json.loads(line) for line in arty_server._stream_reply("find it", speak=False)]
    return events, saved


def test_the_window_gets_the_steps_and_they_are_kept_with_the_reply(monkeypatch):
    def pieces(clock):
        yield brain.StepNews(step(1, "running"))
        clock.now += 12
        yield brain.RoundSteps({"steps": [step(1)], "ms": 3})
        yield "Done."

    events, saved = run_reply(monkeypatch, pieces, Clock())
    assert [event["type"] for event in events] == ["start", "step", "step", "chunk", "timeline", "done"]
    assert events[-2]["timeline"]["ms"] == 12000
    assert saved[0]["timeline"] == events[-2]["timeline"]


def test_a_failed_reply_keeps_the_steps_it_got(monkeypatch):
    def pieces(clock):
        yield brain.StepNews(step(1, "running"))
        raise brain.BrainError("Lost the connection.")

    events, saved = run_reply(monkeypatch, pieces)
    assert [event["type"] for event in events] == ["start", "step", "timeline", "error"]
    assert saved[0]["timeline"]["steps"][0]["state"] == "failed"


def test_without_steps_a_reply_is_sent_and_kept_as_before(monkeypatch):
    def pieces(clock):
        yield "Done."

    events, saved = run_reply(monkeypatch, pieces)
    assert [event["type"] for event in events] == ["start", "chunk", "done"]
    assert "timeline" not in saved[0]


def test_steps_go_with_the_chat_and_are_never_sent_back_to_the_brain(monkeypatch, tmp_path):
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    brain.save_turn("find it", "Done.", timeline={"steps": [step(1)], "ms": 1})
    assert brain.load_history()[-1]["timeline"]["ms"] == 1
    sent, _ = brain._as_sent(brain.load_history())
    assert all("timeline" not in message for message in sent)
    brain.reset_history()
    assert brain.load_history() == []


def test_a_failed_step_stays_failed_through_the_window_and_the_stored_reply(monkeypatch):
    def pieces(clock):
        yield brain.StepNews(step(1, "running"))
        yield brain.StepNews(step(1, "failed"))
        yield brain.RoundSteps({"steps": [step(1, "failed")], "ms": 3})
        yield "Done."

    events, saved = run_reply(monkeypatch, pieces)
    assert [event["step"]["state"] for event in events if event["type"] == "step"] == ["running", "failed"]
    assert [one["state"] for one in saved[0]["timeline"]["steps"]] == ["failed"]
