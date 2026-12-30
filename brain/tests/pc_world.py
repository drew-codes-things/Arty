import json
import re
import sys
import tempfile
import threading
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()

from test_review_brain import KEY, Server

import connections
import devices
import notify
import pc_takeover
import pc_watch
import sharing
import store

SWITCHED_ON = {"pc_takeover": {"enabled": True}}
SCREEN = "2000 1000"
HOLDS_DOWN = ("mousedown", "keydown")
WAIT_SECONDS = 5


class StandInDesktop:
    def __init__(self):
        self.commands, self.steps, self.fed, self.held, self.typed = [], [], [], set(), ""
        self.shown, self.is_reached = b"\xff\xd8 first picture", True

    def ssh(self, command, stdin=None, timeout=0, merge_errors=True, is_a_step=True):
        self.commands.append(command)
        if is_a_step:
            self.steps.append(command)
        if not self.is_reached:
            return 255, b"no route"
        if command == "command -v ffmpeg":
            return 0, b"/usr/bin/ffmpeg"
        if "getdisplaygeometry" in command:
            return 0, SCREEN.encode()
        if "x11grab" in command:
            return 0, self.shown
        if stdin is not None:
            self.take_in(command, stdin.decode())
        return 0, b""

    def text(self, command, stdin=None, timeout=0):
        code, out = self.ssh(command, stdin, timeout)
        return code, out.decode()

    def take_in(self, command, fed):
        self.fed.append(fed)
        if command.endswith("--file -"):
            self.typed += fed
            return
        for way, held in re.findall(r"^(mousedown|mouseup|keydown|keyup) (\S+)$", fed, re.M):
            (self.held.add if way in HOLDS_DOWN else self.held.discard)(held)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def scratch(test):
    kept = tempfile.TemporaryDirectory()
    test.addCleanup(kept.cleanup)
    return Path(kept.name)


def patched(test, owner, name, instead):
    patch = unittest.mock.patch.object(owner, name, instead)
    patch.start()
    test.addCleanup(patch.stop)
    return instead


def fresh_desk(test):
    return patched(test, pc_takeover, "desk", pc_takeover.Desk(scratch(test) / "pc-takeover.json"))


def take(desk):
    desk.ask_for(pc_takeover.Holder("s", "device:9", "Pixel 9", 1.0))
    if not desk.grant("s"):
        raise AssertionError("the stand-in owner didn't get the PC")


def take_and_hand_back(desk):
    take(desk)
    desk.hand_back()


def in_the_background(work):
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


class PcWorld(Server):
    def setUp(self):
        super().setUp()
        with store.write_lock, store.connect() as connection:
            for table in ("tasks", "allow_cards", "approved_devices"):
                connection.execute(f"DELETE FROM {table}")
        self.desk, self.clock, self.desktop, self.config = fresh_desk(self), Clock(), StandInDesktop(), dict(SWITCHED_ON)
        self.watch = patched(self, pc_watch, "watch", pc_watch.Watch(clock=self.clock, sleep=self.clock.sleep, keeps_watch=False))
        patched(self, sharing.remote, "ssh", self.desktop.ssh)
        patched(self, sharing.remote, "text", self.desktop.text)
        patched(self, pc_watch, "STEP_WAIT_SECONDS", 0.05)
        patched(self, connections, "load_config", lambda: dict(self.config))
        self.ask_the_hub = patched(self, connections, "http_json", unittest.mock.Mock(return_value=SCREEN))
        self.sent = patched(self, notify, "send", unittest.mock.Mock())
        self.phone, self.phone_id = self.linked("Pixel 9")
        self.tablet, _ = self.linked("Tablet")

    def linked(self, name, may_control=True):
        key = devices.new_device_key()
        number = store.add_device(name, "192.0.2.50", devices.key_hash(key))
        store.set_device_remote_control(number, may_control)
        return key, number

    def raw(self, key, method, path, body=None, session=None, headers=None):
        sent = {"Authorization": f"Bearer {key}", **({pc_watch.SESSION_HEADER: session} if session else {}), **(headers or {})}
        return self.request(method, f"/v1/own-pc{path}", body, sent, authorised=False)

    def call(self, key, method, path, body=None, session=None, headers=None):
        status, sent = self.raw(key, method, path, body, session, headers)
        return status, json.loads(sent) if sent else None

    def ticket(self, key=None):
        return self.call(key or self.phone, "POST", "/tickets", {})[1]["ticket"]

    def opened(self, key=None):
        status, answer = self.call(key or self.phone, "POST", "/sessions", {"ticket": self.ticket(key)})
        self.assertEqual(status, 201, answer)
        return answer["session"]

    def holding(self):
        session = self.opened()
        status, answer = self.call(self.phone, "POST", "/take", {}, session)
        self.assertEqual((status, answer["state"]), (200, "held"))
        return session

    def act(self, session, number, *events, key=None):
        return self.call(key or self.phone, "POST", "/input", {"n": number, "events": list(events)}, session)

    def state(self, key=None):
        return self.call(key or self.phone, "GET", "")[1]

    def titles(self):
        return [call.args[0] for call in self.sent.call_args_list]


__all__ = ["KEY", "SCREEN", "WAIT_SECONDS", "PcWorld", "fresh_desk", "in_the_background", "patched", "take", "take_and_hand_back"]
