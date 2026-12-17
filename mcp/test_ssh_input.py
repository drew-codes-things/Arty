import os
import subprocess
import sys
from pathlib import Path

MCP_FOLDER = Path(__file__).resolve().parent
NEXT_TOOL_CALL = b'{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"active_window","arguments":{}}}\n'
COUNTING_SSH = "#!/bin/sh\nwc -c\n"
CHILD_SECONDS = 30


def ssh_from_a_tool_server(tmp_path: Path, call: str) -> str:
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    fake = folder / "ssh"
    fake.write_text(COUNTING_SSH)
    fake.chmod(0o755)
    environment = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "WORKSPACE_HOST": "desktop.invalid",
                   "WORKSPACE_ENV": str(tmp_path / "no-such.env"), "WORKSPACE_CONTROL_DIR": str(tmp_path / "control")}
    script = f"import sys; sys.path.insert(0, {str(MCP_FOLDER)!r}); import remote; print({call}[1].decode().strip())"
    done = subprocess.run([sys.executable, "-c", script], input=NEXT_TOOL_CALL, capture_output=True, env=environment,
                          timeout=CHILD_SECONDS)
    assert done.returncode == 0, done.stderr
    return done.stdout.decode().strip()


def test_ssh_without_input_does_not_read_the_tool_servers_own_input(tmp_path):
    assert ssh_from_a_tool_server(tmp_path, "remote.ssh('screen size')") == "0"


def test_ssh_with_input_still_sends_it(tmp_path):
    assert ssh_from_a_tool_server(tmp_path, "remote.ssh('write', stdin=b'hello')") == "5"
