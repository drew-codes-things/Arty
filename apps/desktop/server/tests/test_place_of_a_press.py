import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, desktop, mac_desktop, registry, session, win_desktop

FRONT, OTHER, MENU, SUBMENU = "0x10", "0x20", "0x30", "0x40"
ROW = "     {window} (has no name): ()  {width}x{height}+{x}+{y}  +{x}+{y}\n"


class Screen:
    def __init__(self, under, popups=(), owners=None, unmapped=()):
        self.under, self.popups, self.owners, self.unmapped = under, popups, owners or {}, unmapped

    def run(self, command, timeout=2.0):
        if command[0] == "xdotool":
            return f"X=50\nY=60\nSCREEN=0\nWINDOW={int(self.under, 16)}"
        if command[0] == "xprop":
            owner = self.owners.get(command[2])
            return f"WM_TRANSIENT_FOR(WINDOW): window id # {owner}" if owner else "WM_TRANSIENT_FOR:  not found."
        if command[1] == "-root":
            return "".join(ROW.format(window=window, x=x, y=y, width=100, height=100) for window, x, y in self.popups)
        return f"  Map State: {'IsUnMapped' if command[2] in self.unmapped else 'IsViewable'}"


@pytest.mark.parametrize("screen,is_in", [
    (Screen(FRONT), True), (Screen(OTHER), False), (Screen("0x0"), False),
    (Screen("0x0", [(MENU, 0, 0)], {MENU: FRONT}), True), (Screen("0x0", [(MENU, 0, 0)], {MENU: OTHER}), False),
    (Screen("0x0", [(MENU, 0, 0)]), False), (Screen("0x0", [(SUBMENU, 0, 0)], {SUBMENU: MENU, MENU: FRONT}), True),
    (Screen("0x0", [(OTHER, 0, 0), (MENU, 0, 0)], {MENU: FRONT}), False),
    (Screen("0x0", [(OTHER, 0, 0), (MENU, 0, 0)], {MENU: FRONT}, unmapped=[OTHER]), True),
    (Screen("0x0", [(OTHER, 500, 0), (MENU, 0, 0)], {MENU: FRONT}), True),
    (Screen("0x0", [(MENU, 0, 0)], {MENU: MENU}), False)])
def test_the_pointer_is_in_the_window_or_a_menu_of_it(monkeypatch, screen, is_in):
    monkeypatch.setattr(session, "run", screen.run)
    assert session.is_pointer_in(FRONT) is is_in


@pytest.mark.parametrize("told", [None, "", "X=1\nY=2"])
def test_a_pointer_nobody_can_place_is_in_no_window(monkeypatch, told):
    monkeypatch.setattr(session, "run", lambda command, timeout=2.0: told)
    assert session.is_pointer_in(FRONT) is False


@pytest.fixture
def placed(monkeypatch):
    windows = [session.LocatedWindow("other", "On top", 0, 0, 100, 100, OTHER), session.LocatedWindow("notes", "Notes", 0, 0, 500, 400, FRONT)]
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "placed_windows", lambda: ((0, 0, 500, 400), windows))
    monkeypatch.setattr(computer, "_front_window_id", lambda: FRONT)
    monkeypatch.setattr(computer, "_screen_pixels", lambda: (1000, 800))
    monkeypatch.setitem(computer._presses, "stay_in_front", True)
    return monkeypatch


@pytest.mark.parametrize("spot,is_done", [((150, 150), False), ((250, 250), True), ((1500, 250), False)])
def test_a_click_is_placed_among_the_windows_in_their_own_units(placed, spot, is_done):
    if is_done:
        assert computer._refuse_another_window(FRONT, spot) is None
        return
    with pytest.raises(PermissionError, match="another window lies over"):
        computer._refuse_another_window(FRONT, spot)


@pytest.mark.parametrize("place,is_done", [((50, 50), False), ((250, 250), True), (None, False)])
def test_a_scroll_goes_to_the_window_under_the_pointer(placed, place, is_done):
    placed.setattr(session, "pointer_place", lambda: place)
    assert computer._is_in_the_judged_window(FRONT, None) is is_done


@pytest.mark.parametrize("judged", [None, OTHER])
def test_a_front_that_is_not_known_or_not_the_judged_one_any_more_gets_nothing(placed, judged):
    assert computer._is_in_the_judged_window(judged, (250, 250)) is False


def test_a_desktop_that_does_not_place_its_windows_gets_nothing(placed):
    placed.setattr(session, "placed_windows", lambda: (None, []))
    assert computer._is_in_the_judged_window(FRONT, (250, 250)) is False


def test_arty_desktop_presses_as_before(monkeypatch):
    monkeypatch.setattr(computer, "_is_in_the_judged_window", lambda *_place: pytest.fail("nobody asked for this"))
    assert computer._refuse_another_window(None, (1, 1)) is None


@pytest.mark.parametrize("kind,module,name", [("windows", win_desktop, "cursor_position"), ("macos", mac_desktop, "cursor_position"),
                                              ("wayland", desktop, "pointer_place")])
def test_each_desktop_says_where_the_pointer_is_or_nothing(monkeypatch, kind, module, name):
    def unknown():
        raise RuntimeError("not now")

    monkeypatch.setattr(session, "kind", lambda: kind)
    monkeypatch.setattr(module, name, lambda: (3, 4))
    assert session.pointer_place() == (3, 4)
    monkeypatch.setattr(module, name, unknown)
    assert session.pointer_place() is None


@pytest.mark.parametrize("name,read", [("computer_look", ["screen"]), ("computer_camera", ["picture"]), ("chrome_read", ["page"]),
                                       ("arty_browser_read", ["page"]), ("read_clipboard", ["page", "picture", "screen"]), ("computer_scroll", [])])
def test_each_tool_says_what_kind_of_outside_text_it_reads(monkeypatch, name, read):
    monkeypatch.setitem(registry._HANDLERS, name, (lambda **_arguments: "done", lambda: True))
    registry.run_step(name, json.dumps({}))
    assert registry.what_was_read() == read
