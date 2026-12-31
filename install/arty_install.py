#!/usr/bin/python3 -IB
import argparse
import contextlib
import hashlib
import itertools
import json
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "brain"), str(SOURCE / "install")]

import behind_links  # noqa: E402
import home_check  # noqa: E402
import machine_look  # noqa: E402
import setup_code  # noqa: E402
import setup_parts  # noqa: E402
import system_tools  # noqa: E402

from own_service import Copy, Failed  # noqa: E402

ACCOUNT, ACCOUNT_NOTE = "arty", "Arty brain made by arty-install"
NO_LOGIN = "/usr/sbin/nologin"
NO_LOGIN_SHELLS = frozenset({NO_LOGIN, "/sbin/nologin", "/bin/false", "/usr/bin/false"})
PYTHON, ENV, RUNUSER = "/usr/bin/python3", "/usr/bin/env", "/usr/sbin/runuser"
UNIT = "brain.service"
UNIT_FILE = f"etc/systemd/system/{UNIT}"
DROP_INS = f"{UNIT_FILE}.d"
KEPT_UNIT_FILE = f"{UNIT_FILE}.changed"
START_LINK = f"etc/systemd/system/multi-user.target.wants/{UNIT}"
LOCKS_DROP_IN, START_DROP_IN, REACH_DROP_IN = "90-own-account.conf", "95-easy-install.conf", "96-reach.conf"
PROGRAMS = "opt/arty"
RELEASES, CURRENT = f"{PROGRAMS}/releases", f"{PROGRAMS}/current"
MACHINE_NOTE = f"{PROGRAMS}/machine.json"
RECORD, RECORD_VERSION = "opt/arty-install.json", 1
EARLIER_NOTE, EARLIER_MARK = f"{PROGRAMS}/install.json", "srv/ai/.arty-easy-install"
LOCK = "run/arty-install.lock"
COMMAND_LINK = "usr/local/sbin/arty-install"
PROBE, READ_BY_THE_ACCOUNT = f"{CURRENT}/install/home_probe.py", "srv/ai/memory"
NO_PROCESS = "0"
DATA = "srv/ai"
DATA_FOLDERS = ("srv/ai/brain", "srv/ai/memory", "srv/ai/secrets")
CACHE, RUNTIME = "var/cache/arty", "run/arty"
SYSTEMD_RUNS = "run/systemd/system"
OTHER_UNIT_PLACES = (SYSTEMD_RUNS, "usr/lib/systemd/system", "usr/local/lib/systemd/system")
FOLDER, FILE, LINK = "folder", "file", "link"
ROOT_OWNER = 0
SERVICE_PATH = f"/usr/local/sbin:/usr/local/bin:{system_tools.SYSTEM_PATH}"
IS_LINUX = sys.platform == "linux"
MACOS, WINDOWS = "macos", "windows"
OTHER_SYSTEMS = {"darwin": MACOS, "win32": WINDOWS}
MOUNT_LIST, MOUNT_PLACE_FIELD = Path("/proc/self/mountinfo"), 4
PROCESSES, ACCOUNTS_OF_A_PROCESS = Path("/proc"), re.compile(r"^Uid:(.*)$", re.MULTILINE)
STOPPED = frozenset({"inactive", "failed"})
MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")
COPYING, STARTING, GOING_BACK = "copying the program files", "starting the new version", "putting the version from before back"
REACHING, REOPENING, REMOVING = "changing who can reach Arty", "opening the setup pages again", "removing Arty"
SETUP_DONE = "srv/ai/secrets/brain/setup-done.json"
HUB_KEYS, BRAIN_KEYS = "srv/ai/secrets/mcpo.env", "srv/ai/secrets/brain.env"
APP_KEY = "ARTY_API_KEY"
KEYS = ((HUB_KEYS, "MCPO_API_KEY", ""), (BRAIN_KEYS, "BRAIN_API_KEY", ""), (BRAIN_KEYS, APP_KEY, "sk-arty-"))
KEY_BYTES = 24
COPIED = ("brain/*.py", "brain/system-prompt.md", "brain/safety-prompt.md", "brain/persona.example.md", "brain/brain.json",
          "brain/fail_case_seeds.json", "brain/crisis-examples.txt", "mcp/*.py", "apps/authorise/*.*", "apps/start/*.*", "install/*.py",
          "services/brain.service", "services/own-account/brain.service.conf", "LICENSE", "NOTICE")
LEFT_OUT = re.compile(r"(?:^|/)(?:tests|__pycache__|node_modules)/|(?:^|/)test_[^/]*\.py$|(?:^|/)\.")
RELEASE_NAME_CHARS = 16
RELEASE_NAME = re.compile(rf"[0-9a-f]{{{RELEASE_NAME_CHARS}}}")
RELEASES_KEPT = 2
FAMILIES = {"debian": setup_parts.DEBIAN, "ubuntu": setup_parts.DEBIAN, "fedora": setup_parts.FEDORA}
OLDEST_PYTHON = (3, 12)
LEAST_MEMORY_MB, LEAST_DISK_MB, LEAST_PROGRAM_DISK_MB = 2048, 1024, 100
USUAL_PORT = 8081
FIRST_FREE_PORT, LAST_PORT = 1024, 65535
SECONDS_TO_ANSWER, ANSWER_SECONDS = 90, 5
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SECONDS_BETWEEN_LOOKS = 1.0
THIS_MACHINE = "127.0.0.1"
FIRST_ORDINARY_ACCOUNT, NOBODY = 1000, 65534
NUMBER_FIELD, HOME_FIELD = 2, 5
ACCOUNT_CHANGES = frozenset({"useradd", "userdel", "groupdel"})
POWERS = ("CapPrm", "CapEff", "CapAmb")
MACHINE_ONLY, HOME = "machine", "home"
DELETE_WORDS, STRANGER_WORDS = "delete my data", "delete these too"
PLAIN = {"LC_ALL": "C"}
DNF_SIZE = re.compile(r"(?:After this operation,|Installed size:)\s*([\d.,]+\s*[kKMG]i?B?)", re.IGNORECASE)
APT_PACKAGE = re.compile(r"^Inst (\S+)", re.MULTILINE)
APT_SIZE = re.compile(r"^Installed-Size: (\d+)", re.MULTILINE)
KIB_PER_MB = 1024
SIZE_NOT_KNOWN = "not known without asking the network, which happens only after your yes"
START_TEXT = """[Service]
Environment=BRAIN_HOST=127.0.0.1
Environment=BRAIN_PORT={port}
Environment=DOCS_LIBRARY_URL=
Environment=PYTHONUNBUFFERED=1
ExecStart=
ExecStart={python} /{current}/brain/easy_start.py
KillMode=mixed
TimeoutStopSec=40
"""
REACH_TEXT = "[Service]\nEnvironment=BRAIN_HOST=0.0.0.0\n"
REACH_WARNING = ("Every device on your network will be able to reach Arty over plain http. Each request still needs a key, but anyone on the way "
                 "can read it. The setup pages stay on this machine.")
FROM_BEFORE = ("an earlier version of this installer made {what}, and it kept no list of what it made. All of it was left as it is and your data is safe "
               "where it is. {own_command}To move to this version, follow \"From an Earlier Version\" in docs/easy-install.md")
OWN_COMMAND = "Its own command still changes and removes it: sudo arty-install. "


@dataclass(frozen=True)
class Folder:
    path: str
    mode: int
    owner: str = "root"
    group: str = "root"


FOLDERS = (
    Folder(DATA, 0o755), Folder("srv/ai/brain", 0o755),
    *(Folder(f"srv/ai/brain/{name}", 0o700, ACCOUNT, ACCOUNT) for name in ("state", "files", "shares", "live-settings")),
    Folder("srv/ai/memory", 0o700, ACCOUNT, ACCOUNT), Folder("srv/ai/secrets", 0o750, "root", ACCOUNT),
    Folder("srv/ai/secrets/brain", 0o700, ACCOUNT, ACCOUNT),
    Folder(CACHE, 0o700, ACCOUNT, ACCOUNT), Folder(RUNTIME, 0o755, ACCOUNT, ACCOUNT),
)
DROP_IN_FILES = tuple(f"{DROP_INS}/{name}" for name in (LOCKS_DROP_IN, START_DROP_IN, REACH_DROP_IN))
DATA_PLACES = tuple(folder.path for folder in FOLDERS if folder.path != RUNTIME)
SHARED_FOLDERS = frozenset({DATA, DROP_INS})
ACCOUNT_FOLDERS = frozenset(folder.path for folder in FOLDERS if folder.owner == ACCOUNT)
SERVICE_PLACES, PROGRAM_PLACES = (UNIT_FILE, *DROP_IN_FILES, DROP_INS), (COMMAND_LINK, PROGRAMS)
NEEDED = (PROGRAMS, UNIT_FILE, DROP_INS, *DROP_IN_FILES, COMMAND_LINK, *(folder.path for folder in FOLDERS if folder.path != DATA))


@dataclass
class Machine:
    root: Path = Path("/")
    run: Callable = subprocess.run
    says: Callable = print
    ran: list = field(default_factory=list)
    first_record: dict = field(default_factory=dict)
    completed_record: dict = field(default_factory=dict)

    @property
    def is_rehearsal(self) -> bool:
        return self.root != Path("/")

    def at(self, path: str) -> Path:
        return self.root / path

    def command(self, *words: str, may_fail: bool = False, shows: bool = False) -> str:
        self.ran.append(words)
        if self.is_rehearsal:
            self.says(f"  would run: {' '.join(words)}")
            return ""
        try:
            with finished_before_a_stop() if words[0] in ACCOUNT_CHANGES else contextlib.nullcontext({}) as apart:
                done = self.run(words, executable=system_tools.full_path(words[0]), text=True, env={**system_tools.safe_environment(), **PLAIN},
                                cwd=system_tools.SAFE_FOLDER, stdin=subprocess.DEVNULL, **({} if shows else {"capture_output": True}), **apart)
        except OSError as error:
            raise Failed(f"{words[0]} could not be started ({error.strerror})") from None
        if done.returncode and not may_fail:
            raise Failed(f"{' '.join(words)} failed: {(done.stderr or '').strip() or 'no details given'}")
        return f"{done.stdout or ''}{done.stderr or ''}"

    def own(self, path: Path, owner: str, group: str, mode: int) -> None:
        if self.is_rehearsal:
            return path.chmod(mode)
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            shutil.chown(handle, owner, group)
            return os.fchmod(handle, mode)
        finally:
            os.close(handle)

    def write(self, path: str, text: str, mode: int = 0o644, group: str = "root") -> bool:
        target = self.at(path)
        if target.is_file() and not target.is_symlink() and target.read_text(encoding="utf-8") == text:
            return False
        make_parents(target)
        temporary = beside(target)
        temporary.unlink(missing_ok=True)
        try:
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n") as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
            self.own(temporary, "root", group, mode)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return True

    def record(self) -> dict:
        place = self.at(RECORD)
        if not os.path.lexists(place):
            return {}
        found = read_json(place) if self.is_rehearsal or is_only_roots(place) else {}
        if is_number(version := found.get("version")) and version > RECORD_VERSION:
            raise Failed(f"/{RECORD} was written by a newer version of this installer: use that one. Nothing was changed")
        if place.is_symlink() or not is_sound(found):
            raise Failed(f"/{RECORD}, the list of what this installer made, can't be read or trusted, so nothing was changed")
        return found if "version" in found else self.with_what_the_first_record_left_out(found)

    def with_what_the_first_record_left_out(self, record: dict) -> dict:
        if record and record != self.first_record:
            self.first_record, self.completed_record = record, completed(self, record)
        return self.completed_record if record else {}

    def remember(self, **changes) -> None:
        kept = {name: value for name, value in {**self.record(), "version": RECORD_VERSION, **changes}.items() if value is not None}
        try:
            self.write(RECORD, json.dumps(kept, indent=2) + "\n")
        except OSError as error:
            raise Failed(f"/{RECORD} can't be written ({error.strerror}), so it stopped before the next change") from None

    def made(self) -> dict:
        return self.record().get("made") or {}

    def remember_made(self, path: str, entry: dict | None) -> None:
        self.remember(made={name: known for name, known in {**self.made(), path: entry}.items() if known is not None})

    def remember_owner(self, path: str) -> None:
        self.remember_made(path, {**self.made()[path], "owner": owner_of(self.at(path))})

    def note(self) -> dict:
        return {name: value for name, value in self.record().items() if name in ("port", "release")}


@contextlib.contextmanager
def finished_before_a_stop():
    stops = []
    before = signal.signal(signal.SIGINT, lambda *_: stops.append(True))
    try:
        yield {"start_new_session": True}
    finally:
        signal.signal(signal.SIGINT, before)
    if stops:
        raise KeyboardInterrupt


def beside(place: Path) -> Path:
    return place.with_name(f".{place.name}.arty-new")


def make_parents(place: Path) -> None:
    for folder in reversed([folder for folder in place.parents if not folder.exists()]):
        folder.mkdir()
        folder.chmod(0o755)


def owner_of(place: Path) -> int:
    return place.lstat().st_uid


def group_of(place: Path) -> int:
    return place.lstat().st_gid


def device_of(place: Path) -> int:
    return place.stat().st_dev


def is_only_roots(place: Path) -> bool:
    can_others_write = os.name == "posix" and place.lstat().st_mode & 0o022
    return owner_of(place) == ROOT_OWNER and not can_others_write


def is_number(value) -> bool:
    return type(value) is int and value >= 0


def is_a_list_of_texts(value) -> bool:
    return isinstance(value, list) and all(isinstance(text, str) for text in value)


def is_a_sound_entry(path: str, entry) -> bool:
    if path not in (*NEEDED, DATA) or not isinstance(entry, dict) or entry.get("kind") not in (FOLDER, FILE, LINK):
        return False
    texts = [entry[name] for name in ("meant", "next") if name in entry]
    has_what_was_meant = entry["kind"] == FOLDER or "meant" in entry
    return has_what_was_meant and all(isinstance(text, str) for text in texts) and is_number(entry.get("owner", 0))


def is_a_sound_note(note) -> bool:
    return note == {} or isinstance(note, dict) and is_number(note.get("port")) and is_a_release(note.get("release"))


def is_a_release(name) -> bool:
    return isinstance(name, str) and bool(RELEASE_NAME.fullmatch(name))


def is_sound(record: dict) -> bool:
    made, account, copied = record.get("made", {}), record.get("account", {}), record.get("copied", {})
    return (bool(record) and is_number(record.get("version", RECORD_VERSION)) and isinstance(record.get("step", ""), str)
            and is_number(record.get("port", 0)) and ("release" not in record or is_a_sound_note(record)) and is_a_sound_note(record.get("before", {}))
            and is_a_list_of_texts(record.get("mounts", [])) and is_a_list_of_texts(record.get("behind_links", [])) and isinstance(made, dict) and all(is_a_sound_entry(path, entry) for path, entry in made.items())
            and (account == {} or isinstance(account, dict) and is_number(account.get("uid")) and is_number(account.get("gid")))
            and isinstance(copied, dict) and all(is_a_release(name) and is_a_list_of_texts(files) for name, files in copied.items()))


def completed(machine: Machine, record: dict) -> dict:
    folder = machine.at(RELEASES)
    releases = [name for name in sorted(os.listdir(folder)) if is_a_release(name)] if folder.is_dir() else []
    copied = {name: sorted(files) for name in releases if release_name(files := files_in(folder / name)) == name}
    made = dict(record.get("made", {}))
    for note in (record, record.get("before", {})):
        texts = service_texts(machine, note["release"], note["port"]) if note.get("release") in copied else {}
        for path, text in texts.items():
            if path in made and is_what_was_made(machine.at(path), made[path]) and machine.at(path).read_bytes() == text.encode():
                made[path] = {**made[path], "meant": mark_of(text.encode())}
    return {**record, "made": made, "copied": {**copied, **record.get("copied", {})}}


def files_in(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file() and not path.is_symlink()}


def mark_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def system_name(root: Path) -> dict[str, str]:
    try:
        lines = (root / "etc/os-release").read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    pairs = (line.partition("=") for line in lines)
    return {name: value.strip().strip("\"'") for name, separator, value in pairs if separator}


def is_port_free(port: int) -> bool:
    with socket.socket() as probe:
        if os.name == "posix":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def found_account():
    import pwd
    with contextlib.suppress(KeyError):
        return pwd.getpwnam(ACCOUNT)
    return None


def found_group():
    import grp
    with contextlib.suppress(KeyError):
        return grp.getgrnam(ACCOUNT)
    return None


def homes_of_people(machine: Machine) -> list[str]:
    accounts = [line.split(":") for line in machine.command("getent", "passwd").splitlines()]
    return [account[HOME_FIELD] for account in accounts if len(account) > HOME_FIELD and is_a_person(account[NUMBER_FIELD])]


def is_a_person(number: str) -> bool:
    return number.isdigit() and int(number) != NOBODY and (int(number) == ROOT_OWNER or int(number) >= FIRST_ORDINARY_ACCOUNT)


def groups_of_the_account(group: int) -> set[int]:
    return set(os.getgrouplist(ACCOUNT, group))


def account_called(name: str):
    import pwd
    with contextlib.suppress(KeyError):
        return pwd.getpwnam(name)
    return None


def is_our_account(kept: dict | None, found) -> bool:
    if kept is None:
        return False
    return found.pw_uid == kept["uid"] if kept else found.pw_gecos == ACCOUNT_NOTE


def account_trouble(machine: Machine) -> str:
    kept, found, group = machine.record().get("account"), found_account(), found_group()
    if found is None:
        is_known = group is None or bool(kept) and group.gr_gid == kept["gid"]
        return "" if is_known else f"there is already a group called {ACCOUNT}, which this installer did not make"
    if not is_our_account(kept, found):
        return f"there is already an account called {ACCOUNT}, which this installer did not make"
    is_ordinary = found.pw_uid >= FIRST_ORDINARY_ACCOUNT or found.pw_shell not in NO_LOGIN_SHELLS
    return f"somebody can log in with the account {ACCOUNT} now" if is_ordinary else ""


@dataclass
class Report:
    seen: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stops: list[str] = field(default_factory=list)
    family: str = ""
    look: dict = field(default_factory=dict)


def looked_at(machine: Machine, port: int, python=sys.version_info[:3], look: dict | None = None) -> Report:
    report, system = Report(), system_name(machine.root)
    report.look = machine_look.look(machine.root, run=system_tools.run) if look is None else look
    report.family = FAMILIES.get(system.get("ID", ""), "")
    memory, disk = report.look["memory_mb"], report.look["disk_free_mb"]
    cards = ", ".join(f"{card['name']} ({card['memory_mb']} MB)" for card in report.look["cards"]) or "none found"
    report.seen = [f"system: {system.get('PRETTY_NAME', 'not known')}", f"Python: {'.'.join(map(str, python))}", f"memory: {memory} MB",
                   f"free disk: {disk} MB", f"graphics card: {cards}", f"port: {port}"]
    if not report.family:
        report.stops.append("this is not Debian, Ubuntu or Fedora: use the Docker way in docs/easy-install.md")
    if tuple(python[:2]) < OLDEST_PYTHON:
        report.stops.append(f"Python {'.'.join(map(str, OLDEST_PYTHON))} or newer is needed: use a newer release of your system, or the Docker way")
    if disk < LEAST_DISK_MB:
        report.stops.append(f"at least {LEAST_DISK_MB} MB of free disk is needed for /{DATA}")
    if machine_look.free_disk_mb(machine.at(PROGRAMS)) < LEAST_PROGRAM_DISK_MB:
        report.stops.append(f"at least {LEAST_PROGRAM_DISK_MB} MB of free disk is needed for /{PROGRAMS}")
    if memory < LEAST_MEMORY_MB:
        report.warnings.append(f"less than {LEAST_MEMORY_MB} MB of memory: Arty may be slow or be stopped by the system")
    if not report.look["cards"]:
        report.warnings.append("no graphics card found: use an engine on another machine, an online service, or be patient")
    return report


def is_ours(machine: Machine) -> bool:
    return "release" in machine.record()


def told_of_an_earlier_version(machine: Machine) -> str:
    if machine.record():
        return ""
    if "release" in read_json(machine.at(EARLIER_NOTE)):
        return FROM_BEFORE.format(what="this Arty", own_command=OWN_COMMAND)
    has_its_data = machine.at(EARLIER_MARK).is_file() and any(os.path.lexists(machine.at(path)) for path in DATA_FOLDERS)
    return FROM_BEFORE.format(what=f"the data in /{DATA}", own_command="") if has_its_data else ""


def refuse_without_a_record(machine: Machine) -> None:
    if machine.record().get("step") == REMOVING:
        raise Failed(f"the last run was cut off while {REMOVING}: finish it with sudo ./install/install.sh remove, or install again")
    raise Failed(told_of_an_earlier_version(machine) or "Arty was not installed here by this installer")


def is_cut_off(machine: Machine) -> bool:
    return "step" in machine.record()


def is_what_was_made(place: Path, entry: dict) -> bool:
    if entry["kind"] == LINK:
        return place.is_symlink() and Path(os.readlink(place)) == Path(entry["meant"])
    return not place.is_symlink() and (place.is_dir() if entry["kind"] == FOLDER else place.is_file())


def is_as_it_was_meant(place: Path, entry: dict) -> bool:
    return entry["kind"] != FILE or mark_of(place.read_bytes()) in (entry["meant"], entry.get("next"))


def is_half_made(machine: Machine, place: Path, entry: dict) -> bool:
    is_a_makers = machine.is_rehearsal or owner_of(place) in (ROOT_OWNER, machine.record().get("account", {}).get("uid"))
    return is_a_makers and not (entry["kind"] == FOLDER and any(place.iterdir()))


def trouble_with(machine: Machine, path: str) -> str:
    place, entry = machine.at(path), machine.made().get(path)
    if not os.path.lexists(place):
        return ""
    if entry is None:
        return f"/{path} is there already and was not made by this installer"
    if not is_what_was_made(place, entry):
        return f"/{path} is a link or not a {entry['kind']}" if entry["kind"] != LINK else f"/{path} is not the link this installer made"
    if "owner" not in entry:
        is_known = is_half_made(machine, place, entry) and is_as_it_was_meant(place, entry)
        return "" if is_known else f"/{path} is there already and was not made by this installer"
    if owner_of(place) != entry["owner"]:
        return f"/{path} belongs to another account now"
    return "" if is_as_it_was_meant(place, entry) else f"/{path} is not what this installer wrote: somebody changed or replaced it"


def refuse_trouble(machine: Machine, path: str) -> None:
    if trouble := trouble_with(machine, path):
        raise Failed(trouble)


def troubles(machine: Machine) -> list[str]:
    found = [trouble for path in NEEDED if (trouble := trouble_with(machine, path))]
    if UNIT_FILE not in machine.made():
        found += [f"/{place}/{UNIT} is there already and was not made by this installer" for place in OTHER_UNIT_PLACES
                  if os.path.lexists(machine.at(f"{place}/{UNIT}"))]
    if os.path.lexists(machine.at(DATA)) and not machine.at(DATA).is_dir():
        found.append(f"/{DATA} is not a folder")
    return [*found, "move what is named above away, or see docs/setup.md if it is an Arty that was set up by hand"] if found else []


def look_for_real(machine: Machine, port: int) -> Report:
    report = looked_at(machine if machine.at("etc/os-release").exists() else Machine(), port)
    earlier = told_of_an_earlier_version(machine)
    stops = [earlier] if earlier else troubles(machine)
    if not machine.is_rehearsal:
        stops.append("" if earlier else account_trouble(machine))
        if os.geteuid() != 0:
            stops.append("run this with sudo: it makes an account and a service")
        if not machine.at(SYSTEMD_RUNS).is_dir():
            stops.append("systemd is not running here: use the Docker way in docs/easy-install.md")
        if not earlier and not is_port_free(port) and port not in (machine.note().get("port"), way_back(machine).get("port")):
            stops.append(f"port {port} is taken: choose another with --port")
    report.stops += [stop for stop in stops if stop]
    return report


def source_files(source: Path) -> dict[str, bytes]:
    found = {}
    for pattern in COPIED:
        matches = [path for path in sorted(source.glob(pattern)) if not path.is_dir() or path.is_symlink()]
        if not matches:
            raise Failed(f"{pattern} is missing in {source}: get a whole copy of Arty")
        for path in matches:
            name = path.relative_to(source).as_posix()
            if LEFT_OUT.search(name):
                continue
            if path.is_symlink():
                raise Failed(f"{name} in {source} is a link, so nothing was installed")
            found[name] = path.read_bytes()
    return found


def release_name(files: dict[str, bytes]) -> str:
    total = hashlib.sha256()
    for name, data in sorted(files.items()):
        total.update(f"{name}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return total.hexdigest()[:RELEASE_NAME_CHARS]


def is_whole(folder: Path, files: dict[str, bytes]) -> bool:
    return all((folder / name).is_file() and (folder / name).read_bytes() == data for name, data in files.items())


def put_release(machine: Machine, name: str, files: dict[str, bytes]) -> None:
    folder, unfinished = machine.at(f"{RELEASES}/{name}"), machine.at(f"{RELEASES}/{unfinished_name(name)}")
    machine.remember(copied={**machine.record().get("copied", {}), name: sorted(files)})
    make_parents(folder)
    folder.parent.chmod(0o755)
    if is_whole(folder, files):
        return
    leftovers = (f"{RELEASES}/{name}", f"{RELEASES}/{unfinished_name(name)}")
    if stays := [stay for path in leftovers for stay in Clearing(machine).look(path)]:
        raise Failed(f"{stays[0].told}, and the program files have to be copied there again: move it away first")
    for path in leftovers:
        Clearing(machine, deletes=True).look(path)
    for relative, data in files.items():
        path = unfinished / relative
        make_parents(path)
        path.write_bytes(data)
        path.chmod(0o755 if relative == "install/arty_install.py" else 0o644)
    for path in (*unfinished.rglob("*"), unfinished):
        if path.is_dir():
            path.chmod(0o755)
    unfinished.rename(folder)


def unfinished_name(release: str) -> str:
    return f".{release}.new"


def current_release(machine: Machine) -> str:
    link = machine.at(CURRENT)
    return Path(os.readlink(link)).name if link.is_symlink() else ""


def point_at(machine: Machine, link: str, target: str) -> None:
    place = machine.at(link)
    make_parents(place)
    temporary = beside(place)
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, place)


def forget_old_releases(machine: Machine, kept: list[str]) -> None:
    for name in sorted(os.listdir(machine.at(RELEASES))):
        if name not in kept:
            for stay in Clearing(machine, deletes=True).look(f"{RELEASES}/{name}"):
                machine.says(f"Left alone: {stay.told}")
    there = {name.strip(".").removesuffix(".new") for name in os.listdir(machine.at(RELEASES))}
    machine.remember(copied={name: files for name, files in machine.record().get("copied", {}).items() if name in there})


def make_folder(machine: Machine, folder: Folder) -> None:
    refuse_trouble(machine, folder.path)
    place = machine.at(folder.path)
    if not os.path.lexists(place):
        machine.remember_made(folder.path, {"kind": FOLDER})
        make_parents(place)
        place.mkdir(mode=0o700)
    machine.own(place, folder.owner, folder.group, folder.mode)
    machine.remember_owner(folder.path)


def make_file(machine: Machine, path: str, text: str) -> bool:
    refuse_trouble(machine, path)
    new = {"kind": FILE, "meant": mark_of(text.encode())}
    if not os.path.lexists(machine.at(path)):
        machine.remember_made(path, new)
    elif (known := machine.made()[path])["meant"] != new["meant"]:
        machine.remember_made(path, {**known, "next": new["meant"]})
    is_changed = machine.write(path, text)
    machine.remember_made(path, {**new, "owner": owner_of(machine.at(path))})
    return is_changed


def make_link(machine: Machine, path: str, target: str) -> None:
    refuse_trouble(machine, path)
    if not os.path.lexists(machine.at(path)):
        machine.remember_made(path, {"kind": LINK, "meant": target})
        point_at(machine, path, target)
    machine.remember_owner(path)


def make_account(machine: Machine) -> None:
    if not machine.is_rehearsal and (trouble := account_trouble(machine)):
        raise Failed(trouble)
    if machine.is_rehearsal or found_account() is None:
        if not machine.is_rehearsal and found_group() is not None:
            machine.command("groupdel", ACCOUNT)
        machine.remember(account={})
        machine.command("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent", "--shell", NO_LOGIN,
                        "--comment", ACCOUNT_NOTE, ACCOUNT)
    if machine.is_rehearsal:
        return
    if (found := found_account()) is None:
        raise Failed(f"the account {ACCOUNT} could not be made")
    machine.remember(account={"uid": found.pw_uid, "gid": found.pw_gid})


def is_shared_data(machine: Machine) -> bool:
    is_waiting_to_be_made = "owner" not in machine.made().get(DATA, {"owner": None})
    return machine.at(DATA).is_dir() and not is_waiting_to_be_made


def make_folders(machine: Machine) -> None:
    if DATA in machine.made() and "owner" not in machine.made()[DATA] and trouble_with(machine, DATA):
        machine.remember_made(DATA, None)
    for folder in FOLDERS:
        if folder.path != DATA or not is_shared_data(machine):
            make_folder(machine, folder)


def values_in(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (line.partition("=") for line in path.read_text(encoding="utf-8").splitlines())
    return {name.strip(): value for name, separator, value in pairs if separator}


def make_keys(machine: Machine) -> None:
    for file, name, start in KEYS:
        path = machine.at(file)
        if values_in(path).get(name):
            continue
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        gap = "\n" if before and not before.endswith("\n") else ""
        machine.write(file, f"{before}{gap}{name}={start}{secrets.token_hex(KEY_BYTES)}\n", 0o640, ACCOUNT)


def service_texts(machine: Machine, release: str, port: int) -> dict[str, str]:
    services = machine.at(f"{RELEASES}/{release}/services")
    return {f"{DROP_INS}/{LOCKS_DROP_IN}": (services / f"own-account/{UNIT}.conf").read_text(encoding="utf-8"),
            f"{DROP_INS}/{START_DROP_IN}": START_TEXT.format(port=port, python=PYTHON, current=CURRENT),
            UNIT_FILE: (services / UNIT).read_text(encoding="utf-8")}


def write_units(machine: Machine, release: str, port: int, is_reload_due: bool) -> None:
    make_folder(machine, Folder(DROP_INS, 0o755))
    changed = [make_file(machine, path, text) for path, text in service_texts(machine, release, port).items()]
    if is_reload_due or any(changed):
        machine.command("systemctl", "daemon-reload")


def answers(port: int, address: str = THIS_MACHINE) -> bool:
    try:
        with DIRECT.open(f"http://{address}:{port}/health", timeout=ANSWER_SECONDS) as reply:
            return json.loads(reply.read()).get("ok") is True
    except (OSError, ValueError, AttributeError):
        return False


def starts_well(machine: Machine, port: int, seconds: float = SECONDS_TO_ANSWER) -> bool:
    machine.command("systemctl", "restart", UNIT, may_fail=True)
    return answers_in_time(machine, port, seconds)


def answers_in_time(machine: Machine, port: int, seconds: float = SECONDS_TO_ANSWER) -> bool:
    if machine.is_rehearsal:
        return True
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if answers(port):
            return True
        time.sleep(SECONDS_BETWEEN_LOOKS)
    return False


def size_of(machine: Machine, family: str, packages: tuple[str, ...]) -> str:
    if machine.is_rehearsal:
        return ""
    said = machine.command(*install_words(family, packages, is_a_look=True), may_fail=True)
    if family == setup_parts.DEBIAN:
        return apt_size(machine, APT_PACKAGE.findall(said))
    found = DNF_SIZE.search(said)
    return " ".join(found[1].split()) if found else ""


def apt_size(machine: Machine, names: list[str]) -> str:
    if not names:
        return ""
    listed = machine.command("apt-cache", "show", "--no-all-versions", *names, may_fail=True)
    sizes = [int(size) for size in APT_SIZE.findall(listed)]
    return f"{max(1, sum(sizes) // KIB_PER_MB)} MB" if len(sizes) == len(names) else ""


def in_the_folders_of_the_service(program: str) -> str | None:
    return shutil.which(program, path=SERVICE_PATH)


def missing_programs(part: setup_parts.Part) -> list[str]:
    return setup_parts.missing_programs(part, in_the_folders_of_the_service)


def install_words(family: str, packages: tuple[str, ...], is_a_look: bool = False) -> tuple[str, ...]:
    if family == setup_parts.DEBIAN:
        return ("apt-get", "install", "--no-install-recommends", "--simulate" if is_a_look else "--yes", *packages)
    return ("dnf", "install", "--setopt=install_weak_deps=False", *(("--cacheonly", "--assumeno") if is_a_look else ("--assumeyes",)), *packages)


def note_the_machine(machine: Machine, report: Report) -> None:
    sizes = {part.name: size_of(machine, report.family, part.packages[report.family]) for part in setup_parts.PARTS
             if report.family and missing_programs(part)}
    machine.write(MACHINE_NOTE, json.dumps({**report.look, "family": report.family, "part_sizes": sizes}, indent=2) + "\n")


def plan_lines(machine: Machine, port: int, name: str) -> list[str]:
    if current_release(machine) == name:
        copied = f"keep the program files in /{RELEASES}/{name}, which are the same"
    else:
        copied = f"copy the program files to /{RELEASES}/{name}, owned by root"
    reached_from = "your home network too, as you chose," if machine.at(f"{DROP_INS}/{REACH_DROP_IN}").exists() else "this machine only"
    finishing = [f"finish what was cut off last time ({machine.record()['step']}), and start Arty again"] if is_cut_off(machine) else []
    return [*finishing, copied, f"make the account {ACCOUNT}, which can't log in, unless an earlier run made it",
            "make the folders for your data under /srv/ai, and leave what is in them alone",
            "make the keys Arty needs in /srv/ai/secrets, unless they are there",
            f"set up and start the service {UNIT}, locked down, reachable from {reached_from} at http://127.0.0.1:{port}",
            f"put the command arty-install in /{Path(COMMAND_LINK).parent.as_posix()}",
            "download nothing: optional parts come later and only when you ask"]


def show(machine: Machine, title: str, lines: list[str]) -> None:
    if lines:
        machine.says(title)
        for line in lines:
            machine.says(f"  - {line}")


def agreed(machine: Machine, is_agreed: bool, question: str = "Go ahead? Type yes: ", wanted: str = system_tools.YES) -> bool:
    if is_agreed or machine.is_rehearsal:
        return True
    if not sys.stdin.isatty():
        raise Failed(system_tools.told_that_nobody_is_there(wanted))
    return input(question).strip().lower() == wanted


def way_back(machine: Machine) -> dict:
    note = machine.note()
    return machine.record().get("before", note if "release" in note else {})


def put_in_place(machine: Machine, files: dict[str, bytes], report: Report, port: int) -> None:
    before, name, was_cut_off = way_back(machine), release_name(files), is_cut_off(machine)
    machine.remember(step=COPYING, before=before, port=port, release=name, mounts=Clearing(machine).mounts_above(NEEDED))
    make_folder(machine, Folder(PROGRAMS, 0o755))
    put_release(machine, name, files)
    make_account(machine)
    if not was_cut_off and before.get("release") == name and is_in_order(machine, name, port) and answers(port):
        note_the_machine(machine, report)
        machine.command("systemctl", "enable", UNIT)
        machine.says("Nothing changed, so the service was left running.")
        return settle(machine)
    stop_and_look(machine)
    make_folders(machine)
    make_keys(machine)
    note_the_machine(machine, report)
    machine.remember(step=STARTING)
    point_at(machine, CURRENT, f"releases/{name}")
    make_link(machine, COMMAND_LINK, f"/{CURRENT}/install/arty_install.py")
    write_units(machine, name, port, was_cut_off)
    machine.command("systemctl", "enable", UNIT)
    if not starts_well(machine, port):
        go_back(machine, before, name, port)
    forget_old_releases(machine, [name, before.get("release", "")][:RELEASES_KEPT])
    return settle(machine)


def is_in_order(machine: Machine, release: str, port: int) -> bool:
    return (current_release(machine) == release and all(is_as_meant(machine, folder) for folder in (*FOLDERS, Folder(DROP_INS, 0o755)))
            and all(values_in(machine.at(file)).get(name) for file, name, _ in KEYS) and machine.at(COMMAND_LINK).is_symlink()
            and all(machine.at(path).is_file() and machine.at(path).read_text(encoding="utf-8") == text
                    for path, text in service_texts(machine, release, port).items()))


def is_as_meant(machine: Machine, folder: Folder) -> bool:
    if folder.path == DATA:
        return is_shared_data(machine)
    place, account = machine.at(folder.path), machine.record().get("account", {})
    owner, group = (ROOT_OWNER if name == "root" else account.get(kind) for name, kind in ((folder.owner, "uid"), (folder.group, "gid")))
    is_there = place.is_dir() and not place.is_symlink()
    return is_there and (owner_of(place), group_of(place), stat.S_IMODE(place.lstat().st_mode)) == (owner, group, folder.mode)


def stop_and_look(machine: Machine) -> None:
    stop_and_wait(machine)
    if trouble := next((trouble for folder in FOLDERS if folder.path != DATA and (trouble := trouble_with(machine, folder.path))), ""):
        raise Failed(f"{trouble}. No rights were changed and Arty stays stopped: move it away, then run the same command again")


def settle(machine: Machine) -> None:
    machine.remember(step=None, before=None)


def go_back(machine: Machine, before: dict, name: str, port: int) -> None:
    look = f"See: journalctl -u {UNIT} -n 50"
    release = before.get("release", "")
    if release in ("", name) or not machine.at(f"{RELEASES}/{release}").is_dir():
        raise Failed(f"Arty does not answer on port {port}. {look}")
    machine.remember(step=GOING_BACK)
    point_at(machine, CURRENT, f"releases/{release}")
    write_units(machine, release, before["port"], is_reload_due=True)
    is_back = starts_well(machine, before["port"])
    machine.remember(**before)
    if is_back:
        settle(machine)
    ending = "the version from before runs again" if is_back else "the version from before does not answer either"
    raise Failed(f"the new version did not answer, so it was taken back and {ending}. {look}")


def new_code(machine: Machine, *words: str) -> str:
    port = str(machine.note().get("port") or USUAL_PORT)
    said = machine.command("runuser", "-u", ACCOUNT, "--", ENV, f"BRAIN_PORT={port}", PYTHON, "-B", f"/{CURRENT}/brain/setup_code.py", *words)
    return system_tools.printable(said.strip())


def show_code(machine: Machine) -> None:
    machine.says(new_code(machine))


def install(machine: Machine, options) -> None:
    port = options.port or machine.note().get("port") or USUAL_PORT
    report = look_for_real(machine, port)
    files = source_files(SOURCE)
    show(machine, "This machine:", report.seen)
    show(machine, "Good to know:", report.warnings)
    show(machine, "This would:", plan_lines(machine, port, release_name(files)))
    if report.stops:
        show(machine, "It can't go ahead:", report.stops)
        raise Failed("nothing was changed")
    if options.dry_run:
        return machine.says("This was only a look: nothing was changed.")
    if not agreed(machine, options.yes):
        raise Failed("nothing was changed")
    put_in_place(machine, files, report, port)
    if machine.at(SETUP_DONE).exists():
        return machine.says(f"Arty is up to date and runs at http://127.0.0.1:{port}")
    machine.says("Arty is installed. One step is left, in a browser on this machine:")
    return show_code(machine)


def needs_an_install(machine: Machine) -> None:
    if not is_ours(machine):
        refuse_without_a_record(machine)
    if not machine.is_rehearsal and os.geteuid() != 0:
        raise Failed("run this with sudo")


def refuse_while_cut_off(machine: Machine) -> None:
    if machine.record().get("step") not in (None, REACHING, REOPENING):
        raise Failed(f"the last run was cut off while {machine.record()['step']}: run arty-install first, which finishes it")


def setup(machine: Machine, options) -> None:
    needs_an_install(machine)
    if machine.at(SETUP_DONE).exists():
        refuse_while_cut_off(machine)
        machine.says("Arty stops answering until you finish the setup pages again. Your answers from before are filled in.")
        if not agreed(machine, options.yes):
            raise Failed("nothing was changed")
        machine.remember(step=REOPENING)
        code = new_code(machine, "again")
    else:
        code = new_code(machine)
    if machine.record().get("step") != REOPENING:
        return machine.says(code)
    try:
        machine.command("systemctl", "daemon-reload")
        machine.command("systemctl", "restart", UNIT)
        if not answers_in_time(machine, port := machine.note().get("port") or USUAL_PORT):
            raise Failed(f"Arty does not answer on port {port}")
    except Failed as error:
        raise Failed(f"{error}. See: journalctl -u {UNIT} -n 50. Then run: sudo arty-install setup, which starts Arty and shows a new code") from None
    settle(machine)
    return machine.says(code)


def key(machine: Machine, _) -> None:
    needs_an_install(machine)
    machine.says(values_in(machine.at(BRAIN_KEYS)).get(APP_KEY) or "there is no key yet: run arty-install")


def apps(machine: Machine, options) -> None:
    needs_an_install(machine)
    words = [options.switch] if options.switch else []
    if words:
        refuse_while_cut_off(machine)
    if not machine.at(SETUP_DONE).exists():
        raise Failed(setup_code.NOT_FINISHED)
    if options.switch == setup_code.ON:
        machine.says(setup_code.ABOUT_APPS)
        if not agreed(machine, False, setup_code.ASK_TO_ALLOW, setup_code.ALLOW_WORDS):
            raise Failed("nothing was changed")
        words.append(setup_code.AGREED)
    machine.says(new_code(machine, setup_code.APPS, *words))


def parts(machine: Machine, options) -> None:
    needs_an_install(machine)
    family = read_json(machine.at(MACHINE_NOTE)).get("family") or FAMILIES.get(system_name(machine.root).get("ID", ""), "")
    if not family:
        raise Failed("this system has no list of packages here")
    if unknown := [name for name in options.names if name not in setup_parts.NAMES]:
        raise Failed(f"no such part: {', '.join(unknown)}. There are: {', '.join(setup_parts.NAMES)}")
    chosen = [setup_parts.named(name) for name in options.names or setup_parts.NAMES]
    for part in chosen:
        size = size_of(machine, family, part.packages[family]) if missing_programs(part) else "already here"
        machine.says(f"{part.name}: {part.gives}\n  packages: {' '.join(part.packages[family])}\n  size: {size or SIZE_NOT_KNOWN}")
    if not options.names:
        return machine.says("Add one with: arty-install parts <name>. The packages come from your system, which checks their signatures.")
    if not agreed(machine, options.yes):
        raise Failed("nothing was changed")
    packages = tuple(package for part in chosen for package in part.packages[family])
    machine.command(*install_words(family, packages), shows=True)
    if not machine.is_rehearsal and (missing := [program for part in chosen for program in missing_programs(part)]):
        raise Failed(f"the packages are in, but these programs are still missing on this system: {', '.join(missing)}")
    return machine.says("Done. Arty uses them from now on.")


def reach(machine: Machine, options) -> None:
    needs_an_install(machine)
    refuse_while_cut_off(machine)
    port, drop_in = machine.note()["port"], f"{DROP_INS}/{REACH_DROP_IN}"
    if options.who == HOME:
        machine.says(REACH_WARNING)
        if not agreed(machine, options.yes):
            raise Failed("nothing was changed")
    refuse_trouble(machine, drop_in)
    machine.remember(step=REACHING)
    if options.who == HOME:
        make_file(machine, drop_in, REACH_TEXT)
    else:
        take_away(machine, drop_in)
        if os.path.lexists(machine.at(drop_in)):
            raise Failed(f"/{drop_in} is still there, so Arty can still be reached from your home network")
    machine.command("systemctl", "daemon-reload")
    if not starts_well(machine, port):
        raise Failed(f"Arty does not answer on port {port}. See: journalctl -u {UNIT} -n 50")
    settle(machine)
    machine.says("Arty is reachable from your home network." if options.who == HOME else "Arty is reachable from this machine only.")


def status(machine: Machine, _) -> None:
    needs_an_install(machine)
    note = machine.note()
    if is_cut_off(machine):
        machine.says(f"the last run was cut off while {machine.record()['step']}: run arty-install to finish it")
    machine.says(f"version: {current_release(machine)}\naddress: http://127.0.0.1:{note['port']}\nanswers: {'yes' if answers(note['port']) else 'no'}\n"
                 f"setup finished: {'yes' if machine.at(SETUP_DONE).exists() else 'no'}\n"
                 f"reachable from: {'the home network' if machine.at(f'{DROP_INS}/{REACH_DROP_IN}').exists() else 'this machine only'}")


def check(machine: Machine, _) -> None:
    needs_an_install(machine)
    owner = account_called(os.environ.get("SUDO_USER", ""))
    tries = home_check.tries_in([*homes_of_people(machine), *([owner.pw_dir] if owner else [])])
    if not machine.is_rehearsal and (trouble := home_check.nothing_to_try(tries)):
        raise Failed(trouble)
    process = machine.command("systemctl", "show", "--property=MainPID", "--value", UNIT).strip() or NO_PROCESS
    number = machine.record().get("account", {}).get("uid")
    if not machine.is_rehearsal and process == NO_PROCESS:
        raise Failed(f"{UNIT} does not run, and the look happens inside it: sudo systemctl start {UNIT}")
    if not machine.is_rehearsal and not (is_run_by(PROCESSES / process, number) and surely_has_our_root(PROCESSES / process)):
        raise Failed(f"{UNIT} does not run as the account {ACCOUNT}: see systemctl cat {UNIT}")
    if not machine.is_rehearsal and (more := what_the_service_has_more(process, machine.record()["account"]["gid"])):
        raise Failed(f"{UNIT} runs with {more}, which the look as the account {ACCOUNT} would not have, so it proves nothing: see systemctl cat {UNIT}")
    said = machine.command("nsenter", "--target", process, "--mount", "--", RUNUSER, "-u", ACCOUNT, "--", PYTHON, "-I", "-B", f"/{PROBE}",
                           f"/{READ_BY_THE_ACCOUNT}", *home_check.places_in_all(tries))
    if machine.is_rehearsal:
        return
    if trouble := home_check.trouble_in(home_check.read_answer(said), ACCOUNT, number):
        raise Failed(trouble)
    show(machine, f"The account {ACCOUNT} tried {home_check.how_many(tries)}, inside the running service:", home_check.told(tries))


def what_the_service_has_more(process: str, group: int) -> str:
    try:
        lines = (PROCESSES / process / "status").read_text(encoding="utf-8", errors="replace").splitlines()
        shown_as = {name: value.split() for name, _, value in (line.partition(":") for line in lines)}
        groups = {int(number) for number in (*shown_as["Gid"], *shown_as["Groups"])} - groups_of_the_account(group)
        has_powers = any(int(shown_as[name][0], 16) for name in POWERS)
    except (OSError, KeyError, IndexError, ValueError):
        return "groups and capabilities that can't be read"
    found = [f"the groups {', '.join(map(str, sorted(groups)))}"] if groups else []
    return " and ".join([*found, *(["capabilities of root"] if has_powers else [])])


@dataclass(frozen=True)
class Stay:
    path: str
    told: str
    may_go: bool = True


def shown(path: str) -> str:
    return f"/{path}" if path.isprintable() else ascii(f"/{path}")


def folders_above(path: str) -> list[str]:
    return [folder.as_posix() for folder in PurePosixPath(path).parents]


def mounted_places() -> frozenset[str]:
    if not IS_LINUX:
        return frozenset()
    try:
        lines = os.fsdecode(MOUNT_LIST.read_bytes()).split("\n")
        places = [line.split(" ")[MOUNT_PLACE_FIELD] for line in lines if line]
    except (OSError, IndexError):
        raise Failed("the list of mounted disks can't be read, so nothing more was deleted") from None
    return frozenset(MOUNT_ESCAPE.sub(lambda found: chr(int(found[1], 8)), place) for place in places)


class Held:
    def __init__(self, folder: Path):
        self.handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW) if IS_LINUX else None
        self.place = folder if self.handle is None else Path(f"/proc/self/fd/{self.handle}")

    def close(self) -> None:
        if self.handle is not None:
            os.close(self.handle)


@dataclass(frozen=True)
class Spot:
    path: str
    place: Path
    real: str
    is_agreed: bool


@dataclass
class Level:
    name: str
    place: Path
    is_agreed: bool
    folder: Held
    names: list[str]
    stays_before: int


class Clearing:
    def __init__(self, machine: Machine, agreed_to: frozenset[str] = frozenset(), deletes: bool = False):
        self.machine, self.agreed_to, self.deletes = machine, agreed_to, deletes
        self.made, self.mounts = machine.made(), mounted_places()
        self.known, self.mounts_then = known_places(machine.record()), machine.record().get("mounts")

    def look(self, path: str) -> list[Stay]:
        if reason := self.why_it_is_out_of_reach(path):
            return [Stay(path, f"/{path} can't be reached safely, because {reason}", may_go=False)]
        return self.walk(Spot(path, self.machine.at(path), self.real(path), path in self.agreed_to))

    def why_it_is_out_of_reach(self, path: str) -> str:
        above = folders_above(path)
        if link := next((folder for folder in above if folder in self.made and self.machine.at(folder).is_symlink()), ""):
            return f"/{link} is a link now"
        mount = self.mount_in_the_way(path)
        return f"a disk was mounted on /{mount} or taken away from it" if mount else ""

    def mounts_above(self, paths) -> list[str]:
        above = {folder for path in paths for folder in folders_above(path)[:-1]}
        return sorted(folder for folder in above if self.is_a_mount(self.machine.at(folder), self.real(folder)))

    def mount_in_the_way(self, path: str) -> str:
        now = set(self.mounts_above([path]))
        then = now if self.mounts_then is None else set(self.mounts_then) & set(folders_above(path))
        return next(iter(sorted(now & set(self.made) | now ^ then)), "")

    def real(self, path: str) -> str:
        place = self.machine.at(path)
        return os.path.join(os.path.realpath(place.parent), place.name)

    def is_a_mount(self, place: Path, real: str) -> bool:
        if real in self.mounts:
            return True
        is_folder = place.is_dir() and not place.is_symlink()
        return is_folder and device_of(place) != device_of(place.parent)

    def walk(self, top: Spot) -> list[Stay]:
        home = next((folder for folder in (top.path, *folders_above(top.path)) if folder in self.made), "")
        stays: list[Stay] = []
        levels: list[Level] = []
        try:
            self.visit(top, home, levels, stays)
            while levels:
                level = levels[-1]
                if level.names:
                    self.visit(self.inside(top, levels, level.names.pop()), home, levels, stays)
                    continue
                levels.pop().folder.close()
                if self.deletes and len(stays) == level.stays_before:
                    os.rmdir(level.place)
        finally:
            for level in levels:
                level.folder.close()
        return stays

    def inside(self, top: Spot, levels: list[Level], name: str) -> Spot:
        below = "/".join([*(level.name for level in levels[1:]), name])
        path = f"{top.path}/{below}"
        return Spot(path, levels[-1].folder.place / name, os.path.join(top.real, below), levels[-1].is_agreed or path in self.agreed_to)

    def visit(self, spot: Spot, home: str, levels: list[Level], stays: list[Stay]) -> None:
        if self.is_a_mount(spot.place, spot.real):
            stays.append(Stay(spot.path, f"{shown(spot.path)} is a mounted disk or folder", may_go=False))
        elif not os.path.lexists(spot.place):
            return
        elif not spot.is_agreed and (told := self.why_it_stays(spot, home, is_the_top=not levels)):
            stays.append(Stay(spot.path, told))
        elif stat.S_ISDIR(spot.place.lstat().st_mode):
            folder = Held(spot.place)
            levels.append(Level(spot.place.name, spot.place, spot.is_agreed, folder, [], len(stays)))
            levels[-1].names = sorted(os.listdir(folder.place), reverse=True)
        elif self.deletes:
            os.unlink(spot.place)

    def why_it_stays(self, spot: Spot, home: str, is_the_top: bool) -> str:
        parent = spot.path.rpartition("/")[0]
        if spot.path in self.made:
            return trouble_with(self.machine, spot.path) if is_the_top else f"/{parent} holds /{spot.path}"
        is_the_owners = owner_of(spot.place) == self.made.get(home, {}).get("owner")
        if home in ACCOUNT_FOLDERS:
            return "" if is_the_owners else f"{shown(spot.path)} belongs to another account"
        is_known = spot.path in self.known or parent == RELEASES and spot.place.is_dir()
        return "" if is_the_owners and is_known else f"{shown(spot.path)} was not made by this installer"


def known_places(record: dict) -> set[str]:
    written = {CURRENT, MACHINE_NOTE, HUB_KEYS, BRAIN_KEYS, *(path for path, entry in record.get("made", {}).items() if entry["kind"] != FOLDER)}
    copied = {f"{RELEASES}/{folder}/{file}" for name, files in record.get("copied", {}).items()
              for folder in (name, unfinished_name(name)) for file in files}
    around = {folder for file in copied for folder in folders_above(file)}
    return written | copied | around | {beside(PurePosixPath(path)).as_posix() for path in written}


def places_to_go(machine: Machine, has_data_to_go: bool) -> list[str]:
    going = (*SERVICE_PLACES, RUNTIME, *(reversed(DATA_PLACES) if has_data_to_go else ()), *PROGRAM_PLACES)
    return [path for path in going if path in machine.made()]


def what_would_stay(machine: Machine, going: list[str]) -> list[Stay]:
    clearing = Clearing(machine)
    return [stay for path in going for stay in clearing.look(path) if stay.path == path or stay.path not in clearing.made]


def is_asked_about(stay: Stay) -> bool:
    is_beside_ours = folders_above(stay.path)[0] in SHARED_FOLDERS and stay.path not in NEEDED
    return stay.may_go and stay.path not in SHARED_FOLDERS and not is_beside_ours


def agreed_to_delete(machine: Machine, strangers: list[Stay], is_not_to_ask: bool) -> frozenset[str]:
    if not strangers or is_not_to_ask or machine.is_rehearsal:
        return frozenset()
    show(machine, "These are not the installer's:", [stay.told for stay in strangers])
    typed = input(f"To delete exactly these as well, with all that is in them, type: {STRANGER_WORDS}\nAnything else leaves them where they are: ")
    return frozenset(stay.path for stay in strangers) if typed.strip().lower() == STRANGER_WORDS else frozenset()


def remove(machine: Machine, options) -> None:
    if not machine.record():
        refuse_without_a_record(machine)
    if not machine.is_rehearsal and os.geteuid() != 0:
        raise Failed("run this with sudo")
    allow_deep_folders()
    made = machine.made()
    has_foreign_data = any(path not in made and os.path.lexists(machine.at(path)) for path in DATA_FOLDERS)
    if options.data and has_foreign_data and machine.record().get("step") != REMOVING:
        raise Failed(f"the data in /{DATA} was not made by this installer, so it was left alone and nothing was changed")
    goes = [f"stop and remove the service {UNIT}", f"remove /{PROGRAMS} and /{COMMAND_LINK}"]
    stays = [f"/{folder} (your chats, memory, settings and keys)" for folder in DATA_FOLDERS if folder in made]
    behind = places_behind_links(machine) if options.data else []
    stays += [f"the account {ACCOUNT}, which owns them"] if "account" in machine.record() and not behind else []
    going = places_to_go(machine, options.data)
    changed_service = what_changed_the_service(machine)
    left = [stay for stay in what_would_stay(machine, going) if not (changed_service and stay.path == UNIT_FILE)]
    strangers = [stay for stay in left if is_asked_about(stay)]
    is_not_to_ask = options.yes and not options.data
    show(machine, "This would:", goes + ([f"DELETE {line}" for line in stays] if options.data else []))
    show(machine, "This is kept under another name:", [f"{changed_service}, so it becomes /{name_to_keep_it(machine)}"] if changed_service else [])
    show(machine, "This is not the installer's, so it stays unless you say yes to exactly that:", [stay.told for stay in strangers])
    show(machine, "This is not the installer's and stays in any case:", [stay.told for stay in left if stay not in strangers])
    show(machine, f"A link in your data leads there, so it stays, and so does the account {ACCOUNT}:", [told_of_files_of_the_account(place) for place in behind])
    show(machine, "This stays:", ([] if options.data else stays) + ["packages you added as optional parts"])
    if options.dry_run:
        return machine.says("This was only a look: nothing was changed.")
    if not agreed(machine, is_not_to_ask, *((f"To delete it all, type: {DELETE_WORDS}\n", DELETE_WORDS) if options.data else ())):
        raise Failed("nothing was changed")
    agreed_to = agreed_to_delete(machine, strangers, is_not_to_ask)
    try:
        take_it_all_away(machine, options.data, agreed_to)
    except (Failed, OSError, KeyboardInterrupt):
        tell_of_a_cut_removal(machine)
        raise
    if any(path in machine.made() for path in going) or options.data and "account" in machine.record():
        again = "remove --data" if options.data else "remove"
        machine.says(f"What was left alone is named above and stays on the list in /{RECORD}. To try again: sudo ./install/install.sh {again}")
    machine.says("Arty is removed." if options.data else "Arty is removed. Your data is still in /srv/ai: install again to carry on with it.")
    return None


def tell_of_a_cut_removal(machine: Machine) -> None:
    if state_of_the_service(machine) in STOPPED:
        command = "sudo arty-install" if machine.at(COMMAND_LINK).is_symlink() else "sudo ./install/install.sh, in the folder of the version you installed"
        machine.says(f"The removal is not finished: {UNIT} is stopped. To start Arty again: {command}")


def state_of_the_service(machine: Machine) -> str:
    return machine.command("systemctl", "show", "--property=ActiveState", "--value", UNIT, may_fail=True).strip()


def take_it_all_away(machine: Machine, has_data_to_go: bool, agreed_to: frozenset[str] = frozenset()) -> None:
    machine.remember(step=REMOVING, release=None, before=None)
    stop_the_service(machine)
    for path in SERVICE_PLACES:
        take_away(machine, path, agreed_to)
    machine.command("systemctl", "daemon-reload")
    take_away(machine, RUNTIME, agreed_to)
    if has_data_to_go:
        machine.remember(behind_links=places_behind_links(machine) or None)
        for path in reversed(DATA_PLACES):
            take_away(machine, path, agreed_to)
        take_the_account_away(machine)
    for path in PROGRAM_PLACES:
        take_away(machine, path, agreed_to)
    if machine.made() or "account" in machine.record():
        machine.remember(step=None, port=None, copied=machine.record().get("copied") if PROGRAMS in machine.made() else None)
    else:
        machine.at(RECORD).unlink()


def is_the_service_ours(machine: Machine) -> bool:
    entry = machine.made().get(UNIT_FILE)
    return entry is not None and ("owner" in entry or not trouble_with(machine, UNIT_FILE))


def what_changed_the_service(machine: Machine) -> str:
    stays = Clearing(machine).look(UNIT_FILE) if is_the_service_ours(machine) else []
    return stays[0].told if stays and stays[0].may_go else ""


def name_to_keep_it(machine: Machine) -> str:
    names = itertools.chain([KEPT_UNIT_FILE], (f"{KEPT_UNIT_FILE}-{number}" for number in itertools.count(2)))
    return next(name for name in names if not os.path.lexists(machine.at(name)))


def stop_and_wait(machine: Machine) -> bool:
    is_ours = is_the_service_ours(machine)
    if is_ours:
        machine.command("systemctl", "stop", UNIT, may_fail=True)
    refuse_while_it_runs(machine, is_ours)
    return is_ours


def stop_the_service(machine: Machine) -> None:
    if not stop_and_wait(machine):
        return
    if changed := what_changed_the_service(machine):
        kept = name_to_keep_it(machine)
        os.replace(machine.at(UNIT_FILE), machine.at(kept))
        machine.says(f"{changed}, so it was kept as /{kept}")
    machine.command("systemctl", "disable", UNIT, may_fail=True)
    machine.at(START_LINK).unlink(missing_ok=True)


def refuse_while_it_runs(machine: Machine, is_ours: bool) -> None:
    if machine.is_rehearsal:
        return
    state = state_of_the_service(machine) if is_ours else ""
    running = [f"{UNIT} ({state or 'state not known'})"] if is_ours and state not in STOPPED else []
    found = found_account()
    if found and is_our_account(machine.record().get("account"), found):
        running += [f"process {number} of the account {ACCOUNT}" for number in processes_of(found.pw_uid)]
    if running:
        raise Failed(f"Arty still runs: {', '.join(running)}. Nothing more was changed: stop it, then run the same command again")


def processes_of(account_number: int) -> list[str]:
    return sorted(folder.name for folder in PROCESSES.glob("[0-9]*") if is_run_by(folder, account_number))


def is_run_by(process: Path, account_number: int) -> bool:
    try:
        accounts = ACCOUNTS_OF_A_PROCESS.search((process / "status").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False
    return bool(accounts) and str(account_number) in accounts[1].split() and not has_ended_or_is_in_a_container(process)


def has_ended_or_is_in_a_container(process: Path) -> bool:
    try:
        return not os.path.samefile(process / "root", "/")
    except (FileNotFoundError, ProcessLookupError):
        return True
    except OSError:
        return False


def surely_has_our_root(process: Path) -> bool:
    try:
        return os.path.samefile(process / "root", "/")
    except OSError:
        return False


def allow_deep_folders() -> None:
    if IS_LINUX:
        import resource
        most = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (most, most))


def take_away(machine: Machine, path: str, agreed_to: frozenset[str] = frozenset()) -> None:
    entry = machine.made().get(path)
    if entry is None:
        return
    if stays := Clearing(machine, agreed_to, deletes=True).look(path):
        for stay in stays:
            machine.says(f"Left alone: {stay.told}")
        return
    if entry["kind"] != FOLDER:
        beside(machine.at(path)).unlink(missing_ok=True)
    machine.remember_made(path, None)


def is_owned_by_the_account(machine: Machine) -> Callable[[Path], bool]:
    number = machine.record().get("account", {}).get("uid")
    return lambda place: owner_of(place) == number


def places_behind_links(machine: Machine) -> list[str]:
    is_the_accounts, known = is_owned_by_the_account(machine), machine.record().get("behind_links", [])
    tops = [machine.at(path) for path in (*DATA_PLACES, RUNTIME) if path in machine.made()]
    found = {str(place) for place in behind_links.led_to(tops, is_the_accounts)}
    return sorted(found | {place for place in known if behind_links.holds_files_of(Path(place), is_the_accounts)})


def told_of_files_of_the_account(place: str) -> str:
    return f"{place if place.isprintable() else ascii(place)} holds files of the account {ACCOUNT}"


def what_the_account_still_owns(machine: Machine) -> list[str]:
    is_the_accounts = is_owned_by_the_account(machine)
    left = [f"/{path}" for path in machine.made() if behind_links.holds_files_of(machine.at(path), is_the_accounts)]
    return [*left, *(places_behind_links(machine))]


def take_the_account_away(machine: Machine) -> None:
    kept = machine.record().get("account")
    if kept is None:
        return
    if machine.is_rehearsal:
        machine.command("userdel", ACCOUNT)
        return machine.remember(account=None)
    if owned := what_the_account_still_owns(machine):
        machine.says(f"Left alone: the account {ACCOUNT}, because it owns something that stays, and without it those files would have no owner:")
        for place in owned:
            machine.says(f"  - {told_of_files_of_the_account(place)}")
        return machine.says("Delete them, or give them to another account with chown, and the next removal takes the account away too.")
    found, group_number = found_account(), kept.get("gid")
    if found and is_our_account(kept, found):
        group_number = found.pw_gid
        machine.remember(account={"uid": found.pw_uid, "gid": group_number})
        machine.command("userdel", ACCOUNT)
    elif found:
        machine.says(f"Left alone: the account {ACCOUNT} is not the one this installer made")
    if found_account() is None and (group := found_group()) and group.gr_gid == group_number:
        machine.command("groupdel", ACCOUNT)
    return machine.remember(account=None, behind_links=None)


def port_number(text: str) -> int:
    if not text.isdigit() or not FIRST_FREE_PORT <= int(text) <= LAST_PORT:
        raise argparse.ArgumentTypeError(f"a port is a number from {FIRST_FREE_PORT} to {LAST_PORT}")
    return int(text)


def read_options(words: list[str]):
    reader = argparse.ArgumentParser(prog="arty-install", description="Installs, updates, changes and removes Arty's brain on this machine")
    reader.add_argument("--root", type=Path, default=Path("/"), help="rehearse in this empty folder: files are written there and no command is run")
    commands = reader.add_subparsers(dest="command")
    for name, action, told in (("install", install, "install, repair or update from this copy of Arty (the usual one)"),
                               ("setup", setup, "a new one-time code for the setup pages, also to change your answers"),
                               ("key", key, "show the key for the apps"), ("parts", parts, "list or add optional parts"),
                               ("apps", apps, "whether the apps may change Arty's settings, and switching that on or off"),
                               ("reach", reach, "who may reach Arty: this machine, or the home network"), ("status", status, "how it stands"),
                               ("check", check, "prove that Arty's account can't read your home folder, by trying it"),
                               ("remove", remove, "remove Arty and keep your data")):
        command = commands.add_parser(name, help=told)
        command.set_defaults(action=action)
        command.add_argument("--yes", action="store_true", help="don't ask")
    commands.choices["install"].add_argument("--port", type=port_number)
    commands.choices["install"].add_argument("--dry-run", action="store_true", help="only look and show the plan")
    commands.choices["install"].add_argument("--system", choices=(MACOS, WINDOWS), help="with --dry-run: show the steps for this system from any machine")
    commands.choices["parts"].add_argument("names", nargs="*")
    commands.choices["reach"].add_argument("who", choices=(MACHINE_ONLY, HOME))
    commands.choices["apps"].add_argument("switch", nargs="?", choices=(setup_code.ON, setup_code.OFF))
    commands.choices["remove"].add_argument("--data", action="store_true", help="also delete your data, after typing it out")
    commands.choices["remove"].add_argument("--dry-run", action="store_true", help="only look and show the plan")
    has_a_command = any(word in commands.choices for word in words) or not {"-h", "--help"}.isdisjoint(words)
    return reader.parse_args(words if has_a_command else with_install(words))


def with_install(words: list[str]) -> list[str]:
    at = words.index("--root") + 2 if "--root" in words else 0
    return [*words[:at], "install", *words[at:]]


def is_a_question(options) -> bool:
    return options.action is apps and not options.switch


@contextlib.contextmanager
def the_only_run(machine: Machine, options):
    is_a_look = options.action in (key, status, check) or options.action in (install, remove) and options.dry_run or is_a_question(options)
    if not IS_LINUX or is_a_look or not machine.is_rehearsal and os.geteuid() != 0:
        yield
        return
    import fcntl
    make_parents(machine.at(LOCK))
    handle = os.open(machine.at(LOCK), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failed("another run of arty-install is still going on: wait until it is done. Nothing was changed") from None
        yield
    finally:
        os.close(handle)


def other_system(options) -> str:
    if chosen := getattr(options, "system", None):
        return chosen
    return OTHER_SYSTEMS.get(sys.platform, "") if options.root == Path("/") else ""


def service_for(system: str):
    from arty_mac import Mac
    from arty_windows import Windows
    files, is_here = source_files(SOURCE), OTHER_SYSTEMS.get(sys.platform) == system
    root = Path(PureWindowsPath(system_tools.windows_folder()).anchor) if is_here and system == WINDOWS else Path("/")
    return {MACOS: Mac, WINDOWS: Windows}[system](Copy(files, release_name(files)), answers, root, is_here=is_here)


def run_on_another_system(system: str, options) -> None:
    service, is_a_dry_run = service_for(system), getattr(options, "dry_run", False)
    if not is_a_dry_run:
        service.refuse_without_rights()
    is_a_look = is_a_dry_run or options.action in (key, status, check) or is_a_question(options)
    with contextlib.nullcontext() if is_a_look else service.the_only_run():
        getattr(service, options.command)(options)


def main(words: list[str] | None = None) -> int:
    options = read_options(sys.argv[1:] if words is None else words)
    os.umask(0o022)
    machine = Machine(root=options.root if options.root == Path("/") else options.root.resolve())
    try:
        if system := other_system(options):
            run_on_another_system(system, options)
            return 0
        with the_only_run(machine, options):
            options.action(machine, options)
    except (Failed, OSError) as error:
        print(f"arty-install: {system_tools.printable(str(error))}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("arty-install: stopped", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
