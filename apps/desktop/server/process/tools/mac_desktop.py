import os
import shutil
import subprocess
import time
from collections import namedtuple

SCREEN_RECORDING_PANE = ("System Settings > Privacy & Security > Screen & System Audio Recording "
                         "(called Screen Recording on older macOS)")
ACCESSIBILITY_PANE = "System Settings > Privacy & Security > Accessibility"
AUTOMATION_PANE = "System Settings > Privacy & Security > Automation"
NO_BRIDGE = "the macOS bridge (pyobjc) isn't installed: pip install -r requirements-macos.txt"
NO_SCREENCAPTURE = "the screencapture tool is missing"
SCREEN_RECORDING_OFF = (f"Screen Recording is off for Arty, so macOS would only show the desktop picture. "
                        f"Turn Arty on in {SCREEN_RECORDING_PANE}, then quit and reopen Arty")
ACCESSIBILITY_OFF = (f"Accessibility is off for Arty, so macOS drops its clicks and keys. "
                     f"Turn Arty on in {ACCESSIBILITY_PANE}")
AUTOMATION_OFF = (f"Arty isn't allowed to ask System Events which app is in front. "
                  f"Turn on System Events under Arty in {AUTOMATION_PANE}")
NOT_AUTHORISED_FOR_APPLE_EVENTS = "-1743"

SCREENCAPTURE = "/usr/sbin/screencapture"
OSASCRIPT = "/usr/bin/osascript"
CAPTURE_SECONDS = 15
ASK_SECONDS = 5
MAX_DETAIL_CHARS = 200

HID_EVENT_TAP = 0
MOUSE_MOVED = 5
LEFT_MOUSE_DOWN = 1
LEFT_MOUSE_UP = 2
RIGHT_MOUSE_DOWN = 3
RIGHT_MOUSE_UP = 4
LEFT_MOUSE_DRAGGED = 6
LEFT_BUTTON = 0
RIGHT_BUTTON = 1
CLICK_STATE_FIELD = 1
SCROLL_UNIT_LINE = 1
SCROLL_AXES = 2
LINES_PER_SCROLL_STEP = 3
TEXT_CHUNK_UNITS = 20
TYPING_PAUSE_SECONDS = 0.004
NO_KEY_CODE = 0

ON_SCREEN_ONLY = 1
EXCLUDE_DESKTOP_ELEMENTS = 16
NULL_WINDOW_ID = 0
NORMAL_WINDOW_LAYER = 0
WINDOW_NUMBER = "kCGWindowNumber"
WINDOW_OWNER_PID = "kCGWindowOwnerPID"
WINDOW_OWNER_NAME = "kCGWindowOwnerName"
WINDOW_NAME = "kCGWindowName"
WINDOW_LAYER = "kCGWindowLayer"
WINDOW_BOUNDS = "kCGWindowBounds"
WINDOW_ALPHA = "kCGWindowAlpha"
SEE_THROUGH_OWNERS = frozenset({"Dock", "Window Server"})
SCREEN_LOCKED_KEY = "CGSSessionScreenIsLocked"
SYSTEM_PROMPT_OWNERS = frozenset({"SecurityAgent", "coreautha", "CoreServicesUIAgent"})

FRONT_PROCESS = "frontmost is true"
FRONT_APP_SCRIPT = (
    'tell application "System Events"',
    f"set frontProcess to first application process whose {FRONT_PROCESS}",
    'set bundleId to ""',
    "try",
    "set bundleId to bundle identifier of frontProcess",
    "end try",
    'if bundleId is missing value then set bundleId to ""',
    "return (unix id of frontProcess as text) & tab & (name of frontProcess) & tab & bundleId",
    "end tell",
)

RETURN_KEY = 36
TAB_KEY = 48
KEY_CODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    "return": RETURN_KEY, "enter": RETURN_KEY, "tab": TAB_KEY, "space": 49, "delete": 51, "backspace": 51,
    "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}
SHIFT = (56, 0x20000)
CONTROL = (59, 0x40000)
OPTION = (58, 0x80000)
COMMAND = (55, 0x100000)
MODIFIERS = {"shift": SHIFT, "ctrl": CONTROL, "control": CONTROL, "alt": OPTION, "option": OPTION, "opt": OPTION,
             "super": COMMAND, "win": COMMAND, "meta": COMMAND, "cmd": COMMAND, "command": COMMAND}
TYPED_AS_KEYS = {"\n": RETURN_KEY, "\r": RETURN_KEY, "\t": TAB_KEY}
_SCROLL = {"up": (1, 0), "down": (-1, 0), "left": (0, 1), "right": (0, -1)}

MacWindow = namedtuple("MacWindow", "window_id pid app title layer")


class FrontWindow(tuple):
    def __new__(cls, app, title, bundle_id=""):
        front = super().__new__(cls, (app, title))
        front.bundle_id = bundle_id
        return front


class MacUnavailable(RuntimeError):
    pass


def _quartz():
    try:
        import Quartz
    except ImportError as missing:
        raise MacUnavailable(NO_BRIDGE) from missing
    return Quartz


def _application_services():
    try:
        import ApplicationServices
    except ImportError as missing:
        raise MacUnavailable(NO_BRIDGE) from missing
    return ApplicationServices


def screen_problem():
    if shutil.which(SCREENCAPTURE) is None:
        return NO_SCREENCAPTURE
    try:
        allowed = _quartz().CGPreflightScreenCaptureAccess()
    except MacUnavailable as unavailable:
        return str(unavailable)
    return None if allowed else SCREEN_RECORDING_OFF


def input_problem():
    try:
        _quartz()
        trusted = _application_services().AXIsProcessTrusted()
    except MacUnavailable as unavailable:
        return str(unavailable)
    return None if trusted else ACCESSIBILITY_OFF


def _ask(command, timeout):
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as slow:
        raise RuntimeError(f"{command[0]} didn't answer in {timeout} seconds") from slow
    except OSError as failure:
        raise RuntimeError(f"{command[0]} couldn't start: {failure}") from failure


def _detail(finished):
    return (finished.stderr or finished.stdout or "").strip()[:MAX_DETAIL_CHARS] or f"exit code {finished.returncode}"


def capture_command(path):
    return [SCREENCAPTURE, "-x", "-m", "-t", "png", str(path)]


def capture(path):
    problem = screen_problem()
    if problem:
        raise MacUnavailable(problem)
    finished = _ask(capture_command(path), CAPTURE_SECONDS)
    if finished.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) == 0:
        raise RuntimeError(f"screencapture couldn't capture the screen ({_detail(finished)})")


def screen_points():
    quartz = _quartz()
    bounds = quartz.CGDisplayBounds(quartz.CGMainDisplayID())
    return bounds.size.width, bounds.size.height


def to_points(x, y, screen_size, points):
    if not screen_size or not all(screen_size):
        return float(x), float(y)
    return x * points[0] / screen_size[0], y * points[1] / screen_size[1]


def _controller():
    problem = input_problem()
    if problem:
        raise MacUnavailable(problem)
    return _quartz()


def cursor_position():
    quartz = _quartz()
    place = quartz.CGEventGetLocation(quartz.CGEventCreate(None))
    return place.x, place.y


def _post(quartz, event):
    quartz.CGEventPost(HID_EVENT_TAP, event)


def click(x, y, screen_size=None, right=False, double=False):
    quartz = _controller()
    point = to_points(x, y, screen_size, screen_points())
    down, up, button = (RIGHT_MOUSE_DOWN, RIGHT_MOUSE_UP, RIGHT_BUTTON) if right else \
        (LEFT_MOUSE_DOWN, LEFT_MOUSE_UP, LEFT_BUTTON)
    _post(quartz, quartz.CGEventCreateMouseEvent(None, MOUSE_MOVED, point, button))
    for click_count in range(1, 3 if double else 2):
        for kind in (down, up):
            event = quartz.CGEventCreateMouseEvent(None, kind, point, button)
            quartz.CGEventSetIntegerValueField(event, CLICK_STATE_FIELD, click_count)
            _post(quartz, event)


def _left_mouse(kind, x, y, screen_size):
    quartz = _controller()
    event = quartz.CGEventCreateMouseEvent(None, kind, to_points(x, y, screen_size, screen_points()), LEFT_BUTTON)
    quartz.CGEventSetIntegerValueField(event, CLICK_STATE_FIELD, 1)
    _post(quartz, event)


def move_to(x, y, screen_size=None):
    _left_mouse(MOUSE_MOVED, x, y, screen_size)


def drag_to(x, y, screen_size=None):
    _left_mouse(LEFT_MOUSE_DRAGGED, x, y, screen_size)


def left_button(is_down, x, y, screen_size=None):
    _left_mouse(LEFT_MOUSE_DOWN if is_down else LEFT_MOUSE_UP, x, y, screen_size)


def utf16_units(text):
    return len(text.encode("utf-16-le")) // 2


def text_events(text):
    events, chunk = [], ""
    for character in text.replace("\r\n", "\n"):
        code = TYPED_AS_KEYS.get(character)
        if code is not None:
            if chunk:
                events.append(("text", chunk))
                chunk = ""
            events.append(("key", code))
            continue
        if utf16_units(chunk + character) > TEXT_CHUNK_UNITS:
            events.append(("text", chunk))
            chunk = ""
        chunk += character
    if chunk:
        events.append(("text", chunk))
    return events


def _type_chunk(quartz, chunk):
    for is_down in (True, False):
        event = quartz.CGEventCreateKeyboardEvent(None, NO_KEY_CODE, is_down)
        quartz.CGEventKeyboardSetUnicodeString(event, utf16_units(chunk), chunk)
        _post(quartz, event)


def _press_code(quartz, code, flags=0):
    for is_down in (True, False):
        event = quartz.CGEventCreateKeyboardEvent(None, code, is_down)
        quartz.CGEventSetFlags(event, flags)
        _post(quartz, event)


def type_text(text):
    quartz = _controller()
    for kind, value in text_events(text):
        if kind == "key":
            _press_code(quartz, value)
        else:
            _type_chunk(quartz, value)
        time.sleep(TYPING_PAUSE_SECONDS)
    return []


def virtual_key(key):
    return KEY_CODES.get(key)


def key_events(modifiers, key):
    code = virtual_key(key)
    if code is None:
        raise ValueError(f"macOS has no key called {key!r}")
    held, flags, events = [], 0, []
    for name in modifiers:
        modifier_code, mask = MODIFIERS[name]
        flags |= mask
        held.append((modifier_code, mask))
        events.append((modifier_code, True, flags))
    events += [(code, True, flags), (code, False, flags)]
    for modifier_code, mask in reversed(held):
        flags &= ~mask
        events.append((modifier_code, False, flags))
    return events


def press_keys(modifiers, key):
    events = key_events(modifiers, key)
    quartz = _controller()
    for code, is_down, flags in events:
        event = quartz.CGEventCreateKeyboardEvent(None, code, is_down)
        quartz.CGEventSetFlags(event, flags)
        _post(quartz, event)


def wheel(direction, amount):
    vertical, horizontal = _SCROLL[direction]
    lines = amount * LINES_PER_SCROLL_STEP
    return vertical * lines, horizontal * lines


def scroll(direction, amount):
    vertical, horizontal = wheel(direction, amount)
    quartz = _controller()
    _post(quartz, quartz.CGEventCreateScrollWheelEvent(None, SCROLL_UNIT_LINE, SCROLL_AXES, vertical, horizontal))


def _text(value):
    return "" if value is None else str(value)


def _listed_window(info):
    return MacWindow(_text(info.get(WINDOW_NUMBER)), int(info.get(WINDOW_OWNER_PID) or 0),
                     _text(info.get(WINDOW_OWNER_NAME)), _text(info.get(WINDOW_NAME)),
                     int(info.get(WINDOW_LAYER) or NORMAL_WINDOW_LAYER))


def windows_front_to_back():
    listed = _quartz().CGWindowListCopyWindowInfo(ON_SCREEN_ONLY | EXCLUDE_DESKTOP_ELEMENTS, NULL_WINDOW_ID)
    return [_listed_window(info) for info in listed or []]


def _place(info):
    bounds = info.get(WINDOW_BOUNDS) or {}
    return tuple(float(bounds.get(name) or 0) for name in ("X", "Y", "Width", "Height"))


def placed_windows():
    listed = _quartz().CGWindowListCopyWindowInfo(ON_SCREEN_ONLY | EXCLUDE_DESKTOP_ELEMENTS, NULL_WINDOW_ID)
    return [(_text(info.get(WINDOW_OWNER_NAME)), _text(info.get(WINDOW_NAME)), *_place(info), _text(info.get(WINDOW_NUMBER)))
            for info in listed or []
            if _text(info.get(WINDOW_OWNER_NAME)) not in SEE_THROUGH_OWNERS and info.get(WINDOW_ALPHA, 1) > 0]


def _normal_windows():
    return [window for window in windows_front_to_back() if window.layer == NORMAL_WINDOW_LAYER]


def front_app_command():
    command = [OSASCRIPT]
    for line in FRONT_APP_SCRIPT:
        command += ["-e", line]
    return command


def app_command(pid):
    return [part.replace(FRONT_PROCESS, f"unix id is {int(pid)}") for part in front_app_command()]


def named_window(window_id):
    window = next((listed for listed in _normal_windows() if listed.window_id == str(window_id)), None)
    if window is None:
        return None
    _pid, app, bundle_id = _named_app(app_command(window.pid))
    return FrontWindow(app, window.title, bundle_id)


def front_app():
    return _named_app(front_app_command())


def _named_app(command):
    finished = _ask(command, ASK_SECONDS)
    if finished.returncode != 0:
        if NOT_AUTHORISED_FOR_APPLE_EVENTS in (finished.stderr or ""):
            raise MacUnavailable(AUTOMATION_OFF)
        raise RuntimeError(f"System Events didn't say which app is in front ({_detail(finished)})")
    pid_text, _tab, rest = finished.stdout.strip("\r\n").partition("\t")
    name, _tab, bundle_id = rest.partition("\t")
    if not pid_text.isdigit() or not name:
        raise RuntimeError("System Events named no app in front")
    return int(pid_text), name, bundle_id.strip()


def _front():
    windows = windows_front_to_back()
    prompt = next((window for window in windows if window.app in SYSTEM_PROMPT_OWNERS), None)
    if prompt is not None:
        return prompt.window_id, FrontWindow(prompt.app, prompt.title)
    pid, app, bundle_id = front_app()
    window = next((window for window in windows if window.pid == pid and window.layer == NORMAL_WINDOW_LAYER), None)
    return (window.window_id if window else None), FrontWindow(app, window.title if window else "", bundle_id)


def front_window():
    return _front()[1]


def front_window_id():
    return _front()[0]


def activate_command(pid):
    return [OSASCRIPT, "-e", 'tell application "System Events"',
            "-e", f"set frontmost of (first application process whose unix id is {int(pid)}) to true",
            "-e", "end tell"]


def activate_window(window_id):
    try:
        window = next((listed for listed in _normal_windows() if listed.window_id == str(window_id)), None)
        if window is None:
            return False
        return _ask(activate_command(window.pid), ASK_SECONDS).returncode == 0
    except RuntimeError:
        return False


def open_windows_with_ids():
    return [(window.window_id, window.app, window.title) for window in _normal_windows()]


def window_titles():
    grouped = {}
    for window in _normal_windows():
        if window.title:
            grouped.setdefault(window.app, []).append(window.title)
    return grouped


def screen_locked():
    current = _quartz().CGSessionCopyCurrentDictionary()
    return bool(current and current.get(SCREEN_LOCKED_KEY, False))
