import io
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

import arty_server

DESKTOP_FOLDER = Path(__file__).resolve().parents[2]
SERVER_SCRIPT = DESKTOP_FOLDER / "server" / "arty_server.py"
OLD_TOKEN = "the-token-of-the-running-service"
START_TIMEOUT_SECONDS = 120
LONG_POLL_SECONDS = 40
STOP_TIMEOUT_SECONDS = 15


def bare_environment(data_folder):
    needed_by_windows = {"SYSTEMROOT": os.environ["SYSTEMROOT"], "USERPROFILE": str(data_folder)} if os.name == "nt" else {}
    return {"PATH": "", "HOME": str(data_folder), "ARTY_ROOT": str(DESKTOP_FOLDER), "ARTY_DATA": str(data_folder), "PYTHONUNBUFFERED": "1",
            **needed_by_windows}


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def write_config(data_folder, port):
    example = (DESKTOP_FOLDER / "arty_config.example.yaml").read_text(encoding="utf-8")
    lines = [f"  port: {port}" if line.strip().startswith("port: 8765") else line for line in example.splitlines()]
    (data_folder / "arty_config.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_a_second_service_on_a_taken_port_exits_and_leaves_the_saved_key_alone(tmp_path):
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen()
    write_config(tmp_path, holder.getsockname()[1])
    token_file = tmp_path / ".arty_token"
    token_file.write_text(OLD_TOKEN)
    environment = bare_environment(tmp_path)
    try:
        finished = subprocess.run([sys.executable, str(SERVER_SCRIPT)], cwd=DESKTOP_FOLDER, env=environment,
                                  capture_output=True, text=True, timeout=START_TIMEOUT_SECONDS)
    finally:
        holder.close()
    assert finished.returncode != 0
    assert token_file.read_text() == OLD_TOKEN
    assert "could not take" in finished.stderr


def test_the_saved_key_is_written_only_after_the_port_is_bound(tmp_path, monkeypatch):
    port = free_port()
    token_file = tmp_path / ".arty_token"
    events = []

    class FakeServer:
        def __init__(self, config):
            pass

        def run(self, sockets):
            events.append(("run", sockets[0].getsockname()[1]))

    monkeypatch.setattr(arty_server, "TOKEN_FILE", token_file)
    monkeypatch.setattr(arty_server, "config", {"bridge": {"host": "127.0.0.1", "port": port}})
    monkeypatch.setattr(arty_server, "pairing_code", lambda: None)
    monkeypatch.setattr(arty_server, "offer_link_if_wanted", lambda: None)
    monkeypatch.setattr(arty_server.browser_connection, "refresh_in_background", lambda: None)
    monkeypatch.setattr(arty_server.notifications, "start", lambda: None)
    monkeypatch.setattr(arty_server.brain, "watch_announcements", lambda handler: None)
    monkeypatch.setattr(arty_server, "start_noticing", lambda: None)

    def write_token_while_checking_the_port():
        with socket.socket() as rival:
            try:
                rival.bind(("127.0.0.1", port))
            except OSError:
                events.append(("token", True))
            else:
                events.append(("token", False))

    monkeypatch.setattr(arty_server, "_write_token", write_token_while_checking_the_port)
    monkeypatch.setattr("uvicorn.Server", FakeServer)
    arty_server.serve()
    assert [name for name, _ in events] == ["token", "run"]
    assert events[0][1] is True
    assert events[1][1] == port


def test_a_command_in_any_language_can_be_written_to_the_log(tmp_path, monkeypatch):
    logs = {name: io.BytesIO() for name in ("stdout", "stderr")}

    class FakeServer:
        def __init__(self, _config):
            pass

        def run(self, sockets):
            sockets[0].close()
            for name in logs:
                print("[computer] $ echo \u65e5\u672c \ud800", file=getattr(sys, name), flush=True)

    for name, log in logs.items():
        monkeypatch.setattr(sys, name, io.TextIOWrapper(log, encoding="cp1252", errors="strict"))
    monkeypatch.setattr(arty_server, "TOKEN_FILE", tmp_path / ".arty_token")
    monkeypatch.setattr(arty_server, "config", {"bridge": {"host": "127.0.0.1", "port": free_port()}})
    for name in ("_write_token", "pairing_code", "offer_link_if_wanted", "start_noticing"):
        monkeypatch.setattr(arty_server, name, lambda: None)
    monkeypatch.setattr(arty_server.browser_connection, "refresh_in_background", lambda: None)
    monkeypatch.setattr(arty_server.notifications, "start", lambda: None)
    monkeypatch.setattr(arty_server.brain, "watch_announcements", lambda handler: None)
    monkeypatch.setattr("uvicorn.Server", FakeServer)
    arty_server.serve()
    assert ["\u65e5\u672c \\ud800" in log.getvalue().decode("utf-8") for log in logs.values()] == [True, True]


def test_the_service_starts_without_a_place_for_its_log(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", None)
        arty_server.write_the_log_in_utf8()


def test_nothing_else_can_take_a_port_the_service_has_bound():
    port = free_port()
    first = arty_server.bind_service_socket("127.0.0.1", port)
    try:
        with pytest.raises(OSError, match="could not take"):
            arty_server.bind_service_socket("127.0.0.1", port)
    finally:
        first.close()


def open_when_ready(route, token_file, port):
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while True:
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{port}{route}", headers={"X-Arty-Token": token_file.read_text()})
            return urllib.request.urlopen(request, timeout=START_TIMEOUT_SECONDS)
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a program without asking it first")
def test_the_service_stops_soon_while_the_window_waits_for_news(tmp_path):
    port = free_port()
    write_config(tmp_path, port)
    token_file = tmp_path / ".arty_token"
    environment = bare_environment(tmp_path)
    service = subprocess.Popen([sys.executable, str(SERVER_SCRIPT)], cwd=DESKTOP_FOLDER, env=environment,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        open_when_ready("/health", token_file, port).close()
        with socket.create_connection(("127.0.0.1", port)) as window:
            window.sendall(f"GET /control?timeout={LONG_POLL_SECONDS} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                           f"X-Arty-Token: {token_file.read_text()}\r\n\r\n".encode())
            time.sleep(1)
            service.send_signal(signal.SIGTERM)
            service.wait(STOP_TIMEOUT_SECONDS)
    finally:
        service.kill()
        service.wait()
