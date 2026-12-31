import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

import private_files

FOLDER_SETTING, LIVE_FOLDER = "ARTY_OWN_SECRETS", "/srv/ai/secrets/brain"
CODE_NAME, DONE_NAME, KEYS_NAME = "setup-code.json", "setup-done.json", "keys.json"
CODE_LETTERS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_GROUPS, LETTERS_IN_A_GROUP = 5, 4
CODE_SECONDS = 24 * 3600
NOT_A_LETTER = re.compile(r"[^0-9A-Z]")
KEY_NAMES = ("BRAIN_API_KEY", "MCPO_API_KEY", "ARTY_API_KEY")
APP_KEY_NAME, APP_KEY_START = "ARTY_API_KEY", "sk-arty-"
KEY_BYTES = 24
COMMAND_SETTING, USUAL_COMMAND = "ARTY_INSTALL_COMMAND", "sudo arty-install"
CONTAINER_SETTING, CONTAINER_COMMAND = "ARTY_IN_A_CONTAINER", "docker compose exec arty python3 brain/setup_code.py"
FULL_SETUP_COMMAND = "ai-app-settings"
ON, OFF = "on", "off"


def folder() -> Path:
    return Path(os.environ.get(FOLDER_SETTING) or LIVE_FOLDER)


def own_command(words: str) -> str:
    return f"{os.environ.get(COMMAND_SETTING) or USUAL_COMMAND} {words}"


def apps_command(choice: str) -> str:
    return f"{CONTAINER_COMMAND} apps {choice}" if os.environ.get(CONTAINER_SETTING) else own_command(f"apps {choice}")


def apps_command_here(choice: str) -> str:
    return apps_command(choice) if is_done() else f"{FULL_SETUP_COMMAND} {choice}"


def read(name: str) -> dict:
    try:
        found = json.loads((folder() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def write(name: str, content: dict) -> None:
    private_files.write_json(folder() / name, content)


def plain(code: str) -> str:
    return NOT_A_LETTER.sub("", code.upper())


def mark_of(code: str) -> str:
    return hashlib.sha256(plain(code).encode()).hexdigest()


def new_code(clock=time.time) -> str:
    groups = ["".join(secrets.choice(CODE_LETTERS) for _ in range(LETTERS_IN_A_GROUP)) for _ in range(CODE_GROUPS)]
    code = "-".join(groups)
    write(CODE_NAME, {"mark": mark_of(code), "ends": clock() + CODE_SECONDS})
    return code


def use_code(code, clock=time.time) -> bool:
    saved = read(CODE_NAME)
    mark, ends = saved.get("mark"), saved.get("ends")
    if not isinstance(code, str) or not isinstance(mark, str) or not isinstance(ends, (int, float)):
        return False
    is_right = hmac.compare_digest(mark_of(code), mark) and clock() < ends
    if is_right:
        (folder() / CODE_NAME).unlink(missing_ok=True)
    return is_right


def has_code(clock=time.time) -> bool:
    ends = read(CODE_NAME).get("ends")
    return isinstance(ends, (int, float)) and clock() < ends


def is_done() -> bool:
    return (folder() / DONE_NAME).exists()


def finished() -> dict:
    return read(DONE_NAME)


def finish(parts: list[str], clock=time.time) -> None:
    (folder() / CODE_NAME).unlink(missing_ok=True)
    write(DONE_NAME, {"at": clock(), "parts": parts})


def open_again() -> None:
    (folder() / DONE_NAME).unlink(missing_ok=True)


def new_key(name: str) -> str:
    return (APP_KEY_START if name == APP_KEY_NAME else "") + secrets.token_hex(KEY_BYTES)


def keys(given=None) -> dict[str, str]:
    given = os.environ if given is None else given
    if all(given.get(name) for name in KEY_NAMES):
        return {name: given[name] for name in KEY_NAMES}
    path = folder() / KEYS_NAME
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
    else:
        saved = {}
    known = {name: given.get(name) or saved.get(name) or new_key(name) for name in KEY_NAMES}
    kept = {name: value for name, value in known.items() if not given.get(name)}
    if kept != saved:
        write(KEYS_NAME, kept)
    return known
