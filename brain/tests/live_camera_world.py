import base64
import json
import sys
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()

from pc_world import Clock, patched
from test_review_brain import Server

import attachments
import connections
import devices
import live_camera
import screen_review
import store

ROUTE = "/v1/live-camera"
CHAT, OTHER_CHAT = "chat-one", "chat-two"
SWITCHED_ON = {"model": "home:latest", "live_camera": {"enabled": True}}


def jpeg(width=768, height=432, filler=b"\x00" * 200):
    size = height.to_bytes(2, "big") + width.to_bytes(2, "big")
    return b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08" + size + b"\x03" + b"\x00" * 9 + b"\xff\xda" + filler + b"\xff\xd9"


def as_text(picture):
    return base64.b64encode(picture).decode()


class Eyes:
    def __init__(self):
        self.asked, self.sees = [], {"scene": "A person is cooking at a stove."}

    def __call__(self, url, body=None, **named):
        self.asked.append(body)
        found = self.sees(body) if callable(self.sees) else self.sees
        return {"message": {"role": "assistant", "content": found if isinstance(found, str) else json.dumps(found)}}


class LiveWorld(Server):
    def setUp(self):
        super().setUp()
        with store.write_lock, store.connect() as connection:
            for table in ("approved_devices", "live_camera_sessions"):
                connection.execute(f"DROP TABLE IF EXISTS {table}" if table.startswith("live") else f"DELETE FROM {table}")
        live_camera.init()
        self.clock, self.config, self.eyes, self.is_busy = Clock(), dict(SWITCHED_ON), Eyes(), False
        self.watch = patched(self, live_camera, "watch", live_camera.Watch(
            clock=self.clock, keeps_watch=False, in_background=lambda work: work(), is_busy=lambda config: self.is_busy))
        patched(self, connections, "load_config", lambda: dict(self.config))
        patched(self, connections, "http_json", self.eyes)
        patched(self, attachments, "seeing_model", lambda name: {"name": name, "vision": True})
        patched(self, screen_review, "gpu_is_reserved", lambda config: False)
        self.phone, self.phone_id = self.linked("Pixel 9")
        self.tablet, _ = self.linked("Tablet")

    def linked(self, name):
        key = devices.new_device_key()
        return key, store.add_device(name, "192.0.2.50", devices.key_hash(key))

    def call(self, step="", body=None, key=None, method="POST", headers=None):
        sent = {"Authorization": f"Bearer {key or self.phone}", **(headers or {})}
        status, answer = self.request(method, f"{ROUTE}{step}", body, sent, authorised=False)
        return status, json.loads(answer) if answer else None

    def start(self, key=None, chat=CHAT, **more):
        return self.call(body={"agreed": True, "chat_id": chat, **more}, key=key)

    def opened(self, key=None, chat=CHAT):
        status, answer = self.start(key, chat)
        self.assertEqual(status, 201, answer)
        return answer["session"]

    def frame(self, session, picture=None, key=None, chat=CHAT):
        return self.call("/frame", {"session": session, "chat_id": chat, "picture": as_text(jpeg() if picture is None else picture)}, key)

    def alive(self, session, key=None, chat=CHAT):
        return self.call("/alive", {"session": session, "chat_id": chat}, key)

    def stop(self, session, key=None, chat=CHAT):
        return self.call("/stop", {"session": session, "chat_id": chat}, key)

    def kept(self):
        return self.call(method="GET")[1]["sessions"]

    def is_open(self, session):
        return session in self.watch.sessions


__all__ = ["CHAT", "OTHER_CHAT", "ROUTE", "SWITCHED_ON", "LiveWorld", "as_text", "jpeg", "unittest"]
