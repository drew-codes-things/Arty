import json
import os
import queue
import struct
import subprocess
import threading
from pathlib import Path

from whatsapp_routes import MOST_FILE_BYTES, MessageRefused, RouteError, as_dict, as_text

STATE_FOLDER, PROGRAM, STATE_FILE = "linked", "helper", "state.db"
HELPER_VERSION = 1
LENGTHS = struct.Struct(">II")
MOST_HEADER_BYTES = 1 << 20
MOST_WAITING_MESSAGES = 100
STOPPING_SECONDS = 10
KEPT_SETTINGS = ("PATH", "HOME", "TMPDIR", "HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR")
STOPPED = "the link's helper has stopped"


class BadFrame(RouteError):
    pass


def helper_settings() -> dict[str, str]:
    return {name: os.environ[name] for name in KEPT_SETTINGS if name in os.environ}


def frame_of(header: dict, data: bytes = b"") -> bytes:
    written = json.dumps(header).encode()
    if len(written) > MOST_HEADER_BYTES or len(data) > MOST_FILE_BYTES:
        raise RouteError("that is too big to send")
    return LENGTHS.pack(len(written), len(data)) + written + data


def read_frame(source) -> tuple[dict, bytes] | None:
    lengths = source.read(LENGTHS.size)
    if len(lengths) < LENGTHS.size:
        return None
    header_bytes, data_bytes = LENGTHS.unpack(lengths)
    if header_bytes > MOST_HEADER_BYTES or data_bytes > MOST_FILE_BYTES:
        raise BadFrame("the link's helper sent too much at once")
    body = source.read(header_bytes + data_bytes)
    if len(body) < header_bytes + data_bytes:
        return None
    try:
        return as_dict(json.loads(body[:header_bytes])), body[header_bytes:]
    except (ValueError, RecursionError):
        raise BadFrame("the link's helper sent something I didn't understand") from None


class Helper:
    def __init__(self, folder: Path, job: str, tell):
        state = folder / STATE_FOLDER
        self.process = subprocess.Popen([state / PROGRAM, job, state], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env=helper_settings())
        self.tell, self.why = tell, ""
        self.messages: queue.SimpleQueue = queue.SimpleQueue()
        self.is_over = threading.Event()
        self.lock, self.writing = threading.Lock(), threading.Lock()
        self.calls: dict[int, queue.Queue] = {}
        self.last_call = 0
        self.listener = threading.Thread(target=self.listen, name="linked-helper", daemon=True)
        self.listener.start()

    def listen(self) -> None:
        try:
            while (frame := read_frame(self.process.stdout)) is not None:
                self.sort(*frame)
        except (OSError, ValueError) as error:
            self.why = self.why or str(error)
        finally:
            self.finish()

    def sort(self, header: dict, data: bytes) -> None:
        said = header.get("say")
        if said == "answer":
            with self.lock:
                waiting = self.calls.pop(header.get("call"), None)
            if waiting is not None:
                waiting.put((header, data))
        elif said == "message":
            if self.messages.qsize() >= MOST_WAITING_MESSAGES:
                raise BadFrame("the link's helper sent too many messages at once")
            self.messages.put(header)
        elif said == "ended":
            self.why = as_text(header.get("why"))
        elif said == "hello" and header.get("version") != HELPER_VERSION:
            self.why = "other_version"
            raise BadFrame(self.why)
        else:
            self.tell(header)

    def finish(self) -> None:
        self.process.kill()
        self.process.wait()
        self.is_over.set()
        with self.lock:
            waiting, self.calls = list(self.calls.values()), {}
        for call in waiting:
            call.put(({"why": STOPPED}, b""))
        self.messages.put(None)

    def next_message(self) -> dict | None:
        header = self.messages.get()
        return None if self.is_over.is_set() else header

    def write(self, header: dict, data: bytes = b"") -> None:
        frame = frame_of(header, data)
        try:
            with self.writing:
                self.process.stdin.write(frame)
                self.process.stdin.flush()
        except (OSError, ValueError):
            raise RouteError(STOPPED) from None

    def call(self, seconds: float, data: bytes = b"", **asked) -> tuple[dict, bytes]:
        answer: queue.Queue = queue.Queue(1)
        with self.lock:
            if self.is_over.is_set():
                raise RouteError(STOPPED)
            self.last_call += 1
            number = self.last_call
            self.calls[number] = answer
        too_late = threading.Timer(seconds, self.process.kill)
        too_late.daemon = True
        too_late.start()
        try:
            self.write({**asked, "call": number}, data)
            header, found = answer.get()
        finally:
            too_late.cancel()
            with self.lock:
                self.calls.pop(number, None)
        if why := as_text(header.get("why")):
            raise (MessageRefused if header.get("is_refused") is True else RouteError)(why)
        return header, found

    def stop(self) -> None:
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(STOPPING_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.listener.join(STOPPING_SECONDS)
