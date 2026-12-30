import re
import shlex

import sharing

FRAMES_PER_SECOND = 3
MOST_WIDTH = 1280
PICTURE_QUALITY = 8
MOST_FRAME_BYTES = 1_500_000
FRAME_SECONDS, INPUT_SECONDS, TIDY_SECONDS = 8, 8, 10
MOST_EVENTS, MOST_TEXT_CHARS, MOST_SCROLL, MOST_CHORD = 64, 500, 10, 4
TYPE_DELAY_MS, KEY_DELAY_MS, DOUBLE_CLICK_DELAY_MS = 5, 20, 80
JPEG_START = b"\xff\xd8"
SIZE = re.compile(r"(\d{2,5})x(\d{2,5})")
BUTTONS = {"left": 1, "middle": 2, "right": 3}
SCROLLS = {"up": 4, "down": 5}
MODIFIERS = {"ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L"}
KEYS = {**MODIFIERS, "enter": "Return", "tab": "Tab", "escape": "Escape", "backspace": "BackSpace", "delete": "Delete", "insert": "Insert",
        "home": "Home", "end": "End", "page_up": "Prior", "page_down": "Next", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
        "space": "space", **{f"f{number}": f"F{number}" for number in range(1, 13)}}
SIGNS = {"-": "minus", "=": "equal", "+": "plus", ",": "comma", ".": "period", "/": "slash", "\\": "backslash", ";": "semicolon",
         "'": "apostrophe", "[": "bracketleft", "]": "bracketright", "`": "grave"}
PLAIN_KEY = re.compile(r"[a-z0-9]")
TYPED_CONTROLS = frozenset("\n\t")
EVERYTHING = frozenset({*KEYS.values(), *BUTTONS.values()})
BAD_EVENT = "that isn't a mouse or keyboard step Arty's PC can do"
TOO_MANY = f"send at most {MOST_EVENTS} steps at a time"
NOT_REACHED = "Arty's PC didn't answer"
NO_PICTURE = "couldn't get a picture of Arty's PC"
STOP_WHAT_ARTY_LEFT = sharing.remote.MARKED_STEPS + f"""
for mark in "$folder"/*.*; do
  step=${{mark##*/}}
  is_running "$step" || is_left_behind "$step" || continue
  pkill -x xdotool -s "${{step%.*}}"
  pkill -KILL -s "${{step%.*}}" -f '^ffmpeg .* {sharing.LIVE_RECORDING_FILE}$'
done
rm -f {sharing.LIVE_RECORDING_STATE} {sharing.LIVE_RECORDING_FILE} {sharing.RECORDING_FILE}
"""

END_WHAT_ARTY_RUNS = sharing.remote.MARKED_STEPS + r"""
steps=$(for mark in "$folder"/*.*; do step=${mark##*/}; if is_running "$step"; then echo "${step%.*}"; fi; done)
[ -z "$steps" ] && exit 0
agent="$HOME/.local/browser-agent"
hand=$(pgrep -u "$(id -u)" -x -f "$agent/venv/bin/python $agent/browser_agent.py")
tell() {
  for step in $steps; do sudo -n pkill "-$1" -s "$step" 2>/dev/null || pkill "-$1" -s "$step"; done
  [ -z "$hand" ] || kill "-$1" $hand 2>/dev/null
}
is_over() {
  for step in $steps; do ps -o stat= -s "$step" | grep -qv '^Z' && return 1; done
  for pid in $hand; do [ -z "$(began "$pid")" ] || return 1; done
}
is_over_soon() { for _ in 1 2 3 4 5 6 7 8 9 10; do is_over && return 0; sleep 0.2; done; return 1; }
tell TERM
is_over_soon && exit 0
tell KILL
is_over_soon
"""


class ScreenError(Exception):
    pass


class BadEvent(ValueError):
    pass


def size() -> tuple[int, int]:
    try:
        found = SIZE.fullmatch(sharing.screen_size())
    except sharing.ShareError as error:
        raise ScreenError(str(error)) from None
    if found is None:
        raise ScreenError(NO_PICTURE)
    return int(found.group(1)), int(found.group(2))


def picture_command(width: int, height: int) -> str:
    shown = shlex.quote(f"scale='min({MOST_WIDTH},iw)':-2")
    return (f"{sharing.remote.GUI_ENV} ffmpeg -nostdin -loglevel error -f x11grab -video_size {width}x{height} -i :0 -frames:v 1 "
            f"-vf {shown} -q:v {PICTURE_QUALITY} -f image2pipe -c:v mjpeg -")


def picture(width: int, height: int) -> bytes:
    code, data = sharing.remote.ssh(picture_command(width, height), timeout=FRAME_SECONDS, merge_errors=False,
                                     is_a_step=False)
    if code != 0 or not data.startswith(JPEG_START) or len(data) > MOST_FRAME_BYTES:
        raise ScreenError(NO_PICTURE)
    return data


def run(command: str, fed: str) -> None:
    code, _ = sharing.remote.ssh(f"{sharing.remote.GUI_ENV} {command}", stdin=fed.encode(), timeout=INPUT_SECONDS,
                                  is_a_step=False)
    if code != 0:
        raise ScreenError(NOT_REACHED)


def is_a_share(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1


def moved(event: dict, screen: tuple[int, int]) -> list[str]:
    if "x" not in event and "y" not in event:
        return []
    if not is_a_share(event.get("x")) or not is_a_share(event.get("y")):
        raise BadEvent(BAD_EVENT)
    x, y = (min(int(event[side] * length), length - 1) for side, length in zip(("x", "y"), screen))
    return [f"mousemove {x} {y}"]


def named(table: dict, value):
    if not isinstance(value, str) or value not in table:
        raise BadEvent(BAD_EVENT)
    return table[value]


def chord(keys) -> str:
    if not isinstance(keys, list) or not 1 <= len(keys) <= MOST_CHORD:
        raise BadEvent(BAD_EVENT)
    return "+".join(key if isinstance(key, str) and PLAIN_KEY.fullmatch(key) else named({**KEYS, **SIGNS}, key) for key in keys)


def typed(event: dict) -> str:
    text = event.get("text")
    if not isinstance(text, str) or not 1 <= len(text) <= MOST_TEXT_CHARS:
        raise BadEvent(BAD_EVENT)
    if any(not character.isprintable() and character not in TYPED_CONTROLS for character in text):
        raise BadEvent(BAD_EVENT)
    return text


def scrolled(event: dict) -> str:
    amount = event.get("amount", 1)
    if not isinstance(amount, int) or isinstance(amount, bool) or not 1 <= amount <= MOST_SCROLL:
        raise BadEvent(BAD_EVENT)
    return f"click --repeat {amount} --delay {KEY_DELAY_MS} {named(SCROLLS, event.get('direction'))}"


def lines_for(event: dict, screen: tuple[int, int]) -> list[str]:
    kind = event.get("type")
    if kind == "move" and "x" in event:
        return moved(event, screen)
    if kind in ("down", "up"):
        return [*moved(event, screen), f"mouse{kind} {named(BUTTONS, event.get('button', 'left'))}"]
    if kind == "click":
        twice = f"--repeat 2 --delay {DOUBLE_CLICK_DELAY_MS} " if event.get("double") is True else ""
        return [*moved(event, screen), f"click {twice}{named(BUTTONS, event.get('button', 'left'))}"]
    if kind == "scroll":
        return [*moved(event, screen), scrolled(event)]
    if kind == "key":
        return [f"key --delay {KEY_DELAY_MS} {chord(event.get('keys'))}"]
    if kind in ("key_down", "key_up"):
        return [f"{kind.replace('_', '')} {named(KEYS, event.get('key'))}"]
    raise BadEvent(BAD_EVENT)


def change_of(event: dict) -> tuple[str, object] | None:
    kind = event["type"]
    if kind in ("down", "up"):
        return kind, BUTTONS[event.get("button", "left")]
    if kind in ("key_down", "key_up"):
        return kind.removeprefix("key_"), KEYS[event["key"]]
    return None


def checked(events, screen: tuple[int, int]) -> list[tuple[str, object]]:
    if not isinstance(events, list) or not 1 <= len(events) <= MOST_EVENTS:
        raise BadEvent(TOO_MANY)
    steps = []
    for event in events:
        if not isinstance(event, dict):
            raise BadEvent(BAD_EVENT)
        if event.get("type") == "text":
            steps.append(("text", typed(event)))
        elif steps and steps[-1][0] == "script":
            steps[-1][1].extend(lines_for(event, screen))
        else:
            steps.append(("script", lines_for(event, screen)))
    return steps


def send(steps: list[tuple[str, object]]) -> None:
    for kind, content in steps:
        if kind == "text":
            run(f"xdotool type --delay {TYPE_DELAY_MS} --file -", content)
        else:
            run("xdotool -", "\n".join(content) + "\n")


def let_go(pressed) -> None:
    if pressed:
        run("xdotool -", "".join(f"{'mouseup' if isinstance(held, int) else 'keyup'} {held}\n" for held in sorted(pressed, key=str)))


def tidy(command: str) -> None:
    code, _ = sharing.remote.ssh(command, timeout=TIDY_SECONDS, is_a_step=False)
    if code != 0:
        raise ScreenError(NOT_REACHED)


def end_what_arty_runs() -> None:
    tidy(END_WHAT_ARTY_RUNS)


def stop_what_arty_left() -> None:
    tidy(STOP_WHAT_ARTY_LEFT)
