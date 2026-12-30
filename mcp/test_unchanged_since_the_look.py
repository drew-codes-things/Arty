import asyncio
import hashlib
import os
import subprocess
import sys
import time
import types

sys.path.insert(0, os.path.dirname(__file__))

import pytest

pytest.importorskip("mcp.server.fastmcp")
import homelab_server as homelab
import remote
import workspace_server as ws

LAST_SEEN_META = "arty/last_seen"
NOTHING = hashlib.sha256(b"").hexdigest()
SLOW_COMMAND = "sleep 2; echo 'the only copy' > ~/notes.txt"


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    def here(command, stdin=None, timeout=None, merge_errors=True, **_settings):
        done = subprocess.run(["bash", "-c", command], env={**os.environ, "HOME": str(tmp_path)}, input=stdin or b"",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge_errors else subprocess.PIPE)
        return done.returncode, done.stdout
    for module in (remote, ws, homelab):
        monkeypatch.setattr(module, "ssh", here)
    return tmp_path


def last_seen(monkeypatch, server, mark):
    meta = types.SimpleNamespace(model_extra={LAST_SEEN_META: mark} if mark else {})
    monkeypatch.setattr(server.mcp, "get_context", lambda: types.SimpleNamespace(request_context=types.SimpleNamespace(meta=meta)))


def mark_of(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_a_write_that_queued_behind_a_slow_command_does_not_erase_what_it_made(monkeypatch, desktop):
    last_seen(monkeypatch, ws, NOTHING)
    look = {"path": "~/notes.txt", "just_a_look": True}

    async def look_twice_and_write():
        slow = asyncio.create_task(ws.mcp.call_tool("run_command", {"command": SLOW_COMMAND}))
        await asyncio.sleep(0.5)
        looks = [await ws.mcp.call_tool("read_file", look) for _ in range(2)]
        began = time.monotonic()
        answer = await ws.mcp.call_tool("write_file", {"path": "~/notes.txt", "content": "tea"})
        waited = time.monotonic() - began
        await slow
        return [str(seen) for seen in looks], str(answer), waited

    looks, answer, waited = asyncio.run(look_twice_and_write())
    assert all("no such file" in seen for seen in looks) and waited > 1
    assert (desktop / "notes.txt").read_text() == "the only copy\n"
    assert remote.CHANGED_REFUSAL in answer


def test_the_second_of_two_chats_that_saw_the_same_file_is_refused(monkeypatch, desktop):
    (desktop / "notes.txt").write_text("tea\n")
    last_seen(monkeypatch, ws, mark_of("tea\n"))

    async def both():
        return await asyncio.gather(*(ws.mcp.call_tool("write_file", {"path": "~/notes.txt", "content": f"tea\n{who}\n"}) for who in ("Sam", "Jo")))

    answers = [str(answer) for answer in asyncio.run(both())]
    assert sum(remote.CHANGED_REFUSAL in answer for answer in answers) == 1
    assert (desktop / "notes.txt").read_text() in ("tea\nSam\n", "tea\nJo\n")
    assert [file.name for file in desktop.iterdir() if file.name.startswith(".arty-write")] == []


@pytest.mark.parametrize("held, seen", [(None, ""), ("", ""), ("tea", "tea\n"), ("tea\n", "tea\n"), ("tea\r\n\n  rum \n\n", "tea\r\n\n  rum \n\n"), ("Gr\u00fc\u00dfe\n-n", "Gr\u00fc\u00dfe\n-n\n")])
def test_a_file_that_is_as_it_was_seen_is_written(monkeypatch, desktop, held, seen):
    if held is not None:
        (desktop / "notes.txt").write_bytes(held.encode())
    last_seen(monkeypatch, ws, mark_of(seen))
    assert ws.write_file("~/notes.txt", "rum").startswith("wrote")
    assert (desktop / "notes.txt").read_text() == "rum"


def test_a_call_without_a_mark_writes_as_before(monkeypatch, desktop):
    (desktop / "notes.txt").write_text("tea")
    last_seen(monkeypatch, ws, "")
    assert ws.write_file("~/notes.txt", "rum").startswith("wrote")
    assert ws.edit_file("~/notes.txt", "rum", "gin") == "edited"


def test_an_edit_of_a_file_that_changed_elsewhere_is_refused(monkeypatch, desktop):
    (desktop / "notes.txt").write_text("tea\nmilk\n")
    last_seen(monkeypatch, ws, mark_of("tea\n"))
    assert ws.edit_file("~/notes.txt", "tea", "rum") == remote.CHANGED_REFUSAL
    last_seen(monkeypatch, ws, mark_of("tea\nmilk\n"))
    assert ws.edit_file("~/notes.txt", "tea", "rum") == "edited"


def test_a_file_that_cannot_be_read_any_more_is_not_taken_for_an_empty_one(monkeypatch, desktop):
    (desktop / "notes.txt").write_text("the only copy")
    (desktop / "notes.txt").chmod(0)
    if os.access(desktop / "notes.txt", os.R_OK):
        pytest.skip("this account reads every file")
    last_seen(monkeypatch, ws, NOTHING)
    assert ws.write_file("~/notes.txt", "rum") == remote.CHANGED_REFUSAL


def test_a_copy_from_the_cloud_does_not_go_over_a_file_that_came_meanwhile(monkeypatch, desktop):
    monkeypatch.setattr(homelab, "_dav", lambda *_asked: b"from the cloud")
    copy = desktop / "nextcloud" / "lease.txt"
    copy.parent.mkdir()
    copy.write_text("signed by me")
    last_seen(monkeypatch, homelab, NOTHING)
    assert homelab.nextcloud_get("lease.txt") == remote.CHANGED_REFUSAL
    assert copy.read_text() == "signed by me"
    last_seen(monkeypatch, homelab, mark_of("signed by me\n"))
    assert homelab.nextcloud_get("lease.txt").startswith("Saved")
    assert copy.read_text() == "from the cloud"
