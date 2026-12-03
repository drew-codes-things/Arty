import collections
import contextlib
import sys
from pathlib import Path

import pytest
from jeepney import DBusAddress, new_error, new_method_call, new_method_return
from jeepney.low_level import HeaderFields

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, desktop, session

DISCORD_ID = "{aaaa-1}"
KATE_ID = "{bbbb-2}"
RECORDS = [
    {"id": DISCORD_ID, "title": "#general - Discord", "app": "discord", "active": False, "minimised": False},
    {"id": KATE_ID, "title": "notes.txt - Kate", "app": "org.kde.kate", "active": True, "minimised": False},
]


@pytest.fixture
def kde_wayland(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "have", lambda command: False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop, "available", lambda: True)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(desktop, "window_records", lambda: RECORDS)


def test_the_listing_comes_from_kwin_and_covers_every_window(kde_wayland):
    assert session.window_listing() == ({"discord": ["#general - Discord"], "org.kde.kate": ["notes.txt - Kate"]}, True)


def test_titles_and_ids_come_from_kwin(kde_wayland):
    assert session.window_titles() == {"discord": ["#general - Discord"], "org.kde.kate": ["notes.txt - Kate"]}
    assert session.open_windows_with_ids() == [(DISCORD_ID, "discord", "#general - Discord"),
                                               (KATE_ID, "org.kde.kate", "notes.txt - Kate")]


def test_the_front_window_comes_from_kwin_without_kdotool(kwin_names_the_front, monkeypatch):
    monkeypatch.setattr(desktop, "front_window_record", lambda: RECORDS[1])
    assert session.front_window() == ("org.kde.kate", "notes.txt - Kate")
    assert session.front_window_id() == KATE_ID


def test_kdotool_is_still_used_first_when_it_is_installed(kde_wayland, monkeypatch):
    monkeypatch.setattr(session, "have", lambda command: command == "kdotool")
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: {"getwindowclassname": "firefox", "getwindowname": "Mail"}.get(args[-1]))
    monkeypatch.setattr(desktop, "window_records", lambda: pytest.fail("kdotool answers first"))
    assert session.front_window() == ("firefox", "Mail")


def test_activation_goes_through_kwin_without_kdotool(kde_wayland, monkeypatch):
    asked = []
    monkeypatch.setattr(desktop, "activate_window_by_id", lambda window_id: asked.append(window_id) or True)
    assert session.activate_window(DISCORD_ID) is True
    assert asked == [DISCORD_ID]


def test_a_kwin_failure_is_no_answer_not_a_crash(kde_wayland, monkeypatch):
    def failing():
        raise desktop.DesktopError("KWin didn't answer")

    monkeypatch.setattr(desktop, "window_records", failing)
    assert session.window_listing() == ({}, False)
    assert session.window_titles() == {}
    assert session.open_windows_with_ids() == []
    assert session.front_window() is None
    assert session.front_window_id() is None


def test_without_kde_the_old_answers_stay(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "have", lambda command: False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop, "available", lambda: False)
    assert session.window_listing() == ({}, False)
    assert session.window_titles() == {}
    assert session.front_window() is None


def test_the_window_for_a_tray_app_is_found_through_kwin(kde_wayland, monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(computer, "_guard_front", lambda: None)
    monkeypatch.setattr(computer, "screenshot", lambda: ("PICTURE", 10, 10))
    picture = computer.window_picture("Discord")
    assert picture["image"] == "PICTURE"
    assert picture["window"] == "#general - Discord"


def test_an_app_that_is_not_open_is_named_as_not_open(kde_wayland, monkeypatch):
    monkeypatch.setattr(computer, "can_see", lambda: True)
    with pytest.raises(computer.CannotLook) as refusal:
        computer.window_picture("Slack")
    assert refusal.value.reason == "not_found"
    assert "There is no window for Slack open" in str(refusal.value)


def test_when_nothing_can_list_windows_the_message_says_what_would_help(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "have", lambda command: False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop, "available", lambda: False)
    monkeypatch.setattr(computer, "can_see", lambda: True)
    with pytest.raises(computer.CannotLook) as refusal:
        computer.window_picture("Discord")
    assert "kdotool" in str(refusal.value)
    assert "KDE" in str(refusal.value)


def test_the_kwin_scripts_match_a_window_by_its_id():
    assert "internalId" in desktop.ACTIVATE_WINDOW_SCRIPT
    assert "args.id" in desktop.ACTIVATE_WINDOW_SCRIPT


REAL_KWIN_NAMES_THE_FRONT = session.kwin_names_the_front
POLKIT = {"id": "{cccc-3}", "title": "Authentication Required", "app": "org.kde.polkit-kde-authentication-agent-1",
          "active": True, "minimised": False}


@pytest.fixture
def kwin_names_the_front(kde_wayland, monkeypatch):
    monkeypatch.setattr(session, "kwin_names_the_front", lambda: True)
    session.forget_front_window()
    yield
    session.forget_front_window()


def _kwin_front_is(monkeypatch, answer):
    asked = []

    def front_window_record():
        asked.append(1)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(desktop, "front_window_record", front_window_record)
    return asked


def test_kwin_is_the_way_to_ask_only_on_kde_wayland_without_kdotool(kde_wayland, monkeypatch):
    assert REAL_KWIN_NAMES_THE_FRONT() is True
    monkeypatch.setattr(session, "have", lambda command: command == "kdotool")
    assert REAL_KWIN_NAMES_THE_FRONT() is False
    monkeypatch.setattr(session, "have", lambda command: False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert REAL_KWIN_NAMES_THE_FRONT() is False


def test_the_front_window_script_asks_for_the_active_window_whatever_its_type():
    assert "workspace.activeWindow" in desktop.FRONT_WINDOW_SCRIPT
    assert "windows()" not in desktop.FRONT_WINDOW_SCRIPT


@pytest.mark.parametrize("front", [POLKIT, {**POLKIT, "app": "kwalletd6", "title": "KDE Wallet Service"},
                                   {**POLKIT, "app": "org.keepassxc.KeePassXC", "title": "Unlock Database"}])
def test_a_password_prompt_in_front_is_seen_and_refused(kwin_names_the_front, monkeypatch, front):
    _kwin_front_is(monkeypatch, front)
    assert session.front_window() == (front["app"], front["title"])
    with pytest.raises(PermissionError):
        computer._guard_front()


@pytest.mark.parametrize("failure", [desktop.DesktopError("KWin didn't answer"), None, {"title": "no app or id"}])
def test_when_kwin_cannot_say_what_is_in_front_the_guard_refuses(kwin_names_the_front, monkeypatch, failure):
    _kwin_front_is(monkeypatch, failure)
    assert session.front_window() is None
    with pytest.raises(PermissionError) as refusal:
        computer._guard_front()
    assert "couldn't tell which window is in front" in str(refusal.value)


def _no_input(*args, **kwargs):
    pytest.fail("no input may be sent while the front window is unknown")


@pytest.fixture
def kwin_silent_and_controllable(kwin_names_the_front, monkeypatch):
    _kwin_front_is(monkeypatch, desktop.DesktopError("KWin didn't answer"))
    monkeypatch.setattr(computer, "can_control", lambda: True)
    monkeypatch.setattr(computer, "_click_at", _no_input)
    monkeypatch.setattr(computer, "_type_route", _no_input)
    monkeypatch.setattr(computer, "_send", _no_input)
    monkeypatch.setattr(computer.portal, "press_keys", _no_input)
    monkeypatch.setattr(computer.portal, "scroll", _no_input)


def test_clicks_typing_keys_and_scrolling_are_refused_while_kwin_is_silent(kwin_silent_and_controllable):
    for answer in (computer.computer_click(x=10, y=10), computer.computer_type("hello"), computer.computer_key("ctrl+s"),
                   computer.computer_scroll("down")):
        assert "couldn't tell which window is in front" in answer


def test_a_desktop_that_cannot_say_keeps_the_old_answer(kde_wayland, monkeypatch):
    monkeypatch.setattr(session, "kwin_names_the_front", lambda: False)
    monkeypatch.setattr(desktop, "front_window_record", lambda: pytest.fail("KWin is not the way to ask here"))
    assert session.front_window() is None
    computer._guard_front()


def test_readers_within_a_second_ask_kwin_once(kwin_names_the_front, monkeypatch):
    asked = _kwin_front_is(monkeypatch, RECORDS[1])
    for _ in range(3):
        session.front_window()
        session.front_window_id()
        computer._front_text()
    assert asked == [1]
    session.forget_front_window()
    session.front_window()
    assert asked == [1, 1]


def test_the_cached_answer_runs_out(kwin_names_the_front, monkeypatch):
    asked = _kwin_front_is(monkeypatch, RECORDS[1])
    clock = [100.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: clock[0])
    session.front_window()
    clock[0] += session.FRONT_WINDOW_CACHE_SECONDS + 0.01
    session.front_window()
    assert asked == [1, 1]


def test_activating_a_window_forgets_the_cached_front(kwin_names_the_front, monkeypatch):
    asked = _kwin_front_is(monkeypatch, RECORDS[1])
    monkeypatch.setattr(desktop, "activate_window_by_id", lambda window_id: True)
    session.front_window_id()
    session.activate_window(DISCORD_ID)
    session.front_window_id()
    assert asked == [1, 1]


KWIN_OWNER = ":1.7"


def _from(message, sender):
    message.header.fields[HeaderFields.sender] = sender
    return message


class FakeSessionBus:
    unique_name = ":1.42"

    def __init__(self, reply=None, unload_fails=False, answers=True, spoofed=(), sender=KWIN_OWNER):
        self.reply, self.unload_fails, self.answers = reply, unload_fails, answers
        self.spoofed, self.sender = spoofed, sender
        self.calls, self.sent, self.scripts, self.queue = [], [], [], None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def filter(self, rule, **kwargs):
        self.queue = collections.deque()
        return contextlib.nullcontext(self.queue)

    def send_and_get_reply(self, message, timeout=None):
        member = message.header.fields[HeaderFields.member]
        self.calls.append(member)
        if member == "GetNameOwner":
            return new_method_return(message, "s", (KWIN_OWNER,))
        if member == "loadScript":
            path, self.marker = message.body
            self.scripts.append(Path(path).read_text())
            self.script_path = Path(path)
            return new_method_return(message, "i", (7,))
        if member == "run":
            address = DBusAddress(desktop.REPLY_PATH, bus_name=self.unique_name, interface=desktop.REPLY_INTERFACE)
            for sender, body in self.spoofed:
                self.queue.append(_from(new_method_call(address, desktop.REPLY_METHOD, "ss", (self.marker, body)), sender))
            if self.answers:
                reply = self.reply if self.reply is not None else '{"ok": true}'
                self.queue.append(_from(new_method_call(address, desktop.REPLY_METHOD, "ss", (self.marker, reply)), self.sender))
            return new_method_return(message)
        if self.unload_fails:
            return new_error(message, "org.freedesktop.DBus.Error.NoReply", "s", ("KWin was too slow to unload",))
        return new_method_return(message, "b", (True,))

    def recv_until_filtered(self, queue, timeout=None):
        if not queue:
            raise TimeoutError
        return queue.popleft()

    def send(self, message, serial=None):
        self.sent.append(message)


@pytest.fixture
def no_journal(monkeypatch):
    monkeypatch.setattr(desktop.subprocess, "run", lambda *args, **kwargs: pytest.fail("the journal is never read"))


def _bus(monkeypatch, bus):
    monkeypatch.setattr(desktop, "open_dbus_connection", lambda **kwargs: bus)
    return bus


def test_kwin_answers_over_dbus_without_printing_to_the_journal(monkeypatch, no_journal):
    bus = _bus(monkeypatch, FakeSessionBus(reply='{"app": "org.kde.kate"}'))
    assert desktop._kwin("result = 1;", {"id": "x"}) == {"app": "org.kde.kate"}
    assert [call for call in bus.calls if call != "GetNameOwner"] == ["loadScript", "run", "unloadScript"]
    assert "print(" not in bus.scripts[0]
    assert "callDBus(" in bus.scripts[0]
    assert len(bus.sent) == 1
    assert not bus.script_path.exists()


def test_a_reply_cut_short_is_a_desktop_error(monkeypatch, no_journal):
    _bus(monkeypatch, FakeSessionBus(reply='[{"app": "org.kde.ka'))
    with pytest.raises(desktop.DesktopError):
        desktop._kwin("result = 1;", {})


def test_a_silent_kwin_is_a_desktop_error_and_the_script_is_still_removed(monkeypatch, no_journal):
    bus = _bus(monkeypatch, FakeSessionBus(answers=False))
    with pytest.raises(desktop.DesktopError, match="didn't answer"):
        desktop._kwin("result = 1;", {})
    assert bus.calls[-1] == "unloadScript"
    assert not bus.script_path.exists()


def test_an_unload_that_fails_keeps_the_answer_and_removes_the_script(monkeypatch, no_journal):
    bus = _bus(monkeypatch, FakeSessionBus(reply="true", unload_fails=True))
    assert desktop._kwin("result = true;", {}) is True
    assert not bus.script_path.exists()


def test_no_session_bus_is_a_desktop_error(monkeypatch, no_journal):
    def refused(**kwargs):
        raise ConnectionRefusedError("no bus here")

    monkeypatch.setattr(desktop, "open_dbus_connection", refused)
    with pytest.raises(desktop.DesktopError):
        desktop._kwin("result = 1;", {})


def test_window_titles_are_capped_in_the_script():
    assert "maxTitleChars" in desktop.WINDOW_HELPERS
    assert desktop.MAX_TITLE_CHARS == 300


KEEPASS = {"id": "{dddd-4}", "title": "Passwords.kdbx - KeePassXC", "app": "org.keepassxc.KeePassXC", "active": True,
           "minimised": False}
PINENTRY = {"id": "{eeee-5}", "title": "Enter passphrase", "app": "pinentry-qt", "active": True, "minimised": False}


def test_a_slow_failure_then_a_password_manager_is_refused(kwin_names_the_front, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: clock[0])
    answers = [desktop.DesktopError("KWin didn't answer"), KEEPASS]

    def slow_then_answers():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            clock[0] += 1.2
            raise answer
        return answer

    monkeypatch.setattr(desktop, "front_window_record", slow_then_answers)
    with pytest.raises(PermissionError):
        computer._guard_front()


def test_the_guard_asks_fresh_instead_of_trusting_the_cache(kwin_names_the_front, monkeypatch):
    fronts = [RECORDS[1], PINENTRY]
    monkeypatch.setattr(desktop, "front_window_record", lambda: fronts[0])
    assert session.front_window() == ("org.kde.kate", "notes.txt - Kate")
    fronts.pop(0)
    with pytest.raises(PermissionError):
        computer._guard_front()


def test_other_readers_still_use_the_cache(kwin_names_the_front, monkeypatch):
    asked = _kwin_front_is(monkeypatch, RECORDS[1])
    computer._guard_front()
    session.front_window()
    session.front_window_id()
    assert asked == [1]


def test_a_reply_from_another_sender_is_ignored(monkeypatch, no_journal):
    _bus(monkeypatch, FakeSessionBus(answers=False, spoofed=[(":1.666", '{"app": "spoofed"}')]))
    with pytest.raises(desktop.DesktopError, match="didn't answer"):
        desktop._kwin("result = 1;", {})


def test_the_real_reply_is_taken_after_a_spoofed_one(monkeypatch, no_journal):
    _bus(monkeypatch, FakeSessionBus(reply='{"app": "real"}', spoofed=[(":1.666", '{"app": "spoofed"}')]))
    assert desktop._kwin("result = 1;", {}) == {"app": "real"}


def _locked_and_controllable(monkeypatch):
    monkeypatch.setattr(session, "screen_locked", lambda: True)
    monkeypatch.setattr(computer, "can_control", lambda: True)
    monkeypatch.setattr(computer, "can_see", lambda: True)
    monkeypatch.setattr(computer, "_click_at", _no_input)
    monkeypatch.setattr(computer, "_send", _no_input)
    monkeypatch.setattr(computer, "_press_in_session", _no_input)
    monkeypatch.setattr(computer, "_type_in_session", _no_input)
    monkeypatch.setattr(computer.portal, "scroll", _no_input)
    monkeypatch.setattr(computer.portal, "press_keys", _no_input)


def test_clicks_scrolls_and_messages_are_refused_on_a_locked_screen(monkeypatch):
    _locked_and_controllable(monkeypatch)
    monkeypatch.setattr(session, "front_window", lambda: ("org.kde.kate", "notes.txt - Kate"))
    monkeypatch.setattr(computer, "_in_front", lambda app: True)
    for answer in (computer.computer_click(x=10, y=10), computer.computer_scroll("down"),
                   computer.computer_send_message("Discord", "Sam", "on my way")):
        assert computer.LOCKED_SCREEN_ANSWER in answer


@pytest.fixture
def plain_wayland_with_kdotool(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "have", lambda command: command == "kdotool")


def test_a_failing_kdotool_query_is_refused(plain_wayland_with_kdotool, monkeypatch):
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: None)
    with pytest.raises(PermissionError) as refusal:
        computer._guard_front()
    assert "couldn't tell which window is in front" in str(refusal.value)


@pytest.fixture
def x11_with_xprop(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(session, "have", lambda command: command == "xprop")


def test_a_failing_xprop_query_is_refused(x11_with_xprop, monkeypatch):
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: None)
    with pytest.raises(PermissionError):
        computer._guard_front()


def test_a_front_window_xprop_cannot_describe_is_refused(x11_with_xprop, monkeypatch):
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0:
                        "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007" if "-root" in args else None)
    with pytest.raises(PermissionError):
        computer._guard_front()


def test_x11_with_a_password_manager_in_front_is_refused(x11_with_xprop, monkeypatch):
    replies = {"-root": "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007",
               "-id": 'WM_CLASS(STRING) = "keepassxc", "KeePassXC"\n_NET_WM_NAME(UTF8_STRING) = "Passwords"'}
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: replies[args[1]])
    with pytest.raises(PermissionError):
        computer._guard_front()


def test_x11_without_any_window_tool_keeps_the_old_answer(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "x11")
    monkeypatch.setattr(session, "have", lambda command: False)
    monkeypatch.setattr(session, "run", lambda args, timeout=2.0: pytest.fail("nothing to ask on this desktop"))
    computer._guard_front()


def test_kde_without_qdbus6_still_asks_kwin_for_the_front(monkeypatch):
    monkeypatch.setattr(session, "kind", lambda: "wayland")
    monkeypatch.setattr(session, "have", lambda command: False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert REAL_KWIN_NAMES_THE_FRONT() is True
