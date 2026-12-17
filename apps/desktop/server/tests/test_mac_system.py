import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process import notifications
from process.tools import desktop, idle, input_watch, mac_desktop, mac_system, registry, shell

HOSTILE_TEXT = "-$(rm -rf ~); `reboot` && echo 'hi' \"there\" | sh"
VOLUME_ON = "output volume:40, input volume:75, alert volume:100, output muted:false"
VOLUME_MUTED = "output volume:0, input volume:75, alert volume:100, output muted:true"
PORTS = """Hardware Port: Ethernet
Device: en1

Hardware Port: Wi-Fi
Device: en0
Ethernet Address: aa:bb:cc:dd:ee:ff
"""
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               1000.
Pages active:                             3000.
Pages inactive:                           2000.
Pages speculative:                         500.
Pages purgeable:                           500.
"""
BATTERY_LISTING = """Now drawing from 'Battery Power'
 -InternalBattery-0 (id=1234)\t87%; discharging; 4:10 remaining present: true
"""
DESKTOP_LISTING = """Now drawing from 'AC Power'
"""


class Machine:
    def __init__(self, monkeypatch):
        self.ran = []
        self.answers = {}
        self.tools = set()
        monkeypatch.setattr(shell.sys, "platform", "darwin")
        monkeypatch.setattr(mac_system.subprocess, "run", self.run)
        monkeypatch.setattr(mac_system, "known_tool", lambda name: f"/opt/bin/{name}" if name in self.tools else None)
        monkeypatch.setattr(mac_system.time, "sleep", lambda seconds: None)

    def run(self, argv, **kwargs):
        self.ran.append(argv)
        for fragment, answer in self.answers.items():
            if fragment in " ".join(argv):
                if isinstance(answer, Exception):
                    raise answer
                if callable(answer):
                    answer = answer(argv)
                code, out, err = answer if isinstance(answer, tuple) else (0, answer, "")
                return SimpleNamespace(returncode=code, stdout=out, stderr=err)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def scripts(self):
        return [" ".join(argv) for argv in self.ran if argv[0] == mac_desktop.OSASCRIPT]


@pytest.fixture
def mac(monkeypatch):
    return Machine(monkeypatch)


def test_the_desktop_tools_are_available_on_macos(mac):
    assert desktop.available()


def test_the_volume_is_read_and_the_requested_level_is_set(mac):
    mac.answers["get volume settings"] = VOLUME_ON
    assert desktop.system_volume() == "Volume is 40%."
    assert not any("set volume" in script for script in mac.scripts())
    assert desktop.system_volume(level=65) == "Volume is 40%."
    assert "set volume output volume 65" in mac.scripts()[-2]


def test_the_volume_level_is_kept_between_zero_and_a_hundred(mac):
    mac.answers["get volume settings"] = VOLUME_ON
    desktop.system_volume(level=250)
    assert "set volume output volume 100" in mac.scripts()[-2]
    desktop.system_volume(level=-5)
    assert "set volume output volume 0" in mac.scripts()[-2]


def test_a_volume_change_is_relative_to_the_current_volume(mac):
    mac.answers["get volume settings"] = VOLUME_ON
    desktop.system_volume(change=-10)
    assert "set volume output volume 30" in mac.scripts()[-2]
    desktop.system_volume(change=500)
    assert "set volume output volume 100" in mac.scripts()[-2]


def test_muting_is_a_separate_setting_and_is_reported(mac):
    mac.answers["get volume settings"] = VOLUME_MUTED
    assert desktop.system_volume(mute=True) == "Volume is 0% (muted)."
    assert "set volume output muted true" in mac.scripts()[-2]
    desktop.system_volume(mute=False)
    assert "set volume output muted false" in mac.scripts()[-2]


def test_an_output_without_a_volume_control_is_said_plainly(mac):
    mac.answers["get volume settings"] = "output volume:missing value, input volume:75, alert volume:100, output muted:missing value"
    assert desktop.system_volume(level=20) == "Couldn't change the volume: this sound output has no volume control."


def test_a_missing_osascript_is_an_answer_not_a_crash(mac):
    mac.answers["get volume settings"] = FileNotFoundError()
    assert desktop.system_volume() == "Couldn't change the volume: osascript isn't installed."


def test_a_slow_osascript_is_an_answer_not_a_crash(mac):
    mac.answers["get volume settings"] = subprocess.TimeoutExpired("osascript", 10)
    assert desktop.system_volume() == "Couldn't change the volume: osascript didn't answer."


def test_a_notification_passes_its_words_as_arguments_never_inside_the_script(mac):
    assert desktop.desktop_notify(HOSTILE_TEXT, HOSTILE_TEXT) == "Notification shown."
    argv = mac.ran[-1]
    assert argv[0] == mac_desktop.OSASCRIPT
    scripts = [argv[index + 1] for index, word in enumerate(argv) if word == "-e"]
    assert not any("rm -rf" in script or "reboot" in script for script in scripts)
    assert argv[-2:] == [f" {HOSTILE_TEXT}", f" {HOSTILE_TEXT}"]


def test_a_notification_is_cut_to_a_sensible_length(mac):
    desktop.desktop_notify("t" * 500, "m" * 2000)
    title, message = mac.ran[-1][-2:]
    assert len(title) == 120 and len(message) == 500


def test_a_failed_notification_says_why(mac):
    mac.answers["display notification"] = (1, "", "execution error: not allowed (-1743)")
    assert desktop.desktop_notify("a", "b").startswith("Couldn't show a notification: execution error")


def test_nothing_playing_when_neither_player_is_open(mac):
    mac.answers["is running"] = "false"
    answer = desktop.system_media()
    assert answer.startswith("Nothing is playing media") and "Spotify" in answer
    assert not any("player state" in script for script in mac.scripts())


def test_the_player_that_is_playing_is_the_one_reported(mac):
    mac.answers['application "Music" is running'] = "true"
    mac.answers['application "Spotify" is running'] = "true"
    mac.answers['tell application "Music"'] = "paused\tOld song\tSomeone"
    mac.answers['tell application "Spotify"'] = "playing\tNew song\tBand"
    assert desktop.system_media() == "Spotify: playing, New song by Band."


def test_a_media_action_is_sent_to_the_player_and_the_new_state_read_back(mac):
    mac.answers["is running"] = "true"
    mac.answers['tell application "Music" to next track'] = ""
    mac.answers["player state"] = "playing\tSong\tArtist"
    answer = desktop.system_media("next")
    assert answer == "Music: playing, Song by Artist."
    assert any('tell application "Music" to next track' in script for script in mac.scripts())


def test_stop_on_a_player_without_stop_pauses_it(mac):
    mac.answers['application "Music" is running'] = "false"
    mac.answers['application "Spotify" is running'] = "true"
    mac.answers["player state"] = "paused\t\t"
    desktop.system_media("stop")
    assert any('tell application "Spotify" to pause' in script for script in mac.scripts())


def test_an_unknown_media_action_is_refused_without_running_anything(mac):
    assert "action must be" in desktop.system_media("explode")
    assert mac.ran == []


def test_a_media_player_that_refuses_automation_names_the_setting(mac):
    mac.answers['application "Music" is running'] = "true"
    mac.answers["player state"] = (1, "", "execution error: Not authorised to send Apple events to Music. (-1743)")
    answer = desktop.system_media()
    assert "isn't allowed to control Music" in answer and "Automation" in answer


def test_brightness_without_the_helper_tool_says_how_to_get_it(mac):
    answer = desktop.system_brightness(50)
    assert "isn't available on macOS" in answer and "brew install brightness" in answer
    assert mac.ran == []


def test_brightness_with_the_helper_tool_sets_and_reads(mac):
    mac.tools.add("brightness")
    mac.answers["-l"] = "display 0: active, awake, online, main, built-in\ndisplay 0: brightness 0.500000\n"
    assert desktop.system_brightness(50) == "Screen brightness is 50%."
    assert ["/opt/bin/brightness", "0.50"] in mac.ran
    desktop.system_brightness(900)
    assert ["/opt/bin/brightness", "1.00"] in mac.ran


def test_wifi_status_names_the_network(mac):
    mac.answers["-listallhardwareports"] = PORTS
    mac.answers["-getairportpower"] = "Wi-Fi Power (en0): On"
    mac.answers["-getairportnetwork"] = "Current Wi-Fi Network: Home Net"
    assert desktop.system_wifi() == "Wi-Fi is on, connected to Home Net."
    assert [mac_system.NETWORKSETUP, "-getairportpower", "en0"] in mac.ran


def test_wifi_off_is_set_on_the_wifi_device_and_read_back(mac):
    mac.answers["-listallhardwareports"] = PORTS
    mac.answers["-getairportpower"] = "Wi-Fi Power (en0): Off"
    assert desktop.system_wifi("off") == "Wi-Fi is off."
    assert [mac_system.NETWORKSETUP, "-setairportpower", "en0", "off"] in mac.ran
    assert not any("-getairportnetwork" in " ".join(argv) for argv in mac.ran)


def test_a_mac_without_wifi_says_so(mac):
    mac.answers["-listallhardwareports"] = "Hardware Port: Ethernet\nDevice: en1\n"
    assert desktop.system_wifi() == "This computer has no Wi-Fi."


def test_bluetooth_without_the_helper_tool_says_how_to_get_it(mac):
    answer = desktop.system_bluetooth()
    assert "isn't available on macOS" in answer and "brew install blueutil" in answer


def test_bluetooth_with_the_helper_tool_lists_connected_devices(mac):
    mac.tools.add("blueutil")
    mac.answers["--power"] = "1"
    mac.answers["--connected"] = 'address: aa-bb, connected (master, -50 dBm), paired, name: "Headphones", recent access date: x\n'
    assert desktop.system_bluetooth() == "Bluetooth is on, connected to Headphones."
    desktop.system_bluetooth("off")
    assert ["/opt/bin/blueutil", "--power", "0"] in mac.ran


def test_locking_sleeps_the_display_and_is_honest_about_the_password(mac):
    answer = desktop.system_lock()
    assert [mac_system.PMSET, "displaysleepnow"] in mac.ran
    assert "password" in answer


def test_do_not_disturb_is_unavailable_and_runs_nothing(mac):
    assert "isn't available on macOS" in desktop.system_do_not_disturb(True)
    assert mac.ran == []


def test_the_status_reads_battery_load_memory_and_disk(mac, monkeypatch):
    mac.answers["get volume settings"] = VOLUME_ON
    mac.answers["pmset"] = BATTERY_LISTING
    mac.answers["vm.loadavg"] = "{ 2.00 1.50 1.00 }"
    mac.answers["hw.memsize"] = str(16384 * 10000)
    mac.answers["vm_stat"] = VM_STAT
    monkeypatch.setattr(mac_system.os, "cpu_count", lambda: 4)
    monkeypatch.setattr(mac_system, "free_disk_gb", lambda: 12)
    assert desktop.system_status() == ("This computer: volume 40%, battery 87% (discharging), CPU load 50%, "
                                       "memory 60% used of 0 GB, 12 GB free disk.")


def test_a_desktop_mac_has_no_battery_part(mac):
    assert mac_system.battery_text(DESKTOP_LISTING) == ""
    assert mac_system.battery_text(BATTERY_LISTING) == "battery 87% (discharging)"
    assert mac_system.battery_text("-InternalBattery-0\t100%; charged; 0:00 remaining") == "battery 100% (charged)"


def test_memory_use_counts_free_inactive_speculative_and_purgeable_as_available():
    total = 16384 * 10000
    assert mac_system.memory_usage(VM_STAT, total) == (60, 0)
    assert mac_system.memory_usage("no pages", 8 * 1024 ** 3) == (100, 8)


def test_the_status_survives_a_failing_system_tool(mac, monkeypatch):
    mac.answers["get volume settings"] = FileNotFoundError()
    mac.answers["pmset"] = FileNotFoundError()
    assert desktop.system_status() == "Couldn't read this computer: pmset isn't installed."


def window(number, pid, app, title, layer=0):
    return mac_desktop.MacWindow(str(number), pid, app, title, layer)


@pytest.fixture
def windows(mac, monkeypatch):
    listed = [window(1, 100, "Safari", "Work tabs"), window(2, 100, "Safari", "Bank"),
              window(3, 200, "Notes", "Shopping list"), window(4, 300, "Dock", "", 20),
              window(5, 400, "Preview", ""), window(6, 400, "Preview", "")]
    monkeypatch.setattr(mac_desktop, "windows_front_to_back", lambda: listed)
    monkeypatch.setattr(mac_desktop, "front_window", lambda: mac_desktop.FrontWindow("Safari", "Work tabs"))
    monkeypatch.setattr(mac_desktop, "front_app", lambda: (100, "Safari", "com.apple.Safari"))
    monkeypatch.setattr(mac_desktop, "input_problem", lambda: None)
    mac.answers["System Events"] = lambda argv: "done\t" + (argv[-1][1:] if argv[-1].startswith("T") else "Work tabs")
    return listed


def script_and_arguments(mac):
    argv = mac.ran[-1]
    scripts = [argv[index + 1] for index, word in enumerate(argv) if word == "-e"]
    return scripts, argv[2 * len(scripts) + 1:]


def test_the_window_list_marks_the_front_one_and_leaves_out_the_dock(windows):
    assert desktop.desktop_windows() == ("Windows (* is in front):\n* Safari: Work tabs\n- Safari: Bank\n"
                                         "- Notes: Shopping list\n- Preview: \n- Preview: ")


def test_no_windows_is_said_plainly(mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "windows_front_to_back", lambda: [])
    monkeypatch.setattr(mac_desktop, "front_window", lambda: mac_desktop.FrontWindow("", ""))
    assert desktop.desktop_windows() == "No windows are open."


def test_the_window_list_explains_a_missing_permission(mac, monkeypatch):
    def refuse():
        raise mac_desktop.MacUnavailable(mac_desktop.SCREEN_RECORDING_OFF)

    monkeypatch.setattr(mac_desktop, "windows_front_to_back", refuse)
    assert desktop.desktop_windows().startswith("Couldn't list windows: Screen Recording is off")


def test_a_window_is_found_by_app_name_before_title_and_case_is_ignored(windows):
    assert mac_system.matching_window(windows, "notes").pid == 200
    assert mac_system.matching_window(windows, "shopping").pid == 200
    assert mac_system.matching_window(windows, "bank").title == "Bank"
    assert mac_system.matching_window(windows, "nothing like it") is None


def test_closing_the_bank_window_targets_it_by_title_and_never_window_one(windows, mac):
    answer = desktop.desktop_window("close", "Bank")
    scripts, arguments = script_and_arguments(mac)
    assert answer == "Done: close on Safari (Bank)."
    assert arguments == ["TBank"]
    text = "\n".join(scripts)
    assert "window 1" not in text and "Bank" not in text and "unix id is 100" in text
    assert "every window whose title is (text 2 thru -1 of item 1 of argv)" in text
    assert "AXCloseButton" in text and 'if (count of found) > 1 then return "ambiguous"' in text


def test_the_reply_names_the_window_that_was_really_acted_on(windows, mac):
    mac.answers["System Events"] = lambda argv: "done\tBank (renamed)"
    assert desktop.desktop_window("minimise", "Bank") == "Done: minimise on Safari (Bank (renamed))."


def test_a_hostile_title_travels_as_an_argument_never_in_the_script(monkeypatch, windows, mac):
    hostile = '-e "x" & (do shell script "reboot") --'
    windows.append(window(7, 500, "Terminal", hostile))
    mac.answers["System Events"] = lambda argv: "done\t" + argv[-1][1:]
    desktop.desktop_window("close", "terminal")
    scripts, arguments = script_and_arguments(mac)
    assert arguments == ["T" + hostile]
    assert not any("reboot" in script for script in scripts)


def test_a_window_that_has_gone_is_refused_not_replaced_by_another(windows, mac):
    mac.answers["System Events"] = "missing"
    answer = desktop.desktop_window("close", "Bank")
    assert answer.startswith("Couldn't do that: the Safari window 'Bank' isn't there any more")
    assert "Done" not in answer


def test_two_windows_with_the_same_title_are_refused(windows, mac):
    mac.answers["System Events"] = "ambiguous"
    answer = desktop.desktop_window("close", "Bank")
    assert "more than one window called 'Bank'" in answer and "Done" not in answer


def test_an_untitled_window_among_several_of_its_app_is_refused_before_anything_runs(windows, mac):
    answer = desktop.desktop_window("close", "preview")
    assert "has no title" in answer and "more than one window" in answer
    assert mac.ran == []


def test_an_untitled_only_window_is_acted_on_through_the_front_window_of_its_app(windows, mac):
    windows.append(window(8, 600, "Calculator", ""))
    mac.answers["System Events"] = "done\t"
    assert desktop.desktop_window("minimise", "calculator") == "Done: minimise on Calculator."
    scripts, arguments = script_and_arguments(mac)
    assert arguments == [] and "set w to window 1" in "\n".join(scripts)


def test_focus_raises_the_named_window_and_needs_accessibility_like_the_rest(windows, mac, monkeypatch):
    assert desktop.desktop_window("focus", "Bank") == "Done: focus on Safari (Bank)."
    text = "\n".join(script_and_arguments(mac)[0])
    assert 'perform action "AXRaise" of w' in text and "set frontmost to true" in text
    monkeypatch.setattr(mac_desktop, "input_problem", lambda: mac_desktop.ACCESSIBILITY_OFF)
    mac.ran.clear()
    assert "Accessibility is off" in desktop.desktop_window("focus", "Bank")
    assert mac.ran == []


@pytest.mark.parametrize("action, fragment", [
    ("minimise", 'AXMinimized" of w to true'), ("restore", 'AXMinimized" of w to false'),
    ("fullscreen", "AXFullScreen"), ("close", "AXCloseButton")])
def test_each_window_action_runs_its_own_script_on_the_found_window(windows, mac, action, fragment):
    desktop.desktop_window(action, "notes")
    text = "\n".join(script_and_arguments(mac)[0])
    assert fragment in text and "window 1" not in text


def test_the_front_window_is_used_when_none_is_named(windows, mac):
    assert desktop.desktop_window("minimise") == "Done: minimise on Safari (Work tabs)."
    scripts, arguments = script_and_arguments(mac)
    assert arguments == [] and "unix id is 100" in "\n".join(scripts) and "set w to window 1" in "\n".join(scripts)


def test_move_and_resize_keep_the_other_values_inside_one_script(windows, mac):
    desktop.desktop_window("move", "notes", x=50)
    text = "\n".join(script_and_arguments(mac)[0])
    assert "set {cx, cy} to position of w" in text and "set position of w to {50, cy}" in text
    desktop.desktop_window("resize", "notes", height=400)
    text = "\n".join(script_and_arguments(mac)[0])
    assert "set size of w to {cw, 400}" in text


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), "wide", 10 ** 9, [1]])
def test_a_coordinate_that_is_not_a_sane_number_is_refused_before_anything_runs(windows, mac, bad):
    answer = desktop.desktop_window("move", "notes", x=bad)
    assert answer.startswith("Couldn't do that: x must be a whole number from -100000 to 100000")
    assert mac.ran == []


def test_actions_without_a_mac_equivalent_say_so_and_run_nothing(windows, mac):
    for action in ("maximise", "snap_left", "snap_right", "to_desktop"):
        assert "isn't available on macOS" in desktop.desktop_window(action, "notes")
    assert "Spaces" in desktop.desktop_switch(2) and "isn't available on macOS" in desktop.desktop_switch(2)
    assert mac.ran == []


def test_an_unknown_action_is_refused_before_anything_runs(windows, mac):
    assert "isn't available on macOS" in desktop.desktop_window("explode", "notes")
    assert mac.ran == []


def test_acting_on_a_window_without_accessibility_names_the_setting(windows, mac, monkeypatch):
    monkeypatch.setattr(mac_desktop, "input_problem", lambda: mac_desktop.ACCESSIBILITY_OFF)
    answer = desktop.desktop_window("minimise", "notes")
    assert "Accessibility is off for Arty" in answer
    assert mac.ran == []


def test_a_window_that_is_not_there_points_to_the_list(windows, mac):
    assert "desktop_windows lists" in desktop.desktop_window("minimise", "zoom")
    assert mac.ran == []


def test_system_events_refusal_names_the_automation_setting(windows, mac):
    mac.answers["System Events"] = (1, "", "Not authorised to send Apple events to System Events. (-1743)")
    answer = desktop.desktop_window("minimise", "notes")
    assert "isn't allowed to control System Events" in answer


def test_closing_still_asks_first_on_macos(mac):
    assert "unsaved" in desktop.needs_ok("desktop_window", {"action": "close", "window": "notes"})


def test_every_desktop_tool_is_offered_on_macos(mac, monkeypatch):
    monkeypatch.setattr(registry.computer, "available", lambda: True)
    monkeypatch.setattr(registry, "_allowed", lambda name: True)
    assert registry._desktop_allowed()


def test_argument_safe_text_never_starts_with_a_dash():
    assert mac_system.argument_safe("-e") == " -e"
    assert mac_system.argument_safe("hello") == "hello"
    assert mac_system.script_command(("a",), "-x") == [mac_desktop.OSASCRIPT, "-e", "a", " -x"]


def test_other_apps_notifications_are_said_to_be_unavailable_on_macos(monkeypatch):
    monkeypatch.setattr(notifications.sys, "platform", "darwin")
    monkeypatch.setattr(notifications, "_recent", notifications.collections.deque(maxlen=notifications.KEEP))
    assert "isn't available on macOS" in notifications.desktop_notifications()


def test_no_notification_watcher_thread_starts_on_macos(monkeypatch):
    monkeypatch.setattr(notifications.sys, "platform", "darwin")
    monkeypatch.setattr(notifications, "_started", False)
    monkeypatch.setattr(notifications.threading, "Thread", lambda *args, **kwargs: pytest.fail("no watcher thread on macOS"))
    notifications.start()
    assert notifications._started is True


def test_arty_announcements_still_reach_the_window_on_macos(monkeypatch):
    monkeypatch.setattr(notifications.sys, "platform", "darwin")
    monkeypatch.setattr(notifications, "_recent", notifications.collections.deque(maxlen=notifications.KEEP))
    notifications.record_announcement({"title": "Reminder", "message": "Take the bins out", "kind": "reminder", "id": 7})
    fresh, _last = notifications.since(0, 0)
    assert [item["summary"] for item in fresh] == ["Reminder"]


IOREG_OUTPUT = """+-o IOHIDSystem  <class IOHIDSystem, id 0x100000321, registered, matched, active, busy 0 (0 ms), retain 8>
    {
      "HIDIdleTime" = 4500000000
      "HIDKeyRepeat" = 25000000
    }
"""


def test_the_idle_time_is_read_from_ioreg_in_nanoseconds(monkeypatch):
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        return SimpleNamespace(returncode=0, stdout=IOREG_OUTPUT, stderr="")

    monkeypatch.setattr(idle.subprocess, "run", run)
    assert idle.mac_idle_seconds() == 4.5
    assert asked == [[idle.IOREG, "-c", "IOHIDSystem"]]


@pytest.mark.parametrize("answer", [SimpleNamespace(returncode=1, stdout=IOREG_OUTPUT, stderr=""),
                                    SimpleNamespace(returncode=0, stdout="nothing here", stderr=""),
                                    FileNotFoundError(), subprocess.TimeoutExpired("ioreg", 2)])
def test_an_ioreg_that_cannot_say_means_the_idle_time_is_unknown(monkeypatch, answer):
    def run(argv, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(idle.subprocess, "run", run)
    assert idle.mac_idle_seconds() is None


def test_the_idle_seconds_come_from_ioreg_on_macos_and_from_the_screensaver_elsewhere(monkeypatch):
    monkeypatch.setattr(idle, "mac_idle_seconds", lambda: 12.5)
    monkeypatch.setattr(idle, "linux_idle_seconds", lambda: 99.0)
    monkeypatch.setattr(shell.sys, "platform", "darwin")
    assert idle.seconds_idle() == 12.5
    monkeypatch.setattr(shell.sys, "platform", "linux")
    assert idle.seconds_idle() == 99.0


def test_the_input_watch_on_macos_counts_input_through_ioreg(monkeypatch):
    now = {"time": 100.0}
    readings = iter([3.0, 0.1])
    monkeypatch.setattr(idle, "mac_idle_seconds", lambda: next(readings))
    watch = input_watch.watch_here(platform_is_windows=False, platform_is_macos=True)
    watch._clock = lambda: now["time"]
    assert watch.quiet_since(90.0) is False
    assert watch.quiet_since(99.0) is False


def test_the_input_watch_on_macos_is_quiet_when_nothing_was_pressed(monkeypatch):
    monkeypatch.setattr(idle, "mac_idle_seconds", lambda: 50.0)
    watch = input_watch.watch_here(platform_is_windows=False, platform_is_macos=True)
    watch._clock = lambda: 100.0
    assert watch.quiet_since(80.0) is True


def test_the_input_watch_on_macos_says_so_when_ioreg_cannot_tell(monkeypatch):
    monkeypatch.setattr(idle, "mac_idle_seconds", lambda: None)
    with pytest.raises(input_watch.NoInputWatch):
        input_watch.watch_here(platform_is_windows=False, platform_is_macos=True)


def test_the_input_watch_picks_the_mac_reader_from_the_platform(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "darwin")
    monkeypatch.setattr(idle, "mac_idle_seconds", lambda: 1.0)
    monkeypatch.setattr(input_watch.session, "kind", lambda: pytest.fail("the desktop session is not asked on macOS"))
    assert input_watch.watch_here() is not None


def test_every_system_program_is_called_by_its_full_path(mac, monkeypatch):
    mac.answers["get volume settings"] = VOLUME_ON
    mac.answers["hw.memsize"] = "1"
    mac.answers["vm_stat"] = VM_STAT
    mac.answers["loadavg"] = "{ 1.0 1.0 1.0 }"
    mac.answers["listallhardwareports"] = PORTS
    mac.answers["getairportpower"] = "Wi-Fi Power (en0): On"
    desktop.system_volume()
    desktop.system_status()
    desktop.system_wifi()
    desktop.system_lock()
    desktop.desktop_notify("a", "b")
    assert {argv[0] for argv in mac.ran} == {"/usr/bin/osascript", "/usr/bin/pmset", "/usr/sbin/sysctl", "/usr/bin/vm_stat",
                                              "/usr/sbin/networksetup"}


def test_the_helper_tools_are_taken_only_from_the_fixed_homebrew_folders(tmp_path, monkeypatch):
    monkeypatch.undo()
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "brightness").write_text("#!/bin/sh\n")
    (fake / "brightness").chmod(0o755)
    monkeypatch.setenv("PATH", str(fake))
    assert mac_system.known_tool("brightness") is None
    monkeypatch.setattr(mac_system, "TOOL_FOLDERS", (str(fake),))
    assert mac_system.known_tool("brightness") == str(fake / "brightness")
    (fake / "brightness").chmod(0o644)
    assert mac_system.known_tool("brightness") is None


def test_the_fixed_tool_folders_are_the_two_homebrew_prefixes():
    assert mac_system.TOOL_FOLDERS == ("/opt/homebrew/bin", "/usr/local/bin")


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), "loud"])
def test_a_volume_that_is_not_a_number_is_said_so_and_nothing_is_set(mac, bad):
    mac.answers["get volume settings"] = VOLUME_ON
    for answer in (desktop.system_volume(level=bad), desktop.system_volume(change=bad)):
        assert answer == "Couldn't change the volume: the level and change must be numbers from 0 to 100."
    assert not any("set volume" in script for script in mac.scripts())


def test_a_brightness_that_is_not_a_number_is_said_so(mac):
    mac.tools.add("brightness")
    assert "must be a number" in desktop.system_brightness(float("inf"))


def test_a_notification_with_a_nul_character_is_refused_before_anything_runs(mac):
    assert desktop.desktop_notify("a\0b", "m") == "Couldn't show a notification: the text can't contain a NUL character."
    assert desktop.desktop_notify("a", "m\0") == "Couldn't show a notification: the text can't contain a NUL character."
    assert mac.ran == []
