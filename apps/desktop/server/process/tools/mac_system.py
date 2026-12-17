import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from process.tools import mac_desktop

NETWORKSETUP = "/usr/sbin/networksetup"
PMSET = "/usr/bin/pmset"
SYSCTL = "/usr/sbin/sysctl"
VM_STAT = "/usr/bin/vm_stat"
TOOL_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")
COORDINATE_LIMIT = 100_000
WINDOW_TITLE_PREFIX = "T"
NOT_A_NUMBER = "the level and change must be numbers from 0 to 100"
COORDINATE_RULE = f"must be a whole number from -{COORDINATE_LIMIT} to {COORDINATE_LIMIT}"
HAS_NUL = "the text can't contain a NUL character"
COMMAND_SECONDS = 10
MEDIA_SETTLE_SECONDS = 0.3
BYTES_PER_GB = 1024 ** 3
UNAVAILABLE = "isn't available on macOS"
MEDIA_APPS = ("Music", "Spotify")
MEDIA_COMMANDS = {"play_pause": "playpause", "play": "play", "pause": "pause", "next": "next track",
                  "previous": "previous track", "stop": "stop"}
APPS_WITHOUT_STOP = ("Spotify",)
MEDIA_SEPARATOR = "\t"
BRIGHTNESS_TOOL = "brightness"
BLUETOOTH_TOOL = "blueutil"
BRIGHTNESS_HINT = "macOS has no built-in command for it; the brightness tool (brew install brightness) adds one."
BLUETOOTH_HINT = "macOS has no built-in command for it; the blueutil tool (brew install blueutil) adds one."
NO_VOLUME_CONTROL = "this sound output has no volume control"
NOT_AUTHORISED_FOR_APPLE_EVENTS = mac_desktop.NOT_AUTHORISED_FOR_APPLE_EVENTS
WINDOW_ACTIONS_NEEDING_A_WINDOW = ("focus", "minimise", "restore", "close", "fullscreen", "move", "resize")
NOTIFY_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")
VOLUME_READ_SCRIPT = ("get volume settings",)
MEDIA_STATE_SCRIPT = (
    'tell application "{app}"',
    'set trackName to ""',
    'set trackArtist to ""',
    "try",
    "set trackName to name of current track",
    "set trackArtist to artist of current track",
    "end try",
    'return (player state as text) & tab & trackName & tab & trackArtist',
    "end tell",
)
MEDIA_RUNNING_SCRIPT = ('return application "{app}" is running',)
MEDIA_ACT_SCRIPT = ('tell application "{app}" to {command}',)
WINDOW_SCRIPTS = {
    "minimise": ('set value of attribute "AXMinimized" of w to true',),
    "restore": ('set value of attribute "AXMinimized" of w to false',),
    "fullscreen": ('set value of attribute "AXFullScreen" of w to (not (value of attribute "AXFullScreen" of w))',),
    "close": ('click (first button of w whose subrole is "AXCloseButton")',),
}
BATTERY_LINE = re.compile(r"(\d+)%;\s*([a-z ]+?)\s*(?:;|$)")
PAGE_SIZE = re.compile(r"page size of (\d+) bytes")
LOAD_AVERAGE = re.compile(r"[\d.]+")
VOLUME_LEVEL = re.compile(r"output volume:(\d+|missing value)")
VOLUME_MUTED = re.compile(r"output muted:(true|false)")
BRIGHTNESS_LEVEL = re.compile(r"brightness\s+([\d.]+)")
WIFI_PORT = re.compile(r"Hardware Port:\s*(?:Wi-Fi|AirPort)\s*\nDevice:\s*(\S+)")
WIFI_NETWORK = re.compile(r"Current (?:Wi-Fi|AirPort) Network:\s*(.+)")
BLUETOOTH_NAME = re.compile(r'name:\s*"([^"]*)"')


class MacSystemError(RuntimeError):
    pass


class MacPermissionError(MacSystemError):
    pass


def argument_safe(text):
    return f" {text}" if text.startswith("-") else text


def script_command(lines, *arguments):
    command = [mac_desktop.OSASCRIPT]
    for line in lines:
        command += ["-e", line]
    return command + [argument_safe(str(argument)) for argument in arguments]


def run_command(argv, timeout=COMMAND_SECONDS, target=None):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise MacSystemError(f"{Path(argv[0]).name} isn't installed") from None
    except subprocess.TimeoutExpired:
        raise MacSystemError(f"{Path(argv[0]).name} didn't answer") from None
    if result.returncode != 0:
        if target and NOT_AUTHORISED_FOR_APPLE_EVENTS in (result.stderr or ""):
            raise MacPermissionError(f"Arty isn't allowed to control {target}. Turn it on under Arty in "
                                     f"{mac_desktop.AUTOMATION_PANE}")
        raise MacSystemError((result.stderr or result.stdout).strip()[:200] or f"{Path(argv[0]).name} failed")
    return result.stdout.strip()


def run_script(lines, *arguments, target=None):
    return run_command(script_command(lines, *arguments), target=target)


def _failed(what, error):
    return f"Couldn't {what}: {error}."


def known_tool(name):
    for folder in TOOL_FOLDERS:
        path = os.path.join(folder, name)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def volume_state():
    text = run_script(VOLUME_READ_SCRIPT)
    level, muted = VOLUME_LEVEL.search(text), VOLUME_MUTED.search(text)
    if not level or level.group(1) == "missing value":
        raise MacSystemError(NO_VOLUME_CONTROL)
    return int(level.group(1)), bool(muted and muted.group(1) == "true")


def clamped_volume(value):
    return max(0, min(int(value), 100))


def volume_scripts(level, change, mute, current):
    scripts = []
    if level is not None or change:
        base = current if level is None else clamped_volume(level)
        scripts.append((f"set volume output volume {clamped_volume(base + int(change or 0))}",))
    if mute is not None:
        scripts.append((f"set volume output muted {'true' if mute else 'false'}",))
    return scripts


def system_volume(level=None, change=None, mute=None):
    try:
        current = volume_state()[0]
        for script in volume_scripts(level, change, mute, current):
            run_script(script)
        now, muted = volume_state()
    except MacSystemError as error:
        return _failed("change the volume", error)
    except (ValueError, TypeError, OverflowError):
        return _failed("change the volume", NOT_A_NUMBER)
    return f"Volume is {now}%{' (muted)' if muted else ''}."


def _media_running(app):
    return run_script(tuple(line.format(app=app) for line in MEDIA_RUNNING_SCRIPT)) == "true"


def _media_state(app):
    script = tuple(line.format(app=app) for line in MEDIA_STATE_SCRIPT)
    state, title, artist = (run_script(script, target=app).split(MEDIA_SEPARATOR) + ["", ""])[:3]
    return {"app": app, "state": state or "unknown", "title": title, "artist": artist}


def running_players():
    return [_media_state(app) for app in MEDIA_APPS if _media_running(app)]


def _media_summary(player):
    what = player["title"] + (f" by {player['artist']}" if player["artist"] else "") if player["title"] else "something"
    return f"{player['app']}: {player['state']}, {what}."


def system_media(action="status"):
    if action != "status" and action not in MEDIA_COMMANDS:
        return f"action must be status or one of: {', '.join(MEDIA_COMMANDS)}."
    try:
        players = running_players()
        if not players:
            return "Nothing is playing media: Music and Spotify aren't open, and other players can't be controlled from here."
        player = next((one for one in players if one["state"] == "playing"), players[0])
        if action == "status":
            return _media_summary(player)
        app = player["app"]
        command = "pause" if action == "stop" and app in APPS_WITHOUT_STOP else MEDIA_COMMANDS[action]
        run_script(tuple(line.format(app=app, command=command) for line in MEDIA_ACT_SCRIPT), target=app)
        time.sleep(MEDIA_SETTLE_SECONDS)
        return _media_summary(_media_state(app))
    except MacSystemError as error:
        return _failed(f"{action.replace('_', '/')} the media", error)


def brightness_level(text):
    found = BRIGHTNESS_LEVEL.search(text)
    if not found:
        raise MacSystemError(f"unexpected answer from the brightness tool: {text[:80]}")
    return round(float(found.group(1)) * 100)


def system_brightness(percent=None):
    tool = known_tool(BRIGHTNESS_TOOL)
    if tool is None:
        return f"Changing the screen brightness {UNAVAILABLE} on its own. {BRIGHTNESS_HINT}"
    try:
        if percent is not None:
            run_command([tool, f"{max(1, min(int(percent), 100)) / 100:.2f}"])
        current = brightness_level(run_command([tool, "-l"]))
    except MacSystemError as error:
        return _failed("change the brightness", error)
    except (ValueError, TypeError, OverflowError):
        return _failed("change the brightness", "the percent must be a number from 1 to 100")
    return f"Screen brightness is {current}%."


def wifi_device(listing):
    found = WIFI_PORT.search(listing)
    return found.group(1) if found else None


def wifi_is_on(text):
    return text.strip().lower().endswith("on")


def system_wifi(state="status"):
    try:
        device = wifi_device(run_command([NETWORKSETUP, "-listallhardwareports"]))
        if device is None:
            return "This computer has no Wi-Fi."
        if state in ("on", "off"):
            run_command([NETWORKSETUP, "-setairportpower", device, state])
        powered = wifi_is_on(run_command([NETWORKSETUP, "-getairportpower", device]))
        network = WIFI_NETWORK.search(run_command([NETWORKSETUP, "-getairportnetwork", device])) if powered else None
    except MacSystemError as error:
        return _failed("change Wi-Fi", error)
    return f"Wi-Fi is {'on' if powered else 'off'}" + (f", connected to {network.group(1).strip()}." if network else ".")


def system_bluetooth(state="status"):
    tool = known_tool(BLUETOOTH_TOOL)
    if tool is None:
        return f"Changing Bluetooth {UNAVAILABLE} on its own. {BLUETOOTH_HINT}"
    try:
        if state in ("on", "off"):
            run_command([tool, "--power", "1" if state == "on" else "0"])
        powered = run_command([tool, "--power"]) == "1"
        names = BLUETOOTH_NAME.findall(run_command([tool, "--connected"])) if powered else []
    except MacSystemError as error:
        return _failed("change Bluetooth", error)
    return f"Bluetooth is {'on' if powered else 'off'}" + (f", connected to {', '.join(names)}." if names else ".")


def system_lock():
    try:
        run_command([PMSET, "displaysleepnow"])
    except MacSystemError as error:
        return _failed("lock the screen", error)
    return "Turned the display off. The screen is locked if macOS asks for a password after the display sleeps."


def system_do_not_disturb(on=True):
    return f"Do not disturb {UNAVAILABLE}: Focus modes have no command Arty can use."


def battery_text(listing):
    if "InternalBattery" not in listing:
        return ""
    found = BATTERY_LINE.search(listing)
    return f"battery {found.group(1)}% ({found.group(2)})" if found else ""


def battery_status():
    return battery_text(run_command([PMSET, "-g", "batt"]))


def cpu_load():
    first = LOAD_AVERAGE.findall(run_command([SYSCTL, "-n", "vm.loadavg"]))[0]
    return round(float(first) / (os.cpu_count() or 1) * 100)


def memory_usage(vm_stat, total_bytes):
    page = PAGE_SIZE.search(vm_stat)
    size = int(page.group(1)) if page else 4096
    pages = {name: int(count) for name, count in re.findall(r"Pages ([a-z ]+):\s+(\d+)\.", vm_stat)}
    free_pages = sum(pages.get(name, 0) for name in ("free", "inactive", "speculative", "purgeable"))
    percent = round((1 - min(free_pages * size, total_bytes) / total_bytes) * 100)
    return percent, round(total_bytes / BYTES_PER_GB)


def memory_status():
    total = int(run_command([SYSCTL, "-n", "hw.memsize"]))
    return memory_usage(run_command([VM_STAT]), total)


def free_disk_gb():
    return shutil.disk_usage(Path.home()).free // BYTES_PER_GB


def system_status():
    parts = []
    try:
        level, muted = volume_state()
        parts.append(f"volume {level}%{' muted' if muted else ''}")
    except MacSystemError:
        pass
    try:
        battery = battery_status()
        if battery:
            parts.append(battery)
        parts.append(f"CPU load {cpu_load()}%")
        percent, total_gb = memory_status()
        parts.append(f"memory {percent}% used of {total_gb} GB")
    except (MacSystemError, ValueError, IndexError) as error:
        return _failed("read this computer", error)
    parts.append(f"{free_disk_gb()} GB free disk")
    return "This computer: " + ", ".join(parts) + "."


def desktop_notify(title, message=""):
    if "\0" in f"{title}{message}":
        return _failed("show a notification", HAS_NUL)
    try:
        run_script(NOTIFY_SCRIPT, str(title)[:120], str(message)[:500])
    except MacSystemError as error:
        return _failed("show a notification", error)
    return "Notification shown."


def _normal_windows():
    return [window for window in mac_desktop.windows_front_to_back() if window.layer == mac_desktop.NORMAL_WINDOW_LAYER]


def matching_window(windows, wanted):
    wanted = (wanted or "").strip().casefold()
    return (next((window for window in windows if window.app.casefold() == wanted), None)
            or next((window for window in windows if wanted in window.title.casefold() or wanted in window.app.casefold()), None))


def desktop_windows():
    try:
        windows = _normal_windows()
        front = mac_desktop.front_window()
    except (mac_desktop.MacUnavailable, RuntimeError) as error:
        return _failed("list windows", error)
    lines = [f"{'* ' if (window.app, window.title) == tuple(front) else '- '}{window.app}: {window.title}"
             for window in windows]
    return ("Windows (* is in front):\n" + "\n".join(lines)) if lines else "No windows are open."


def window_target(window):
    if not window:
        pid, app, _bundle = mac_desktop.front_app()
        return pid, app, ""
    windows = _normal_windows()
    found = matching_window(windows, window)
    if found is None:
        return None
    if not found.title and sum(1 for other in windows if other.pid == found.pid) > 1:
        raise MacSystemError(f"that {found.app} window has no title and {found.app} has more than one window, so Arty can't tell which")
    return found.pid, found.app, found.title


def titled_window_lines(pid, titled):
    selection = (
        "set found to (every window whose title is (text 2 thru -1 of item 1 of argv))",
        'if (count of found) is 0 then return "missing"',
        'if (count of found) > 1 then return "ambiguous"',
        "set w to item 1 of found",
    ) if titled else (
        'if (count of windows) is 0 then return "missing"',
        "set w to window 1",
    )
    return ("on run argv", 'tell application "System Events"',
            f"tell (first application process whose unix id is {int(pid)})", *selection)


def coordinate(value, name):
    if value is None:
        return None
    try:
        number = int(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name} {COORDINATE_RULE}") from None
    if abs(number) > COORDINATE_LIMIT:
        raise ValueError(f"{name} {COORDINATE_RULE}")
    return number


def action_lines(action, geometry):
    x, y, width, height = geometry
    if action == "focus":
        return ("set frontmost to true", 'perform action "AXRaise" of w')
    if action == "move":
        return ("set {cx, cy} to position of w", f"set position of w to {{{'cx' if x is None else x}, {'cy' if y is None else y}}}")
    if action == "resize":
        return ("set {cw, ch} to size of w", f"set size of w to {{{'cw' if width is None else width}, {'ch' if height is None else height}}}")
    return WINDOW_SCRIPTS[action]


def window_script(action, pid, titled, geometry):
    return (*titled_window_lines(pid, titled), "set shownTitle to \"\"",
            "try", "set shownTitle to (title of w as text)", "end try",
            *action_lines(action, geometry),
            'return "done" & tab & shownTitle', "end tell", "end tell", "end run")


def window_outcome(answer, app, title):
    if answer == "missing":
        raise MacSystemError(f"the {app} window {title!r} isn't there any more, or has been renamed" if title else f"{app} has no window")
    if answer == "ambiguous":
        raise MacSystemError(f"{app} has more than one window called {title!r}, so Arty won't guess which one")
    status, _tab, shown = answer.partition(MEDIA_SEPARATOR)
    if status != "done":
        raise MacSystemError(f"System Events gave an unexpected answer: {answer[:80]}")
    return shown


def do_window_action(action, pid, app, title, geometry):
    arguments = [WINDOW_TITLE_PREFIX + title] if title else []
    answer = run_script(window_script(action, pid, bool(title), geometry), *arguments, target="System Events")
    return window_outcome(answer, app, title)


def desktop_window(action, window="", x=None, y=None, width=None, height=None, desktop=None):
    if action not in WINDOW_ACTIONS_NEEDING_A_WINDOW:
        return (f"Couldn't: {action.replace('_', ' ')} {UNAVAILABLE}. Fullscreen, move and resize work on a Mac; "
                f"macOS decides where a maximised or snapped window goes.")
    try:
        geometry = (coordinate(x, "x"), coordinate(y, "y"), coordinate(width, "width"), coordinate(height, "height"))
    except ValueError as error:
        return f"Couldn't do that: {error}."
    problem = mac_desktop.input_problem()
    if problem:
        return f"Couldn't do that: {problem}."
    try:
        target = window_target(window)
        if target is None:
            return f"Couldn't: no window matches {window!r}. desktop_windows lists what's open."
        pid, app, title = target
        shown = do_window_action(action, pid, app, title, geometry)
    except (mac_desktop.MacUnavailable, MacSystemError, RuntimeError) as error:
        return f"Couldn't do that: {error}."
    print(f"[desktop] {action} {app}", flush=True)
    return f"Done: {action.replace('_', ' ')} on {app}" + (f" ({shown[:60]})." if shown else ".")


def desktop_switch(desktop):
    return f"Switching Spaces {UNAVAILABLE}."
