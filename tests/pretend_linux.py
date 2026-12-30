import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "install" / "arty_install.py"
DEBIAN = 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\n'
ROOMY = {"memory_mb": 16000, "disk_free_mb": 50000, "cards": [{"name": "Made-up card", "memory_mb": 12288}]}
ROOT_ACCOUNT, ARTY_NUMBER, STRANGER_NUMBER = 0, 990, 1001
GOOD, NEWER, BROKEN = "good = 1\n", "newer = 1\n", "broken\n"
COPIED = ("brain/*.py", "install/arty_install.py", "services/brain.service", "services/own-account/brain.service.conf")
CHANGES = ("mkdir", "unlink", "rmdir", "replace", "rename", "symlink", "chmod")
SECONDS_A_LOOK_TAKES = 30


def loaded(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


installer = loaded("arty_install_under_test")


def options(**given) -> SimpleNamespace:
    return SimpleNamespace(**{"port": None, "yes": True, "dry_run": False, "data": False, "names": [], "who": "machine", **given})


def replacing(replace):
    def like_linux(source, target):
        if os.name == "nt" and os.path.islink(target):
            os.unlink(target)
        replace(source, target)
    return like_linux


def linking(symlink):
    def like_linux(source, target, *more, **named):
        symlink(os.path.normpath(source) if os.name == "nt" else source, target, *more, **named)
    return like_linux


class Cut(BaseException):
    pass


class PretendLinux:
    def __init__(self, root: Path):
        self.root = root
        self.account = self.group = self.loaded = self.running = None
        self.is_dead = False
        self.owners: dict[str, int] = {}
        self.groups: dict[str, int] = {}
        self.ran: list[tuple[str, ...]] = []
        self.steps, self.last_step = 0, None
        self.refuses = lambda words: False

    @property
    def is_enabled(self) -> bool:
        return bool(self.start_links())

    def start_links(self) -> list[Path]:
        return list((self.root / "etc/systemd/system").glob("*.wants/brain.service"))

    def step(self) -> None:
        if self.is_dead or self.steps == self.last_step:
            self.is_dead = True
            raise Cut
        self.steps += 1

    def cut_after(self, steps: int | None) -> None:
        self.steps, self.last_step, self.is_dead = 0, steps, False

    @staticmethod
    def name_of(place) -> str:
        return os.path.join(os.path.realpath(os.path.dirname(place)), os.path.basename(place))

    def owner_of(self, place) -> int:
        os.lstat(place)
        return self.owners.get(self.name_of(place), ROOT_ACCOUNT)

    def group_of(self, place) -> int:
        return self.groups.get(self.name_of(place), ROOT_ACCOUNT)

    def own(self, _, place, owner, group, mode) -> None:
        if not place.name.endswith(".arty-new"):
            self.step()
        self.owners[str(place)] = ROOT_ACCOUNT if owner == "root" else self.account.pw_uid
        self.groups[str(place)] = ROOT_ACCOUNT if group == "root" else self.account.pw_gid
        os.chmod(place, mode)

    def changing(self, name: str, change):
        def changed(*given, **more):
            if self.is_dead or more or name not in ("mkdir", "unlink") or os.path.lexists(given[0]) == (name == "unlink"):
                self.step()
            names = [self.name_of(place) for place in given[:2] if name in ("mkdir", "unlink", "rmdir", "replace") and not isinstance(place, int)]
            change(*given, **more)
            if name in ("mkdir", "unlink", "rmdir"):
                self.owners.pop(names[0], None)
            if name == "replace":
                self.owners[names[1]] = self.owners.pop(names[0], ROOT_ACCOUNT)
        return changed

    def add_account(self, uid=ARTY_NUMBER, shell="/usr/sbin/nologin", note="") -> None:
        self.account = SimpleNamespace(pw_uid=uid, pw_gid=uid, pw_shell=shell, pw_gecos=note)
        self.group = SimpleNamespace(gr_gid=uid)

    def on_disk(self) -> dict[str, str] | None:
        folder = self.root / "etc/systemd/system"
        if not (folder / "brain.service").is_file():
            return None
        return {path.relative_to(folder).as_posix(): path.read_text()
                for path in (folder / "brain.service", *sorted((folder / "brain.service.d").glob("*.conf")))}

    def run(self, words, **_):
        self.step()
        self.ran.append(tuple(words))
        code = 1 if self.refuses(words) else self.obey(*words) or 0
        return subprocess.CompletedProcess(words, code, self.state() if words[:2] == ("systemctl", "show") else "", "refused" if code else "")

    def state(self) -> str:
        return "active\n" if self.running else "inactive\n"

    def obey(self, program: str, *words: str) -> int | None:
        if program == "useradd":
            if self.account or self.group:
                return 9
            return self.add_account(note=words[words.index("--comment") + 1])
        if program == "userdel":
            if self.running:
                return 8
            self.account = self.group = None
        elif program == "groupdel":
            self.group = None
        elif program == "systemctl":
            return self.serve(*words)
        elif program == "runuser" and words[-1] == "again":
            (self.root / installer.SETUP_DONE).unlink(missing_ok=True)
        return None

    def serve(self, wish: str, *more: str) -> int | None:
        found = self.on_disk()
        if wish == "daemon-reload":
            self.loaded = found
        elif wish == "enable":
            if found is None:
                return 1
            if not self.is_enabled:
                (self.root / installer.START_LINK).parent.mkdir(exist_ok=True)
                (self.root / installer.START_LINK).symlink_to(f"/{installer.UNIT_FILE}")
        elif wish == "disable":
            self.running = None if "--now" in more else self.running
            for link in self.start_links():
                link.unlink()
        elif wish == "stop":
            self.running = None
        elif wish == "restart":
            self.loaded = self.loaded or found
            self.running = self.started() if self.loaded else None
        return None

    def started(self) -> dict:
        folder = self.root / installer.CURRENT
        return {"code": (folder / "brain/brain.py").read_text(), "units": self.loaded,
                "is_setting_up": not (self.root / installer.SETUP_DONE).exists()}

    def answers(self, port: int) -> bool:
        return bool(self.running) and self.running["code"] != BROKEN and f"BRAIN_PORT={port}\n" in "".join(self.running["units"].values())


class OnAPretendLinux(unittest.TestCase):
    def setUp(self):
        self.said: list[str] = []
        self.typed = "yes"
        self.fresh()

    def folder(self) -> Path:
        made = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(made.cleanup)
        return Path(made.name).resolve()

    def fresh(self) -> None:
        self.doCleanups()
        self.root = self.folder()
        self.linux = PretendLinux(self.root)
        self.machine = installer.Machine(root=self.root, run=self.linux.run, says=self.said.append)
        for path, text in {"etc/os-release": DEBIAN, "run/systemd/system/x": "", "opt/other/file": "mine", "usr/local/sbin/tool": "mine",
                           "etc/systemd/system/other.service": "mine", "var/cache/other/file": "mine"}.items():
            self.write(path, text)
        clock = count(step=SECONDS_A_LOOK_TAKES)
        changes = {name: getattr(os, name) for name in CHANGES}
        changes.update(replace=replacing(os.replace), symlink=linking(os.symlink))
        for target, name, value in (
                (installer.Machine, "is_rehearsal", False), (installer.Machine, "own", lambda *given: self.linux.own(*given)),
                (installer.machine_look, "look", lambda *_, **__: dict(ROOMY)), (installer, "owner_of", self.linux.owner_of), (installer, "group_of", self.linux.group_of),
                (installer, "found_account", lambda: self.linux.account), (installer, "found_group", lambda: self.linux.group),
                (installer, "answers", self.linux.answers), (installer.system_tools, "full_path", lambda name: name if name.startswith("/") else f"/usr/bin/{name}"), (installer, "is_port_free", lambda _: True),
                (installer, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None)),
                (installer, "COPIED", COPIED), (installer, "PROCESSES", self.folder()), (installer, "input", lambda _: self.typed), (installer.sys, "stdin", SimpleNamespace(isatty=lambda: True)),
                (installer.os, "geteuid", lambda: 0), (installer.os, "fsync", lambda _: None),
                *((installer.os, name, self.linux.changing(name, change)) for name, change in changes.items())):
            self.patch(target, name, value)
        self.use(GOOD)

    def patch(self, target, name, value) -> None:
        patched = mock.patch.object(target, name, value, create=True)
        patched.start()
        self.addCleanup(patched.stop)

    def write(self, path: str, text: str) -> None:
        home = next((folder for folder in installer.ACCOUNT_FOLDERS if path.startswith(f"{folder}/")), path)
        new = [place for place in (self.root / path, *(self.root / path).parents) if self.root / home in place.parents and not place.exists()]
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)
        self.linux.owners.update({str(place): ARTY_NUMBER for place in new})

    def use(self, brain: str) -> None:
        source = self.folder()
        for name in ("brain/brain.py", *COPIED[1:]):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, source / name)
        (source / "brain/brain.py").write_text(brain)
        self.patch(installer, "SOURCE", source)

    def install(self, **given) -> None:
        installer.install(self.machine, options(**given))

    def remove(self, **given) -> None:
        installer.remove(self.machine, options(**given))

    def everything(self) -> dict[str, tuple]:
        found = {}
        for path in sorted(self.root.rglob("*")):
            name = path.relative_to(self.root).as_posix()
            if path.is_symlink():
                found[name] = ("link", os.readlink(path))
            else:
                found[name] = ("folder" if path.is_dir() else path.read_bytes(), self.linux.owner_of(path))
        return found
