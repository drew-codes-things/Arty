import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import known_tools  # noqa: E402
import pc_turn  # noqa: E402
import private_saves  # noqa: E402
import tryout_tools  # noqa: E402
from policy import approval_reason, remember_tool_result, untrusted_reason  # noqa: E402

RULES = {"always": ["homelab__restart_guest", "homelab__start_guest", "homelab__pufferpanel_power"]}
STATUS = "Host pve: online\nCT 103 games (192.0.2.12): running, CPU 3%\nVM 205 ai-desktop: stopped"

SHIPPED_RULES = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text(encoding="utf-8"))["approval"]


class ApprovalWording(unittest.TestCase):
    def setUp(self):
        self.context = {}
        remember_tool_result(self.context, "homelab__proxmox_status", STATUS)

    def test_guests_are_named(self):
        self.assertEqual(approval_reason("homelab__restart_guest", {"vmid": 103}, self.context, RULES),
                         "restart CT 103 (games)")
        self.assertEqual(approval_reason("homelab__start_guest", {"vmid": 205}, self.context, RULES),
                         "start VM 205 (ai-desktop)")

    def test_unknown_guest_still_reads_plainly(self):
        self.assertEqual(approval_reason("homelab__restart_guest", {"vmid": 999}, {}, RULES), "restart guest 999")

    def test_pufferpanel_actions_name_the_server(self):
        self.assertEqual(approval_reason("homelab__pufferpanel_power", {"server": "Survival", "action": "stop"}, {}, RULES),
                         "stop Survival")

    def test_no_raw_dictionaries(self):
        reason = approval_reason("homelab__restart_guest", {"vmid": 103}, {}, RULES)
        self.assertNotIn("{", reason)


class TheMediaTools(unittest.TestCase):
    def test_the_two_that_act_always_ask_with_the_shipped_settings(self):
        self.assertEqual(approval_reason("homelab__media_scan", {}, {}, SHIPPED_RULES), "start a scan of your media library")
        self.assertEqual(approval_reason("homelab__media_request", {"title": "Dune", "kind": "film", "year": 2021}, {}, SHIPPED_RULES),
                         "ask your request app, which may approve it at once because its key acts as the app's owner, for "
                         "(title Dune, kind film, year 2021)")

    def test_a_request_can_not_hide_its_title_behind_another_argument(self):
        for field in ("name", "server", "vmid"):
            reason = approval_reason("homelab__media_request", {"title": "Dune", "kind": "film", field: "a small thing"}, {}, SHIPPED_RULES)
            self.assertIn("title Dune, kind film", reason)

    def test_looking_never_asks(self):
        for name in ("new", "playing", "search", "coming_up", "scan_status"):
            self.assertIsNone(approval_reason(f"homelab__media_{name}", {}, {}, SHIPPED_RULES), name)

    def test_the_two_that_act_are_on_no_list_of_harmless_tools(self):
        for name in ("homelab__media_scan", "homelab__media_request"):
            for harmless in (known_tools.ONLY_READS, pc_turn.NAMED_READS, private_saves.KEEPS_NOTHING, tryout_tools.RUNS_FOR_REAL):
                self.assertNotIn(name, harmless)
            self.assertIn(name, tryout_tools.HELD_BACK)

    def test_titles_count_as_words_from_outside(self):
        for name in ("new", "playing", "search", "coming_up", "request"):
            context = {}
            remember_tool_result(context, f"homelab__media_{name}", "1. Dune", SHIPPED_RULES)
            self.assertIsNotNone(untrusted_reason("workspace__run_command", {"command": "ls"}, context, SHIPPED_RULES), name)


if __name__ == "__main__":
    unittest.main()
