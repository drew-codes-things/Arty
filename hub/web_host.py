import ipaddress
import re
import socket
import unicodedata
import urllib.parse
from typing import NamedTuple

UNCLEAR_CHARACTERS = re.compile(r"[\\\x00-\x1f\x7f]")
PLAIN_HOST_CHARACTERS = re.compile(r"[a-z0-9._:-]+")
DOT_LOOKALIKES = str.maketrans({"。": ".", "．": ".", "｡": "."})
NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")
LAST_32_BITS = 0xFFFFFFFF


WEB_SCHEME = re.compile(r"https?:", re.I)
PLAIN_WEB_START = re.compile(r"https?://[^/]", re.I)
WEB_PORTS = {"http": 80, "https": 443}
WHITE_SPACE = re.compile(r"\s")
PRINTED = "".join(map(chr, range(0x21, 0x7F)))
SMALL_ASCII = {capital: capital + 32 for capital in range(ord("A"), ord("Z") + 1)}


class UnclearAddress(ValueError):
    pass


class PageAddress(NamedTuple):
    url: str
    scheme: str
    host: str
    port: int


def older_ipv4_form(host: str) -> str:
    try:
        return socket.inet_ntoa(socket.inet_aton(host))
    except OSError:
        return host


def plain_ip_form(host: str) -> str:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return older_ipv4_form(host)
    if address.version == 6 and address.ipv4_mapped:
        return str(address.ipv4_mapped)
    if address.version == 6 and address in NAT64_PREFIX:
        return str(ipaddress.IPv4Address(int(address) & LAST_32_BITS))
    return str(address)


def written_host(host) -> str:
    text = unicodedata.normalize("NFKC", urllib.parse.unquote(str(host or "")))
    return text.translate(DOT_LOOKALIKES).strip().rstrip(".").translate(SMALL_ASCII)


def is_read_one_way(written: str) -> bool:
    if written.isascii():
        return True
    try:
        return written.lower().encode("idna").decode("idna") == written.lower()
    except UnicodeError:
        return False


def canonical_host(host) -> str:
    text = written_host(host).lower()
    if not text:
        return ""
    try:
        plain = text.encode("idna").decode("ascii")
    except UnicodeError:
        raise UnclearAddress(f"the address host {host!r} can't be read plainly, so it isn't used") from None
    if not PLAIN_HOST_CHARACTERS.fullmatch(plain):
        raise UnclearAddress(f"the address host {host!r} can't be read plainly, so it isn't used")
    return plain_ip_form(plain)


def host_in(url) -> str:
    text = str(url or "").strip()
    if UNCLEAR_CHARACTERS.search(text):
        raise UnclearAddress("the address holds a backslash or a control character, so it isn't used")
    if WEB_SCHEME.match(text) and not PLAIN_WEB_START.match(text):
        raise UnclearAddress("the address doesn't start with http:// or https:// and a host, so it isn't used")
    try:
        parts = urllib.parse.urlsplit(text)
        host = parts.hostname or ""
        host = host if ":" in host else parts.netloc.partition(":")[0]
    except ValueError:
        raise UnclearAddress("the address can't be read plainly, so it isn't used") from None
    if "@" in unicodedata.normalize("NFKC", parts.netloc):
        raise UnclearAddress("the address has a sign-in part before its host, so it isn't used")
    return host


def host_of(url) -> str:
    return canonical_host(host_in(url))


def host_to_compare(url) -> str:
    host, written = host_of(url), written_host(host_in(url))
    return host if is_read_one_way(written) else urllib.parse.quote(written)


def page_address(url) -> PageAddress:
    text = str(url or "").strip()
    whole = text if "://" in text else f"https://{text}"
    host = host_of(whole)
    try:
        parts = urllib.parse.urlsplit(whole)
        written_port = parts.port
    except ValueError:
        raise UnclearAddress("the address can't be read plainly, so it isn't used") from None
    if parts.scheme not in WEB_PORTS or not host or written_port == 0 or WHITE_SPACE.search(whole):
        raise UnclearAddress("the address isn't a plain http or https address, so it isn't used")
    port = written_port or WEB_PORTS[parts.scheme]
    compared = host_to_compare(whole)
    place = (f"[{compared}]" if ":" in compared else compared) + ("" if port == WEB_PORTS[parts.scheme] else f":{port}")
    rest = [urllib.parse.quote(part, safe=PRINTED) for part in (parts.path or "/", parts.query, parts.fragment)]
    return PageAddress(urllib.parse.urlunsplit((parts.scheme, place, *rest)), parts.scheme, host, port)


def is_this_machine(url) -> bool:
    host = host_of(url)
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_at_or_under(host: str, hosts) -> bool:
    return bool(host) and any(host == own or host.endswith("." + own) for own in hosts)


def is_own_app_address(url, hosts) -> bool:
    return is_at_or_under(host_of(url), {canonical_host(own) for own in hosts})
