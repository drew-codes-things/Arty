import ast
import itertools
import json
import math
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process import brain, confirm, learning_pages, link, screen_control
from process.tools import computer, held_keys, mac_desktop, portal, registry, session, shell, win_desktop

SERVER = Path(__file__).resolve().parents[1]
PARTS_VOICE = SERVER / "process" / "parts_voice.py"
FILES, MAIL, VAULT, ARTY = "0x1", "0x2", "0x3", "0x4"
SCREEN = (1000, 800)
SYSTEMS = {"xdotool": "x11", "portal": "wayland", "ydotool": "wayland", "windows": "windows", "macos": "macos"}
DOWN, UP, ESCAPE = ("down",), ("up",), ("escape",)
START, INSIDE, ACROSS = (100, 100), (400, 300), (700, 200)
SOON_SECONDS = 5
YDOTOOL_BUTTONS = {"0x40": DOWN, "0x80": UP}
XDOTOOL_STEPS = {"mousedown": DOWN, "mouseup": UP, "key": ESCAPE}
MOUSE_KINDS = {mac_desktop.LEFT_MOUSE_DOWN: DOWN, mac_desktop.LEFT_MOUSE_UP: UP}


class Broken(RuntimeError):
    pass


class Desk:
    def __init__(self, system):
        self.system, self.kind = system, SYSTEMS[system]
        self.windows = {FILES: ["dolphin", "Downloads", 0, 0, 500, 400], MAIL: ["firefox", "New message", 500, 0, 500, 400]}
        self.on_top = []
        self.front = FILES
        self.pointer = (0, 0)
        self.events = []
        self.says_places = True
        self.is_on_the_frame = None
        self.frame = None
        self.before = lambda event: None

    def happens(self, event):
        self.before(event)
        self.events.append(event)
        if event[0] in ("move", "drag"):
            self.pointer = event[1:]

    def window_at(self, x, y):
        return next((window for window in [*self.on_top, *self.windows] if self._holds(window, x, y)), None)

    def _holds(self, window, x, y):
        left, top, width, height = self.windows[window][2:]
        return left <= x < left + width and top <= y < top + height

    def placed(self):
        if not self.says_places:
            return None, []
        order = [*self.on_top, *(window for window in self.windows if window not in self.on_top)]
        return (0, 0, *SCREEN), [session.LocatedWindow(*self.windows[window], window) for window in order]

    def place_of(self, window):
        return tuple(self.windows[window][2:]) if window in self.windows else None

    def lay_over(self, x, y, width, height, window="0x9"):
        self.windows[window] = ["notes", "Notes", x, y, width, height]
        self.on_top = [window]

    def names(self, window):
        return tuple(self.windows[window][:2]) if window in self.windows else None

    def commanded(self, command):
        tool, step, *rest = command
        if step == "mousemove" and "--absolute" in rest:
            self.happens(("move", int(rest[2]), int(rest[4])))
        elif step == "mousemove" and tool == "ydotool":
            self.happens(("drag", self.pointer[0] + int(rest[1]), self.pointer[1] + int(rest[3])))
        elif step == "mousemove":
            self.happens(("move", int(rest[0]), int(rest[1])))
        elif tool == "ydotool":
            self.happens(YDOTOOL_BUTTONS.get(rest[0], ESCAPE))
        else:
            self.happens(XDOTOOL_STEPS[step])

    def told_by_the_portal(self, method, signature, *arguments):
        if method == "NotifyPointerMotionAbsolute":
            self.happens(("move", *map(round, arguments[1:])))
        elif method == "NotifyPointerButton":
            self.happens(DOWN if arguments[1] else UP)
        elif arguments[1]:
            self.happens(ESCAPE)

    def posted_on_a_mac(self, kind, x, y, screen_size):
        self.happens(MOUSE_KINDS.get(kind) or ("drag" if kind == mac_desktop.LEFT_MOUSE_DRAGGED else "move", x, y))

    @property
    def after_the_press(self):
        return self.events[self.events.index(DOWN) + 1:]


@pytest.fixture(params=SYSTEMS)
def desk(request, monkeypatch):
    return put_on(monkeypatch, Desk(request.param))


@pytest.fixture
def x11(monkeypatch):
    return put_on(monkeypatch, Desk("xdotool"))


def put_on(monkeypatch, made):
    monkeypatch.setattr(shell.sys, "platform", {"windows": "win32", "macos": "darwin"}.get(made.kind, "linux"))
    monkeypatch.setattr(session, "kind", lambda: made.kind)
    monkeypatch.setattr(session, "screen_locked", lambda: False)
    monkeypatch.setattr(session, "front_window", lambda: made.names(made.front))
    monkeypatch.setattr(session, "last_front_problem", lambda: None)
    monkeypatch.setattr(session, "placed_windows", made.placed)
    monkeypatch.setattr(session, "pointer_place", lambda: made.pointer)
    monkeypatch.setattr(session, "is_pointer_in", lambda window: made.window_at(*made.pointer) == window)
    monkeypatch.setattr(session, "is_pointer_on_the_frame", lambda window: made.is_on_the_frame)
    monkeypatch.setattr(session, "frame_around", lambda window: made.frame if window == FILES else None)
    monkeypatch.setattr(session, "window_place", made.place_of)
    monkeypatch.setattr(session, "x11_window_at", made.window_at)
    for name, answer in {"_input_tool": lambda: made.system, "can_see": lambda: True, "_screen_pixels": lambda: SCREEN,
                         "_front_window_id": lambda: made.front, "_front_text": lambda: ": ".join(made.names(made.front) or ()),
                         "_listed_windows": lambda: [(window, *made.names(window)) for window in made.windows],
                         "_send": made.commanded, "ACTIVATE_WAIT_SECONDS": 0, "DROP_WAIT_SECONDS": 0, "DRAG_MOVE_SECONDS": 0}.items():
        monkeypatch.setattr(computer, name, answer)
    monkeypatch.setattr(computer.guard_macos, "front_refusal", lambda front: None)
    monkeypatch.setattr(mac_desktop, "named_window", made.names)
    monkeypatch.setattr(mac_desktop, "_left_mouse", made.posted_on_a_mac)
    monkeypatch.setattr(mac_desktop, "press_keys", lambda mods, key: made.happens((key,)))
    monkeypatch.setattr(win_desktop, "move_to", lambda x, y: made.happens(("move", x, y)))
    monkeypatch.setattr(win_desktop, "left_button", lambda is_down: made.happens(DOWN if is_down else UP))
    monkeypatch.setattr(win_desktop, "press_keys", lambda mods, key: made.happens((key,)))
    monkeypatch.setattr(portal, "_notify", made.told_by_the_portal)
    monkeypatch.setattr(portal, "_notify_while_held", made.told_by_the_portal)
    monkeypatch.setattr(portal, "_session", lambda: (None, "/session"))
    for key, value in {"session": "/session", "stream": 7, "size": SCREEN}.items():
        monkeypatch.setitem(portal._open, key, value)
    monkeypatch.setattr(held_keys, "let_go", lambda: made.events.append(("all let go",)))
    computer.forget_asked_fronts()
    computer._drag_in_hand.clear()
    return made


def drag(start=START, end=INSIDE, **more):
    return {"from_x": start[0], "from_y": start[1], "to_x": end[0], "to_y": end[1], **more}


def ask(args):
    return registry.needs_ok("computer_drag", json.dumps(args), {"gui"})


def go_on(args, card):
    return computer.run_with_card("computer_drag", args, card)


def allowed(args):
    card = ask(args)
    assert card
    return go_on(args, card)


def is_let_go_at_the_start(desk):
    return ESCAPE not in desk.events and desk.events[-1] == UP and desk.events.count(UP) == 1 and desk.pointer == START


def on_the(count, kind, act):
    seen = []

    def before(event):
        seen.append(event[0])
        if event[0] in kind and "down" in seen and sum(seen[seen.index("down"):].count(one) for one in kind) == count:
            act()
    return before


def fail():
    raise Broken("it broke")


MOVES = ("move", "drag")


def test_the_button_goes_down_at_the_start_moves_many_times_and_goes_up_at_the_end(desk):
    assert allowed(drag()).startswith("Dragged from (100, 100) to (400, 300).")
    pressed = desk.events.index(DOWN)
    assert desk.events[pressed - 1] == ("move", *START)
    *moves, last = desk.events[pressed + 1:]
    assert last == UP and moves[-1][1:] == INSIDE and len({move[1:] for move in moves}) > 10
    assert all(move[0] in MOVES for move in moves) and desk.events.count(DOWN) == 1
    assert not computer._drag_in_hand


def test_a_drag_into_another_window_that_the_question_named(desk):
    assert allowed(drag(end=ACROSS, to_app="Firefox")).startswith("Dragged from")
    assert desk.pointer == ACROSS and desk.events[-1] == UP


def test_a_drag_into_a_window_that_was_not_named_never_presses(desk):
    answer = allowed(drag(end=ACROSS))
    assert "(700, 200) isn't in dolphin: Downloads" in answer and "to_app" in answer and DOWN not in desk.events


def test_places_by_name_are_looked_for_before_the_press(desk, monkeypatch):
    places = {"report.pdf": START, "the upload box": ACROSS}
    monkeypatch.setattr(computer, "_locate", lambda target: tuple(map(float, places[target])))
    args = {"from_target": "report.pdf", "to_target": "the upload box", "to_app": "firefox"}
    assert allowed(args).startswith("Dragged from report.pdf at (100, 100) to the upload box at (700, 200).")
    assert desk.pointer == ACROSS


def test_a_window_moves_along_with_the_pointer(desk):
    def follow(event):
        if event[0] in MOVES and DOWN in desk.events:
            across, down = event[1] - desk.pointer[0], event[2] - desk.pointer[1]
            desk.windows[FILES][2:4] = desk.windows[FILES][2] + across, desk.windows[FILES][3] + down
    desk.before = follow
    desk.on_top = [FILES]
    desk.is_on_the_frame = True
    question = ask(drag(end=(600, 500), moves_window=True))
    assert question.startswith("Let Arty move the window dolphin: Downloads by dragging from (100, 100) to (600, 500)?")
    assert go_on(drag(end=(600, 500), moves_window=True), question).startswith("Dragged")
    assert desk.windows[FILES][2:4] == [500, 400]


def test_what_was_said_to_be_a_window_and_stays_behind_is_not_dropped_elsewhere(desk):
    answer = allowed(drag(end=ACROSS, moves_window=True))
    assert "Didn't let go there" in answer and "stopped halfway" in answer and is_let_go_at_the_start(desk)


@pytest.mark.parametrize("args,question", [
    (drag(), "Let Arty drag from (100, 100) to (400, 300) in dolphin: Downloads? Nothing says what is at (100, 100) or (400, 300). "
             "Dragging can move or change things."),
    ({"from_target": "a.txt", "to_target": "the folder Old"},
     "Let Arty drag from “a.txt” to “the folder Old” in dolphin: Downloads? Dragging can move or change things."),
    ({"from_target": "a.txt", "to_target": "the Trash"},
     "Let Arty drag from “a.txt” to “the Trash” in dolphin: Downloads? The place where it ends is named like a bin, so this may "
     "delete something. Dragging can move or change things."),
    ({"from_target": "a.txt", "to_x": 700, "to_y": 200, "to_app": "firefox"},
     "Let Arty drag from “a.txt” in dolphin: Downloads to (700, 200) in firefox: New message? Nothing says what is at (700, 200). This "
     "goes from a file manager into another program: if it is a file, that program gets it. Dragging can move or change things."),
    ({"from_target": "a.txt", "to_target": "the text", "to_app": "New message"},
     "Let Arty drag from “a.txt” in dolphin: Downloads to “the text” in firefox: New message? This goes from a file manager into another "
     "program: if it is a file, that program gets it. Dragging can move or change things.")])
def test_the_question_says_from_where_to_where_and_in_which_app(x11, args, question):
    assert ask(args) == question


@pytest.mark.parametrize("name,shown", [
    ("a.txt” to “the folder Old", "“a.txt' to 'the folder Old”"), ('the "safe" one', "“the 'safe' one”"), ("«Old» „New“", "“'Old' 'New'”"),
    ("Old   folder", "“Old folder”")])
def test_quotes_and_odd_spaces_in_a_name_never_look_like_words_of_the_card(x11, name, shown):
    assert ask({"from_target": name, "to_target": "b"}).startswith(f"Let Arty drag from {shown} to “b” in dolphin: Downloads?")
    assert ask({"from_target": "b", "to_target": name}).startswith(f"Let Arty drag from “b” to {shown} in dolphin: Downloads?")


IS_A_BIN = "named like a bin, so this may delete something"


@pytest.mark.parametrize("name", ["the cabinet", "robin.txt", "binary files", "a combination"])
def test_only_a_bin_is_called_a_bin(x11, name):
    assert IS_A_BIN not in ask({"from_target": "a", "to_target": name})


@pytest.mark.parametrize("name", [
    "Trash", "Recycle Bin", "Papierkorb", "Mülleimer", "Abfall", "poubelle", "Lixo", "kosz", "do kosza", "Papperskorgen",
    "papperskorg", "papirkurv", "roskakori", "koš", "KOŠ", "Çöp Kutusu", "корзина", "в Корзину", "ごみ箱", "ゴミ箱", "私のごみ箱へ", "回收站",
    "휴지통", "휴지통으로", "wastepaper basket", "Waste Paper Bin", "Garbage", "garbage can", "垃圾桶", "扔进垃圾桶里"])
@pytest.mark.parametrize("shown", ["{}", "{} (3)", "{} (empty)", "{}3", "{}, 12 files"])
def test_a_bin_is_known_in_many_languages_and_with_a_count(x11, name, shown):
    assert IS_A_BIN in ask({"from_target": "a", "to_target": shown.format(name)})


@pytest.mark.parametrize("name", ["cabin", "firmware.bin", "/usr/bin/tool", "Abfallkalender", "koszt", "koszyk", "košile", "Papierkorbgröße",
                                  "корзинка", "Lixouri", "trashy novel", "Bin Laden.txt", "Osama bin Laden - a biography.pdf",
                                  "bin.txt", "recycling bin dates.xlsx", "Bin (1).mp3", "garbageman"])
def test_a_word_that_only_holds_the_name_of_a_bin_is_harmless(x11, name):
    assert IS_A_BIN not in ask({"from_target": "a", "to_target": name})


@pytest.mark.parametrize("name", ["the bin next to a.txt", "Bin, a.txt", "Bin: a.txt", "the Bin 1.2", "$RECYCLE.BIN", "Recycle Bin.lnk",
                                  "Bin (holds a.txt)", "Trash.txt", "waste bin of the office"])
def test_a_bin_beside_a_file_or_a_link_to_a_bin_stays_a_bin(x11, name):
    assert IS_A_BIN in ask({"from_target": "a", "to_target": name})


@pytest.mark.parametrize("title,is_a_bin", [
    ("w" * 200 + " Trash", True), ("Bin Laden.txt - Kate", False), ("Bin Laden.txt", False), ("Bin - Kate", True), ("a.txt - Bin", True)])
def test_the_whole_title_of_the_window_is_looked_at(x11, title, is_a_bin):
    x11.windows[MAIL][1] = title
    question = ask({"from_target": "a", "to_target": "the list", "to_app": "firefox"})
    assert (IS_A_BIN in question) is is_a_bin and "w" * 80 not in question
    x11.windows[FILES][1] = title
    assert (IS_A_BIN in ask({"from_target": "a", "to_target": "the list"})) is is_a_bin


def test_a_bin_in_the_title_of_the_window_is_a_bin_too(x11):
    x11.windows[MAIL][1] = "Papierkorb"
    assert IS_A_BIN in ask({"from_target": "a", "to_target": "the list", "to_app": "firefox"})


STAYS = ("If the window doesn't move along, Arty lets go at the end only if dolphin: Downloads lies there, and otherwise goes back to the "
         "start.")


def test_a_moved_window_is_asked_with_every_note_that_is_true(desk):
    question = ask({"from_target": "report.pdf", "to_target": "the Trash", "moves_window": True})
    assert question == ("Let Arty move the window dolphin: Downloads by dragging from “report.pdf” to “the Trash”? "
                        f"{STAYS} The place where it ends is named like a bin, so this may delete something. Dragging can move or change "
                        "things.")
    desk.windows[MAIL][1] = "Trash"
    for end in (ACROSS, INSIDE):
        assert ask(drag(end=end, moves_window=True)) == (
            f"Let Arty move the window dolphin: Downloads by dragging from (100, 100) to {end}? {STAYS} Nothing says what is at (100, 100) "
            f"or {end}. Dragging can move or change things.")


def test_what_the_card_says_of_a_window_that_stays_is_what_happens(desk):
    assert allowed(drag(moves_window=True)).startswith("Dragged") and released_in(desk) == FILES
    desk.events.clear()
    assert "Didn't let go there" in allowed(drag(end=ACROSS, moves_window=True)) and is_let_go_at_the_start(desk)


def test_names_given_with_numbers_are_shown_too(x11):
    question = ask(drag(from_target="report.pdf", to_target="the Trash"))
    assert "from “report.pdf” at (100, 100) to “the Trash” at (400, 300)" in question and IS_A_BIN in question
    assert "Nothing checks that the names fit the numbers." in question


def test_the_longest_question_still_fits_on_the_card_of_a_linked_app(x11):
    x11.windows[FILES][1] = x11.windows[MAIL][1] = "w" * 200
    args = {"from_target": "f" * 80, "to_target": "trash " + "t" * 74, "moves_window": True}
    assert link.shown_step({**args, **computer.asked_change("computer_drag", ask(args))}, {*args, "change"})


def test_a_start_that_is_not_on_the_frame_moves_no_window(desk):
    desk.is_on_the_frame = False
    answer = allowed(drag(moves_window=True))
    assert "(100, 100) isn't on the bar or an edge of dolphin: Downloads" in answer and DOWN not in desk.events
    assert allowed(drag()).startswith("Dragged")


def test_a_yes_to_other_steps_or_the_switched_off_question_never_covers_a_drag(x11, monkeypatch):
    monkeypatch.setattr(computer, "setting", lambda section, key, default=None: False)
    assert registry.needs_ok("computer_drag", json.dumps(drag()), {"gui"}).startswith("Let Arty drag")


def test_what_was_read_before_is_said_in_the_question(x11, monkeypatch):
    monkeypatch.setitem(registry._reply, "read_a_web_page", True)
    assert ask(drag()).startswith(f"{registry.WEB_PAGE_LEAD} Let Arty drag from")


def test_a_linked_app_shows_the_windows_too(x11):
    change = computer.asked_change("computer_drag", ask(drag(end=ACROSS, to_app="firefox")))
    assert change["change"].startswith("drag from (100, 100) in dolphin: Downloads to (700, 200) in firefox: New message?")
    assert link.shown_step(change, {"change"})


@pytest.mark.parametrize("args,why", [
    ({}, "where the drag begins"), ({"from_target": "a"}, "where the drag begins"), (drag(end=(5, None)), "both x and y"),
    (drag(end=("1) in Notes?", 5)), "both x and y"), (drag(end=(float("nan"), 5)), "both x and y"),
    (drag(end=(float("inf"), 5)), "both x and y"), ({"from_target": "a\u2066b", "to_target": "c"}, "can't be shown plainly"),
    ({"from_target": "a", "to_target": "c" * 81}, "too long"), (drag(to_app="x\ny"), "can't be shown plainly"),
    (drag(to_app="Slack"), "no window of Slack is open"), (drag(moves_window="yes"), "true or false"),
    (drag(to_app="firefox", moves_window=True), "never goes together")])
def test_what_cannot_be_shown_or_done_is_refused_without_a_question(x11, args, why):
    assert ask(args) is None
    assert why in computer.computer_drag(**args) and x11.events == []


def test_two_windows_of_one_app_need_the_whole_title(x11):
    x11.windows["0x9"] = ["firefox", "Bank", 0, 500, 100, 100]
    assert ask(drag(to_app="firefox")) is None
    assert "more than one window of firefox" in computer.computer_drag(**drag(to_app="firefox"))
    assert "in firefox: Bank?" in ask(drag(to_app="Bank"))


def test_a_place_outside_the_screen_is_refused(desk):
    for end in ((1000, 5), (5, 800), (-1, 5)):
        assert "isn't on the screen, which is 1000 by 800" in allowed(drag(end=end))
    assert "same place" in allowed(drag(end=START))
    assert DOWN not in desk.events


def test_a_drag_nobody_was_asked_about_is_not_done(desk):
    assert "nobody was asked" in computer.computer_drag(**drag())
    card = ask(drag())
    assert "nobody was asked" in go_on(drag(end=(401, 300)), card)
    assert "nobody was asked" in go_on(drag(), card)
    card = ask(drag())
    registry.consent_refused("computer_drag", json.dumps(drag()), card=card)
    assert "nobody was asked" in go_on(drag(), card)
    card = ask(drag())
    ask({**drag(), "to_app": "Slack"})
    assert "nobody was asked" in go_on({**drag(), "to_app": "Slack"}, card)
    assert "nobody was asked" in go_on(drag(), str(ask(drag())))
    assert desk.events == []


def test_another_window_in_front_after_the_yes_is_refused(desk):
    card = ask(drag())
    desk.front = MAIL
    assert "is in front now, not dolphin: Downloads" in go_on(drag(), card) and desk.events == []


def test_a_window_that_comes_forward_during_the_search_is_noticed(desk, monkeypatch):
    def locate(target):
        desk.front = MAIL
        return START
    monkeypatch.setattr(computer, "_locate", locate)
    assert "came to the front while Arty looked" in allowed({"from_target": "a", "to_x": 5, "to_y": 5}) and desk.events == []


def test_a_window_on_top_of_either_place_is_noticed_before_the_press(desk):
    for place in (START, INSIDE):
        desk.lay_over(*place, 20, 20)
        assert f"{place} isn't in dolphin: Downloads" in allowed(drag())
    assert DOWN not in desk.events


@pytest.mark.parametrize("app,why", [("keepassxc", "passwords live"), ("arty", "Arty's own window")])
def test_password_windows_and_artys_own_are_never_the_start(desk, app, why):
    card = ask(drag())
    desk.windows[FILES][0] = app
    assert why in go_on(drag(), card)
    assert ask(drag()) is None and desk.events == []


@pytest.mark.parametrize("app", ["keepassxc", "arty"])
def test_password_windows_and_artys_own_are_never_the_end(desk, app):
    desk.windows[VAULT] = [app, "Main", 0, 500, 100, 100]
    assert ask(drag(to_app=app)) is None
    assert "never drags anything into" in computer.computer_drag(**drag(to_app=app))


@pytest.mark.parametrize("change", [lambda desk: desk.windows.pop(MAIL), lambda desk: desk.windows[MAIL].__setitem__(0, "keepassxc"),
                                    lambda desk: desk.windows[MAIL].__setitem__(1, "Bitwarden")])
def test_the_other_window_is_judged_again_before_the_press_and_before_letting_go(desk, change):
    args = drag(end=ACROSS, to_app="firefox")
    card = ask(args)
    kept = list(desk.windows[MAIL])
    change(desk)
    go_on(args, card)
    assert DOWN not in desk.events
    desk.windows[MAIL] = kept
    desk.before = on_the(20, MOVES, lambda: change(desk))
    answer = allowed(args)
    assert "stopped halfway" in answer and is_let_go_at_the_start(desk)


SAME_DOCUMENT = [("a.txt - Kate", "*a.txt - Kate"), ("a.txt - Kate", "a.txt * - Kate"), ("● a.txt - Code", "a.txt - Code"),
                 ("a.txt [modified] - Kate", "a.txt - Kate"), ("Inbox (2) - mail", "Inbox (13) - mail"), ("Chat", "(1) Chat"),
                 ("Song - 0:03 / 4:10", "Song - 0:04 / 4:10"), ("45% - backup.tar - Ark", "47,5 % - backup.tar - Ark"), ("Find: 2 of 5", "Find: 3 of 5"), ("Photos (2/9)", "Photos (3/9)"),
                 ("Film 1:02:03", "Film 1:02:04"), ("w" * 100 + " one", "* " + "w" * 100 + " two")]
OTHER_DOCUMENT = [("a.txt - Kate", "b.txt - Kate"), ("a.txt - Kate", "a.txt.old - Kate"), ("a (1).txt", "a (2).txt"), ("a.txt", ""),
                  ("a.txt", "a.txt - Kate"), ("notes 2.txt", "notes 3.txt"), ("v1.2 - Kate", "v1.3 - Kate"), ("2026/05", "2026/06"), ("w" * 60 + " one", "w" * 60 + " two"), ("a*b", "ab")]


@pytest.mark.parametrize("moment", ["before the press", "before letting go"])
@pytest.mark.parametrize("window,args", [(FILES, drag()), (MAIL, drag(end=ACROSS, to_app="firefox"))])
@pytest.mark.parametrize("shown,later,is_same", [*((*pair, True) for pair in SAME_DOCUMENT), *((*pair, False) for pair in OTHER_DOCUMENT)])
def test_a_yes_holds_while_the_title_names_the_same_document(desk, moment, window, args, shown, later, is_same):
    desk.windows[window][:2] = ["firefox", shown]
    desk.windows[MAIL if window == FILES else FILES][0] = "kate"
    card = ask(args)

    def change():
        desk.windows[window][1] = later
    if moment == "before the press":
        change()
    else:
        desk.before = on_the(20, MOVES, change)
    answer = go_on(args, card)
    assert answer.startswith("Dragged") is is_same and ("changed since you were asked. Ask for it once more." in answer) is not is_same
    if not is_same:
        assert DOWN not in desk.events if moment == "before the press" else is_let_go_at_the_start(desk)


def test_a_number_in_the_name_of_a_folder_is_no_counter(desk):
    desk.windows[FILES][1] = "New folder (2)"
    card = ask(drag())
    desk.windows[FILES][1] = "New folder (3)"
    assert "changed since you were asked" in go_on(drag(), card) and DOWN not in desk.events


def test_another_app_with_the_same_title_gets_nothing(desk):
    card = ask(drag())
    desk.windows[FILES][0] = "kate"
    assert "changed since you were asked" in go_on(drag(), card) and DOWN not in desk.events


def test_a_locked_screen_is_left_alone(desk, monkeypatch):
    monkeypatch.setattr(session, "screen_locked", lambda: True)
    assert ask(drag()) is None and "locked" in computer.computer_drag(**drag()) and desk.events == []


def test_a_mac_window_is_judged_by_its_real_program(monkeypatch):
    desk = put_on(monkeypatch, Desk("macos"))
    monkeypatch.setattr(computer.guard_macos, "front_refusal", lambda front: "Not there." if front[0] == "firefox" else None)
    assert ask(drag(end=ACROSS, to_app="firefox")) is None
    assert computer.computer_drag(**drag(end=ACROSS, to_app="firefox")) == "Not there." and desk.events == []


@pytest.mark.parametrize("system", ["portal", "ydotool"])
def test_a_desktop_that_does_not_say_where_windows_are_is_told_plainly(monkeypatch, system):
    desk = put_on(monkeypatch, Desk(system))
    desk.says_places = False
    assert ask(drag()) is None
    assert "doesn't tell Arty which window is at a place" in computer.computer_drag(**drag()) and desk.events == []


def test_x11_without_xdotool_and_an_unnamed_front_are_told_plainly(x11, monkeypatch):
    monkeypatch.setattr(computer, "_input_tool", lambda: "ydotool")
    assert "Dragging works on X11 with xdotool" in computer.computer_drag(**drag())
    x11.front = None
    assert "which window is in front" in computer.computer_drag(**drag())
    monkeypatch.setattr(computer, "_input_tool", lambda: None)
    monkeypatch.setattr(session, "have", lambda tool: False)
    assert "can't use their mouse and keyboard" in computer.computer_drag(**drag()) and x11.events == []


@pytest.mark.parametrize("count,kind", [(1, ("down",)), *((count, MOVES) for count in (1, 2, 7, 13, 20)), (1, ("up",))])
def test_the_button_is_let_go_after_a_failure_at_any_step(desk, count, kind):
    desk.before = on_the(count, kind, fail)
    answer = allowed(drag())
    assert answer.startswith("it broke. The drag stopped halfway: Arty went back to the start and let go of the mouse button.")
    assert is_let_go_at_the_start(desk) and not computer._drag_in_hand


@pytest.mark.parametrize("broken", [("escape",), MOVES, ("escape", *MOVES)])
def test_the_button_is_let_go_also_when_escape_or_the_way_back_fails(desk, monkeypatch, broken):
    def before(event):
        if DOWN in desk.events and event[0] in broken:
            fail()
        if DOWN in desk.events and event == ("up",) and "escape" in broken and not desk.events.count(("tried",)):
            desk.events.append(("tried",))
            fail()
    desk.before = before
    if desk.system == "ydotool":
        monkeypatch.setattr(session, "pointer_place", lambda: (desk.pointer[0], desk.pointer[1] + (DOWN in desk.events)))
    if "move" not in broken:
        monkeypatch.setattr(computer, "_refuse_a_third_window", lambda asked: fail())
    answer = allowed(drag())
    assert desk.events[-1] == UP and "let go of the mouse button" in answer
    is_back = "move" not in broken
    assert ("Escape" in answer) == ("escape" not in broken and not is_back) and ("back to the start" in answer) == is_back
    assert ("couldn't reach a free place" in answer) == (not is_back)


def test_a_button_that_cannot_be_let_go_is_said_plainly(desk):
    desk.before = on_the(1, MOVES, lambda: setattr(desk, "before", lambda event: fail()))
    answer = allowed(drag())
    assert "can't be sure that it let go" in answer and "clicking the left button once" in answer
    assert desk.events[-1] == ("all let go",)


def test_the_button_is_let_go_when_the_program_is_interrupted(desk):
    def interrupt():
        raise KeyboardInterrupt
    desk.before = on_the(5, MOVES, interrupt)
    card = ask(drag())
    with pytest.raises(KeyboardInterrupt):
        go_on(drag(), card)
    assert is_let_go_at_the_start(desk)


def test_leaving_in_the_middle_lets_go_and_does_nothing_without_a_drag(desk):
    assert computer.let_go_of_a_held_drag() == "" and desk.events == []
    desk.before = on_the(5, MOVES, lambda: (setattr(desk, "before", lambda event: None), computer.let_go_of_a_held_drag(), fail()))
    allowed(drag())
    assert is_let_go_at_the_start(desk)


def test_a_drag_that_was_ended_because_the_service_leaves_goes_no_further(desk):
    ended_at = []

    def leave():
        desk.before = lambda event: None
        computer.let_go_of_a_held_drag()
        ended_at.append(len(desk.events))
    desk.before = on_the(6, MOVES, leave)
    assert "Arty Desktop is closing" in allowed(drag())
    assert len(desk.events) <= ended_at[0] + 1 and desk.events.count(UP) == 1


def test_a_window_that_comes_forward_in_the_middle_gets_neither_the_drop_nor_escape(desk):
    desk.windows["0x9"] = ["polkit", "Password", 0, 600, 10, 10]
    desk.before = on_the(6, MOVES, lambda: setattr(desk, "front", "0x9"))
    answer = allowed(drag())
    assert "polkit: Password came to the front during the drag" in answer
    assert "Escape" not in answer and is_let_go_at_the_start(desk)
    assert len([event for event in desk.after_the_press if event[0] in MOVES]) <= 2 * computer.DRAG_MOVES_PER_BURST + 1


def test_a_window_that_comes_forward_at_the_last_move_gets_nothing(desk):
    desk.windows["0x9"] = ["polkit", "Password", 0, 600, 10, 10]
    desk.before = on_the(20, MOVES, lambda: setattr(desk, "front", "0x9"))
    assert "polkit: Password came to the front during the drag" in allowed(drag()) and is_let_go_at_the_start(desk)


def released_in(desk):
    return desk.window_at(*desk.pointer)


def test_a_window_over_the_start_gets_escape_first_and_the_button_goes_up_beside_it(desk):
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(50, 50, 100, 100), fail()))
    answer = allowed(drag())
    assert "Arty pressed Escape, moved to a free place in dolphin: Downloads and let go of the mouse button." in answer
    assert desk.events[-1] == UP and desk.events.index(ESCAPE) < desk.events.index(UP) and released_in(desk) == FILES


def test_a_window_nobody_was_asked_about_gets_neither_escape_nor_the_button(desk):
    for app in ("polkit", "arty"):
        desk.events.clear()
        desk.front, desk.on_top, desk.pointer = FILES, [], (0, 0)

        def come_forward(app=app):
            desk.lay_over(50, 50, 100, 100)
            desk.windows["0x9"][0], desk.front = app, "0x9"
        desk.before = on_the(6, MOVES, come_forward)
        answer = allowed(drag())
        assert "Escape" not in answer and "moved to a free place in dolphin: Downloads" in answer
        assert ESCAPE not in desk.events and desk.events[-1] == UP and released_in(desk) == FILES


def uncover(desk):
    desk.events.clear()
    desk.front, desk.on_top, desk.pointer = FILES, [], (0, 0)
    desk.windows.pop("0x9", None)


def framed(desk, monkeypatch):
    desk.windows[FILES][2:] = [0, 40, 500, 360]
    desk.windows["bar"] = ["dolphin", "Downloads", 0, 0, 500, 400]
    desk.frame = SimpleNamespace(inner=(0, 40, 500, 360), outer=(0, 0, 500, 400))
    monkeypatch.setattr(session, "is_pointer_on_the_frame", lambda window: desk.window_at(*desk.pointer) == "bar")


NOTHING_DROPPED = "Most programs then drop nothing"


def test_a_window_nobody_was_asked_about_over_the_start_sends_the_button_to_the_bar(x11, monkeypatch):
    framed(x11, monkeypatch)
    x11.before = on_the(6, MOVES, lambda: (x11.lay_over(50, 0, 100, 150), setattr(x11, "front", "0x9")))
    answer = allowed(drag())
    assert "moved to the bar or an edge of dolphin: Downloads and let go of the mouse button." in answer
    assert f"What was dragged may have been dropped at {x11.pointer} in dolphin: Downloads, and" in answer and NOTHING_DROPPED not in answer
    assert ESCAPE not in x11.events and x11.events[-1] == UP and released_in(x11) == "bar"


def test_after_escape_or_with_a_covered_bar_a_free_place_is_used(x11, monkeypatch):
    framed(x11, monkeypatch)
    x11.before = on_the(6, MOVES, lambda: (x11.lay_over(50, 50, 100, 100), fail()))
    assert "pressed Escape, moved to a free place in dolphin: Downloads" in allowed(drag()) and released_in(x11) == FILES
    uncover(x11)
    x11.before = on_the(6, MOVES, lambda: (x11.lay_over(0, 0, 500, 150), setattr(x11, "front", "0x9")))
    answer = allowed(drag())
    assert "Escape" not in answer and "moved to a free place in dolphin: Downloads" in answer and released_in(x11) == FILES


def test_what_may_have_been_dropped_and_where_is_said(desk, monkeypatch):
    desk.before = on_the(6, MOVES, fail)
    assert NOTHING_DROPPED in allowed(drag())
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(50, 50, 100, 100), fail()))
    answer, let_go_at = allowed(drag()), desk.pointer
    uncover(desk)
    assert f"free place in dolphin: Downloads and let go of the mouse button. What was dragged may have been dropped at {let_go_at} in dolphin: Downloads, " in answer
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(0, 0, *SCREEN), fail()))
    covered = allowed(drag())
    assert "What was dragged may have been dropped at (100, 100) in notes: Notes, and" in covered
    uncover(desk)
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(0, 0, *SCREEN), monkeypatch.setattr(session, "pointer_place", lambda: None), fail()))
    lost = allowed(drag(end=ACROSS, to_app="firefox"))
    assert NOTHING_DROPPED not in answer + covered + lost and "What was dragged may have been dropped wherever the mouse pointer was, and" in lost


@pytest.mark.parametrize("seconds,most_tries", [(0.05, 12), (0, 0)])
def test_the_search_for_a_free_place_ends_after_a_short_time_in_all(x11, monkeypatch, seconds, most_tries):
    assert computer.FRAME_PLACE_SECONDS < computer.FREE_PLACE_SECONDS <= 1
    monkeypatch.setattr(computer, "FREE_PLACE_SECONDS", seconds)
    monkeypatch.setattr(computer, "FRAME_PLACE_SECONDS", seconds / 2)
    monkeypatch.setattr(computer, "DRAG_MOVE_SECONDS", 0.005)
    framed(x11, monkeypatch)
    covered_at = []

    def cover():
        x11.lay_over(0, 0, *SCREEN)
        x11.front = "0x9"
        covered_at.append(len(x11.events))
    x11.before = on_the(6, MOVES, cover)
    assert "couldn't reach a free place" in allowed(drag(end=ACROSS, to_app="firefox")) and x11.events[-1] == UP
    steps_to_the_start = [event for event in x11.events[covered_at[0]:] if event[1:] == START]
    tries = [event for event in x11.events[covered_at[0] + computer.DRAG_MOVES_PER_BURST:] if event[0] in MOVES and event[1:] != START]
    assert len(steps_to_the_start) == 3 and len(tries) <= most_tries


def test_the_start_is_tried_again_while_a_window_lags_behind(desk, monkeypatch):
    monkeypatch.setattr(computer, "DROP_WAIT_SECONDS", SOON_SECONDS)
    monkeypatch.setattr(computer, "ACTIVATE_POLL_SECONDS", 0)
    refuse, tried = computer._refuse_a_place_outside, []

    def catch_up(window):
        tried.append(desk.pointer)
        desk.on_top = desk.on_top if len(tried) == 1 else []
        refuse(window)
    monkeypatch.setattr(computer, "_refuse_a_place_outside", catch_up)
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(50, 50, 100, 100), fail()))
    assert "Arty went back to the start and let go" in allowed(drag()) and tried == [START, START] and is_let_go_at_the_start(desk)


def test_the_start_is_used_when_escape_makes_it_free(desk):
    def close_at_escape(event):
        if event == ESCAPE:
            desk.on_top = []

    def cover():
        desk.lay_over(50, 50, 100, 100)
        desk.before = close_at_escape
        fail()
    desk.before = on_the(6, MOVES, cover)
    answer = allowed(drag())
    assert "Arty pressed Escape, went back to the start and let go of the mouse button. Most programs then drop nothing" in answer
    assert desk.events[-1] == UP and desk.pointer == START


def test_without_a_free_place_the_pointer_goes_back_to_the_start_all_the_same(desk):
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(0, 0, *SCREEN), fail()))
    assert "couldn't reach a free place" in allowed(drag()) and desk.pointer == START and desk.events[-1] == UP


def test_the_free_place_nearest_to_the_start_is_used(desk):
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(250, 150, 100, 100), fail()))
    start = (300, 200)
    assert "moved to a free place" in allowed(drag(start=start, end=(20, 20)))
    free = [spot for spot in computer._spots_over((0, 0, 500, 400)) if desk.window_at(*spot) == FILES]
    assert math.dist(desk.pointer, start) == min(math.dist(spot, start) for spot in free) and desk.pointer != free[0]


def test_free_places_are_given_in_pixels_of_the_screen(monkeypatch):
    desk = put_on(monkeypatch, Desk("portal"))
    windows = [session.LocatedWindow("dolphin", "Downloads", 100, 50, 250, 200, FILES)]
    monkeypatch.setattr(session, "placed_windows", lambda: ((-100, 0, 500, 400), windows))
    spots = computer._spots_in(FILES)
    assert spots[0] == (440, 132) and spots[-1] == (858, 466) and len(spots) == 36 and desk.events == []


def test_with_the_first_window_covered_the_other_asked_one_is_used(desk):
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(0, 0, 500, 400), fail()))
    answer = allowed(drag(end=ACROSS, to_app="firefox"))
    assert "moved to a free place in firefox: New message" in answer and released_in(desk) == MAIL
    desk.windows.pop("0x9")
    desk.on_top = []
    desk.before = on_the(6, MOVES, lambda: (desk.lay_over(0, 0, *SCREEN), fail()))
    assert "couldn't reach a free place in dolphin: Downloads and let go of the mouse button" in allowed(drag()) and desk.events[-1] == UP


def test_a_window_that_turned_into_a_password_window_is_no_free_place(desk):
    def cover_and_change():
        desk.lay_over(0, 0, 500, 400)
        desk.windows[MAIL][1] = "Bitwarden"
        fail()
    desk.before = on_the(6, MOVES, cover_and_change)
    assert "couldn't reach a free place in dolphin: Downloads" in allowed(drag(end=ACROSS, to_app="firefox")) and released_in(desk) != MAIL


def test_a_drag_that_was_ended_at_the_last_move_is_not_let_go_twice(desk):
    desk.before = on_the(20, MOVES, lambda: (setattr(desk, "before", lambda event: None), computer.let_go_of_a_held_drag()))
    assert "Arty Desktop is closing" in allowed(drag()) and desk.events.count(UP) == 1


def test_a_hand_that_keeps_pushing_ends_with_escape_before_the_button_goes_up(desk, monkeypatch):
    is_pushed = []
    desk.before = on_the(6, MOVES, lambda: (is_pushed.append(True), setattr(desk, "before", lambda event: None), fail()))
    pushes = itertools.cycle((40, -40))
    monkeypatch.setattr(session, "pointer_place", lambda: (desk.pointer[0] + (next(pushes) if is_pushed else 0), desk.pointer[1]))
    assert "pressed Escape, moved to a free place" in allowed(drag())
    assert desk.events.index(ESCAPE) < desk.events.index(UP) and released_in(desk) == FILES


def test_a_pointer_that_is_not_at_the_start_never_presses(desk, monkeypatch):
    monkeypatch.setattr(session, "pointer_place", lambda: (desk.pointer[0] + 40, desk.pointer[1]))
    assert "(100, 100) isn't in dolphin: Downloads" in allowed(drag()) and DOWN not in desk.events


def test_a_new_reply_forgets_the_yes(desk):
    card = ask(drag())
    registry.start_reply("something else")
    assert "nobody was asked" in go_on(drag(), card) and desk.events == []


def two_alike(desk):
    desk.windows = {window: ["dolphin", "Downloads", left, 0, 500, 400] for window, left in ((FILES, 0), (MAIL, 500))}
    cards = []
    for window in (FILES, MAIL):
        desk.front = window
        cards.append(ask({"from_target": "a.txt", "to_target": "Old"}))
    assert cards[0] == cards[1]
    return cards


@pytest.mark.parametrize("wrap", [lambda card: card, lambda card: computer.reworded_card(card, f"starfire asks: {card}")])
def test_a_yes_belongs_to_its_own_card_and_window(desk, monkeypatch, wrap):
    cards = two_alike(desk)
    raised = []
    monkeypatch.setattr(computer, "_activate_window", lambda window: raised.append(window) or setattr(desk, "front", window))
    places = {FILES: {"a.txt": START, "Old": INSIDE}, MAIL: {"a.txt": (600, 100), "Old": (900, 300)}}
    monkeypatch.setattr(computer, "_locate", lambda target: places[desk.front][target])
    args = {"from_target": "a.txt", "to_target": "Old"}
    assert "(100, 100)" in go_on(args, wrap(cards[0])) and raised == [FILES]
    assert "nobody was asked" in go_on(args, wrap(cards[0]))
    assert "(600, 100)" in go_on(args, wrap(cards[1])) and raised == [FILES, MAIL]


def test_a_no_to_one_card_leaves_the_other_open(desk):
    first, second = two_alike(desk)
    registry.consent_refused("computer_drag", "{}", card=first)
    args = {"from_target": "a.txt", "to_target": "Old"}
    assert "nobody was asked" in go_on(args, first) and "nobody was asked" not in go_on(args, second)


def test_the_page_note_keeps_the_card(x11, monkeypatch):
    monkeypatch.setitem(registry._reply, "read_a_web_page", True)
    assert allowed(drag()).startswith("Dragged")


def test_one_ydotool_move_that_falls_short_is_followed_by_another(monkeypatch):
    desk = put_on(monkeypatch, Desk("ydotool"))

    def falls_short(command):
        desk.happens(("drag", desk.pointer[0] + int(command[3]) * 9 // 10, desk.pointer[1] + int(command[5]) * 9 // 10))
    monkeypatch.setattr(computer, "_send", falls_short)
    computer._drag_to(500, 400)
    assert computer._is_pointer_at((500, 400)) and len(desk.events) == 2


def service_part(names, stand_ins):
    parts = [part for part in ast.parse((SERVER / "arty_server.py").read_text(encoding="utf-8")).body if getattr(part, "name", "") in names]
    exec(compile(ast.Module(parts, []), "arty_server.py", "exec"), stand_ins)
    return [stand_ins[name] for name in names]


def test_the_service_lets_go_of_a_held_drag_before_it_ends():
    done = []
    stand_ins = {"_is_leaving": threading.Event(), "threading": threading, "SAVE_WAIT_SECONDS": SOON_SECONDS,
                 "computer": SimpleNamespace(let_go_for_good=lambda: done.append("let go")),
                 "_save_open_replies": lambda: done.append("saved"),
                 "signal": SimpleNamespace(signal=lambda *told: None, SIG_DFL=0, raise_signal=lambda number: done.append("ended"))}
    [leave] = service_part(["_leave_after_the_saves"], stand_ins)
    leave(15, None)
    assert done == ["let go", "saved", "ended"]


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setitem(registry._HANDLERS, "computer_drag", (computer.computer_drag, lambda: True))


def test_a_linked_app_runs_and_refuses_by_its_own_card(x11, switched_on):
    answers = iter([{"ok": False}, None])
    question_for, ask_and_run = service_part(["_link_question", "_ask_and_run_step"], {
        "link": link, "computer": computer, "tools": registry, "json": json, "_linked_name": lambda: "starfire", "_paused_refusal": lambda: next(answers),
        "_run_asked_step": lambda name, arguments, card, request: {"ok": True, "result": registry.run(name, json.dumps(arguments), card=card)}})
    refused, kept = question_for("computer_drag", drag()), question_for("computer_drag", drag())
    assert refused == kept and refused.startswith("starfire asks to do this")
    ask_and_run("computer_drag", drag(), refused, None)
    assert "nobody was asked" in registry.run("computer_drag", json.dumps(drag()), card=refused)
    assert ask_and_run("computer_drag", drag(), kept, None)["result"].startswith("Dragged")


@pytest.mark.parametrize("is_allowed", [True, False])
def test_a_reply_runs_and_refuses_by_its_own_card(x11, switched_on, monkeypatch, is_allowed):
    asked = []

    def stream(messages, offer, lead, **options):
        if len(messages) > 2:
            return {"content": "Done."}
        return {"content": "", "tool_calls": [{"id": "1", "function": {"name": "computer_drag", "arguments": json.dumps(drag())}}]}
        yield
    monkeypatch.setattr(brain, "_stream", stream)
    monkeypatch.setattr(brain, "load_history", lambda: [])
    monkeypatch.setattr(confirm, "wait", lambda card, timeout=None: asked.append(dict(computer._asked_drags)) or is_allowed)
    list(brain.llm_stream("drag it"))
    assert len(asked[0]) == 1 and computer._asked_drags == {} and (DOWN in x11.events) is is_allowed


def test_a_window_that_lies_over_the_end_at_the_last_moment_gets_nothing(desk):
    desk.before = on_the(20, MOVES, lambda: desk.lay_over(390, 290, 50, 50))
    assert "Didn't let go there" in allowed(drag()) and is_let_go_at_the_start(desk)


def test_a_pointer_that_was_pushed_aside_does_not_let_go_there(desk, monkeypatch):
    monkeypatch.setattr(computer, "YDOTOOL_NUDGES", 0)
    is_pushed = []
    desk.before = on_the(20, MOVES, lambda: is_pushed.append(True))
    monkeypatch.setattr(session, "pointer_place", lambda: (desk.pointer[0] + 40, desk.pointer[1]) if is_pushed else desk.pointer)
    assert "Didn't let go there" in allowed(drag()) and desk.events[-1] == UP and released_in(desk) == FILES


class Watch:
    def __init__(self):
        self.quiet = True

    def quiet_since(self, moment):
        return self.quiet

    def close(self):
        return None


@pytest.fixture
def control(monkeypatch):
    for name, seconds in {"SETTLE_SECONDS": 0.01, "SETTLE_LIMIT_SECONDS": 0.1, "INJECTION_GAP_SECONDS": 0.02, "WATCH_EVERY_SECONDS": 0.005}.items():
        monkeypatch.setattr(screen_control, name, seconds)
    monkeypatch.setattr(screen_control, "enabled", lambda: True)
    watch, is_over = Watch(), threading.Event()
    made = screen_control.Control(make_watch=lambda: watch)
    made.watch = watch
    monkeypatch.setattr(screen_control, "control", made)

    def acknowledge():
        while not is_over.wait(0.005):
            made.indicator_shown(made.state()["session"])
    threading.Thread(target=acknowledge, daemon=True).start()
    yield made
    is_over.set()
    made.stop(screen_control.FINISHED)


@pytest.mark.real_screen_control
@pytest.mark.parametrize("act,said", [
    (lambda control: setattr(control.watch, "quiet", False), "you used the mouse or keyboard"),
    (lambda control: control.stop(screen_control.STOPPED_BY_BUTTON), "you pressed Stop"),
    (lambda control: control.stop(screen_control.STOPPED_BY_TIMEOUT), "timed out")])
def test_a_stop_in_the_middle_lets_go_at_once_and_says_so(desk, control, act, said):
    desk.before = on_the(8, MOVES, lambda: act(control))
    answer = allowed(drag())
    assert said in answer and "The drag stopped halfway: Arty went back to the start and let go" in answer
    assert is_let_go_at_the_start(desk)
    assert len([event for event in desk.after_the_press if event[0] in MOVES]) <= 2 * computer.DRAG_MOVES_PER_BURST + 1


@pytest.mark.real_screen_control
def test_a_stop_before_the_press_drags_nothing(desk, control):
    card = ask(drag())
    control.watch.quiet = False
    assert "Nothing was done." in go_on(drag(), card)
    control.watch.quiet = True
    control.new_reply()
    card = ask(drag())
    desk.before = lambda event: fail()
    assert go_on(drag(), card) == "it broke" and DOWN not in desk.events


def while_a_drag_runs(card, args):
    answers = []
    running = threading.Thread(target=lambda: answers.append(go_on(args, card)), daemon=True)
    running.start()
    return running, answers


@pytest.mark.real_screen_control
@pytest.mark.parametrize("held_up_at", [("move", *START), DOWN])
def test_closing_waits_for_a_press_and_lets_go_after_it(desk, control, held_up_at):
    is_there, may_go_on = threading.Event(), threading.Event()

    def hold_up(event):
        if event == held_up_at and not is_there.is_set():
            is_there.set()
            assert may_go_on.wait(SOON_SECONDS)
    card = ask(drag())
    desk.before = hold_up
    running, answers = while_a_drag_runs(card, drag())
    assert is_there.wait(SOON_SECONDS)
    closing = threading.Thread(target=computer.let_go_for_good, daemon=True)
    closing.start()
    closing.join(0.1)
    assert closing.is_alive()
    may_go_on.set()
    closing.join(SOON_SECONDS)
    running.join(SOON_SECONDS)
    assert "Arty Desktop is closing" in answers[0] and "Nothing was dragged" not in answers[0]
    assert desk.events.count(DOWN) == 1 and is_let_go_at_the_start(desk)


@pytest.mark.real_screen_control
def test_after_closing_nothing_presses_any_more(desk, control):
    card = ask(drag())
    computer.let_go_for_good()
    assert "Arty Desktop is closing. Nothing was dragged." in go_on(drag(), card)
    control.new_reply()
    assert "Arty Desktop is closing" in go_on(drag(), ask(drag())) and DOWN not in desk.events
    pressed = []
    with pytest.raises(screen_control.ControlStopped):
        control.inject(lambda: pressed.append(True))
    assert pressed == []


@pytest.mark.real_screen_control
def test_a_press_that_outlasts_the_wait_of_closing_is_let_go_again(desk, control, monkeypatch):
    monkeypatch.setattr(screen_control, "FINISH_AN_INJECTION_SECONDS", 0.05)
    closed_first = []

    def close_first(event):
        if event == DOWN and not closed_first:
            closed_first.append(True)
            closing = threading.Thread(target=computer.let_go_for_good, daemon=True)
            closing.start()
            closing.join(SOON_SECONDS)
            closed_first.append(closing.is_alive())
    card = ask(drag())
    desk.before = close_first
    assert "Arty Desktop is closing" in go_on(drag(), card)
    assert closed_first == [True, False] and desk.events.count(DOWN) == 1 and desk.events[-1] == UP


@pytest.mark.real_screen_control
def test_without_a_session_nothing_is_dragged(desk, control, monkeypatch):
    card = ask(drag())
    monkeypatch.setattr(screen_control, "enabled", lambda: False)
    assert go_on(drag(), card).startswith("Screen control is off") and desk.events == []


@pytest.mark.real_screen_control
def test_letting_go_after_a_failure_is_not_taken_for_the_persons_own_input(desk, control):
    def letting_go(event):
        control.watch.quiet = False
        time.sleep(0.03)
        control.watch.quiet = True

    def break_off():
        desk.before = letting_go
        fail()
    desk.before = on_the(5, MOVES, break_off)
    assert "it broke" in allowed(drag()) and control.state()["active"]


@pytest.fixture
def connection(monkeypatch):
    made = SimpleNamespace(sent=[], answer=lambda: SimpleNamespace(header=SimpleNamespace(message_type="return"), body=()), closed=[])

    def send_and_get_reply(message, timeout):
        made.sent.append(message)
        return made.answer()
    made.send_and_get_reply, made.close = send_and_get_reply, lambda: made.closed.append(True)
    monkeypatch.setattr(portal, "new_method_call", lambda address, method, signature, body: (method, *body[2:]), raising=False)
    monkeypatch.setattr(portal, "DBusAddress", lambda *parts: parts, raising=False)
    monkeypatch.setattr(portal, "MessageType", SimpleNamespace(error="error"), raising=False)
    for key, value in {"connection": made, "session": "/session", "stream": 7, "size": SCREEN}.items():
        monkeypatch.setitem(portal._open, key, value)
    return made


def ended():
    raise OSError("the bus went away")


@pytest.mark.parametrize("answer", [ended, lambda: SimpleNamespace(header=SimpleNamespace(message_type="error"), body=("closed",))])
def test_a_held_drag_never_opens_a_new_portal_session(connection, monkeypatch, answer):
    monkeypatch.setattr(portal, "open_dbus_connection", lambda bus: pytest.fail("a new session"))
    portal.left_button(True)
    portal.drag_to(500, 400, screen_size=SCREEN)
    assert connection.sent == [("NotifyPointerButton", portal.BTN_LEFT, 1), ("NotifyPointerMotionAbsolute", 7, 500.0, 400.0)]
    connection.answer = answer
    for step in (lambda: portal.drag_to(1, 1), lambda: portal.drag_to(1, 1), lambda: portal.left_button(False)):
        with pytest.raises(portal.PortalError):
            step()
    assert connection.closed == [True]


def test_a_drag_is_scaled_to_the_units_of_the_portal(connection, monkeypatch):
    monkeypatch.setitem(portal._open, "size", (500, 400))
    portal.drag_to(500, 400, screen_size=SCREEN)
    portal.drag_to(1000, 800, screen_size=SCREEN)
    assert connection.sent == [("NotifyPointerMotionAbsolute", 7, 250.0, 200.0), ("NotifyPointerMotionAbsolute", 7, 499.0, 399.0)]


def test_letting_go_after_the_portal_session_ended_tries_a_new_one(connection, monkeypatch):
    again = []
    monkeypatch.setattr(portal, "_notify", lambda method, signature, *arguments: again.append((method, *arguments)))
    portal.let_go()
    assert connection.sent == [("NotifyPointerButton", portal.BTN_LEFT, 0)] and again == []
    connection.answer = ended
    portal.let_go()
    assert again == [("NotifyPointerButton", portal.BTN_LEFT, 0)]


def test_a_portal_session_that_ends_halfway_still_lets_go_through_a_new_one(monkeypatch):
    desk = put_on(monkeypatch, Desk("portal"))

    def ends_after_a_while(method, signature, *arguments):
        if len(desk.events) > 9:
            raise portal.PortalError("The desktop's connection for the mouse ended.")
        desk.told_by_the_portal(method, signature, *arguments)
    monkeypatch.setattr(portal, "_notify_while_held", ends_after_a_while)
    answer = allowed(drag())
    assert "connection for the mouse ended. The drag stopped halfway: Arty pressed Escape, couldn't reach a free place" in answer
    assert desk.events[-1] == UP and desk.events.index(ESCAPE) < desk.events.index(UP)


def test_the_mac_drags_with_the_button_held_in_screen_points(monkeypatch):
    posted = []
    quartz = SimpleNamespace(CGEventCreateMouseEvent=lambda source, kind, point, button: {"kind": kind, "point": point, "button": button},
                             CGEventSetIntegerValueField=lambda event, field, value: event.update({field: value}),
                             CGEventPost=lambda tap, event: posted.append((event["kind"], event["point"], event["button"])))
    monkeypatch.setattr(mac_desktop, "_controller", lambda: quartz)
    monkeypatch.setattr(mac_desktop, "screen_points", lambda: (500, 400))
    mac_desktop.move_to(100, 100, SCREEN)
    mac_desktop.left_button(True, 100, 100, SCREEN)
    mac_desktop.drag_to(200, 200, SCREEN)
    mac_desktop.left_button(False, 200, 200, SCREEN)
    assert posted == [(5, (50, 50), 0), (1, (50, 50), 0), (6, (100, 100), 0), (2, (100, 100), 0)]


def test_a_mac_window_is_named_by_the_program_that_owns_it(monkeypatch):
    asked = []
    window = mac_desktop.MacWindow("12", 77, "Notes", "Shopping", mac_desktop.NORMAL_WINDOW_LAYER)
    monkeypatch.setattr(mac_desktop, "windows_front_to_back", lambda: [window])
    monkeypatch.setattr(mac_desktop, "_ask", lambda command, timeout: asked.append(command) or SimpleNamespace(
        returncode=0, stdout="77\tNotes\tcom.apple.Notes\n", stderr=""))
    named = mac_desktop.named_window("12")
    assert named == ("Notes", "Shopping") and named.bundle_id == "com.apple.Notes" and mac_desktop.named_window("13") is None
    assert "set frontProcess to first application process whose unix id is 77" in asked[0]


def test_windows_moves_the_pointer_and_holds_the_real_button(monkeypatch):
    sent, places = [], []
    monkeypatch.setattr(win_desktop, "_user", lambda: SimpleNamespace(SetCursorPos=lambda x, y: places.append((x, y)) or x < 900))
    monkeypatch.setattr(win_desktop, "_send", lambda inputs: sent.extend(event.mi.dwFlags for event in inputs))
    win_desktop.move_to(5, 6)
    win_desktop.left_button(True)
    win_desktop.left_button(False)
    assert places == [(5, 6)] and sent == [win_desktop.MOUSEEVENTF_LEFTDOWN, win_desktop.MOUSEEVENTF_LEFTUP]
    with pytest.raises(RuntimeError, match="couldn't move the mouse"):
        win_desktop.move_to(900, 6)


@pytest.mark.parametrize("told,place", [("X=50\nY=60\nSCREEN=0\nWINDOW=9", (50, 60)), ("X=50", None), (None, None)])
def test_x11_says_where_the_pointer_is(monkeypatch, told, place):
    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(session, "run", lambda command, timeout=2.0: told)
    assert session.pointer_place() == place


@pytest.mark.parametrize("request_text,is_wanted", [("drag the file to the folder", True), ("move the slider", True), ("click Save", True),
                                                    ("tell me about dragons", False), ("what is the weather", False)])
def test_a_small_model_gets_it_only_together_with_clicking(request_text, is_wanted):
    wanted = registry.wanted_tools(request_text)
    assert ("computer_drag" in wanted) is ("computer_click" in wanted) is is_wanted


def test_it_stands_in_the_lists_of_screen_tools_and_not_in_the_voice_parts(monkeypatch):
    assert "computer_drag" in computer.SCREEN_TOOLS and "computer_drag" in computer.STEP_TITLES and "computer_drag" in computer.PROMPT
    assert "computer_drag" not in PARTS_VOICE.read_text(encoding="utf-8") and "computer_drag" not in registry.OUTSIDE_READS
    assert registry.describe("computer_drag", {"from_target": "a.txt", "to_x": 5, "to_y": 6}) == ("dragging a.txt to (5, 6)", "computer")
    monkeypatch.setattr(learning_pages, "holds_any", lambda: True)
    assert registry._held_back_after_a_learning_page("computer_drag")
