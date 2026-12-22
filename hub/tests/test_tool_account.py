import json
import sys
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

    def test_every_other_server_is_left_as_it_is(self):
        for name in SHIPPED.keys() - {"homelab"}:
            self.assertIs(tool_account.behind_key_proxy(name, SHIPPED[name]), SHIPPED[name])

    def test_half_a_setting_stops_the_hub_instead_of_running_as_root(self):
        for broken in ({}, {"account": ""}, {"account": "x"}, {"env": {}}, "x", []):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                tool_account.behind_key_proxy("homelab", {"command": "python", "key_proxy": broken})


if __name__ == "__main__":
    unittest.main()
