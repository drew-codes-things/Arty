import ipaddress
import re
import time
from collections.abc import Callable

import home_reach

ROUTE, FIREWALL = "/sbin/route", "/usr/libexec/ApplicationFirewall/socketfilterfw"
WAY_OUT = re.compile(r"^\s*(gateway|interface): (\S+)$", re.MULTILINE)
FIREWALL_STATE = re.compile(r"State = (\d)")
FIREWALL_WORDS = {"0": "off", "1": "on", "2": "on, and it blocks all incoming connections"}
BLOCKS_ALL = FIREWALL_WORDS["2"]
NOT_KNOWN = "not known, because it could not be asked"


class NoHome(Exception):
    pass


def home_here(ask: Callable, sleep: Callable = time.sleep) -> tuple[home_reach.Home, str]:
    out = dict(WAY_OUT.findall(ask(ROUTE, "-n", "get", "default")))
    try:
        router = ipaddress.IPv4Address(out.get("gateway", ""))
    except ValueError:
        raise NoHome("this Mac has no router now: connect it to your home network, and switch a VPN off for this") from None
    port = out.get("interface", "")
    hardware = home_reach.found_neighbours(router, ask, sleep).get(port)
    if not hardware:
        raise NoHome(f"the router at {router} did not tell which one it is, so Arty could not know your home network again: switch a VPN off, then try again")
    for address, network in home_reach.addresses_of(port, ask).items():
        if router in network and (home := home_reach.agreed(f"{network} {router} {hardware}")):
            return home, address
    raise NoHome("this Mac has no address of a home network now (a private one, in the same range as its router)")


def firewall(ask: Callable) -> str:
    found = FIREWALL_STATE.search(ask(FIREWALL, "--getglobalstate"))
    return FIREWALL_WORDS.get(found[1], NOT_KNOWN) if found else NOT_KNOWN
