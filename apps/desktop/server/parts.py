import json
import os
import queue
import shutil
import signal
import sys
import tempfile
import threading
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
sys.dont_write_bytecode = True

from process.parts_questions import Questions
from process.parts_session import Session, lines_from
from process.parts_told import NOTE, Teller
from process.parts_uses import Uses

NO_DOWNLOADS = {"HF_HUB_OFFLINE": "1"}
TEMPORARY_NAME = ".parts-temp"
OTHER_FOLDERS = ("ARTY_ROOT", "ARTY_DATA")
MOST_WAITING_LINES = 1000
END_SECONDS = 1.0
FINISH_A_PRESS_SECONDS = 0.2
CORE_BYTES_NO_SYSTEM_WRITES = 1
FLUSH_SECONDS = 0.5
PRIVATE_FOLDER_MODE = 0o700
FIRST_LINE_WRONG = 1
NOBODY_READS = 2
WHEN_A_USE_FAILS = {"listen": "I couldn't use the microphone.", "look": "I couldn't look at the screen.",
                    "press": "I couldn't use the mouse and keyboard."}


class Outgoing:
    def __init__(self, handle, when_stuck):
        self._handle = handle
        self._when_stuck = when_stuck
        self._lines = queue.Queue(MOST_WAITING_LINES)
        self._is_written = threading.Condition()
        self._waiting = 0
        threading.Thread(target=self._write, name="outgoing", daemon=True).start()

    def say(self, message):
        with self._is_written:
            self._waiting += 1
        try:
            self._lines.put_nowait(json.dumps(message, separators=(",", ":")).encode() + b"\n")
        except queue.Full:
            self._when_stuck()

    def _write(self):
        while True:
            line = self._lines.get()
            try:
                while line:
                    line = line[os.write(self._handle, line):]
            except OSError:
                self._when_stuck()
                return
            with self._is_written:
                self._waiting -= 1
                self._is_written.notify_all()

    def flush(self, seconds):
        with self._is_written:
            self._is_written.wait_for(lambda: self._waiting == 0, seconds)


def keep_memory_out_of_crash_files():
    if resource is None:
        return
    _soft, most = resource.getrlimit(resource.RLIMIT_CORE)
    least = CORE_BYTES_NO_SYSTEM_WRITES if most == resource.RLIM_INFINITY else min(CORE_BYTES_NO_SYSTEM_WRITES, most)
    resource.setrlimit(resource.RLIMIT_CORE, (least, least))


def take_the_channel():
    incoming, outgoing = os.fdopen(os.dup(0), "rb"), os.dup(1)
    lead_nowhere(0)
    os.dup2(2, 1)
    return incoming, outgoing


def lead_nowhere(*handles):
    nothing = os.open(os.devnull, os.O_RDWR)
    for handle in handles:
        os.dup2(nothing, handle)
    os.close(nothing)


def _children_of(process):
    for listing in Path(f"/proc/{process}/task").glob("*/children"):
        try:
            children = [int(child) for child in listing.read_text().split()]
        except OSError:
            continue
        for child in children:
            yield child
            yield from _children_of(child)


def end_children():
    for child in list(_children_of(os.getpid())):
        try:
            os.kill(child, signal.SIGKILL)
        except ProcessLookupError:
            continue


def empty_temporary_folder(data_folder):
    temporary = data_folder / TEMPORARY_NAME
    shutil.rmtree(temporary, ignore_errors=True)
    temporary.mkdir(mode=PRIVATE_FOLDER_MODE, exist_ok=True)
    tempfile.tempdir = str(temporary)
    return temporary


class Program:
    def __init__(self, outgoing):
        self._leaving = threading.Lock()
        self._leaving_soon = threading.Lock()
        self._outgoing = Outgoing(outgoing, lambda: self.leave_soon(NOBODY_READS))
        self._loading = None
        self._voice = None
        self._temporary = None
        self._questions = Questions(self._outgoing.say)
        self._teller = Teller(self._outgoing.say)
        self._uses = Uses(self._outgoing.say, self._begin, self._when_over)
        self.session = Session(self._outgoing.say, self._uses, self._set_up, self._questions.answer, self._questions.wait)

    def leave(self, code):
        self._leaving.acquire()
        lead_nowhere(1, 2)
        if not self._uses.end_all(FINISH_A_PRESS_SECONDS) and self._uses.is_open("press"):
            self._cut_the_press()
        self._uses.end_all(END_SECONDS)
        self._outgoing.flush(FLUSH_SECONDS)
        end_children()
        if self._temporary is not None:
            shutil.rmtree(self._temporary, ignore_errors=True)
        os._exit(code)

    def _cut_the_press(self):
        from process.tools import held_keys

        end_children()
        held_keys.let_go()

    def leave_soon(self, code=0):
        if not self._leaving_soon.acquire(blocking=False):
            return
        threading.Thread(target=self.leave, args=(code,), name="leave", daemon=True).start()

    def _set_up(self, settings, answer):
        from process import parts_setup

        try:
            home, folder = parts_setup.checked(settings)
        except parts_setup.NotSet as problem:
            answer(problem.why)
            return
        self._loading = threading.Thread(target=self._reach_and_load, args=(home, settings["voice"], folder, answer), name="load",
                                         daemon=True)
        self._loading.start()

    def _reach_and_load(self, home, voice, folder, answer):
        from process import parts_setup, starfire_model

        try:
            parts_setup.reach(home)
            parts_setup.keep(home, voice, folder)
            starfire_model.settle(home)
            self._temporary = empty_temporary_folder(folder)
        except starfire_model.NoModel as problem:
            self._teller.tell(NOTE, problem.words)
            answer(problem.why)
            return
        except (parts_setup.NotSet, OSError) as problem:
            answer(getattr(problem, "why", parts_setup.DATA))
            return
        answer()
        self._load()

    def _load(self):
        try:
            from process.parts_voice import Voice

            self._voice = Voice(self._uses, self._questions, self._teller)
        except Exception as error:
            print(f"[parts] the voice could not be loaded: {type(error).__name__}: {error}", flush=True)
            self._teller.tell(NOTE, "Arty's voice parts could not be started. Removing and fetching them again may help.")

    def _begin(self, use):
        threading.Thread(target=self._work, args=(use,), name=use.kind, daemon=True).start()

    def _work(self, use):
        if self._loading is not None:
            self._loading.join()
        if self._voice is None:
            self._uses.end(use)
            return
        try:
            self._voice.work(use)
        except Exception as error:
            print(f"[parts] the {use.kind} use failed: {type(error).__name__}: {error}", flush=True)
            self._teller.tell(NOTE, WHEN_A_USE_FAILS[use.kind], use.over)
            self._uses.end(use)

    def _when_over(self, use):
        self._questions.withdraw(use)
        if self._voice is not None:
            self._voice.let_go(use)


def main():
    keep_memory_out_of_crash_files()
    incoming, outgoing = take_the_channel()
    for name in OTHER_FOLDERS:
        os.environ.pop(name, None)
    os.environ.update(NO_DOWNLOADS)
    program = Program(outgoing)
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: program.leave_soon())
    for line in lines_from(incoming):
        if not program.session.take(line):
            program.leave(FIRST_LINE_WRONG)
    program.leave(0)


if __name__ == "__main__":
    main()
