import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HUB_FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB_FOLDER))

import key_proxy  # noqa: E402
import tool_account  # noqa: E402

SHIPPED = json.loads((HUB_FOLDER.parent / "mcp" / "tool-hub.json").read_text())["mcpServers"]


class ToolAccount(unittest.TestCase):
    def test_only_the_word_on_switches_it_on(self):
        for value in ("on", "ON", " on "):
            self.assertTrue(tool_account.is_key_proxy_on({"ARTY_KEY_PROXY": value}), value)
        for environment in ({}, {"ARTY_KEY_PROXY": ""}, {"ARTY_KEY_PROXY": "off"}, {"ARTY_KEY_PROXY": "0"}):
            self.assertFalse(tool_account.is_key_proxy_on(environment), environment)

    def test_the_homelab_server_runs_under_its_own_account(self):
        spec = tool_account.behind_key_proxy("homelab", SHIPPED["homelab"])
        account = key_proxy.ACCOUNTS[key_proxy.HOMELAB]
        self.assertEqual([spec["command"], *spec["args"]],
                         ["/usr/bin/setpriv", f"--reuid={account}", f"--regid={account}", "--clear-groups", "--",
                          "/opt/ai-mcp/bin/python", "/srv/ai/mcp/homelab_server.py"])
        self.assertEqual(spec["env"]["KEY_PROXY_SOCKET"], key_proxy.LISTEN_SOCKET)
        self.assertFalse(spec["env"]["HOMELAB_ENV"].startswith("/srv/ai/secrets"))

    def test_a_hub_that_is_not_root_asks_for_the_homelab_server_at_a_socket(self):
        spec = tool_account.behind_key_proxy("homelab", SHIPPED["homelab"], "/run/made-up.sock")
        self.assertEqual([spec["command"], *spec["args"]], ["/usr/bin/python3", "-I", str(HUB_FOLDER / "tool_account.py"), "ask", "/run/made-up.sock"])
        self.assertNotIn("env", spec)

    def test_what_the_hub_says_and_hears_goes_through_the_socket_until_it_hangs_up(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = f"{folder}/tools.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listening:
            listening.bind(path)
            listening.listen()
            spec = tool_account.behind_key_proxy("homelab", SHIPPED["homelab"], path)
            asking = subprocess.Popen([sys.executable, *spec["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            connection = listening.accept()[0]
        served = subprocess.Popen([sys.executable, "-I", tool_account.__file__, "serve", "/bin/sh", "-c", 'read line; echo "heard $line"; echo aside >&2; cat; exit 0'],
                                  stdin=connection, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        connection.close()
        said, aside = asking.communicate(b"one\ntwo\n", timeout=20)
        self.assertEqual((said, aside, asking.returncode, served.wait(20)), (b"heard one\ntwo\n", b"aside\n", 0, 0))

    def test_the_hub_hears_the_end_from_the_server_alone_as_the_asker_keeps_no_copy(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listening:
            listening.bind(f"{folder}/tools.sock")
            listening.listen()
            asking = subprocess.Popen([sys.executable, "-I", tool_account.__file__, "ask", f"{folder}/tools.sock"], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            connection = listening.accept()[0]
        self.addCleanup(asking.communicate)
        self.addCleanup(connection.close)
        for descriptor in socket.recv_fds(connection, 1024, 3)[1]:
            os.close(descriptor)
        ended = select.select([asking.stdout], [], [], 10)[0]
        self.assertEqual((ended, asking.poll()), ([asking.stdout], None))
        self.assertEqual(asking.stdout.read(), b"")

    def test_a_visitor_that_hands_over_no_files_gets_nothing_started(self):
        visitor, taken = socket.socketpair()
        served = subprocess.Popen([sys.executable, "-I", tool_account.__file__, "serve", "/bin/sh", "-c", "echo started"], stdin=taken,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        taken.close()
        visitor.sendall(b"files")
        said, aside = served.communicate(timeout=20)
        visitor.close()
        self.assertEqual((served.returncode, said), (1, b""))
        self.assertIn(b"did not hand over", aside)

    def test_every_other_server_is_left_as_it_is(self):
        for name in SHIPPED.keys() - {"homelab"}:
            self.assertIs(tool_account.behind_key_proxy(name, SHIPPED[name]), SHIPPED[name])

    def test_half_a_setting_stops_the_hub_instead_of_running_as_root(self):
        for broken in ({}, {"account": ""}, {"account": "x"}, {"env": {}}, "x", []):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                tool_account.behind_key_proxy("homelab", {"command": "python", "key_proxy": broken})


if __name__ == "__main__":
    unittest.main()
