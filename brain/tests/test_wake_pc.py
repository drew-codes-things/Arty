import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("BRAIN_DB", os.path.join(tempfile.mkdtemp(prefix="arty-wake-"), "arty.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import abilities  # noqa: E402
import native_calls  # noqa: E402
import policy  # noqa: E402
import room  # noqa: E402
import steering  # noqa: E402
import wake_pc  # noqa: E402
from native_tools import API_CALLABLE_NATIVE, BACKGROUND_ONLY_EXCLUDED, NATIVE_TOOLS  # noqa: E402

BRAIN_DIR = Path(__file__).resolve().parents[1]
MAC = "aa:bb:cc:dd:ee:01"
MAC_BYTES = bytes.fromhex("aabbccddee01")


def listener():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    return receiver


class MagicPacketTests(unittest.TestCase):
    def test_six_ff_bytes_then_the_mac_sixteen_times(self):
        self.assertEqual(wake_pc.magic_packet(MAC), b"\xff" * 6 + MAC_BYTES * 16)

    def test_dashes_and_capitals_are_the_same_mac(self):
        self.assertEqual(wake_pc.magic_packet("AA-BB-CC-DD-EE-01"), wake_pc.magic_packet(MAC))

    def test_a_bad_mac_is_refused(self):
        for bad in ("", "aa:bb:cc", "aa:bb:cc:dd:ee:gg", "aabbccddee01", "aa:bb:cc:dd:ee:01:02", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                wake_pc.magic_packet(bad)

    def test_the_packet_really_goes_out_over_udp(self):
        receiver = listener()
        self.addCleanup(receiver.close)
        wake_pc.send_magic_packet(MAC, "127.0.0.1", receiver.getsockname()[1])
        packet, _ = receiver.recvfrom(1024)
        self.assertEqual(packet, wake_pc.magic_packet(MAC))


class WakeToolTests(unittest.TestCase):
    def test_without_a_mac_it_says_where_to_set_one_and_sends_nothing(self):
        sent = []
        original = wake_pc.send_magic_packet
        wake_pc.send_magic_packet = lambda *args: sent.append(args)
        self.addCleanup(setattr, wake_pc, "send_magic_packet", original)
        for config in ({}, {"wake_pc": {}}, {"wake_pc": {"mac": "  "}}):
            answer = wake_pc.wake_pc({}, config)
            self.assertIn("wake_pc", answer)
            self.assertIn("mac", answer)
        self.assertEqual(sent, [])

    def test_a_bad_mac_in_the_settings_is_named_not_swallowed(self):
        answer = wake_pc.wake_pc({}, {"wake_pc": {"mac": "nonsense"}})
        self.assertIn("nonsense", answer)
        self.assertIn("isn't a MAC address", answer)

    def test_it_sends_to_the_configured_broadcast_and_says_the_bios_matters(self):
        seen = []
        original = wake_pc.send_magic_packet
        wake_pc.send_magic_packet = lambda mac, address, port=wake_pc.WOL_PORT: seen.append((mac, address, port))
        self.addCleanup(setattr, wake_pc, "send_magic_packet", original)
        answer = wake_pc.wake_pc({}, {"wake_pc": {"mac": MAC, "broadcast": "192.168.7.255"}})
        self.assertEqual(seen, [(MAC, "192.168.7.255", wake_pc.WOL_PORT)])
        self.assertIn("your PC", answer)
        self.assertIn("BIOS", answer)

    def test_the_default_broadcast_is_used_when_none_is_set(self):
        seen = []
        original = wake_pc.send_magic_packet
        wake_pc.send_magic_packet = lambda mac, address, port=wake_pc.WOL_PORT: seen.append(address)
        self.addCleanup(setattr, wake_pc, "send_magic_packet", original)
        wake_pc.wake_pc({}, {"wake_pc": {"mac": MAC}})
        self.assertEqual(seen, [wake_pc.DEFAULT_BROADCAST])

    def test_a_network_failure_comes_back_with_context(self):
        original = wake_pc.send_magic_packet

        def fail(*args):
            raise OSError("Network is unreachable")

        wake_pc.send_magic_packet = fail
        self.addCleanup(setattr, wake_pc, "send_magic_packet", original)
        answer = wake_pc.wake_pc({}, {"wake_pc": {"mac": MAC}})
        self.assertIn("Network is unreachable", answer)
        self.assertIn("nothing was sent", answer.lower())


class RegistrationTests(unittest.TestCase):
    def test_the_tool_is_offered_and_dispatched(self):
        self.assertIn("wake_pc", NATIVE_TOOLS)
        result, waiting = native_calls.run_native("wake_pc", {}, {}, False, None)
        self.assertIn("mac", result)
        self.assertIsNone(waiting)

    def test_it_always_asks_first_with_a_card_that_says_what_happens(self):
        reason = policy.native_reason("wake_pc", {}, {}, {})
        self.assertIn("wake-on-LAN", reason)
        self.assertIn("your PC", reason)

    def test_the_card_names_the_pc_from_the_settings(self):
        reason = policy.native_reason("wake_pc", {}, {}, {}, {"wake_pc": {"name": "the study PC"}})
        self.assertIn("the study PC", reason)

    def test_it_is_not_callable_over_the_api_or_in_rooms(self):
        self.assertNotIn("wake_pc", API_CALLABLE_NATIVE)
        self.assertNotIn("wake_pc", room.ROOM_TOOLS)

    def test_it_never_runs_in_a_background_job(self):
        self.assertIn("wake_pc", BACKGROUND_ONLY_EXCLUDED)

    def test_the_shipped_config_puts_it_in_a_group_and_leaves_the_mac_empty(self):
        config = json.loads((BRAIN_DIR / "brain.json").read_text())
        self.assertIn("wake_pc", config["tool_groups"]["wake_pc"]["tools"])
        self.assertEqual(config["wake_pc"]["mac"], "")


class NameAndWordingTests(unittest.TestCase):
    def test_the_group_keywords_name_no_particular_machine(self):
        config = json.loads((BRAIN_DIR / "brain.json").read_text())
        for keyword in config["tool_groups"]["wake_pc"]["keywords"]:
            self.assertRegex(keyword, r"\bmy pc\b|wake on lan", keyword)

    def test_the_abilities_line_is_not_hard_coded(self):
        self.assertNotIn("wake_pc", abilities.FOR_THE_USER)

    def test_the_definition_uses_neutral_wording(self):
        description = wake_pc.DEFINITION["function"]["description"]
        self.assertNotRegex(description, r"\b(he|she|him|her|his)\b")

    def test_the_results_use_the_name_from_the_settings(self):
        original = wake_pc.send_magic_packet
        wake_pc.send_magic_packet = lambda *args: None
        self.addCleanup(setattr, wake_pc, "send_magic_packet", original)
        named = {"wake_pc": {"mac": MAC, "name": "the study PC"}}
        self.assertIn("the study PC", wake_pc.wake_pc({}, named))
        self.assertIn("the study PC", wake_pc.wake_pc({}, {"wake_pc": {"name": "the study PC"}}))
        self.assertIn("your PC", wake_pc.wake_pc({}, {"wake_pc": {"mac": MAC}}))

    def test_the_shipped_config_has_a_neutral_name(self):
        config = json.loads((BRAIN_DIR / "brain.json").read_text())
        self.assertEqual(config["wake_pc"]["name"], "your PC")


class BroadcastAddressTests(unittest.TestCase):
    def test_a_broadcast_that_is_not_an_ipv4_address_is_refused_before_sending(self):
        sent = []
        original = wake_pc.send_magic_packet
        wake_pc.send_magic_packet = lambda *args: sent.append(args)
        self.addCleanup(setattr, wake_pc, "send_magic_packet", original)
        for address in ("my-router.lan", "192.168.1", "300.1.1.1", "fe80::1"):
            answer = wake_pc.wake_pc({}, {"wake_pc": {"mac": MAC, "broadcast": address}})
            self.assertIn("Nothing was sent", answer, address)
            self.assertIn("IPv4", answer, address)
        self.assertEqual(sent, [])


class AbilitiesTests(unittest.TestCase):
    GROUPS = {"wake_pc": {"description": "turn on the user's PC", "tools": ["wake_pc"]}}

    def test_waking_the_pc_is_not_advertised_without_a_mac(self):
        for config in (None, {}, {"wake_pc": {"mac": ""}}):
            self.assertNotIn("wake-on-LAN", abilities.describe(self.GROUPS, {"wake_pc"}, config))

    def test_it_is_advertised_with_the_configured_name_once_a_mac_is_set(self):
        text = abilities.describe(self.GROUPS, {"wake_pc"}, {"wake_pc": {"mac": MAC, "name": "the study PC"}})
        self.assertIn("turn on the study PC with wake-on-LAN", text)


class DesktopUndoTests(unittest.TestCase):
    def test_the_desktop_undo_is_withheld_with_the_other_file_changing_tools(self):
        self.assertIn("computer_undo_last_change", steering.DESKTOP_RUN_TOOLS)

    def test_the_task_undo_and_retry_are_withheld_with_the_other_file_changing_tools(self):
        self.assertLessEqual({"computer_undo_task", "computer_retry_failed_step"}, steering.DESKTOP_RUN_TOOLS)


if __name__ == "__main__":
    unittest.main()
