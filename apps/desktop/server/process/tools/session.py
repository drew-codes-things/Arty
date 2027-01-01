"""Which kind of Linux desktop this is, and the few command-line tools the
other tools use to ask it things (xprop, kdotool, ...).

Under Wayland a program can't ask which window is in front or move the mouse
the way it can under X11, so everything here answers None, "" or {} when the
desktop won't say, and callers carry on without.
"""
import contextlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import namedtuple

from process.tools import mac_desktop, shell, win_desktop


def kind():
    """"x11", "wayland", or "" when there is no desktop session (a headless
    server running only Telegram, for one)."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    declared = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
    if declared in ("x11", "wayland"):
        return declared
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    return "x11" if os.environ.get("DISPLAY") else ""


def have(command):
    return shutil.which(command) is not None


def _asked_of_the_mac(question, fallback):
    try:
        return question()
    except RuntimeError:
        return fallback


def screen_locked():
    if kind() == "macos":
        return _asked_of_the_mac(mac_desktop.screen_locked, False)
    session_id = os.environ.get("XDG_SESSION_ID", "").strip()
    if not kind() or not session_id or not have("loginctl"):
        return False
    return run(["loginctl", "show-session", session_id, "-p", "LockedHint", "--value"]) == "yes"


def run(args, timeout=2.0):
    """Stdout of a command, or None if it isn't installed, failed or timed out."""
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                             stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def spawn(command):
    """Start a program and leave it running. True if it started."""
    try:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, **shell.process_options())
    except OSError:
        return False
    try:
        return proc.wait(timeout=3) == 0
    except subprocess.TimeoutExpired:
        return True  # still running: the program itself, not just its launcher


_WINDOW_ID = re.compile(r"0x[0-9a-fA-F]+")
_PLACE_LINE = re.compile(r"^\s*(Absolute upper-left X|Absolute upper-left Y|Width|Height):\s*(-?\d+)\s*$", re.M)
_PLACE_NAMES = {"Absolute upper-left X": "x", "Absolute upper-left Y": "y", "Width": "width", "Height": "height"}
LocatedWindow = namedtuple("LocatedWindow", "app title x y width height window_id")
ScreenWindow = namedtuple("ScreenWindow", "window_id x y width height")
Frame = namedtuple("Frame", "window_id inner outer")
_SCREEN_WINDOW_LINE = re.compile(r"^[ \t]+(0x[0-9a-fA-F]+)[ \t].*[ \t](\d+)x(\d+)\+(-?\d+)\+(-?\d+)[ \t]+\+-?\d+\+-?\d+[ \t]*$", re.M)
_ROOT_ID_LINE = re.compile(r"^[ \t]*Root window id:[ \t]*(0x[0-9a-fA-F]+)", re.M)
_PARENT_ID_LINE = re.compile(r"^[ \t]*Parent window id:[ \t]*(0x[0-9a-fA-F]+)", re.M)
_HIDDEN_MAP_STATE = re.compile(r"^[ \t]*Map State:[ \t]*(IsUnMapped|IsUnviewable)[ \t]*$", re.M)
MAX_FRAME_DEPTH = 8
_POINTER_LINE = re.compile(r"^(X|Y|WINDOW)=(-?\d+)$", re.M)
ACTIVATE_SECONDS = 3.0
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')


def parse_xprop(text):
    """(app, title) from the output of `xprop WM_CLASS _NET_WM_NAME WM_NAME`."""
    app = title = ""
    for line in text.splitlines():
        name, _, value = line.partition("=")
        quoted = _QUOTED.findall(value)
        if not quoted:
            continue
        if name.startswith("WM_CLASS"):
            app = quoted[-1]  # "instance", "Class": the class is the last
        elif name.startswith("_NET_WM_NAME"):
            title = quoted[0]
        elif name.startswith("WM_NAME") and not title:
            title = quoted[0]
    return app, title


def _x11_window(window_id):
    info = run(["xprop", "-id", window_id, "WM_CLASS", "_NET_WM_NAME", "WM_NAME"])
    return parse_xprop(info) if info else None


def _kwin_windows():
    from process.tools import desktop

    if kind() != "wayland" or not desktop.available():
        return None
    try:
        return desktop.window_records()
    except desktop.DesktopError:
        return None


FRONT_WINDOW_CACHE_SECONDS = 1.0
FRONT_RECORD_FIELDS = ("id", "app", "title")
FrontAnswer = namedtuple("FrontAnswer", "window problem")
LAST_KNOWN_SECONDS = 10.0
SECRET_LAST_KNOWN_SECONDS = 60.0
SaidByGnome = namedtuple("SaidByGnome", "asked_at answered_at record problem")
_front_answer = {}
_last_said = {}
_gnome_lock = threading.Lock()
_silence = {"is_noticed": False, "is_told": False}
_front_reading = threading.local()


class FrontWindowUnknown(RuntimeError):
    pass


def kwin_names_the_front():
    from process.tools import desktop

    return kind() == "wayland" and not have("kdotool") and desktop.kwin_reachable()


def forget_front_window():
    _front_answer.clear()
    _front_reading.problem = None


def forget_last_known_front():
    _last_said.clear()


def last_known_front():
    said = _last_said.get("gnome")
    return (said.record["app"], said.record["title"]) if said and said.record else None


@contextlib.contextmanager
def relying_on_the_last_known_front(is_secret=lambda front: False):
    _front_reading.relies_on_last_known, _front_reading.is_secret = True, is_secret
    try:
        yield
    finally:
        _front_reading.relies_on_last_known = False


def last_front_problem():
    return getattr(_front_reading, "problem", None)


def _is_front_record(record):
    return isinstance(record, dict) and all(isinstance(record.get(field), str) for field in FRONT_RECORD_FIELDS) \
        and bool(record["app"] or record["title"])


def _ask_kwin_for_the_front():
    from process.tools import desktop

    try:
        record = desktop.front_window_record()
    except desktop.DesktopError as error:
        return None, f"KWin didn't say ({error})"
    if not _is_front_record(record):
        return None, "KWin named no window"
    return record, None


def _remembered_front(who, ask):
    cached = _front_answer.get(who)
    if cached is None or time.monotonic() - cached[0] >= FRONT_WINDOW_CACHE_SECONDS:
        answer = ask()
        cached = (time.monotonic(), *answer)
        _front_answer[who] = cached
    _answered_at, record, problem = cached
    if problem:
        raise FrontWindowUnknown(problem)
    return record


def _kwin_front():
    return _remembered_front("kwin", _ask_kwin_for_the_front)


def gnome_names_the_front():
    from process.tools import accessibility

    return kind() == "wayland" and not have("kdotool") and accessibility.reachable()


def _ask_gnome_for_the_front():
    from process.tools import accessibility

    asked_at = time.monotonic()
    try:
        record, problem, is_answer = accessibility.front_window_record(), None, True
    except accessibility.AccessibilityOff:
        record, problem, is_answer = None, None, True
    except (accessibility.GnomeItselfInFront, accessibility.NamesNoWindow) as error:
        record, problem, is_answer = None, error, True
    except accessibility.AccessibilityError as error:
        record, problem, is_answer = None, error, False
    return _keep_the_newest(SaidByGnome(asked_at, time.monotonic(), record, problem), is_answer)


def _keep_the_newest(said, is_answer):
    with _gnome_lock:
        newest = _last_said.get("gnome")
        if newest is not None and newest.asked_at > said.asked_at:
            said = newest
        elif is_answer:
            _last_said["gnome"] = said
            _silence.update(is_noticed=False, is_told=False)
        _front_answer["gnome"] = said
        return said


def did_gnome_answer():
    said = _front_answer.get("gnome")
    return said is None or said == _last_said.get("gnome")


def has_gnome_just_gone_silent():
    with _gnome_lock:
        is_news = _silence["is_noticed"] and not _silence["is_told"]
        _silence["is_told"] = _silence["is_noticed"]
        return is_news


def _seconds_it_counts(said):
    is_secret = said.record and _front_reading.is_secret((said.record["app"], said.record["title"]))
    return SECRET_LAST_KNOWN_SECONDS if is_secret else LAST_KNOWN_SECONDS


def _last_said_while_it_counts():
    with _gnome_lock:
        said = _last_said.get("gnome")
        if said is None or time.monotonic() - said.answered_at < _seconds_it_counts(said):
            return said
        _silence["is_noticed"] = True
        return None


def _gnome_front():
    said = _front_answer.get("gnome")
    if said is None or time.monotonic() - said.answered_at >= FRONT_WINDOW_CACHE_SECONDS:
        said = _ask_gnome_for_the_front()
    if said.problem and getattr(_front_reading, "relies_on_last_known", False):
        said = _last_said_while_it_counts() or said
    if said.problem:
        raise FrontWindowUnknown(said.problem)
    return said.record


def _known_not_to_be_a_window(problem):
    from process.tools import accessibility

    return str(problem) if isinstance(problem, accessibility.GnomeItselfInFront) else None


def _gnome_front_answer():
    try:
        record = _gnome_front()
    except FrontWindowUnknown as unknown:
        return FrontAnswer(None, _known_not_to_be_a_window(*unknown.args))
    return FrontAnswer((record["app"], record["title"]) if record else None, None)


def _front_through_gnome():
    try:
        return _gnome_front()
    except FrontWindowUnknown:
        return None


def is_accessibility_off():
    if not gnome_names_the_front():
        return False
    try:
        return _gnome_front() is None
    except FrontWindowUnknown:
        return False


def does_gnome_name_no_window():
    from process.tools import accessibility

    if not gnome_names_the_front():
        return False
    try:
        _gnome_front()
    except FrontWindowUnknown as unknown:
        return isinstance(*unknown.args, accessibility.NamesNoWindow)
    return False


def _gnome_windows():
    from process.tools import accessibility

    try:
        return accessibility.window_records()
    except accessibility.AccessibilityError:
        return []


def _kwin_front_answer():
    try:
        record = _kwin_front()
    except FrontWindowUnknown as unknown:
        return FrontAnswer(None, str(unknown))
    return FrontAnswer((record["app"], record["title"]), None)


def _x11_front():
    if not have("xprop"):
        return FrontAnswer(None, None)
    root = run(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
    if root is None:
        return FrontAnswer(None, "xprop didn't say")
    found = _WINDOW_ID.search(root)
    if not found or int(found.group(), 16) == 0:
        return FrontAnswer(None, None)
    window = _x11_window(found.group())
    return FrontAnswer(window, None if window else "xprop couldn't describe it")


def _kdotool_front():
    app = run(["kdotool", "getactivewindow", "getwindowclassname"])
    if not app:
        return FrontAnswer(None, "kdotool didn't say")
    title = run(["kdotool", "getactivewindow", "getwindowname"])
    return FrontAnswer((app, title or ""), None)


def _mac_front():
    try:
        return FrontAnswer(mac_desktop.front_window(), None)
    except RuntimeError as problem:
        return FrontAnswer(None, str(problem))


def checked_front_window():
    if kind() == "windows":
        return FrontAnswer(win_desktop.front_window(), None)
    if kind() == "macos":
        return _mac_front()
    if kind() == "x11":
        return _x11_front()
    if kind() == "wayland" and have("kdotool"):
        return _kdotool_front()
    if kwin_names_the_front():
        return _kwin_front_answer()
    if gnome_names_the_front():
        return _gnome_front_answer()
    return FrontAnswer(None, None)


def _front_through_kwin():
    try:
        return _kwin_front()
    except FrontWindowUnknown:
        return None


def _titles_by_app(records):
    out = {}
    for record in records:
        if record["title"]:
            out.setdefault(record["app"], []).append(record["title"])
    return out


def front_window():
    """(app, title) of the window in front, or None if this desktop won't say.

    X11 answers through xprop. (xprop under Wayland only sees X11 windows, and would
    name the wrong one whenever a Wayland app has focus.)"""
    answer = checked_front_window()
    _front_reading.problem = answer.problem
    return answer.window


def front_window_id():
    if kind() == "windows":
        return win_desktop.front_window_id()
    if kind() == "macos":
        return _asked_of_the_mac(mac_desktop.front_window_id, None)
    if kind() == "x11":
        found = _WINDOW_ID.search(run(["xprop", "-root", "_NET_ACTIVE_WINDOW"]) or "")
        return found.group().lower() if found and int(found.group(), 16) else None
    if kind() == "wayland" and have("kdotool"):
        return run(["kdotool", "getactivewindow"]) or None
    if gnome_names_the_front():
        front = _front_through_gnome()
    else:
        front = _front_through_kwin() if kwin_names_the_front() else None
    return front["id"] if front else None


def activate_window(window_id):
    if kind() == "windows":
        return win_desktop.activate_window(window_id)
    if kind() == "macos":
        return mac_desktop.activate_window(window_id)
    if kind() == "x11" and have("xdotool"):
        return run(["xdotool", "windowactivate", "--sync", window_id], timeout=ACTIVATE_SECONDS) is not None
    if kind() == "x11" and have("wmctrl"):
        return run(["wmctrl", "-i", "-a", window_id], timeout=ACTIVATE_SECONDS) is not None
    if kind() == "wayland" and have("kdotool"):
        return run(["kdotool", "windowactivate", window_id], timeout=ACTIVATE_SECONDS) is not None
    if kind() == "wayland":
        return _activate_through_kwin(window_id)
    return False


def _activate_through_kwin(window_id):
    from process.tools import desktop

    if not desktop.available():
        return False
    forget_front_window()
    try:
        return desktop.activate_window_by_id(window_id)
    except desktop.DesktopError:
        return False


def window_titles():
    """Titles of the open windows by app, {} where the desktop won't say."""
    if kind() == "windows":
        return win_desktop.window_titles()
    if kind() == "macos":
        return _asked_of_the_mac(mac_desktop.window_titles, {})
    if gnome_names_the_front():
        return _titles_by_app(_gnome_windows())
    if kind() == "wayland":
        return _titles_by_app(_kwin_windows() or [])
    if kind() != "x11":
        return {}
    return _x11_client_titles()


def _x11_client_titles():
    listing = run(["xprop", "-root", "_NET_CLIENT_LIST"])
    out = {}
    for window_id in _WINDOW_ID.findall(listing or ""):
        window = _x11_window(window_id)
        if window and window[1]:
            out.setdefault(window[0], []).append(window[1])
    return out


def open_windows_with_ids():
    if kind() == "windows":
        return win_desktop.open_windows_with_ids()
    if kind() == "macos":
        return _asked_of_the_mac(mac_desktop.open_windows_with_ids, [])
    if kind() == "wayland":
        return [(record["id"], record["app"], record["title"]) for record in _kwin_windows() or []]
    if kind() != "x11":
        return []
    listing = run(["xprop", "-root", "_NET_CLIENT_LIST"])
    found = []
    for window_id in _WINDOW_ID.findall(listing or ""):
        window = _x11_window(window_id)
        if window:
            found.append((window_id.lower(), window[0], window[1]))
    return found


def window_listing():
    if kind() == "windows":
        return win_desktop.window_titles(), True
    if kind() == "macos":
        return _asked_of_the_mac(mac_desktop.window_titles, {}), mac_desktop.screen_problem() is None
    if kind() == "x11":
        return _x11_client_titles(), True
    if kind() == "wayland":
        records = _kwin_windows()
        if records is not None:
            return _titles_by_app(records), True
    if kind() == "wayland" and os.environ.get("DISPLAY"):
        return _x11_client_titles(), False
    return {}, False


def _place(xwininfo_text):
    return {_PLACE_NAMES[name]: int(value) for name, value in _PLACE_LINE.findall(xwininfo_text or "")}


def window_place(window_id):
    place = _place(run(["xwininfo", "-id", window_id]))
    if len(place) != len(_PLACE_NAMES):
        return None
    return place["x"], place["y"], place["width"], place["height"]


def located_windows():
    listing = run(["xprop", "-root", "_NET_CLIENT_LIST"])
    found = []
    for window_id in _WINDOW_ID.findall(listing or ""):
        window = _x11_window(window_id)
        place = window_place(window_id) if window and window[1] else None
        if place is not None:
            found.append(LocatedWindow(window[0], window[1], *place, window_id))
    return found


def _kwin_placed_windows():
    from process.tools import desktop

    if not desktop.available():
        return None, []
    try:
        found = desktop.placed_window_records()
    except desktop.DesktopError:
        return None, []
    windows = [LocatedWindow(record["app"], record["title"], record["x"], record["y"], record["width"], record["height"], record["id"])
               for record in found["windows"]]
    return (found["x"], found["y"], found["width"], found["height"]), windows


def placed_windows():
    if kind() == "windows":
        return (0, 0, *win_desktop.screen_size()), [LocatedWindow(*window) for window in win_desktop.placed_windows()]
    if kind() == "macos":
        return _asked_of_the_mac(lambda: ((0, 0, *mac_desktop.screen_points()),
                                          [LocatedWindow(*window) for window in mac_desktop.placed_windows()]), (None, []))
    if kind() == "wayland":
        return _kwin_placed_windows()
    return None, []


def stacked_window_ids():
    return _WINDOW_ID.findall(run(["xprop", "-root", "_NET_CLIENT_LIST_STACKING"]) or "")


def _normal_window_id(window_id):
    return hex(int(window_id, 16))


def windows_top_to_bottom():
    listing = run(["xwininfo", "-root", "-children"])
    return [ScreenWindow(_normal_window_id(found.group(1)), int(found.group(4)), int(found.group(5)),
                         int(found.group(2)), int(found.group(3)))
            for found in _SCREEN_WINDOW_LINE.finditer(listing or "")]


def top_level_window(window_id):
    current = window_id
    for _ in range(MAX_FRAME_DEPTH):
        info = run(["xwininfo", "-children", "-id", current]) or ""
        root, parent = _ROOT_ID_LINE.search(info), _PARENT_ID_LINE.search(info)
        if not root or not parent:
            return None
        if int(parent.group(1), 16) == int(root.group(1), 16):
            return _normal_window_id(current)
        current = parent.group(1)
    return None


def _holds(window, x, y):
    return window.x <= x < window.x + window.width and window.y <= y < window.y + window.height


def _popup_at(x, y):
    return next((window.window_id for window in windows_top_to_bottom() if _holds(window, x, y) and not is_unmapped(window.window_id)), None)


def _told_pointer():
    told = {name: int(value) for name, value in _POINTER_LINE.findall(run(["xdotool", "getmouselocation", "--shell"]) or "")}
    return told if len(told) == 3 else None


def window_under_the_pointer():
    told = _told_pointer()
    if told is None:
        return None
    return hex(told["WINDOW"]) if told["WINDOW"] else _popup_at(told["X"], told["Y"])


def _is_popup_of(window_id, owner_id):
    for _ in range(MAX_FRAME_DEPTH):
        owner = _WINDOW_ID.search(run(["xprop", "-id", window_id, "WM_TRANSIENT_FOR"]) or "")
        if owner is None or int(owner.group(), 16) == 0:
            return False
        window_id = _normal_window_id(owner.group())
        if window_id == owner_id:
            return True
    return False


def is_pointer_in(window_id):
    under, wanted = window_under_the_pointer(), _normal_window_id(window_id)
    return under is not None and (under in (wanted, top_level_window(wanted)) or _is_popup_of(under, wanted))


def _is_wider_or_higher(place, other):
    return place[2] > other[2] or place[3] > other[3]


def frame_around(window_id):
    if kind() != "x11":
        return None
    frame = top_level_window(window_id)
    inner, outer = window_place(window_id), window_place(frame) if frame else None
    if None in (inner, outer) or not _is_wider_or_higher(outer, inner):
        return None
    return Frame(frame, inner, outer)


def is_pointer_on_the_frame(window_id):
    around = frame_around(window_id)
    told = _told_pointer() if around else None
    if told is None:
        return None
    is_inside = _holds(ScreenWindow(window_id, *around.inner), told["X"], told["Y"])
    return not is_inside and window_under_the_pointer() in (_normal_window_id(window_id), around.window_id)


def pointer_place():
    from process.tools import desktop

    try:
        if kind() == "windows":
            return win_desktop.cursor_position()
        if kind() == "macos":
            return mac_desktop.cursor_position()
        if kind() == "x11":
            told = _told_pointer()
            return (told["X"], told["Y"]) if told else None
        return desktop.pointer_place() if kind() == "wayland" else None
    except RuntimeError:
        return None


def x11_window_at(x, y):
    top = _popup_at(x, y)
    return next((window_id for window_id, _app, _title in open_windows_with_ids() if top_level_window(window_id) == top), None) if top else None


def topmost_of(windows, x, y):
    return next((window.window_id for window in windows if _holds(window, x, y)), None)


def topmost_window_at(x, y):
    return topmost_of(placed_windows()[1], x, y)


def is_unmapped(window_id):
    return bool(_HIDDEN_MAP_STATE.search(run(["xwininfo", "-id", window_id]) or ""))
