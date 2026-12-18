import asyncio
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
REPO = SERVER.parents[2]
sys.path.insert(0, str(SERVER))
sys.path.append(str(REPO / "voice" / "assistant"))

from process import brain
from process.wake_words import SharedWakeWords
from wake import find_wake
from wake_list import WakeList

KEY = "wake-sync-test-key"
STARTUP_SECONDS = 60
BRAIN_ON_A_FREE_PORT = """
import sys
from http.server import ThreadingHTTPServer
sys.path.insert(0, sys.argv[1])
import brain, store, wake_words
store.init()
wake_words.init()
server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
print(server.server_address[1], flush=True)
server.serve_forever()
"""


@pytest.fixture
def real_brain(tmp_path):
    state = tmp_path / "brain"
    state.mkdir()
    environment = {**os.environ, "BRAIN_API_KEY": KEY, "MCPO_API_KEY": KEY, "PYTHONDONTWRITEBYTECODE": "1"}
    for variable, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                           ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                           ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                           ("SERVER_ALERTS_STATE", "server-alerts.json")):
        environment[variable] = str(state / name)
    process = subprocess.Popen([sys.executable, "-c", BRAIN_ON_A_FREE_PORT, str(REPO / "brain")], env=environment,
                               cwd=state, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        port = process.stdout.readline().strip()
        assert port.isdigit(), "the brain didn't start"
        yield process, f"http://127.0.0.1:{port}/v1"
    finally:
        process.terminate()
        process.wait(timeout=STARTUP_SECONDS)


def voice_fetch(base):
    def get(since):
        query = "" if since is None else "?" + urllib.parse.urlencode({"since": since})
        request = urllib.request.Request(f"{base}/wake-words{query}", headers={"Authorization": f"Bearer {KEY}"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    async def fetch(since):
        return await asyncio.to_thread(get, since)

    return fetch


def put_from_a_phone(base, words, version):
    body = json.dumps({"words": words, "version": version}).encode()
    request = urllib.request.Request(f"{base}/wake-words", data=body, method="PUT",
                                     headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def inline(work):
    work()


def test_an_edit_on_one_device_reaches_the_others_and_survives_the_brain_going_away(real_brain, tmp_path, monkeypatch):
    process, base = real_brain
    monkeypatch.setattr(brain, "_base", lambda: base)
    monkeypatch.setattr(brain, "API_KEY", KEY)
    desktop = SharedWakeWords(brain.wake_words, brain.save_wake_words, tmp_path / "desktop.json", start=inline)
    room = WakeList(voice_fetch(base), tmp_path / "room.json")

    desktop.words()
    assert desktop.state()["version"] == 0 and desktop.state()["source"] == "brain"
    desktop.save(["Jarvis", "Arty"], 0)
    asyncio.run(room.refresh())
    assert find_wake("hey jarvis, lights on", rules=room.rules) == (True, "lights on")

    assert put_from_a_phone(base, ["Friday"], 1)["version"] == 2
    desktop.refresh()
    asyncio.run(room.refresh())
    assert desktop.words() == ["Friday"]
    assert find_wake("hey friday play music", rules=room.rules) == (True, "play music")
    assert find_wake("hey jarvis play music", rules=room.rules)[0] is False

    process.terminate()
    process.wait(timeout=STARTUP_SECONDS)
    offline_desktop = SharedWakeWords(brain.wake_words, brain.save_wake_words, tmp_path / "desktop.json", start=inline)
    offline_room = WakeList(voice_fetch(base), tmp_path / "room.json")
    assert offline_desktop.words() == ["Friday"]
    assert asyncio.run(offline_room.refresh()) is False
    assert offline_room.rules.words == ("Friday",)
