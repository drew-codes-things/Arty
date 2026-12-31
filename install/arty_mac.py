import contextlib
import json
import os
import plistlib
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import home_check
import home_reach
import homebrew
import mac_network
import setup_parts

from own_service import ACCOUNT_FOLDERS, INSTALLING, REMOVING, SECONDS_TO_STOP, SETUP_DONE, YES, Failed, OwnService, Step

LABEL = "home.arty.brain"
SERVICE = f"system/{LABEL}"
SANDBOX, SUDO, NOBODYS_HOME, NO_SHELL = "/usr/bin/sandbox-exec", "/usr/bin/sudo", "/var/empty", "/usr/bin/false"
DSCL, LAUNCHCTL, CHOWN, CHMOD, PS = "/usr/bin/dscl", "/bin/launchctl", "/usr/sbin/chown", "/bin/chmod", "/bin/ps"
CLOSED_FOLDERS = ("/Users", "/System/Volumes/Data/Users", "/private/var/root", "/Volumes")
ACCOUNT_NUMBERS = range(399, 299, -1)
ROOT_NUMBER, FIRST_ORDINARY_ACCOUNT = "0", 500
BETWEEN_HOMES = re.compile(r" (?=/)")
SWITCHED_OFF = re.compile(rf'"{re.escape(LABEL)}" => (?:disabled|true)\b')
PROCESS = re.compile(r"^\s*pid = (\d+)$", re.MULTILINE)
CLOSED_WITHOUT_THE_RIGHT, NOT_ALLOWED = "Library/Application Support/com.apple.TCC/TCC.db", "eDSPermissionError"
GIVE_THE_RIGHT = ("macOS deletes an account only for a program with full disk access. In the Terminal app: open System Settings, Privacy & Security, Full Disk Access, "
                  "and switch on Terminal. Over ssh: open System Settings, General, Sharing, the (i) beside Remote Login, and switch on \"Allow full disk access for "
                  "remote users\". Then open a new terminal or sign in anew, and run the same command again")
CERTIFICATES = ("import os, ssl; places = ssl.get_default_verify_paths(); folder = places.openssl_capath; "
                "raise SystemExit(not (os.path.isfile(places.openssl_cafile) or os.path.isdir(folder) and os.listdir(folder)))")
PRIVATE, SHARED_WITH_ACCOUNT, LOG_MODE = "0700", "0750", "0600"
SECONDS_TO_END, UMASK = 40, 0o077
SECONDS_TO_OPEN = 40
HOME, REACHING, ADDING = "home", "changing who can reach Arty", "adding optional parts"
HOME_WARNING = ("Every device on this network will be able to reach Arty over plain http. Each request still needs a key, but anyone on the way can read it. "
                "The setup pages stay on this Mac. On any other network, or behind another router, Arty answers this Mac only, also after a restart. "
                "Say yes only if this is your own home network, not one of a cafe, a hotel or work")
FIREWALL_HELP = ("macOS may ask if \"Python\" may accept incoming connections: that is Arty, so choose Allow. A service often gets no question. If no other device gets "
                 "through, open System Settings, Network, Firewall, Options, add this program and allow it: {program}. That counts for everything this Python runs")
PARTS_WARNING = ("Homebrew downloads the packages from the internet and installs them as the owner of its folder, not as root. From then on Arty's account also runs programs "
                 "from {folder}. Whoever can change that folder can change what Arty runs")
NO_HOMEBREW = ("the packages come from Homebrew, and it is not on this Mac in {folders}. This installer never installs Homebrew itself: get it from https://brew.sh "
               "if you want these parts, then run the same command again. Nothing was changed")
SIZE_NOT_KNOWN = "not known without asking the network, which happens only after your yes"
RUN_THE_INSTALLER = "run the installer again: {installer}, in your copy of Arty"


class Mac(OwnService):
    SYSTEM = "macOS"
    HOME, DATA, ACCOUNT = "Library/Arty", "Library/Arty/data", "_arty"
    COMMAND = f"{HOME}/arty-install"
    RULES, LOG = f"{HOME}/sandbox.sb", f"{HOME}/log/arty.log"
    PLIST = f"Library/LaunchDaemons/{LABEL}.plist"
    INSTALL_COMMAND, INSTALLER = "with sudo", "sudo ./install/install.sh"

    def as_typed(self, words: tuple[str, ...]) -> str:
        return shlex.join(words)

    def command_for_later(self) -> str:
        return self.as_typed(("sudo", self.shown(self.COMMAND)))

    def is_elevated(self) -> bool:
        return os.geteuid() == 0

    def where_the_log_is(self) -> str:
        return f"See: sudo tail -n 50 {self.shown(self.LOG)}"

    def strangers_in_the_way(self) -> list[str]:
        named = [*self.home_of_somebody_else(), *([self.shown(self.PLIST)] if os.path.lexists(self.at(self.PLIST)) else [])]
        named += [f"the {kind} {self.ACCOUNT}" for kind, place in (("account", "Users"), ("group", "Groups")) if self.number_of(place) is not None]
        return named

    def system_stops(self) -> list[str]:
        python, found = os.path.realpath(self.python), []
        if any(Path(python).is_relative_to(folder) for folder in self.closed_folders()):
            found.append(f"{python} is in a folder that Arty's account can't read: install Python from python.org, for everybody")
        if not Path(SANDBOX).exists():
            found.append(f"{SANDBOX} is missing, and it is what keeps Arty out of your home folder")
        number, known = self.number_of("Users"), self.record().get("account")
        if self.record() and number is not None and number != known:
            found.append(f"the account {self.ACCOUNT} is not the one this installer made")
        return found

    def system_warnings(self) -> list[str]:
        if not self.asks(self.python, "-I", "-c", CERTIFICATES)[0]:
            return []
        fix = self.as_typed(("sudo", "/Applications/Python {}.{}/Install Certificates.command".format(*sys.version_info[:2])))
        return [f"this Python knows no certificates of websites, so Arty can't reach an online engine or any other site. This fixes it, now or later: {fix}"]

    def number_of(self, place: str) -> int | None:
        field = "UniqueID" if place == "Users" else "PrimaryGroupID"
        code, said = self.asks(DSCL, ".", "-read", f"/{place}/{self.ACCOUNT}", field)
        number = said.partition(":")[2].strip()
        return int(number) if not code and number.isdigit() else None

    def free_number(self) -> int:
        taken = {line.split()[-1] for place, field in (("/Users", "UniqueID"), ("/Groups", "PrimaryGroupID"))
                 for line in self.asks(DSCL, ".", "-list", place, field)[1].splitlines() if line.split()}
        return next((number for number in ACCOUNT_NUMBERS if str(number) not in taken), 0)

    def account_steps(self) -> list[Step]:
        record = self.record() if self.is_here else {}
        known = record.get("account")
        if known and "step" not in record and self.number_of("Users") == known and self.number_of("Groups") == known:
            return []
        number = known or self.free_number()
        user, group = f"/Users/{self.ACCOUNT}", f"/Groups/{self.ACCOUNT}"
        made = (("make its group", group, ()), ("give the group its number", group, ("PrimaryGroupID", str(number))),
                ("make the account", user, ()), ("give the account its number", user, ("UniqueID", str(number))),
                ("put it in its own group only", user, ("PrimaryGroupID", str(number))), ("give it no shell", user, ("UserShell", NO_SHELL)),
                ("give it no home", user, ("NFSHomeDirectory", NOBODYS_HOME)), ("give it a password that never fits", user, ("Password", "*")),
                ("hide it from the login window", user, ("IsHidden", "1")), ("say what it is for", user, ("RealName", "Arty brain made by arty-install")))
        return [Step(f"keep the number of the account {self.ACCOUNT} on the list", does=lambda: self.keep_number(number)),
                *(Step(f"{told} ({self.ACCOUNT})", (DSCL, ".", "-create", place, *pair)) for told, place, pair in made)]

    def keep_number(self, number: int) -> None:
        if not number:
            raise Failed("no number is free for a hidden account, so nothing more was changed")
        self.remember(account=number)

    def rights_steps(self) -> list[Step]:
        folders, shared = tuple(f"{self.DATA}/{name}" for name in ACCOUNT_FOLDERS), f"{self.DATA}/secrets"
        own, secrets, log = [self.shown(path) for path in folders], self.shown(shared), self.shown(self.LOG)
        return [Step("give the account its own folders", (CHOWN, "-h", f"{self.ACCOUNT}:{self.ACCOUNT}", *own), rights_of=folders),
                Step("close them to everybody else", (CHMOD, "-h", PRIVATE, *own), rights_of=folders),
                Step("let the account pass through the folder of the keys", (CHOWN, "-h", f"root:{self.ACCOUNT}", secrets), rights_of=(shared,)),
                Step("close that one to everybody else", (CHMOD, "-h", SHARED_WITH_ACCOUNT, secrets), rights_of=(shared,)),
                Step(f"make the log {log}, in a folder that only root can change", does=self.make_log),
                Step("let the account write in the log", (CHOWN, "-h", f"{self.ACCOUNT}:{self.ACCOUNT}", log), rights_of=(self.LOG,)),
                Step("close the log to everybody else", (CHMOD, "-h", LOG_MODE, log), rights_of=(self.LOG,))]

    def make_log(self) -> None:
        self.at(self.LOG).parent.mkdir(exist_ok=True)
        os.close(os.open(self.at(self.LOG), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))

    def closed_folders(self) -> list[str]:
        return list(dict.fromkeys([*CLOSED_FOLDERS, *(os.path.realpath(home) for home in (self.homes() if self.is_here else []))]))

    def rules(self) -> str:
        closed = "\n".join(f"    (subpath {json.dumps(folder, ensure_ascii=False)})" for folder in self.closed_folders())
        return f"(version 1)\n(allow default)\n(deny file-read* file-write*\n{closed})\n"

    def start_words(self, release: str) -> list[str]:
        return [SANDBOX, "-f", self.shown(self.RULES), self.python, "-B", self.release_file(release, "brain/easy_start.py")]

    def service_files(self, release: str, port: int) -> dict[str, str]:
        log = self.shown(self.LOG)
        job = {"Label": LABEL, "ProgramArguments": self.start_words(release), "UserName": self.ACCOUNT, "GroupName": self.ACCOUNT,
               "EnvironmentVariables": self.environment(port), "WorkingDirectory": "/", "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False},
               "Umask": UMASK, "ExitTimeOut": SECONDS_TO_END, "StandardOutPath": log, "StandardErrorPath": log}
        installer = self.release_file(release, "install/arty_install.py")
        return {self.RULES: self.rules(), self.PLIST: plistlib.dumps(job).decode(), self.COMMAND: self.command_text(installer)}

    def command_text(self, installer: str) -> str:
        python = shlex.quote(self.python)
        gone = shlex.quote(f"The Python that Arty runs with is gone: {self.python}. Install Python from python.org again, then {self.the_installer_again()}")
        return f'#!/bin/sh\nif ! [ -x {python} ]; then\n  echo {gone} >&2\n  exit 1\nfi\nexec {python} -IB {shlex.quote(installer)} "$@"\n'

    def the_installer_again(self) -> str:
        return RUN_THE_INSTALLER.format(installer=self.INSTALLER)

    def environment(self, port: int) -> dict[str, str]:
        record = self.record() if self.is_here else {}
        tools, reach = self.agreed_tools(record), home_reach.agreed(record.get("reach", ""))
        return {**super().environment(port), **({"PATH": homebrew.path_with(tools)} if tools else {}), **({home_reach.SETTING: str(reach)} if reach else {})}

    def agreed_tools(self, record: dict) -> str:
        return folder if (folder := record.get("tools", "")) in homebrew.TOOL_FOLDERS else ""

    def said(self, *words: str) -> str:
        try:
            return self.asks(*words)[1]
        except Failed:
            return ""

    def service_steps(self, release: str, port: int) -> list[Step]:
        allow = [Step("let launchd start the service again, which somebody switched off", (LAUNCHCTL, "enable", SERVICE))] if self.is_switched_off() else []
        return [*allow, Step("start the service, now and with every start of the machine", (LAUNCHCTL, "bootstrap", "system", self.shown(self.PLIST)))]

    def is_switched_off(self) -> bool:
        return bool(SWITCHED_OFF.search(self.asks(LAUNCHCTL, "print-disabled", "system")[1]))

    def stop_steps(self) -> list[Step]:
        return [Step("stop the service if it runs", (LAUNCHCTL, "bootout", SERVICE), may_fail=True),
                Step("wait until the service has ended", does=lambda: self.wait_until(self.is_service_gone)), *self.end_helpers_steps(),
                Step("wait until nothing of the account runs any more", does=self.wait_until_stopped)]

    def end_helpers_steps(self) -> list[Step]:
        number = self.record().get("account") if self.is_here else None
        if number is None or self.number_of("Users") != number:
            return []
        return [Step(f"end the helpers that macOS started for the account {self.ACCOUNT}", (LAUNCHCTL, "bootout", f"user/{number}"), may_fail=True)]

    def wait_until_stopped(self) -> None:
        self.wait_until(self.is_stopped)

    def wait_until(self, is_done: Callable[[], bool]) -> None:
        if not self.waits_until(is_done, SECONDS_TO_STOP):
            raise Failed(f"Arty still runs, so nothing more was changed: stop what the account {self.ACCOUNT} runs, then run the same command again")

    def is_service_gone(self) -> bool:
        return self.asks(LAUNCHCTL, "print", SERVICE)[0] != 0

    def what_is_stopped(self) -> str:
        return f"the service {LABEL} is stopped" if self.is_service_gone() else ""

    def is_stopped(self) -> bool:
        number = self.record().get("account")
        return self.is_service_gone() and not (number and self.asks(PS, "-U", str(number), "-o", "pid=")[1].strip())

    def forget_service_steps(self) -> list[Step]:
        return []

    def forget_account_steps(self) -> list[Step]:
        if (known := self.record().get("account")) is None:
            return []
        there = [place for place in ("Users", "Groups") if self.number_of(place) == known]
        return [*(Step(f"delete the {place[:-1].lower()} {self.ACCOUNT}", (DSCL, ".", "-delete", f"/{place}/{self.ACCOUNT}")) for place in there),
                Step("take the account off the list", does=lambda: self.remember(account=None))]

    def missing_right(self) -> str:
        known = self.record().get("account")
        if known is None or self.number_of("Users") != known:
            return ""
        try:
            with open(self.at(CLOSED_WITHOUT_THE_RIGHT), "rb"):
                return ""
        except FileNotFoundError:
            return ""
        except PermissionError:
            return f"{GIVE_THE_RIGHT}. Nothing was deleted"

    def command(self, *words: str, may_fail: bool = False) -> str:
        try:
            return super().command(*words, may_fail=may_fail)
        except Failed as error:
            raise Failed(f"{error}. {GIVE_THE_RIGHT}") if NOT_ALLOWED in str(error) else error from None

    def is_the_accounts(self, place: Path) -> bool:
        return owner_of(place) == self.record().get("account")

    def is_a_strangers(self, place: Path) -> bool:
        is_a_folder_of_ours = str(place.relative_to(self.root)) in self.our_folders()
        return not is_a_folder_of_ours and not self.is_the_accounts(place)

    def leftovers(self) -> tuple[str, ...]:
        return (self.LOG,)

    def as_the_account(self, *words: str) -> tuple[str, ...]:
        needed = self.environment(self.record()["port"])
        return (SUDO, "-u", self.ACCOUNT, "/usr/bin/env", *(f"{name}={needed[name]}" for name in ("ARTY_INSTALL_COMMAND", "ARTY_OWN_SECRETS", "BRAIN_CONFIG", "BRAIN_PORT", "HOME", "TMPDIR")), *words)

    def run_setup_code(self, *words: str) -> str:
        code = self.release_file(self.record()["release"], "brain/setup_code.py")
        return self.command(*self.as_the_account(self.python, "-s", "-E", "-B", code, *words)).strip()

    def refuse_while_cut_off(self) -> None:
        if self.record().get("step") in (INSTALLING, REMOVING):
            raise Failed(f"the last run was cut off: {self.the_installer_again()}, which finishes it")
        for path in self.record().get("written", {}):
            self.refuse_a_changed_file(path)

    def restart_with(self, step: str, **changes) -> None:
        self.remember(step=step, **changes)
        record = self.record()
        self.carry_out([*self.halt_steps(), *self.switch_steps(record["release"], record["port"])])
        if not self.answers_in_time(record["port"]):
            raise Failed(f"Arty does not answer on port {record['port']}. {self.where_the_log_is()}")
        self.remember(step=None)

    def reach(self, options) -> None:
        self.needs_an_install()
        self.refuse_while_cut_off()
        if options.who != HOME:
            self.restart_with(REACHING, reach=None)
            return self.says("Arty is reachable from this machine only.")
        try:
            home, address = mac_network.home_here(self.said, self.clock.sleep)
        except mac_network.NoHome as error:
            raise Failed(f"{error}. Nothing was changed") from None
        self.says(f"This Mac is on the network {home.network} now, behind the router {home.router} ({home.hardware}). {HOME_WARNING}.")
        self.ask(options.yes, "Is this your home network, and may it reach Arty? Type yes: ", YES)
        self.restart_with(REACHING, reach=str(home))
        self.says(f"{FIREWALL_HELP.format(program=self.python_as_an_app())}. The firewall of this Mac is {mac_network.firewall(self.said)}.")
        self.says(f"To close it again: {self.command_for_later()} reach machine")
        if not self.is_setup_done():
            return self.says(f"Finish the setup pages first. Then your home network reaches Arty at http://{address}:{self.record()['port']}")
        if not self.waits_until(lambda: self.answers(self.record()["port"], address), SECONDS_TO_OPEN):
            raise Failed(f"Arty runs, but does not answer at http://{address}:{self.record()['port']} yet. {self.where_the_log_is()}")
        return self.says(f"Arty is reachable from your home network, at http://{address}:{self.record()['port']}")

    def python_as_an_app(self) -> str:
        return str(Path(self.python).parents[1] / "Resources/Python.app")

    def is_setup_done(self) -> bool:
        return self.at(f"{self.DATA}/{SETUP_DONE}").exists()

    def reachable_from(self) -> str:
        record = self.record()
        home = home_reach.agreed(record.get("reach", ""))
        if home is None:
            return "this machine only"
        address = home_reach.own_address(home, self.said, self.clock.sleep)
        if address and self.answers(record["port"], address):
            return f"your home network, at http://{address}:{record['port']}"
        why = "the brain does not answer at its address there" if address else "this Mac is not on that network now"
        return f"this machine only at the moment, because {why}. You agreed to {home.network} behind the router {home.router} ({home.hardware})"

    def status(self, options) -> None:
        super().status(options)
        process, tools = PROCESS.search(self.said(LAUNCHCTL, "print", SERVICE)), self.agreed_tools(self.record())
        running = f"process {process[1]}" if process else "does not run"
        self.says(f"service {LABEL}: {running}\nfirewall of this Mac: {mac_network.firewall(self.said)}")
        for part in setup_parts.PARTS:
            self.says(f"optional part {part.name}: {'here' if not homebrew.missing(self.root, tools, part) else 'not here'}")
        try:
            found = self.what_to_do(bool(process)) or ["nothing"]
        except Failed as error:
            found = [f"not everything could be looked at: {error}"]
        self.show("What to do:", found)

    def what_to_do(self, is_running: bool) -> list[str]:
        record, own = self.record(), self.command_for_later()
        found = [*self.system_stops(), *(f"{self.shown(path)} {trouble}: {self.the_installer_again()}" for path in record.get("written", {}) if (trouble := self.trouble_with(path)))]
        if self.number_of("Users") is None:
            found.append(f"the account {self.ACCOUNT} is gone: {self.the_installer_again()}")
        if self.is_switched_off():
            found.append(f"somebody switched the service off: {self.the_installer_again()}")
        elif not is_running:
            found.append(f"the service does not run: {self.the_installer_again()}. {self.where_the_log_is()}")
        elif not self.answers(record["port"]):
            found.append(f"the service runs but does not answer: wait a minute after a start. {self.where_the_log_is()}")
        elif not self.is_setup_done():
            found.append(f"finish the setup pages. For a new code: {own} setup")
        if "reach" in record and mac_network.firewall(self.said) == mac_network.BLOCKS_ALL:
            found.append("the firewall blocks all incoming connections, so your home network can't reach Arty: System Settings, Network, Firewall, Options")
        lost = [name for name in record.get("parts", []) if name in setup_parts.NAMES and homebrew.missing(self.root, self.agreed_tools(record), setup_parts.named(name))]
        return found + ([f"programs of these optional parts are gone: {own} parts {' '.join(lost)}"] if lost else [])

    def trouble_with(self, path: str) -> str:
        if not os.path.lexists(self.at(path)):
            return "is gone"
        return "was changed by somebody, so move it away" if self.is_changed(path) else ""

    def parts(self, options) -> None:
        self.needs_an_install()
        if unknown := [name for name in options.names if name not in setup_parts.NAMES]:
            raise Failed(f"no such part: {', '.join(unknown)}. There are: {', '.join(setup_parts.NAMES)}")
        folder, chosen = homebrew.tool_folder(self.root), [setup_parts.named(name) for name in options.names or setup_parts.NAMES]
        for part in chosen:
            size = SIZE_NOT_KNOWN if homebrew.missing(self.root, folder, part) else "already here"
            self.says(f"{part.name}: {part.gives}\n  packages of Homebrew: {' '.join(homebrew.packages([part]))}\n  size: {size}")
        if not options.names:
            return self.says(f"Add one with: {self.command_for_later()} parts <name>. That needs Homebrew, which is {f'in {folder}' if folder else 'not on this Mac'}")
        self.refuse_while_cut_off()
        if not folder:
            raise Failed(NO_HOMEBREW.format(folders=" or ".join(homebrew.TOOL_FOLDERS)))
        self.says(f"{PARTS_WARNING.format(folder=folder)}.")
        self.ask(options.yes, "Go ahead? Type yes: ", YES)
        self.bring(folder, [part for part in chosen if homebrew.missing(self.root, folder, part)])
        record = self.record()
        names = sorted({*record.get("parts", []), *options.names})
        if record.get("tools") != folder or record.get("parts") != names or "step" in record:
            self.restart_with(ADDING, tools=folder, parts=names)
        return self.says("Done. Arty uses them from now on.")

    def bring(self, folder: str, parts: list[setup_parts.Part]) -> None:
        if not parts:
            return
        owner = owner_of(self.at(f"{folder}/brew".lstrip("/")))
        if owner < FIRST_ORDINARY_ACCOUNT:
            raise Failed(f"{folder}/brew does not belong to a person on this Mac, and Homebrew never runs as root: put that right first. Nothing was changed")
        self.show_command(*homebrew.install_words(folder, owner, homebrew.packages(parts)))
        if missing := [program for part in parts for program in homebrew.missing(self.root, folder, part)]:
            raise Failed(f"Homebrew is done, but these programs are still missing in {folder}: {', '.join(missing)}")

    def show_command(self, *words: str) -> None:
        self.says(f"Running: {self.as_typed(words)}")
        if self.run(words, stdin=subprocess.DEVNULL, cwd=self.safe_folder(), env=self.safe_environment()).returncode:
            raise Failed(f"{self.as_typed(words)} failed: its own words are above. Arty was not changed")

    def remove(self, options) -> None:
        record = self.record()
        super().remove(options)
        if names := [name for name in record.get("parts", []) if name in setup_parts.NAMES]:
            packages = " ".join(homebrew.packages([setup_parts.named(name) for name in names]))
            self.says(f"The packages of the optional parts stay, because other programs may use them. Homebrew takes them away: brew uninstall {packages}")
        if "reach" in record:
            self.says("If you allowed Python in the firewall of this Mac for Arty: System Settings, Network, Firewall, Options takes it off that list")

    def take_program_away(self, has_data_to_go: bool) -> None:
        self.remember(reach=None, tools=None, parts=None)
        super().take_program_away(has_data_to_go)

    def homes(self) -> list[str]:
        numbers, found = self.listed("UniqueID"), self.listed("NFSHomeDirectory")
        people = [name for name, number in numbers.items() if number == ROOT_NUMBER or number.isdigit() and int(number) >= FIRST_ORDINARY_ACCOUNT]
        return [home for name in people for home in BETWEEN_HOMES.split(found.get(name, "")) if home not in ("", "/", NOBODYS_HOME)]

    def listed(self, field: str) -> dict[str, str]:
        lines = [line.split(None, 1) for line in self.command(DSCL, ".", "-list", "/Users", field).splitlines()]
        return {line[0]: line[1].strip() for line in lines if len(line) > 1}

    def answer_of_the_account(self, own: str, places: list[str]) -> dict:
        running = PROCESS.search(self.asks(LAUNCHCTL, "print", SERVICE)[1])
        if not running:
            raise Failed(f"the service {LABEL} does not run: start it first with the installer")
        if self.asks(PS, "-o", "uid=", "-p", running[1])[1].strip() != str(self.record().get("account")):
            raise Failed(f"the service {LABEL} does not run as the account {self.ACCOUNT}")
        probe = self.release_file(self.record()["release"], "install/home_probe.py")
        said = self.command(*self.as_the_account(SANDBOX, "-f", self.shown(self.RULES), self.python, "-I", "-B", probe, own, *places))
        return home_check.read_answer(said)

    def account_in_an_answer(self) -> int | None:
        return self.record().get("account")

    @contextlib.contextmanager
    def the_only_run(self):
        import file_lock
        handle = os.open(self.at("private/var/run/arty-install.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(handle, "r+") as lock:
            try:
                file_lock.hold(lock, waits=False)
            except OSError:
                raise Failed("another run of arty-install is still going on: wait until it is done. Nothing was changed") from None
            yield


def owner_of(place: Path) -> int:
    return place.lstat().st_uid
