import http.client
import logging
import os
import shutil
import threading
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import secret_scrub
import tool_sandbox

try:
    import pwd
except ImportError:
    pwd = None

if TYPE_CHECKING:
    from pwd import struct_passwd

log = logging.getLogger("brain.arty_code")

SETTING = "arty_code"
SCHEMES = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}
ANSWER_SECONDS = 1.5
SESSIONS = "/sessions"
EVERYTHING = "/"
ROOT = 0
NOT_ROOT_HERE = ("this brain isn't root, so it can't start ArtyCode as another account: run ArtyCode as a service of its own and give its "
                 "address instead")
NO_ACCOUNTS_HERE = ("this system can't start ArtyCode as another account: run ArtyCode as a service of its own and give its address "
                    "instead")
NOTHING_STARTED = "I can't pass this to ArtyCode, so nothing has started. "
NOT_INSTALLED = "The program in Arty's settings, {command}, isn't on Arty's computer. Install ArtyCode there, or put the right command in the settings."
NOT_THE_ACCOUNT = "The account in Arty's settings doesn't work: {why}."
NO_ANSWER = ("It doesn't answer at the address in Arty's settings. Look whether its service runs, whether the key file holds its key, and whether it is "
             "version 1.6.0 or newer.")
NOT_AN_ACCOUNT_FOR_IT = "ArtyCode needs an account of its own that is neither root nor the brain's, so it can't read the brain's keys"


@dataclass(frozen=True)
class Place:
    command: tuple[str, ...] = ()
    account: str = ""
    address: str = ""
    key_file: str = ""
    folders: tuple[str, ...] = ()

    def key(self) -> str:
        key = Path(self.key_file).read_text().strip()
        secret_scrub.remember(key)
        return key

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key()}"}


def texts_in(value) -> tuple[str, ...]:
    listed = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return tuple(listed) if all(isinstance(text, str) and text.strip() for text in listed) else ()


def is_usable_address(address: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(address)
        return parts.scheme in SCHEMES and bool(parts.hostname) and not parts.username and (parts.port is None or parts.port > 0)
    except ValueError:
        return False


def place_in(config: dict) -> Place | None:
    setting = config.get(SETTING)
    if not isinstance(setting, dict):
        return None
    command, folders = texts_in(setting.get("command")), texts_in(setting.get("folders"))
    account, address, key_file = (setting.get(name) if isinstance(setting.get(name), str) else "" for name in ("account", "address", "key_file"))
    has_address = bool(key_file) and is_usable_address(address)
    if not folders or bool(command) == has_address or bool(command) != bool(account):
        return None
    return Place(command, account, address.rstrip("/") if has_address else "", key_file if has_address else "", folders)


def account_of(place: Place) -> "struct_passwd":
    if pwd is None:
        raise ValueError(NO_ACCOUNTS_HERE)
    try:
        account = pwd.getpwnam(place.account)
    except KeyError:
        raise ValueError(f"there is no account {place.account}") from None
    if account.pw_uid in (ROOT, os.geteuid()):
        raise ValueError(NOT_AN_ACCOUNT_FOR_IT)
    if os.geteuid() != ROOT:
        raise ValueError(NOT_ROOT_HERE)
    return account


def address_in(config: dict) -> str:
    place = place_in(config)
    return place.address if place else ""


def is_a_real_folder(path: str) -> bool:
    return path != EVERYTHING and os.path.isabs(path) and os.path.realpath(path) == os.path.normpath(path) and os.path.isdir(path)


def usable_folders(place: Place) -> list[str]:
    return list(dict.fromkeys(os.path.normpath(folder) for folder in place.folders if is_a_real_folder(folder)))


def listed_folder_of(path: str, place: Place) -> str:
    real = os.path.realpath(path)
    holding = [folder for folder in usable_folders(place) if tool_sandbox.is_at_or_inside(real, folder)]
    return max(holding, key=len, default="")


def connection_to(address: str, seconds: float) -> tuple[http.client.HTTPConnection, str]:
    parts = urllib.parse.urlsplit(address)
    path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
    return SCHEMES[parts.scheme](parts.hostname, parts.port, timeout=seconds), path


def address_answers(place: Place) -> bool:
    connection, path = connection_to(place.address, ANSWER_SECONDS)
    try:
        connection.request("GET", path.rstrip("/") + SESSIONS, headers=place.headers())
        return connection.getresponse().status == http.client.OK
    finally:
        connection.close()


def answers(place: Place) -> bool:
    try:
        return bool(shutil.which(place.command[0]) and account_of(place)) if place.command else address_answers(place)
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.info("ArtyCode doesn't answer: %s", secret_scrub.error_text(error))
        return False


def what_is_wrong(place: Place) -> str:
    if place.address:
        return NOTHING_STARTED + NO_ANSWER
    if not shutil.which(place.command[0]):
        return NOTHING_STARTED + NOT_INSTALLED.format(command=place.command[0])
    try:
        account_of(place)
    except ValueError as error:
        return NOTHING_STARTED + NOT_THE_ACCOUNT.format(why=error)
    return NOTHING_STARTED


def is_answering(place: Place) -> bool:
    found: list[bool] = []
    asking = threading.Thread(target=lambda: found.append(answers(place)), name="arty-code-probe", daemon=True)
    asking.start()
    asking.join(ANSWER_SECONDS)
    return found == [True]
