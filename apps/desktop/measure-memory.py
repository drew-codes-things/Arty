#!/usr/bin/env python3
import argparse
import array
import base64
import contextlib
import ctypes
import datetime
import http.server
import io
import json
import math
import os
import platform
import re
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import NamedTuple

SHELL, PAGE, PYTHON, MODELS = PARTS = ("window shell", "page", "Python part", "models")
IDLE, READY, TALKING, COMPUTER = STATES = ("idle", "models loaded, quiet", "talking", "using the computer")
MEGABYTE = 1024 * 1024
KILOBYTE = 1024
PYTHON_PROGRAM = re.compile(r"python[\d.]*w?(\.exe)?", re.I)
PAGE_PROGRAMS = {"WebKitWebProcess"}
CHROMIUM_TYPE = re.compile(r"(?:^|\s)--type=([\w-]+)")
SERVICE_PORT = 8765
SERVICE_START_SECONDS = 90
STOP_SECONDS = 10
CALL_SECONDS = 120
PR_SET_CHILD_SUBREAPER = 36
STOP_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))
START_TIME_AFTER_NAME = 19
RUSAGE_INFO_V0 = 0
RUSAGE_BYTES = 96
FOOTPRINT_OFFSET = 72
MICROPHONE_RATE = 16000
MICROPHONE_PIECE_SECONDS = 0.03
QUIET_SECONDS = 2.5
FLOAT_BYTES = 4
LISTEN_SECONDS = 15
TRIES_TO_BE_HEARD = 3
SPOKEN_QUESTION = "Hello Arty, please tell me what is on my list for today."
SPOKEN_ANSWER = "There are three things on your list today. The first one is at nine, and the other two can wait."
SCREEN_QUESTION = "Look at my screen and tell me what is open."
SCREEN_TOOL = "computer_look"
STAND_IN_KEY = "stand-in"
NO_SHARE = "the models are counted in the Python part"
WINDOWS_TREE = ("Get-CimInstance Win32_Process -Property CreationDate,ProcessId,ParentProcessId | "
                "Select-Object @{n='Started';e={$_.CreationDate.ToFileTimeUtc()}},ProcessId,ParentProcessId | ConvertTo-Json -Compress")
WINDOWS_NAMES = "Get-CimInstance Win32_Process -Filter '{ids}' | Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"
WINDOWS_MEMORY = ("Get-CimInstance Win32_PerfFormattedData_PerfProc_Process -Filter '{ids}' | "
                  "Select-Object IDProcess,WorkingSetPrivate | ConvertTo-Json -Compress")


class MeasureError(RuntimeError):
    pass


class Process(NamedTuple):
    pid: int
    parent: int
    name: str
    arguments: str
    memory: int
    swapped: int = 0
    readable: bool = True


def walk(roots: list[int], children: dict[int, list[int]]) -> dict[int, int]:
    found, waiting = {}, [(root, 0) for root in roots]
    while waiting:
        pid, parent = waiting.pop()
        if pid not in found:
            found[pid] = parent
            waiting += [(child, pid) for child in children.get(pid, [])]
    return found


def children_by_parent(pairs: list[tuple[int, int]]) -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    for pid, parent in pairs:
        children.setdefault(parent, []).append(pid)
    return children


class LinuxReader:
    measure = "PSS (each shared page is split between the programs that share it)"

    def children(self, pid: int) -> list[int]:
        found = []
        for listing in Path(f"/proc/{pid}/task").glob("*/children"):
            with contextlib.suppress(FileNotFoundError, ProcessLookupError):
                found += [int(child) for child in listing.read_text().split()]
        return found

    def tree(self, roots: list[int]) -> dict[int, int]:
        children, waiting = {}, list(roots)
        while waiting:
            pid = waiting.pop()
            if pid not in children:
                children[pid] = self.children(pid)
                waiting += children[pid]
        return walk(roots, children)

    def read(self, roots: list[int]) -> list[Process]:
        read = (self.read_one(pid, parent) for pid, parent in self.tree(roots).items())
        return [process for process in read if process]

    def read_one(self, pid: int, parent: int) -> Process | None:
        words = [f"process {pid}"]
        try:
            words = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").split("\0")
            sizes = dict(re.findall(r"^(Pss|SwapPss):\s+(\d+) kB", Path(f"/proc/{pid}/smaps_rollup").read_text(), re.M))
        except (FileNotFoundError, ProcessLookupError):
            return None
        except PermissionError:
            return Process(pid, parent, Path(words[0]).name, " ".join(words[1:]), 0, readable=False)
        if "Pss" not in sizes:
            return None
        return Process(pid, parent, Path(words[0]).name, " ".join(words[1:]) or words[0],
                       int(sizes["Pss"]) * KILOBYTE, int(sizes.get("SwapPss", 0)) * KILOBYTE)

    def started(self, pid: int) -> str | None:
        with contextlib.suppress(FileNotFoundError, ProcessLookupError):
            return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[START_TIME_AFTER_NAME]
        return None

    def programs(self) -> list[tuple[int, int, str]]:
        found = []
        for folder in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                if folder.stat().st_uid == os.getuid():
                    name = Path((folder / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")).name
                    found.append((int(folder.name), int((folder / "stat").read_text().rpartition(")")[2].split()[1]), name))
        return found


def footprint_in(usage: bytes) -> int:
    return int.from_bytes(usage[FOOTPRINT_OFFSET:FOOTPRINT_OFFSET + 8], "little")


class MacReader:
    measure = "footprint (what Activity Monitor shows as Memory)"

    def listing(self, *arguments: str) -> list[list[str]]:
        lines = subprocess.run(["ps", *arguments], capture_output=True, text=True, timeout=CALL_SECONDS).stdout.splitlines()
        return [line.split(None, 2) for line in lines if line.strip()]

    def tree(self, roots: list[int]) -> dict[int, int]:
        pairs = [(int(pid), int(parent)) for pid, parent in self.listing("-ax", "-o", "pid=", "-o", "ppid=")]
        present = {pid for pid, _parent in pairs}
        return {pid: parent for pid, parent in walk(roots, children_by_parent(pairs)).items() if pid in present}

    def read(self, roots: list[int]) -> list[Process]:
        return [process for process in (self.read_one(pid, parent) for pid, parent in self.tree(roots).items()) if process]

    def read_one(self, pid: int, parent: int) -> Process | None:
        name = " ".join(sum(self.listing("-o", "comm=", "-p", str(pid)), []))
        arguments = " ".join(sum(self.listing("-ww", "-o", "args=", "-p", str(pid)), []))
        library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        usage = ctypes.create_string_buffer(RUSAGE_BYTES)
        if library.proc_pid_rusage(pid, RUSAGE_INFO_V0, usage) != 0:
            if not name:
                return None
            return Process(pid, parent, Path(name).name, arguments, 0, readable=False)
        return Process(pid, parent, Path(name).name, arguments, footprint_in(usage.raw))

    def started(self, pid: int) -> str | None:
        return " ".join(sum(self.listing("-o", "lstart=", "-p", str(pid)), [])) or None

    def programs(self) -> list[tuple[int, int, str]]:
        return [(int(pid), int(parent), Path(name).name) for pid, parent, name in self.listing("-x", "-o", "pid=", "-o", "ppid=", "-o", "comm=")]


def rows_in(answer: str) -> list[dict]:
    rows = json.loads(answer) if answer.strip() else []
    return rows if isinstance(rows, list) else [rows]


class WindowsReader:
    measure = "private working set (what Task Manager shows as Memory)"

    def ask(self, script: str) -> list[dict]:
        ran = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=CALL_SECONDS)
        if ran.returncode != 0:
            raise MeasureError(f"Windows did not answer: {ran.stderr.strip()[:300]}")
        return rows_in(ran.stdout)

    def tree(self, roots: list[int]) -> dict[int, int]:
        rows = self.ask(WINDOWS_TREE)
        started = {row["ProcessId"]: row.get("Started") or 0 for row in rows}
        pairs = [(row["ProcessId"], row["ParentProcessId"]) for row in rows
                 if started.get(row["ParentProcessId"], 0) <= (started[row["ProcessId"]] or math.inf)]
        return {pid: parent for pid, parent in walk(roots, children_by_parent(pairs)).items() if pid in started}

    def read(self, roots: list[int]) -> list[Process]:
        tree = self.tree(roots)
        if not tree:
            return []
        rows = self.ask(WINDOWS_MEMORY.format(ids=" OR ".join(f"IDProcess={pid}" for pid in tree)))
        memory = {row["IDProcess"]: int(row["WorkingSetPrivate"]) for row in rows}
        names = self.ask(WINDOWS_NAMES.format(ids=" OR ".join(f"ProcessId={pid}" for pid in tree)))
        return [Process(pid, tree[pid], row["Name"], row["CommandLine"] or "", memory.get(pid, 0), readable=pid in memory)
                for row in names if (pid := row["ProcessId"]) in tree]

    def started(self, pid: int) -> int | None:
        return next((row["Started"] for row in self.ask(WINDOWS_TREE) if row["ProcessId"] == pid), None)

    def programs(self) -> list[tuple[int, int, str]]:
        return [(row["ProcessId"], row["ParentProcessId"], row["Name"])
                for row in self.ask(WINDOWS_TREE.replace("ParentProcessId", "ParentProcessId,Name"))]


def reader_for(system: str):
    readers = {"Linux": LinuxReader, "Darwin": MacReader, "Windows": WindowsReader}
    if system not in readers:
        raise MeasureError(f"{system} is not supported")
    return readers[system]()


def own_part(process: Process, model_programs: set[str]) -> str:
    kind = CHROMIUM_TYPE.search(process.arguments)
    if process.name in model_programs:
        return MODELS
    if process.name in PAGE_PROGRAMS or (kind and kind.group(1) == "renderer"):
        return PAGE
    if not kind and PYTHON_PROGRAM.fullmatch(process.name):
        return PYTHON
    return SHELL


def part_of(process: Process, everyone: dict[int, Process], roots: list[int], model_programs: set[str]) -> str:
    if process.pid in roots[:1]:
        return SHELL
    own = own_part(process, model_programs)
    parent = everyone.get(process.parent)
    if own == MODELS or parent is None:
        return own
    above = part_of(parent, everyone, roots, model_programs)
    return above if above in (PYTHON, MODELS) else own


def add_up(processes: list[Process], roots: list[int], model_programs: set[str]) -> dict[str, int]:
    everyone = {process.pid: process for process in processes}
    sums = dict.fromkeys(PARTS, 0)
    for process in processes:
        sums[part_of(process, everyone, roots, model_programs)] += process.memory
    return sums


def in_megabytes(size: float) -> float:
    return round(size / MEGABYTE, 1)


def take_readings(app, reader, count: int, every: float, model_programs: set[str], still_busy=lambda: None) -> dict:
    taken = []
    for number in range(count):
        if number:
            time.sleep(every)
        still_busy()
        roots = app.roots()
        processes = reader.read(roots)
        if not processes:
            raise MeasureError("the app is not running any more")
        if not any(process.readable for process in processes):
            raise MeasureError(f"the memory of process {roots[0]} may not be read")
        taken.append((add_up(processes, roots, model_programs), processes))
    totals = [sum(parts.values()) for parts, _processes in taken]
    return {"parts": {part: statistics.median(parts[part] for parts, _processes in taken) for part in PARTS},
            "total": statistics.median(totals), "lowest": min(totals), "highest": max(totals),
            "swapped": statistics.median(sum(process.swapped for process in processes) for _parts, processes in taken),
            "processes": len(taken[-1][1]),
            "not_readable": sorted({process.name for _parts, processes in taken for process in processes if not process.readable})}


def move_models_out(state: dict, inside_python: float) -> dict:
    moved = min(inside_python, state["parts"][PYTHON])
    parts = {**state["parts"], PYTHON: state["parts"][PYTHON] - moved, MODELS: state["parts"][MODELS] + moved}
    return {**state, "parts": parts}


def as_written(name: str, state: dict, note: str = "") -> dict:
    sizes = {key: in_megabytes(state[key]) for key in ("total", "lowest", "highest", "swapped")}
    return {"state": name, "parts": {part: in_megabytes(size) for part, size in state["parts"].items()},
            **sizes, "processes": state["processes"], "not_readable": state["not_readable"], "note": note}


class GivenApp:
    def __init__(self, pid: int):
        self.pid = pid

    def roots(self) -> list[int]:
        return [self.pid]


class StartedApp:
    def __init__(self, command: list[str], environment: dict[str, str], reader):
        self.reader = reader
        self.adopts_orphans = isinstance(reader, LinuxReader) and adopt_orphans()
        self.known_before = set(reader.children(os.getpid())) if self.adopts_orphans else set()
        try:
            self.process = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as error:
            raise MeasureError(f"the app could not be started: {error}") from error
        try:
            self.started = reader.started(self.process.pid)
        except BaseException:
            self.process.kill()
            raise

    def roots(self) -> list[int]:
        adopted = set(self.reader.children(os.getpid())) - self.known_before if self.adopts_orphans else set()
        return [self.process.pid, *sorted(adopted - {self.process.pid})]

    def stop(self) -> None:
        if platform.system() == "Windows":
            self.stop_on_windows()
            return
        self.send_until_gone(signal.SIGTERM, self.own_roots)
        self.send_until_gone(signal.SIGKILL, lambda: self.reader.tree(self.own_roots()))
        self.reap()
        left = ", ".join(f"{process.pid} {process.name}" for process in self.running())
        if left:
            print(f"Could not be stopped and still running: {left}", file=sys.stderr)

    def stop_on_windows(self) -> None:
        try:
            if self.may_still_be_the_app():
                subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], capture_output=True, timeout=CALL_SECONDS)
        finally:
            self.process.kill()
            self.process.wait(STOP_SECONDS)

    def may_still_be_the_app(self) -> bool:
        try:
            return self.is_still(self.process.pid, self.started)
        except (MeasureError, OSError, subprocess.SubprocessError, ValueError) as error:
            print(f"The start time of process {self.process.pid} could not be read, so it is ended with its helpers: {error}", file=sys.stderr)
            return True

    def is_still(self, pid: int, started) -> bool:
        return started is not None and self.reader.started(pid) == started

    def own_roots(self) -> list[int]:
        return [pid for pid in self.roots() if pid != self.process.pid or self.is_still(pid, self.started)]

    def running(self) -> list[Process]:
        return self.reader.read(self.own_roots())

    def with_start_times(self, targets) -> set[tuple]:
        started = {pid: self.reader.started(pid) for pid in targets()}
        return {(pid, started[pid]) for pid in targets() if pid in started}

    def send_until_gone(self, number: int, targets) -> None:
        asked: set[tuple] = set()
        deadline = time.monotonic() + STOP_SECONDS
        while time.monotonic() < deadline and self.running():
            for pid, started in self.with_start_times(targets) - asked:
                if self.is_still(pid, started):
                    send(pid, number)
                asked.add((pid, started))
            self.reap()
            time.sleep(0.2)

    def reap(self) -> None:
        self.process.poll()
        for pid in self.roots()[1:]:
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, os.WNOHANG)


def adopt_orphans() -> bool:
    return ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0


def send(pid: int, number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, number)


def mounts_below(folder: Path) -> list[Path]:
    lines = Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines()
    points = [Path(re.sub(r"\\([0-7]{3})", lambda escaped: chr(int(escaped[1], 8)), line.split()[4])) for line in lines]
    return [point for point in reversed(points) if point.is_relative_to(folder)]


def unmount_below(folder: Path) -> None:
    program = shutil.which("fusermount3") or shutil.which("fusermount")
    for point in mounts_below(folder) if program else []:
        with contextlib.suppress(subprocess.TimeoutExpired):
            subprocess.run([program, "-u", "-z", str(point)], capture_output=True, timeout=CALL_SECONDS)


def remove_profile(folder: Path) -> None:
    if platform.system() == "Linux":
        unmount_below(folder)
        still_mounted = ", ".join(str(point) for point in mounts_below(folder))
        if still_mounted:
            raise MeasureError(f"the temporary folder {folder} was left, because {still_mounted} could not be unmounted. "
                               "Unmount that first, then delete the folder")
    shutil.rmtree(folder, ignore_errors=True)


class StandInBrain:
    def __init__(self):
        self.pictures = 0
        brain = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def do_GET(self):
                self.send_error(404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not self.path.endswith("/chat/completions"):
                    self.send_error(404)
                elif body.get("stream"):
                    self.answer("text/event-stream", brain.streamed(body["messages"]))
                else:
                    brain.pictures += 1
                    self.answer("application/json", json.dumps(whole_answer(SPOKEN_ANSWER)))

            def answer(self, kind: str, text: str):
                data = text.encode()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def streamed(self, messages: list[dict]) -> str:
        last = messages[-1]
        wants_the_screen = last["role"] == "user" and SCREEN_QUESTION in str(last["content"])
        call = {"index": 0, "id": "look", "type": "function", "function": {"name": SCREEN_TOOL, "arguments": "{}"}}
        delta = {"tool_calls": [call]} if wants_the_screen else {"content": SPOKEN_ANSWER}
        return f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta}]})}\n\ndata: [DONE]\n\n"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def whole_answer(text: str) -> dict:
    return {"id": "stand-in", "object": "chat.completion", "created": 0, "model": "stand-in",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}]}


def as_microphone_sound(wav: bytes) -> bytes:
    with wave.open(io.BytesIO(wav)) as recording:
        rate, channels = recording.getframerate(), recording.getnchannels()
        samples = array.array("h", recording.readframes(recording.getnframes()))[::channels]
    count = len(samples) * MICROPHONE_RATE // rate
    heard = array.array("f", (samples[number * rate // MICROPHONE_RATE] / 32768 for number in range(count)))
    return heard.tobytes() + bytes(int(QUIET_SECONDS * MICROPHONE_RATE) * FLOAT_BYTES)


class StandInMicrophone:
    def __init__(self, folder: Path):
        self.pipe = folder / "microphone"
        self.sound = bytes(MICROPHONE_RATE * FLOAT_BYTES)
        self.closed = threading.Event()
        os.mkfifo(self.pipe)
        (folder / ".asoundrc").write_text('pcm.!default { type file file "/dev/null" infile '
                                          f'"{self.pipe}" format "raw" slave {{ pcm null }} }}\n')
        self.end = os.open(self.pipe, os.O_RDWR | os.O_NONBLOCK)
        self.thread = threading.Thread(target=self.feed, daemon=True)
        self.thread.start()

    def feed(self) -> None:
        size = int(MICROPHONE_RATE * MICROPHONE_PIECE_SECONDS) * FLOAT_BYTES
        sound, at = self.sound, 0
        while not self.closed.wait(MICROPHONE_PIECE_SECONDS):
            if sound is not self.sound:
                sound, at = self.sound, 0
            with contextlib.suppress(BlockingIOError):
                os.write(self.end, sound[at:at + size])
            at = (at + size) % len(sound)

    def close(self) -> None:
        self.closed.set()
        self.thread.join()
        os.close(self.end)


class PrivateBus:
    def __init__(self, folder: Path):
        self.address = f"unix:path={folder / 'run' / 'bus'}"
        settings = folder / "run" / "bus.conf"
        settings.write_text(f"<busconfig><type>session</type><listen>{self.address}</listen><policy context='default'>"
                            "<allow send_destination='*' eavesdrop='true'/><allow eavesdrop='true'/><allow own='*'/>"
                            "</policy></busconfig>")
        self.process = subprocess.Popen(["dbus-daemon", f"--config-file={settings}", "--nofork", "--nopidfile"],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(STOP_SECONDS)


def prepare_profile(folder: Path, brain_url: str) -> Path:
    data = folder / "data"
    for name in ("data", "run", "tmp"):
        (folder / name).mkdir(mode=0o700)
    settings = {"brain": {"base_url": brain_url, "api_key": STAND_IN_KEY, "model": "Arty"}, "computer": {"enabled": True},
                "tools": {"enabled": True}, "vision": {"enabled": True}, "asr": {"model": "base.en", "offline": True},
                "tts": {"provider": "kokoro"}}
    (data / "arty_config.yaml").write_text(json.dumps(settings))
    (data / "window-state.json").write_text(json.dumps({"updateCheck": False}))
    return data


def without_proxy_here(given: dict[str, str]) -> dict[str, str]:
    direct = given.get("no_proxy") or given.get("NO_PROXY") or ""
    if direct == "*" or not any(name.lower().endswith("_proxy") for name in given):
        return {}
    return dict.fromkeys(("no_proxy", "NO_PROXY"), f"{direct},127.0.0.1".lstrip(","))


def app_environment(folder: Path, given: dict[str, str]) -> dict[str, str]:
    kept = {name: value for name, value in given.items()
            if name not in ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY") and not name.startswith(("ARTY_", "XDG_"))}
    if "DISPLAY" in given:
        kept.setdefault("XAUTHORITY", str(Path(given.get("HOME", "")) / ".Xauthority"))
    places = dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(folder / "tmp"))
    return {**kept, **places, **without_proxy_here(given), "HOME": str(folder), "USERPROFILE": str(folder), "APPDATA": str(folder / "data"),
            "LOCALAPPDATA": str(folder / "data"), "XDG_RUNTIME_DIR": str(folder / "run"),
            "PULSE_SERVER": f"unix:{folder / 'run' / 'no-sound'}"}


class Service:
    without_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __init__(self, data: Path, port: int):
        self.token_file = data / ".arty_token"
        self.address = f"http://127.0.0.1:{port}"

    def open(self, route: str, body: dict | None = None):
        headers = {"X-Arty-Token": self.token_file.read_text().strip(), "Content-Type": "application/json"}
        data = None if body is None else json.dumps(body).encode()
        return self.without_proxy.open(urllib.request.Request(self.address + route, data, headers), timeout=CALL_SECONDS)

    def ask(self, route: str, body: dict | None = None) -> dict:
        try:
            with self.open(route, body) as answer:
                return json.load(answer)
        except (OSError, ValueError) as error:
            raise MeasureError(f"{route} did not answer: {error}") from error

    def events(self, route: str, body: dict | None = None) -> list[dict]:
        try:
            with self.open(route, body) as answer:
                events = [json.loads(line) for line in answer if line.strip()]
        except (OSError, ValueError) as error:
            raise MeasureError(f"{route} did not answer: {error}") from error
        for event in events:
            if event.get("type") in ("error", "confirm") or event.get("error"):
                raise MeasureError(f"{route}: {event.get('message') or event.get('error') or event.get('text')}")
        return events

    def answers(self) -> bool:
        if not self.token_file.exists():
            return False
        try:
            return bool(self.ask("/health").get("ok"))
        except MeasureError:
            return False


def port_is_taken(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def talk(service: Service, listens: bool) -> None:
    for _try in range(TRIES_TO_BE_HEARD):
        events = (service.events(f"/listen/auto?max_seconds={LISTEN_SECONDS}") if listens
                  else service.events("/chat/stream", {"text": SPOKEN_QUESTION, "speak": True}))
        if any(event.get("audio") for event in events):
            return
    raise MeasureError("the app never spoke an answer")


def use_the_computer(service: Service, brain: StandInBrain) -> None:
    before = brain.pictures
    service.events("/chat/stream", {"text": SCREEN_QUESTION, "speak": False})
    if brain.pictures == before:
        raise MeasureError("the app sent no picture of the screen; it does not send an empty or all dark one")


class KeptBusy:
    def __init__(self, act):
        self.act, self.problem, self.done = act, None, threading.Event()
        act()
        self.thread = threading.Thread(target=self.repeat, daemon=True)

    def repeat(self) -> None:
        while not self.done.is_set() and self.problem is None:
            try:
                self.act()
            except MeasureError as error:
                self.problem = error

    def check(self) -> None:
        if self.problem:
            raise self.problem

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, kind, *problem):
        self.done.set()
        if kind is not KeyboardInterrupt:
            self.thread.join()


class Measuring:
    def __init__(self, app, reader, options):
        self.app, self.reader, self.options = app, reader, options
        self.states, self.not_measured = [], []

    def read(self, still_busy=lambda: None) -> dict:
        return take_readings(self.app, self.reader, self.options.readings, self.options.every,
                             set(self.options.model_program), still_busy)

    def given(self) -> None:
        for name in self.options.states:
            if name != IDLE:
                input(f"Get the app to this state and keep it there: {name}. Then press Enter. ")
            self.states.append(as_written(name, self.read(), NO_SHARE))

    def started(self, service: Service, brain: StandInBrain, microphone: StandInMicrophone | None) -> None:
        has_service = self.wait_for(service)
        time.sleep(self.options.settle)
        idle = self.read()
        self.states.append(as_written(IDLE, idle))
        if not has_service:
            self.leave_out((READY, TALKING, COMPUTER), "the app's local service did not answer in the temporary profile")
            return
        try:
            service.ask("/warmup", {})
        except MeasureError as error:
            self.leave_out((READY, TALKING, COMPUTER), str(error))
            return
        time.sleep(self.options.settle)
        ready = self.read()
        models = max(0, ready["parts"][PYTHON] - idle["parts"][PYTHON])
        self.states.append(as_written(READY, move_models_out(ready, models)))
        hearing = "heard through a stand-in microphone" if microphone else "typed, not heard: no stand-in microphone on this system"
        self.busy(TALKING, models, lambda: self.talk(service, microphone), hearing)
        self.busy(COMPUTER, models, lambda: use_the_computer(service, brain), "looks at the screen, never clicks or types")

    def wait_for(self, service: Service) -> bool:
        deadline = time.monotonic() + self.options.wait
        while time.monotonic() < deadline:
            if service.answers():
                return True
            if not self.reader.read(self.app.roots()):
                raise MeasureError("the app stopped while it was starting")
            time.sleep(0.5)
        return False

    def talk(self, service: Service, microphone: StandInMicrophone | None) -> None:
        if microphone and not microphone.sound.strip(b"\0"):
            microphone.sound = as_microphone_sound(base64.b64decode(service.ask("/say", {"text": SPOKEN_QUESTION})["audio"] or ""))
        talk(service, bool(microphone))

    def busy(self, name: str, models: float, act, note: str) -> None:
        try:
            with KeptBusy(act) as kept:
                state = self.read(kept.check)
        except MeasureError as error:
            self.leave_out((name,), str(error))
            return
        self.states.append(as_written(name, move_models_out(state, models), note))

    def leave_out(self, names: tuple[str, ...], reason: str) -> None:
        self.not_measured += [{"state": name, "reason": reason} for name in names]


def bytes_in(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum((Path(folder) / name).lstat().st_size for folder, _folders, names in os.walk(path) for name in names)


def disk_size(path: Path) -> dict:
    total = bytes_in(path)
    backends = [folder for folder in (path / "resources" / "backend", path / "Contents" / "Resources" / "backend") if folder.is_dir()]
    if not backends:
        return {"total": in_megabytes(total)}
    models = bytes_in(backends[0] / "models")
    behind = bytes_in(backends[0]) - models
    return {"total": in_megabytes(total), "window shell and page": in_megabytes(total - behind - models),
            PYTHON: in_megabytes(behind), MODELS: in_megabytes(models)}


def installed_at(program: str) -> Path | None:
    found = shutil.which(program)
    if found is None:
        return None
    path = Path(found).resolve()
    bundle = next((folder for folder in path.parents if folder.suffix == ".app"), None)
    if bundle or path.suffix == ".AppImage":
        return bundle or path
    return path.parent if (path.parent / "resources").is_dir() else None


def total_memory() -> float | None:
    if platform.system() == "Windows":
        rows = WindowsReader().ask("Get-CimInstance Win32_ComputerSystem | Select-Object TotalPhysicalMemory | ConvertTo-Json")
        return in_megabytes(rows[0]["TotalPhysicalMemory"])
    return in_megabytes(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))


def this_machine() -> dict:
    return {"system": platform.system(), "release": platform.release(), "processor": platform.machine(),
            "processor threads": os.cpu_count(), "memory": total_memory()}


def as_table(report: dict) -> str:
    rows = [("MB", *PARTS, "total", "lowest to highest")]
    rows += [(state["state"], *(f"{state['parts'][part]:.0f}" for part in PARTS), f"{state['total']:.0f}",
              f"{state['lowest']:.0f} to {state['highest']:.0f}") for state in report["states"]]
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(width) if not column else cell.rjust(width) for column, (cell, width) in enumerate(zip(row, widths)))
             for row in rows]
    lines += [f"{state['state']}: {state['swapped']:.0f} MB more is swapped out" for state in report["states"] if state["swapped"] >= 1]
    lines += [f"{state['state']}: not readable, so not counted: {', '.join(state['not_readable'])}"
              for state in report["states"] if state["not_readable"]]
    lines += [f"{state['state']}: {state['note']}" for state in report["states"] if state["note"]]
    lines += [f"{left['state']}: not measured, {left['reason']}" for left in report["not_measured"]]
    if report["disk"]:
        lines.append("on disk: " + ", ".join(f"{part} {size:.0f} MB" for part, size in report["disk"].items()))
    return "\n".join(lines)


def list_programs(reader, wanted: str) -> str:
    fits = {pid: (parent, name) for pid, parent, name in reader.programs() if wanted.lower() in name.lower() and pid != os.getpid()}
    first = [f"{pid}  {name}" for pid, (parent, name) in sorted(fits.items()) if parent not in fits]
    return "\n".join(first) or f"no program of yours has {wanted!r} in its name"


def measure_given(options, reader) -> Measuring:
    measuring = Measuring(GivenApp(options.pid), reader, options)
    measuring.given()
    return measuring


def measure_started(options, reader) -> Measuring:
    if port_is_taken(options.port):
        raise MeasureError(f"something already answers on port {options.port}. Quit Arty Desktop first, or measure it with --pid")
    noted = []
    with contextlib.ExitStack() as cleanup:
        on_stop_signals(lambda number, _frame: noted.append(number))
        folder = Path(tempfile.mkdtemp(prefix="arty-memory-")).resolve()
        cleanup.callback(remove_profile, folder)
        brain = StandInBrain()
        cleanup.callback(brain.close)
        microphone = StandInMicrophone(folder) if platform.system() == "Linux" else None
        if microphone:
            cleanup.callback(microphone.close)
        data = prepare_profile(folder, brain.url)
        environment = app_environment(folder, dict(os.environ))
        if platform.system() == "Linux" and shutil.which("dbus-daemon"):
            bus = PrivateBus(folder)
            cleanup.callback(bus.close)
            environment["DBUS_SESSION_BUS_ADDRESS"] = bus.address
        app = StartedApp([*options.command, f"--user-data-dir={data}"], environment, reader)
        cleanup.callback(app.stop)
        cleanup.callback(on_stop_signals, carry_on)
        on_stop_signals(stop_politely)
        if noted:
            raise KeyboardInterrupt
        measuring = Measuring(app, reader, options)
        measuring.started(Service(data, options.port), brain, microphone)
        return measuring


def read_options(arguments: list[str]):
    parser = argparse.ArgumentParser(description="Adds up the memory of one desktop app, all its processes together.")
    parser.add_argument("command", nargs="*", help="the app to start, in a temporary profile (put -- before it)")
    parser.add_argument("--pid", type=int, help="measure this running app instead of starting one; it is only read")
    parser.add_argument("--find", metavar="NAME", help="list your running programs with NAME in their name, and stop")
    parser.add_argument("--states", nargs="+", choices=(IDLE, TALKING, COMPUTER), default=[IDLE], help="with --pid: the states to measure")
    parser.add_argument("--readings", type=int, default=7, help="readings per state (default 7)")
    parser.add_argument("--every", type=float, default=1.0, help="seconds between readings (default 1)")
    parser.add_argument("--settle", type=float, default=15.0, help="seconds of rest before the quiet readings (default 15)")
    parser.add_argument("--wait", type=float, default=SERVICE_START_SECONDS, help="seconds to wait for the app's local service")
    parser.add_argument("--port", type=int, default=SERVICE_PORT, help="the port of the app's local service")
    parser.add_argument("--model-program", action="append", default=[], metavar="NAME", help="a program that only holds a model")
    parser.add_argument("--installed", type=Path, help="the app's file or folder, for its size on disk")
    parser.add_argument("--json", type=Path, help="where to write the numbers (default memory-<date and time>.json)")
    options = parser.parse_args(arguments)
    if [bool(options.command), options.pid is not None, options.find is not None].count(True) != 1:
        parser.error("give one of: a command to start, --pid or --find")
    if options.readings < 1:
        parser.error("--readings must be at least 1")
    return options


def report_on(options, reader) -> dict:
    now = datetime.datetime.now().astimezone()
    measuring = measure_given(options, reader) if options.pid is not None else measure_started(options, reader)
    installed = options.installed or (installed_at(options.command[0]) if options.command else None)
    return {"measured_at": now.isoformat(timespec="seconds"), "machine": this_machine(), "unit": "MB", "how": reader.measure,
            "app": Path(options.command[0]).name if options.command else "a running app", "readings": options.readings,
            "states": measuring.states, "not_measured": measuring.not_measured, "disk": disk_size(installed) if installed else {}}


def on_stop_signals(action) -> None:
    for number in STOP_SIGNALS:
        if signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, action)


def carry_on(_number, _frame) -> None:
    pass


def stop_politely(_number, _frame) -> None:
    on_stop_signals(carry_on)
    raise KeyboardInterrupt


def main(arguments: list[str]) -> int:
    options = read_options(arguments)
    on_stop_signals(stop_politely)
    try:
        reader = reader_for(platform.system())
        if options.find is not None:
            print(list_programs(reader, options.find))
            return 0
        report = report_on(options, reader)
    except MeasureError as error:
        print(f"Not measured: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped; nothing was written.", file=sys.stderr)
        return 1
    target = options.json or Path(f"memory-{datetime.datetime.now():%Y-%m-%d-%H%M%S}.json")
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(as_table(report))
    print(f"Written to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
