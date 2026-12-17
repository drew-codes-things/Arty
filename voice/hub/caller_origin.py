import ipaddress

PROXY_ADDRESS_HEADER = "Cf-Connecting-Ip"
FORWARDING_HEADERS = ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-Ip",
                      "Cf-Connecting-Ip", "Cf-Ray", "True-Client-Ip", "X-Client-Ip", "X-Original-Forwarded-For", "Via")
UNKNOWN_ORIGIN = "unknown, came through a proxy"


def plain_address(text) -> str | None:
    try:
        address = ipaddress.ip_address(str(text or "").strip().strip("[]").split("%")[0])
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(address)


def is_trusted_proxy(peer: str, trusted) -> bool:
    plain = plain_address(peer)
    return plain is not None and plain in {plain_address(address) for address in trusted}


def is_loopback(peer: str) -> bool:
    plain = plain_address(peer)
    return plain is not None and ipaddress.ip_address(plain).is_loopback


def carries_forwarding(headers) -> bool:
    return any(headers.get(name) is not None for name in FORWARDING_HEADERS)


def caller_address(peer: str, headers, trusted) -> str:
    if is_trusted_proxy(peer, trusted):
        given = headers.get(PROXY_ADDRESS_HEADER)
        if given is None:
            return peer
        return plain_address(given) or UNKNOWN_ORIGIN
    if is_loopback(peer) and carries_forwarding(headers):
        return UNKNOWN_ORIGIN
    return peer
