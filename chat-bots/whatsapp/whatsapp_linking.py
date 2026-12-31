import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import whatsapp_helper
from whatsapp_helper import Helper, helper_settings
from whatsapp_routes import as_text

SOURCE_FOLDER = "linked_helper"
OLDEST_GO = (1, 24)
C_COMPILERS = ("cc", "gcc", "clang")
BUILD_SECONDS = 1800
LINK_SECONDS, UNLINK_SECONDS = 300, 180
BUILD_SETTINGS = ("GOPATH", "GOMODCACHE", "GOCACHE", "GOPROXY", "GOSUMDB", "GONOSUMDB", "GOFLAGS", "CC")
ONLY_ON_THESE = "Linking a number works only on Linux and macOS."
FILES_MISSING = f"The folder {SOURCE_FOLDER} with the source of the link's helper is missing beside the bot, so nothing was linked."
TOOLS_MISSING = "To build the link's helper this machine still needs {missing}."
NO_GO = "Go {major}.{minor} or newer (golang on Debian)"
NO_C_COMPILER = "a C compiler (gcc and libc6-dev on Debian)"
BUILDING = "Building the link's helper from source. It fetches its pinned parts from Go's module proxy, and the first time takes some minutes."
BUILD_FAILED = "The link's helper couldn't be built: {reason}"
CODE_STEPS = """Your linking code is: {code}
On the phone with the spare number open WhatsApp, then Settings, Linked devices, Link a device, Link with phone number instead, and type
the code. It runs out in under 3 minutes. Never give it to anyone."""
LINKED = "The number is linked."
UNLINKED = "The number is unlinked, and what was kept for the link is deleted."
UNLINKED_ONLY_HERE = ("What was kept for the link is deleted here, but WhatsApp couldn't be told. On that phone open WhatsApp, then Settings, "
                      "Linked devices, and remove this link there too.")
IN_USE = "The bot is running on this folder. Stop it first, then try again."
STILL_LINKED = "A number is linked already, and its helper was built anew. To link another one, unlink that one first (3 in the setup)."
LINK_UNFINISHED = "The phone took the code, but the link isn't finished: {reason}. Run the setup again."
LINK_FAILED = "The number was not linked: {reason}. You can run the setup again."
REASONS = {
    "bad_number": "WhatsApp needs the number with its country code",
    "no_code": "WhatsApp gave no linking code for that number",
    "not_entered": "the code was not entered in time",
    "not_reached": "WhatsApp couldn't be reached",
    "refused": "WhatsApp refused",
    "banned": "WhatsApp has banned the number for a time",
    "unlinked": "WhatsApp ended the link at once",
    "replaced": "something else uses the same link",
    "outdated": "WhatsApp no longer takes the version of the library this is built on, so Arty needs a newer one",
    "bad_state": f"the folder {whatsapp_helper.STATE_FOLDER} can't be used: it has to belong to you",
    "other_version": "the helper is of another version",
}


def go_version(go: str) -> tuple[int, int]:
    told = subprocess.run([go, "env", "GOVERSION"], capture_output=True, text=True, env=build_settings(), check=False).stdout
    found = re.match(r"go([0-9]+)\.([0-9]+)", told)
    return (int(found[1]), int(found[2])) if found else (0, 0)


def build_settings() -> dict[str, str]:
    kept = {name: os.environ[name] for name in BUILD_SETTINGS if name in os.environ}
    return {**helper_settings(), **kept, "CGO_ENABLED": "1", "GOTOOLCHAIN": "local"}


def what_is_missing(folder: Path) -> str:
    if os.name != "posix":
        return ONLY_ON_THESE
    if not (folder / SOURCE_FOLDER / "go.sum").is_file():
        return FILES_MISSING
    go, missing = shutil.which("go"), []
    if go is None or go_version(go) < OLDEST_GO:
        missing.append(NO_GO.format(major=OLDEST_GO[0], minor=OLDEST_GO[1]))
    if not any(shutil.which(name) for name in C_COMPILERS):
        missing.append(NO_C_COMPILER)
    return TOOLS_MISSING.format(missing=" and ".join(missing)) if missing else ""


def build(folder: Path) -> str:
    state = folder / whatsapp_helper.STATE_FOLDER
    built = state / f"{whatsapp_helper.PROGRAM}.new"
    try:
        state.mkdir(mode=0o700, exist_ok=True)
        made = subprocess.run(["go", "build", "-trimpath", "-mod=readonly", "-o", built.resolve(), "."], cwd=folder / SOURCE_FOLDER,
                              env=build_settings(), capture_output=True, text=True, timeout=BUILD_SECONDS, check=False)
        if made.returncode:
            return BUILD_FAILED.format(reason=(made.stderr.strip().splitlines() or ["no reason given"])[-1])
        built.chmod(0o700)
        os.replace(built, state / whatsapp_helper.PROGRAM)
    except (OSError, subprocess.TimeoutExpired) as error:
        return BUILD_FAILED.format(reason=type(error).__name__)
    return ""


def link(folder: Path, number: str, tell: Callable[[str], None]) -> tuple[bool, str]:
    if reason := what_is_missing(folder):
        tell(reason)
        return False, ""
    tell(BUILDING)
    if reason := build(folder):
        tell(reason)
        return False, ""
    linked_number = ""

    def show(header: dict) -> None:
        nonlocal linked_number
        if header.get("say") == "number":
            linked_number = as_text(header.get("id"))
        if header.get("say") == "code":
            tell(CODE_STEPS.format(code=header.get("code")))

    why = outcome(folder, "link", LINK_SECONDS, show, {"do": "link", "to": number})
    outcomes = {"linked": LINKED, "in_use": IN_USE, "is_linked": STILL_LINKED}
    failed = LINK_UNFINISHED if linked_number else LINK_FAILED
    tell(outcomes.get(why) or failed.format(reason=REASONS.get(why, why or "the helper stopped")))
    return why in ("linked", "is_linked"), linked_number


def outcome(folder: Path, job: str, seconds: float, show: Callable[[dict], None], asked: dict | None = None) -> str:
    try:
        helper = Helper(folder, job, show)
    except OSError as error:
        return type(error).__name__
    try:
        if asked is not None:
            helper.write(asked)
        helper.is_over.wait(seconds)
    except whatsapp_helper.RouteError:
        helper.is_over.wait(whatsapp_helper.STOPPING_SECONDS)
    finally:
        helper.stop()
    return helper.why


def unlink(folder: Path, tell: Callable[[str], None]) -> bool:
    state = folder / whatsapp_helper.STATE_FOLDER
    why = outcome(folder, "unlink", UNLINK_SECONDS, lambda header: None)
    if why == "in_use":
        tell(IN_USE)
        return False
    shutil.rmtree(state)
    tell(UNLINKED if why in ("taken_off", "not_linked") else UNLINKED_ONLY_HERE)
    return True


def has_link(folder: Path) -> bool:
    return (folder / whatsapp_helper.STATE_FOLDER).is_dir()
