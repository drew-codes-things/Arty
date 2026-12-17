import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import mac_desktop

HOSTILE_TEXT = "$(rm -rf ~); `reboot` && echo 'hi' \"there\" | sh"
SCREEN_POINTS = (1440, 900)


class FakeQuartz(types.ModuleType):
    def __init__(self, screen_allowed=True, windows=(), session=None):
        super().__init__("Quartz")
        self.screen_allowed = screen_allowed
        self.windows = list(windows)
        self.session = session
        self.posted = []
        self.list_options = None

    def CGPreflightScreenCaptureAccess(self):
        return self.screen_allowed

    def CGMainDisplayID(self):
        return 1

    def CGDisplayBounds(self, display):
        return SimpleNamespace(size=SimpleNamespace(width=SCREEN_POINTS[0], height=SCREEN_POINTS[1]))

    def CGEventCreateMouseEvent(self, source, kind, point, button):
        return {"mouse": kind, "point": point, "button": button}

    def CGEventSetIntegerValueField(self, event, field, value):
        event["clicks"] = (field, value)

    def CGEventCreateKeyboardEvent(self, source, code, is_down):
        return {"key": code, "down": is_down}

    def CGEventKeyboardSetUnicodeString(self, event, length, text):
        event["text"] = text
        event["length"] = length

    def CGEventSetFlags(self, event, flags):
        event["flags"] = flags

    def CGEventCreateScrollWheelEvent(self, source, unit, axes, vertical, horizontal):
        return {"scroll": (unit, axes, vertical, horizontal)}

    def CGEventPost(self, tap, event):
        self.posted.append((tap, event))

    def CGWindowListCopyWindowInfo(self, options, window_id):
        self.list_options = (options, window_id)
        return self.windows

    def CGSessionCopyCurrentDictionary(self):
        return self.session


def fake_services(trusted=True):
    services = types.ModuleType("ApplicationServices")
    services.AXIsProcessTrusted = lambda: trusted
    return services


def window(number, pid, owner, title="", layer=0):
    return {"kCGWindowNumber": number, "kCGWindowOwnerPID": pid, "kCGWindowOwnerName": owner, "kCGWindowName": title,
            "kCGWindowLayer": layer}


@pytest.fixture
def bridge(monkeypatch):
    quartz = FakeQuartz()
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake_services())
    monkeypatch.setattr(mac_desktop.shutil, "which", lambda name: f"/usr/bin/{name}")
    return quartz


@pytest.fixture
def commands(monkeypatch):
    ran = []
    answers = {}

    def run(command, **options):
        ran.append(command)
        stdout, stderr, code = answers.get(command[0], ("", "", 0))
        return subprocess.CompletedProcess(command, code, stdout, stderr)

    monkeypatch.setattr(mac_desktop.subprocess, "run", run)
    return SimpleNamespace(ran=ran, answers=answers)


def test_without_the_bridge_every_mac_feature_says_how_to_install_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "Quartz", None)
    monkeypatch.setitem(sys.modules, "ApplicationServices", None)
    monkeypatch.setattr(mac_desktop.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert mac_desktop.screen_problem() == mac_desktop.NO_BRIDGE
    assert mac_desktop.input_problem() == mac_desktop.NO_BRIDGE
    with pytest.raises(mac_desktop.MacUnavailable, match="requirements-macos.txt"):
        mac_desktop.click(1, 2)


def test_screen_recording_off_names_the_settings_pane(bridge):
    bridge.screen_allowed = False
    problem = mac_desktop.screen_problem()
    assert "Screen Recording is off" in problem and "Privacy & Security" in problem


def test_a_missing_screencapture_tool_is_named(bridge, monkeypatch):
    monkeypatch.setattr(mac_desktop.shutil, "which", lambda name: None)
    assert mac_desktop.screen_problem() == mac_desktop.NO_SCREENCAPTURE


def test_accessibility_off_names_the_settings_pane_and_nothing_is_posted(bridge, monkeypatch):
    monkeypatch.setitem(sys.modules, "ApplicationServices", fake_services(trusted=False))
    assert "Privacy & Security > Accessibility" in mac_desktop.input_problem()
    with pytest.raises(mac_desktop.MacUnavailable, match="Accessibility is off"):
        mac_desktop.type_text("hello")
    with pytest.raises(mac_desktop.MacUnavailable, match="Accessibility is off"):
        mac_desktop.press_keys(["cmd"], "s")
    with pytest.raises(mac_desktop.MacUnavailable, match="Accessibility is off"):
        mac_desktop.scroll("down", 1)
    assert bridge.posted == []


def test_a_screenshot_is_taken_with_screencapture_as_an_argument_list(bridge, tmp_path, monkeypatch):
    out = tmp_path / "screen $(reboot).png"
    ran = []

    def run(command, **options):
        ran.append(command)
        out.write_bytes(b"png")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(mac_desktop.subprocess, "run", run)
    mac_desktop.capture(out)
    assert ran == [[mac_desktop.SCREENCAPTURE, "-x", "-m", "-t", "png", str(out)]]


def test_a_screenshot_without_screen_recording_is_refused_before_capturing(bridge, commands, tmp_path):
    bridge.screen_allowed = False
    with pytest.raises(mac_desktop.MacUnavailable, match="Screen Recording is off"):
        mac_desktop.capture(tmp_path / "screen.png")
    assert commands.ran == []


def test_an_empty_screenshot_is_an_error(bridge, commands, tmp_path):
    with pytest.raises(RuntimeError, match="couldn't capture"):
        mac_desktop.capture(tmp_path / "screen.png")


def test_a_click_is_moved_from_picture_pixels_to_screen_points(bridge):
    mac_desktop.click(1440, 900, screen_size=(2880, 1800))
    kinds = [event["mouse"] for _tap, event in bridge.posted]
    assert kinds == [mac_desktop.MOUSE_MOVED, mac_desktop.LEFT_MOUSE_DOWN, mac_desktop.LEFT_MOUSE_UP]
    assert {event["point"] for _tap, event in bridge.posted} == {(720.0, 450.0)}
    assert {tap for tap, _event in bridge.posted} == {mac_desktop.HID_EVENT_TAP}


def test_a_right_double_click_counts_its_clicks(bridge):
    mac_desktop.click(10, 20, right=True, double=True)
    presses = [event for _tap, event in bridge.posted if event["mouse"] != mac_desktop.MOUSE_MOVED]
    assert [event["mouse"] for event in presses] == [mac_desktop.RIGHT_MOUSE_DOWN, mac_desktop.RIGHT_MOUSE_UP] * 2
    assert [event["clicks"][1] for event in presses] == [1, 1, 2, 2]
    assert {event["button"] for event in presses} == {mac_desktop.RIGHT_BUTTON}


def test_without_a_known_screen_size_points_are_taken_as_given():
    assert mac_desktop.to_points(5, 6, None, SCREEN_POINTS) == (5.0, 6.0)


def test_hostile_text_is_typed_as_characters_never_through_a_shell(bridge, commands):
    assert mac_desktop.type_text(HOSTILE_TEXT) == []
    typed = "".join(event["text"] for _tap, event in bridge.posted if event["down"] and "text" in event)
    assert typed == HOSTILE_TEXT
    assert commands.ran == []


def test_text_is_sent_in_chunks_macos_accepts_without_splitting_characters():
    text = "a" * 19 + "\U0001F600" + "b"
    events = mac_desktop.text_events(text)
    assert events == [("text", "a" * 19), ("text", "\U0001F600b")]
    assert all(mac_desktop.utf16_units(chunk) <= mac_desktop.TEXT_CHUNK_UNITS for _kind, chunk in events)


def test_new_lines_and_tabs_are_real_keys():
    assert mac_desktop.text_events("a\r\nb\tc") == [("text", "a"), ("key", mac_desktop.RETURN_KEY), ("text", "b"),
                                                   ("key", mac_desktop.TAB_KEY), ("text", "c")]


def test_typing_a_chunk_gives_macos_its_length_in_utf16_units(bridge):
    mac_desktop.type_text("\U0001F600")
    lengths = {event["length"] for _tap, event in bridge.posted}
    assert lengths == {2}


@pytest.mark.parametrize("key, code", [
    ("a", 0), ("s", 1), ("z", 6), ("q", 12), ("1", 18), ("0", 29), ("return", 36), ("enter", 36), ("tab", 48),
    ("space", 49), ("delete", 51), ("backspace", 51), ("escape", 53), ("esc", 53), ("forwarddelete", 117),
    ("home", 115), ("end", 119), ("pageup", 116), ("pagedown", 121), ("left", 123), ("right", 124), ("down", 125),
    ("up", 126), ("f1", 122), ("f12", 111), ("=", 24), ("-", 27), ("[", 33), ("]", 30), ("/", 44), (".", 47),
    (",", 43), ("`", 50), (";", 41), ("'", 39), ("\\", 42),
])
def test_keys_have_mac_key_codes(key, code):
    assert mac_desktop.virtual_key(key) == code


@pytest.mark.parametrize("key", ["", "nope", "f13", "cmd", "ab"])
def test_unknown_keys_have_no_mac_code(key):
    assert mac_desktop.virtual_key(key) is None


def test_super_and_cmd_are_command_and_ctrl_stays_control():
    assert mac_desktop.MODIFIERS["super"] == mac_desktop.MODIFIERS["cmd"] == mac_desktop.MODIFIERS["command"] \
        == mac_desktop.COMMAND
    assert mac_desktop.MODIFIERS["ctrl"] == mac_desktop.CONTROL
    assert mac_desktop.MODIFIERS["alt"] == mac_desktop.MODIFIERS["option"] == mac_desktop.OPTION


def test_a_shortcut_holds_its_modifiers_around_the_key():
    command_code, command_flag = mac_desktop.COMMAND
    shift_code, shift_flag = mac_desktop.SHIFT
    assert mac_desktop.key_events(["cmd", "shift"], "t") == [
        (command_code, True, command_flag), (shift_code, True, command_flag | shift_flag),
        (17, True, command_flag | shift_flag), (17, False, command_flag | shift_flag),
        (shift_code, False, command_flag), (command_code, False, 0)]


def test_pressing_keys_posts_each_event_with_its_flags(bridge):
    mac_desktop.press_keys(["cmd"], "s")
    assert [(event["key"], event["down"], event["flags"]) for _tap, event in bridge.posted] == \
        mac_desktop.key_events(["cmd"], "s")


def test_an_unknown_key_is_refused_before_anything_is_posted(bridge):
    with pytest.raises(ValueError, match="no key"):
        mac_desktop.press_keys([], "nope")
    assert bridge.posted == []


@pytest.mark.parametrize("direction, amount, expected", [
    ("up", 2, (6, 0)), ("down", 1, (-3, 0)), ("left", 1, (0, 3)), ("right", 2, (0, -6))])
def test_scrolling_sends_lines_on_the_right_axis(bridge, direction, amount, expected):
    mac_desktop.scroll(direction, amount)
    [(_tap, event)] = bridge.posted
    assert event["scroll"] == (mac_desktop.SCROLL_UNIT_LINE, 2, *expected)


def test_open_windows_are_listed_from_quartz_with_their_numbers(bridge):
    bridge.windows = [window(7, 10, "Safari", "Mail"), window(8, 11, "Dock", "", layer=20),
                      window(9, 12, "TextEdit", "notes.txt"), window(10, 12, "TextEdit", "")]
    assert mac_desktop.open_windows_with_ids() == [("7", "Safari", "Mail"), ("9", "TextEdit", "notes.txt"),
                                                    ("10", "TextEdit", "")]
    assert mac_desktop.window_titles() == {"Safari": ["Mail"], "TextEdit": ["notes.txt"]}
    assert bridge.list_options == (mac_desktop.ON_SCREEN_ONLY | mac_desktop.EXCLUDE_DESKTOP_ELEMENTS,
                                   mac_desktop.NULL_WINDOW_ID)


def test_the_front_app_comes_from_system_events_and_its_title_from_quartz(bridge, commands):
    bridge.windows = [window(5, 40, "Finder", "Desktop"), window(6, 41, "TextEdit", "notes.txt")]
    commands.answers[mac_desktop.OSASCRIPT] = ("41\tTextEdit\tcom.apple.TextEdit\n", "", 0)
    front = mac_desktop.front_window()
    assert front == ("TextEdit", "notes.txt") and front.bundle_id == "com.apple.TextEdit"
    assert mac_desktop.front_window_id() == "6"
    script = commands.ran[0]
    assert script[0] == mac_desktop.OSASCRIPT and script[1::2] == ["-e"] * len(mac_desktop.FRONT_APP_SCRIPT)


def test_a_front_app_with_no_window_has_no_title_or_id(bridge, commands):
    commands.answers[mac_desktop.OSASCRIPT] = ("41\tFinder\t\n", "", 0)
    front = mac_desktop.front_window()
    assert front == ("Finder", "") and front.bundle_id == ""
    assert mac_desktop.front_window_id() is None


def test_a_system_password_prompt_on_screen_counts_as_in_front(bridge, commands):
    bridge.windows = [window(5, 40, "Safari", "Mail"), window(3, 99, "SecurityAgent", "", layer=8)]
    commands.answers[mac_desktop.OSASCRIPT] = ("40\tSafari\n", "", 0)
    assert mac_desktop.front_window() == ("SecurityAgent", "")
    assert commands.ran == []


def test_automation_denied_names_the_settings_pane(bridge, commands):
    commands.answers[mac_desktop.OSASCRIPT] = ("", "execution error: Not authorized to send Apple events to System Events. (-1743)", 1)
    with pytest.raises(mac_desktop.MacUnavailable, match="Privacy & Security > Automation"):
        mac_desktop.front_window()


def test_a_system_events_failure_is_an_error_not_a_guess(bridge, commands):
    commands.answers[mac_desktop.OSASCRIPT] = ("", "boom", 1)
    with pytest.raises(RuntimeError, match="didn't say which app"):
        mac_desktop.front_window()
    commands.answers[mac_desktop.OSASCRIPT] = ("nonsense", "", 0)
    with pytest.raises(RuntimeError, match="named no app"):
        mac_desktop.front_window()


def test_activating_a_window_raises_its_app_by_process_number(bridge, commands):
    bridge.windows = [window(9, 1234, "TextEdit", "notes.txt")]
    assert mac_desktop.activate_window("9") is True
    assert commands.ran == [[mac_desktop.OSASCRIPT, "-e", 'tell application "System Events"',
                             "-e", "set frontmost of (first application process whose unix id is 1234) to true",
                             "-e", "end tell"]]


def test_activating_a_window_that_is_gone_or_refused_says_no(bridge, commands):
    assert mac_desktop.activate_window("9; do shell script \"reboot\"") is False
    bridge.windows = [window(9, 1234, "TextEdit", "notes.txt")]
    commands.answers[mac_desktop.OSASCRIPT] = ("", "no", 1)
    assert mac_desktop.activate_window("9") is False


def test_the_process_number_is_always_a_number_in_the_script():
    with pytest.raises(ValueError):
        mac_desktop.activate_command("1 to true\ndo shell script \"reboot\"")


def test_a_locked_screen_is_read_from_the_session(bridge):
    bridge.session = {mac_desktop.SCREEN_LOCKED_KEY: True}
    assert mac_desktop.screen_locked() is True
    bridge.session = {}
    assert mac_desktop.screen_locked() is False
    bridge.session = None
    assert mac_desktop.screen_locked() is False
