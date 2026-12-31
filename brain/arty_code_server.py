import contextlib
import http.client
import json
import logging
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import arty_code
import secret_scrub

log = logging.getLogger("brain.arty_code_server")

MODE = "auto-edit"
KEPT_ENVIRONMENT = ("PATH", "LANG", "LC_ALL", "TZ")
JOB_MARK = "ARTY_CODE_JOB"
KEEPER = Path(__file__).with_name("arty_code_keeper.py")
ZOMBIE = "Z"
KEY_FILE = Path(".config", "arty-cli", "serve.key")
KEY = re.compile(r"[A-Za-z0-9._~+/=-]{32,512}")
LISTENS = re.compile(rb"ArtyCode API on http://127\.0\.0\.1:(\d{1,5})/v1 ")
OWN_ADDRESS = "http://127.0.0.1:{port}/v1"
SESSION_ID = re.compile(r"[A-Za-z0-9]{1,64}")
ENDED = "ended"
ACCEPTED = (http.client.OK, http.client.CREATED, http.client.ACCEPTED)
ANSWER_SECONDS = 15
START_SECONDS = 60
END_SECONDS = 20
OWN_END_SECONDS = 3
LOOK_SECONDS = 0.5
LEFTOVER_ROUNDS = 20
LEFTOVER_PAUSE_SECONDS = 0.05
EMPTY_LOOKS_NEEDED = 2
NOTE_BYTES = 2000
NOTES_KEPT = 3
REPLY_BYTES = 1024 * 1024
STILL_RUNNING = "I couldn't end everything it started. Still running: {names}."
TOO_SLOW = "ArtyCode took too long to answer"
LOST_TRACK = "What keeps track of the programs it starts was ended too soon, so one of them may still be running."


class TurnedDown(Exception):
    def __init__(self, status: int, said: str):
        super().__init__(f"it answered {status}")
        self.status = status
        self.said = said


class NotStarted(Exception):
    pass


class Stopped(Exception):
    pass


def never() -> bool:
    return False


def object_in(text: bytes) -> dict | None:
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


@contextlib.contextmanager
def cut_off_at(deadline: float, line: socket.socket, is_stopped: Callable[[], bool] = never):
    is_answered = threading.Event()
    cut_for: list[Exception] = []

    def cut_off(why: Exception) -> None:
        cut_for.append(why)
        with contextlib.suppress(OSError):
            socket.socket.shutdown(line, socket.SHUT_RDWR)

    def watch() -> None:
        while not is_answered.wait(LOOK_SECONDS):
            try:
                if is_stopped():
                    return cut_off(Stopped())
            except Exception as error:
                log.warning("couldn't see whether the job was stopped: %s", secret_scrub.error_text(error))
    timer = threading.Timer(max(0.0, deadline - time.monotonic()), cut_off, (TimeoutError(TOO_SLOW),))
    watcher = threading.Thread(target=watch, name="arty-code-watch")
    for thread in (timer, watcher):
        thread.daemon = True
        thread.start()
    try:
        yield
    finally:
        timer.cancel()
        is_answered.set()
        watcher.join(LOOK_SECONDS)
        if cut_for:
            raise cut_for[0]


@dataclass(frozen=True)
class Api:
    address: str
    key: str = field(repr=False)
    is_stopped: Callable[[], bool] = field(default=never, repr=False)

    def request(self, method: str, path: str, body: dict | None = None, seconds: float = ANSWER_SECONDS) -> tuple[http.client.HTTPConnection, Callable]:
        connection, root = arty_code.connection_to(self.address, seconds)
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        given = None if body is None else json.dumps(body).encode()
        return connection, lambda: connection.request(method, root.rstrip("/") + path, given, headers)

    def asked(self, method: str, path: str, body: dict | None = None, seconds: float = ANSWER_SECONDS,
              is_stopped: Callable[[], bool] = never) -> dict:
        deadline = time.monotonic() + seconds
        connection, send = self.request(method, path, body, seconds)
        try:
            connection.connect()
            with cut_off_at(deadline, connection.sock, is_stopped):
                send()
                response = connection.getresponse()
                reply = object_in(response.read(REPLY_BYTES)) or {}
        finally:
            connection.close()
        if response.status not in ACCEPTED:
            raise TurnedDown(response.status, str(reply.get("error") or ""))
        return reply


class Session:
    def __init__(self, api: Api, session_id: str):
        self.api = api
        self.id = session_id
        self.path = f"{arty_code.SESSIONS}/{session_id}"

    @classmethod
    def begun(cls, api: Api) -> "Session":
        made = api.asked("POST", arty_code.SESSIONS, {"mode": MODE}, is_stopped=api.is_stopped).get("id")
        if not isinstance(made, str) or not SESSION_ID.fullmatch(made):
            raise ValueError("ArtyCode's address didn't name the session it made")
        return cls(api, made)

    def hand_over(self, text: str) -> None:
        self.api.asked("POST", f"{self.path}/prompt", {"text": text}, is_stopped=self.api.is_stopped)

    def answer(self, request_id: str, is_allowed: bool) -> None:
        self.api.asked("POST", f"{self.path}/approvals", {"request_id": request_id, "allow": is_allowed}, is_stopped=self.api.is_stopped)

    def has_ended(self, seconds: float) -> bool:
        return self.api.asked("GET", self.path, seconds=seconds).get("state") == ENDED

    def end(self, seconds: float | None = None) -> bool:
        seconds = END_SECONDS if seconds is None else seconds
        deadline = time.monotonic() + seconds
        try:
            self.api.asked("DELETE", self.path, seconds=min(ANSWER_SECONDS, seconds))
            while (left := deadline - time.monotonic()) > 0:
                if self.has_ended(min(ANSWER_SECONDS, left)):
                    return True
                time.sleep(min(LOOK_SECONDS, left))
            return False
        except (OSError, http.client.HTTPException, TurnedDown) as error:
            if isinstance(error, TurnedDown) and error.status == http.client.NOT_FOUND:
                return True
            log.info("ArtyCode didn't say its session ended: %s", secret_scrub.error_text(error))
            return False


def marked_processes(mark: str) -> list[int]:
    wanted, found = f"{JOB_MARK}={mark}".encode(), []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            if wanted in (entry / "environ").read_bytes().split(b"\0"):
                found.append(int(entry.name))
        except OSError:
            continue
    return found


def name_and_parent(pid: str) -> tuple[str, int] | None:
    try:
        before, _, after = Path("/proc", pid, "stat").read_text(errors="replace").rpartition(")")
    except OSError:
        return None
    state, parent = after.split()[:2]
    return None if state == ZOMBIE else (before.partition("(")[2], int(parent))


def processes_under(top: int) -> list[int]:
    parents = {int(entry.name): found[1] for entry in Path("/proc").glob("[0-9]*") if (found := name_and_parent(entry.name))}
    under, layer = [], {top}
    while layer := {pid for pid, parent in parents.items() if parent in layer}:
        under += layer
    return under


def names_of(pids: set[int]) -> str:
    return ", ".join(f"{found[0]} ({pid})" for pid in sorted(pids) if (found := name_and_parent(str(pid))))


def key_of(home: str, owner: int) -> str:
    descriptor = os.open(Path(home, KEY_FILE), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, encoding="ascii", errors="replace") as handle:
        details = os.fstat(handle.fileno())
        if details.st_uid != owner or not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
            raise ValueError("ArtyCode's key file isn't a file of its own account")
        key = handle.read(NOTE_BYTES).strip()
    if not KEY.fullmatch(key):
        raise ValueError("ArtyCode's key file doesn't hold a key")
    secret_scrub.remember(key)
    return key


class StartedServer:
    is_elsewhere = False

    def __init__(self, place: arty_code.Place, folder: str):
        self.account = arty_code.account_of(place)
        self.mark = secrets.token_hex(16)
        self.port = 0
        self.notes: deque[str] = deque(maxlen=NOTES_KEPT)
        self.has_settled = threading.Event()
        kept = {name: os.environ[name] for name in KEPT_ENVIRONMENT if name in os.environ}
        own = {"HOME": self.account.pw_dir, "USER": self.account.pw_name, "LOGNAME": self.account.pw_name, JOB_MARK: self.mark}
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-c", KEEPER.read_text(), *place.command,
             "serve", "--port", "0", "--max-sessions", "1", "--permission-mode", MODE, "--project", folder],
            cwd=folder, env={**kept, **own}, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            start_new_session=True, **self.rights())
        self.reader = threading.Thread(target=self.read_notes, name="arty-code-notes", daemon=True)
        self.reader.start()

    def rights(self) -> dict:
        return {"user": self.account.pw_uid, "group": self.account.pw_gid, "extra_groups": []}

    def read_notes(self) -> None:
        is_at_a_start = True
        while line := self.process.stderr.readline(NOTE_BYTES):
            is_a_rest, is_at_a_start = not is_at_a_start, line.endswith(b"\n")
            if self.port or is_a_rest:
                continue
            if len(line) == NOTE_BYTES and not is_at_a_start:
                line = line.rpartition(b" ")[0]
            if found := LISTENS.match(line):
                self.port = int(found[1])
                self.has_settled.set()
            elif said := line.decode(errors="replace").strip():
                self.notes.append(said)
        self.has_settled.set()

    def api(self, is_stopped: Callable[[], bool]) -> Api | None:
        deadline = time.monotonic() + START_SECONDS
        while not self.has_settled.wait(LOOK_SECONDS) and time.monotonic() < deadline:
            if is_stopped():
                return None
        if not self.port:
            raise NotStarted("\n".join(self.notes))
        return Api(OWN_ADDRESS.format(port=self.port), key_of(self.account.pw_dir, self.account.pw_uid), is_stopped)

    def signal_all(self, number: int) -> None:
        try:
            os.killpg(self.process.pid, number)
        except ProcessLookupError:
            return

    def still_running(self) -> set[int]:
        return {*processes_under(self.process.pid), *marked_processes(self.mark)} - {self.process.pid}

    def end_what_it_started(self) -> str:
        empty_looks = 0
        for _ in range(LEFTOVER_ROUNDS):
            left = self.still_running()
            empty_looks = 0 if left else empty_looks + 1
            if empty_looks == EMPTY_LOOKS_NEEDED:
                return ""
            for pid in left:
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    continue
            time.sleep(LEFTOVER_PAUSE_SECONDS)
        names = names_of(self.still_running())
        return STILL_RUNNING.format(names=names) if names else ""

    def close(self) -> str:
        has_lost_track = self.process.poll() is not None
        left = self.end_what_it_started()
        self.signal_all(signal.SIGKILL)
        self.process.wait()
        self.process.stdin.close()
        self.reader.join(END_SECONDS)
        if not self.reader.is_alive():
            self.process.stderr.close()
        return left or (LOST_TRACK if has_lost_track else "")


class OtherServer:
    is_elsewhere = True

    def __init__(self, place: arty_code.Place, _folder: str):
        self.place = place

    def api(self, _is_stopped: Callable[[], bool]) -> Api:
        return Api(self.place.address, self.place.key())

    def close(self) -> str:
        return ""


def opened(place: arty_code.Place, folder: str) -> StartedServer | OtherServer:
    return StartedServer(place, folder) if place.command else OtherServer(place, folder)
