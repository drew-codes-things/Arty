import ipaddress
import re
import socket

import tryout_places

DEFAULT_PC_NAME = "your PC"
WOL_PORT = 9
DEFAULT_BROADCAST = "255.255.255.255"
MAC_BYTES = 6
MAGIC_REPEATS = 16
MAC_ADDRESS = re.compile(r"^[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}$", re.IGNORECASE)
NO_MAC = ("The MAC address of {name} isn't set, so nothing was sent. It goes in brain.json as wake_pc.mac "
          "(Windows: ipconfig /all, Physical Address of the wired adapter).")
WOKEN = ("Sent the wake-up signal to {name}. It takes a minute or so to start. This only works if wake-on-LAN is switched "
         "on in its BIOS and Windows network adapter; if it doesn't come on, say so and that is the place to look.")
APPROVAL_CARD = ("turning on {name} with wake-on-LAN: a wake-up signal is sent to it from the server, "
                 "and it only works if wake-on-LAN is on in its BIOS")
ABILITY = "turn on {name} with wake-on-LAN, only after you say yes"
DEFINITION = {"type": "function", "function": {
    "name": "wake_pc",
    "description": "Turn on the user's PC by sending it a wake-on-LAN signal from the server. Only when the user asks to "
                   "turn on or wake their PC. The user is always asked first; it only runs once they say yes.",
    "parameters": {"type": "object", "properties": {}, "required": []}}}


def _settings(config) -> dict:
    settings = (config or {}).get("wake_pc")
    return settings if isinstance(settings, dict) else {}


def pc_name(config) -> str:
    return str(_settings(config).get("name") or "").strip() or DEFAULT_PC_NAME


def is_set_up(config) -> bool:
    return bool(str(_settings(config).get("mac") or "").strip())


def ability(config) -> str:
    return ABILITY.format(name=pc_name(config))


def magic_packet(mac) -> bytes:
    text = str(mac or "").strip()
    if not MAC_ADDRESS.match(text):
        raise ValueError(f"{text or 'nothing'} isn't a MAC address (six pairs of hex digits, like aa:bb:cc:dd:ee:01)")
    address = bytes.fromhex(re.sub(r"[:-]", "", text))
    return b"\xff" * MAC_BYTES + address * MAGIC_REPEATS


def send_magic_packet(mac, address, port=WOL_PORT):
    tryout_places.stay_inside("waking a computer")
    packet = magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sender.sendto(packet, (address, port))


def approval_reason(arguments: dict, config: dict) -> str:
    return APPROVAL_CARD.format(name=pc_name(config))


def broadcast_address(settings: dict) -> str:
    address = str(settings.get("broadcast") or DEFAULT_BROADCAST).strip()
    try:
        ipaddress.IPv4Address(address)
    except ValueError as error:
        raise ValueError(f"wake_pc.broadcast in brain.json is {address!r}, which isn't an IPv4 address") from error
    return address


def wake_pc(arguments: dict, config: dict) -> str:
    settings, name = _settings(config), pc_name(config)
    mac = str(settings.get("mac") or "").strip()
    if not mac:
        return NO_MAC.format(name=name)
    try:
        magic_packet(mac)
    except ValueError as error:
        return f"Nothing was sent: wake_pc.mac in brain.json is wrong, {error}."
    try:
        address = broadcast_address(settings)
    except ValueError as error:
        return f"Nothing was sent: {error}."
    try:
        send_magic_packet(mac, address)
    except OSError as error:
        return f"Nothing was sent: the wake-up signal to {name} couldn't go out ({type(error).__name__}: {error})."
    return WOKEN.format(name=name)


TOOLS = {"wake_pc": (wake_pc, DEFINITION)}
