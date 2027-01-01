import json
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient

import arty_server
from test_service_start import DESKTOP_FOLDER, bare_environment, free_port, open_when_ready, write_config

QUESTION = "tell me a story"
WHOLE = "Once there was a fox who lived in the woods. The end of it all."
CUT_OFF = "Once there was a fox who lived in the woods...."
SLOW_SAVE_SECONDS = 5
NEVER_SECONDS = 60
SLACK_SECONDS = 3
QUIT = ("/quit", b"")
NEW_CONNECTION = ("/connection", json.dumps({"base_url": "http://127.0.0.1:9/v1", "api_key": "made-up"}).encode())
SERVICE_WITH_A_SLOW_PART = """
import sys, time
sys.path.insert(0, sys.argv[1])
import arty_server
from process import brain

def story(user_text, **options):
    yield "Once there was a fox who lived in the woods. "
    yield "The end "
    time.sleep(float(sys.argv[2]))
    yield "of it all."

save = brain.save_turn

def slow_save(*args, **kwargs):
    print("saving", flush=True)
    time.sleep(float(sys.argv[3]))
    save(*args, **kwargs)

brain.llm_stream = story
brain.save_turn = slow_save
arty_server.connection.check = lambda entered: entered.base_url
arty_server.serve()
"""


def wait_until(happened):
    deadline = time.monotonic() + NEVER_SECONDS
    while not happened():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def ask_to_end(port, headers, address, sent):
    request = urllib.request.Request(f"http://127.0.0.1:{port}{address}", data=sent, headers=headers)
    with urllib.request.urlopen(request, timeout=NEVER_SECONDS) as answer:
        assert json.loads(answer.read())["ok"]


def quit_during(tmp_path, reply_wait, save_wait, is_window_gone, asked=None):
    port = free_port()
    write_config(tmp_path, port)
    token_file, log = tmp_path / ".arty_token", tmp_path / "service.log"
    environment = bare_environment(tmp_path)
    command = [sys.executable, "-c", SERVICE_WITH_A_SLOW_PART, str(DESKTOP_FOLDER / "server"), str(reply_wait), str(save_wait)]
    with log.open("w") as output:
        service = subprocess.Popen(command, cwd=DESKTOP_FOLDER, env=environment, stdout=output, stderr=output)
    try:
        open_when_ready("/health", token_file, port).close()
        headers = {"X-Arty-Token": token_file.read_text(), "Content-Type": "application/json"}
        question = json.dumps({"text": QUESTION, "speak": False}).encode()
        window = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/chat/stream", data=question, headers=headers))
        wait_until(lambda: b"woods" in window.readline())
        if save_wait:
            wait_until(lambda: "saving" in log.read_text())
        if is_window_gone:
            window.close()
        began = time.monotonic()
        if asked:
            ask_to_end(port, headers, *asked)
        else:
            service.send_signal(signal.SIGTERM)
        service.wait(NEVER_SECONDS)
        took = time.monotonic() - began
        window.close()
    finally:
        service.kill()
        service.wait()
    history = tmp_path / "chat_history.json"
    saved = json.loads(history.read_text(encoding="utf-8")) if history.exists() else []
    return [message["content"] for message in saved], took


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a program without asking it first")
@pytest.mark.parametrize("is_window_gone", [True, False])
def test_a_slow_save_is_finished_before_the_service_ends(tmp_path, is_window_gone):
    saved, _ = quit_during(tmp_path, 0, SLOW_SAVE_SECONDS, is_window_gone)
    assert saved == [QUESTION, WHOLE]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a program without asking it first")
@pytest.mark.parametrize("is_window_gone", [True, False])
def test_a_reply_in_the_middle_is_kept_as_far_as_it_came_and_marked_as_cut_off(tmp_path, is_window_gone):
    saved, took = quit_during(tmp_path, NEVER_SECONDS, 0, is_window_gone)
    assert saved == [QUESTION, CUT_OFF]
    assert took < arty_server.STOP_WAIT_SECONDS + SLACK_SECONDS


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a program without asking it first")
def test_a_save_that_never_ends_holds_the_service_for_ten_seconds_at_most(tmp_path):
    saved, took = quit_during(tmp_path, 0, NEVER_SECONDS, True)
    assert saved == []
    assert arty_server.SAVE_WAIT_SECONDS == 10
    assert took < arty_server.STOP_WAIT_SECONDS + arty_server.SAVE_WAIT_SECONDS + SLACK_SECONDS


@pytest.mark.parametrize(("reply_wait", "save_wait", "kept"), [(0, SLOW_SAVE_SECONDS, WHOLE), (NEVER_SECONDS, 0, CUT_OFF)])
def test_a_service_that_is_asked_to_quit_saves_first_and_then_ends(tmp_path, reply_wait, save_wait, kept):
    saved, took = quit_during(tmp_path, reply_wait, save_wait, False, asked=QUIT)
    assert saved == [QUESTION, kept]
    assert took < arty_server.STOP_WAIT_SECONDS + save_wait + SLACK_SECONDS


def test_a_restart_for_a_new_connection_keeps_the_reply_in_the_middle(tmp_path):
    saved, _ = quit_during(tmp_path, NEVER_SECONDS, 0, False, asked=NEW_CONNECTION)
    assert saved == [QUESTION, CUT_OFF]


def test_a_restart_goes_through_the_saves_and_never_ends_the_program_at_once(monkeypatch):
    seen = []
    monkeypatch.setattr(arty_server.os, "kill", lambda *_told: pytest.fail("Windows ends the program right here"))
    before = signal.signal(signal.SIGTERM, lambda number, _frame: seen.append(number))
    try:
        arty_server.restart_service()
    finally:
        signal.signal(signal.SIGTERM, before)
    assert seen == [signal.SIGTERM]


def test_nobody_else_can_ask_the_service_to_quit():
    client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
    assert client.post("/quit").status_code == 403


def test_the_window_gives_the_service_time_for_its_saves_before_it_kills_it():
    main = (DESKTOP_FOLDER / "app" / "main.js").read_text(encoding="utf-8")
    for wait in ("SERVICE_STOP_WAIT_MS", "SERVICE_QUIT_WAIT_MS"):
        allowed_ms = int(re.search(rf"{wait} = (\d+);", main).group(1))
        assert allowed_ms > 1000 * (arty_server.STOP_WAIT_SECONDS + arty_server.SAVE_WAIT_SECONDS)


def test_a_reply_nobody_reads_any_more_is_kept_once(monkeypatch):
    saved = []

    def story(user_text, **options):
        yield "Once there was a fox who lived in the woods. "
        yield "The end "

    monkeypatch.setattr(arty_server.brain, "llm_stream", story)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(args))
    reply = arty_server._stream_reply(QUESTION, speak=False)
    while "woods" not in next(reply):
        pass
    reply.close()
    assert saved == [(QUESTION, CUT_OFF)]
    assert not arty_server._open_replies
