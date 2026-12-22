from dataclasses import dataclass

CHANGED = "\ufffd"
JOIN = "+"
SHIFTED = dict(zip("`1234567890-=[]\\;',./", "~!@#$%^&*()_+{}|:\"<>?", strict=True))
NAMED = {"space": " ", "backquote": "`", "minus": "-", "equal": "=", "bracketleft": "[", "bracketright": "]", "backslash": "\\",
         "semicolon": ";", "quote": "'", "comma": ",", "period": ".", "slash": "/", "numpadadd": "+", "numpadsubtract": "-",
         "numpadmultiply": "*", "numpaddivide": "/", "numpaddecimal": ".",
         **{f"key{letter}": letter for letter in "abcdefghijklmnopqrstuvwxyz"},
         **{f"{kind}{digit}": digit for kind in ("digit", "numpad") for digit in "0123456789"}}
SHIFT = "shift"
COMMANDING = frozenset({"control", "ctrl", "meta", "cmd", "command", "controlormeta"})
MODIFIERS = {name + side: name for name in (SHIFT, "control", "alt", "meta") for side in ("", "left", "right")} | {
    name: name for name in COMMANDING}
SENDS = frozenset({"enter", "numpadenter", "return", "\n", "\r", "space", " "})
ENDS_A_LINE = SENDS - {"space", " "}
EDITS = frozenset({"backspace", "delete"})
UNDOING_LETTERS = frozenset("xyz")
MOVES_ONLY = frozenset({
    "escape", "tab", "capslock", "numlock", "scrolllock", "printscreen", "pause", "contextmenu", "altgraph", "insert", "home", "end",
    "pageup", "pagedown", "arrowleft", "arrowright", "arrowup", "arrowdown", *(f"f{number}" for number in range(1, 13))})


@dataclass(frozen=True)
class Press:
    text: str = ""
    sends: bool = False
    pastes: bool = False
    is_known: bool = True


def split_keys(keys: str) -> list[str]:
    found, building = [], []
    for character in keys:
        if character == JOIN and building:
            found.append("".join(building))
            building = []
        else:
            building.append(character)
    return [*found, "".join(building)]


def printed(key: str) -> str:
    if len(key) == 1 and key.isascii() and key.isprintable():
        return key
    return NAMED.get(key.casefold(), "")


def with_shift(character: str) -> str:
    return SHIFTED.get(character, character.upper())


def read(keys: str) -> Press:
    text, held, sends, pastes = [], set(), False, False
    for key in split_keys(keys if keys.isspace() else keys.strip()):
        name, character = key.casefold(), printed(key)
        is_commanding = bool(held & COMMANDING)
        sends = sends or name in SENDS
        pastes = pastes or (is_commanding and character.casefold() == "v") or (SHIFT in held and name == "insert")
        if name in MODIFIERS:
            held.add(MODIFIERS[name])
        elif name in EDITS or (is_commanding and character.casefold() in UNDOING_LETTERS):
            text.append(CHANGED)
        elif character and not held - {SHIFT}:
            text.append(with_shift(character) if held else character)
        elif not character and name not in MOVES_ONLY and name not in ENDS_A_LINE:
            return Press("".join(text), sends, pastes, is_known=False)
    return Press("".join(text), sends, pastes)
