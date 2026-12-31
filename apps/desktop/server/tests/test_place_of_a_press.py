import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, desktop, mac_desktop, registry, session, win_desktop

FRONT, OTHER, MENU, SUBMENU = "0x10", "0x20", "0x30", "0x40"
ROOT, FRAME, OTHER_FRAME = "0x1", "0x50", "0x60"
ROW = "     {window} (has no name): ()  {width}x{height}+{x}+{y}  +{x}+{y}\n"


class Screen:
    def __init__(self, under, popups=(), owners=None, unmapped=(), frames=None):
        self.under, self.popups, self.owners, self.unmapped, self.frames = under, popups, owners or {}, unmapped, frames or {}

    def run(self, command, timeout=2.0):
        if command[0] == "xdotool":
            return f"X=50\nY=60\nSCREEN=0\nWINDOW={int(self.under, 16)}"
        if command[0] == "xprop":
            owner = self.owners.get(command[2])
            return f"WM_TRANSIENT_FOR(WINDOW): window id # {owner}" if owner else "WM_TRANSIENT_FOR:  not found."
        if command[1] == "-root":
            return "".join(ROW.format(window=window, x=x, y=y, width=100, height=100) for window, x, y in self.popups)
        if command[1] == "-children":
            return f"  Root window id: {ROOT} (the root window)\n  Parent window id: {self.frames.get(command[3], ROOT)} (has no name)\n"
        return f"  Map State: {'IsUnMapped' if command[2] in self.unmapped else 'IsViewable'}"


@pytest.mark.parametrize("screen,is_in", [
    (Screen(FRONT), True), (Screen(OTHER), False), (Screen("0x0"), False),
    (Screen("0x0", [(MENU, 0, 0)], {MENU: FRONT}), True), (Screen("0x0", [(MENU, 0, 0)], {MENU: OTHER}), False),
    (Screen("0x0", [(MENU, 0, 0)]), False), (Screen("0x0", [(SUBMENU, 0, 0)], {SUBMENU: MENU, MENU: FRONT}), True),
    (Screen("0x0", [(OTHER, 0, 0), (MENU, 0, 0)], {MENU: FRONT}), False),
    (Screen("0x0", [(OTHER, 0, 0), (MENU, 0, 0)], {MENU: FRONT}, unmapped=[OTHER]), True),
    (Screen("0x0", [(OTHER, 500, 0), (MENU, 0, 0)], {MENU: FRONT}), True),
    (Screen("0x0", [(MENU, 0, 0)], {MENU: MENU}), False),
    (Screen(FRAME, frames={FRONT: FRAME}), True), (Screen(OTHER_FRAME, frames={FRONT: FRAME, OTHER: OTHER_FRAME}), False),
    (Screen(ROOT, frames={FRONT: FRAME}), False)])
def test_the_pointer_is_in_the_window_its_frame_or_a_menu_of_it(monkeypatch, screen, is_in):
    monkeypatch.setattr(session, "run", screen.run)
    assert session.is_pointer_in(FRONT) is is_in


@pytest.mark.parametrize("told", [None, "", "X=1\nY=2"])
def test_a_pointer_nobody_can_place_is_in_no_window(monkeypatch, told):
    monkeypatch.setattr(session, "run", lambda command, timeout=2.0: told)
    assert session.is_pointer_in(FRONT) is False


class PlacedScreen(Screen):
    def __init__(self, places, **more):
        super().__init__(**more)
        self.places = places

    def run(self, command, timeout=2.0):
        if command[:2] == ["xwininfo", "-id"] and command[2] in self.places:
            x, y, width, height = self.places[command[2]]
            return (f"  Absolute upper-left X:  {x}\n  Absolute upper-left Y:  {y}\n  Width: {width}\n  Height: {height}\n"
                    f"{super().run(command)}")
        return super().run(command)


@pytest.mark.parametrize("inner,outer,under,is_on_it", [
    ((0, 80, 200, 100), (0, 50, 200, 130), FRAME, True), ((0, 80, 200, 100), (0, 50, 200, 130), FRONT, True),
    ((0, 50, 200, 100), (0, 20, 200, 130), FRAME, False), ((0, 80, 200, 100), (0, 50, 200, 130), MENU, False),
    ((0, 50, 200, 100), (0, 50, 200, 100), FRAME, None)])
def test_a_place_on_the_frame_lies_outside_what_the_program_draws(monkeypatch, inner, outer, under, is_on_it):
    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(session, "run", PlacedScreen({FRONT: inner, FRAME: outer}, under=under, frames={FRONT: FRAME}).run)
    assert session.is_pointer_on_the_frame(FRONT) is is_on_it
    monkeypatch.setattr(session, "run", PlacedScreen({FRONT: inner}, under=FRONT).run)
    assert session.is_pointer_on_the_frame(FRONT) is None


def test_the_places_on_a_frame_are_all_around_what_the_program_draws(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(session, "run", PlacedScreen({FRONT: (10, 80, 200, 100), FRAME: (4, 50, 210, 136)}, under=FRAME, frames={FRONT: FRAME}).run)
    spots = computer._spots_on_the_frame(session.frame_around(FRONT))
    is_inside = [10 <= x < 210 and 80 <= y < 180 for x, y in spots]
    assert not any(is_inside) and all(4 <= x < 214 and 50 <= y < 186 for x, y in spots)
    assert {(y < 80, y >= 180, x < 10, x >= 210) for x, y in spots if y < 80 or y >= 180 or 80 <= y < 180} >= {
        (True, False, False, False), (False, True, False, False), (False, False, True, False), (False, False, False, True)}
    assert computer._spots_on_the_frame(None) == []


def test_other_systems_do_not_say_what_the_frame_is(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "run", lambda command, timeout=2.0: pytest.fail("asked"))
    assert session.is_pointer_on_the_frame(FRONT) is None and session.frame_around(FRONT) is None


def test_x11_names_the_window_at_a_place_by_its_frame(monkeypatch):
    screen = Screen(FRONT, [(OTHER_FRAME, 0, 0), (FRAME, 50, 50)], frames={FRONT: FRAME, OTHER: OTHER_FRAME})
    monkeypatch.setattr(session, "run", screen.run)
    monkeypatch.setattr(session, "open_windows_with_ids", lambda: [(FRONT, "notes", "Notes"), (OTHER, "mail", "Mail")])
    assert [session.x11_window_at(*spot) for spot in ((10, 10), (60, 60), (120, 120), (500, 500))] == [OTHER, OTHER, FRONT, None]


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
