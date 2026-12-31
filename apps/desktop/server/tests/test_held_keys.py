import ctypes
import os
import shutil
import subprocess

import pytest
from process.tools import held_keys, session

HELD_KEYS = (38, 50)
LEFT, RIGHT = 1, 3
CURRENT_TIME = 0
DOWN, UP = 1, 0


@pytest.fixture
def virtual_screen(monkeypatch):
    given = os.environ.get("ARTY_TEST_DISPLAY")
    if not given and not shutil.which("Xvfb"):
        pytest.skip("needs a virtual screen: Xvfb, or its name in ARTY_TEST_DISPLAY")
    server = None
    if not given:
        server = subprocess.Popen(["Xvfb", "-displayfd", "1", "-nolisten", "tcp", "-noreset"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        given = f":{server.stdout.readline().decode().strip()}"
    monkeypatch.setenv("DISPLAY", given)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    yield given
    if server:
        server.terminate()
        server.wait()
        server.stdout.close()


def held_after(work):
    with held_keys.opened_screen() as screen:
        work(screen)
        screen.x11.XSync(screen.display, 0)
        return held_keys.keys_down(screen), held_keys.buttons_down(screen)


def test_keys_and_buttons_left_held_by_a_killed_program_are_let_go(virtual_screen):
    def hold(screen):
        for key in HELD_KEYS:
            screen.xtst.XTestFakeKeyEvent(screen.display, key, DOWN, CURRENT_TIME)
        for button in (LEFT, RIGHT):
            screen.xtst.XTestFakeButtonEvent(screen.display, button, DOWN, CURRENT_TIME)

    assert held_after(hold) == (list(HELD_KEYS), [LEFT, RIGHT])
    assert held_after(lambda _screen: None) == (list(HELD_KEYS), [LEFT, RIGHT])
    held_keys.let_go()
    assert held_after(lambda _screen: None) == ([], [])


@pytest.mark.parametrize("kind,display", [("x11", ":none"), ("wayland", ":none"), ("", "")])
def test_without_a_screen_of_x11_nothing_is_done(monkeypatch, kind, display):
    monkeypatch.setenv("DISPLAY", display)
    monkeypatch.setattr(session, "kind", lambda: kind)
    held_keys.let_go()


def test_without_the_libraries_nothing_is_done(monkeypatch):
    def missing(name):
        raise OSError(name)

    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(ctypes, "CDLL", missing)
    held_keys.let_go()


def test_a_tool_that_does_not_answer_leaves_no_key_held(monkeypatch):
    from process.tools import computer

    let_go = []

    def never_answers(command, **_options):
        raise subprocess.TimeoutExpired(command, 15)

    monkeypatch.setattr(computer.subprocess, "run", never_answers)
    monkeypatch.setattr(held_keys, "let_go", lambda: let_go.append(True))
    with pytest.raises(RuntimeError, match="xdotool didn't answer"):
        computer._send(["xdotool", "key", "ctrl+w"])
    assert let_go == [True]
