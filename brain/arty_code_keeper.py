import ctypes
import os
import signal
import subprocess
import sys

ADOPT_ORPHANS = 36


def main() -> None:
    if ctypes.CDLL(None).prctl(ADOPT_ORPHANS, 1, 0, 0, 0) != 0:
        sys.exit("this computer can't keep track of what ArtyCode starts")
    server = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())
    server.wait()
    while True:
        try:
            os.wait()
        except ChildProcessError:
            signal.pause()


if __name__ == "__main__":
    main()
