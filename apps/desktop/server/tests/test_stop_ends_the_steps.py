import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient

import arty_server
from conftest import run_in_a_reply
from process import brain, browser, confirm, screen_control
from process.tools import computer, registry, session
from test_brain import FakeStream, call, delta
from test_screen_control import FakeWatch

WINDOW = {"X-Arty-Token": arty_server.TOKEN}
client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
SOON_SECONDS = 5
QUESTION = "Let Arty send this to Sam?"
LABEL = "sending a message to Sam"
SENT = "Sent to Sam in Discord. Look at the screen to check it went."
pytestmark = pytest.mark.real_screen_control


def press_stop():
    return client.post("/interrupt", json={"chunks": 0}, headers=WINDOW).json()


def eventually(happened):
    deadline = time.monotonic() + SOON_SECONDS
    while not happened():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.fixture
def control(monkeypatch):
    monkeypatch.setattr(screen_control, "enabled", lambda: True)
    monkeypatch.setattr(screen_control, "SETTLE_SECONDS", 0.01)
    monkeypatch.setattr(screen_control, "INJECTION_GAP_SECONDS", 0.02)
    made = screen_control.Control(make_watch=FakeWatch)
    monkeypatch.setattr(screen_control, "control", made)
    is_over = threading.Event()

    def acknowledge():
        while not is_over.wait(0.005):
            made.indicator_shown(made.state()["session"])
    threading.Thread(target=acknowledge, daemon=True).start()
    yield made
    is_over.set()


class Turn:
    def __init__(self):
        self.saved, self.events = [], []

    def ask(self, text):
        thread = threading.Thread(target=self._read, args=(text,), daemon=True)
        thread.start()
        return thread

    def _read(self, text):
        for line in arty_server._stream_reply(text, speak=False):
            self.events.append(json.loads(line))

    @property
    def card(self):
        return next((event["id"] for event in self.events if event["type"] == "confirm"), None)

    @property
    def shown(self):
        return "".join(event["text"] for event in self.events if event["type"] == "chunk")


@pytest.fixture
def turn(monkeypatch, tmp_path):
    made = Turn()
    replies = []

    def stream(messages, offer, lead="", **options):
        reply = replies.pop(0) if replies else {"content": "Next answer.", "tool_calls": []}
        if reply["content"]:
            yield lead + reply["content"]
        return reply

    made.replies = replies
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain, "_stream", stream)
    monkeypatch.setattr(brain, "save_turn", lambda *args, **kwargs: made.saved.append(args))
    monkeypatch.setattr(registry, "describe", lambda name, arguments: (LABEL, "computer"))
    monkeypatch.setattr(registry, "needs_ok", lambda name, arguments, consented: QUESTION)
    return made


def tool(monkeypatch, step):
    monkeypatch.setitem(registry._HANDLERS, "computer_send_message", (step, lambda: True))


def allowed(turn, *names):
    turn.replies.append({"content": "", "tool_calls": [call(name, {}) for name in names or ("computer_send_message",)]})
    thread = turn.ask("tell sam")
    eventually(lambda: turn.card)
    confirm.answer(turn.card, True)
    return thread


def test_key_presses_end_at_the_stop_and_stay_ended_beside_the_next_question(monkeypatch, control, turn):
    pressed = []

    def type_on():
        def step():
            for key in range(500):
                control.inject(lambda key=key: pressed.append(key))
            return "Typed it all."
        return control.run(step)

    tool(monkeypatch, type_on)
    old = allowed(turn)
    eventually(lambda: len(pressed) > 2)
    began = time.monotonic()
    press_stop()
    old.join(SOON_SECONDS)
    at_the_stop = len(pressed)
    assert time.monotonic() - began < 1
    assert control.state()["reason"] == screen_control.STOPPED_BY_BUTTON
    turn.ask("and now?").join(SOON_SECONDS)
    control.run(lambda: control.inject(lambda: None))
    time.sleep(0.3)
    assert len(pressed) == at_the_stop
    assert "Stopped: you pressed Stop" in turn.shown and turn.saved[0][1] == turn.shown.removesuffix("Next answer.").strip()


def test_a_message_that_waits_between_two_keys_is_not_sent_once_the_next_question_has_the_screen(monkeypatch, control, turn):
    pressed = []
    is_looking, may_go_on, is_over = threading.Event(), threading.Event(), threading.Event()

    def send():
        def step():
            control.inject(lambda: pressed.append("text"))
            is_looking.set()
            may_go_on.wait(SOON_SECONDS)
            control.inject(lambda: pressed.append("return"))
        try:
            return control.run(step)
        finally:
            is_over.set()

    monkeypatch.setattr(arty_server, "OUTCOME_WAIT_SECONDS", 0.2)
    tool(monkeypatch, send)
    old = allowed(turn)
    assert is_looking.wait(SOON_SECONDS)
    press_stop()
    old.join(SOON_SECONDS)
    assert "isn't known" in turn.saved[0][1]
    turn.ask("and now?").join(SOON_SECONDS)
    assert control.run(lambda: control.inject(lambda: "mine")) == "mine"
    may_go_on.set()
    assert is_over.wait(SOON_SECONDS)
    assert pressed == ["text"]


def test_a_message_that_had_gone_out_is_told_in_the_window_and_the_saved_chat(monkeypatch, turn):
    is_sending, may_end = threading.Event(), threading.Event()

    def send():
        is_sending.set()
        may_end.wait(SOON_SECONDS)
        return SENT

    tool(monkeypatch, send)
    old = allowed(turn)
    assert is_sending.wait(SOON_SECONDS)
    press_stop()
    may_end.set()
    old.join(SOON_SECONDS)
    assert f"{LABEL}: {SENT}" in turn.shown
    assert turn.saved[0][1] == turn.shown.strip()
    assert turn.events[-1]["type"] == "interrupted"


@pytest.fixture
def chat_app(monkeypatch):
    monkeypatch.setattr(computer, "can_control", lambda: True)
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: False)
    monkeypatch.setattr(session, "front_window", lambda: ("Discord", "general"))
    monkeypatch.setattr(computer, "_front_window_id", lambda: "0x3")
    monkeypatch.setattr(computer, "_private_typing_refusal", lambda text: None)
    monkeypatch.setattr(computer, "SWITCHER_SECONDS", 0)
    monkeypatch.setattr(computer, "CONVERSATION_SECONDS", 0)
    monkeypatch.setattr(computer, "_switcher_open", lambda: True)
    monkeypatch.setattr(computer, "_open_conversation", lambda: "Sam")


def stop_once_entered(monkeypatch, wanted):
    entered = []

    def enter(what):
        entered.append(what)
        if "".join(entered) == wanted:
            press_stop()

    monkeypatch.setattr(computer, "_type_route", enter)
    monkeypatch.setattr(computer, "_press_route", lambda mods, key, named: enter(f"<{'+'.join([*mods, key])}>"))
    return entered


TYPED_AND_TOLD = [
    ("one\ntwo\nthree and more", "one\ntwo\n",
     "Already typed: 2 lines, with Enter pressed after each, which may have sent them."),
    ("hello yo\nand more of it", "hello yo\nand mor",
     "Already typed: 1 line, with Enter pressed after it, which may have sent it, then 7 characters of the next line."),
    ("just one line of it", "just one", "Already typed: 8 characters. Enter was not pressed."),
    ("one\ntwo\n", "one\ntwo\n", "That was 2 lines, with Enter pressed after each, which may have sent them."),
]


@pytest.mark.parametrize("text, typed, told", TYPED_AND_TOLD)
def test_a_stop_while_typing_tells_how_many_lines_were_typed_and_that_enter_was_pressed(monkeypatch, control, turn, chat_app,
                                                                                        text, typed, told):
    entered = stop_once_entered(monkeypatch, typed)
    tool(monkeypatch, lambda: computer.computer_type(text))
    allowed(turn).join(SOON_SECONDS)
    assert "".join(entered) == typed
    assert turn.saved[0][1].endswith(told) and turn.shown.strip() == turn.saved[0][1]


@pytest.mark.parametrize("step, told", [
    (lambda: computer.computer_click(x=5, y=9), "Nothing was clicked."),
    (lambda: computer.computer_key("ctrl+s"), "Nothing was pressed."),
    (lambda: computer.computer_scroll("down"), "Nothing was scrolled."),
    (lambda: computer.computer_type("hello"), "Nothing was typed."),
])
@pytest.mark.parametrize("is_begun", [True, False])
def test_a_stop_before_the_first_press_tells_that_nothing_was_done(monkeypatch, control, turn, chat_app, step, told, is_begun):
    guard = control._begin

    def begin():
        if not is_begun:
            press_stop()
        guard()

    monkeypatch.setattr(control, "_begin", begin)
    monkeypatch.setattr(computer, "_guard_front", press_stop)
    tool(monkeypatch, step)
    allowed(turn).join(SOON_SECONDS)
    assert turn.saved[0][1].endswith(told if is_begun else "Nothing was done.")


def test_typing_that_fails_partway_tells_what_was_typed_before(monkeypatch, control, chat_app):
    typed = []

    def fail_at_the_third(piece):
        if len(typed) == 2:
            raise RuntimeError("xdotool failed")
        typed.append(piece)

    monkeypatch.setattr(computer, "_type_route", fail_at_the_third)
    answer = computer.computer_type("line one\nand line two")
    assert answer.startswith("xdotool failed. Already typed: 1 line, with Enter pressed after it")
    assert "7 characters of the next line. A few more characters may have gone in." in answer


@pytest.mark.parametrize("text, told", [
    ("hello", "xdotool didn't answer. Part of the text may have been typed."),
    ("yes\nand", "xdotool didn't answer. Part of the text may have been typed, and Enter may have been pressed, which may have sent it."),
    ("hello yo\nand", "xdotool didn't answer. Already typed: 8 characters. A few more characters may have gone in, "
                      "and Enter may have been pressed, which may have sent it."),
])
def test_typing_that_fails_in_a_piece_tells_that_part_of_it_may_have_gone_in(monkeypatch, control, chat_app, text, told):
    def fail_at_the_last(piece):
        if text.endswith(piece):
            raise RuntimeError("xdotool didn't answer")

    monkeypatch.setattr(computer, "_type_route", fail_at_the_last)
    assert computer.computer_type(text) == told


def test_typing_that_is_refused_before_it_begins_is_not_said_to_have_typed(monkeypatch, control, chat_app):
    def refuse():
        raise PermissionError("Not here.")

    monkeypatch.setattr(computer, "_guard_front", refuse)
    assert computer.computer_type("yes\nand") == "Not here."


LONG_TITLE = "a long title " * 21


@pytest.mark.parametrize("title", [LONG_TITLE, "two\nlines"])
def test_a_title_never_cuts_off_that_enter_was_pressed(monkeypatch, control, turn, chat_app, title):
    monkeypatch.setattr(session, "front_window", lambda: ("Discord", title))
    stop_once_entered(monkeypatch, "one\ntwo\n")
    tool(monkeypatch, lambda: computer.computer_type("one\ntwo\n"))
    allowed(turn).join(SOON_SECONDS)
    assert "into Discord: " in turn.saved[0][1]
    assert turn.saved[0][1].endswith("That was 2 lines, with Enter pressed after each, which may have sent them.")


def test_the_title_of_a_window_that_came_to_the_front_never_cuts_off_what_was_typed(monkeypatch, control, turn, chat_app):
    entered = []

    def enter(piece):
        entered.append(piece)
        monkeypatch.setattr(computer, "_front_window_id", lambda: "0x4")
        monkeypatch.setattr(session, "front_window", lambda: ("Mail", LONG_TITLE))

    def type_and_stop():
        try:
            return computer.computer_type("one\ntwo\nthree")
        finally:
            press_stop()

    monkeypatch.setattr(computer, "_type_route", enter)
    tool(monkeypatch, type_and_stop)
    allowed(turn).join(SOON_SECONDS)
    assert entered == ["one\ntwo\n"]
    assert "Already typed: 2 lines, with Enter pressed after each, which may have sent them." in turn.saved[0][1]


SENDING = "<ctrl+k>Sam<return>"
SENT_AND_TOLD = [
    ("<ctrl+k>", "Nothing was typed or sent."),
    ("<ctrl+k>Sam", "3 characters of the name went into the quick switcher. Nothing was sent."),
    (SENDING, "Enter was pressed in the quick switcher, but nothing of the message was typed or sent."),
    (f"{SENDING}running ", "8 of 12 characters of the message were typed, but Enter was not pressed, so it was not sent."),
    (f"{SENDING}running late", "12 of 12 characters of the message were typed, but Enter was not pressed, so it was not sent."),
    (f"{SENDING}running late<return>", SENT),
]


@pytest.mark.parametrize("entered_before, told", SENT_AND_TOLD)
def test_a_stop_while_sending_a_message_tells_how_far_it_got(monkeypatch, control, turn, chat_app, entered_before, told):
    entered = stop_once_entered(monkeypatch, entered_before)
    tool(monkeypatch, lambda: computer.computer_send_message("Discord", "Sam", "running late"))
    allowed(turn).join(SOON_SECONDS)
    assert "".join(entered) == entered_before
    assert turn.saved[0][1].endswith(told)


@pytest.mark.parametrize("fails_at, told", [
    ("Sam", "Part of the name may have gone into the quick switcher. Nothing was sent."),
    ("running ", "Part of the message may have been typed, but Enter was not pressed, so it was not sent."),
    ("late", "8 of 12 characters of the message were typed, but Enter was not pressed, so it was not sent. A few more characters may have gone in."),
])
def test_a_message_that_fails_in_a_piece_tells_that_part_of_it_may_have_gone_in(monkeypatch, control, chat_app, fails_at, told):
    def fail(piece):
        if piece == fails_at:
            raise RuntimeError("xdotool didn't answer")

    monkeypatch.setattr(computer, "_type_route", fail)
    monkeypatch.setattr(computer, "_press_route", lambda mods, key, named: None)
    assert computer.computer_send_message("Discord", "Sam", "running late") == f"Didn't finish sending: xdotool didn't answer. {told}"


def test_an_enter_that_fails_as_it_is_pressed_may_have_sent_the_message(monkeypatch, control, chat_app):
    pressed = []

    def fail_at_the_last_enter(mods, key, named):
        pressed.append(key)
        if pressed.count("return") == 2:
            raise RuntimeError("xdotool didn't answer")

    monkeypatch.setattr(computer, "_type_route", lambda piece: None)
    monkeypatch.setattr(computer, "_press_route", fail_at_the_last_enter)
    answer = computer.computer_send_message("Discord", "Sam", "running late")
    assert answer.endswith("Enter may have been pressed, so check whether it was sent.")


def test_an_app_opened_before_the_stop_is_not_said_to_have_a_new_document(monkeypatch, control, turn, chat_app):
    pressed = []
    monkeypatch.setattr(computer, "_find_app", lambda app: {"name": app})
    monkeypatch.setattr(computer, "_is_secret_entry", lambda entry: False)
    monkeypatch.setattr(computer, "_launch", lambda entry: press_stop())
    monkeypatch.setattr(computer, "_bring_forward", lambda app, settle: True)
    monkeypatch.setattr(computer, "_press_route", lambda mods, key, named: pressed.append(key))
    tool(monkeypatch, lambda: computer.computer_open("Kate", new_document=True))
    allowed(turn).join(SOON_SECONDS)
    assert pressed == []
    assert "Kate is open, but no new document was made. Stopped: you pressed Stop" in turn.saved[0][1]


@pytest.mark.parametrize("count, told", [
    (2, ["/home/me/note0.txt: put back", "/home/me/note1.txt: put back"]), (40, ["/home/me/note0.txt: put back", "more"]),
])
def test_a_step_on_several_files_is_told_file_by_file(monkeypatch, turn, count, told):
    lines = "\n".join(f"- /home/me/note{number}.txt: put back" for number in range(count))

    def undo():
        press_stop()
        return f"Undo of edit task 1234abcd:\n{lines}\nMore about it:\n- something else"

    tool(monkeypatch, undo)
    allowed(turn).join(SOON_SECONDS)
    kept = turn.saved[0][1]
    assert all(part in kept for part in told) and "something else" not in kept
    named = kept.count("put back")
    assert named == count or kept.endswith(f"; and {count - named} more")


def under_an_earlier_yes(monkeypatch, turn, first, later):
    done = []

    def step(name):
        def run():
            done.append(name)
            if name == later:
                press_stop()
            return f"{name} is done."
        return run

    for name in (first, later):
        monkeypatch.setitem(registry._HANDLERS, name, (step(name), lambda: True))
    monkeypatch.setattr(registry, "describe", lambda name, arguments: (f"working on {name}", "computer"))
    monkeypatch.setattr(registry, "needs_ok", lambda name, arguments, consented: None if consented else QUESTION)
    allowed(turn, first, later).join(SOON_SECONDS)
    assert done == [first, later]
    return turn.saved[0][1]


@pytest.mark.parametrize("first, later", [("computer_click", "computer_scroll"), ("chrome_read", "chrome_click")])
def test_a_step_under_an_earlier_yes_is_listed_with_the_allowed_ones(monkeypatch, turn, first, later):
    kept = under_an_earlier_yes(monkeypatch, turn, first, later)
    assert f"- working on {first}: {first} is done.\n- working on {later}: {later} is done." in kept


@pytest.mark.parametrize("first, later", [
    ("computer_click", "computer_read_file"), ("chrome_read", "computer_scroll"), ("computer_click", "computer_open"),
    ("computer_click", "chrome_read"),
])
def test_a_step_that_needed_no_yes_is_not_said_to_be_allowed(monkeypatch, turn, first, later):
    kept = under_an_earlier_yes(monkeypatch, turn, first, later)
    assert f"- working on {first}: {first} is done." in kept and later not in kept


def test_an_allowed_step_that_has_not_begun_is_not_done(monkeypatch, turn):
    sent = []
    tool(monkeypatch, lambda: sent.append("sent"))
    given = registry.consent_given

    def stop_right_after_the_yes(name, arguments):
        given(name, arguments)
        press_stop()

    monkeypatch.setattr(registry, "consent_given", stop_right_after_the_yes)
    allowed(turn).join(SOON_SECONDS)
    time.sleep(0.2)
    assert sent == []
    assert f"{LABEL}: not done" in turn.saved[0][1]


def test_the_steps_after_the_running_one_do_not_begin(monkeypatch, turn):
    begun = []
    is_running, may_end = threading.Event(), threading.Event()

    def first():
        begun.append("first")
        is_running.set()
        may_end.wait(SOON_SECONDS)
        return SENT

    tool(monkeypatch, first)
    monkeypatch.setitem(registry._HANDLERS, "computer_open", (lambda: begun.append("second"), lambda: True))
    old = allowed(turn, "computer_send_message", "computer_open")
    assert is_running.wait(SOON_SECONDS)
    press_stop()
    may_end.set()
    old.join(SOON_SECONDS)
    time.sleep(0.2)
    assert begun == ["first"]


@pytest.mark.skipif(sys.platform == "win32", reason="uses bash")
def test_a_command_that_runs_is_ended_and_said_to_be(monkeypatch, tmp_path, turn):
    marker = tmp_path / "went-on"
    monkeypatch.setitem(registry._HANDLERS, "computer_send_message",
                        (lambda: computer.computer_run_command(f"echo begun; sleep 1.5; touch {marker}"), lambda: True))
    old = allowed(turn)
    time.sleep(0.5)
    press_stop()
    old.join(SOON_SECONDS)
    assert "Stopped: you pressed Stop" in turn.saved[0][1]
    time.sleep(1.5)
    assert not marker.exists()


def test_a_browser_step_the_browser_has_not_fetched_is_never_handed_out(monkeypatch, turn):
    monkeypatch.setattr(browser, "_browsers", {})
    browser.next_command(0)
    tool(monkeypatch, lambda: browser._tool("click", str))
    old = allowed(turn)
    eventually(lambda: browser._waiting_for)
    press_stop()
    old.join(SOON_SECONDS)
    assert browser.next_command(0.1) is None
    assert "you pressed Stop" in turn.saved[0][1]


def test_nothing_is_asked_of_the_browser_after_the_stop(monkeypatch):
    monkeypatch.setattr(browser, "_browsers", {})
    browser.next_command(0)
    is_stopped = threading.Event()
    is_stopped.set()
    said = run_in_a_reply(lambda: browser._tool("click", str), is_stopped)
    assert browser.STOPPED_FIRST in said
    assert all(known["commands"].empty() for known in browser._browsers.values())


def test_a_browser_step_the_browser_has_fetched_is_waited_for(monkeypatch, turn):
    monkeypatch.setattr(browser, "_browsers", {})
    browser.next_command(0)
    tool(monkeypatch, lambda: browser._tool("click", lambda result: result["clicked"]))
    old = allowed(turn)
    command = browser.next_command(SOON_SECONDS)
    press_stop()
    time.sleep(0.3)
    browser.put_result(command["id"], {"clicked": "Clicked Send."})
    old.join(SOON_SECONDS)
    assert f"{LABEL}: Clicked Send." in turn.saved[0][1]


def test_stop_tells_the_brain_to_stop_the_turn_it_is_working_on(monkeypatch, tmp_path):
    posted = []
    is_asked, is_over = threading.Event(), threading.Event()

    class HangingStream(FakeStream):
        def iter_lines(self, decode_unicode=False):
            is_asked.set()
            is_over.wait(SOON_SECONDS)
            yield from self.lines

    def post(url, headers=None, **options):
        posted.append((url, headers))
        return FakeStream([]) if url.endswith("/stop") else HangingStream([delta(content="Sent it.")])

    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain, "save_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(brain.route, "base", lambda: "http://brain:8081/v1")
    monkeypatch.setattr(brain.requests, "post", post)
    old = Turn().ask("mail sam")
    assert is_asked.wait(SOON_SECONDS)
    press_stop()
    eventually(lambda: len(posted) > 1)
    old.join(SOON_SECONDS)
    is_over.set()
    (_, asked), (address, stopped) = posted[:2]
    turn_id = asked[brain.TURN_ID_HEADER]
    assert address == f"http://brain:8081/v1/chat/turns/{turn_id}/stop"
    assert stopped[brain.CHAT_ID_HEADER] == asked[brain.CHAT_ID_HEADER] == brain.chat_id()
    eventually(lambda: not brain._open_turns)
    press_stop()
    time.sleep(0.1)
    assert len(posted) == 2


def test_a_brain_that_answers_after_the_stop_is_told_to_stop_again(monkeypatch, tmp_path):
    asked, told = [], []
    is_asked = threading.Event()

    def post(url, headers=None, **options):
        if url.endswith("/stop"):
            told.append(headers[brain.TURN_ID_HEADER])
            return FakeStream([])
        asked.append(headers[brain.TURN_ID_HEADER])
        is_asked.set()
        eventually(lambda: told)
        return FakeStream([delta(content="Sent it.")])

    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain, "save_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(brain.route, "base", lambda: "http://brain:8081/v1")
    monkeypatch.setattr(brain.requests, "post", post)
    old = Turn().ask("mail sam")
    assert is_asked.wait(SOON_SECONDS)
    press_stop()
    old.join(SOON_SECONDS)
    eventually(lambda: len(told) > 1)
    assert told == asked * 2


def control_that_is_stopped(monkeypatch, at):
    is_stopped, waits = threading.Event(), []

    def reach(moment):
        if moment == at:
            is_stopped.set()

    def watch():
        reach("bar")
        return FakeWatch()

    def sleep(seconds):
        waits.append(seconds)
        reach("settle")

    monkeypatch.setattr(screen_control, "enabled", lambda: True)
    made = screen_control.Control(make_watch=watch, sleep=sleep)
    wait_for_the_bar = made._state.wait

    def show_the_bar(timeout):
        made._shown = True
        return wait_for_the_bar(0)

    monkeypatch.setattr(made._state, "wait", show_the_bar)
    reach("begin")
    done = []
    said = run_in_a_reply(lambda: made.run(lambda: done.append("clicked")), is_stopped)
    assert said == f"{screen_control.STOP_MESSAGES[screen_control.STOPPED_BY_BUTTON]} Nothing was done."
    assert done == []
    return made.state(), waits


def test_a_stopped_reply_does_not_begin_screen_control(monkeypatch):
    state, waits = control_that_is_stopped(monkeypatch, at="begin")
    assert (state["session"], waits) == (0, [])


def test_a_stop_as_the_bar_comes_up_takes_the_bar_away_again(monkeypatch):
    state, waits = control_that_is_stopped(monkeypatch, at="bar")
    assert (state["session"], state["active"], waits) == (1, False, [])


def test_a_stop_while_the_hands_go_off_the_keyboard_ends_the_step(monkeypatch):
    state, waits = control_that_is_stopped(monkeypatch, at="settle")
    assert state["session"] == 1 and screen_control.SETTLE_SECONDS in waits


def test_each_request_to_the_brain_has_a_turn_of_its_own(monkeypatch):
    turns = []
    monkeypatch.setattr(brain.requests, "post", lambda url, headers=None, **options: turns.append(headers[brain.TURN_ID_HEADER]) or FakeStream([]))
    for _ in range(2):
        list(brain._stream([{"role": "user", "content": "hi"}], None))
    assert len(set(turns)) == 2


def test_sound_that_is_finished_at_the_moment_of_the_stop_is_thrown_away(monkeypatch):
    def reply(user_text, note="", arty_started=False, spoken=False):
        yield "Here is the first part of the answer. And more. "

    def voice_that_ends_with_the_stop(text):
        press_stop()
        return b"wav", []

    monkeypatch.setattr(brain, "llm_stream", reply)
    monkeypatch.setattr(brain, "save_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(arty_server, "synthesize", voice_that_ends_with_the_stop)
    events = [json.loads(line) for line in arty_server._stream_reply("tell me", speak=True)]
    assert [event["type"] for event in events] == ["start", "interrupted"]


@pytest.mark.parametrize("ending", ["stopped", "gone"])
def test_the_source_of_a_reply_is_closed_when_the_reply_ends_early(monkeypatch, ending):
    closed = threading.Event()
    sources = []

    def pieces(user_text, look, note, **options):
        try:
            yield "Here is the first part of the answer. "
            yield "And here is some more of it. "
            yield "And more."
        finally:
            closed.set()

    def kept_source(*args, **options):
        sources.append(pieces(*args, **options))
        return sources[-1]

    monkeypatch.setattr(arty_server, "_pieces_after_a_look", kept_source)
    monkeypatch.setattr(brain, "save_turn", lambda *args, **kwargs: None)
    events = arty_server._stream_reply("tell me", speak=False)
    while json.loads(next(events))["type"] != "chunk":
        pass
    if ending == "stopped":
        press_stop()
    else:
        events.close()
    list(events)
    assert closed.wait(1)
