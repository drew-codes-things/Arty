import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub"))

import pytest

import taught_voice

STATUS = {"available": True, "on": True, "teaching": False, "kept": True, "taught": 1_800_000_000, "note": ""}


@pytest.mark.parametrize("wish", taught_voice.WISHES)
def test_a_known_wish_is_passed_on(wish):
    assert taught_voice.wish_in({"wish": wish}) == wish


@pytest.mark.parametrize("body", [None, [], "on", {}, {"wish": "dance"}, {"wish": True}, {"wish": ["on"]}])
def test_any_other_wish_is_refused(body):
    assert taught_voice.wish_in(body) is None


def test_the_page_never_keeps_more_than_the_state():
    assert taught_voice.checked_status({**STATUS, "vector": [0.1], "note": "x" * 900}) == {**STATUS, "note": "x" * taught_voice.MAX_NOTE_CHARS}


@pytest.mark.parametrize("taught, is_kept", [(1_800_000_000, True), (0, False)])
def test_an_older_assistant_that_does_not_say_what_is_kept_is_understood(taught, is_kept):
    told = {name: value for name, value in STATUS.items() if name != "kept"}
    assert taught_voice.checked_status({**told, "taught": taught}) == {**told, "taught": taught, "kept": is_kept}


@pytest.mark.parametrize("change", [{"on": 1}, {"available": None}, {"kept": None}, {"taught": -1}, {"taught": True}, {"taught": "now"}, {"note": None}])
def test_a_state_that_makes_no_sense_is_refused(change):
    assert taught_voice.checked_status({**STATUS, **change}) is None


PAGE_SCRIPT = Path(__file__).resolve().parents[1] / "hub" / "static" / "app.js"
PAGE_STAND_IN = """
const parts = {};
const part = () => ({ dataset: {}, addEventListener() {}, replaceChildren() {}, append() {} });
global.document = { getElementById: id => (parts[id] ??= part()), createElement: part };
global.window = { location: {} };
global.navigator ??= { userAgent: 'test' };
global.setInterval = () => 0;
const voice_check = JSON.parse(process.argv[1]) ?? undefined;
global.fetch = async () => ({ ok: true, status: 200, json: async () => ({ devices: [], voice_check }) });
require('node:vm').runInThisContext(require('node:fs').readFileSync(process.argv[2], 'utf8'));
setTimeout(() => console.log(JSON.stringify({ forget: !parts.voiceForget.disabled, note: parts.voiceNote.textContent })), 50);
"""


def page_shows(status):
    ran = subprocess.run(["node", "-e", PAGE_STAND_IN, json.dumps(status), str(PAGE_SCRIPT)], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(ran.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="the page needs node")
@pytest.mark.parametrize("status, can_forget", [
    ({**STATUS, "on": False, "taught": 0, "available": False, "note": "damaged"}, True), (STATUS, True),
    ({**STATUS, "on": False}, True), (taught_voice.NOTHING_KNOWN, False)])
def test_forget_is_offered_whenever_a_voice_file_exists(status, can_forget):
    assert page_shows(status)["forget"] is can_forget


@pytest.mark.skipif(shutil.which("node") is None, reason="the page needs node")
def test_the_page_names_the_setting_for_other_voice_programs_once_the_check_is_on():
    assert "only_named_apps_approve" in page_shows(STATUS)["note"]
    assert "only_named_apps_approve" not in page_shows({**STATUS, "on": False})["note"]


@pytest.mark.skipif(shutil.which("node") is None, reason="the page needs node")
def test_the_page_warns_what_else_the_setting_stops_beside_naming_it():
    setting, _, warning = page_shows(STATUS)["note"].partition("only_named_apps_approve")
    assert "no longer counts" in warning and "browser chat" in warning


@pytest.mark.skipif(shutil.which("node") is None, reason="the page needs node")
@pytest.mark.parametrize("status", [None, taught_voice.NOTHING_KNOWN])
def test_the_page_says_to_update_when_the_other_side_is_older(status):
    shown = page_shows(status)
    assert "update" in shown["note"].lower() and not shown["forget"]


def hub_scenario(tmp_path, monkeypatch, scenario):
    pytest.importorskip("aiohttp.test_utils")
    from test_hub_http import run_with_client
    return run_with_client(tmp_path, monkeypatch, scenario)


def test_the_page_asks_the_assistant_and_shows_what_it_says(tmp_path, monkeypatch):
    async def scenario(client):
        _, assistant_key = client.app["devices"].add("Arty", "assistant", "assistant")
        _, pc_key = client.app["devices"].add("My PC", "debian", "pc")
        microphone = client.app["microphone"]

        async def quiet_subscribe():
            return asyncio.Queue()

        monkeypatch.setattr(microphone, "subscribe", quiet_subscribe)
        monkeypatch.setattr(microphone, "unsubscribe", lambda queue: None)
        ws = await client.ws_connect("/ws/mic", headers={"Authorization": f"Bearer {assistant_key}"})
        await ws.receive_json()
        bad = await client.post("/api/voice-check", json={"wish": "dance"})
        asked = await client.post("/api/voice-check", json={"wish": "teach"})
        pushed = await ws.receive_json(timeout=5)
        await ws.close()
        refused = await client.post("/assistant/voice-check", json=STATUS, headers={"Authorization": f"Bearer {pc_key}"})
        told = await client.post("/assistant/voice-check", json=STATUS, headers={"Authorization": f"Bearer {assistant_key}"})
        headers = {"Authorization": f"Bearer {assistant_key}"}
        nonsense = [await client.post("/assistant/voice-check", data=sent, headers=headers) for sent in ("not JSON", "{}")]
        assert [answer.status for answer in nonsense] == [400, 400]
        shown = (await (await client.get("/api/status")).json())["voice_check"]
        return bad.status, asked.status, pushed, refused.status, told.status, shown

    assert hub_scenario(tmp_path, monkeypatch, scenario) == (400, 200, {"voice_check": "teach"}, 403, 200, STATUS)


def test_the_voice_check_needs_login_and_same_site(tmp_path, monkeypatch):
    async def scenario(client):
        cross_site = await client.post("/api/voice-check", json={"wish": "off"}, headers={"Origin": "http://evil.example"})
        client.session.cookie_jar.clear()
        signed_out = await client.post("/api/voice-check", json={"wish": "off"})
        no_key = await client.post("/assistant/voice-check", json=STATUS)
        return cross_site.status, signed_out.status, no_key.status

    assert hub_scenario(tmp_path, monkeypatch, scenario) == (403, 401, 401)
