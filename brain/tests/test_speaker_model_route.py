import hashlib
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import isolated_state  # noqa: E402

isolated_state.isolate()

import http.client  # noqa: E402

import api_keys  # noqa: E402
import devices  # noqa: E402
import room  # noqa: E402
import speaker_model  # noqa: E402
import store  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402

tearDownModule = isolated_state.clear
PATH = "/v1/voice/speaker-model"
MODEL = bytes(range(256)) * 700
SUM = hashlib.sha256(MODEL).hexdigest()
ROOM = "a-room-key-of-its-own"


class SpeakerModel(Server):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "voice-id"
        self.folder.mkdir()
        (self.folder / "voice.onnx").write_bytes(MODEL)
        self.card(file="voice.onnx", sha256=SUM)
        self.set_folder(str(self.folder))
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM approved_devices")

    def set_folder(self, folder):
        patched = unittest.mock.patch.object(speaker_model, "VOICE_ID_MODEL", folder)
        patched.start()
        self.addCleanup(patched.stop)

    def card(self, **fields):
        (self.folder / "voice-id.json").write_text(json.dumps({"name": "made up", **fields}))

    def get(self, key=KEY, **headers):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", PATH, headers={**({"Authorization": f"Bearer {key}"} if key else {}), **headers})
        answer = connection.getresponse()
        return answer.status, answer.headers, answer.read()

    def refusal(self, key=KEY, status=404):
        got, _, body = self.get(key)
        self.assertEqual(got, status, body[:200])
        self.assertNotIn(str(self.folder), body.decode())
        return json.loads(body)["error"]["message"]

    def device(self, kind):
        key = devices.new_device_key(kind)
        store.add_device("made up", "", devices.key_hash(key), kind)
        return key

    def test_the_whole_file_comes_with_its_size_and_sum(self):
        status, headers, body = self.get()
        self.assertEqual((status, body), (200, MODEL))
        self.assertEqual((headers["Content-Length"], headers["ETag"]), (str(len(MODEL)), f'"{SUM}"'))
        self.assertEqual((headers["Content-Type"], headers["Cache-Control"], headers["X-Content-Type-Options"]),
                         ("application/octet-stream", "private, no-store", "nosniff"))

    def test_a_broken_download_goes_on_where_it_stopped(self):
        status, headers, body = self.get(Range="bytes=100000-", **{"If-Range": f'"{SUM}"'})
        self.assertEqual((status, body), (206, MODEL[100000:]))
        self.assertEqual(headers["Content-Range"], f"bytes 100000-{len(MODEL) - 1}/{len(MODEL)}")
        self.assertEqual(headers["Content-Length"], str(len(MODEL) - 100000))

    def test_the_rest_of_another_file_is_never_sent(self):
        for headers in ({"If-Range": '"another"'}, {}):
            status, _, body = self.get(Range="bytes=100000-", **headers)
            self.assertEqual((status, body), (200, MODEL), headers)

    def test_a_range_that_makes_no_sense_gets_the_whole_file(self):
        for asked in ("bytes=5-9", "bytes=-5", "bytes=a-", f"bytes={len(MODEL)}-", "bytes=" + "9" * 5000 + "-", "bytes=\u0663-".encode().decode("latin-1")):
            status, _, body = self.get(Range=asked, **{"If-Range": f'"{SUM}"'})
            self.assertEqual((status, body), (200, MODEL), asked[:30])

    def test_a_linked_phone_of_the_owner_gets_it(self):
        self.assertEqual(self.get(self.device("phone"))[0], 200)

    def test_nobody_else_gets_it(self):
        self.assertEqual(self.get(key=None)[0], 401)
        self.assertEqual(self.get("wrong")[0], 401)
        self.assertEqual(self.refusal(self.device(""), 403), speaker_model.NEEDS_OWN_KEY)
        self.assertEqual(self.get(self.device(devices.HOME_VOICE_KIND))[0], 403)
        with (unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM), unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"}))):
            self.assertEqual(self.get(ROOM)[0], 403)

    def test_a_phone_that_was_removed_gets_nothing(self):
        key = self.device("phone")
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM approved_devices")
        self.assertEqual(self.get(key)[0], 401)

    def test_without_a_model_it_says_so(self):
        self.set_folder("")
        self.assertEqual(self.refusal(), speaker_model.NONE_HERE)
        self.set_folder(str(self.folder / "missing"))
        self.assertEqual(self.refusal(), speaker_model.NONE_HERE)

    def test_a_card_or_file_that_does_not_fit_counts_as_no_model(self):
        (self.folder / "voice-print.json").write_text("{}")
        (self.folder.parent / "outside.onnx").write_bytes(b"outside")
        for fields in ({"file": "gone.onnx", "sha256": SUM}, {"file": "voice-print.json", "sha256": SUM}, {"file": "../outside.onnx", "sha256": SUM},
                       {"file": "voice.onnx"}, {"file": "voice.onnx", "sha256": 'x"\r\nSet-Cookie: a'}, {"file": 5, "sha256": SUM}):
            self.card(**fields)
            self.assertEqual(self.refusal(), speaker_model.NONE_HERE, fields)
        for text in ("[]", "{", "\udcff"):
            (self.folder / "voice-id.json").write_bytes(text.encode("utf-8", "surrogateescape"))
            self.assertEqual(self.refusal(), speaker_model.NONE_HERE, repr(text))


if __name__ == "__main__":
    unittest.main()
