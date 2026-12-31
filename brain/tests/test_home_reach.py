import contextlib
import http.client
import ipaddress
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import home_reach  # noqa: E402

ROUTER, OWN = "192.0.2.1", "192.0.2.20"
AGREED = f"192.0.2.0/24 {ROUTER} 0a:00:5e:00:53:01"
ARP_OF_THE_ROUTER = f"? ({ROUTER}) at a:0:5e:0:53:1 on en0 ifscope [ethernet]\n"
NOT_ANSWERED = f"? ({ROUTER}) at (incomplete) on en0 ifscope [ethernet]\n"
PORT_WITH_AN_ADDRESS = (f"en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n\tether 0a:00:5e:00:53:99\n\tinet6 fe80::1%en0 prefixlen 64 secured scopeid 0x4\n"
                        f"\tinet {OWN} netmask 0xffffff00 broadcast 192.0.2.255\n\tstatus: active\n")
PORT_OF_A_TUNNEL = f"utun3: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380\n\tinet {OWN} --> 192.0.2.2 netmask 0xffffff00\n"


class PretendNetwork:
    def __init__(self, **said):
        self.said = {"arp": ARP_OF_THE_ROUTER, "ifconfig": PORT_WITH_AN_ADDRESS, **said}
        self.asked = []

    def __call__(self, *words: str) -> str:
        self.asked.append(words)
        said = self.said[words[0].rpartition("/")[2]]
        return said.pop(0) if isinstance(said, list) else said


class WhatWasAgreed(unittest.TestCase):
    def test_a_whole_answer_is_read_and_written_the_same(self):
        home = home_reach.agreed(f"192.0.2.0/24 {ROUTER} A:0:5E:0:53:1")
        self.assertEqual(str(home), AGREED)
        self.assertEqual(home_reach.agreed(str(home)), home)

    def test_anything_else_is_nothing_agreed(self):
        for text in ("", "yes", "0.0.0.0/0 192.0.2.1 a:0:5e:0:53:1", f"192.0.2.0/24 {ROUTER}", f"192.0.2.0/24 {ROUTER} (incomplete)", f"192.0.2.0/24 {ROUTER} 0:0:0:0:0:0",
                     f"192.0.2.0/24 {ROUTER} ff:ff:ff:ff:ff:ff", f"192.0.2.0/24 {ROUTER} a:0:5e:0:53:100", f"192.0.2.0/24 {ROUTER} a:0:5e:0:53", "192.0.2.0/24 198.51.100.1 a:0:5e:0:53:1",
                     "8.8.8.0/24 8.8.8.1 a:0:5e:0:53:1", "127.0.0.0/8 127.0.0.1 a:0:5e:0:53:1", "169.254.0.0/16 169.254.0.1 a:0:5e:0:53:1", "192.0.2.5/24 192.0.2.1 a:0:5e:0:53:1", f"{AGREED} more"):
            with self.subTest(text):
                self.assertIsNone(home_reach.agreed(text))


class WhereThisMacIs(unittest.TestCase):
    def setUp(self):
        self.poked = []
        patched = mock.patch.object(home_reach, "ask_the_router_who_it_is", self.poked.append)
        patched.start()
        self.addCleanup(patched.stop)
        self.home = home_reach.agreed(AGREED)

    def address(self, **said) -> str:
        return home_reach.own_address(self.home, PretendNetwork(**said), sleep=lambda _: None)

    def test_at_home_it_is_the_address_of_the_port_the_router_is_on(self):
        network = PretendNetwork()
        self.assertEqual(home_reach.own_address(self.home, network), OWN)
        self.assertEqual(network.asked, [("/usr/sbin/arp", "-n", ROUTER), ("/sbin/ifconfig", "en0")])
        self.assertEqual(self.poked, [])

    def test_anywhere_else_there_is_none(self):
        for name, said in (("another router with the same address", {"arp": ARP_OF_THE_ROUTER.replace("53:1 ", "53:2 ")}), ("no router", {"arp": f"{ROUTER} ({ROUTER}) -- no entry\n"}),
                           ("a router that does not answer", {"arp": NOT_ANSWERED}), ("nothing said", {"arp": ""}), ("another neighbour", {"arp": ARP_OF_THE_ROUTER.replace(ROUTER, "192.0.2.7")}),
                           ("another range", {"ifconfig": PORT_WITH_AN_ADDRESS.replace("ffffff00", "ffff0000")}), ("a tunnel", {"ifconfig": PORT_OF_A_TUNNEL}),
                           ("no address yet", {"ifconfig": "en0: flags=8863<UP>\n"}), ("a mask that is none", {"ifconfig": PORT_WITH_AN_ADDRESS.replace("ffffff00", "ff00ff00")})):
            with self.subTest(name):
                self.assertEqual(self.address(**said), "")

    def test_a_router_that_was_not_heard_yet_is_asked_once(self):
        self.assertEqual(self.address(arp=[NOT_ANSWERED, ARP_OF_THE_ROUTER]), OWN)
        self.assertEqual(self.poked, [ipaddress.IPv4Address(ROUTER)])

    def test_two_ports_on_the_same_network_are_both_looked_at(self):
        both = ARP_OF_THE_ROUTER.replace("en0", "en5") + ARP_OF_THE_ROUTER
        self.assertEqual(self.address(arp=both, ifconfig=["en5: flags=8863<UP>\n", PORT_WITH_AN_ADDRESS]), OWN)

    def test_a_program_that_is_missing_says_nothing(self):
        self.assertEqual(home_reach.said_by("/nowhere/arp", "-n", ROUTER), "")


class Says(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_):
        return


@unittest.skipUnless(sys.platform == "linux", "only Linux has all of 127.0.0.0/8 without setting it up")
class TheDoor(unittest.TestCase):
    AT_HOME, MOVED, VISITOR, STRANGER = "127.0.0.2", "127.0.0.4", "127.0.0.3", "127.0.1.9"

    def setUp(self):
        self.address, self.now, self.looks = self.AT_HOME, 0.0, 0
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        home = home_reach.Home(ipaddress.IPv4Network("127.0.0.0/24"), ipaddress.IPv4Address("127.0.0.1"), "0a:00:5e:00:53:01")
        self.door = home_reach.Door(home, ThreadingHTTPServer, Says, self.port, self.look, lambda: self.now)
        self.addCleanup(lambda: self.door.server and self.door.close())

    def look(self, _) -> str:
        self.looks += 1
        return self.address

    def answers(self, address: str, visitor: str = VISITOR) -> bool:
        asking = http.client.HTTPConnection(address, self.port, timeout=5, source_address=(visitor, 0))
        with contextlib.closing(asking):
            try:
                asking.request("GET", "/")
                return asking.getresponse().status == 200
            except (OSError, http.client.HTTPException):
                return False

    def test_it_answers_only_at_the_home_address_and_only_the_home_network(self):
        self.door.look_again()
        self.assertTrue(self.answers(self.AT_HOME))
        self.assertFalse(self.answers(self.AT_HOME, self.STRANGER))
        for other in ("127.0.0.1", self.MOVED, self.STRANGER):
            with self.subTest(other):
                self.assertFalse(self.answers(other))

    def test_away_from_home_nothing_listens_and_back_home_it_opens_again(self):
        self.address = ""
        self.door.look_again()
        self.assertFalse(self.answers(self.AT_HOME))
        self.address = self.AT_HOME
        self.door.look_again()
        self.assertTrue(self.answers(self.AT_HOME))
        self.address = ""
        self.door.look_again()
        self.assertFalse(self.answers(self.AT_HOME))
        with socket.create_server((self.AT_HOME, self.port)):
            pass

    def test_a_new_address_at_home_moves_the_door(self):
        self.door.look_again()
        self.address = self.MOVED
        self.door.look_again()
        self.assertEqual((self.answers(self.AT_HOME), self.answers(self.MOVED)), (False, True))

    def test_a_changed_network_is_noticed_before_the_next_look(self):
        self.door.look_again()
        self.address = ""
        self.now += home_reach.SECONDS_A_LOOK_COUNTS
        self.assertFalse(self.answers(self.AT_HOME))

    def test_a_new_address_is_noticed_before_the_next_look(self):
        self.door.look_again()
        self.address = self.MOVED
        self.now += home_reach.SECONDS_A_LOOK_COUNTS
        self.assertFalse(self.answers(self.AT_HOME))

    def opened(self, first_words: bytes) -> socket.socket:
        visiting = socket.create_connection((self.AT_HOME, self.port), timeout=5, source_address=(self.VISITOR, 0))
        self.addCleanup(visiting.close)
        visiting.sendall(first_words)
        return visiting

    def test_connections_that_are_open_already_end_with_the_door(self):
        self.door.look_again()
        between, halfway = self.opened(b"GET / HTTP/1.1\r\n\r\n"), self.opened(b"GET / HTTP/1.1\r\n")
        self.assertIn(b" 200 ", between.recv(4096))
        self.assertTrue(self.answers(self.AT_HOME))
        self.address = ""
        self.door.look_again()
        for visiting, more in ((between, b"GET / HTTP/1.1\r\n\r\n"), (halfway, b"\r\n")):
            with self.subTest(more), contextlib.suppress(ConnectionError):
                visiting.sendall(more)
                self.assertEqual(visiting.recv(4096), b"")

    def test_a_connection_that_ended_by_itself_is_not_kept(self):
        self.door.look_again()
        self.assertTrue(self.answers(self.AT_HOME))
        for _ in range(100):
            if not self.door.server.visits:
                break
            time.sleep(0.05)
        self.assertEqual(self.door.server.visits, set())

    def test_many_visitors_do_not_mean_many_looks(self):
        self.door.look_again()
        self.assertTrue(all(self.answers(self.AT_HOME) for _ in range(5)))
        self.assertEqual(self.looks, 1)

    def test_a_taken_port_is_told_once_and_tried_again(self):
        with socket.create_server((self.AT_HOME, self.port)), self.assertLogs(home_reach.log, "WARNING") as told:
            self.door.look_again()
            self.door.look_again()
        self.assertEqual(len(told.records), 1)
        self.door.look_again()
        self.assertTrue(self.answers(self.AT_HOME))


class OnlyWhenAgreed(unittest.TestCase):
    def test_without_an_agreement_or_with_a_broken_one_no_door_is_made(self):
        with mock.patch.object(home_reach.threading, "Thread", side_effect=AssertionError("a door was made")):
            self.assertIsNone(home_reach.open_beside(ThreadingHTTPServer, Says, 0, ""))
            with self.assertLogs(home_reach.log, "WARNING"):
                self.assertIsNone(home_reach.open_beside(ThreadingHTTPServer, Says, 0, "0.0.0.0"))

    def test_with_one_it_looks_again_and_again(self):
        looked = threading.Semaphore(0)
        with mock.patch.object(home_reach.Door, "look_again", lambda _: looked.release()), mock.patch.object(home_reach, "SECONDS_BETWEEN_LOOKS", 0.01):
            self.assertIsNotNone(home_reach.open_beside(ThreadingHTTPServer, Says, 0, AGREED))
            for _ in range(2):
                self.assertTrue(looked.acquire(timeout=10))


if __name__ == "__main__":
    unittest.main()
