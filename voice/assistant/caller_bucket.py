import ipaddress
import logging
import os

import caller_origin

IPV6_NETWORK_BITS = 64

log = logging.getLogger("caller-bucket")


def trusted_proxies(variable: str) -> frozenset[str]:
    entries = [entry.strip() for entry in os.environ.get(variable, "").split(",") if entry.strip()]
    trusted = frozenset(entry for entry in entries if caller_origin.plain_address(entry) is not None)
    for ignored in sorted(set(entries) - trusted):
        log.warning("%s lists %r, which is not a single address, so it is ignored: list each proxy address on its own",
                    variable, ignored)
    return trusted


def address_bucket(address: str) -> str:
    plain = caller_origin.plain_address(address)
    if plain is None:
        return address
    if ipaddress.ip_address(plain).version == 6:
        return str(ipaddress.ip_network(f"{plain}/{IPV6_NETWORK_BITS}", strict=False))
    return plain
