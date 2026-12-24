import ipaddress
import socket
import unicodedata
from urllib.parse import urlsplit

import web_host

WEB_SCHEMES = ("http", "https")
HOME_NAME_ENDINGS = (".local", ".lan", ".home.arpa", ".home", ".internal", ".localdomain", ".localhost", ".ts.net")
HOME_ROUTER_NAMES = frozenset({
    "arcor.easybox", "asusrouter.com", "congstar.box", "dlinkrouter.com", "easy.box", "fritz.box", "fritz.nas", "fritz.repeater", "hi.link",
    "homerouter.cpe", "linksyssmartwifi.com", "mafreebox.freebox.fr", "mobile.hotspot", "my.router", "mywifiext.net", "o2.box", "orbilogin.com",
    "orbilogin.net", "pi.hole", "repeater.asus.com", "router.asus.com", "routerlogin.com", "routerlogin.net", "speedport.ip",
    "tplinkap.net", "tplinkextender.net", "tplinklogin.net", "tplinkmodem.net", "tplinkrepeater.net", "tplinkwifi.net"})
SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")
TRANSLATED_IPV4 = ipaddress.ip_network("64:ff9b::/96")


def _literal_address(host: str):
    try:
        return ipaddress.ip_address(host.strip("[]").split("%")[0])
    except ValueError:
        pass
    try:
        return ipaddress.ip_address(socket.inet_ntoa(socket.inet_aton(host)))
    except (OSError, UnicodeError, ValueError):
        return None


def _embedded_ipv4(address):
    if address.version == 6 and address in TRANSLATED_IPV4:
        return ipaddress.ip_address(int(address) & 0xFFFFFFFF)
    return getattr(address, "ipv4_mapped", None) or getattr(address, "sixtofour", None) or address


def is_home_address(url: str) -> bool:
    try:
        parts = urlsplit(str(url or "").strip())
        host = unicodedata.normalize("NFKC", parts.hostname or "").translate(web_host.DOT_LOOKALIKES).rstrip(".")
    except ValueError:
        return False
    if parts.scheme.lower() not in WEB_SCHEMES or not host:
        return False
    address = _literal_address(host)
    if address is not None:
        address = _embedded_ipv4(address)
        return not address.is_global or address in SHARED_ADDRESS_SPACE
    is_a_router = web_host.is_at_or_under(host.lower(), HOME_ROUTER_NAMES)
    return host == "localhost" or "." not in host or host.endswith(HOME_NAME_ENDINGS) or is_a_router
