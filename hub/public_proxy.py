import ipaddress
import itertools
import json
import re
import selectors
import socket
import socketserver
import threading
import time
import urllib.parse
from pathlib import Path

import web_host

HEAD_LIMIT_BYTES = 64 * 1024
HEAD_SECONDS = 15
MOST_CONNECTIONS = 64
TUNNEL_PORTS = frozenset({443})
FORWARD_PORTS = frozenset({80, 443})
CONNECT_SECONDS = 15
MOST_ADDRESSES_TRIED = 4
IDLE_SECONDS = 120
RELAY_MOST_SECONDS = 900
CHUNK_BYTES = 64 * 1024
LISTEN_HOST = "127.0.0.1"
PLAIN_WEB_PORT = 80
SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")
TRANSLATED_IPV4 = ipaddress.ip_network("64:ff9b::/96")
UNROUTED_IPV6 = (ipaddress.ip_network("::/96"), ipaddress.ip_network("::ffff:0:0:0/96"), ipaddress.ip_network("fec0::/10"))
LAST_32_BITS = 0xFFFFFFFF
NETWORK_TABLES = Path("/proc/net")
OWN_IPV4 = re.compile(r"\|-- ([\d.]+)\s+/32 host LOCAL")
WIDEST_OWN_NETWORK = {4: 8, 6: 32}
HOP_HEADERS = frozenset({"proxy-connection", "proxy-authorization", "connection", "keep-alive", "te", "trailer", "upgrade"})
TUNNEL_OPEN = b"HTTP/1.1 200 Connection established\r\n\r\n"
NOT_PUBLIC = ("{host} is on this computer or the home network (or can't be found), and the tools only read public "
              "websites")
OWN_APP = "{host} is one of the user's own apps behind the starfire sign-in, so the tools never read it"
OWN_APPS_UNREADABLE = ("the list of the user's own app addresses can't be read, so no web address is read until it is "
                       "fixed")
UNCLEAR = "the address can't be read plainly, so it isn't used"
NOT_PASSED = "only plain http requests and https tunnels go through this proxy"
TUNNEL_PORT_REFUSED = "tunnels only open to the https port {ports}"
FORWARD_PORT_REFUSED = "plain http requests only go to the web ports {ports}"
BUSY = b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


class Refused(Exception):
    status = 403


class BadRequest(Refused):
    status = 400


def is_unrouted_ipv6(address) -> bool:
    return address.version == 6 and any(address in network for network in UNROUTED_IPV6)


def rows_of(table: str) -> list[list[str]]:
    try:
        return [line.split() for line in (NETWORK_TABLES / table).read_text().splitlines()]
    except OSError:
        return []


def ipv4_of(written: str) -> ipaddress.IPv4Address:
    return ipaddress.IPv4Address(bytes.fromhex(written)[::-1])


def own_ipv4_networks() -> list:
    try:
        own = OWN_IPV4.findall((NETWORK_TABLES / "fib_trie").read_text())
    except OSError:
        own = []
    routes = [(ipv4_of(row[1]), ipv4_of(row[2]), ipv4_of(row[7])) for row in rows_of("route")[1:]]
    here = [ipaddress.ip_network(f"{place}/{mask}", strict=False) for place, gateway, mask in routes if gateway.is_unspecified]
    return here + [ipaddress.ip_network(gateway) for _, gateway, _ in routes if not gateway.is_unspecified] + [ipaddress.ip_network(one) for one in own]


def ipv6_network(address: str, length: str):
    return ipaddress.ip_network((bytes.fromhex(address), int(length, 16)), strict=False)


def own_ipv6_networks() -> list:
    routes = rows_of("ipv6_route")
    here = [ipv6_network(row[0], row[1]) for row in routes if not int(row[4], 16)]
    gateways = [ipaddress.ip_network(bytes.fromhex(row[4])) for row in routes if int(row[4], 16)]
    return here + gateways + [ipv6_network(row[0], row[2]) for row in rows_of("if_inet6")]


def is_in_an_own_network(address) -> bool:
    networks = own_ipv4_networks() if address.version == 4 else own_ipv6_networks()
    return any(address in network for network in networks if network.prefixlen >= WIDEST_OWN_NETWORK[address.version])


def is_public_address(text: str) -> bool:
    address = ipaddress.ip_address(text.split("%")[0])
    if is_unrouted_ipv6(address) or is_in_an_own_network(address):
        return False
    if address.version == 6 and address in TRANSLATED_IPV4:
        address = ipaddress.ip_address(int(address) & LAST_32_BITS)
    address = getattr(address, "ipv4_mapped", None) or getattr(address, "sixtofour", None) or address
    return address.is_global and not address.is_multicast and address not in SHARED_ADDRESS_SPACE and not is_in_an_own_network(address)


def own_app_hosts(path: Path | None) -> frozenset:
    if path is None:
        return frozenset()
    try:
        listed = json.loads(Path(path).read_text())
        values = listed.values() if isinstance(listed, dict) else []
        return frozenset(host for host in map(web_host.host_of, values) if host)
    except FileNotFoundError:
        return frozenset()
    except (OSError, ValueError):
        raise Refused(OWN_APPS_UNREADABLE) from None


class Destinations:
    def __init__(self, own_apps: Path | None, resolve=socket.getaddrinfo, is_public=is_public_address):
        self.own_apps, self.resolve, self.is_public = own_apps, resolve, is_public

    def addresses_for(self, host: str, port: int) -> list[str]:
        try:
            plain = web_host.canonical_host(host)
        except web_host.UnclearAddress:
            raise Refused(UNCLEAR) from None
        if not plain:
            raise Refused(UNCLEAR)
        if web_host.is_at_or_under(plain, own_app_hosts(self.own_apps)):
            raise Refused(OWN_APP.format(host=plain))
        try:
            found = self.resolve(plain, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            raise Refused(NOT_PUBLIC.format(host=plain)) from None
        addresses = list(dict.fromkeys(info[4][0] for info in found))
        if not addresses or not all(self.is_public(address) for address in addresses):
            raise Refused(NOT_PUBLIC.format(host=plain))
        return one_of_each_kind_first(addresses)


def one_of_each_kind_first(addresses: list[str]) -> list[str]:
    newer, older = [address for address in addresses if ":" in address], [address for address in addresses if ":" not in address]
    kinds = (newer, older) if ":" in addresses[0] else (older, newer)
    return [address for pair in itertools.zip_longest(*kinds) for address in pair if address][:MOST_ADDRESSES_TRIED]


def first_that_answers(addresses: list[str], port: int, seconds: float, connect=socket.create_connection) -> socket.socket:
    ends, failed = time.monotonic() + seconds, TimeoutError("no address was tried in time")
    for left, address in zip(range(len(addresses), 0, -1), addresses):
        share = (ends - time.monotonic()) / left
        if share <= 0:
            break
        try:
            return connect((address, port), share)
        except OSError as error:
            failed = error
    raise failed


def end_of_head(buffer: bytearray, line_start: int) -> tuple[int | None, int]:
    while (newline := buffer.find(b"\n", line_start)) != -1:
        if buffer[line_start:newline] in (b"", b"\r"):
            return newline + 1, line_start
        line_start = newline + 1
    return None, line_start


def parsed_head(head: bytes) -> tuple[str, str, str, list[tuple[str, str]]]:
    lines = [line.rstrip("\r") for line in head.decode("latin-1").split("\n")[:-1]]
    if not lines or len(lines[0].split(" ")) != 3:
        raise BadRequest(NOT_PASSED)
    method, target, version = lines[0].split(" ")
    headers = [(name.strip(), value.strip()) for name, _, value in (line.partition(":") for line in lines[1:])]
    return method, target, version, headers


def read_head(connection: socket.socket) -> tuple[tuple[str, str, str, list[tuple[str, str]]], bytes]:
    deadline = time.monotonic() + HEAD_SECONDS
    buffer, line_start = bytearray(), 0
    while True:
        end, line_start = end_of_head(buffer, line_start)
        head_bytes_so_far = len(buffer) if end is None else line_start
        if head_bytes_so_far > HEAD_LIMIT_BYTES:
            raise BadRequest(NOT_PASSED)
        if end is not None:
            return parsed_head(bytes(buffer[:line_start])), bytes(buffer[end:])
        seconds_left = deadline - time.monotonic()
        if seconds_left <= 0:
            raise TimeoutError("the request head took too long")
        connection.settimeout(seconds_left)
        chunk = connection.recv(CHUNK_BYTES)
        if not chunk:
            raise BadRequest(NOT_PASSED)
        buffer += chunk


def host_and_port(authority: str, default_port: int | None) -> tuple[str, int]:
    try:
        parts = urllib.parse.urlsplit("//" + authority)
        port = parts.port or default_port
    except ValueError:
        raise BadRequest(UNCLEAR) from None
    if not parts.hostname or not port or "@" in parts.netloc:
        raise BadRequest(UNCLEAR)
    return parts.hostname, port


def forwarded_head(method: str, target: str, version: str, headers: list[tuple[str, str]]) -> tuple[str, int, bytes]:
    parts = urllib.parse.urlsplit(target)
    if parts.scheme.lower() != "http":
        raise BadRequest(NOT_PASSED)
    host, port = host_and_port(parts.netloc, PLAIN_WEB_PORT)
    if port not in FORWARD_PORTS:
        raise Refused(FORWARD_PORT_REFUSED.format(ports=", ".join(map(str, sorted(FORWARD_PORTS)))))
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    kept = [f"{name}: {value}" for name, value in headers if name.lower() not in HOP_HEADERS]
    head = "\r\n".join([f"{method} {path} {version}", *kept, "Connection: close", "", ""])
    return host, port, head.encode("latin-1")


def relay(first: socket.socket, second: socket.socket):
    partner = {first: second, second: first}
    deadline = time.monotonic() + RELAY_MOST_SECONDS
    with selectors.DefaultSelector() as watcher:
        for side in partner:
            watcher.register(side, selectors.EVENT_READ)
        while (seconds_left := deadline - time.monotonic()) > 0 and (
                ready := watcher.select(min(IDLE_SECONDS, seconds_left))):
            for key, _ in ready:
                data = key.fileobj.recv(CHUNK_BYTES)
                if not data:
                    return
                partner[key.fileobj].sendall(data)


class ProxyHandler(socketserver.StreamRequestHandler):
    rbufsize = 0

    def handle(self):
        try:
            (method, target, version, headers), early_bytes = read_head(self.connection)
            self.connection.settimeout(IDLE_SECONDS)
            if method.upper() == "CONNECT":
                self.tunnel(target, early_bytes)
            else:
                self.forward(method, target, version, headers, early_bytes)
        except Refused as refused:
            self.refuse(refused.status, str(refused))
        except OSError:
            return

    def upstream(self, host: str, port: int) -> socket.socket:
        upstream = first_that_answers(self.server.destinations.addresses_for(host, port), port, CONNECT_SECONDS)
        upstream.settimeout(CONNECT_SECONDS)
        return upstream

    def tunnel(self, target: str, early_bytes: bytes):
        host, port = host_and_port(target, None)
        if port not in TUNNEL_PORTS:
            raise Refused(TUNNEL_PORT_REFUSED.format(ports=", ".join(map(str, sorted(TUNNEL_PORTS)))))
        with self.upstream(host, port) as upstream:
            self.connection.sendall(TUNNEL_OPEN)
            upstream.sendall(early_bytes)
            relay(self.connection, upstream)

    def forward(self, method: str, target: str, version: str, headers: list[tuple[str, str]], early_bytes: bytes):
        host, port, head = forwarded_head(method, target, version, headers)
        with self.upstream(host, port) as upstream:
            upstream.sendall(head + early_bytes)
            relay(self.connection, upstream)

    def refuse(self, status: int, reason: str):
        body = reason.encode()
        title = "Forbidden" if status == Refused.status else "Bad Request"
        head = f"HTTP/1.1 {status} {title}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {len(body)}\r\n"
        self.connection.sendall(head.encode() + b"Connection: close\r\n\r\n" + body)


def turn_away(request: socket.socket):
    try:
        request.settimeout(1)
        request.sendall(BUSY)
    except OSError:
        return


class PublicProxy(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, destinations: Destinations):
        self.destinations = destinations
        self.free_slots = threading.BoundedSemaphore(MOST_CONNECTIONS)
        super().__init__((LISTEN_HOST, 0), ProxyHandler)

    def process_request(self, request, client_address):
        if not self.free_slots.acquire(blocking=False):
            turn_away(request)
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.free_slots.release()

    @property
    def url(self) -> str:
        return f"http://{LISTEN_HOST}:{self.server_address[1]}"


def started(destinations: Destinations) -> PublicProxy:
    proxy = PublicProxy(destinations)
    threading.Thread(target=proxy.serve_forever, name="public-proxy", daemon=True).start()
    return proxy
