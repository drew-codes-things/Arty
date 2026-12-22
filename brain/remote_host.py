import ipaddress

import app_settings
import caller_origin

HOSTS_SETTING = "BRAIN_REMOTE_HOSTS"
HOSTS_FILE = app_settings.settings_file("REMOTE_HOSTS_FILE", "/srv/ai/secrets/remote-access.env")
TUNNEL_HEADERS = ("Cf-Ray", "Cf-Connecting-Ip", "Cf-Visitor", "Cdn-Loop")
THIS_MACHINE = "127.0.0.1"
NOT_THIS_HOST = "This address is not on the brain's list of remote hosts"


def listed_hosts(text: str) -> list[str]:
    return [host for part in text.split(",") if (host := part.strip().rstrip(".").lower())]


def allowed_hosts() -> frozenset[str]:
    return frozenset(listed_hosts(app_settings.read_settings(HOSTS_FILE).get(HOSTS_SETTING, "")))


def asked_host(headers) -> str:
    return str(headers.get("Host") or "").strip().split(":")[0].rstrip(".").lower()


def nearest_peer(peer: str, own_address: str) -> str:
    return THIS_MACHINE if caller_origin.plain_address(peer) == caller_origin.plain_address(own_address) else peer


def is_through_remote_host(peer: str, headers) -> bool:
    return caller_origin.is_loopback(peer) and asked_host(headers) in allowed_hosts()


def is_from_an_unlisted_tunnel(peer: str, headers) -> bool:
    if not caller_origin.is_loopback(peer) or all(headers.get(name) is None for name in TUNNEL_HEADERS):
        return False
    hosts = allowed_hosts()
    return bool(hosts) and asked_host(headers) not in hosts


def visitor_address(peer: str, headers, trusted) -> str:
    if not caller_origin.is_trusted_proxy(peer, trusted):
        return caller_origin.UNKNOWN_ORIGIN
    claimed = caller_origin.plain_address(headers.get(caller_origin.PROXY_ADDRESS_HEADER))
    if claimed is None or not ipaddress.ip_address(claimed).is_global:
        return caller_origin.UNKNOWN_ORIGIN
    return claimed
