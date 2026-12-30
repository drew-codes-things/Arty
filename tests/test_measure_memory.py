import contextlib
import http.server
import importlib.util
import io
import itertools
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "apps" / "desktop" / "measure-memory.py"
ON_LINUX = sys.platform == "linux"
FUSERMOUNT = shutil.which("fusermount3") or shutil.which("fusermount")
START_SECONDS = 20
OWN_SIZE_AT_MOST = 25
SHELL_MB, HELPER_MB, PAGE_MB, PYTHON_MB, TOOL_MB, MODEL_MB, SHARED_MB = 10, 20, 40, 60, 15, 70, 64

SAY_READY = "import os; open(os.path.join(os.environ['READY_FOLDER'], 'ready-' + str(os.getpid())), 'w').close()"
HOLD = '''
import subprocess, sys, time
def hold(size):
    return bytearray(b"x") * (size * 1024 * 1024)
def start(size, *words, then=""):
    code = f"kept = bytearray(b'x') * ({size} * 1024 * 1024)\\n{then}\\n{SAY_READY}\\nimport time\\ntime.sleep(120)"
    return subprocess.Popen([sys.executable, "-c", code, *words])
'''.replace("{SAY_READY}", SAY_READY)
STAND_IN_APP = HOLD + f'''
kept = hold({SHELL_MB})
start({HELPER_MB}, "--type=gpu-process")
start({PAGE_MB}, "--type=renderer")
start({PYTHON_MB}, then="import subprocess, sys; subprocess.Popen([sys.executable, '-c', "
      "'kept = bytearray(b\\"x\\") * ({TOOL_MB} * 1024 * 1024); exec(__import__(\\"os\\").environ[\\"SAY_READY\\"]); import time; time.sleep(120)', '--type=renderer'])")
{SAY_READY}
time.sleep(120)
'''
SHARING_APP = '''
import mmap, os, sys, time
size = int(sys.argv[1]) * 1024 * 1024
shared = mmap.mmap(-1, size)
shared.write(b"x" * size)
for _ in range(3):
    if os.fork() == 0:
        total = sum(shared[at] for at in range(0, size, 4096))
        exec(os.environ["SAY_READY"])
        time.sleep(120)
exec(os.environ["SAY_READY"])
time.sleep(120)
'''
RESTARTING_APP = HOLD + f'''
start({PAGE_MB}, "--type=renderer", sys.argv[-1])
'''
APP_WITH_A_CLOSED_HELPER = HOLD + f'''
start({PAGE_MB}, "--type=renderer")
start(1, "closed-helper", then="import ctypes; ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)")
time.sleep(120)
'''
IGNORES_BEING_ASKED = "import signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); open(sys.argv[1], 'w').close(); time.sleep(120)"
APP_SLOW_TO_STOP = '''
import pathlib, signal, sys, time
folder = pathlib.Path(sys.argv[1])
def stop(number, frame):
    (folder / "asked").touch()
    time.sleep(2)
    sys.exit()
signal.signal(signal.SIGTERM, stop)
(folder / "ready").touch()
time.sleep(120)
'''
MOUNTING_APP = '''
import os, pathlib, socket, subprocess, sys, time
place = pathlib.Path(os.environ["TMPDIR"], ".mount_with space")
place.mkdir()
ours, theirs = socket.socketpair()
subprocess.run([sys.argv[1], "-o", "ro", "--", str(place)], check=True, pass_fds=[theirs.fileno()],
               env={**os.environ, "_FUSE_COMMFD": str(theirs.fileno())})
kept = socket.recv_fds(ours, 1, 1)
pathlib.Path(sys.argv[2], "mounted").write_text(str(place))
time.sleep(120)
'''
BIND_MOUNTING_APP = '''
import os, pathlib, subprocess, sys, time
place = pathlib.Path(os.environ["TMPDIR"], ".mount_kept")
place.mkdir()
subprocess.run(["mount", "--bind", sys.argv[1], str(place)], check=True)
time.sleep(120)
'''
TOOL_SIGNALLED_WHILE_STARTING = '''
import importlib.util, os, signal, subprocess, sys
spec = importlib.util.spec_from_file_location("measure_memory", sys.argv[1])
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
class Popen(subprocess.Popen):
    def __init__(self, command, **options):
        super().__init__(command, **options)
        if options.get("start_new_session"):
            os.kill(os.getpid(), int(sys.argv[2]))
subprocess.Popen = Popen
sys.exit(tool.main(sys.argv[3:]))
'''
APP_WITH_A_HELPER_THAT_IGNORES_BEING_ASKED = '''
import signal, subprocess, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
with open(sys.argv[1] + ".new", "w") as mark:
    mark.write(str(helper.pid))
__import__("os").rename(sys.argv[1] + ".new", sys.argv[1])
time.sleep(120)
'''
PS_THAT_READS_THE_REST_AS_A_HEADING = '''
import sys
columns = [word.partition("=")[0] for before, word in zip(sys.argv, sys.argv[1:]) if before.startswith("-") and before.endswith("o")]
for row in ({"pid": "5", "ppid": "1", "comm": "/Applications/Arty"}, {"pid": "6", "ppid": "5", "comm": "/usr/bin/python3"}):
    print(*(row[column] for column in columns))
'''
STAND_IN_SERVICE = '''
import base64, http.server, io, json, os, sys, time, urllib.request, wave
from pathlib import Path
port, voice_works = int(sys.argv[1]), sys.argv[2] == "speaks"
data = Path(next(word for word in sys.argv if word.startswith("--user-data-dir=")).partition("=")[2])
brain = json.loads((data / "arty_config.yaml").read_text())["brain"]["base_url"]
models = []
def spoken():
    sound = io.BytesIO()
    with wave.open(sound, "wb") as recording:
        recording.setnchannels(1); recording.setsampwidth(2); recording.setframerate(24000)
        recording.writeframes(b"\\x00\\x20" * 2400)
    return base64.b64encode(sound.getvalue()).decode()
def ask(body):
    urllib.request.urlopen(urllib.request.Request(brain + "/chat/completions", json.dumps(body).encode())).read()
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *words):
        pass
    def answer(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        allowed = self.headers.get("X-Arty-Token") == "made-up"
        if self.path == "/warmup":
            models.append(bytearray(b"x") * (MODEL_MB * 1024 * 1024))
        if self.path == "/chat/stream" and "screen" in body["text"]:
            ask({"stream": False, "messages": []})
        time.sleep(0.05)
        talks = "/listen" in self.path or "/chat" in self.path
        event = {"type": "chunk", "audio": spoken()} if voice_works else {"type": "error", "message": "no voice here"}
        reply = json.dumps(event if talks else {"ok": True, "audio": spoken()}) + "\\n"
        self.send_response(200 if allowed else 403); self.end_headers(); self.wfile.write(reply.encode())
    do_GET = do_POST = answer
server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
(data / ".arty_token").write_text("made-up")
server.serve_forever()
'''.replace("MODEL_MB", str(MODEL_MB))
APP_WITH_SERVICE = '''
import subprocess, sys, time
subprocess.Popen([sys.executable, sys.argv[1], *sys.argv[2:]])
time.sleep(120)
'''


def load_tool():
    spec = importlib.util.spec_from_file_location("measure_memory", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure_memory = load_tool()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def is_alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


def may_mount_in_a_namespace() -> bool:
    if not (ON_LINUX and shutil.which("unshare") and shutil.which("mount")):
        return False
    return subprocess.run(["unshare", "-rm", "mount", "--bind", "/tmp", "/tmp"], capture_output=True).returncode == 0


def hear_every_signal():
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, signal.SIG_DFL)


class WithAFolder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-measure-memory-"))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def program(self, name: str, text: str) -> str:
        path = self.folder / name
        path.write_text(text)
        return str(path)

    def assert_size(self, measured: float, held: float, most_beside: float = OWN_SIZE_AT_MOST):
        self.assertGreaterEqual(measured, held)
        self.assertLess(measured, held + most_beside)


@unittest.skipUnless(ON_LINUX, "reads /proc")
class SizesOfRunningPrograms(WithAFolder):
    def start(self, *command: str) -> int:
        environment = {**os.environ, "READY_FOLDER": str(self.folder), "SAY_READY": SAY_READY}
        process = subprocess.Popen([sys.executable, *command], start_new_session=True, env=environment)
        self.addCleanup(process.wait)
        self.addCleanup(os.killpg, process.pid, signal.SIGKILL)
        return process.pid

    def parts_once_ready(self, count: int, pid: int) -> dict:
        deadline = time.monotonic() + START_SECONDS
        while len(list(self.folder.glob("ready-*"))) < count:
            self.assertLess(time.monotonic(), deadline, "the stand-ins never got ready")
            time.sleep(0.05)
        processes = measure_memory.LinuxReader().read([pid])
        self.assertEqual(count, len(processes))
        return {part: size / measure_memory.MEGABYTE for part, size in measure_memory.add_up(processes, [pid], set()).items()}

    def test_each_process_is_counted_in_its_part(self):
        pid = self.start(self.program("app.py", STAND_IN_APP))
        parts = self.parts_once_ready(5, pid)
        self.assert_size(parts["window shell"], SHELL_MB + HELPER_MB)
        self.assert_size(parts["page"], PAGE_MB)
        self.assert_size(parts["Python part"], PYTHON_MB + TOOL_MB)
        self.assertEqual(0, parts["models"])

    def test_memory_shared_by_four_processes_is_counted_once(self):
        pid = self.start(self.program("sharing.py", SHARING_APP), str(SHARED_MB))
        parts = self.parts_once_ready(4, pid)
        self.assert_size(sum(parts.values()), SHARED_MB, 2 * OWN_SIZE_AT_MOST)

    def test_a_process_that_ended_is_left_out(self):
        ended = subprocess.Popen([sys.executable, "-c", ""])
        time.sleep(0.5)
        self.assertEqual([], measure_memory.LinuxReader().read([ended.pid]))
        ended.wait()
        self.assertEqual([], measure_memory.LinuxReader().read([ended.pid]))

    def test_a_given_app_is_only_read(self):
        pid = self.start(self.program("app.py", STAND_IN_APP))
        self.parts_once_ready(5, pid)
        target = self.folder / "given.json"
        ran = subprocess.run([sys.executable, str(SCRIPT), "--pid", str(pid), "--readings", "3", "--every", "0.1", "--json", str(target)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(0, ran.returncode, ran.stderr)
        state, = json.loads(target.read_text())["states"]
        self.assert_size(state["parts"]["page"], PAGE_MB)
        self.assertIn("idle: the models are counted in the Python part", ran.stdout)
        self.assertEqual(5, len(measure_memory.LinuxReader().read([pid])))


@unittest.skipUnless(ON_LINUX, "reads /proc")
class AnAppStartedByTheTool(WithAFolder):
    def run_tool(self, *arguments: str, port: int | None = None):
        target = self.folder / "numbers.json"
        ran = subprocess.run([sys.executable, str(SCRIPT), "--readings", "3", "--every", "0.1", "--settle", "0.5", "--wait", "20",
                              "--port", str(port or free_port()), "--json", str(target), *arguments],
                             capture_output=True, text=True, timeout=90,
                             env={**os.environ, "TMPDIR": str(self.folder), "READY_FOLDER": str(self.folder)})
        return ran, json.loads(target.read_text()) if target.exists() else None

    def measure_service(self, voice: str):
        port = free_port()
        app, service = self.program("app.py", APP_WITH_SERVICE), self.program("service.py", STAND_IN_SERVICE)
        ran, report = self.run_tool("--", sys.executable, app, service, str(port), voice, port=port)
        self.assertEqual(0, ran.returncode, ran.stderr)
        return ran.stdout, report

    def test_every_state_is_measured_and_the_models_are_told_apart(self):
        table, report = self.measure_service("speaks")
        self.assertEqual([], report["not_measured"])
        states = {state["state"]: state["parts"] for state in report["states"]}
        self.assertEqual(list(measure_memory.STATES), list(states))
        self.assertEqual(0, states["idle"]["models"])
        for name in measure_memory.STATES[1:]:
            with self.subTest(state=name):
                self.assert_size(states[name]["models"], MODEL_MB - 1)
                self.assertLess(states[name]["Python part"], MODEL_MB)
                self.assertIn(name, table)

    def test_a_state_the_app_could_not_reach_is_named_and_never_given_a_number(self):
        table, report = self.measure_service("silent")
        self.assertEqual(["idle", "models loaded, quiet"], [state["state"] for state in report["states"]])
        self.assertEqual({"talking", "using the computer"}, {left["state"] for left in report["not_measured"]})
        self.assertIn("talking: not measured, /listen/auto", table)
        self.assertIn("no voice here", table)

    def test_an_app_that_starts_itself_again_is_still_measured_and_stopped(self):
        ran, report = self.run_tool("--wait", "3", "--", sys.executable, self.program("restarting.py", RESTARTING_APP))
        self.assertEqual(0, ran.returncode, ran.stderr)
        self.assert_size(report["states"][0]["parts"]["page"], PAGE_MB)
        self.assertEqual([], self.still_running())

    @unittest.skipIf(ON_LINUX and os.geteuid() == 0, "root may read everything")
    def test_a_helper_that_may_not_be_read_is_named_and_the_app_is_stopped(self):
        ran, report = self.run_tool("--wait", "3", "--", sys.executable, self.program("app.py", APP_WITH_A_CLOSED_HELPER))
        self.assertEqual([], self.still_running())
        self.assertEqual(0, ran.returncode, ran.stderr)
        state, = report["states"]
        self.assertEqual([Path(sys.executable).name], state["not_readable"])
        self.assertEqual(3, state["processes"])
        self.assert_size(state["parts"]["page"], PAGE_MB)
        self.assertIn(f"idle: not readable, so not counted: {Path(sys.executable).name}", ran.stdout)

    @unittest.skipUnless(FUSERMOUNT and os.access("/dev/fuse", os.W_OK), "needs FUSE")
    def test_a_mount_the_app_leaves_behind_is_removed_with_its_folder(self):
        app = self.program("mounting.py", MOUNTING_APP)
        ran, _report = self.run_tool("--wait", "2", "--", sys.executable, app, FUSERMOUNT, str(self.folder))
        self.assertEqual(0, ran.returncode, ran.stderr)
        place = (self.folder / "mounted").read_text()
        self.addCleanup(subprocess.run, [FUSERMOUNT, "-u", "-z", place], capture_output=True)
        self.assertNotIn(str(self.folder), Path("/proc/self/mountinfo").read_text())
        self.assertEqual([], list(self.folder.glob("arty-memory-*")))

    @unittest.skipUnless(may_mount_in_a_namespace(), "needs user namespaces")
    def test_nothing_is_deleted_through_a_mount_that_stays(self):
        with tempfile.TemporaryDirectory() as beside:
            kept = Path(beside) / "mounted" / "kept"
            kept.parent.mkdir()
            kept.touch()
            refuses = Path(beside) / "programs"
            refuses.mkdir()
            for name in ("fusermount3", "fusermount"):
                (refuses / name).write_text("#!/bin/sh\nexit 1\n")
                (refuses / name).chmod(0o755)
            app = self.program("mounting.py", BIND_MOUNTING_APP)
            ran = subprocess.run(["unshare", "-rm", sys.executable, str(SCRIPT), "--port", str(free_port()), "--wait", "2", "--settle", "0",
                                  "--readings", "1", "--json", str(self.folder / "numbers.json"), "--", sys.executable, app, str(kept.parent)],
                                 capture_output=True, text=True, timeout=90,
                                 env={**os.environ, "TMPDIR": str(self.folder), "PATH": f"{refuses}:{os.environ['PATH']}"})
            self.assertTrue(kept.exists(), "deleted through the mount")
        left, = self.folder.glob("arty-memory-*")
        self.assertEqual(1, ran.returncode)
        self.assertIn(f"the temporary folder {left} was left", ran.stderr)
        self.assertTrue((left / "data").is_dir())

    def wait_for_mark(self, name: str):
        deadline = time.monotonic() + START_SECONDS
        while not (self.folder / name).exists():
            self.assertLess(time.monotonic(), deadline, f"never {name}")
            time.sleep(0.02)
        (self.folder / name).unlink()

    def signal_tool(self, first: int | None, *options: str) -> tuple[int, str]:
        command = [sys.executable, str(SCRIPT), "--port", str(free_port()), "--json", str(self.folder / "numbers.json"), *options,
                   "--", sys.executable, self.program("slow.py", APP_SLOW_TO_STOP), str(self.folder)]
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                              env={**os.environ, "TMPDIR": str(self.folder)}, preexec_fn=hear_every_signal) as tool:
            self.wait_for_mark("ready")
            if first is not None:
                tool.send_signal(first)
            self.wait_for_mark("asked")
            tool.send_signal(signal.SIGINT)
            tool.send_signal(signal.SIGHUP)
            tool.wait(60)
            left = self.still_running()
            for pid in left:
                os.kill(pid, signal.SIGKILL)
            self.assertEqual([], left)
            self.assertEqual([], list(self.folder.glob("arty-memory-*")))
            return tool.returncode, tool.stderr.read()

    def test_a_signal_stops_the_app_and_a_second_one_does_not_cut_that_short(self):
        for first in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(first=first.name):
                self.assertEqual((1, "Stopped; nothing was written.\n"), self.signal_tool(first))

    def test_a_signal_while_the_app_is_being_started_does_not_leave_it_running(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number=number.name):
                command = [sys.executable, "-c", TOOL_SIGNALLED_WHILE_STARTING, str(SCRIPT), str(int(number)), "--port", str(free_port()),
                           "--wait", "1", "--settle", "0", "--readings", "1", "--json", str(self.folder / "numbers.json"),
                           "--", sys.executable, "-c", "import time; time.sleep(120)", str(self.folder / "app")]
                ran = subprocess.run(command, capture_output=True, text=True, timeout=60, preexec_fn=hear_every_signal,
                                     env={**os.environ, "TMPDIR": str(self.folder)})
                left = self.still_running()
                for pid in left:
                    os.kill(pid, signal.SIGKILL)
                self.assertEqual([], left)
                self.assertEqual((1, "Stopped; nothing was written.\n"), (ran.returncode, ran.stderr))
                self.assertEqual([], list(self.folder.glob("arty-memory-*")))

    def test_a_signal_while_the_measured_app_is_stopped_does_not_lose_the_numbers(self):
        code, said = self.signal_tool(None, "--wait", "0", "--settle", "1", "--readings", "1")
        self.assertEqual((0, ""), (code, said))
        self.assertTrue((self.folder / "numbers.json").exists())

    def still_running(self) -> list[int]:
        return [pid for pid, _parent, _name in measure_memory.LinuxReader().programs()
                if str(self.folder).encode() in self.command_of(pid) and is_alive(pid)]

    def command_of(self, pid: int) -> bytes:
        with contextlib.suppress(OSError):
            return Path(f"/proc/{pid}/cmdline").read_bytes()
        return b""

    def test_nothing_of_the_temporary_profile_stays_behind(self):
        self.measure_service("speaks")
        self.assertEqual([], self.still_running())
        self.assertEqual({"app.py", "service.py", "numbers.json"}, {path.name for path in self.folder.iterdir()})

    @unittest.skipUnless(shutil.which("dbus-daemon"), "needs dbus-daemon")
    def test_the_app_gets_a_session_bus_of_its_own(self):
        seen = self.folder / "bus-address"
        app = f"import os, time; open({str(seen)!r}, 'w').write(os.environ['DBUS_SESSION_BUS_ADDRESS']); time.sleep(60)"
        ran, _report = self.run_tool("--wait", "1", "--", sys.executable, "-c", app)
        self.assertEqual(0, ran.returncode, ran.stderr)
        self.assertTrue(seen.read_text().startswith(f"unix:path={self.folder}/"), seen.read_text())

    def test_it_does_not_start_beside_an_app_that_already_answers(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            mark = self.folder / "started"
            ran, report = self.run_tool("--", sys.executable, "-c", f"open({str(mark)!r}, 'w')", port=taken.getsockname()[1])
        self.assertEqual(1, ran.returncode)
        self.assertIn("already answers on port", ran.stderr)
        self.assertIsNone(report)
        self.assertFalse(mark.exists())

    def test_an_app_that_stops_at_once_gives_no_numbers(self):
        ran, report = self.run_tool("--", sys.executable, "-c", "")
        self.assertEqual(1, ran.returncode)
        self.assertIn("stopped while it was starting", ran.stderr)
        self.assertIsNone(report)


@unittest.skipUnless(ON_LINUX, "reads /proc")
class StoppingAnApp(unittest.TestCase):
    def start(self, code: str, *words: str):
        self.enterContext(mock.patch.object(measure_memory, "STOP_SECONDS", 1))
        self.enterContext(mock.patch.object(measure_memory, "adopt_orphans", return_value=False))
        app = measure_memory.StartedApp([sys.executable, "-c", code, *words], dict(os.environ), measure_memory.LinuxReader())
        self.addCleanup(app.process.wait)
        self.addCleanup(app.process.kill)
        return app

    def test_an_app_that_ignores_being_asked_is_ended(self):
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder) / "ready"
            app = self.start(IGNORES_BEING_ASKED, str(mark))
            deadline = time.monotonic() + START_SECONDS
            while not mark.exists():
                self.assertLess(time.monotonic(), deadline, "the stand-in never got ready")
                time.sleep(0.05)
        app.stop()
        self.assertFalse(is_alive(app.process.pid))

    def test_a_program_that_may_not_be_stopped_is_named(self):
        app = self.start("import time; time.sleep(120)")
        said = io.StringIO()
        with mock.patch.object(os, "kill", side_effect=PermissionError), contextlib.redirect_stderr(said):
            app.stop()
        self.assertIn(f"still running: {app.process.pid} ", said.getvalue())


    def start_with_a_helper(self):
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder) / "helper"
            app = self.start(APP_WITH_A_HELPER_THAT_IGNORES_BEING_ASKED, str(mark))
            deadline = time.monotonic() + START_SECONDS
            while not mark.exists():
                self.assertLess(time.monotonic(), deadline, "the helper never got ready")
                time.sleep(0.05)
            helper = int(mark.read_text())
        self.addCleanup(measure_memory.send, helper, signal.SIGKILL)
        return app, helper

    def test_a_helper_is_ended_with_an_app_that_ignores_being_asked(self):
        app, helper = self.start_with_a_helper()
        app.stop()
        time.sleep(0.2)
        self.assertEqual((False, False), (is_alive(app.process.pid), is_alive(helper)))

    def test_a_stranger_with_the_number_of_the_app_is_left_alone(self):
        app = self.start("import time; time.sleep(120)")
        with mock.patch.object(app.reader, "started", return_value="later", create=True):
            app.stop()
        time.sleep(0.2)
        self.assertTrue(is_alive(app.process.pid))

    def test_a_number_that_changes_hands_just_before_the_kill_is_left_alone(self):
        app, helper = self.start_with_a_helper()
        started, changes = getattr(app.reader, "started", None), itertools.count()
        with mock.patch.object(app.reader, "started", side_effect=lambda pid: next(changes) if pid == helper else started(pid), create=True):
            app.stop()
        time.sleep(0.2)
        self.assertEqual((False, True), (is_alive(app.process.pid), is_alive(helper)))


class IgnoredSignals(unittest.TestCase):
    def test_a_signal_that_was_ignored_stays_ignored(self):
        for number in measure_memory.STOP_SIGNALS:
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        measure_memory.on_stop_signals(measure_memory.carry_on)
        self.assertEqual((signal.SIG_IGN, measure_memory.carry_on), (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)))


class HowTheNumbersAreMade(WithAFolder):
    def test_stopping_does_not_wait_for_the_app_to_finish_talking(self):
        finish, calls = threading.Event(), []
        self.addCleanup(finish.set)

        def act():
            calls.append(1)
            if len(calls) > 1:
                finish.wait(5)

        began = time.monotonic()
        with self.assertRaises(KeyboardInterrupt), measure_memory.KeptBusy(act):
            raise KeyboardInterrupt
        self.assertLess(time.monotonic() - began, 2)

    def process(self, pid: int, parent: int, name: str, arguments: str = "", size: int = 1):
        return measure_memory.Process(pid, parent, name, arguments, size)

    def test_a_named_model_program_and_its_children_are_models(self):
        processes = [self.process(1, 0, "arty"), self.process(2, 1, "python3", size=2), self.process(3, 2, "holds-a-model", size=4),
                     self.process(4, 3, "python3", size=8)]
        sums = measure_memory.add_up(processes, [1], {"holds-a-model"})
        self.assertEqual({"window shell": 1, "page": 0, "Python part": 2, "models": 12}, sums)

    def test_a_system_web_view_is_the_page(self):
        processes = [self.process(1, 0, "app"), self.process(2, 1, "WebKitWebProcess", size=2),
                     self.process(3, 1, "msedgewebview2.exe", "--type=renderer", 4), self.process(4, 1, "msedgewebview2.exe", "", 8)]
        self.assertEqual({"window shell": 9, "page": 6, "Python part": 0, "models": 0}, measure_memory.add_up(processes, [1], set()))

    def test_one_odd_reading_does_not_move_the_result(self):
        sizes = iter([100, 900, 102])

        class Reader:
            def read(_self, roots):
                return [self.process(1, 0, "app", size=next(sizes))]

        state = measure_memory.take_readings(measure_memory.GivenApp(1), Reader(), 3, 0, set())
        self.assertEqual((102, 100, 900), (state["total"], state["lowest"], state["highest"]))

    def test_an_app_that_may_not_be_read_at_all_gives_no_numbers(self):
        class Reader:
            def read(_self, roots):
                return [self.process(1, 0, "app")._replace(readable=False)]

        with self.assertRaisesRegex(measure_memory.MeasureError, "the memory of process 1 may not be read"):
            measure_memory.take_readings(measure_memory.GivenApp(1), Reader(), 1, 0, set())

    @unittest.skipUnless(ON_LINUX, "reads /proc")
    def test_a_folder_with_a_mount_is_left_when_unmounting_never_ends(self):
        inside = self.folder / "mounted" / "kept"
        inside.parent.mkdir()
        inside.touch()
        never_ends = subprocess.TimeoutExpired("fusermount", 1)
        with mock.patch.object(measure_memory, "mounts_below", return_value=[inside.parent]), \
                mock.patch.object(shutil, "which", return_value="fusermount"), mock.patch.object(subprocess, "run", side_effect=never_ends), \
                self.assertRaisesRegex(measure_memory.MeasureError, f"the temporary folder {self.folder} was left"):
            measure_memory.remove_profile(self.folder)
        self.assertTrue(inside.exists())

    @unittest.skipUnless(ON_LINUX, "reads /proc")
    def test_swapped_memory_is_read_and_told(self):
        with mock.patch.object(Path, "read_text", return_value=f"Pss: 100 kB\nSwapPss: {3 * measure_memory.KILOBYTE} kB\n"):
            process = measure_memory.LinuxReader().read_one(os.getpid(), 0)
        self.assertEqual(3 * measure_memory.MEGABYTE, process.swapped)
        reader = mock.Mock(read=lambda roots: [process])
        state = measure_memory.take_readings(measure_memory.GivenApp(process.pid), reader, 1, 0, set())
        table = measure_memory.as_table({"states": [measure_memory.as_written("idle", state)], "not_measured": [], "disk": {}})
        self.assertIn("idle: 3 MB more is swapped out", table)

    def test_the_microphone_sound_keeps_its_length_and_ends_quiet(self):
        sound = io.BytesIO()
        with wave.open(sound, "wb") as recording:
            recording.setnchannels(1)
            recording.setsampwidth(2)
            recording.setframerate(24000)
            recording.writeframes(b"\x00\x40" * 24000)
        heard = memoryview(measure_memory.as_microphone_sound(sound.getvalue())).cast("f")
        self.assertEqual(16000 * 3.5, len(heard))
        self.assertEqual((0.5, 0.5, 0.0), (heard[0], heard[15999], heard[16000]))

    def test_the_size_on_disk_is_split_the_same_way(self):
        backend = self.folder / "resources" / "backend"
        for path, size in ((self.folder / "arty", 4), (backend / "server.py", 2), (backend / "models" / "voice", 3)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(bytes(size * measure_memory.MEGABYTE))
        self.assertEqual({"total": 9, "window shell and page": 4, "Python part": 2, "models": 3}, measure_memory.disk_size(self.folder))

    def test_the_token_never_goes_to_a_proxy(self):
        reached = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *words):
                pass

            def do_GET(self):
                reached.append((self.server.name, self.headers["X-Arty-Token"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok": true}')

        servers = {name: http.server.HTTPServer(("127.0.0.1", 0), Handler) for name in ("app", "proxy")}
        for name, server in servers.items():
            server.name = name
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        (self.folder / ".arty_token").write_text("made-up")
        proxy = f"http://127.0.0.1:{servers['proxy'].server_port}"
        with mock.patch.dict(os.environ, {"http_proxy": proxy, "no_proxy": "", "NO_PROXY": ""}):
            self.assertTrue(load_tool().Service(self.folder, servers["app"].server_port).answers())
        self.assertEqual([("app", "made-up")], reached)

    def test_the_app_reaches_the_stand_in_brain_without_a_proxy(self):
        proxy = {"http_proxy": "http://127.0.0.1:9"}
        for given, direct in ((proxy, "127.0.0.1"), ({**proxy, "NO_PROXY": "a.example"}, "a.example,127.0.0.1"), ({**proxy, "no_proxy": "*"}, "*")):
            with self.subTest(given=given):
                self.assertEqual(direct, measure_memory.app_environment(self.folder, given)["no_proxy"])

    def test_the_app_does_not_look_for_an_update(self):
        data = measure_memory.prepare_profile(self.folder, "http://127.0.0.1:1/v1")
        self.assertIs(False, json.loads((data / "window-state.json").read_text())["updateCheck"])

    def test_the_app_gets_no_way_to_the_speakers(self):
        for given in ({}, {"PULSE_SERVER": "unix:/run/user/1000/pulse/native"}):
            with self.subTest(given=given):
                kind, _colon, place = measure_memory.app_environment(self.folder, given)["PULSE_SERVER"].partition(":")
                self.assertEqual("unix", kind)
                self.assertTrue(Path(place).is_relative_to(self.folder))
                self.assertFalse(Path(place).exists())

    def test_the_app_gets_a_home_of_its_own_and_no_way_to_the_desktop_session(self):
        given = {"HOME": "/home/someone", "PATH": "/usr/bin", "DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0",
                 "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/bus", "XDG_CONFIG_HOME": "/home/someone/.config", "ARTY_DATA": "/home/someone/data"}
        environment = measure_memory.app_environment(self.folder, given)
        self.assertEqual({"PATH": "/usr/bin", "DISPLAY": ":1", "XAUTHORITY": "/home/someone/.Xauthority"},
                         {name: value for name, value in environment.items() if str(self.folder) not in value})
        self.assertEqual(str(self.folder), environment["HOME"])


class OtherSystems(unittest.TestCase):
    def test_windows_answers_become_processes(self):
        answers = {"ParentProcessId | ConvertTo-Json": [{"ProcessId": 5, "ParentProcessId": 1}, {"ProcessId": 6, "ParentProcessId": 5},
                                                        {"ProcessId": 9, "ParentProcessId": 1}],
                   "CommandLine": [{"ProcessId": 5, "Name": "Arty.exe", "CommandLine": None},
                                   {"ProcessId": 6, "Name": "python.exe", "CommandLine": "python.exe arty_server.py"}],
                   "WorkingSetPrivate": [{"IDProcess": 5, "WorkingSetPrivate": 700}, {"IDProcess": 6, "WorkingSetPrivate": 900}]}
        asked = []

        class Reader(measure_memory.WindowsReader):
            def ask(self, script):
                asked.append(script)
                return next(rows for words, rows in answers.items() if words in script)

        processes = Reader().read([5])
        self.assertEqual({"window shell": 700, "page": 0, "Python part": 900, "models": 0}, measure_memory.add_up(processes, [5], set()))
        self.assertIn("ProcessId=5 OR ProcessId=6", asked[2])
        self.assertNotIn("9", asked[1] + asked[2])

    def test_a_windows_program_older_than_its_parent_belongs_to_another_app(self):
        rows = [{"ProcessId": 5, "ParentProcessId": 1, "Started": 200}, {"ProcessId": 6, "ParentProcessId": 5, "Started": 300},
                {"ProcessId": 7, "ParentProcessId": 5, "Started": 100}, {"ProcessId": 8, "ParentProcessId": 7, "Started": 400},
                {"ProcessId": 9, "ParentProcessId": 5, "Started": None}]
        reader = measure_memory.WindowsReader()
        with mock.patch.object(reader, "ask", return_value=rows) as ask:
            self.assertEqual({5: 0, 6: 5, 9: 5}, reader.tree([5]))
        self.assertIn("CreationDate", ask.call_args.args[0])

    def test_a_windows_helper_without_a_memory_row_is_named(self):
        answers = {"ParentProcessId | ConvertTo-Json": [{"ProcessId": 5, "ParentProcessId": 1}, {"ProcessId": 6, "ParentProcessId": 5},
                                                        {"ProcessId": 7, "ParentProcessId": 5}],
                   "CommandLine": [{"ProcessId": 5, "Name": "Arty.exe", "CommandLine": None},
                                   {"ProcessId": 6, "Name": "helper.exe", "CommandLine": None}],
                   "WorkingSetPrivate": [{"IDProcess": 5, "WorkingSetPrivate": 700}]}
        reader = measure_memory.WindowsReader()
        with mock.patch.object(reader, "ask", side_effect=lambda script: next(rows for words, rows in answers.items() if words in script)):
            state = measure_memory.take_readings(measure_memory.GivenApp(5), reader, 1, 0, set())
        self.assertEqual((700, 2, ["helper.exe"]), (state["total"], state["processes"], state["not_readable"]))

    def test_taskkill_is_only_used_on_the_program_that_was_started(self):
        for now, killed in ((200, True), (300, False), (None, False)):
            with self.subTest(now=now):
                reader = mock.Mock(started=mock.Mock(side_effect=[200, now]))
                with mock.patch.object(platform, "system", return_value="Windows"), mock.patch.object(subprocess, "Popen") as started, \
                        mock.patch.object(subprocess, "run") as run:
                    started.return_value.pid = 5
                    measure_memory.StartedApp(["Arty.exe"], {}, reader).stop()
                self.assertEqual(killed, any("taskkill" in call.args[0] for call in run.call_args_list))
                started.return_value.wait.assert_called_once()

    def test_taskkill_still_runs_when_windows_does_not_say_which_program_it_is(self):
        for failure in (measure_memory.MeasureError("Windows did not answer"), subprocess.TimeoutExpired("powershell", 120),
                        FileNotFoundError("powershell"), json.JSONDecodeError("no rows", "", 0)):
            with self.subTest(failure=failure):
                reader, said = mock.Mock(started=mock.Mock(side_effect=[200, failure])), io.StringIO()
                with mock.patch.object(platform, "system", return_value="Windows"), mock.patch.object(subprocess, "Popen") as started, \
                        mock.patch.object(subprocess, "run") as run, contextlib.redirect_stderr(said):
                    started.return_value.pid = 5
                    app = measure_memory.StartedApp(["Arty.exe"], {}, reader)
                    with contextlib.suppress(type(failure)):
                        app.stop()
                self.assertEqual([["taskkill", "/PID", "5", "/T", "/F"]], [call.args[0] for call in run.call_args_list])
                self.assertIn("start time of process 5", said.getvalue())
                started.return_value.kill.assert_called_once()
                started.return_value.wait.assert_called_once()

    def test_an_app_whose_start_time_is_unknown_is_not_left_running(self):
        reader = mock.Mock(started=mock.Mock(side_effect=measure_memory.MeasureError("Windows did not answer")))
        with mock.patch.object(subprocess, "Popen") as started, self.assertRaises(measure_memory.MeasureError):
            measure_memory.StartedApp(["Arty.exe"], {}, reader)
        started.return_value.kill.assert_called_once()

    def test_the_start_time_is_read_on_windows_and_a_mac(self):
        windows, mac = measure_memory.WindowsReader(), measure_memory.MacReader()
        with mock.patch.object(windows, "ask", return_value=[{"ProcessId": 5, "Started": 200}, {"ProcessId": 6, "Started": 300}]):
            self.assertEqual((300, None), (windows.started(6), windows.started(7)))
        ps = "import sys; print('Thu Dec 24 10:00:00 2026' if sys.argv[1:] == ['-o', 'lstart=', '-p', '6'] else '')"
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "ps"
            program.write_text(f"#!{sys.executable}\n{ps}")
            program.chmod(0o755)
            with mock.patch.dict(os.environ, PATH=folder):
                self.assertEqual(("Thu Dec 24 10:00:00 2026", None), (mac.started(6), mac.started(7)))

    def test_a_closed_helper_on_a_mac_is_named_and_an_ended_one_left_out(self):
        reader = measure_memory.MacReader()
        for name, expected in (("/usr/bin/helper", measure_memory.Process(6, 5, "helper", "helper --quiet", 0, readable=False)), ("", None)):
            answers = {"comm=": [[name]] if name else [], "args=": [["helper", "--quiet"]] if name else []}
            with self.subTest(name=name), mock.patch.object(measure_memory.ctypes, "CDLL") as library, \
                    mock.patch.object(reader, "listing", side_effect=lambda *words: answers[words[words.index("-o") + 1]]):
                library.return_value.proc_pid_rusage.return_value = -1
                self.assertEqual(expected, reader.read_one(6, 5))

    def test_ps_is_asked_for_one_column_at_a_time(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "ps"
            program.write_text(f"#!{sys.executable}\n{PS_THAT_READS_THE_REST_AS_A_HEADING}")
            program.chmod(0o755)
            with mock.patch.dict(os.environ, PATH=folder):
                self.assertEqual({5: 0, 6: 5}, measure_memory.MacReader().tree([5]))
                self.assertEqual([(5, 1, "Arty"), (6, 5, "python3")], measure_memory.MacReader().programs())

    def test_one_windows_row_is_a_list_of_one(self):
        self.assertEqual([{"ProcessId": 5}], measure_memory.rows_in('{"ProcessId": 5}'))
        self.assertEqual([], measure_memory.rows_in("\n"))

    def test_the_mac_footprint_is_read_from_its_place(self):
        usage = bytearray(range(measure_memory.RUSAGE_BYTES))
        usage[72:80] = (123456789).to_bytes(8, "little")
        self.assertEqual(123456789, measure_memory.footprint_in(bytes(usage)))

    def test_an_unknown_system_is_refused(self):
        with self.assertRaisesRegex(measure_memory.MeasureError, "Plan 9 is not supported"):
            measure_memory.reader_for("Plan 9")


if __name__ == "__main__":
    unittest.main()
