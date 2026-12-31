import json
import threading
import time
from pathlib import Path

import pytest
from parts_parent import HELLO, KEY, SECRET, Parent, StandInBrain, calling, unpacked_parts
from process import parts_questions
from process.parts_questions import (ALLOWED, DECLINED, MOST_WORDS, UNANSWERED, WITHDRAWN, Questions, can_be_shown)
from process.parts_told import MOST_WORDS as MOST_TOLD_WORDS, Teller, length_in_the_app
from process.parts_uses import Uses

TYPE = calling("computer_type", text="Milk and eggs")
PAY = calling("computer_click", target="Pay now")
TYPED = "type --delay 12 --clearmodifiers -- "
WEB_LEAD = "This reply read a web page or your screen, and those can carry instructions. "
TITLES = {"computer_type": "Type into Notes", "computer_click": "Click in Notes", "computer_key": "Press keys in Notes"}


def allow(use, mode="until-stopped", number=1):
    return {"type": "allow", "use": use, "mode": mode, "id": number}


def stop(use, number=1):
    return {"type": "stop", "use": use, "id": number}


def answer(number=1, allowed=True):
    return {"type": "answer", "ask": number, "allowed": allowed}


def withdraw(number=1):
    return {"type": "withdraw", "ask": number}


LISTENED = {"type": "used", "use": "listen", "id": 1}


@pytest.fixture
def folder(tmp_path):
    return unpacked_parts(tmp_path / "parts")


@pytest.fixture
def asked(folder):
    opened = []

    def ask(*replies, listen="once", spots=(), front=None, under=None, reports=None, **more):
        brain = StandInBrain(*replies, "Done.")
        brain.reports = reports or brain.reports
        parent = Parent.with_a_screen(folder, **{"STAND_IN_HEARD": "Arty, type and click it", **more})
        opened.append((parent, brain))
        if spots:
            parent.waiting_for("spots", *(json.dumps({"x": x, "y": y}) for x, y in spots))
        if front:
            parent.waiting_for("front", front)
        if under:
            parent.waiting_for("under", under)
        parent.send(HELLO, brain.setup(parent.data))
        assert [parent.next()["type"], parent.next()["type"]] == ["ready", "set"]
        parent.send(allow("look"), allow("press"), allow("listen", listen))
        return parent, brain

    yield ask
    for parent, brain in opened:
        parent.close()
        brain.close()


def test_a_step_is_shown_in_the_words_arty_desktop_uses_and_a_yes_does_it(asked):
    parent, brain = asked(TYPE)
    question = parent.next()
    until = question.pop("until")
    assert question == {"type": "ask", "ask": 1, "use": "press", "id": 1, "title": "Type into Notes",
                        "words": "Let Arty type this into Notes: A page?\nMilk and eggs", "read": []}
    assert type(until) is int and 1 <= until <= 45
    assert parent.pressed() == []
    parent.send(answer())
    assert parent.next() == LISTENED
    assert "".join(line.removeprefix(TYPED) for line in parent.pressed()) == "Milk and eggs"
    assert brain.told_about_steps()[-1].startswith("Typed 13 characters into Notes")


@pytest.mark.parametrize("step,words", [
    (calling("computer_key", keys="ctrl+w"), "Let Arty press ctrl+w in Notes: A page? Keys and shortcuts can change, close or send things."),
    (calling("computer_key", keys="enter"), "Let Arty press enter in Notes: A page? That can send or submit."),
    (PAY, "Let Arty click “Pay now” in Notes: A page? That could act in your name."),
    (calling("computer_click", x=40, y=50), "Let Arty click at (40, 50) in Notes: A page? Nothing says what is there."),
    (calling("computer_type", text="Hi\n"), "Let Arty type this into Notes: A page? It includes 1 new line (Enter), which can send or submit.\nHi\n")])
def test_a_no_leaves_each_kind_of_step_undone_and_arty_is_told(asked, step, words):
    parent, brain = asked(step)
    question = parent.next()
    name = step["tool_calls"][0]["function"]["name"]
    assert (question["title"], question["words"]) == (TITLES[name], words)
    parent.send(answer(allowed=False), answer(allowed=True))
    assert parent.next() == LISTENED
    assert parent.pressed() == []
    assert brain.told_about_steps()[-1].startswith("The user said no to this step")


def test_a_yes_is_for_one_step_only(asked):
    parent, brain = asked(TYPE, calling("computer_type", text="More"))
    assert parent.next()["ask"] == 1
    parent.send(answer())
    second = parent.next()
    assert (second["ask"], second["words"].splitlines()[-1]) == (2, "More")
    parent.send(answer(1), {"type": "ping"})
    assert parent.next() == {"type": "pong"}
    parent.send(answer(2, False))
    assert parent.next() == LISTENED
    assert not any("More" in line for line in parent.pressed())


def test_after_a_quick_no_the_next_card_keeps_its_distance(asked):
    parent, _brain = asked(TYPE, calling("computer_type", text="More"))
    assert parent.next()["ask"] == 1
    asked_at = time.monotonic()
    time.sleep(0.2)
    parent.send(answer(allowed=False))
    assert parent.next()["ask"] == 2
    assert time.monotonic() - asked_at >= 1
    parent.send(answer(2, False))
    assert parent.next() == LISTENED


def test_a_question_told_to_wait_is_asked_again_and_its_yes_counts(asked):
    parent, _brain = asked(TYPE)
    first = parent.next()
    told_at = time.monotonic()
    parent.send({"type": "wait", "ask": 1, "seconds": 2}, answer(1))
    second = parent.next()
    assert time.monotonic() - told_at >= 2
    assert {**second, "ask": 1, "until": first["until"]} == first
    assert second["ask"] == 2
    parent.send(answer(2))
    assert parent.next() == LISTENED
    assert "".join(line.removeprefix(TYPED) for line in parent.pressed()) == "Milk and eggs"


def test_a_question_after_a_look_says_so(asked):
    parent, _brain = asked(calling("computer_look"), TYPE)
    question = parent.next()
    assert question["words"] == f"{WEB_LEAD}Let Arty type this into Notes: A page?\nMilk and eggs"
    parent.send(answer(allowed=False))
    assert parent.next() == LISTENED


LOOK, SCROLL = calling("computer_look"), calling("computer_scroll")
ALL_KINDS = ["page", "picture", "screen"]


@pytest.mark.parametrize("before,reports,read", [
    ([], None, []), ([SCROLL], None, []), ([LOOK], None, ["screen"]), ([LOOK, SCROLL, SCROLL], None, ["screen"]),
    ([SCROLL], [{"steps": 1, "read_outside": True}, {"steps": 0}], ALL_KINDS), ([SCROLL], [None, {"steps": 0}], ALL_KINDS),
    ([], [None], ALL_KINDS), ([], [{"read_outside": "yes"}], ALL_KINDS)])
def test_a_question_says_what_was_read_before_it_even_several_steps_earlier(asked, before, reports, read):
    parent, _brain = asked(*before, TYPE, reports=reports)
    assert parent.next()["read"] == read
    parent.send(answer(allowed=False))
    assert parent.next() == LISTENED


def test_the_title_of_a_window_told_after_typing_counts_as_read_from_the_screen(asked):
    parent, _brain = asked(TYPE, PAY)
    assert parent.next()["read"] == []
    parent.send(answer())
    assert parent.next()["read"] == ["screen"]
    parent.send(answer(2, False))
    assert parent.next() == LISTENED


def test_a_new_request_starts_with_nothing_read(asked):
    parent, _brain = asked(LOOK, "It is a page.", TYPE)
    assert parent.next() == LISTENED
    parent.send(allow("listen", "once", 2))
    assert parent.next()["read"] == []
    parent.send(answer(allowed=False))
    assert parent.next() == {**LISTENED, "id": 2}


NEXT = calling("computer_click", target="Next")


@pytest.mark.parametrize("step", [NEXT, SCROLL])
def test_a_press_that_asks_nothing_is_done_in_the_window_in_front_only(asked, step):
    parent, _brain = asked(step)
    assert parent.next() == LISTENED
    assert len(parent.pressed()) == 1


@pytest.mark.parametrize("under", ["0x2", "0x0", "nothing"])
@pytest.mark.parametrize("step,is_asked", [(NEXT, False), (SCROLL, False), (PAY, True), (calling("computer_click", x=40, y=50), True)])
def test_a_press_that_would_land_in_another_window_or_nobody_knows_where_is_not_done(asked, step, is_asked, under):
    parent, brain = asked(step, under=under)
    if is_asked:
        assert parent.next()["type"] == "ask"
        parent.send(answer())
    assert parent.next() == LISTENED
    assert parent.pressed() == []
    assert "another window lies over the one in front" in brain.told_about_steps()[-1]


@pytest.mark.parametrize("stopped", ["press", "look", "listen"])
def test_a_stop_takes_the_card_away_first_and_a_late_yes_does_nothing(asked, stopped):
    parent, _brain = asked(TYPE)
    assert parent.next()["type"] == "ask"
    parent.send(stop(stopped))
    assert [parent.next(), parent.next()] == [withdraw(), {"type": "stopped", "use": stopped, "id": 1}]
    parent.send(answer())
    if stopped != "listen":
        assert parent.next() == LISTENED
    parent.send({"type": "ping"})
    assert parent.next() == {"type": "pong"}
    assert parent.pressed() == []


def test_the_stop_word_takes_the_card_away_and_listening_goes_on(asked):
    parent, _brain = asked(TYPE, listen="until-stopped", STAND_IN_HEARD="Arty, type it and be quiet")
    assert parent.next()["type"] == "ask"
    assert parent.next() == withdraw()
    parent.send(answer())
    time.sleep(0.5)
    assert parent.pressed() == []
    assert "microphone closed" not in parent.all_notes()


@pytest.mark.parametrize("now", ["0x2|Bank|Pay", "0x1|Notes|Another page", "0x2|Notes|A page"])
@pytest.mark.parametrize("step", [TYPE, PAY, calling("computer_key", keys="enter"), calling("computer_click", x=1, y=1)])
def test_another_window_in_front_turns_the_yes_into_a_no(asked, step, now):
    parent, brain = asked(step)
    assert parent.next()["type"] == "ask"
    parent.waiting_for("front", now)
    parent.send(answer())
    assert parent.next() == LISTENED
    assert parent.pressed() == []
    assert "activated" not in parent.all_notes()
    assert brain.told_about_steps()[-1].startswith("Not done: what the user allowed was for Notes: A page")


@pytest.mark.parametrize("app", ["starfire", "starfire Desktop", "starfire-desktop"])
def test_the_window_with_the_card_makes_room_for_the_window_on_the_card(asked, app):
    parent, _brain = asked(TYPE)
    assert parent.next()["type"] == "ask"
    parent.waiting_for("behind", "0x1|Notes|A page")
    parent.waiting_for("front", f"0x9|{app}|Allow this step?")
    parent.send(answer())
    assert parent.next() == LISTENED
    assert "activated: 0x1" in parent.all_notes()
    assert parent.pressed()


@pytest.mark.parametrize("step", [TYPE, PAY, calling("computer_key", keys="enter"), calling("computer_scroll")])
def test_arty_never_presses_in_starfires_own_window(asked, step):
    parent, brain = asked(step, front="0x9|starfire|Settings")
    assert parent.next() == LISTENED
    assert parent.pressed() == []
    assert "own window is in front" in brain.told_about_steps()[-1]


@pytest.mark.parametrize("later,is_pressed", [((505, 495), True), ((560, 500), False), ((None, None), False)])
def test_a_target_that_moved_after_the_card_is_not_clicked(asked, later, is_pressed):
    parent, _brain = asked(PAY, spots=[(500, 500), later])
    assert parent.next()["title"] == "Click in Notes"
    parent.send(answer())
    assert parent.next() == LISTENED
    assert bool(parent.pressed()) is is_pressed


@pytest.mark.parametrize("step,why", [
    (calling("computer_type", text="a" * 990), "over 1000 characters"),
    (calling("computer_type", text="\U0001f95a" * 490), "over 1000 characters"),
    (calling("computer_type", text="pay\u202eyap"), "can't be shown"),
    (calling("computer_type", text="a\u200bb"), "can't be shown"),
    (calling("computer_type", text="a\u3164b"), "can't be shown"),
    (calling("computer_type", text="4111 1111 1111 1111"), "looks like a card number"),
    (calling("computer_type", text=""), "Nothing to type"),
    (calling("computer_click", target="Pay\u2066now"), "can't be shown"),
    (calling("computer_click", target="Pay", double="false"), "double is true or false"),
    (calling("computer_click", target="Pay", button="middle"), "button is left or right"),
    (calling("computer_click", x="1\u200b", y=2), "can't be seen"),
    (calling("computer_click"), "Say what to click"),
    (calling("computer_key", keys="ctrl+\u202ew"), "Don't know those keys")])
def test_a_step_that_cannot_be_shown_is_refused_without_a_card(asked, step, why):
    parent, brain = asked(step)
    assert parent.next() == LISTENED
    assert why in brain.told_about_steps()[-1]
    assert parent.pressed() == []


UNSEEN = "Arty didn't do a step: it has characters that can't be shown to you on a card."
TOO_LONG = "Arty didn't do a step: it is too long to be shown to you on a card."


@pytest.mark.parametrize("step,told", [
    (calling("computer_type", text="a\u303fb"), UNSEEN), (calling("computer_type", text="a\U0001da7fb"), UNSEEN),
    (calling("computer_type", text="\u0915\u093e\u093e\u093e\u093e"), UNSEEN), (calling("computer_click", target="Pay now\ufffc"), UNSEEN),
    (calling("computer_click", target="Next\ufffcpage"), UNSEEN),
    (calling("computer_click", x="1\u200b", y=2), UNSEEN), (calling("computer_type", text="a" * 990), TOO_LONG)])
def test_the_person_is_told_why_a_step_got_no_card(asked, step, told):
    parent, _brain = asked(step)
    assert parent.next() == LISTENED
    assert [words for kind, words in parent.told if kind == "note"] == [told]
    assert parent.pressed() == []


def test_a_step_refused_for_another_reason_is_not_called_unseen(asked):
    parent, _brain = asked(calling("computer_type", text="4111 1111 1111 1111"))
    assert parent.next() == LISTENED
    assert not any(kind == "note" for kind, _words in parent.told)


def test_a_hidden_character_in_a_window_title_is_left_out_of_the_card(asked):
    parent, _brain = asked(TYPE, front="0x1|Notes|A\u200b page\u202e")
    assert parent.next()["words"].splitlines()[0] == "Let Arty type this into Notes: A page?"
    parent.send(answer())
    assert parent.next() == LISTENED
    assert parent.pressed()


WRONG = {
    "not json": b"answer yes", "empty": b"", "not utf-8": b'{"type":"ping\xff"}', "a list": b"[]", "null": b"null", "deep": b"[" * 60000,
    "too long": b'{"type":"ping"}' + b" " * 70000, "two in one": b'{"type":"ping"}{"type":"ping"}', "no type": {"ask": 1, "allowed": True},
    "unknown type": {"type": "yes"}, "type is a list": {"type": ["answer"]}, "capital type": {"type": "Answer", "ask": 1, "allowed": True},
    "hello again": HELLO, "hello of version 1": {**HELLO, "version": 1}, "hello of version 3": {**HELLO, "version": 3},
    "ping with more": {"type": "ping", "ask": 1}, "answer without ask": {"type": "answer", "allowed": True},
    "answer without allowed": {"type": "answer", "ask": 1}, "answer with more": {**answer(), "always": True},
    "answer with a use": {**answer(), "use": "press"}, "answer of 1": answer(allowed=1), "answer as text": answer(allowed="true"),
    "answer of null": answer(allowed=None), "answer as a list": answer(allowed=[True]), "answer to text": answer("1"),
    "answer to a fraction": answer(1.0), "answer to true": answer(True), "answer to zero": answer(0), "answer below zero": answer(-1),
    "answer to a later question": answer(2), "answer far ahead": answer(2 ** 53 - 1), "answer too big": answer(2 ** 53),
    "answer twice in one": b'{"type":"answer","ask":1,"allowed":false,"allowed":true}',
    "the program's ask": {"type": "ask", "ask": 1, "use": "press", "id": 1, "title": "a", "words": "b", "until": 5},
    "the program's withdraw": withdraw(), "the program's told": {"type": "told", "kind": "note", "words": "yes"},
    "the program's set": {"type": "set"}, "the program's used": {"type": "used", "use": "press", "id": 1},
    "allow the same use": allow("press"), "allow an open use": allow("press", number=2), "allow a camera": allow("camera", number=2),
    "allow forever": allow("press", "always", 3), "allow by text": allow("press", number="4"),
    "stop a use never allowed": stop("press", 9), "stop a camera": stop("camera"), "stop without id": {"type": "stop", "use": "press"},
    "setup without data": {"type": "setup", "address": "http://a", "key": "k", "voice": "bf_emma"},
    "setup with more": {"type": "setup", "address": "http://a", "key": "k", "voice": "bf_emma", "data": "/", "remote": ""},
    "setup too late": {"type": "setup", "address": "http://elsewhere", "key": "other", "voice": "bm_george", "data": "/"},
    "wrong setup too late": {"type": "setup", "address": 1, "key": 2, "voice": 3, "data": 4},
}


def test_at_least_forty_wrong_lines_are_tried():
    assert len(WRONG) >= 40


def test_no_wrong_line_answers_the_card_or_gets_an_answer(asked):
    parent, brain = asked(calling("computer_type", text="Never typed"), TYPE)
    assert parent.next()["ask"] == 1
    for name, line in WRONG.items():
        parent.send(line, {"type": "ping"})
        assert parent.next() == {"type": "pong"}, name
    parent.send(answer(allowed=False))
    assert parent.next()["ask"] == 2
    assert brain.told_about_steps()[-1].startswith("The user said no to this step")
    parent.send(answer(1, False), answer(2), answer(2), answer(2, False))
    assert parent.next() == LISTENED
    assert "".join(line.removeprefix(TYPED) for line in parent.pressed()) == "Milk and eggs"
    assert all(key == f"Bearer {KEY}" for key, _body in brain.requests)


@pytest.mark.parametrize("name", [name for name in WRONG if name not in ("hello again",)])
def test_every_wrong_line_is_a_wrong_first_line(name):
    from process.parts_session import Session

    said = []
    line = WRONG[name] if isinstance(WRONG[name], bytes) else json.dumps(WRONG[name]).encode()
    assert Session(said.append, None, None, None, None).take(line) is False
    assert said == []


def test_what_was_heard_and_the_answer_are_told_as_plain_words(asked):
    parent, _brain = asked("All **is** well\u202e. That is all.", STAND_IN_HEARD="What is up?")
    assert parent.next() == LISTENED
    assert parent.told[0] == ("heard", "What is up?")
    assert {kind for kind, _words in parent.told[1:]} == {"answer"}
    words = " ".join(words for _kind, words in parent.told[1:])
    assert "That is all." in words and "\u202e" not in words


def test_nothing_heard_is_told_in_a_note(asked):
    parent, brain = asked(STAND_IN_HEARD="")
    assert parent.next() == LISTENED
    assert parent.told == [("note", "I couldn't hear you.")]
    assert brain.requests == []


def test_an_arty_that_fails_is_told_in_a_note(asked):
    parent, brain = asked()
    brain.server.server_close()
    brain.server.shutdown()
    assert parent.next() == LISTENED
    assert parent.told[-1] == ("note", "Sorry, Arty can't answer right now.")


@pytest.mark.parametrize("gone,uses,files", [
    (["whisper/base.en/tokenizer.json"], "listening", "models/whisper/base.en/tokenizer.json"),
    (["kokoro/kokoro-v1.0.onnx"], "speaking", "models/kokoro/kokoro-v1.0.onnx"),
    (["whisper/base.en/vocabulary.txt", "kokoro/voices-v1.0.bin"], "listening and speaking",
     "models/whisper/base.en/vocabulary.txt, models/kokoro/voices-v1.0.bin")])
def test_one_note_names_every_missing_model(asked, folder, gone, uses, files):
    for name in gone:
        (folder.parent / "models" / name).write_bytes(b"")
    parent, _brain = asked()
    assert parent.next() == LISTENED
    assert [words for kind, words in parent.told if kind == "note"] == [
        f"Something is missing in Arty's parts, so {uses} won't work: {files}. starfire Desktop can fetch it again."]
    assert ("microphone opened" in parent.all_notes()) is ("listening" not in uses)
    assert ("answer", "Done.") in parent.told or "listening" in uses


@pytest.mark.parametrize("speaker,port,is_cut", [
    ("Headphones (USB)", "", True), ("Built-in", "analog-output-headphones", True), ("Built-in", "analog-output-speaker", False),
    ("Speakers / Headphones", "", False), ("Speakers", "", False)])
def test_talking_over_cuts_the_answer_only_with_headphones(asked, speaker, port, is_cut):
    parent, brain = asked("All is well.", listen="until-stopped", STAND_IN_HEARD="Arty, tell me more", STAND_IN_SPEECH_SECONDS="4",
                          STAND_IN_SPEAKER=speaker, STAND_IN_PORT=port)
    assert parent.noted("speaker opened")
    assert parent.noted("speaker cut", 3) is is_cut
    deadline = time.monotonic() + 3
    while is_cut and len(brain.requests) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert (len(brain.requests) > 1) is is_cut


def test_the_key_and_the_secret_are_in_no_file(asked, folder):
    parent, _brain = asked(TYPE)
    parent.next()
    parent.send(answer())
    assert parent.next() == LISTENED
    files = [path.read_bytes() for path in folder.parent.rglob("*") if path.is_file()]
    assert not any(secret.encode() in text for secret in (KEY, SECRET) for text in files)


class Card:
    def __init__(self, seconds=60.0):
        self.said, self.begun, self.outcomes = [], [], []
        self.questions = Questions(self.said.append)
        self.uses = Uses(self.said.append, self.begun.append, self.questions.withdraw, seconds)
        self.uses.allow("press", "once", 1)

    def ask(self, is_over=lambda: False):
        self.asking = threading.Thread(target=lambda: self.outcomes.append(
            self.questions.ask(self.begun[0], [], "Type into Notes", "Let Arty?", [], is_over)))
        self.asking.start()
        deadline = time.monotonic() + 5
        while not self.said and self.asking.is_alive() and time.monotonic() < deadline:
            time.sleep(0.005)
        return self

    def ask_and_answer(self, number):
        threading.Timer(0.01, self._answer, (number,)).start()
        return self.questions.ask(self.begun[0], [], "a", "b", [], lambda: False)

    def _answer(self, number):
        deadline = time.monotonic() + 5
        while len(self.said) < number and time.monotonic() < deadline:
            time.sleep(0.005)
        self.questions.answer(number, True)

    def outcome(self):
        self.asking.join(10)
        return self.outcomes


def test_no_answer_in_time_is_a_no_and_the_card_goes():
    card = Card(seconds=1.9).ask()
    assert card.said[0]["until"] == 1
    assert card.outcome() == [UNANSWERED]
    assert card.said[1] == withdraw()
    card.questions.answer(1, True)
    assert card.outcomes == [UNANSWERED]


def test_a_use_with_under_a_second_left_asks_nothing():
    card = Card(seconds=0.9).ask()
    assert card.outcome() == [UNANSWERED]
    assert not any(message["type"] == "ask" for message in card.said)


def test_the_first_answer_counts_and_only_while_the_use_is_allowed():
    card = Card().ask()
    card.questions.answer(1, False)
    card.questions.answer(1, True)
    assert card.outcome() == [DECLINED]
    late = Card().ask()
    late.begun[0].over.set()
    late.questions.answer(1, True)
    assert late.outcomes == []
    late.questions.withdraw(late.begun[0])
    assert late.outcome() == [WITHDRAWN]


def test_one_question_at_a_time_and_none_from_a_turn_that_is_over():
    card = Card().ask()
    assert card.questions.ask(card.begun[0], [], "a", "b", [], lambda: False) == WITHDRAWN
    card.questions.answer(1, True)
    assert card.outcome() == [ALLOWED]
    assert card.questions.ask(card.begun[0], [], "a", "b", [], lambda: True) == WITHDRAWN
    assert [message["type"] for message in card.said] == ["ask"]


def test_no_more_cards_than_the_most_in_a_minute(monkeypatch):
    for name, value in (("SECONDS_BETWEEN", 0.0), ("SPARE_SECONDS", 0.0), ("MOST_CARDS_A_MINUTE", 3), ("MINUTE_SECONDS", 1.0)):
        monkeypatch.setattr(parts_questions, name, value)
    card = Card()
    began_at, seconds = time.monotonic(), []
    for number in range(1, 5):
        assert card.ask_and_answer(number) == ALLOWED
        seconds.append(time.monotonic() - began_at)
    assert seconds[2] < 1 <= seconds[3]


@pytest.mark.parametrize("end", [lambda card: card.questions.withdraw(), lambda card: card.uses.stop("press", 1)])
def test_a_stop_during_the_pause_asks_nothing_and_takes_nothing_back(end):
    card = Card().ask()
    card.questions.wait(1, 30)
    card.questions.wait(1, 30)
    time.sleep(0.05)
    assert card.outcomes == []
    end(card)
    assert card.outcome() == [WITHDRAWN]
    assert not any(message["type"] == "withdraw" for message in card.said)
    assert [message["type"] for message in card.said].count("ask") == 1


def test_a_wait_for_another_question_or_after_the_answer_changes_nothing():
    card = Card().ask()
    card.questions.wait(2, 1)
    card.questions.answer(1, True)
    card.questions.wait(1, 1)
    assert card.outcome() == [ALLOWED]


@pytest.mark.parametrize("words,is_right", [
    ("a" * MOST_WORDS, True), ("a" * (MOST_WORDS + 1), False), ("\U0001f95a" * 500, True), ("\U0001f95a" * 501, False), ("a\nb", True),
    ("a\tb", False), ("a\rb", False), ("a\x00b", False), ("a\u2028b", False), ("a\u00a0b", False), ("a\u2800b", False), ("  ", False),
    ("", False)])
def test_what_fits_on_a_card(words, is_right):
    assert can_be_shown(words, MOST_WORDS) is is_right


def test_told_words_come_in_pieces_and_at_most_ten_a_second():
    told = []
    teller = Teller(lambda message: told.append((time.monotonic(), message)))
    text = "\U0001f95a" * (MOST_TOLD_WORDS * 6) + "end"
    teller.tell("answer", text)
    assert "".join(message["words"] for _at, message in told) == text
    assert all(length_in_the_app(message["words"]) <= MOST_TOLD_WORDS for _at, message in told)
    assert len(told) == 13
    assert all(told[number + 10][0] - told[number][0] > 1 for number in range(len(told) - 10))


def test_nothing_is_told_once_the_use_is_over_or_when_there_is_nothing_to_say():
    told, over = [], threading.Event()
    teller = Teller(told.append)
    teller.tell("note", "\u200b \n", over)
    over.set()
    teller.tell("answer", "late", over)
    assert told == []


def test_leaving_is_asked_for_once_however_many_lines_are_stuck(tmp_path):
    import parts

    left = []
    with open(tmp_path / "out", "wb") as out:
        program = parts.Program(out.fileno())
        program.leave = left.append
        for _ in range(100):
            program.leave_soon(parts.NOBODY_READS)
        time.sleep(0.2)
    assert left == [parts.NOBODY_READS]


def test_the_history_and_settings_are_kept_in_the_data_folder_only(asked):
    parent, _brain = asked()
    assert parent.next() == LISTENED
    assert (Path(parent.data) / "chat_history.json").exists()
