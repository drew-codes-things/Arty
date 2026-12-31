import contextlib
import json
import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from itertools import count
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from unittest import mock

from pretend_linux import BROKEN, GOOD, NEWER, ROOT, installer

import arty_mac
import arty_windows
import home_reach
import own_service
import setup_parts

IS_PORT_FREE = own_service.is_port_free
PROGRAM = {"install/home_probe.py": b"probe", "install/arty_install.py": b"installer", "brain/setup_code.py": b"code", "brain/easy_start.py": b"start"}
CODE_SHOWN = "Setup code: MADE-UP"
SECONDS_A_LOOK_TAKES = 30
OWNER = 501
RIGHTS_COMMANDS = frozenset({"icacls.exe", "chown", "chmod"})


CHANGES = frozenset({"os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.chmod", "os.chown", "os.symlink", "os.link", "os.truncate", "shutil.rmtree"})
OPENED_TO_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC


class Cut(BaseException):
    pass


class Watch:
    told = None

    @classmethod
    def sees(cls, event: str, given: tuple) -> None:
        if cls.told and (event in CHANGES or event == "open" and given[2] & OPENED_TO_WRITE):
            cls.told(event, [os.fspath(place) for place in given[:2] if isinstance(place, (str, os.PathLike))])


sys.addaudithook(Watch.sees)


def plain(words) -> tuple[str, ...]:
    return re.split(r"[/\\]", words[0])[-1], *words[1:]


class PretendSystem:
    def __init__(self, root: Path):
        self.root, self.ran, self.unsafe, self.running = root, [], [], None
        self.steps, self.last_step = 0, None
        self.refuses = lambda words: False
        self.can_read = []
        self.has_room, self.is_acting, self.ran_beside_it, self.codes_asked = True, False, [], []

    def setup_done(self) -> Path:
        return self.root / self.HOME / "data/secrets/brain/setup-done.json"

    def makes_a_code(self, words) -> bool:
        self.codes_asked += words
        if "again" in words and self.has_room:
            self.setup_done().unlink(missing_ok=True)
        return self.has_room

    def step(self) -> None:
        if self.steps == self.last_step:
            raise Cut
        self.steps += 1

    def cut_after(self, steps: int | None) -> None:
        self.steps, self.last_step = 0, steps

    def changing(self, change):
        def changed(*given, **more):
            self.step()
            change(*given, **more)
            self.step()
        return changed

    def is_safe(self, words, given) -> bool:
        settings = given["env"]
        return self.is_whole(words[0]) and given.get("cwd") == self.SAFE_FOLDER and settings.get("PATH") == self.SAFE_PATH and "PYTHONPATH" not in settings

    def run(self, words, **given):
        if not self.is_safe(words, given):
            self.unsafe.append(tuple(words))
        self.step()
        self.ran.append(tuple(words))
        self.ran_beside_it += [tuple(words)] if self.running else []
        self.is_acting = True
        try:
            code, said = (1, "refused") if self.refuses(words) else self.obey(plain(words), given)
        finally:
            self.is_acting = False
        return subprocess.CompletedProcess(words, code, said, "")

    def answers(self, port: int, address: str = "127.0.0.1") -> bool:
        return self.is_open_at(address) and bool(self.running) and self.running["port"] == str(port) and self.running["code"] != BROKEN.encode()

    def is_open_at(self, address: str) -> bool:
        return address == "127.0.0.1"

    def started(self, words, port: str) -> dict:
        release = next(re.search(r"releases[/\\]([0-9a-f]{16})", word)[1] for word in words if "releases" in word)
        return {"port": port, "code": (self.root / self.HOME / "releases" / release / "brain/brain.py").read_bytes(), "release": release, "is_setting_up": not self.setup_done().exists()}


class PretendMac(PretendSystem):
    HOME = "Library/Arty"
    SAFE_FOLDER, SAFE_PATH = "/", "/usr/sbin:/usr/bin:/sbin:/bin"

    @staticmethod
    def is_whole(program: str) -> bool:
        return PurePosixPath(program).is_absolute()

    def __init__(self, root: Path):
        super().__init__(root)
        self.users, self.owners = {"/Users/_other": {"UniqueID": "399"}, "/Groups/_other": {"PrimaryGroupID": "399"}}, {}
        self.keeps_running, self.helpers, self.helpers_stay = False, set(), False
        self.has_full_disk_access, self.switched = True, ""
        self.address, self.mask, self.router, self.router_hardware = "192.0.2.20", "0xffffff00", "192.0.2.1", "a:0:5e:0:53:1"
        self.settings, self.firewall_state, self.brews = {}, 1, True

    def is_open_at(self, address: str) -> bool:
        if super().is_open_at(address):
            return True
        home = home_reach.agreed(self.settings.get("ARTY_HOME_REACH", ""))
        is_home = home and str(home.router) == self.router and home.hardware == home_reach.plain_hardware(self.router_hardware)
        return bool(is_home and self.running and not self.running["is_setting_up"] and address == self.address)

    def put_homebrew_in(self, folder: str, owner: int = OWNER, *programs: str) -> None:
        for name in ("brew", *programs):
            place = self.root / folder.lstrip("/") / name
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_text("made up")
            place.chmod(0o755)
            self.owners[str(place)] = owner

    def owner_of(self, place) -> int:
        os.lstat(place)
        while place not in (self.root, place.parent):
            if str(place) in self.owners:
                return self.owners[str(place)]
            place = place.parent
        return 0

    def number(self) -> int:
        return int(self.users["/Users/_arty"]["UniqueID"])

    def obey(self, words, given) -> tuple[int, str]:
        match words:
            case ("dscl", ".", "-create", place, *pair):
                self.users.setdefault(place, {}).update([pair] if pair else [])
            case ("dscl", ".", "-delete", place) if place.startswith("/Users/") and not self.has_full_disk_access:
                return 40, "<main> delete status: eDSPermissionError\n<dscl_cmd> DS Error: -14120 (eDSPermissionError)"
            case ("dscl", ".", "-delete", place):
                return (0, "") if self.users.pop(place, None) is not None else (56, "not found")
            case ("dscl", ".", "-list", place, field):
                return 0, "".join(f"{name.rpartition('/')[2]}   {kept.get(field, '')}\n" for name, kept in self.users.items() if name.startswith(place))
            case ("dscl", ".", "-read", place, field):
                kept = self.users.get(place, {}).get(field)
                return (0, f"{field}: {kept}\n") if kept else (56, "not found")
            case ("chown", "-h", owner, *places):
                self.owners.update({str(self.root / place.lstrip("/")): 0 if owner.startswith("root") else self.number() for place in places})
            case ("launchctl", "print-disabled", "system"):
                return 0, f'disabled services = {{\n\t"com.example.other" => disabled\n\t"{arty_mac.LABEL}.more" => disabled\n{self.switched}}}\n'
            case ("launchctl", "enable", _):
                self.switched = f'\t"{arty_mac.LABEL}" => enabled\n'
            case ("launchctl", "bootstrap", "system", _) if self.switched.endswith(("disabled\n", "true\n")):
                return 5, "Input/output error"
            case ("launchctl", "bootstrap", "system", place):
                job = plistlib.loads((self.root / place.lstrip("/")).read_bytes())
                if self.running or "/Users/_arty" not in self.users:
                    return 5, "Input/output error"
                self.settings = job["EnvironmentVariables"]
                self.running = self.started(job["ProgramArguments"], self.settings["BRAIN_PORT"])
            case ("launchctl", "bootout", domain) if domain.startswith("user/"):
                was = self.helpers
                self.helpers = was if self.helpers_stay else {number for number in was if domain != f"user/{number}"}
                return (0, "") if was else (3, "No such process")
            case ("launchctl", "bootout", _):
                was, self.running = self.running, self.running if self.keeps_running else None
                return (0, "") if was else (3, "No such process")
            case ("launchctl", "print", _):
                return (0, "\tpid = 4321\n") if self.running else (113, "not found")
            case ("route", "-n", "get", "default"):
                return (0, f"   route to: default\ndestination: default\n    gateway: {self.router}\n  interface: en0\n      flags: <UP,GATEWAY>\n") if self.router else (1, "route: not in table")
            case ("arp", "-n", asked):
                return (0, f"? ({asked}) at {self.router_hardware} on en0 ifscope [ethernet]\n") if asked == self.router else (1, f"{asked} ({asked}) -- no entry\n")
            case ("ifconfig", "en0"):
                return 0, f"en0: flags=8863<UP> mtu 1500\n\tinet {self.address} netmask {self.mask} broadcast 192.0.2.255\n"
            case ("socketfilterfw", "--getglobalstate"):
                return 0, f"Firewall is on or off. (State = {self.firewall_state})\n"
            case ("sudo", "-H", "-u", _, "/usr/bin/env", *more) if "install" in more:
                brew = next(word for word in more if word.endswith("/brew"))
                packages = more[more.index("--formula") + 1:]
                brought = [program for part in setup_parts.PARTS if set(part.packages["homebrew"]) <= set(packages) for program in part.programs]
                self.put_homebrew_in(brew.rpartition("/")[0], OWNER, *(brought if self.brews else []))
                return 0, ""
            case ("ps", "-U", number, *_):
                return 0, "4321\n" if self.running else "555\n" if int(number) in self.helpers else ""
            case ("ps", "-o", "uid=", *_):
                return 0, f" {self.number()}\n"
            case ("sudo", "-u", "_arty", *more) if any("home_probe" in word for word in more):
                return 0, json.dumps({"account": self.number(), "reads_its_own": True, "opened": self.can_read})
            case ("sudo", "-u", "_arty", *more):
                return (0, f"{CODE_SHOWN}\n") if self.makes_a_code(more[-1:]) else (1, "no space left")
        return 0, ""


class PretendWindows(PretendSystem):
    HOME = "Program Files/Arty"
    SAFE_FOLDER, SAFE_PATH = r"C:\Windows\System32", r"C:\Windows\System32;C:\Windows"

    @staticmethod
    def is_whole(program: str) -> bool:
        return PureWindowsPath(program).is_absolute() or program.startswith("/opt/python/")

    def __init__(self, root: Path):
        super().__init__(root)
        self.service, self.account, self.has_zones = None, "nt service\\artybrain", True
        self.outlives_the_service, self.names_no_process = False, False
        self.wishes, self.more_processes = [], []

    def fill_in(self, text: str) -> None:
        with open(self.root / self.HOME / "data/answer.json", "r+") as place:
            place.write(text)

    def answer_to_words(self, words: list[str]) -> dict:
        return {"said": f"{CODE_SHOWN}\n"} if self.makes_a_code(words) else {}

    def processes(self) -> str:
        kernel = ['"System","4","Services","0","9 K","Unknown","N/A","0:00:00","N/A"', '"Registry","88","Services","0","9 K","Unknown","NT AUTHORITY\\SYSTEM","0:00:00","N/A"']
        own = [] if self.names_no_process else [f'"python.exe","{os.getpid()}","Console","1","9 K","Running","PC\\owner","0:00:00","N/A"']
        theirs = [r'"python.exe","4321","Services","0","9 K","Unknown","NT SERVICE\ArtyBrain","0:00:00","N/A"'] if self.running or self.outlives_the_service else []
        return "\n".join([*kernel, *own, *theirs, *self.more_processes])

    def obey(self, words, given) -> tuple[int, str]:
        match words:
            case ("tasklist.exe", *_):
                return 0, self.processes()
            case ("sc.exe", "config", _, "start=", "disabled"):
                self.service["start"] = "disabled"
            case ("sc.exe", "query", _):
                if self.service is None:
                    return 1060, "The specified service does not exist"
                return 0, "        STATE              : 4  RUNNING\n" if self.running else "        STATE              : 1  STOPPED\n"
            case ("sc.exe", "qc", _) if self.service is None:
                return 1060, "The specified service does not exist"
            case ("sc.exe", "qc", _):
                return 0, f"        START_TYPE         : {'4   DISABLED' if self.service['start'] == 'disabled' else '2   AUTO_START'}\n"
            case ("sc.exe", "create", _, "binPath=", line, *_):
                if self.service is not None:
                    return 1073, "exists"
                self.service = {"line": line}
            case ("sc.exe", "config", _, "binPath=", line, "start=", start, *_):
                self.service.update(line=line, start=start)
            case ("sc.exe", "delete", _):
                self.service = None
            case ("sc.exe", "start", _):
                if self.running or self.service["start"] == "disabled":
                    return 1056, "already running or disabled"
                settings = json.loads((self.root / self.HOME / "service.json").read_text())
                self.running = self.started([self.service["line"]], settings["BRAIN_PORT"])
            case ("sc.exe", "stop", _):
                was, self.running = self.running, None
                return (0, "") if was else (1062, "not started")
            case ("sc.exe", "control", _, "200"):
                asked = json.loads((self.root / self.HOME / "question.json").read_text())
                self.wishes.append(asked)
                answer = self.answer_to_words(asked["words"]) if "words" in asked else {"account": self.account, "reads_its_own": True, "opened": self.can_read}
                if answer:
                    self.fill_in(json.dumps({**answer, "number": asked["number"]}))
            case (_, "-I", "-c", _):
                return (0, "") if self.has_zones else (1, "ZoneInfoNotFoundError")
        return 0, ""


def options(**given) -> SimpleNamespace:
    return SimpleNamespace(**{"port": None, "yes": True, "dry_run": False, "data": False, "names": [], "who": "machine", **given})


class OnAPretendSystem(unittest.TestCase):
    SERVICE = SYSTEM = None

    def setUp(self):
        self.fresh()

    def folder(self) -> Path:
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        return Path(made.name).resolve()

    def patch(self, target, name, value) -> None:
        patched = mock.patch.object(target, name, value, create=True)
        patched.start()
        self.addCleanup(patched.stop)

    def fresh(self) -> None:
        self.doCleanups()
        self.root, self.said = self.folder(), []
        for folder in ("Library/LaunchDaemons", "Program Files", "private/var/run", "Users/owner/Documents", "Users/Public"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "Users/owner/letter").write_text("dear diary")
        self.system = self.SYSTEM(self.root)
        self.typed = own_service.DELETE_WORDS
        self.patch(own_service, "is_port_free", lambda _: True)
        self.patch(own_service, "input", lambda _: self.typed)
        self.patch(own_service.sys, "stdin", SimpleNamespace(isatty=lambda: True))
        self.patch(self.SERVICE, "is_elevated", lambda _: True)
        for target, name in ((own_service.os, "replace"), (own_service.shutil, "rmtree")):
            self.patch(target, name, self.system.changing(getattr(target, name)))
        self.use(GOOD)
        self.prepare()

    def prepare(self) -> None:
        pass

    def use(self, brain: str) -> None:
        files = {**PROGRAM, "brain/brain.py": brain.encode()}
        clock = count(step=SECONDS_A_LOOK_TAKES)
        self.service = self.SERVICE(own_service.Copy(files, installer.release_name(files)), self.system.answers, self.root, self.system.run, self.said.append,
                                    "/opt/python/bin/python3", clock=SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None))

    def told(self) -> str:
        return "\n".join(map(str, self.said))

    def at(self, path: str) -> Path:
        return self.root / self.SERVICE.HOME / path

    def everything(self) -> dict:
        return {place.relative_to(self.root).as_posix(): place.read_bytes() if place.is_file() else "folder" for place in sorted(self.root.rglob("*"))}

    def chats(self) -> Path:
        return self.at("data/memory/chats")

    def with_chats(self) -> None:
        self.service.install(options())
        self.chats().write_text("mine")


class OnAPretendMac(OnAPretendSystem):
    SERVICE, SYSTEM = arty_mac.Mac, PretendMac

    def prepare(self) -> None:
        self.patch(arty_mac, "SANDBOX", "/bin/sh")
        self.patch(arty_mac, "owner_of", self.system.owner_of)
        self.patch(home_reach, "ask_the_router_who_it_is", lambda _: None)
        self.system.users.update({"/Users/owner": {"UniqueID": str(OWNER), "NFSHomeDirectory": str(self.root / "Users/owner")},
                                  "/Users/nobody": {"UniqueID": "-2", "NFSHomeDirectory": "/var/empty"},
                                  "/Users/_window": {"UniqueID": "88", "NFSHomeDirectory": str(self.root)},
                                  "/Users/root": {"UniqueID": "0", "NFSHomeDirectory": f"/var/gone {self.root}/gone"}})


class SameOnEverySystem:
    def test_a_look_prints_every_step_and_does_none(self):
        before = self.everything()
        self.service.install(options(dry_run=True))
        self.assertEqual(self.everything(), before)
        looked = [words for words in self.system.ran if not self.asked_only(words)]
        self.assertEqual(looked, [])
        steps = self.service.install_steps(8081)
        self.assertGreater(len(steps), 15)
        for step in steps:
            self.assertIn(step.told, self.told())
            self.assertIn(self.service.as_typed(step.words), self.told())
        self.assertIn("nothing was changed", self.told())

    def test_no_command_can_be_swapped_by_the_folder_or_the_path_of_the_caller(self):
        self.patch(own_service.os, "environ", {**os.environ, "PATH": "/planted", "PYTHONPATH": "/planted"})
        self.service.install(options())
        self.at("data/secrets/brain/setup-done.json").write_text("{}")
        for act in (self.service.check, self.service.setup, self.service.key):
            act(options())
        self.service.remove(options(data=True))
        self.assertGreater(len(self.system.ran), 30)
        self.assertEqual(self.system.unsafe, [])

    def asked_only(self, words) -> list:
        words = plain(words)
        return [words] if words[:3] in (("dscl", ".", "-read"), ("dscl", ".", "-list"), ("launchctl", "print-disabled", "system")) or words[:2] == ("sc.exe", "query") or "-c" in words else []

    def changed_beside_the_service(self, act) -> list:
        theirs, found = tuple(str(self.at(f"data/{name}")) for name in own_service.ACCOUNT_FOLDERS), []

        def told(event, places):
            if self.system.running and not self.system.is_acting:
                found.extend((event, place) for place in places if place.startswith(theirs))
        self.system.ran_beside_it.clear()
        with mock.patch.object(Watch, "told", staticmethod(told)):
            act(options())
        shown = tuple(self.service.shown(f"{self.SERVICE.DATA}/{name}") for name in own_service.ACCOUNT_FOLDERS)
        found += [words for words in self.system.ran_beside_it if plain(words)[0] in RIGHTS_COMMANDS and any(word.startswith(shown) for word in words)]
        return found + [words for words in self.system.ran_beside_it if any("setup_code" in word for word in words) and plain(words)[0] != "sudo"]

    def test_nothing_is_changed_where_the_service_can_change_things_while_it_runs(self):
        for name in ("install", "install", "key", "setup", "check", "status", "remove"):
            with self.subTest(name):
                self.assertEqual(self.changed_beside_the_service(getattr(self.service, name)), [])
        self.with_chats()
        self.system.setup_done().write_text("{}")
        self.assertEqual(self.changed_beside_the_service(self.service.setup), [])
        self.assertEqual(self.changed_beside_the_service(lambda given: self.service.remove(options(data=True))), [])

    def test_the_watch_over_changes_sees_one(self):
        self.with_chats()
        self.assertEqual(self.changed_beside_the_service(lambda _: self.chats().write_text("other")), [("open", str(self.chats()))])

    def test_the_brain_knows_the_command_for_later(self):
        shown = {"macOS": "sudo /Library/Arty/arty-install", "Windows": r'cmd /c "C:\Program Files\Arty\arty-install.cmd"'}
        self.assertEqual(self.service.environment(8081).get("ARTY_INSTALL_COMMAND"), shown[self.SERVICE.SYSTEM])

    def test_the_apps_name_the_command_that_shows_the_key(self):
        for page in ("apps/ios/js/setup.js", "apps/authorise/authorise.js"):
            with self.subTest(page):
                self.assertIn(json.dumps(f"{self.service.command_for_later()} key")[1:-1], (ROOT / page).read_text(encoding="utf-8"))

    def test_an_install_runs_and_shows_the_code(self):
        self.service.install(options(port=9000))
        self.assertTrue(self.system.answers(9000))
        self.assertIn(CODE_SHOWN, self.told())
        self.assertNotIn("step", self.service.record())
        self.service.status(options())
        self.assertIn("address: http://127.0.0.1:9000\nanswers: yes", self.told())

    def test_the_words_of_the_service_can_not_steer_the_terminal(self):
        self.with_chats()
        self.said.clear()
        with mock.patch.object(self.SERVICE, "run_setup_code", lambda *_: "Code: ü\x1b[2J\x9b1m\r\u202e\nnext"):
            self.service.key(options())
            self.service.setup(options())
        self.assertEqual([line for line in self.said if "Code" in line], ["Code: ü\\x1b[2J\\x9b1m\\r\\u202e\nnext"] * 2)

    def test_changing_settings_from_the_apps_takes_a_person_who_types_it(self):
        self.service.install(options())
        self.system.setup_done().unlink(missing_ok=True)
        with self.assertRaisesRegex(own_service.Failed, "Finish the setup pages first"):
            self.service.apps(options(switch="on"))
        self.with_chats()
        self.system.setup_done().write_text("{}")
        asked = []
        self.patch(self.SERVICE, "run_setup_code", lambda _, *words: asked.append(words) or "told")
        for typed, is_there in (("yes", True), ("allow it", False)):
            self.typed = typed
            with self.subTest(typed=typed, is_there=is_there), mock.patch.object(own_service.sys, "stdin", SimpleNamespace(isatty=lambda is_there=is_there: is_there)), \
                    self.assertRaisesRegex(own_service.Failed, "(?i)nothing was changed"):
                self.service.apps(options(switch="on"))
        self.assertEqual(asked, [])
        self.typed = "allow it"
        for switch in ("on", "off", None):
            self.service.apps(options(switch=switch))
        self.assertEqual(asked, [("apps", "on", "agreed"), ("apps", "off"), ("apps",)])
        self.patch(own_service, "input", mock.Mock(side_effect=EOFError))
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.apps(options(switch="on"))
        self.service.remember(step=own_service.INSTALLING)
        for switch in ("on", "off"):
            with self.subTest(switch), self.assertRaisesRegex(own_service.Failed, "was cut off"):
                self.service.apps(options(switch=switch))
        self.assertEqual(len(asked), 3)

    def test_an_update_keeps_the_data_the_port_and_the_account(self):
        self.service.install(options(port=9000))
        self.chats().write_text("mine")
        account = self.account()
        self.use(NEWER)
        self.service.install(options())
        self.assertEqual(self.system.running["code"], NEWER.encode())
        self.assertTrue(self.system.answers(9000))
        self.assertEqual((self.chats().read_text(), self.account()), ("mine", account))
        self.use("third = 1\n")
        self.service.install(options())
        self.assertLessEqual(len(list(self.at("releases").iterdir())), 2)

    def test_a_version_that_does_not_answer_is_taken_back(self):
        self.with_chats()
        self.use(BROKEN)
        with self.assertRaisesRegex(own_service.Failed, "the version from before runs again"):
            self.service.install(options(port=9001))
        self.assertTrue(self.system.answers(8081))
        self.assertNotIn("step", self.service.record())
        self.assertEqual(self.service.record()["port"], 8081)

    def test_a_first_version_that_does_not_answer_says_so(self):
        self.use(BROKEN)
        with self.assertRaisesRegex(own_service.Failed, "does not answer on port 8081"):
            self.service.install(options())
        self.use(GOOD)
        self.service.install(options())
        self.assertTrue(self.system.answers(8081))

    def test_an_install_that_was_cut_is_finished_and_a_removal_too(self):
        for name, prepare, act in (("install", lambda: None, lambda: self.service.install(options())),
                                   ("update", lambda: (self.with_chats(), self.use(NEWER)), lambda: self.service.install(options())),
                                   ("remove", self.with_chats, lambda: self.service.remove(options(data=True)))):
            for cut_after in range(200):
                self.fresh()
                prepare()
                self.system.cut_after(cut_after)
                is_cut = False
                try:
                    act()
                except Cut:
                    is_cut = True
                self.system.cut_after(None)
                with self.subTest(name, cut_after=cut_after):
                    if name != "remove":
                        act()
                        self.assertTrue(self.system.answers(8081))
                        self.assertNotIn("step", self.service.record())
                    if self.service.record():
                        self.service.remove(options(data=True))
                    self.check_nothing_is_left()
                if not is_cut:
                    self.assertGreater(cut_after, 10)
                    break
            else:
                self.fail(f"{name} never came to its end")

    def test_a_removal_keeps_the_data_and_an_install_finds_it(self):
        self.with_chats()
        account = self.account()
        self.service.remove(options())
        self.assertIsNone(self.system.running)
        self.assertFalse(self.at("releases").exists())
        self.assertEqual({name: kept for name, kept in self.service.record().items() if name != "account"},
                         {"version": 1, "system": self.SERVICE.SYSTEM, "written": {}, "copied": {}})
        self.assertEqual(self.chats().read_text(), "mine")
        self.assertIn("Your data is still in", self.told())
        self.service.install(options())
        self.assertEqual((self.chats().read_text(), self.account()), ("mine", account))
        self.assertTrue(self.system.answers(8081))

    def test_the_data_goes_only_after_the_exact_words(self):
        self.with_chats()
        before = self.everything()
        self.typed = "yes"
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.remove(options(data=True))
        self.assertEqual(self.everything(), before)
        self.assertTrue(self.system.running)
        self.typed = own_service.DELETE_WORDS
        self.service.remove(options(data=True))
        self.check_nothing_is_left()

    def test_without_a_terminal_only_a_question_that_yes_answers_names_it(self):
        self.with_chats()
        self.patch(own_service.sys, "stdin", SimpleNamespace(isatty=lambda: False))
        with self.assertRaisesRegex(own_service.Failed, "again with --yes"):
            self.service.remove(options(yes=False))
        with self.assertRaisesRegex(own_service.Failed, "in a terminal") as refused:
            self.service.remove(options(data=True))
        self.assertNotIn("with --yes", str(refused.exception))
        self.assertEqual(self.chats().read_text(), "mine")

    def test_the_data_can_go_after_the_program(self):
        self.with_chats()
        self.service.remove(options())
        self.service.remove(options(data=True))
        self.check_nothing_is_left()

    def test_a_removal_can_be_looked_at_first(self):
        self.with_chats()
        before = self.everything()
        self.service.remove(options(data=True, dry_run=True))
        self.assertEqual(self.everything(), before)
        self.assertIn("DELETE", self.told())
        self.assertTrue(self.system.running)

    def test_a_removal_that_stops_half_way_says_what_is_stopped_and_what_starts_it_again(self):
        broken, installer_there = PermissionError(13, "Access is denied"), {"Windows": r"py install\arty_install.py", "macOS": "sudo ./install/install.sh"}[self.SERVICE.SYSTEM]
        for part, error, command in (("wait_until_stopped", KeyboardInterrupt(), self.service.command_for_later()), ("wait_until_stopped", own_service.Failed("it runs"), self.service.command_for_later()),
                                     ("take_program_away", broken, installer_there)):
            for has_data_to_go in (False, True):
                with self.subTest(part, error=error, data=has_data_to_go):
                    self.fresh()
                    self.with_chats()
                    self.patch(self.service, part, mock.Mock(side_effect=error))
                    with self.assertRaises(type(error)):
                        self.service.remove(options(data=has_data_to_go))
                    self.assertRegex(self.told(), "The removal is not finished: the service .* is stopped")
                    self.assertIn(f"To start Arty again: {command}", self.told())
                    self.use(GOOD)
                    self.service.install(options())
                    self.assertTrue(self.system.answers(8081))

    def test_a_removal_that_fails_before_it_stops_anything_names_no_command(self):
        self.with_chats()
        self.patch(self.service, "remember", mock.Mock(side_effect=OSError(28, "No space left on device")))
        with self.assertRaises(OSError):
            self.service.remove(options())
        self.assertTrue(self.system.running)
        self.assertNotIn("To start Arty again", self.told())

    def test_a_system_that_can_not_be_asked_at_the_end_does_not_hide_why_a_removal_stopped(self):
        self.with_chats()

        def fail(_):
            self.service.run = mock.Mock(side_effect=FileNotFoundError(2, "No such file or directory"))
            raise PermissionError(13, "Access is denied")
        self.patch(self.service, "take_program_away", fail)
        with self.assertRaisesRegex(PermissionError, "Access is denied"):
            self.service.remove(options())
        self.assertIn("The removal is not finished: the system did not tell if the service still runs. To start Arty again: ", self.told())

    def test_empty_folders_that_a_full_removal_could_not_delete_do_not_block_a_new_install(self):
        self.with_chats()
        real = own_service.Path.rmdir

        def rmdir(place):
            if place.name == "releases":
                raise PermissionError(13, "used by another process")
            return real(place)
        with mock.patch.object(own_service.Path, "rmdir", rmdir):
            self.service.remove(options(data=True))
        self.assertEqual([place.name for place in self.at("").rglob("*")], ["releases"])
        self.service.install(options())
        self.assertTrue(self.system.answers(8081))

    def test_a_link_in_a_folder_from_before_is_never_taken_for_an_empty_one(self):
        outside = self.folder()
        self.at("releases").mkdir(parents=True)
        self.at("releases/far").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("was not made by this installer", self.told())

    def test_a_look_at_a_removal_names_what_would_stop_it(self):
        self.with_chats()
        disk = self.at("data/memory/disk")
        disk.mkdir()
        self.patch(own_service.os.path, "ismount", lambda place: str(place) == str(disk))
        before = self.everything()
        self.service.remove(options(dry_run=True))
        self.assertNotIn(str(disk), self.told())
        self.service.remove(options(data=True, dry_run=True))
        self.assertIn(str(disk), self.told())
        self.assertIn("It can't go ahead", self.told())
        self.assertIn("nothing was changed", self.told())
        self.assertEqual(self.everything(), before)
        self.assertTrue(self.system.running)

    def test_what_was_there_before_is_never_taken_over(self):
        self.at("mine").parent.mkdir(parents=True)
        self.at("mine").write_text("mine")
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("was not made by this installer", self.told())
        with self.assertRaisesRegex(own_service.Failed, "was not installed here"):
            self.service.remove(options(data=True))
        self.assertEqual(self.at("mine").read_text(), "mine")

    def test_a_file_that_somebody_changed_is_not_overwritten_and_is_kept_by_a_removal(self):
        self.with_chats()
        changed = self.root / self.SERVICE.COMMAND
        changed.write_text("theirs")
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        with self.assertRaisesRegex(own_service.Failed, "not what this installer wrote"):
            self.service.check(options())
        self.service.remove(options(data=True))
        self.assertEqual(changed.with_name(f"{changed.name}.changed").read_text(), "theirs")
        self.assertIn("was changed by somebody", self.told())
        self.assertIn("because this installer did not make what is still in it", self.told())

    def test_a_file_that_somebody_put_with_the_program_stays_and_is_named(self):
        self.with_chats()
        theirs = self.at("releases") / self.system.running["release"] / "brain/theirs"
        theirs.write_text("theirs")
        self.service.remove(options(data=True))
        self.assertEqual(theirs.read_text(), "theirs")
        self.assertIn("Left alone", self.told())
        self.assertEqual(list(self.service.record()["copied"]), [theirs.parents[1].name])

    def test_a_link_in_the_place_of_the_data_stops_an_install_and_a_removal(self):
        self.with_chats()
        (self.at("data/memory")).rename(self.root / "disk")
        (self.at("data/memory")).symlink_to(self.root / "disk", target_is_directory=True)
        before = self.everything()
        for act in (lambda: self.service.install(options()), lambda: self.service.remove(options(data=True))):
            with self.assertRaises(own_service.Failed):
                act()
            self.assertIn("is a link now", self.told())
        self.assertEqual(self.everything(), before)
        self.assertEqual((self.root / "disk/chats").read_text(), "mine")

    def when_it_stops(self, change) -> None:
        real, is_done = self.system.obey, []

        def obey(words, given):
            said = real(words, given)
            if ("bootout" in words or "stop" in words) and not is_done:
                is_done.append(change())
            return said
        self.system.obey = obey

    def test_a_file_that_changes_during_the_run_is_not_overwritten(self):
        self.with_chats()
        changed = self.root / self.SERVICE.COMMAND
        self.when_it_stops(lambda: changed.write_text("theirs"))
        with self.assertRaisesRegex(own_service.Failed, "not what this installer wrote"):
            self.service.install(options())
        self.assertEqual(changed.read_text(), "theirs")

    def test_a_folder_that_becomes_a_link_during_the_run_is_not_followed(self):
        self.with_chats()
        outside = self.folder()

        def swap(real=self.service.put_release):
            real()
            self.at("data/memory").rename(self.root / "moved")
            self.at("data/memory").symlink_to(outside, target_is_directory=True)
        self.service.put_release = swap
        with self.assertRaisesRegex(own_service.Failed, "memory is a link now"):
            self.service.install(options())

    def rights_given(self) -> list[tuple[str, ...]]:
        return [words for words in self.system.ran if plain(words)[0] in RIGHTS_COMMANDS]

    def becomes_a_link(self, name: str) -> Path:
        outside = self.folder()
        self.at(f"data/{name}").rename(outside / "moved")
        self.at(f"data/{name}").symlink_to(outside, target_is_directory=True)
        return outside

    def test_a_folder_that_becomes_a_link_while_the_service_stops_gets_no_rights(self):
        acts = {"update": lambda: self.service.install(options()), "setup": lambda: self.service.setup(options()),
                "remove": lambda: self.service.remove(options(data=True))}
        for name, act in acts.items():
            with self.subTest(name):
                self.fresh()
                self.with_chats()
                self.at("data/secrets/brain/setup-done.json").write_text("{}")
                self.system.ran.clear()
                self.when_it_stops(lambda: self.becomes_a_link("brain/shares"))
                with self.assertRaises(own_service.Failed) as refused:
                    act()
                self.assertIn("shares is a link now", f"{refused.exception} {self.told()}")
                self.assertEqual([words for words in self.rights_given() if words[1] != r"C:\Program Files\Arty\data\answer.json"], [])
                self.assertIsNone(self.system.running)
                self.assertEqual(self.chats().read_text(), "mine")

    def test_a_version_that_plants_a_link_is_not_taken_back_over_it(self):
        self.with_chats()
        self.use(BROKEN)
        stops = []

        def obey(words, given, real=self.system.obey):
            said = real(words, given)
            stops.extend([words] if words[:2] == ("sc.exe", "stop") or words[1:] == ("bootout", arty_mac.SERVICE) else [])
            if len(stops) == 2 and not self.at("data/memory").is_symlink():
                self.becomes_a_link("memory")
                self.system.ran.clear()
            return said
        self.system.obey = obey
        with self.assertRaisesRegex(own_service.Failed, "memory is a link now"):
            self.service.install(options())
        self.assertEqual(self.rights_given(), [])

    def test_every_change_of_rights_looks_for_a_link_right_before_it(self):
        self.with_chats()
        self.system.ran.clear()
        self.service.install(options())
        many = len(self.rights_given())
        self.assertGreater(many, 3)
        for after in range(1, many):
            with self.subTest(after=after):
                self.fresh()
                self.with_chats()
                self.system.ran.clear()

                def obey(words, given, real=self.system.obey, after=after):
                    said = real(words, given)
                    if len(self.rights_given()) == after and not self.at("data/memory").is_symlink():
                        self.becomes_a_link("memory")
                    return said
                self.system.obey = obey
                with contextlib.suppress(own_service.Failed):
                    self.service.install(options())
                self.assertTrue(self.at("data/memory").is_symlink())
                self.assertEqual([words for words in self.rights_given()[after:] if any(word.endswith("memory") for word in words)], [])

    def test_the_service_is_stopped_before_the_first_change(self):
        self.with_chats()
        self.system.ran.clear()
        self.service.install(options())
        stopped = next(number for number, words in enumerate(self.system.ran) if {"stop", "bootout"} & set(words))
        looked = next(number for number, words in enumerate(self.system.ran) if plain(words)[0] in ("tasklist.exe", "ps"))
        self.assertLess(stopped, looked)
        self.assertLess(looked, self.system.ran.index(self.rights_given()[0]))

    def move_out(self, place: Path) -> Path:
        outside = self.folder() / place.name
        place.rename(outside)
        place.symlink_to(outside, target_is_directory=outside.is_dir())
        return outside

    def test_a_link_in_the_place_of_a_file_is_not_trusted_even_with_the_same_words(self):
        for path, told in ((f"{self.SERVICE.HOME}/install.json", "can't be read or trusted"), (self.SERVICE.COMMAND, "nothing was changed")):
            with self.subTest(path):
                self.fresh()
                self.with_chats()
                self.move_out(self.root / path)
                with self.assertRaisesRegex(own_service.Failed, told):
                    self.service.install(options())

    def test_a_link_in_the_place_of_the_whole_folder_is_somebody_elses(self):
        outside = self.folder()
        self.at("").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("was not made by this installer", self.told())
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_removal_of_the_program_never_goes_through_a_link(self):
        for path in ("releases", "releases/{release}", "releases/{release}/brain"):
            with self.subTest(path):
                self.fresh()
                self.with_chats()
                outside = self.move_out(self.at(path.format(release=self.system.running["release"])))
                (outside / "empty").mkdir()
                before = sorted(outside.rglob("*"))
                self.service.remove(options())
                self.assertEqual(sorted(outside.rglob("*")), before)
                self.assertIn("Left alone", self.told())
                self.assertEqual("is a link now" in self.told(), not path.endswith("brain"))

    def test_no_folder_is_made_behind_a_link(self):
        outside = self.folder()

        def swap(real=self.service.put_release):
            real()
            self.at("data").mkdir()
            self.at("data/brain").symlink_to(outside, target_is_directory=True)
        self.service.put_release = swap
        with self.assertRaisesRegex(own_service.Failed, "brain is a link now"):
            self.service.install(options())
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_link_to_a_disk_is_not_taken_for_the_disk(self):
        self.at("").mkdir()
        self.at("disk").symlink_to(self.folder(), target_is_directory=True)
        self.patch(own_service.os.path, "ismount", lambda _: True)
        self.at("file").write_text("")
        self.assertEqual([own_service.is_a_mount(self.at(name)) for name in ("", "disk", "file")], [True, False, False])

    def test_a_mounted_disk_in_the_data_stops_its_deletion(self):
        self.with_chats()
        disk = self.at("data/memory/disk")
        disk.mkdir()
        self.patch(own_service.os.path, "ismount", lambda place: str(place) == str(disk))
        with self.assertRaisesRegex(own_service.Failed, "no data was deleted"):
            self.service.remove(options(data=True))
        self.assertIn(str(disk), self.told())
        self.assertTrue(self.system.running)

    def test_what_comes_into_the_data_after_the_question_stops_its_deletion(self):
        self.with_chats()
        disk = self.at("data/memory/disk")
        self.patch(own_service.os.path, "ismount", lambda place: str(place) == str(disk))
        self.when_it_stops(disk.mkdir)
        with self.assertRaisesRegex(own_service.Failed, "no data was deleted"):
            self.service.remove(options(data=True))
        self.assertEqual(self.chats().read_text(), "mine")

    def test_an_update_that_was_cut_still_knows_the_way_back(self):
        self.with_chats()
        self.use(BROKEN)
        self.when_it_stops(lambda: self.system.cut_after(0))
        with self.assertRaises(Cut):
            self.service.install(options())
        self.system.cut_after(None)
        with self.assertRaisesRegex(own_service.Failed, "the version from before runs again"):
            self.service.install(options())
        self.assertEqual(self.system.running["code"], GOOD.encode())

    def test_the_check_tries_every_home_and_fails_when_one_opens(self):
        self.service.install(options())
        self.service.check(options())
        self.assertIn(f"{self.root / 'Users/owner'}: can't be read (3 places tried)", self.told())
        self.system.can_read = [str(self.root / "Users/owner/letter")]
        with self.assertRaisesRegex(own_service.Failed, "can read .*letter"):
            self.service.check(options())

    def test_the_check_says_how_many_homes_and_fails_with_none(self):
        self.service.install(options())
        self.service.check(options())
        self.assertIn("tried 1 home folder", self.told())
        self.patch(self.SERVICE, "homes", lambda _: [])
        with self.assertRaisesRegex(own_service.Failed, "nothing is proven"):
            self.service.check(options())

    def test_a_home_in_another_place_is_tried(self):
        far = self.folder() / "home of owner"
        far.mkdir()
        self.live_at(far)
        self.service.install(options())
        self.service.check(options())
        self.assertIn(f"{far}: can't be read", self.told())
        self.system.can_read = [str(far)]
        with self.assertRaisesRegex(own_service.Failed, "can read .*home of owner"):
            self.service.check(options())

    def test_the_check_needs_a_running_service(self):
        self.service.install(options())
        self.system.running = None
        with self.assertRaisesRegex(own_service.Failed, "does not run"):
            self.service.check(options())

    def test_a_record_that_can_not_be_trusted_stops_everything(self):
        self.service.install(options())
        good = json.loads(self.at("install.json").read_text())
        for wrong in ("[]", "{", *(json.dumps({**good, **change}) for change in (
                {"version": 2}, {"release": "../x"}, {"written": {"../x": []}}, {"written": {"/etc/passwd": []}}, {"copied": {"x": []}},
                {"copied": {"a" * 16: ["../../x"]}}, {"account": True}, {"system": "other"},
                {"before": 5}, {"before": {"port": 8081}}, {"release": 5}, {"port": "8081"}, {"account": -1}, {"written": {"x": "5"}}, {"written": {"x": [5]}},
                {"copied": {"a" * 16: 5}}, {"copied": {"a" * 16: [5]}}))):
            with self.subTest(wrong[:60]):
                self.at("install.json").write_text(wrong)
                before = self.everything()
                for act in (self.service.install, self.service.remove, self.service.check):
                    with self.assertRaisesRegex(own_service.Failed, "can't be read or trusted"):
                        act(options())
                self.assertEqual(self.everything(), before)
                self.assertTrue(self.system.running)

    def test_a_command_that_fails_stops_it_and_the_next_run_finishes(self):
        self.service.install(options())
        self.service.remove(options(data=True))
        for failing in [step.words for step in self.service.install_steps(8081) if step.words and not step.may_fail]:
            with self.subTest(failing[:4]):
                self.fresh()
                self.system.refuses = lambda words, failing=failing: tuple(words) == failing
                with self.assertRaisesRegex(own_service.Failed, "refused"):
                    self.service.install(options())
                self.system.refuses = lambda words: False
                self.service.install(options())
                self.assertTrue(self.system.answers(8081))

    def test_setup_and_key_go_through_the_account_of_the_service(self):
        self.service.install(options())
        self.said.clear()
        self.at("data/secrets/brain/setup-done.json").write_text("{}")
        self.service.setup(options())
        self.assertIn(CODE_SHOWN, self.told())
        self.assertEqual(self.system.codes_asked[-1], "again")
        self.assertFalse(self.system.setup_done().exists())
        self.assertTrue(self.system.running["is_setting_up"])
        self.service.key(options())
        self.assertEqual(self.system.codes_asked[-1], "key")
        self.assertTrue(self.system.answers(8081))

    def test_a_code_that_can_not_be_made_leaves_arty_running_as_it_was(self):
        self.with_chats()
        self.system.setup_done().write_text("{}")
        self.service.install(options())
        self.system.has_room = False
        before = self.system.running
        with self.assertRaisesRegex(own_service.Failed, "Run the installer again"):
            self.service.setup(options())
        self.assertIs(self.system.running, before)
        self.assertTrue(self.system.setup_done().exists())

    def test_a_setup_that_fails_after_the_code_says_what_to_run_and_shows_no_code(self):
        start = {"Windows": ("sc.exe", "start"), "macOS": ("launchctl", "bootstrap")}[self.SERVICE.SYSTEM]
        for name, breaks in (("start", {"refuses": lambda words: plain(words)[:2] == start}), ("answer", {"answers": lambda _: False})):
            with self.subTest(name):
                self.fresh()
                self.with_chats()
                self.system.setup_done().write_text("{}")
                self.said.clear()
                for part, broken in breaks.items():
                    self.patch(self.service if part == "answers" else self.system, part, broken)
                with self.assertRaisesRegex(own_service.Failed, "Run the installer again"):
                    self.service.setup(options())
                self.assertNotIn(CODE_SHOWN, self.told())
                self.system.refuses = lambda words: False
                self.use(GOOD)
                self.service.install(options())
                self.assertTrue(self.system.running["is_setting_up"])
                self.assertIn(CODE_SHOWN, self.told())

    def test_a_setup_that_is_broken_off_says_what_to_run_too(self):
        for broken in (KeyboardInterrupt(), PermissionError(13, "Access is denied")):
            with self.subTest(broken):
                self.fresh()
                self.with_chats()
                self.system.setup_done().write_text("{}")
                self.patch(self.service, "wait_until_stopped", mock.Mock(side_effect=broken))
                with self.assertRaisesRegex(own_service.Failed, "Run the installer again"):
                    self.service.setup(options())

    def test_a_code_is_never_shown_for_pages_that_are_not_open(self):
        self.with_chats()
        self.system.setup_done().write_text("{}")
        self.service.install(options())
        self.assertFalse(self.system.running["is_setting_up"])
        self.system.setup_done().unlink()
        self.service.setup(options())
        self.assertTrue(self.system.running["is_setting_up"])

    def test_rights_are_never_given_to_a_place_that_is_a_link(self):
        for at, step in enumerate(self.service.install_steps(8081)):
            if not step.words or plain(step.words)[0] not in RIGHTS_COMMANDS:
                continue
            places = [path for path in (*self.service.our_folders(), getattr(self.SERVICE, "LOG", "")) if path and self.service.shown(path) in step.words]
            self.assertTrue(places, step.told)
            for path in places:
                with self.subTest(step.told, path=path):
                    self.fresh()
                    self.service.install(options())
                    self.move_out(self.root / path)
                    self.system.ran.clear()
                    with self.assertRaisesRegex(own_service.Failed, "is a link now"):
                        self.service.carry_out([step])
                    self.assertEqual(self.system.ran, [])

    def test_only_a_yes_of_somebody_who_is_there_goes_ahead(self):
        acts = {"install": self.service.install, "setup": self.service.setup, "remove": self.service.remove}
        self.with_chats()
        self.system.setup_done().write_text("{}")
        before = self.everything()
        for name in acts:
            for is_there, told in ((True, "nothing was changed"), (False, "nobody is there")):
                with self.subTest(name, is_there=is_there):
                    self.typed = "no"
                    self.patch(own_service.sys, "stdin", SimpleNamespace(isatty=lambda is_there=is_there: is_there))
                    with self.assertRaisesRegex(own_service.Failed, told):
                        getattr(self.service, name)(options(yes=False))
                    self.assertEqual(self.everything(), before)
                    self.assertTrue(self.system.running)

    def test_every_command_needs_an_install_the_rights_and_the_right_system(self):
        names = ("setup", "key", "status", "check")
        for name in names:
            with self.subTest(name), self.assertRaisesRegex(own_service.Failed, "was not installed here"):
                getattr(self.service, name)(options())
        self.service.install(options())
        self.patch(self.SERVICE, "is_elevated", lambda _: False)
        for name in names:
            with self.subTest(name), self.assertRaisesRegex(own_service.Failed, self.SERVICE.INSTALL_COMMAND):
                getattr(self.service, name)(options())
        self.service.is_here = False
        self.system.ran.clear()
        for name in (*names, "install", "remove"):
            with self.subTest(name), self.assertRaisesRegex(own_service.Failed, "only --dry-run works here"):
                getattr(self.service, name)(options())
        self.assertEqual(self.system.ran, [])

    def test_too_little_disk_or_an_old_python_stops_it(self):
        self.patch(own_service.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
        self.patch(self.SERVICE, "OLDEST_PYTHON", (99, 1))
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("MB of free disk is needed", self.told())
        self.assertIn("Python 99.1 or newer is needed", self.told())

    def test_a_file_in_the_place_of_the_whole_folder_is_somebody_elses(self):
        self.at("").write_text("theirs")
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertEqual(self.at("").read_text(), "theirs")

    def test_a_folder_in_the_place_of_a_file_is_not_what_was_written(self):
        self.with_chats()
        command = self.root / self.SERVICE.COMMAND
        command.unlink()
        command.mkdir()
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("is not what this installer wrote", self.told())

    def test_a_link_beside_a_file_is_not_written_through(self):
        self.with_chats()
        outside = self.folder() / "theirs"
        outside.write_text("theirs")
        own_service.beside(self.at("install.json")).symlink_to(outside)
        self.service.replace(f"{self.SERVICE.HOME}/install.json", "ours")
        self.assertEqual(self.at("install.json").read_text(), "ours")
        self.assertEqual(outside.read_text(), "theirs")

    def test_a_link_above_the_folder_of_arty_is_not_its_business(self):
        self.move_out(self.root / PurePosixPath(self.SERVICE.HOME).parts[0])
        self.service.install(options())
        self.assertTrue(self.system.answers(8081))

    def test_an_update_leaves_what_is_the_same_and_its_own_port_alone(self):
        self.with_chats()
        self.patch(own_service, "is_port_free", lambda _: False)
        place = self.at("releases") / self.system.running["release"] / "brain/brain.py"
        before = place.stat()
        self.service.install(options())
        self.assertEqual((place.stat().st_ino, place.stat().st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertEqual({len(marks) for marks in self.service.record()["written"].values()}, {1})

    def test_a_damaged_program_file_is_put_right(self):
        self.with_chats()
        place = self.at("releases") / self.system.running["release"] / "brain/brain.py"
        place.write_text("damaged")
        self.service.install(options())
        self.assertEqual(place.read_text(), GOOD)

    def test_a_port_that_does_not_answer_is_taken_back_with_the_same_version(self):
        self.with_chats()
        self.service.answers = lambda port: port == 8081 and self.system.answers(port)
        with self.assertRaisesRegex(own_service.Failed, "the version from before runs again"):
            self.service.install(options(port=9001))
        self.assertTrue(self.system.answers(8081))

    def test_data_that_is_gone_already_does_not_stop_a_removal(self):
        self.with_chats()
        shutil.rmtree(self.at("data"))
        self.service.remove(options(data=True))
        self.check_nothing_is_left()

    def test_a_second_changed_file_does_not_take_the_place_of_the_first(self):
        self.with_chats()
        changed = self.root / self.SERVICE.COMMAND
        changed.with_name(f"{changed.name}.changed").write_text("first")
        changed.write_text("second")
        self.service.remove(options())
        self.assertEqual([changed.with_name(f"{changed.name}.changed{ending}").read_text() for ending in ("", "-2")], ["first", "second"])

    def test_a_port_is_free_only_when_nobody_listens_there(self):
        with socket.create_server(("127.0.0.1", 0)) as taken:
            port = taken.getsockname()[1]
            self.assertFalse(IS_PORT_FREE(port))
        self.assertTrue(IS_PORT_FREE(port))

    def test_a_taken_port_and_missing_rights_stop_it(self):
        self.patch(own_service, "is_port_free", lambda _: False)
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("port 8081 is taken", self.told())
        self.patch(self.SERVICE, "is_elevated", lambda _: False)
        with self.assertRaisesRegex(own_service.Failed, self.SERVICE.INSTALL_COMMAND):
            self.service.remove(options())
