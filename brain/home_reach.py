import contextlib
import ipaddress
import logging
import os
import re
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

SETTING = "ARTY_HOME_REACH"
ARP, IFCONFIG = "/usr/sbin/arp", "/sbin/ifconfig"
PLAIN = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"}
SECONDS_FOR_A_COMMAND = 5
SECONDS_BETWEEN_LOOKS, SECONDS_A_LOOK_COUNTS, SECONDS_FOR_AN_ANSWER = 5.0, 2.0, 0.5
WIDEST_PREFIX = 8
NOBODY_LISTENS_THERE, ONLY_ON_THIS_NETWORK = 9, 1
HARDWARE_PARTS, LARGEST_PART = 6, 0xFF
NEIGHBOUR = re.compile(r"\((?P<address>[0-9.]+)\) at (?P<hardware>[0-9a-fA-F:]+) on (?P<port>\w+)")
OWN_ADDRESS = re.compile(r"^\s+inet ([0-9.]+) netmask 0x([0-9a-fA-F]{8})\b", re.MULTILINE)

log = logging.getLogger("brain.home_reach")


@dataclass(frozen=True)
class Home:
    network: ipaddress.IPv4Network
    router: ipaddress.IPv4Address
    hardware: str

    def __str__(self) -> str:
        return f"{self.network} {self.router} {self.hardware}"


def plain_hardware(text: str) -> str:
    try:
        parts = [int(part, 16) for part in text.split(":")]
    except ValueError:
        return ""
    is_whole = len(parts) == HARDWARE_PARTS and any(parts) and all(part <= LARGEST_PART for part in parts)
    return ":".join(f"{part:02x}" for part in parts) if is_whole and set(parts) != {LARGEST_PART} else ""


def is_a_home_network(network: ipaddress.IPv4Network) -> bool:
    return network.prefixlen >= WIDEST_PREFIX and network.is_private and not (network.is_loopback or network.is_link_local or network.is_unspecified)


def agreed(text: str) -> Home | None:
    try:
        network, router, hardware = text.split()
        home = Home(ipaddress.IPv4Network(network), ipaddress.IPv4Address(router), plain_hardware(hardware))
    except ValueError:
        return None
    return home if home.hardware and home.router in home.network and is_a_home_network(home.network) else None


def said_by(*words: str) -> str:
    try:
        return subprocess.run(words, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, env=PLAIN, timeout=SECONDS_FOR_A_COMMAND).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def ask_the_router_who_it_is(router: ipaddress.IPv4Address) -> None:
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as asking:
        asking.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ONLY_ON_THIS_NETWORK)
        asking.sendto(b"", (str(router), NOBODY_LISTENS_THERE))


def neighbours_at(router: ipaddress.IPv4Address, ask: Callable = said_by) -> dict[str, str]:
    found = NEIGHBOUR.finditer(ask(ARP, "-n", str(router)))
    return {one["port"]: hardware for one in found if one["address"] == str(router) and (hardware := plain_hardware(one["hardware"]))}


def found_neighbours(router: ipaddress.IPv4Address, ask: Callable = said_by, sleep: Callable = time.sleep) -> dict[str, str]:
    if known := neighbours_at(router, ask):
        return known
    ask_the_router_who_it_is(router)
    sleep(SECONDS_FOR_AN_ANSWER)
    return neighbours_at(router, ask)


def addresses_of(port: str, ask: Callable = said_by) -> dict[str, ipaddress.IPv4Network]:
    found = {}
    for address, mask in OWN_ADDRESS.findall(ask(IFCONFIG, port)):
        with contextlib.suppress(ValueError):
            found[str(ipaddress.IPv4Address(address))] = ipaddress.IPv4Network((address, str(ipaddress.IPv4Address(int(mask, 16)))), strict=False)
    return found


def own_address(home: Home, ask: Callable = said_by, sleep: Callable = time.sleep) -> str:
    ports = [port for port, hardware in found_neighbours(home.router, ask, sleep).items() if hardware == home.hardware]
    return next((address for port in ports for address, network in addresses_of(port, ask).items() if network == home.network), "")


class Door:
    def __init__(self, home: Home, server_class: type, handler: type, port: int, look: Callable[[Home], str] = own_address, clock: Callable = time.monotonic):
        self.home, self.handler, self.port, self.look, self.clock = home, handler, port, look, clock
        self.server_class = self.guarded(server_class)
        self.server = None
        self.seen, self.seen_at = "", float("-inf")
        self.trouble = ""

    def guarded(self, server_class: type) -> type:
        door = self

        class GuardedServer(server_class):
            def __init__(self, *given, **more):
                self.visits = set()
                super().__init__(*given, **more)

            def process_request(self, request, client_address) -> None:
                self.visits.add(request)
                super().process_request(request, client_address)

            def shutdown_request(self, request) -> None:
                self.visits.discard(request)
                super().shutdown_request(request)

            def end_visits(self) -> None:
                for request in self.visits.copy():
                    with contextlib.suppress(OSError):
                        request.shutdown(socket.SHUT_RDWR)

            def verify_request(self, request, client_address) -> bool:
                return door.lets_in(client_address[0], self.server_address[0])
        return GuardedServer

    def address_now(self) -> str:
        self.seen = self.look(self.home)
        self.seen_at = self.clock()
        return self.seen

    def lets_in(self, visitor: str, own: str) -> bool:
        if ipaddress.IPv4Address(visitor) not in self.home.network:
            return False
        is_fresh = self.clock() - self.seen_at < SECONDS_A_LOOK_COUNTS
        return (self.seen if is_fresh else self.address_now()) == own

    def look_again(self) -> None:
        address = self.address_now()
        if self.server and self.server.server_address[0] != address:
            self.close()
        if address and not self.server:
            self.open(address)

    def open(self, address: str) -> None:
        try:
            self.server = self.server_class((address, self.port), self.handler)
        except OSError as error:
            if self.trouble != (trouble := f"{address}: {error}"):
                log.warning("the brain can't listen for the home network on %s", trouble)
            self.trouble = trouble
            return
        self.trouble = ""
        threading.Thread(target=self.server.serve_forever, name="home-reach", daemon=True).start()
        log.info("the brain also listens on %s:%d, for your home network", address, self.port)

    def close(self) -> None:
        closing, self.server = self.server, None
        closing.shutdown()
        closing.server_close()
        closing.end_visits()
        log.info("the brain no longer listens on %s: this isn't the home network you agreed to, or the address changed", closing.server_address[0])

    def keep(self, is_stopping: threading.Event) -> None:
        while not is_stopping.is_set():
            self.look_again()
            is_stopping.wait(SECONDS_BETWEEN_LOOKS)


def open_beside(server_class: type, handler: type, port: int, setting: str | None = None) -> Door | None:
    text = os.environ.get(SETTING, "") if setting is None else setting
    if not text:
        return None
    if (home := agreed(text)) is None:
        log.warning("%s can't be read, so the brain listens on this machine only", SETTING)
        return None
    door = Door(home, server_class, handler, port)
    threading.Thread(target=door.keep, args=(threading.Event(),), name="home-network", daemon=True).start()
    return door
