import ctypes
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ADOPT_ORPHANS = 36
CAN_NOT_START = "ArtyCode's program can't be started"
CHILDREN_LISTS = "*/children"
ENDING_ROUNDS = 200
EMPTY_LOOKS_NEEDED = 2
ENDING_PAUSE_SECONDS = 0.05


def parent_of(process: Path) -> int:
    try:
        return int((process / "stat").read_text(errors="replace").rpartition(")")[2].split()[1])
    except OSError:
        return 0


def children() -> list[int]:
    if lists := list(Path("/proc/self/task").glob(CHILDREN_LISTS)):
        return [int(pid) for listed in lists for pid in listed.read_text().split()]
    return [int(process.name) for process in Path("/proc").glob("[0-9]*") if parent_of(process) == os.getpid()]


def end_with_the_brain() -> None:
    sys.stdin.buffer.read()
    empty_looks = 0
    for _ in range(ENDING_ROUNDS):
        left = children()
        empty_looks = 0 if left else empty_looks + 1
        if empty_looks == EMPTY_LOOKS_NEEDED:
            break
        for pid in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                continue
        time.sleep(ENDING_PAUSE_SECONDS)
    os._exit(1)


def main() -> None:
    if ctypes.CDLL(None).prctl(ADOPT_ORPHANS, 1, 0, 0, 0) != 0:
        sys.exit("this computer can't keep track of what ArtyCode starts")
    try:
        server = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
    except OSError as error:
        sys.exit(f"{CAN_NOT_START}: {error.strerror}")
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())
    threading.Thread(target=end_with_the_brain, daemon=True).start()
    server.wait()
    while True:
        try:
            os.wait()
        except ChildProcessError:
            signal.pause()


if __name__ == "__main__":
    main()
