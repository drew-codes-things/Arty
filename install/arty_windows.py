import contextlib
import csv
import functools
import hashlib
import json
import os
import re
import secrets
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path

import behind_links
import home_check
import system_tools

from own_service import ACCOUNT_FOLDERS, SECONDS_TO_STOP, SHARED_FOLDERS, Failed, OwnService, Step

SERVICE = "ArtyBrain"
SC, ICACLS, TASKLIST = (system_tools.windows_tool(name) for name in ("sc.exe", "icacls.exe", "tasklist.exe"))
ON_THE_LINK_ITSELF = "/L"
NAME_FIELD, PROCESS_FIELD, OWNER_FIELD, FIELDS = 0, 1, 6, 9
KERNEL_PROCESSES = frozenset({"0", "4"})
WINDOWS_OWN_PROCESSES = frozenset({"registry", "secure system", "memory compression", "vmmem", "vmmemwsl"})
IS_WINDOWS = os.name == "nt"
START_OF_A_SERVICE_IDENTITY, LONGEST_IDENTITY, LONGEST_NAME = bytes((1, 6, 0, 0, 0, 0, 0, 5, 80, 0, 0, 0)), 68, 256
NUMBERS_IN_AN_IDENTITY = "<5L"
ADMINISTRATORS, THE_SYSTEM = "*S-1-5-32-544", "*S-1-5-18"
ALL, CHANGE, READ, FILL, INHERITED = "F", "M", "RX", "R,W", "(OI)(CI)"
ONLY_PRIVILEGE = "SeChangeNotifyPrivilege"
AFTER_A_CRASH = "restart/5000/restart/5000/restart/60000"
SECONDS_A_CRASH_COUNTS = "86400"
ASKED = "200"
STOPPED, RUNNING, DISABLED = re.compile(r"\b1\s+STOPPED\b"), re.compile(r"\b4\s+RUNNING\b"), re.compile(r"\b4\s+DISABLED\b")
STOPPING = re.compile(r"\b3\s+STOP_PENDING\b")
PROFILES, PROFILE_PLACE = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList", "ProfileImagePath"
NUMBERS_OF_PEOPLE = ("S-1-5-21-", "S-1-12-1-")
SECONDS_TO_BE_TOLD, SECONDS_TO_LET_GO = 30, 10
NUMBER_BYTES = 16
ZONES = "import zoneinfo; zoneinfo.ZoneInfo('Europe/London')"
ALREADY_THERE, NOT_THERE = 183, 2


class Windows(OwnService):
    SYSTEM = "Windows"
    HOME, DATA, ACCOUNT = "Program Files/Arty", "Program Files/Arty/data", rf"NT SERVICE\{SERVICE}"
    COMMAND = f"{HOME}/arty-install.cmd"
    SETTINGS = f"{HOME}/service.json"
    QUESTION, ANSWER = f"{HOME}/question.json", f"{DATA}/answer.json"
    INSTALL_COMMAND, INSTALLER = "in a terminal that you opened as administrator", r"py install\arty_install.py"
    TOLD_OF_A_LINK = "the link {link} in your data leads to {place}, which may hold files of Arty's account. Delete the link itself, and leave {place} as it is"
    MAKING_WAY = "delete the links named above, never what they lead to, and move a mounted disk away"
    OLDEST_PYTHON = (3, 13)

    def shown(self, path: str) -> str:
        return "C:\\" + path.replace("/", "\\") if not self.root.drive else f"{self.root.drive}\\" + path.replace("/", "\\")

    def as_typed(self, words: tuple[str, ...]) -> str:
        return subprocess.list2cmdline(words)

    def command_for_later(self) -> str:
        return f'cmd /c "{self.shown(self.COMMAND)}"'

    def show_steps(self, steps: list[Step]) -> None:
        self.says("The installer runs these commands itself: there is nothing to type.")
        super().show_steps(steps)

    def safe_folder(self) -> str:
        return system_tools.windows_system_folder()

    def safe_environment(self) -> dict[str, str]:
        return system_tools.safe_windows_environment()

    def is_elevated(self) -> bool:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())

    def where_the_log_is(self) -> str:
        return f"See {self.shown(self.DATA)}\\cache\\arty.log"

    def is_service_there(self) -> bool:
        return self.asks(SC, "query", SERVICE)[0] == 0

    def strangers_in_the_way(self) -> list[str]:
        return [*self.home_of_somebody_else(), *([f"the service {SERVICE}"] if self.is_service_there() else [])]

    def system_stops(self) -> list[str]:
        found = []
        if any(Path(self.python).resolve().is_relative_to(Path(home).resolve()) for home in (self.at("Users"), *self.homes())):
            found.append(f"{self.python} is in somebody's own folder, which Arty's account can't read: install Python from python.org for all users")
        if self.asks(self.python, "-I", "-c", ZONES)[0]:
            found.append(f"Python has no list of time zones. This downloads it, run as administrator: {self.command_for_time_zones()}")
        return found

    def command_for_time_zones(self) -> str:
        in_quotes = self.python.replace("'", "''")
        return f"powershell -NoProfile -Command \"& '{in_quotes}' -m pip install tzdata\""

    def account_steps(self) -> list[Step]:
        return []

    def rights_steps(self) -> list[Step]:
        return []

    def start_line(self, release: str) -> str:
        return subprocess.list2cmdline([self.python, "-I", "-B", "-X", "utf8", self.release_file(release, "install/windows_service.py"), self.shown(self.HOME)])

    def service_files(self, release: str, port: int) -> dict[str, str]:
        settings = {**self.environment(port), "USERPROFILE": f"{self.shown(self.DATA)}\\cache"}
        installer = self.release_file(release, "install/arty_install.py")
        return {self.SETTINGS: json.dumps(settings, indent=2) + "\n", self.COMMAND: f'@(goto) 2>nul & "{self.python}" -IB "{installer}" %*\r\n'}

    def service_steps(self, release: str, port: int) -> list[Step]:
        line = self.start_line(release)
        make = [] if self.is_service_there() else [Step(f"make the service with its own account {self.ACCOUNT}, which nobody can log in with",
                                                        (SC, "create", SERVICE, "binPath=", line, "start=", "disabled", "obj=", self.ACCOUNT, "DisplayName=", "Arty brain"))]
        return [*make,
                Step("take every privilege but one from it", (SC, "privs", SERVICE, ONLY_PRIVILEGE)),
                Step("start it again after a crash", (SC, "failure", SERVICE, "reset=", SECONDS_A_CRASH_COUNTS, "actions=", AFTER_A_CRASH)),
                Step("count an end with an error as a crash", (SC, "failureflag", SERVICE, "1")),
                self.rights_step("let the account read the program", self.HOME, "/grant:r", f"{self.ACCOUNT}:{INHERITED}{READ}"),
                self.rights_step("close your data to everybody but administrators, the system and the account", self.DATA, "/inheritance:r", "/grant:r",
                                 f"{THE_SYSTEM}:{INHERITED}{ALL}", f"{ADMINISTRATORS}:{INHERITED}{ALL}", f"{self.ACCOUNT}:({READ})"),
                *(self.rights_step(f"let the account look into the folder {name}", f"{self.DATA}/{name}", "/grant:r", f"{self.ACCOUNT}:({READ})")
                  for name in SHARED_FOLDERS),
                *(self.rights_step(f"let the account change what is in {name}", f"{self.DATA}/{name}", "/grant:r", f"{self.ACCOUNT}:{INHERITED}{CHANGE}")
                  for name in ACCOUNT_FOLDERS),
                Step("say what the service starts, and as whom", (SC, "config", SERVICE, "binPath=", line, "start=", "auto", "obj=", self.ACCOUNT)),
                Step("start the service", (SC, "start", SERVICE))]

    def rights_step(self, told: str, path: str, *rights: str) -> Step:
        return Step(told, (ICACLS, self.shown(path), *rights, ON_THE_LINK_ITSELF), rights_of=(path,))

    def links_at(self, paths) -> list[str]:
        found = super().links_at(paths)
        for top in paths:
            try:
                found += [self.shown(place.relative_to(self.root).as_posix()) for place in behind_links.places_in(self.at(top)) if behind_links.is_a_way_out(place)]
            except OSError as error:
                raise Failed(f"{self.shown(top)} can't be looked into ({error.strerror}), so its rights were not changed") from None
        return list(dict.fromkeys(found))

    def stop_steps(self) -> list[Step]:
        disable = [Step("keep Windows from starting the service again", (SC, "config", SERVICE, "start=", "disabled"))] if self.is_service_there() else []
        return [*disable, Step("stop the service if it runs", (SC, "stop", SERVICE), may_fail=True), Step("wait until it has stopped", does=self.wait_until_stopped)]

    def wait_until_stopped(self) -> None:
        if not self.waits_until(self.is_stopped, SECONDS_TO_STOP):
            raise Failed(f"the service {SERVICE} or something else of its account still runs, or Windows did not tell, so nothing more was changed: "
                         f"stop it, then run the same command again. It may be: {self.names_of(is_ours)}")

    def before_the_data_steps(self) -> list[Step]:
        return [Step("see that nothing runs of which Windows does not tell the owner", does=self.wait_until_every_owner_is_told)]

    def wait_until_every_owner_is_told(self) -> None:
        if not self.waits_until(lambda: self.runs_nothing(may_be_ours), SECONDS_TO_STOP):
            raise Failed(self.told_of_hidden_owners(may_be_ours))

    def told_of_hidden_owners(self, counts: Callable[[list[str]], bool]) -> str:
        return ("something still runs of which Windows does not tell the owner. It could be Arty's, so nothing was deleted: stop it, then run the same "
                f"command again, or remove Arty without --data. It is: {self.names_of(counts)}")

    def stops_of_a_full_removal(self) -> list[str]:
        return [] if self.runs_nothing(hides_its_owner) else [self.told_of_hidden_owners(hides_its_owner)]

    def what_is_stopped(self) -> str:
        state = self.asks(SC, "query", SERVICE)[1]
        is_off = bool(DISABLED.search(self.asks(SC, "qc", SERVICE)[1]))
        if STOPPING.search(state):
            return f"the service {SERVICE} is still stopping{', and is switched off' if is_off else ''}"
        if RUNNING.search(state):
            return f"the service {SERVICE} still runs, but is switched off" if is_off else ""
        return f"the service {SERVICE} is stopped{' and switched off' if is_off else ''}"

    def names_of(self, counts: Callable[[list[str]], bool]) -> str:
        return ", ".join("{} ({})".format(*row, "not known") for row in self.processes()[1] if counts(row)) or "not known"

    def is_stopped(self) -> bool:
        has_ended = bool(STOPPED.search(self.asks(SC, "query", SERVICE)[1])) or not self.is_service_there()
        return has_ended and self.runs_nothing()

    def processes(self) -> tuple[int, list[list[str]]]:
        code, said = self.asks(TASKLIST, "/V", "/FO", "CSV", "/NH")
        return code, [next(csv.reader([line])) for line in said.splitlines() if line.startswith('"')]

    def runs_nothing(self, counts: Callable[[list[str]], bool] | None = None) -> bool:
        code, rows = self.processes()
        is_a_whole_list = not code and any(row[PROCESS_FIELD:PROCESS_FIELD + 1] == [str(os.getpid())] for row in rows)
        return is_a_whole_list and not any(map(counts or is_ours, rows))

    def forget_service_steps(self) -> list[Step]:
        return [Step("delete the service, and its account with it", (SC, "delete", SERVICE))] if self.is_service_there() else []

    def forget_account_steps(self) -> list[Step]:
        return [Step(f"delete the profile folder, if Windows made one for {self.ACCOUNT}", does=self.forget_profile)]

    def forget_profile(self) -> None:
        if not self.waits_until(lambda: delete_profile(IDENTITY_IN_WORDS), SECONDS_TO_LET_GO):
            self.says(f"Left alone: the profile that Windows made for {self.ACCOUNT}, because Windows did not delete it. Nothing of yours is in it: "
                      "delete it in System Properties, Advanced, User Profiles")

    def what_stays(self) -> list[str]:
        return [f"{self.shown(self.DATA)} (your chats, memory, settings and keys), which administrators can open and the next install uses again",
                f"the list in {self.shown(self.HOME)}\\install.json"]

    def is_the_accounts(self, place: Path) -> bool:
        return True

    def is_a_strangers(self, place: Path) -> bool:
        return False

    def leftovers(self) -> tuple[str, ...]:
        return (self.QUESTION,)

    def run_setup_code(self, *words: str) -> str:
        said = self.answer_of_the_service({"words": words}).get("said")
        if not isinstance(said, str):
            raise Failed(f"the service {SERVICE} did not answer. {self.where_the_log_is()}")
        return said.strip()

    def homes(self) -> list[str]:
        return profiles()

    def answer_of_the_account(self, own: str, places: list[str]) -> dict:
        return self.answer_of_the_service({"own": own, "places": places})

    def answer_of_the_service(self, asked: dict) -> dict:
        if not RUNNING.search(self.asks(SC, "query", SERVICE)[1]):
            raise Failed(f"the service {SERVICE} does not run, and only the service itself can answer this: run the installer again, which starts it")
        number = secrets.token_hex(NUMBER_BYTES)
        try:
            self.make_room_for_an_answer()
            self.replace(self.QUESTION, json.dumps({**asked, "number": number}))
            self.command(SC, "control", SERVICE, ASKED)
            self.waits_until(lambda: self.answer_to(number), SECONDS_TO_BE_TOLD)
            return self.answer_to(number)
        finally:
            self.at(self.QUESTION).unlink(missing_ok=True)
            if not self.waits_until(self.is_answer_deleted, SECONDS_TO_LET_GO):
                self.says(f"The answer may hold a code or your key, and something keeps it open: delete {self.shown(self.ANSWER)}")

    def is_answer_deleted(self) -> bool:
        try:
            self.at(self.ANSWER).unlink(missing_ok=True)
        except PermissionError:
            return False
        return True

    def make_room_for_an_answer(self) -> None:
        self.at(self.ANSWER).unlink(missing_ok=True)
        self.at(self.ANSWER).touch()
        self.carry_out([self.rights_step("let the account fill in the answer", self.ANSWER, "/grant:r", f"{self.ACCOUNT}:({FILL})")])

    def answer_to(self, number: str) -> dict:
        try:
            found = home_check.read_answer(self.at(self.ANSWER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if found.get("number") == number else {}

    def account_in_an_answer(self) -> str:
        return self.ACCOUNT.lower()

    @contextlib.contextmanager
    def the_only_run(self):
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.CreateMutexW(None, False, "Global\\arty-install")
        if not handle or ctypes.get_last_error() == ALREADY_THERE:
            raise Failed("another run of arty-install is still going on: wait until it is done. Nothing was changed")
        yield


def is_ours(row: list[str]) -> bool:
    return len(row) < FIELDS or is_our_account(row[OWNER_FIELD].strip())


def may_be_ours(row: list[str]) -> bool:
    return is_ours(row) or not is_an_account(row[OWNER_FIELD]) and not is_windows_itself(row)


def hides_its_owner(row: list[str]) -> bool:
    return len(row) < FIELDS or may_be_ours(row) and not is_ours(row)


def is_our_account(owner: str) -> bool:
    if not is_an_account(owner):
        return owner.upper() == IDENTITY_IN_WORDS
    return owner.rpartition("\\")[2].lower() == SERVICE.lower() or identity_of(owner).startswith(IDENTITY)


def is_an_account(owner: str) -> bool:
    place, _, name = owner.strip().rpartition("\\")
    return bool(place and name)


def is_windows_itself(row: list[str]) -> bool:
    return row[PROCESS_FIELD] in KERNEL_PROCESSES or row[NAME_FIELD].lower() in WINDOWS_OWN_PROCESSES


def identity_of_service(name: str) -> bytes:
    return START_OF_A_SERVICE_IDENTITY + hashlib.sha1(name.upper().encode("utf-16-le"), usedforsecurity=False).digest()


def in_words(identity: bytes) -> str:
    return f"S-1-5-80-{'-'.join(map(str, struct.unpack(NUMBERS_IN_AN_IDENTITY, identity[len(START_OF_A_SERVICE_IDENTITY):])))}"


IDENTITY = identity_of_service(SERVICE)
IDENTITY_IN_WORDS = in_words(IDENTITY)


@functools.cache
def identity_of(owner: str) -> bytes:
    if not IS_WINDOWS:
        return b""
    import ctypes
    identity, place = ctypes.create_string_buffer(LONGEST_IDENTITY), ctypes.create_unicode_buffer(LONGEST_NAME)
    sizes = [ctypes.byref(ctypes.c_ulong(size)) for size in (LONGEST_IDENTITY, LONGEST_NAME)]
    system = ctypes.WinDLL("advapi32", use_last_error=True)
    is_known = system.LookupAccountNameW(None, owner, identity, sizes[0], place, sizes[1], ctypes.byref(ctypes.c_int()))
    return identity.raw if is_known else b""


def delete_profile(identity: str) -> bool:
    import ctypes
    system = ctypes.WinDLL("userenv", use_last_error=True)
    return bool(system.DeleteProfileW(identity, None, None)) or ctypes.get_last_error() == NOT_THERE


def profiles() -> list[str]:
    import winreg
    found = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, PROFILES, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as listed:
        numbers = [winreg.EnumKey(listed, at) for at in range(winreg.QueryInfoKey(listed)[0])]
        for number in filter(lambda number: number.startswith(NUMBERS_OF_PEOPLE), numbers):
            with contextlib.suppress(FileNotFoundError), winreg.OpenKey(listed, number) as profile:
                found.append(winreg.ExpandEnvironmentStrings(winreg.QueryValueEx(profile, PROFILE_PLACE)[0]))
    return found
