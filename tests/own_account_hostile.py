import argparse
import collections
import contextlib
import json
import os
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import own_account_kills as kills  # noqa: E402
import test_own_account_script as rig  # noqa: E402

ARTY, DOCS = rig.ARTY_IDS, rig.DOCS_IDS
SERVICE_USERS, SERVICE_GROUPS = {ARTY[0], DOCS[0]}, {ARTY[1], DOCS[1]}
STATE, MEMORY, SETTINGS, KEYS = "srv/ai/brain/state", "srv/ai/memory", "srv/ai/brain/live-settings", "srv/ai/secrets/brain"
LOOKED_AT = ("srv/ai", "var/cache/arty", "run/arty")
CHOSEN_BY_ROOT = {f"{STATE}/big-disk": "/mnt/big-disk"}
MADE_BY_APPLY = "srv/ai/brain/shares"
MAY_BE_NEW = {"srv/ai/secrets/recall-left-out.key", MADE_BY_APPLY}
SET_ASIDE = ".set-aside-"
ACCESS_LIST = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in (
    (1, 7, 0xFFFFFFFF), (2, 7, 65534), (4, 0, 0xFFFFFFFF), (16, 7, 0xFFFFFFFF), (32, 0, 0xFFFFFFFF)))
JOURNAL_THAT_NAMES_ANOTHER = bytes.fromhex("d9d505f920a163d7")
GIANT = 1 << 40
MOST_SHOWN = 6
AFTERWARDS = ("undo", "reboot", "deploy", "apply")
SETTINGS_KINDS = (*rig.WRONG_SETTINGS.values(), "link", "pipe", "folder", "giant", "missing")
REFUSAL_IN_DEPLOY = re.compile(r"^\[ ! -e /var/backups/arty-own-account/now/unfinished \].*$", re.MULTILINE)


def give(path: Path, ids: tuple[int, int]) -> None:
    os.chown(path, *ids, follow_symlinks=False)


def written(path: Path, text: str | bytes, ids: tuple[int, int] = ARTY, mode: int = 0o600) -> Path:
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    path.chmod(mode)
    give(path, ids)
    return path


def linked(path: Path, target: str, ids: tuple[int, int] = ARTY) -> None:
    path.symlink_to(target)
    give(path, ids)


def folder_of(path: Path, ids: tuple[int, int] = ARTY) -> Path:
    path.mkdir(mode=0o700)
    give(path, ids)
    return path


def plant_settings(path: Path, kind: str, outside: Path) -> None:
    path.unlink()
    if kind == "link":
        linked(path, str(outside / "passwd"))
    elif kind == "pipe":
        os.mkfifo(path)
    elif kind == "folder":
        folder_of(path)
    elif kind == "giant":
        os.truncate(written(path, "{"), GIANT)
    elif kind != "missing":
        written(path, kind)


def plant(root: Path, outside: Path, settings: str) -> None:
    state, memory = root / STATE, root / MEMORY
    plant_settings(root / SETTINGS / "brain.json", settings, outside)
    for name in ("json.py", "own-apps.json", "brain.json.before-deploy"):
        written(root / SETTINGS / name, "raise SystemExit")
    written(root / KEYS / "brain.env", "BRAIN_HOST=0.0.0.0\nLD_PRELOAD=/srv/ai/brain/state/evil.so\n")
    linked(root / KEYS / "recall-left-out.key", str(outside / "passwd"))
    linked(state / "outbound.log", str(outside / "cron.d/made-up"))
    linked(state / "a", str(outside))
    written(state / "a?x=.db", "SQLite")
    linked(state / "a?x=.db-wal", str(outside / "passwd"))
    written(state / "chats.db", "rows")
    written(state / "chats.db-journal", b"/etc/passwd" + JOURNAL_THAT_NAMES_ANOTHER)
    for name in ("new\nline", "#", "%2e%2e", "-rf", "\x1b[2J", os.fsdecode(b"\xff\xfe")):
        written(state / name, name.encode(errors="surrogateescape"))
        linked(state / f"{name} link", "../../../../etc")
    os.link(outside / "passwd", state / "second name")
    os.mkfifo(state / "pipe.json")
    with socket.socket(socket.AF_UNIX) as made:
        made.bind(os.path.relpath(state / "socket"))
    os.truncate(written(state / "giant", ""), GIANT)
    written(state / "tool", "code", mode=0o6755)
    os.setxattr(written(state / "shared with others", "rows"), "system.posix_acl_access", ACCESS_LIST)
    os.setxattr(folder_of(state / "open folder"), "system.posix_acl_default", ACCESS_LIST)
    shutil.rmtree(state / "fail-cases")
    linked(state / "fail-cases", str(outside))
    (state / "arty.db").unlink()
    linked(state / "arty.db", str(outside / "passwd"))
    (state / "big-disk").unlink()
    linked(state / "big-disk", str(outside))
    linked(memory / "conversations", str(outside / "cron.d"))
    linked(root / "srv/ai/docs-library/new.db", str(outside / "passwd"), DOCS)
    linked(root / "srv/ai/mcp/ssh-control/config", str(outside / "passwd"))
    cache = root / "var/cache/arty"
    cache.mkdir(parents=True, exist_ok=True)
    give(cache, ARTY)
    linked(cache / "models", str(outside))


def plant_honest(root: Path) -> dict[str, bytes]:
    later = {f"{STATE}/arty.db": b"more rows", f"{STATE}/arty.db-wal": b"pages", f"{STATE}/fail-cases/two.json": b"{}", f"{MEMORY}/chats/one.json": b"{}",
             f"{MEMORY}/a name with ? # % and \n.md": b"text", "srv/ai/brain/files/new.png": bytes(range(256)), "srv/ai/brain/shares/one.html": b"<p>",
             "srv/ai/secrets/recall-left-out.key": b"key"}
    folder_of(root / MEMORY / "chats")
    for name, content in later.items():
        written(root / name.replace("srv/ai/secrets/", f"{KEYS}/"), content)
    return later


def everything_in(root: Path):
    waiting = [root / name for name in LOOKED_AT if (root / name).exists()]
    while waiting:
        path = waiting.pop()
        details = path.lstat()
        yield str(path.relative_to(root)), path, details
        if stat.S_ISDIR(details.st_mode) and SET_ASIDE not in path.name:
            waiting.extend(path.iterdir())


def what_is_wrong_with(name: str, path: Path, details: os.stat_result) -> str:
    if SET_ASIDE in path.name:
        return "" if (details.st_uid, details.st_gid, stat.S_IMODE(details.st_mode)) == (0, 0, 0o700) else "is set aside where others can change it"
    if stat.S_ISLNK(details.st_mode):
        return "" if CHOSEN_BY_ROOT.get(name) == os.readlink(path) else f"is a link to {os.readlink(path)}"
    if not stat.S_ISDIR(details.st_mode) and (not stat.S_ISREG(details.st_mode) or details.st_nlink != 1):
        return "is not a plain file with one name"
    if details.st_uid in SERVICE_USERS or details.st_gid in SERVICE_GROUPS:
        return "belongs to the account"
    if details.st_mode & (stat.S_ISUID | stat.S_ISGID):
        return "has special bits"
    return "has an access list" if any("posix_acl" in each for each in os.listxattr(path)) else ""


def processes_of_the_account() -> list[str]:
    found = []
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            text = status.read_text()
        except OSError:
            continue
        if int(re.search(r"^Uid:\s+(\d+)", text, re.MULTILINE).group(1)) in SERVICE_USERS and not re.search(r"^State:\s+Z", text, re.MULTILINE):
            found.append(status.parent.name)
    return found


def look(root: Path, original: Path) -> list[str]:
    found = [f"{name} {wrong}" for name, path, details in everything_in(root) if (wrong := what_is_wrong_with(name, path, details))]
    settings = root / rig.SETTINGS
    if settings.is_symlink() or not settings.is_file() or settings.read_bytes() != (original / rig.SETTINGS).read_bytes():
        found.append("the settings are not the ones from root")
    for folder in ("srv/ai/brain", "srv/ai/secrets", "srv/ai/mcp", "srv/ai/hub"):
        there = {f"{folder}/{path.name}" for path in (root / folder).iterdir() if SET_ASIDE not in path.name}
        found.extend(f"{name} is new" for name in there - {f"{folder}/{path.name}" for path in (original / folder).iterdir()} - MAY_BE_NEW)
    return [*found, *(f"process {process} of the account is alive" for process in processes_of_the_account())]


class HostileBench(kills.Bench):
    def prepare(self) -> None:
        (self.server.root / STATE / "big-disk").symlink_to("/mnt/big-disk")
        self.outside, self.seen = self.server.root / "var/outside", self.folder / "seen"
        (self.outside / "cron.d").mkdir(parents=True)
        (self.outside / "passwd").write_text("only root may write this")
        os.chdir(self.folder)
        os.environ["ON_START_AS_ROOT"] = f"{sys.executable} {__file__} --look {self.server.root} {self.folder}/original/server {self.seen}"
        self.lingering = None

    def close(self) -> None:
        self.server.close()
        os.chdir("/")
        subprocess.run(["umount", self.server.root], check=True)

    def steps_of(self, account: str) -> tuple[int, int]:
        self.begin("undo")
        if account == "honest":
            plant_honest(self.server.root)
        else:
            plant(self.server.root, self.outside, SETTINGS_KINDS[0])
        unchecked = len(look(self.server.root, self.folder / "original/server"))
        return self.run("undo", "none", 0)[1], unchecked

    def start_lingering(self) -> None:
        self.lingering = subprocess.Popen(["setpriv", "--reuid", str(ARTY[0]), "--regid", str(ARTY[1]), "--clear-groups", "sleep", "600"])

    def end_lingering(self) -> None:
        self.lingering.kill()
        self.lingering.wait()

    def reboot(self) -> None:
        self.end_lingering()
        for path in (self.server.stubs / "active").iterdir():
            path.unlink()
        self.start_everything()

    def start_everything(self) -> None:
        for unit in rig.RUNNING:
            subprocess.run(["systemctl", "start", unit], env=self.server.environment(), capture_output=True, check=False)

    def deploy(self) -> None:
        refusal = REFUSAL_IN_DEPLOY.search((rig.ROOT / "deploy.sh").read_text()).group(0).replace("/var/backups", f"{self.server.root}/var/backups")
        if subprocess.run(["bash", "-c", refusal], capture_output=True, check=False).returncode == 0:
            self.start_everything()

    def outcome_of(self, account: str, point: int, afterwards: str) -> list[str]:
        self.begin("undo")
        self.seen.write_text("")
        root = self.server.root
        if account == "honest":
            later = plant_honest(root)
        else:
            plant(root, self.outside, SETTINGS_KINDS[point % len(SETTINGS_KINDS)])
        self.start_lingering()
        self.run("undo", "SIGKILL" if point else "none", point)
        if afterwards in ("reboot", "deploy"):
            getattr(self, afterwards)()
        elif afterwards == "apply":
            self.run("apply", "none", 0)
        status = self.run("undo", "none", 0)[0]
        self.end_lingering()
        starts = self.seen.read_text().splitlines()
        wrong = [story for line in starts for story in json.loads(line)]
        if not starts:
            wrong.append("root's brain never started")
        if status != 0 or not self.services_run() or root.joinpath("etc/systemd/system/brain.service.d").exists():
            wrong.append(f"undo did not end: {status}, {self.server.running()}")
        if (self.outside / "passwd").read_text() != "only root may write this" or (self.outside / "passwd").stat().st_uid or list((self.outside / "cron.d").iterdir()):
            wrong.append("something outside was changed")
        return wrong + (self.lost_from_honest(later) if account == "honest" else [])

    def lost_from_honest(self, later: dict[str, bytes]) -> list[str]:
        now, before = everything_kept(self.server.root), everything_kept(self.folder / "original/server")
        folders = (f"{MEMORY}/chats", MADE_BY_APPLY)
        expected = {**before, **{name: (0o600, 0, 0, content) for name, content in later.items()}, **{name: (0o700, 0, 0, None) for name in folders}}
        expected[f"{STATE}/arty.db"] = (*before[f"{STATE}/arty.db"][:3], later[f"{STATE}/arty.db"])
        return [f"{name}: {expected.get(name)} became {now.get(name)}" for name in expected.keys() | now.keys() if expected.get(name) != now.get(name)]


def everything_kept(root: Path) -> dict:
    kept = {}
    for name, path, details in everything_in(root):
        content = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        kept[name] = (None if path.is_symlink() else stat.S_IMODE(details.st_mode), details.st_uid, details.st_gid, content)
    return {name: value for name, value in kept.items() if name.startswith("srv/")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--every", type=int, default=1)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--accounts", nargs="+", default=("hostile", "honest"))
    parser.add_argument("--afterwards", nargs="+", default=AFTERWARDS)
    known = parser.parse_args()
    runs, wrong, steps, unchecked = collections.Counter(), {}, {}, {}
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as folder:
        with contextlib.closing(HostileBench(Path(folder))) as bench:
            for account in known.accounts:
                steps[account], unchecked[account] = bench.steps_of(account)
                for afterwards in known.afterwards:
                    for point in (0, *range(known.first, steps[account] + 1, known.every)):
                        runs[f"{account} | {afterwards}"] += 1
                        found = bench.outcome_of(account, point, afterwards)
                        if found:
                            wrong[f"{account} | {point} | {afterwards}"] = found[:MOST_SHOWN]
    print(json.dumps({"runs": runs, "steps": steps, "seen before undo": unchecked, "wrong": wrong}, indent=1))
    return 1 if wrong else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--look"]:
        root, original, seen = map(Path, sys.argv[2:5])
        with seen.open("a") as handle:
            handle.write(f"{json.dumps(look(root, original))}\n")
        sys.exit(0)
    sys.exit(main())
