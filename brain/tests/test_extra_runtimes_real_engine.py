import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import extras_engine  # noqa: E402
from extras_engine import BIG, LATER, MODEL, ODD, OTHER_FILES, QUICK  # noqa: E402
from real_extras_engine import NORMAL_ANSWER  # noqa: E402
from test_extra_runtimes import ExtrasCase  # noqa: E402

import engine_extras  # noqa: E402

COPY_SETTING = "ARTY_ENGINE_COPY"
ENGINE_COPY = os.environ.get(COPY_SETTING, "")
STARTER = Path(__file__).with_name("real_extras_engine.py")
WAIT_SECONDS = 60
MISSING = f"{COPY_SETTING} names no copy of the engine's repository, so its real server can't be started"


def shape_of(value):
    if isinstance(value, dict):
        return {name: shape_of(item) for name, item in value.items()}
    if isinstance(value, list):
        return [shape_of(item) for item in value]
    return type(value).__name__


@unittest.skipUnless(ENGINE_COPY, MISSING)
class RealEngine(ExtrasCase):
    def start(self, switch="on"):
        folder = tempfile.TemporaryDirectory(prefix="arty-real-engine-")
        self.addCleanup(folder.cleanup)
        environment = {"PATH": os.environ["PATH"], "HOME": folder.name, "TMPDIR": folder.name, "PYTHONDONTWRITEBYTECODE": "1"}
        log = open(Path(folder.name) / "engine.log", "w+")
        self.addCleanup(log.close)
        process = subprocess.Popen([sys.executable, str(STARTER), ENGINE_COPY, folder.name, switch], env=environment, text=True,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        self.addCleanup(process.communicate, timeout=WAIT_SECONDS)
        first_line = process.stdout.readline()
        if not first_line:
            log.seek(0)
            self.fail(log.read())
        self.address = json.loads(first_line)["address"]
        self.point_at(self.address, "")

    def ask_the_engine(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self.address}{path}", data, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=WAIT_SECONDS) as answer:
            return json.load(answer)

    def test_a_runtime_is_listed_installed_used_given_up_and_left(self):
        self.start()
        listing = self.listing()
        self.assertEqual((listing["switched_on"], listing["best_pick"]["id"]), (True, QUICK))
        self.assertEqual([entry["id"] for entry in listing["runtimes"] if entry["can_be_installed"]], [QUICK, OTHER_FILES])
        self.assertEqual([entry["id"] for entry in listing["runtimes"] if entry["can_run"]], [QUICK, LATER, OTHER_FILES])
        self.assertEqual(self.entry(BIG)["requirements"][0], {"needs": "512 GB of memory", "has": "31 GB", "status": "not met"})
        self.assertEqual(self.entry(ODD)["requirements"][0]["status"], "not sure")

        asked = self.question()
        for part in ("Quick runtime", "3 MB", "Apache-2.0", "https://example.org/some/engine"):
            self.assertIn(part, asked["message"])
        self.assertFalse(self.entry(QUICK)["installed"])
        self.assertEqual(self.ask("POST", {"action": "install", "id": QUICK, "agreed": asked["agree"]})[0], 200)
        self.assertEqual(self.after_the_install(), {"id": QUICK, "name": "Quick runtime", "ok": True, "message": ""})
        self.assertTrue(self.entry(QUICK)["installed"])

        use = {"action": "use", "id": QUICK, "model": MODEL}
        self.assertEqual(self.ask("POST", use), (200, {"done": True}))
        self.assertEqual((self.entry(QUICK)["models"], self.entry(QUICK)["went_back"]), ([MODEL], {}))

        said = self.ask_the_engine("/api/chat", {"model": MODEL, "messages": [{"role": "user", "content": "hello"}], "stream": False})
        self.assertEqual(said["message"]["content"], NORMAL_ANSWER)
        self.assertEqual(self.entry(QUICK)["models"], [])
        self.assertIn("exited with 3 while loading", self.entry(QUICK)["went_back"][MODEL])

        self.assertEqual(self.ask("POST", {"action": "normal", "model": MODEL}), (200, {"done": True}))
        self.assertEqual((self.entry(QUICK)["models"], self.entry(QUICK)["went_back"]), ([], {}))

    def test_only_true_counts_as_agreed_for_the_engine(self):
        self.start()
        place = engine_extras.Place(self.address)
        for agreed in (None, "yes", 1, "true"):
            status, _ = engine_extras.exchange(place, "POST", WAIT_SECONDS, {"action": "install", "id": QUICK, "agreed": agreed})
            self.assertEqual(status, 428, agreed)
        self.assertFalse(self.entry(QUICK)["installed"])

    def test_the_refusals_of_the_engine_are_passed_on(self):
        self.start()
        status, message = self.refusal("POST", {"action": "install", "id": LATER})
        self.assertEqual(status, 409)
        self.assertIn("needs pinning", message)
        self.assertIn("512 GB", self.refusal("POST", {"action": "use", "id": BIG, "model": MODEL})[1])
        self.assertIn("is not installed", self.refusal("POST", {"action": "use", "id": QUICK, "model": MODEL})[1])
        self.assertIn("model 'nope' not found", self.refusal("POST", {"action": "normal", "model": "nope"})[1])
        self.assertIn("model 'nope' not found", self.refusal("POST", {"action": "check", "model": "nope"})[1])
        entry = next(entry for entry in self.listing(f"?model={MODEL}")["runtimes"] if entry["id"] == OTHER_FILES)
        self.assertEqual((entry["greyed_out"], entry["why_not"]), (True, f"it reads .odd-files files, and {MODEL} is a .gguf file"))

    def test_a_switch_that_is_off_is_told(self):
        self.start("off")
        listing = self.listing()
        self.assertFalse(listing["switched_on"])
        self.assertIn("set extra_runtimes to true in engine.json", listing["switch_note"])
        for body in ({"action": "install", "id": QUICK}, {"action": "use", "id": QUICK, "model": MODEL}):
            self.assertIn(listing["switch_note"], self.refusal("POST", body)[1])

    def test_the_recorded_answer_still_looks_like_the_real_one(self):
        self.start()
        self.assertEqual(shape_of(self.ask_the_engine(extras_engine.PATH)), shape_of(extras_engine.RECORDED))


if __name__ == "__main__":
    unittest.main()
