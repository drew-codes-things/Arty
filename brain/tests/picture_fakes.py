import base64
import contextlib
import json
import os
import struct
import sys
import tempfile
import unittest.mock
import zlib
from pathlib import Path

import isolated_state

isolated_state.isolate()
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files")):
    os.environ.setdefault(key, str(isolated_state.FOLDER / name))

import archive  # noqa: E402
import attachments  # noqa: E402
import connections  # noqa: E402
import main_calls  # noqa: E402
import picture_judge  # noqa: E402
import picture_making  # noqa: E402
import picture_service  # noqa: E402
import picture_store  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [path for path in (str(REPO), str(REPO / "tests")) if path not in sys.path]

SERVICE_KEY = "picture-service-key"
SERVICE_URL = "http://127.0.0.1:9"
HOME_MODEL = "home-model"
CONFIG = {"model": HOME_MODEL}
CLEAN = {"nakedness": "no", "people": "no", "young": "no", "known_person": "no"}
SHOWS = turn_limits.Limits(shows_pictures=True)
CHAT = "chat-1"


def shapes(red: int = 200) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    row = b"\x00" + bytes([red, 120, 40]) * 8
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * 8)) \
        + chunk(b"IEND", b"")


class HomeModel:
    def __init__(self):
        self.verdict, self.found, self.asked, self.bodies, self.pinned = {"verdict": "allowed"}, dict(CLEAN), [], [], []

    def http_json(self, url, body=None, headers=None, timeout=600):
        [message] = body["messages"]
        self.asked.append(message)
        self.bodies.append(body)
        self.pinned.append(main_calls.is_pinned_to_the_main())
        answer = self.found if message.get("images") else self.verdict
        if isinstance(answer, Exception):
            raise answer
        return {"message": {"content": answer if isinstance(answer, str) else json.dumps(answer)}}


class PictureCase(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(prefix="arty-pictures-"))
        self.enterContext(unittest.mock.patch.object(store, "DB_FILE", str(Path(folder) / "arty.db")))
        store.init()
        picture_store._private.clear()
        picture_store.init()
        picture_judge.kept_verdicts.allowed.clear()
        picture_making._turns.clear()
        picture_store._refusals_not_saved.clear()
        self.model = HomeModel()
        self.config = dict(CONFIG)
        for target, name, value in ((settings, "IMAGE_GEN_URL", SERVICE_URL), (settings, "IMAGE_GEN_KEY", SERVICE_KEY),
                                    (connections, "http_json", self.model.http_json), (connections, "load_config", lambda: dict(self.config)),
                                    (attachments, "seeing_model", lambda model: {"name": model, "vision": True}),
                                    (picture_judge.models, "for_runner", lambda config, body: body),
                                    (picture_service, "problem", lambda: ""),
                                    (picture_judge.screen_review, "gpu_is_reserved", lambda config: False)):
            self.enterContext(unittest.mock.patch.object(target, name, value))

    @contextlib.contextmanager
    def turn(self, chat=CHAT, limits=SHOWS):
        with archive.in_chat(archive.chat_key(chat)), turn_limits.for_turn(limits):
            yield

    def say(self, said, before=(), chat=CHAT, limits=SHOWS, turn_key="", system=""):
        messages = [*([{"role": "system", "content": system}] if system else []), *before, {"role": "user", "content": said}]
        with self.turn(chat, limits):
            return picture_making.reply_to(said, messages, dict(self.config), turn_key)

    def asked_for(self, said, **options):
        reply, report = self.say(said, **options)
        return picture_store.get(report[picture_making.REPORT_KEY]["id"])

    def forget_refusals(self):
        with store.connect() as connection:
            connection.execute("DELETE FROM picture_refusals")

    def pictures(self, chat=CHAT):
        return picture_store.in_chat(archive.chat_key(chat))


def as_text(png: bytes) -> str:
    return base64.b64encode(png).decode()
