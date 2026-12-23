import argparse
import collections
import fcntl
import json
import os
import pty
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import termios
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_own_account_script as rig  # noqa: E402

COUNTED = ((os, ("open", "mkdir", "rmdir", "rename", "replace", "link", "symlink", "unlink", "chmod", "fchmod", "fchown", "fsync",
                 "ftruncate", "posix_fallocate", "setxattr", "removexattr")), (shutil, ("copyfile",)), (subprocess, ("run",)))
WAYS = ("SIGKILL", "SIGHUP", "SIGTERM", "closed terminal", "full disk")
STORIES = ("apply", "apply that fails", "undo")
CHILD_SECONDS = 90
DISK_BYTES = 6 * 1024 * 1024
NOT_COMPARED = ("var", "run", "filler")


def fill_the_disk() -> None:
    with open(Path(os.environ["ARTY_OWN_ACCOUNT_ROOT"]) / "filler", "wb", buffering=0) as handle:
        for size in (4096, 1):
            try:
                while handle.write(b"x" * size):
                    pass
            except OSError:
                continue


def close_the_terminal(asking: int, answered: int) -> None:
    os.write(asking, b"x")
    os.read(answered, 1)


class Child:
    def __init__(self, way: str, point: int, asking: int, answered: int):
        self.way, self.point, self.asking, self.answered = way, point, asking, answered
        self.seen, self.is_acting = 0, False

    def act(self) -> None:
        if self.way == "full disk":
            fill_the_disk()
        elif self.way == "closed terminal":
            close_the_terminal(self.asking, self.answered)
        else:
            os.kill(os.getpid(), signal.Signals[self.way])

    def counted(self, real):
        def call(*arguments, **options):
            if not self.is_acting:
                self.seen += 1
                if self.seen == self.point:
                    self.is_acting = True
                    self.act()
                    self.is_acting = False
            return real(*arguments, **options)
        return call

    def run(self, arguments: list[str]) -> int:
        script = rig.loaded()
        script.SECONDS_BETWEEN_LOOKS = 0.02
        for module, names in COUNTED:
            for name in names:
                setattr(module, name, self.counted(getattr(module, name)))
        status = script.main(arguments)
        os.write(self.asking, f" {self.seen}".encode())
        return status


def picture(root: Path) -> dict:
    found = {}
    for path in sorted(root.rglob("*")):
        name = str(path.relative_to(root))
        if name.split("/")[0] in NOT_COMPARED:
            continue
        details = path.lstat()
        kept = os.readlink(path) if path.is_symlink() else path.read_text() if path.is_file() else None
        found[name] = (None if path.is_symlink() else stat.S_IMODE(details.st_mode), details.st_uid, details.st_gid, kept)
    return found


class Bench:
    def __init__(self, folder: Path):
        self.folder = folder
        os.umask(0o022)
        (folder / "server").mkdir()
        subprocess.run(["mount", "-t", "tmpfs", "-o", f"size={DISK_BYTES},mode=755", "disk", folder / "server"], check=True)
        self.server = rig.Server(folder)
        self.pictures = {}
        self.prepare()
        self.keep("original")
        assert self.run("apply", "none", 0)[0] == 0
        self.keep("converted")

    def prepare(self) -> None:
        pass

    def keep(self, name: str) -> None:
        self.pictures[name] = picture(self.server.root)
        for part in ("server", "stubs"):
            shutil.copytree(self.folder / part, self.folder / name / part, symlinks=True)
        subprocess.run(["cp", "-a", "--no-target-directory", self.folder / "server", self.folder / name / "server"], check=True)

    def reset(self, name: str) -> None:
        for part in ("server", "stubs"):
            for path in (self.folder / part).iterdir():
                shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
            subprocess.run(["cp", "-a", "--no-target-directory", self.folder / name / part, self.folder / part], check=True)

    def run(self, story: str, way: str, point: int) -> tuple[int, int]:
        told, asking = os.pipe()
        answered, answer = os.pipe()
        master, slave = pty.openpty()
        words = [sys.executable, __file__, "--child", way, str(point), str(asking), str(answered), "--undo" if story == "undo" else "--apply"]

        def take_the_terminal():
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        child = subprocess.Popen(words, stdin=slave, stdout=slave, stderr=slave, env=self.server.environment(), pass_fds=(asking, answered),
                                 preexec_fn=take_the_terminal)
        for descriptor in (slave, asking, answered):
            os.close(descriptor)
        seen = b""
        while part := os.read(told, 64):
            if part.startswith(b"x"):
                os.close(master)
                master = None
                os.write(answer, b"x")
            seen += part.removeprefix(b"x")
        child.wait(CHILD_SECONDS)
        for descriptor in (told, answer, master):
            if descriptor is not None:
                os.close(descriptor)
        self.wait_for_what_it_started()
        return child.returncode, int(seen or 0)

    def wait_for_what_it_started(self) -> None:
        with (self.server.root / rig.LOCK).open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)

    def services_run(self) -> bool:
        return set(rig.RUNNING) <= set(self.server.running())

    def is_whole(self) -> bool:
        return picture(self.server.root) in self.pictures.values()

    def points(self, story: str) -> int:
        self.begin(story)
        return self.run(story, "none", 0)[1]

    def begin(self, story: str) -> None:
        self.server.breaks_when_converted = story == "apply that fails"
        self.reset("converted" if story == "undo" else "original")

    def outcome(self, story: str, way: str, point: int) -> str:
        self.begin(story)
        self.run(story, way, point)
        if self.services_run() and self.is_whole():
            return "services run"
        first = "" if self.services_run() else " (services were down)"
        (self.server.root / "filler").unlink(missing_ok=True)
        self.run(story, "none", 0)
        return f"one rerun brought them back{first}" if self.services_run() and self.is_whole() else "STUCK"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--every", type=int, default=1)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--ways", nargs="+", default=WAYS)
    parser.add_argument("--stories", nargs="+", default=STORIES)
    known = parser.parse_args()
    counts, stuck = collections.Counter(), []
    with tempfile.TemporaryDirectory() as folder:
        bench = Bench(Path(folder))
        for story in known.stories:
            total = bench.points(story)
            for way in known.ways:
                for point in range(known.first, total + 1, known.every):
                    outcome = bench.outcome(story, way, point)
                    counts[f"{story} | {way} | {outcome}"] += 1
                    if outcome == "STUCK":
                        stuck.append([story, way, point])
        bench.server.close()
        subprocess.run(["umount", Path(folder) / "server"], check=True)
    print(json.dumps({"runs": sum(counts.values()), "counts": counts, "stuck": stuck}, indent=1))
    return 1 if stuck else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        way, point, asking, answered, argument = sys.argv[2:7]
        sys.exit(Child(way, int(point), int(asking), int(answered)).run([argument]))
    sys.exit(main())
