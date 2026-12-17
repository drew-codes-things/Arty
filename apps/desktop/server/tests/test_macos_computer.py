import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, mac_apps, mac_desktop, registry, session, shell

FRONT = mac_desktop.FrontWindow("TextEdit", "notes.txt", "com.apple.TextEdit")


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "darwin")
    monkeypatch.setattr(computer, "_has_pillow", lambda: True)
    monkeypatch.setattr(mac_desktop, "screen_problem", lambda: None)
    monkeypatch.setattr(mac_desktop, "input_problem", lambda: None)
    monkeypatch.setattr(mac_desktop, "screen_locked", lambda: False)
    monkeypatch.setattr(mac_desktop, "front_window", lambda: FRONT)


def test_a_mac_is_a_desktop_of_its_own_kind(mac):
    assert session.kind() == "macos"
    assert computer._input_tool() == "macos"
    status = computer.status()
    assert status["session"] == "macos" and status["screen"] and status["control"] and status["missing"] == []


def test_missing_mac_permissions_are_explained_with_the_settings_pane(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "screen_problem", lambda: mac_desktop.SCREEN_RECORDING_OFF)
    monkeypatch.setattr(mac_desktop, "input_problem", lambda: mac_desktop.ACCESSIBILITY_OFF)
    assert not computer.can_see() and not computer.can_control()
    missing = " ".join(computer.status()["missing"])
    assert "Screen Recording is off" in missing and "Privacy & Security > Accessibility" in missing
    assert "Screen Recording is off" in computer.computer_look()
    assert "Accessibility is off" in computer.computer_click(x=1, y=2)
    assert "Accessibility is off" in computer.computer_type("hi")
    assert "Accessibility is off" in computer.computer_key("cmd+s")
    assert "Accessibility is off" in computer.computer_scroll("down")


def test_a_missing_bridge_is_explained_on_a_mac(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "input_problem", lambda: mac_desktop.NO_BRIDGE)
    assert "requirements-macos.txt" in computer.computer_key("cmd+s")


def test_a_screenshot_is_taken_with_the_mac_backend(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "capture", lambda path: Image.new("RGB", (300, 200), "red").save(path))
    image, width, height = computer.screenshot()
    assert image and (width, height) == (300, 200)


def test_a_click_goes_to_the_mac_backend_with_the_picture_size(mac, monkeypatch):
    clicks = []
    monkeypatch.setitem(computer._last_screen, "size", (2880, 1800))
    monkeypatch.setattr(mac_desktop, "click", lambda x, y, screen_size=None, right=False, double=False:
                        clicks.append((x, y, screen_size, right, double)))
    answer = computer.computer_click(x=10, y=20, button="right", double=True)
    assert clicks == [(10.0, 20.0, (2880, 1800), True, True)]
    assert answer.startswith("Clicked (10, 20)")


def test_typing_goes_to_the_mac_backend(mac, monkeypatch):
    typed = []
    monkeypatch.setattr(mac_desktop, "type_text", lambda text: typed.append(text) or [])
    answer = computer.computer_type("hello $(reboot)")
    assert typed == ["hello $(reboot)"]
    assert "Typed 15 characters into TextEdit: notes.txt" in answer


def test_cmd_shortcuts_go_to_the_mac_backend(mac, monkeypatch):
    pressed = []
    monkeypatch.setattr(mac_desktop, "press_keys", lambda modifiers, key: pressed.append((modifiers, key)))
    assert computer.computer_key("cmd+shift+t") == "Pressed cmd+shift+t."
    assert computer.computer_key("ctrl+a") == "Pressed ctrl+a."
    assert pressed == [(["cmd", "shift"], "t"), (["ctrl"], "a")]


def test_a_key_the_mac_does_not_know_is_explained_with_mac_modifiers(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    answer = computer.computer_key("cmd+nope")
    assert "Don't know" in answer and "cmd" in answer and "command" in answer


def test_cmd_is_not_a_modifier_off_the_mac(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "linux")
    assert computer._parsed_keys("cmd+s") is None


def test_scrolling_goes_to_the_mac_backend(mac, monkeypatch):
    scrolled = []
    monkeypatch.setattr(mac_desktop, "scroll", lambda direction, amount: scrolled.append((direction, amount)))
    assert computer.computer_scroll("left", 4) == "Scrolled left."
    assert scrolled == [("left", 4)]


@pytest.mark.parametrize("front", [("Keychain Access", "login"), ("SecurityAgent", ""), ("System Settings", "Privacy & Security"),
                                   ("Terminal", "me \u2014 sudo \u2014 80\u00d724")])
def test_mac_password_windows_in_front_stop_the_mouse_and_keyboard(mac, monkeypatch, front):
    monkeypatch.setattr(mac_desktop, "front_window", lambda: front)
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    assert "passwords live" in computer.computer_key("return")


def test_system_settings_on_an_unreadable_page_is_not_driven(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "front_window",
                        lambda: mac_desktop.FrontWindow("System Settings", "", "com.apple.systempreferences"))
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    answer = computer.computer_key("return")
    assert "System Settings" in answer and "Nothing was done" in answer


def test_a_localised_keychain_app_in_front_stops_the_keyboard(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "front_window",
                        lambda: mac_desktop.FrontWindow("Schl\u00fcsselbundverwaltung", "", "com.apple.keychainaccess"))
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    assert "passwords live" in computer.computer_key("return")


def test_a_harmless_settings_page_can_be_driven(mac, monkeypatch):
    pressed = []
    monkeypatch.setattr(mac_desktop, "front_window",
                        lambda: mac_desktop.FrontWindow("System Settings", "Wallpaper", "com.apple.systempreferences"))
    monkeypatch.setattr(mac_desktop, "press_keys", lambda modifiers, key: pressed.append(key))
    assert computer.computer_key("down") == "Pressed down."
    assert pressed == ["down"]


def test_an_unknown_front_app_on_a_mac_stops_input_and_says_why(mac, monkeypatch):
    def automation_off():
        raise mac_desktop.MacUnavailable(mac_desktop.AUTOMATION_OFF)

    monkeypatch.setattr(mac_desktop, "front_window", automation_off)
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    answer = computer.computer_key("return")
    assert "couldn't tell which window is in front" in answer and "Privacy & Security > Automation" in answer


def test_a_locked_mac_screen_stops_input(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "screen_locked", lambda: True)
    assert computer.computer_type("hi") == computer.LOCKED_SCREEN_ANSWER


def test_a_broken_lock_check_does_not_crash_the_session(mac, monkeypatch):
    def broken():
        raise mac_desktop.MacUnavailable(mac_desktop.NO_BRIDGE)

    monkeypatch.setattr(mac_desktop, "screen_locked", broken)
    assert session.screen_locked() is False


def test_mac_windows_are_listed_through_the_backend(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "window_titles", lambda: {"Safari": ["Mail"]})
    monkeypatch.setattr(mac_desktop, "open_windows_with_ids", lambda: [("7", "Safari", "Mail")])
    monkeypatch.setattr(mac_desktop, "front_window_id", lambda: "7")
    assert session.window_titles() == {"Safari": ["Mail"]}
    assert session.open_windows_with_ids() == [("7", "Safari", "Mail")]
    assert session.front_window_id() == "7"
    assert session.window_listing() == ({"Safari": ["Mail"]}, True)
    assert "Windows of Safari: Mail" in computer.computer_apps()


def test_without_screen_recording_the_mac_listing_is_not_complete(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "screen_problem", lambda: mac_desktop.SCREEN_RECORDING_OFF)
    monkeypatch.setattr(mac_desktop, "window_titles", lambda: {})
    assert session.window_listing() == ({}, False)
    assert "Screen Recording" in computer._no_window("Safari", False)


def test_mac_window_questions_that_fail_answer_nothing(mac, monkeypatch):
    def broken():
        raise RuntimeError("System Events didn't say")

    monkeypatch.setattr(mac_desktop, "window_titles", broken)
    monkeypatch.setattr(mac_desktop, "open_windows_with_ids", broken)
    monkeypatch.setattr(mac_desktop, "front_window_id", broken)
    assert session.window_titles() == {}
    assert session.open_windows_with_ids() == []
    assert session.front_window_id() is None


def test_activating_a_window_on_a_mac_goes_to_the_backend(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "activate_window", lambda window_id: window_id == "7")
    assert session.activate_window("7") is True


def test_apps_are_found_and_opened_through_open_on_a_mac(mac, monkeypatch, tmp_path):
    entry = {"id": "com.apple.TextEdit", "path": tmp_path / "TextEdit.app", "name": "TextEdit", "exec": ""}
    spawned = []
    monkeypatch.setattr(mac_apps, "installed_apps", lambda: {"textedit": entry})
    monkeypatch.setattr(session, "spawn", lambda command: spawned.append(command) or True)
    monkeypatch.setattr(computer, "_bring_forward", lambda *args, **kwargs: True)
    assert computer._find_app("textedit") is entry
    assert computer.computer_open("TextEdit") == "TextEdit is open and in front."
    assert computer.computer_open("TextEdit", url="https://example.com/?a=$(id)") == \
        "Opened https://example.com/?a=$(id) in TextEdit."
    assert spawned == [["open", "-a", str(entry["path"])],
                       ["open", "-a", str(entry["path"]), "https://example.com/?a=$(id)"]]


def test_a_new_document_on_a_mac_is_made_with_cmd_n(mac, monkeypatch, tmp_path):
    pressed = []
    entry = {"id": "com.apple.TextEdit", "path": tmp_path / "TextEdit.app", "name": "TextEdit", "exec": ""}
    monkeypatch.setattr(mac_apps, "installed_apps", lambda: {"textedit": entry})
    monkeypatch.setattr(session, "spawn", lambda command: True)
    monkeypatch.setattr(computer, "_bring_forward", lambda *args, **kwargs: True)
    monkeypatch.setattr(computer.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(mac_desktop, "press_keys", lambda modifiers, key: pressed.append((modifiers, key)))
    computer.computer_open("TextEdit", new_document=True)
    assert pressed == [(["cmd"], "n")]


def test_links_open_with_open_on_a_mac(mac, monkeypatch):
    spawned = []
    monkeypatch.setattr(session, "spawn", lambda command: spawned.append(command) or True)
    monkeypatch.setattr(session, "have", lambda tool: tool == "open")
    assert registry._open_url_available()
    assert registry.open_url("https://example.com/a b") == "Opened example.com."
    assert spawned == [["open", "https://example.com/a b"]]


def test_the_mac_clipboard_is_read_with_pbpaste(mac, monkeypatch):
    asked = []
    monkeypatch.setattr(session, "have", lambda tool: tool == "pbpaste")
    monkeypatch.setattr(session, "run", lambda command, timeout=2.0: asked.append(command) or "copied text")
    assert registry._clipboard_available()
    assert registry.read_clipboard() == "The clipboard contains:\ncopied text"
    assert asked == [["pbpaste"]]


def test_sending_messages_on_the_screen_is_not_offered_on_a_mac(mac):
    assert computer.computer_send_message("Discord", "Sam", "hi") == computer.MESSAGES_NOT_ON_MACOS


def test_one_window_pictures_are_not_offered_on_a_mac(mac, monkeypatch):
    monkeypatch.setattr(session, "have", lambda tool: True)
    assert computer.can_picture_one_window() is False


@pytest.mark.parametrize("keys", ["option+e", "alt+2", "opt+shift+k", "shift+option+-"])
def test_option_with_a_character_counts_as_typing_on_a_mac(mac, monkeypatch, keys):
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    assert "types a character" in computer.computer_key(keys)


def test_option_with_a_named_key_is_still_a_key_on_a_mac(mac, monkeypatch):
    pressed = []
    monkeypatch.setattr(mac_desktop, "press_keys", lambda modifiers, key: pressed.append((modifiers, key)))
    assert computer.computer_key("option+left") == "Pressed option+left."
    assert computer.computer_key("cmd+option+e") == "Pressed cmd+option+e."
    assert pressed == [(["option"], "left"), (["cmd", "option"], "e")]


def test_alt_with_a_letter_stays_a_key_off_the_mac(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "linux")
    assert computer.types_a_character("alt+e") is False


def test_the_screen_size_is_known_before_the_front_window_is_checked(mac, monkeypatch):
    steps = []

    def screenshot():
        steps.append("screenshot")
        computer._last_screen["size"] = (2880, 1800)
        return "", 2880, 1800

    monkeypatch.setitem(computer._last_screen, "size", None)
    monkeypatch.setattr(computer, "screenshot", screenshot)
    monkeypatch.setattr(computer, "_guard_front", lambda: steps.append("guard"))
    monkeypatch.setattr(mac_desktop, "click", lambda x, y, screen_size=None, right=False, double=False:
                        steps.append(("click", screen_size)))
    computer.computer_click(x=10, y=20)
    assert steps == ["screenshot", "guard", ("click", (2880, 1800))]


def test_a_mac_click_without_screen_recording_is_refused_before_anything_moves(mac, monkeypatch):
    def no_screen():
        raise mac_desktop.MacUnavailable(mac_desktop.SCREEN_RECORDING_OFF)

    monkeypatch.setitem(computer._last_screen, "size", None)
    monkeypatch.setattr(computer, "screenshot", no_screen)
    monkeypatch.setattr(mac_desktop, "click", lambda *args, **kwargs: pytest.fail("nothing should be clicked"))
    assert "Screen Recording is off" in computer.computer_click(x=10, y=20)


@pytest.mark.parametrize("keys", ["option+space", "alt+space", "shift+option+space"])
def test_option_space_counts_as_typing_on_a_mac(mac, monkeypatch, keys):
    monkeypatch.setattr(mac_desktop, "press_keys", lambda *args: pytest.fail("nothing should be sent"))
    assert "types a character" in computer.computer_key(keys)


def test_space_on_its_own_is_still_a_key_on_a_mac(mac, monkeypatch):
    pressed = []
    monkeypatch.setattr(mac_desktop, "press_keys", lambda modifiers, key: pressed.append(key))
    assert computer.computer_key("space") == "Pressed space."
    assert computer.computer_key("cmd+space") == "Pressed cmd+space."
    assert pressed == ["space", "space"]
