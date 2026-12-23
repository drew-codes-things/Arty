import os
import socket
import sys
from collections.abc import Mapping
from pathlib import Path

SWITCH = "ARTY_KEY_PROXY"
SWITCHED_ON = "on"
RUN_AS = "/usr/bin/setpriv"
TOOLS_SOCKET = "ARTY_HOMELAB_TOOLS"
PYTHON = "/usr/bin/python3"
STANDARD_FILES = (0, 1, 2)


def is_key_proxy_on(environment: Mapping[str, str]) -> bool:
    return environment.get(SWITCH, "").strip().lower() == SWITCHED_ON


def behind_key_proxy(name: str, spec, tools_socket: str = ""):
    settings = spec.get("key_proxy") if isinstance(spec, dict) else None
    if settings is None:
        return spec
    account, extra = (settings.get("account"), settings.get("env")) if isinstance(settings, dict) else (None, None)
    if not isinstance(account, str) or not account or not isinstance(extra, dict):
        raise ValueError(f"tool server {name}: key_proxy needs an account and an env")
    if not isinstance(spec.get("command"), str) or not isinstance(spec.get("args", []), list):
        return spec
    if tools_socket:
        return {"command": PYTHON, "args": ["-I", str(Path(__file__).resolve()), "ask", tools_socket]}
    return {**spec, "command": RUN_AS,
            "args": [f"--reuid={account}", f"--regid={account}", "--clear-groups", "--", spec["command"], *spec.get("args", [])],
            "env": {**spec.get("env", {}), **extra}}


def ask(path: str) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(path)
        socket.send_fds(connection, [b"files"], STANDARD_FILES)
        for descriptor in STANDARD_FILES:
            os.close(descriptor)
        while connection.recv(1):
            pass


def serve(command: list[str]) -> None:
    connection = socket.socket(fileno=os.dup(STANDARD_FILES[0]))
    given = socket.recv_fds(connection, 1024, len(STANDARD_FILES))[1]
    if len(given) != len(STANDARD_FILES):
        raise SystemExit("the tool hub did not hand over its three files")
    for descriptor, target in zip(given, STANDARD_FILES, strict=True):
        os.dup2(descriptor, target)
        os.close(descriptor)
    connection.set_inheritable(True)
    os.execv(command[0], command)


if __name__ == "__main__":
    if sys.argv[1] == "ask":
        ask(sys.argv[2])
    else:
        serve(sys.argv[2:])
