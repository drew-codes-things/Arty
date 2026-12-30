import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "brain"), str(Path(__file__).resolve().parent)]

import home_probe  # noqa: E402
import setup_code  # noqa: E402
import setup_state  # noqa: E402
import system_tools  # noqa: E402

NAME = "ArtyBrain"
STOP, INTERROGATE, SHUTDOWN, ASKED = 1, 4, 5, 200
STOPPED, STOP_PENDING, RUNNING = 1, 3, 4
OWN_PROCESS, TAKES_STOP_AND_SHUTDOWN = 0x10, 0x1 | 0x4
DONE, FAILED = 0, 1066
SECONDS_TO_END, SECONDS_BETWEEN_LOOKS = 30, 0.5
MILLISECONDS = 1000
MOST_LOG_BYTES = 10 * 1024 * 1024
QUESTION, ANSWER = "question.json", "data/answer.json"

log = logging.getLogger("arty.service")


def account_name() -> str:
    return subprocess.run([system_tools.windows_tool("whoami.exe")], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip().lower()


def look(asked: dict) -> dict:
    return {**home_probe.look(asked["own"], asked["places"]), "account": account_name()}


class Service:
    def __init__(self, reports: Callable[[int, int], None], home: Path, output=None):
        self.reports, self.home, self.output = reports, home, output
        self.is_stopping, self.state, self.code = threading.Event(), RUNNING, FAILED

    def tell(self, state: int, code: int = DONE) -> None:
        self.state = state
        self.reports(state, code)

    def control(self, wish: int) -> None:
        if wish in (STOP, SHUTDOWN):
            self.tell(STOP_PENDING)
            self.is_stopping.set()
        elif wish == ASKED:
            threading.Thread(target=self.answer, daemon=True).start()
        else:
            self.tell(self.state)

    def answer(self) -> None:
        try:
            asked = json.loads((self.home / QUESTION).read_text(encoding="utf-8"))
            found = {"said": setup_code.answer(asked["words"])} if "words" in asked else look(asked)
            with open(self.home / ANSWER, "r+", encoding="utf-8") as place:
                json.dump({**found, "number": asked["number"]}, place)
        except (OSError, ValueError, KeyError, setup_code.AlreadyDone):
            log.exception("a question of the installer could not be answered")

    def work(self) -> None:
        import easy_start
        try:
            self.code = easy_start.set_up_and_run(self.is_stopping, self.output)
        except Exception:
            log.exception("Arty stopped with an error")

    def main(self) -> None:
        worker = threading.Thread(target=self.work, daemon=True)
        worker.start()
        self.tell(RUNNING)
        was_set_up = setup_state.is_done()
        while worker.is_alive() and not self.is_stopping.wait(SECONDS_BETWEEN_LOOKS):
            was_set_up = was_set_up or setup_state.is_done()
        if self.is_stopping.is_set():
            worker.join(SECONDS_TO_END if was_set_up else SECONDS_BETWEEN_LOOKS)
            self.code = DONE
        self.tell(STOPPED, DONE if self.code == DONE else FAILED)


def run_under_windows(home: Path, output) -> None:
    import ctypes
    from ctypes import wintypes

    class Status(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in ("kind", "state", "takes", "code", "own_code", "checkpoint", "wait")]

    main_type = ctypes.WINFUNCTYPE(None, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR))
    control_type = ctypes.WINFUNCTYPE(wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID)

    class Entry(ctypes.Structure):
        _fields_ = [("name", wintypes.LPWSTR), ("main", main_type)]

    system = ctypes.WinDLL("advapi32", use_last_error=True)
    system.RegisterServiceCtrlHandlerExW.argtypes = [wintypes.LPCWSTR, control_type, wintypes.LPVOID]
    system.RegisterServiceCtrlHandlerExW.restype = wintypes.HANDLE
    system.SetServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(Status)]
    system.StartServiceCtrlDispatcherW.argtypes = [ctypes.POINTER(Entry)]
    kept = {}

    def reports(state: int, code: int) -> None:
        takes = TAKES_STOP_AND_SHUTDOWN if state == RUNNING else 0
        wait = SECONDS_TO_END * MILLISECONDS if state == STOP_PENDING else 0
        system.SetServiceStatus(kept["handle"], ctypes.byref(Status(OWN_PROCESS, state, takes, code, 0, 0, wait)))

    service = Service(reports, home, output)

    @control_type
    def control(wish, *_):
        service.control(wish)
        return DONE

    @main_type
    def main(*_):
        kept["handle"] = system.RegisterServiceCtrlHandlerExW(NAME, control, None)
        service.main()

    table = (Entry * 2)(Entry(NAME, main), Entry(None, main_type()))
    if not system.StartServiceCtrlDispatcherW(table):
        raise ctypes.WinError(ctypes.get_last_error())


def open_log(home: Path):
    place = home / "data/cache/arty.log"
    if place.exists() and place.stat().st_size > MOST_LOG_BYTES:
        os.replace(place, place.with_suffix(".old"))
    return open(place, "a", encoding="utf-8", buffering=1)


def start(home: Path, run=run_under_windows) -> None:
    os.environ.update(json.loads((home / "service.json").read_text(encoding="utf-8")))
    output = open_log(home)
    sys.stdout = sys.stderr = output
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(home, output)


if __name__ == "__main__":
    start(Path(sys.argv[1]))
    sys.stdout.flush()
    os._exit(DONE)
