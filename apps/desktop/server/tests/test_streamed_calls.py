import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from process import brain

SHUTDOWN_POLL_SECONDS = 0.02
OPEN, TYPE, LOOK = "computer_open", "computer_type", "computer_look"
NOTES, FILES = '{"app": "Notes"}', '{"app": "Files"}'
KEY, DOWN = "computer_key", '{"keys": "Down"}'
DONE = "data: [DONE]"
BROKE_OFF = "The answer broke off in the middle of a step, so I didn't do that step."


def piece(arguments=None, name=None, **more):
    function = {**({} if name is None else {"name": name}), **({} if arguments is None else {"arguments": arguments})}
    return {**more, "function": function}


def event(*pieces, finish=None, **delta):
    return "data: " + json.dumps({"choices": [{"index": 0, "delta": {**delta, **({"tool_calls": list(pieces)} if pieces else {})},
                                               "finish_reason": finish}]})


def answer(*deltas, finish="tool_calls", end=DONE):
    lines = [event(*(delta if isinstance(delta, tuple) else (delta,))) for delta in deltas]
    return lines + ([event(finish=finish)] if finish else []) + ([end] if end else [])


def words(text):
    return [event(content=text), event(finish="stop"), DONE]


class StandInServer:
    def __init__(self):
        self.answers, self.asked = [], []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                stand_in.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for line in stand_in.answers.pop(0):
                    self.wfile.write(f"{line}\n\n".encode())
                    self.wfile.flush()

            def log_message(self, *_arguments):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, args=(SHUTDOWN_POLL_SECONDS,), daemon=True).start()


@pytest.fixture
def server(monkeypatch, tmp_path):
    stand_in = StandInServer()
    monkeypatch.setattr(brain, "_base", lambda: stand_in.address)
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    stand_in.ran, stand_in.judged = [], []
    monkeypatch.setattr(brain.tools, "needs_ok", lambda name, arguments, consented: stand_in.judged.append((name, arguments)))
    monkeypatch.setattr(brain.tools, "run", lambda name, arguments, card=None: stand_in.ran.append((name, arguments)) or "done")
    yield stand_in
    stand_in.server.shutdown()
    stand_in.server.server_close()


def said(server, *answers):
    server.answers = [*answers]
    return "".join(brain.llm_stream("open my notes"))


WAYS = {
    "id and name once": ([piece("", OPEN, index=0, id="a"), piece('{"app": ', index=0), piece('"Notes"}', index=0)], [(OPEN, NOTES)]),
    "id and name repeated": ([piece('{"app": ', OPEN, index=0, id="a"), piece('"Notes"}', OPEN, index=0, id="a"),
                              piece("", OPEN, index=0, id="a")], [(OPEN, NOTES)]),
    "id and name empty later": ([piece('{"app": ', OPEN, index=0, id="a"), piece('"Notes"}', "", index=0, id="")], [(OPEN, NOTES)]),
    "id and name null later": ([piece(None, OPEN, index=0, id="a"),
                                {"index": 0, "id": None, "function": {"name": None, "arguments": NOTES}}], [(OPEN, NOTES)]),
    "id comes later": ([piece('{"app": ', OPEN, index=0), piece('"Notes"}', index=0, id="a")], [(OPEN, NOTES)]),
    "two calls mixed": ([piece('{"app": ', OPEN, index=0, id="a"), piece('{"app": ', OPEN, index=1, id="b"),
                         (piece('"Files"}', index=1), piece('"Notes"}', index=0))], [(OPEN, NOTES), (OPEN, FILES)]),
    "two calls mixed, by id": ([piece('{"app": ', OPEN, id="a"), piece('{"app": ', OPEN, id="b"), piece('"Notes"}', id="a"),
                                piece('"Files"}', id="b")], [(OPEN, NOTES), (OPEN, FILES)]),
    "no index": ([piece('{"app": ', OPEN, id="a"), piece('"Notes"}'), piece('{"app": ', OPEN, id="b"), piece('"Files"}')],
                 [(OPEN, NOTES), (OPEN, FILES)]),
    "no index and no id": ([piece('{"app": ', OPEN), piece('"Notes"}', OPEN), piece('{"app": ', OPEN), piece('"Files"}')],
                           [(OPEN, NOTES), (OPEN, FILES)]),
    "null index": ([piece(NOTES, OPEN, index=None, id="a"), piece(FILES, OPEN, index=None, id="b")], [(OPEN, NOTES), (OPEN, FILES)]),
    "whole calls": ([(piece(NOTES, OPEN, index=0, id="a"), piece(FILES, OPEN, index=1, id="b"))], [(OPEN, NOTES), (OPEN, FILES)]),
    "whole calls, one index, two ids": ([piece(NOTES, OPEN, index=0, id="a"), piece(NOTES, OPEN, index=0, id="b")], [(OPEN, NOTES)] * 2),
    "whole calls, one index, no ids": ([piece(NOTES, OPEN, index=0), piece(FILES, OPEN, index=0)], [(OPEN, NOTES), (OPEN, FILES)]),
    "two alike in one event, no index and no id": ([(piece(DOWN, KEY), piece(DOWN, KEY))], [(KEY, DOWN)] * 2),
    "two alike in one event, sent again": ([(piece(DOWN, KEY), piece(DOWN, KEY)), (piece(DOWN, KEY), piece(DOWN, KEY))], [(KEY, DOWN)] * 2),
    "one by one, then both in one event": ([piece(NOTES, OPEN), piece(DOWN, KEY), (piece(NOTES, OPEN), piece(DOWN, KEY))],
                                           [(OPEN, NOTES), (KEY, DOWN)]),
    "the first alone, then both in one event": ([piece(NOTES, OPEN), (piece(NOTES, OPEN), piece(DOWN, KEY))], [(OPEN, NOTES), (KEY, DOWN)]),
    "one alone, then two alike in one event": ([piece(DOWN, KEY), (piece(DOWN, KEY), piece(DOWN, KEY))], [(KEY, DOWN)] * 2),
    "both in one event, then the other way round": ([(piece(NOTES, OPEN), piece(DOWN, KEY)), (piece(DOWN, KEY), piece(NOTES, OPEN))],
                                                    [(OPEN, NOTES), (KEY, DOWN)]),
    "one without arguments and one whole, sent again": ([(piece("", LOOK), piece(DOWN, KEY)), (piece("", LOOK), piece(DOWN, KEY))],
                                                        [(LOOK, "{}"), (KEY, DOWN)]),
    "in pieces, then whole beside another": ([piece('{"app": ', OPEN), piece('"Notes"}'), (piece(NOTES, OPEN), piece(DOWN, KEY))],
                                             [(OPEN, NOTES), (KEY, DOWN)]),
    "the rest of one beside the start of the next with the same name": (
        [piece("", TYPE), (piece('{"text": "hi"}'), piece("", LOOK), piece("", TYPE)), (piece('{"text": "bye"}'), piece(DOWN, KEY))],
        [(TYPE, '{"text": "hi"}'), (LOOK, "{}"), (TYPE, '{"text": "bye"}'), (KEY, DOWN)]),
    "a call that got its arguments beside one without": ([piece("", LOOK), (piece('{"app": "Notes"}'), piece("", LOOK))],
                                                         [(LOOK, NOTES), (LOOK, "{}")]),
    "halves that begin alike": ([piece('{"app": ', OPEN), (piece('"Notes"}'), piece('{"app": ', OPEN)), piece('"Files"}')],
                                [(OPEN, NOTES), (OPEN, FILES)]),
    "with ids, then both without in one event": ([piece(NOTES, OPEN, id="a"), piece(DOWN, KEY, id="b"), (piece(NOTES, OPEN), piece(DOWN, KEY))],
                                                 [(OPEN, NOTES), (KEY, DOWN)]),
    "with indexes, then both without in one event": (
        [piece(NOTES, OPEN, index=0), piece(DOWN, KEY, index=1), (piece(NOTES, OPEN), piece(DOWN, KEY))], [(OPEN, NOTES), (KEY, DOWN)]),
    "two alike with ids, then both without in one event": ([piece(DOWN, KEY, id="a"), piece(DOWN, KEY, id="b"), (piece(DOWN, KEY), piece(DOWN, KEY))],
                                                           [(KEY, DOWN)] * 2),
    "arguments after a call that was named again, ids": (
        [piece("", LOOK, id="a"), piece("", KEY, id="b"), (piece("", LOOK), piece(NOTES)), piece(DOWN, id="b")], [(LOOK, NOTES), (KEY, DOWN)]),
    "arguments after a call that was named again, indexes": (
        [piece("", LOOK, index=0), piece("", KEY, index=1), (piece("", LOOK), piece(NOTES)), piece(DOWN, index=1)], [(LOOK, NOTES), (KEY, DOWN)]),
    "arguments after a call that was named again, no marks": (
        [(piece("", LOOK), piece("", KEY)), (piece("", LOOK), piece(NOTES), piece("", KEY), piece(DOWN))], [(LOOK, NOTES), (KEY, DOWN)]),
    "no arguments said in two ways": ([(piece("{}", LOOK), piece(DOWN, KEY)), (piece("", LOOK), piece(DOWN, KEY))], [(LOOK, "{}"), (KEY, DOWN)]),
    "the same arguments for two tools, one sent again": ([piece(NOTES, OPEN), (piece(NOTES, OPEN), piece(NOTES, LOOK))],
                                                         [(OPEN, NOTES), (LOOK, NOTES)]),
    "the same arguments for two tools, the other one first": ([piece(NOTES, OPEN), (piece(NOTES, LOOK), piece(NOTES, OPEN))],
                                                              [(OPEN, NOTES), (LOOK, NOTES)]),
    "named again by its index, then arguments without a mark": (
        [piece("", LOOK, index=0), piece("", KEY, index=1), piece("", LOOK, index=0), piece(NOTES), piece(DOWN, index=1)],
        [(LOOK, NOTES), (KEY, DOWN)]),
    "alike under a new id beside another": ([piece(DOWN, KEY, id="a"), (piece(DOWN, KEY, id="b"), piece(NOTES, OPEN, id="c"))],
                                            [(KEY, DOWN), (KEY, DOWN), (OPEN, NOTES)]),
    "two without arguments in one event": ([(piece("", LOOK), piece("", LOOK))], [(LOOK, "{}")] * 2),
    "alike in two events, no index and no id": ([piece(DOWN, KEY), piece(DOWN, KEY)], [(KEY, DOWN)]),
    "two alike in one event with one id": ([(piece(DOWN, KEY, index=0, id="a"), piece(DOWN, KEY, index=0, id="a"))], [(KEY, DOWN)]),
    "a whole call twice": ([piece(NOTES, OPEN, index=0, id="a"), piece(NOTES, OPEN, index=0, id="a")], [(OPEN, NOTES)]),
    "a whole call twice, two indexes": ([piece(NOTES, OPEN, index=0, id="a"), piece(NOTES, OPEN, index=1, id="a")], [(OPEN, NOTES)]),
    "the whole call after its pieces": ([piece('{"app": ', OPEN, index=0, id="a"), piece('"Notes"}', index=0),
                                         piece(NOTES, OPEN, index=0, id="a")], [(OPEN, NOTES)]),
    "arguments as an object": ([piece({"app": "Notes"}, OPEN, index=0, id="a")], [(OPEN, NOTES)]),
    "an empty object first": ([piece("{}", OPEN, index=0, id="a"), piece('{"app": ', index=0), piece('"Notes"}', index=0)], [(OPEN, NOTES)]),
    "an empty object first, name repeated": ([piece("{}", OPEN, index=0), piece('{"app": ', OPEN, index=0), piece('"Notes"}', OPEN, index=0)],
                                             [(OPEN, NOTES)]),
    "an empty object first, then the whole": ([piece({}, OPEN, index=0, id="a"), piece(NOTES, OPEN, index=0, id="a")], [(OPEN, NOTES)]),
    "an empty object alone": ([piece("{}", LOOK, index=0, id="a"), piece("", index=0)], [(LOOK, "{}")]),
    "an empty object and another call, no index": ([piece("{}", OPEN), piece(NOTES, OPEN)], [(OPEN, "{}"), (OPEN, NOTES)]),
    "an empty object and another call, two ids": ([piece("{}", OPEN, index=0, id="a"), piece(NOTES, OPEN, index=0, id="b")],
                                                  [(OPEN, "{}"), (OPEN, NOTES)]),
    "a new id on every piece": ([piece("", OPEN, index=0, id="a"), piece('{"app": ', index=0, id="b"), piece('"Notes"', index=0, id="c"),
                                 piece("}", index=0, id="d"), piece("", index=0, id="e")], [(OPEN, NOTES)]),
    "a new id on every piece, name repeated": ([piece('{"app": ', OPEN, index=0, id="a"), piece('"Notes"}', OPEN, index=0, id="b")],
                                               [(OPEN, NOTES)]),
    "a new id on every piece, two calls": ([piece('{"app": ', OPEN, index=0, id="a"), piece('{"app": ', OPEN, index=1, id="b"),
                                            piece('"Notes"}', index=0, id="c"), piece('"Files"}', index=1, id="d")],
                                           [(OPEN, NOTES), (OPEN, FILES)]),
    "a new id on every piece, an object inside": ([piece('{"app": ', OPEN, index=0, id="a"), piece("{}", OPEN, index=0, id="b"),
                                                   piece("}", OPEN, index=0, id="c")], [(OPEN, '{"app": {}}')]),
    "a new id on every piece after an empty object": ([piece("{}", OPEN, index=0, id="a"), piece('{"app": ', index=0, id="b"),
                                                       piece('"Notes"}', index=0, id="c")], [(OPEN, NOTES)]),
    "two calls in pieces, one index, two ids": ([piece('{"app": ', OPEN, index=0, id="a"), piece('"Notes"}', index=0, id="a"),
                                                 piece('{"app": ', OPEN, index=0, id="b"), piece('"Files"}', index=0, id="b")],
                                                [(OPEN, NOTES), (OPEN, FILES)])}


@pytest.mark.parametrize("pieces,ran", WAYS.values(), ids=WAYS)
def test_a_call_in_pieces_runs_as_one(server, pieces, ran):
    assert said(server, answer(*pieces), words("Done.")) == "Done."
    assert server.ran == ran
    assert server.judged == ran
    *_, called, first, = server.asked[1]["messages"][:-len(ran) + 1 or None]
    assert [(call["function"]["name"], call["function"]["arguments"]) for call in called["tool_calls"]] == ran
    ids = [call["id"] for call in called["tool_calls"]]
    assert all(ids) and len(set(ids)) == len(ids)
    assert first["tool_call_id"] == ids[0]


def test_a_reason_or_the_end_mark_alone_ends_an_answer(server):
    whole = piece(NOTES, OPEN, index=0, id="a")
    for ended in (answer(whole, end=None), answer(whole, finish=None), answer(whole, finish="stop")):
        assert said(server, ended, words("Done.")) == "Done."
    assert len(server.ran) == 3


BLANKS = {"empty": "", "none": None, "spaces": "  \n", "null": "null", "empty list": []}


@pytest.mark.parametrize("blank", BLANKS.values(), ids=BLANKS)
@pytest.mark.parametrize("ends", [{}, {"finish": "stop"}, {"finish": None}, {"end": None}], ids=["tool_calls", "stop", "only done", "only a reason"])
def test_a_finished_call_without_arguments_runs_with_none_when_the_tool_needs_none(server, blank, ends):
    assert said(server, answer(piece(blank, LOOK, index=0, id="a"), **ends), words("Done.")) == "Done."
    assert server.ran == server.judged == [(LOOK, "{}")]


@pytest.mark.parametrize("blank", BLANKS.values(), ids=BLANKS)
@pytest.mark.parametrize("tool,ends", [(TYPE, {}), (LOOK, {"finish": "length"}), (LOOK, {"finish": "content_filter"}), (LOOK, {"finish": None, "end": None})],
                         ids=["needs arguments", "length limit", "filtered", "broke off"])
def test_a_call_without_arguments_stays_cut_when_they_are_needed_or_may_be_lost(server, blank, tool, ends):
    assert said(server, answer(piece(blank, tool, index=0, id="a"), **ends), words("Sorry.")) == f"{BROKE_OFF}\n\nSorry."
    assert server.ran == server.judged == []


def test_two_calls_without_arguments_both_run(server):
    pieces = [piece("", LOOK, index=0, id="a"), piece("", "computer_apps", index=0, id="b"), piece("", "computer_apps", index=0, id="c")]
    assert said(server, answer(*pieces), words("Done.")) == "Done."
    assert server.ran == [(LOOK, "{}"), ("computer_apps", "{}"), ("computer_apps", "{}")]


CUT = piece('{"app": "No', OPEN, index=0, id="a")
WHOLE = piece(NOTES, OPEN, index=0, id="a")
BROKEN = {
    "the stream ends early": answer(CUT, finish=None, end=None), "the stream ends after a whole call": answer(WHOLE, finish=None, end=None),
    "a length limit": answer(CUT, finish="length"), "a length limit before the arguments": answer(piece("", OPEN, index=0, id="a"), finish="length"),
    "a length limit after a whole call": answer(WHOLE, finish="length"),
    "an error in the stream": [event(WHOLE), 'data: {"error": {"message": "gone"}}', DONE],
    "cut although it says it ended": answer(CUT), "no arguments": answer(piece("", TYPE, index=0, id="a")),
    "arguments that are a list": answer(piece("[1]", OPEN, index=0, id="a")), "null as arguments": answer(piece("null", TYPE, index=0, id="a")),
    "an empty object and then a cut one": answer(piece("{}", OPEN, index=0, id="a"), piece('{"app": "No', index=0)),
    "a new id on every piece and cut": answer(piece('{"app": ', OPEN, index=0, id="a"), piece('"No', index=0, id="b")),
    "pieces of two tools": answer(piece('{"app": ', OPEN, index=0, id="a"), piece('"Notes"}', TYPE, index=0, id="b")),
    "a cut call before a whole one": answer(CUT, piece(FILES, OPEN, index=0, id="b")),
    "no name": answer(piece(NOTES, index=0, id="a")),
    "two different texts for one call": answer(WHOLE, piece(FILES, OPEN, index=0, id="a")),
    "a whole call beside a cut one": answer(WHOLE, piece('{"app"', OPEN, index=1, id="b"))}


@pytest.mark.parametrize("broken", BROKEN.values(), ids=BROKEN)
def test_a_call_that_stays_cut_never_runs_and_may_be_tried_again(server, broken):
    assert said(server, broken, answer(WHOLE), words("Done.")) == f"{BROKE_OFF}\n\nDone."
    assert server.ran == server.judged == [(OPEN, NOTES)]
    messages = server.asked[1]["messages"]
    called = next(message for message in messages if message.get("tool_calls"))["tool_calls"]
    results = [message for message in messages if message["role"] == "tool"]
    assert [result["tool_call_id"] for result in results] == [call["id"] for call in called]
    assert all("Nothing was done" in result["content"] for result in results)
    assert all(isinstance(json.loads(call["function"]["arguments"]), dict) and call["function"]["name"] for call in called)


def test_an_answer_that_keeps_breaking_off_ends_after_the_usual_three(server):
    broken = [answer(piece('{"app": "' + "x" * length, OPEN, index=0, id="a"), finish="length") for length in range(4)]
    assert said(server, *broken) == BROKE_OFF
    assert len(server.asked) == brain.STUCK_REPEATS
    assert server.ran == []


def test_words_before_a_broken_step_stay_apart_from_what_is_said_about_it(server):
    broken = [event(content="Opening it."), *answer(CUT, finish="length")]
    assert said(server, broken, words("Sorry.")) == f"Opening it.\n\n{BROKE_OFF}\n\nSorry."


def test_an_answer_of_words_alone_that_is_cut_is_left_as_it_was(server):
    assert said(server, [event(content="Once upon"), event(finish="length"), DONE]) == "Once upon"


def test_the_card_shows_the_finished_command_that_runs(server, monkeypatch):
    whole = json.dumps({"command": "echo hello && rm -rf ~/Documents"})
    asked = []
    monkeypatch.undo()
    monkeypatch.setattr(brain, "_base", lambda: server.address)
    monkeypatch.setattr(brain, "load_history", lambda: [])
    monkeypatch.setattr(brain, "chat_id", lambda: "a" * 24)
    monkeypatch.setattr(brain.confirm, "wait", lambda ask: asked.append(ask) or True)
    monkeypatch.setattr(brain.tools, "run", lambda name, arguments, card=None: server.ran.append((name, arguments, card)) or "done")
    pieces = [piece(whole[:28], "computer_run_command", index=0, id="a"), piece(whole[28:40], index=0), piece(whole[40:], index=0)]
    server.answers = [answer(*pieces), words("Done.")]
    cards = [part.label for part in brain.llm_stream("tidy up") if isinstance(part, brain.Activity) and part.confirm]
    assert len(cards) == len(asked) == 1 and "rm -rf ~/Documents" in cards[0]
    assert server.ran == [("computer_run_command", whole, cards[0])]
