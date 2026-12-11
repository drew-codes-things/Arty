import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

import arty_server

DESKTOP_FOLDER = Path(__file__).resolve().parents[2]
SERVER_SCRIPT = DESKTOP_FOLDER / "server" / "arty_server.py"
OLD_TOKEN = "the-token-of-the-running-service"
START_TIMEOUT_SECONDS = 120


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
    environment = {"PATH": "", "ARTY_ROOT": str(DESKTOP_FOLDER), "ARTY_DATA": str(tmp_path), "PYTHONUNBUFFERED": "1"}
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


def test_nothing_else_can_take_a_port_the_service_has_bound():
    port = free_port()
    first = arty_server.bind_service_socket("127.0.0.1", port)
    try:
        with pytest.raises(OSError, match="could not take"):
            arty_server.bind_service_socket("127.0.0.1", port)
    finally:
        first.close()
