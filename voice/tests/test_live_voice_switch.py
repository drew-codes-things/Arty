import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub"))

import pytest

import live_voice

STATUS = {"available": True, "ready": True, "note": ""}
STATIC = Path(__file__).resolve().parents[1] / "hub" / "static"
PAGE_STAND_IN = """
const parts = {};
const listeners = {};
const part = id => ({ dataset: {}, hidden: true, addEventListener(name, act) { listeners[id] = act; }, replaceChildren() {}, append() {} });
global.document = { getElementById: id => (parts[id] ??= part(id)), createElement: part };
global.window = { location: {} };
global.navigator ??= { userAgent: 'test' };
global.setInterval = () => 0;
const live_voice = JSON.parse(process.argv[1]) ?? undefined;
const answered = JSON.parse(process.argv[4] ?? 'null') ?? live_voice;
const sent = [];
global.fetch = async (url, options) => {
  if (options) sent.push([url, options.body]);
  return { ok: process.argv[3] !== 'fails' || !options, status: 200, text: async () => 'no', json: async () => (options ? { live_voice: answered } : { devices: [], live_voice }) };
};
require('node:vm').runInThisContext(require('node:fs').readFileSync(process.argv[2], 'utf8'));
setTimeout(async () => {
  if (process.argv[3]) await listeners.liveToggle({ target: { checked: process.argv[3] !== 'off' } });
  console.log(JSON.stringify({ hidden: parts.liveCard.hidden, on: parts.liveToggle.checked, disabled: parts.liveToggle.disabled, note: parts.liveNote.textContent, sent }));
}, 50);
"""
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="the page needs node")


def page_shows(status, press="", answered=None):
    ran = subprocess.run(["node", "-e", PAGE_STAND_IN, json.dumps(status), str(STATIC / "app.js"), press, json.dumps(answered)], capture_output=True, text=True,
                         timeout=30, check=True)
    return json.loads(ran.stdout)


@needs_node
@pytest.mark.parametrize("status, is_hidden", [
    ({**STATUS, "on": False}, False), ({**STATUS, "on": True}, False), ({**STATUS, "available": False, "on": True}, False),
    ({**STATUS, "available": False, "on": False}, True), (None, True)])
def test_the_switch_is_hidden_only_while_it_is_off_and_not_offered(status, is_hidden):
    assert page_shows(status)["hidden"] is is_hidden


@needs_node
def test_the_page_says_what_the_switch_does_now():
    assert "normal voice" in page_shows({**STATUS, "on": False})["note"]
    assert "only talk" in page_shows({**STATUS, "on": True})["note"]
    assert "ready" in page_shows({**STATUS, "on": True, "ready": False})["note"]


@needs_node
@pytest.mark.parametrize("note, reason", [("There is no room on the card.", "There is no room on the card."), ("", "isn't there")])
def test_a_switch_that_is_on_without_effect_says_why_and_can_be_turned_off(note, reason):
    status = {"available": False, "ready": False, "note": note, "on": True}
    shown = page_shows(status)
    assert (shown["hidden"], shown["on"], shown["disabled"]) == (False, True, False)
    assert reason in shown["note"] and "On, but not used now" in shown["note"] and "\n" not in shown["note"]
    assert page_shows(status, "off")["sent"] == [["/api/live-voice", '{"enabled":false}']]


@needs_node
def test_a_switch_that_was_shown_stays_when_it_is_turned_off_without_room():
    status = {"available": False, "ready": False, "note": "There is no room on the card.", "on": True}
    shown = page_shows(status, "off", {**status, "on": False})
    assert (shown["hidden"], shown["on"], shown["disabled"]) == (False, False, False)
    assert shown["note"].startswith("Off")


@needs_node
def test_pressing_the_switch_sends_the_wish_and_a_failure_puts_it_back():
    shown = page_shows({**STATUS, "on": True}, "works")
    assert shown["sent"] == [["/api/live-voice", '{"enabled":true}']] and shown["on"] is True
    failed = page_shows({**STATUS, "on": False}, "fails")
    assert failed["on"] is False and "Couldn't" in failed["note"]


def test_the_card_is_hidden_before_the_page_knows_anything():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<section class="card" id="liveCard" hidden>' in page


@pytest.mark.parametrize("body", [None, [], {}, {**STATUS, "available": 1}, {**STATUS, "note": None}, {"available": True}])
def test_a_state_that_makes_no_sense_is_refused(body):
    assert live_voice.checked_status(body) is None


def test_only_the_state_is_taken():
    assert live_voice.checked_status({**STATUS, "sound": "x", "note": "n" * 900}) == {**STATUS, "note": "n" * live_voice.MAX_NOTE_CHARS}


def test_it_is_off_until_switched_on_and_stays_as_set(tmp_path):
    switch = live_voice.LiveVoice(str(tmp_path))
    assert switch.is_on is False
    switch.set(True)
    assert live_voice.LiveVoice(str(tmp_path)).is_on is True
    (tmp_path / "live_voice.json").write_text("broken")
    assert switch.is_on is False


def test_an_assistant_that_went_quiet_offers_nothing(tmp_path):
    now = [100.0]
    switch = live_voice.LiveVoice(str(tmp_path), lambda: now[0])
    assert switch.state()["available"] is False
    switch.told(STATUS)
    assert switch.state() == {**STATUS, "on": False}
    now[0] += live_voice.TOLD_SECONDS + 1
    assert switch.state()["available"] is False


APLAY = """#!/bin/sh
echo "$@" > "$HEARD.args"
exec cat > "$HEARD"
"""


@pytest.fixture
def speakers(tmp_path, monkeypatch):
    pytest.importorskip("aiohttp")
    import voice_hub
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "aplay").write_text(APLAY)
    (tools / "aplay").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HEARD", str(tmp_path / "heard"))
    monkeypatch.setattr(voice_hub, "DATA_DIR", str(tmp_path))
    return voice_hub.Speakers()


async def pieces(*sounds, forever=False):
    for sound in sounds:
        yield sound
    while forever:
        await asyncio.sleep(0.02)
        yield b"\x01\x02" * 100


def test_a_stream_of_sound_goes_to_the_speakers_as_it_comes(speakers, tmp_path):
    problem = asyncio.run(speakers.play_stream(pieces(b"ab", b"", b"cd"), 24000, speakers.generation))
    assert problem == "" and (tmp_path / "heard").read_bytes() == b"abcd"
    assert "-r 24000" in (tmp_path / "heard.args").read_text()


def test_stop_ends_a_stream_at_once(speakers):
    async def run():
        playing = asyncio.create_task(speakers.play_stream(pieces(forever=True), 24000, speakers.generation))
        async with asyncio.timeout(3):
            while speakers.process is None:
                await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
        began = time.monotonic()
        assert await speakers.stop()
        await asyncio.wait_for(playing, 1)
        return time.monotonic() - began, speakers.process

    seconds, process = asyncio.run(run())
    assert seconds < 0.5 and process is None


def test_a_stream_from_before_a_stop_is_not_played(speakers, tmp_path):
    async def run():
        before = speakers.generation
        await speakers.stop()
        return await speakers.play_stream(pieces(b"ab"), 24000, before)

    asyncio.run(run())
    assert not (tmp_path / "heard").exists()


def test_a_stream_ends_after_its_longest_time(speakers, monkeypatch):
    import voice_hub
    monkeypatch.setattr(voice_hub, "MAX_STREAM_SECONDS", 0.2)
    assert asyncio.run(asyncio.wait_for(speakers.play_stream(pieces(forever=True), 24000, 0), 3))


def hub_scenario(tmp_path, monkeypatch, scenario):
    pytest.importorskip("aiohttp.test_utils")
    from test_hub_http import run_with_client
    return run_with_client(tmp_path, monkeypatch, scenario)


def test_the_page_switches_it_and_the_assistant_hears_of_it(tmp_path, monkeypatch):
    async def scenario(client):
        _, assistant_key = client.app["devices"].add("Arty", "assistant", "assistant")
        _, pc_key = client.app["devices"].add("My PC", "debian", "pc")
        microphone = client.app["microphone"]

        async def quiet_subscribe():
            return asyncio.Queue()

        monkeypatch.setattr(microphone, "subscribe", quiet_subscribe)
        monkeypatch.setattr(microphone, "unsubscribe", lambda queue: None)
        mine = {"Authorization": f"Bearer {assistant_key}"}
        ws = await client.ws_connect("/ws/mic", headers=mine)
        first = await ws.receive_json()
        cross_site = await client.post("/api/live-voice", json={"enabled": True}, headers={"Origin": "http://evil.example"})
        asked = await client.post("/api/live-voice", json={"enabled": True})
        pushed = await ws.receive_json(timeout=5)
        await ws.close()
        refused = await client.post("/assistant/live-voice", json=STATUS, headers={"Authorization": f"Bearer {pc_key}"})
        told = await client.post("/assistant/live-voice", json=STATUS, headers=mine)
        shown = (await (await client.get("/api/status")).json())["live_voice"]
        return first["live_voice"], cross_site.status, asked.status, pushed, refused.status, told.status, shown

    assert hub_scenario(tmp_path, monkeypatch, scenario) == (False, 403, 200, {"live_voice": True}, 403, 200, {**STATUS, "on": True})


def test_only_the_assistant_may_stream_and_never_beside_a_linked_pc(tmp_path, monkeypatch):
    async def scenario(client):
        _, assistant_key = client.app["devices"].add("Arty", "assistant", "assistant")
        _, pc_key = client.app["devices"].add("My PC", "debian", "pc")
        mine, theirs = ({"Authorization": f"Bearer {key}"} for key in (assistant_key, pc_key))
        by_a_pc = await client.post("/speak/stream?rate=24000", data=b"ab", headers=theirs)
        odd_rate = await client.post("/speak/stream?rate=1", data=b"ab", headers=mine)
        speaker = await client.ws_connect("/ws/speaker", headers=theirs)
        beside_a_pc = await client.post("/speak/stream?rate=24000", data=b"ab", headers=mine)
        await speaker.close()
        return by_a_pc.status, odd_rate.status, beside_a_pc.status

    assert hub_scenario(tmp_path, monkeypatch, scenario) == (403, 400, 409)
