import http.client
import ipaddress
import re
import socket
import ssl
from urllib.parse import quote, urlsplit

MAX_URL_CHARS = 500
MAX_BODY_BYTES = 200_000
REQUEST_SECONDS = 10
WEB_SCHEMES = ("http", "https")
DEFAULT_PORTS = {"http": 80, "https": 443}
BLOCKED_NAMES = frozenset({"metadata.google.internal", "metadata", "instance-data"})
NUMERIC_HOST = re.compile(r"(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+))*", re.IGNORECASE)
DOTTED_QUAD = re.compile(r"\d{1,3}(\.\d{1,3}){3}")
HOST_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE)
THIS_NETWORK = ipaddress.ip_network("0.0.0.0/8")
NAT64_PREFIXES = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
SIX_TO_FOUR = ipaddress.ip_network("2002::/16")
IPV4_BITS = 32
PATH_SAFE = "/%:@!$&'()*+,;=-._~"
QUERY_SAFE = PATH_SAFE + "?"
NOT_ALLOWED = "that address isn't allowed"
NEEDS_HTTP = "a model server address must start with http:// or https://"
NO_CREDENTIALS = "leave the name and password out of the address"
ADDRESS_HELP = "give the address of the server (a web link starting with http:// or https://)"


class Refused(ValueError):
    pass


def embedded_ipv4(address):
    if address.version != 6:
        return None
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    value = int(address)
    if any(address in prefix for prefix in NAT64_PREFIXES) or 1 < value < 1 << IPV4_BITS:
        return ipaddress.IPv4Address(value & ((1 << IPV4_BITS) - 1))
    if address in SIX_TO_FOUR:
        return ipaddress.IPv4Address(address.packed[2:6])
    return None


def address_allowed(address) -> bool:
    embedded = embedded_ipv4(address)
    if embedded is not None and not address_allowed(embedded):
        return False
    if address.is_loopback:
        return True
    blocked = address.is_link_local or address.is_multicast or address.is_unspecified
    return not (blocked or (address.version == 4 and address in THIS_NETWORK))


def host_problem(host: str) -> str | None:
    if host.startswith("["):
        return None
    if host.endswith(".") or host.lower() in BLOCKED_NAMES:
        return NOT_ALLOWED
    if DOTTED_QUAD.fullmatch(host):
        try:
            return None if address_allowed(ipaddress.ip_address(host)) else NOT_ALLOWED
        except ValueError:
            return NOT_ALLOWED
    if NUMERIC_HOST.fullmatch(host):
        return NOT_ALLOWED
    if not all(HOST_LABEL.fullmatch(label) for label in host.split(".")):
        return NOT_ALLOWED
    return None


def url_problem(url) -> str | None:
    if not isinstance(url, str) or not url.strip() or len(url) > MAX_URL_CHARS:
        return ADDRESS_HELP
    if any(ord(character) <= ord(" ") or ord(character) == 0x7F for character in url.strip()):
        return NOT_ALLOWED
    try:
        parts = urlsplit(url.strip())
        host, _ = parts.hostname, parts.port
    except ValueError:
        return NOT_ALLOWED
    if parts.scheme not in WEB_SCHEMES or not host:
        return NEEDS_HTTP
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return NO_CREDENTIALS
    netloc_host = parts.netloc.rsplit(":", 1)[0] if not parts.netloc.endswith("]") else parts.netloc
    if netloc_host.startswith("["):
        try:
            return None if address_allowed(ipaddress.ip_address(host)) else NOT_ALLOWED
        except ValueError:
            return NOT_ALLOWED
    return host_problem(netloc_host)


def checked_addresses(host: str, port: int) -> list[str]:
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = [ipaddress.ip_address(item[4][0].split("%")[0]) for item in found]
    else:
        addresses = [literal]
    if not addresses or not all(address_allowed(address) for address in addresses):
        raise Refused(NOT_ALLOWED)
    return [str(address) for address in addresses]


class PinnedConnection(http.client.HTTPConnection):
    def __init__(self, host, port, pinned, **keywords):
        super().__init__(host, port, **keywords)
        self.pinned = pinned

    def connect(self):
        self.sock = socket.create_connection((self.pinned, self.port), self.timeout)


class PinnedSecureConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, pinned, **keywords):
        super().__init__(host, port, **keywords)
        self.pinned = pinned

    def connect(self):
        raw = socket.create_connection((self.pinned, self.port), self.timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)


def get(url: str, headers: dict | None = None) -> tuple[int, bytes]:
    if problem := url_problem(url):
        raise Refused(problem)
    parts = urlsplit(url.strip())
    port = parts.port or DEFAULT_PORTS[parts.scheme]
    pinned = checked_addresses(parts.hostname, port)[0]
    connect = PinnedSecureConnection if parts.scheme == "https" else PinnedConnection
    connection = connect(parts.hostname, port, pinned, timeout=REQUEST_SECONDS)
    try:
        target = quote(parts.path or "/", safe=PATH_SAFE) + (f"?{quote(parts.query, safe=QUERY_SAFE)}" if parts.query else "")
        connection.request("GET", target, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read(MAX_BODY_BYTES)
    finally:
        connection.close()
