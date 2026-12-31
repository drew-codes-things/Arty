import contextlib
import http.client
import json
import logging
import os
import shutil
import threading
from pathlib import Path
from urllib.parse import urlsplit

import engine_extras
import home_engine
import private_files
import tryout_places
import web_host

from engine_extras import OK, HangUp, Place, Trouble

log = logging.getLogger("brain")

PULL_PATH = "/api/pull"
NOTE_SETTING, LIVE_NOTE = "MODEL_DOWNLOAD_FILE", "/srv/ai/brain/state/model-download.json"
MODELS_FOLDER = Path(os.environ.get("ARTY_ENGINE_MODELS", "/srv/ai/arty-engine/models"))
STALL_SECONDS, MOST_SECONDS = 300, 6 * 60 * 60
MOST_LINE_BYTES = 64 * 1024
MOST_BYTES = 10 ** 15
LEFT_FREE_BYTES = 10 ** 9
BYTES_PER_GB, BYTES_PER_MB = 10 ** 9, 10 ** 6
SUCCESS = "success"
PART_NAMES = ("digest", "status")

NOT_ANSWERING = "The engine isn't answering. Check that it is running."
ANOTHER_PROGRAM = "Arty can't read the engine's answer. It may be another program or another version of the engine."
STILL_DOWNLOADING = "Another download is still running. Wait until it is done, or cancel it."
NOT_DOWNLOADING = "That model isn't being downloaded any more."
NOT_NOTED = "Arty's server couldn't write its files, so nothing was downloaded. Its disk may be full."
GO_ON = "Download it again to go on where it stopped."
CANCELLED = f"You cancelled it. {GO_ON}"
BROKE_OFF = f"The download broke off. {GO_ON}"
STALLED = f"The engine sent nothing for {STALL_SECONDS // 60} minutes, so Arty hung up. {GO_ON}"
TOO_LONG = f"It took more than {MOST_SECONDS // 3600} hours, so Arty hung up. {GO_ON}"
RESTARTED = f"Arty was restarted in the middle of it. {GO_ON}"
STOPPED_EARLY = "The download stopped because of an error in Arty."


def size_words(size: int) -> str:
    if size >= BYTES_PER_GB:
        return f"{size / BYTES_PER_GB:.1f} GB"
    return f"{round(size / BYTES_PER_MB)} MB" if size >= BYTES_PER_MB else "less than 1 MB"


def no_room_words(needed: int, free: int) -> str:
    return (f"There is not enough room on the engine's disk: the download needs {size_words(needed)}, {size_words(free)} is free and "
            f"{size_words(LEFT_FREE_BYTES)} has to stay free. Nothing more is downloaded.")


def free_bytes(address: str) -> int | None:
    try:
        is_visible = web_host.is_this_machine(address) and MODELS_FOLDER.is_dir()
        return shutil.disk_usage(MODELS_FOLDER).free if is_visible else None
    except (OSError, web_host.UnclearAddress):
        return None


def in_our_words(trouble: Trouble) -> Trouble:
    ours = {engine_extras.NOT_ANSWERING: NOT_ANSWERING, engine_extras.ANOTHER_PROGRAM: ANOTHER_PROGRAM}
    return Trouble(trouble.status, ours.get(str(trouble), str(trouble)))


def part_in(line: dict) -> str:
    return next((line[name] for name in PART_NAMES if isinstance(line.get(name), str)), "")


def size_in(raw) -> int:
    return min(raw, MOST_BYTES) if type(raw) is int and raw > 0 else 0


class Pull:
    def __init__(self, place: Place, source: str, free: int | None):
        parts = urlsplit(place.address)
        make = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self.connection = make(parts.hostname, parts.port, timeout=STALL_SECONDS)
        self.line = HangUp(self.connection, MOST_SECONDS)
        self.path, self.headers, self.source = f"{parts.path.rstrip('/')}{PULL_PATH}", place.headers, source
        self.free, self.had_by_part, self.needed_by_part = free, {}, {}
        self.is_cancelled = False
        self.progress = {"total": 0, "completed": 0}

    def cancel(self) -> None:
        self.is_cancelled = True
        self.line.cut()

    def run(self) -> str:
        try:
            self.carry_out()
        except Trouble as trouble:
            message = str(in_our_words(trouble))
        except ConnectionRefusedError:
            message = NOT_ANSWERING
        except TimeoutError:
            message = TOO_LONG if self.line.is_late else STALLED
        except (OSError, http.client.HTTPException):
            message = BROKE_OFF
        else:
            return ""
        finally:
            self.line.timer.cancel()
            self.connection.close()
        return CANCELLED if self.is_cancelled else message

    def carry_out(self) -> None:
        self.line.connect()
        self.connection.request("POST", self.path, json.dumps({"model": self.source, "stream": True}).encode(),
                                {**self.headers, "Content-Type": "application/json"})
        with self.connection.getresponse() as response:
            if response.status != OK:
                raise engine_extras.refusal_of(response.status, response.read(home_engine.MOST_ERROR_BYTES))
            self.follow(response)

    def follow(self, response) -> None:
        while raw := response.readline(MOST_LINE_BYTES + 1):
            if len(raw) > MOST_LINE_BYTES:
                raise Trouble(503, ANOTHER_PROGRAM)
            line = engine_extras.parsed(raw)
            if line.get("error"):
                raise Trouble(409, engine_extras.in_its_words(engine_extras.cleaned(line["error"])))
            if line.get("status") == SUCCESS:
                return
            self.note(line)
        raise Trouble(503, TOO_LONG if self.line.is_late else BROKE_OFF)

    def note(self, line: dict) -> None:
        total, completed = (size_in(line.get(name)) for name in ("total", "completed"))
        if not total:
            return
        completed = min(completed, total)
        part = part_in(line)
        self.needed_by_part[part] = total - self.had_by_part.setdefault(part, completed)
        self.refuse_too_much(sum(self.needed_by_part.values()))
        self.progress = {"total": total, "completed": completed}

    def refuse_too_much(self, needed: int) -> None:
        if self.free is not None and needed + LEFT_FREE_BYTES > self.free:
            raise Trouble(409, no_room_words(needed, self.free))


def note_file() -> Path:
    return tryout_places.place(Path(os.environ.get(NOTE_SETTING, LIVE_NOTE)))


def cut_off_by_a_restart() -> dict | None:
    try:
        name = json.loads(note_file().read_text(encoding="utf-8"))["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {"name": name, "ok": False, "cancelled": False, "message": RESTARTED} if isinstance(name, str) else None


class Downloads:
    def __init__(self):
        self.lock = threading.Lock()
        self.running: tuple[str, Pull] | None = None
        self.last: dict | None = None

    def refuse_a_second(self) -> None:
        with self.lock:
            if self.running:
                raise Trouble(409, STILL_DOWNLOADING)

    def start(self, name: str, pull: Pull, when_done) -> None:
        with self.lock:
            if self.running:
                raise Trouble(409, STILL_DOWNLOADING)
            try:
                private_files.write_json(note_file(), {"name": name})
            except OSError:
                raise Trouble(503, NOT_NOTED) from None
            self.running, self.last = (name, pull), None
        threading.Thread(target=self.carry_out, args=(name, pull, when_done), name="model-download", daemon=True).start()

    def carry_out(self, name: str, pull: Pull, when_done) -> None:
        message = STOPPED_EARLY
        try:
            message = pull.run()
            with contextlib.suppress(Trouble):
                when_done()
        finally:
            log.info("downloading the model %s: %s", name, message or "done")
            with self.lock:
                self.running = None
                self.last = {"name": name, "ok": not message, "cancelled": message == CANCELLED, "message": message}
                note_file().unlink(missing_ok=True)

    def cancel(self, name) -> None:
        with self.lock:
            if self.running is None or self.running[0] != name:
                raise Trouble(409, NOT_DOWNLOADING)
            self.running[1].cancel()

    def shown(self) -> dict:
        with self.lock:
            if self.running:
                name, pull = self.running
                return {"downloading": {"name": name, **pull.progress}, "last_download": None}
            return {"downloading": None, "last_download": self.last or cut_off_by_a_restart()}
