import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, session

PLAIN_ANSWER = "Your screen is locked. Unlock it and ask again."


def test_the_session_says_locked_when_logind_does(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "have", lambda command: command == "loginctl")
    monkeypatch.setenv("XDG_SESSION_ID", "3")
    asked = []
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: asked.append(args) or "yes")
    assert session.screen_locked() is True
    assert asked == [["loginctl", "show-session", "3", "-p", "LockedHint", "--value"]]


@pytest.mark.parametrize("answer", ["no", "", None])
def test_the_session_is_not_locked_unless_logind_says_yes(monkeypatch, answer):
    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(session, "have", lambda command: True)
    monkeypatch.setenv("XDG_SESSION_ID", "3")
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: answer)
    assert session.screen_locked() is False


def test_nothing_is_locked_without_a_desktop_or_a_session_id(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "")
    assert session.screen_locked() is False
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.delenv("XDG_SESSION_ID", raising=False)
    assert session.screen_locked() is False


def test_looking_at_a_locked_screen_gives_one_plain_sentence(monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: True)
    monkeypatch.setattr(computer.subprocess, "run", lambda *args, **kwargs: pytest.fail("a locked screen must not be captured"))
    assert computer.computer_look("what is on discord") == PLAIN_ANSWER


def test_a_black_capture_that_is_not_locked_is_called_dark_not_locked(monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: False)
    monkeypatch.setattr(computer, "_capture", lambda out: Image.new("RGB", (40, 30), "black").save(out))
    monkeypatch.setattr(computer, "ask_vision", lambda *args, **kwargs: pytest.fail("a blank screen must not reach the model"))
    answer = computer.computer_look()
    assert "Looking failed" not in answer
    assert "dark or blank" in answer
    assert "full-screen" in answer
    assert "locked" not in answer.lower()
    assert "Unlock" not in answer


def test_a_black_capture_while_logind_says_locked_is_called_locked(monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: True)
    monkeypatch.setattr(computer, "_capture", lambda out: Image.new("RGB", (40, 30), "black").save(out))
    assert computer.computer_look() == PLAIN_ANSWER


def test_an_ordinary_capture_still_reaches_the_model(monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: False)
    monkeypatch.setattr(computer, "_capture", lambda out: Image.new("RGB", (40, 30), (200, 120, 40)).save(out))
    monkeypatch.setattr(computer, "ask_vision", lambda prompt, image, max_tokens=300: "A Discord window")
    assert "A Discord window" in computer.computer_look()


def test_the_linked_picture_of_a_locked_screen_is_a_plain_refusal(monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: True)
    with pytest.raises(computer.CannotLook) as refusal:
        computer.window_picture("Discord")
    assert refusal.value.reason == "cannot_see"
    assert str(refusal.value) == PLAIN_ANSWER


def _input_must_not_happen(*args, **kwargs):
    pytest.fail("nothing may be typed or pressed on a locked screen")


@pytest.fixture
def locked_but_controllable(monkeypatch):
    monkeypatch.setattr(computer, "can_control", lambda: True)
    monkeypatch.setattr(session, "screen_locked", lambda: True)
    monkeypatch.setattr(computer, "_type_route", _input_must_not_happen)
    monkeypatch.setattr(computer, "_send", _input_must_not_happen)
    monkeypatch.setattr(computer.portal, "press_keys", _input_must_not_happen)


def test_typing_on_a_locked_screen_is_refused_plainly(locked_but_controllable):
    assert computer.computer_type("my secret password") == PLAIN_ANSWER


def test_pressing_keys_on_a_locked_screen_is_refused_plainly(locked_but_controllable):
    assert computer.computer_key("return") == PLAIN_ANSWER
    assert computer.computer_key("ctrl+s") == PLAIN_ANSWER
