import contextlib
import http.client
import io
import os
import socket
import time
import urllib.error
import urllib.request

SOCKET_SETTING = "KEY_PROXY_SOCKET"
REFUSED_HEADER = "X-Arty-Key-Proxy"
LOOK_HERE = "The real key was not used. On the brain's container run: arty-key-proxy status"


def socket_path() -> str:
    return os.environ.get(SOCKET_SETTING, "")


def is_on() -> bool:
    return bool(socket_path())


class SocketConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        try:
            self.sock.connect(socket_path())
        except OSError as error:
            raise OSError(f"the key proxy isn't running ({type(error).__name__}), so nothing was sent. {LOOK_HERE}") from None

    def request(self, *arguments, **options):
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            super().request(*arguments, **options)


def seconds_left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("the time for the whole call is over")
    return left


class ReadsUntil(io.RawIOBase):
    def __init__(self, connection: socket.socket, deadline: float):
        self.connection, self.deadline = connection, deadline
        self.incoming = connection.makefile("rb", buffering=0)

    def makefile(self, mode: str) -> io.BufferedReader:
        return io.BufferedReader(self)

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int | None:
        self.connection.settimeout(seconds_left(self.deadline))
        return self.incoming.readinto(buffer)

    def close(self) -> None:
        self.incoming.close()
        super().close()


class TimedConnection(http.client.HTTPConnection):
    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        self.deadline = time.monotonic() + self.timeout

    def connect(self):
        failure = OSError("the name has no address")
        for *_, place in socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM):
            try:
                self.sock = socket.create_connection(place[:2], seconds_left(self.deadline))
            except OSError as error:
                failure = error
                continue
            self.sock.settimeout(seconds_left(self.deadline))
            return
        raise failure

    def send(self, data):
        if self.sock is not None:
            self.sock.settimeout(seconds_left(self.deadline))
        super().send(data)

    def response_class(self, connection: socket.socket, **options) -> http.client.HTTPResponse:
        return http.client.HTTPResponse(ReadsUntil(connection, self.deadline), **options)


class TimedSecureConnection(http.client.HTTPSConnection, TimedConnection):
    pass


class TimedSocketConnection(SocketConnection, TimedConnection):
    pass


class Timed(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    def http_open(self, request):
        return self.do_open(TimedConnection, request)

    def https_open(self, request):
        return self.do_open(TimedSecureConnection, request)


class ThroughTheProxy(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    connection = SocketConnection

    def http_open(self, request):
        request.selector = request.full_url.partition("#")[0]
        return self.do_open(self.connection, request)

    https_open = http_open


class TimedThroughTheProxy(ThroughTheProxy):
    connection = TimedSocketConnection


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def opener(*handlers) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), *handlers)


@contextlib.contextmanager
def proxy_troubles_named():
    try:
        yield
    except urllib.error.HTTPError as error:
        if REFUSED_HEADER not in error.headers:
            raise
        raise urllib.error.URLError(f"the key proxy didn't pass this on: {error.read().decode(errors='replace')}") from None
    except (http.client.HTTPException, ConnectionError) as error:
        raise urllib.error.URLError(f"the key proxy stopped in the middle ({type(error).__name__}). {LOOK_HERE}") from None


def opened(request: urllib.request.Request, timeout: float, context=None):
    if not is_on():
        return urllib.request.urlopen(request, timeout=timeout, context=context)
    with proxy_troubles_named(), opener(ThroughTheProxy()).open(request, timeout=timeout) as response:
        return io.BytesIO(response.read())


def answer_within(request: urllib.request.Request, seconds: float, most_bytes: int) -> bytes:
    if not is_on():
        return read_within(Timed(), request, seconds, most_bytes)
    with proxy_troubles_named():
        return read_within(TimedThroughTheProxy(), request, seconds, most_bytes)


def read_within(way: urllib.request.BaseHandler, request: urllib.request.Request, seconds: float, most_bytes: int) -> bytes:
    with opener(way, NoRedirects()).open(request, timeout=seconds) as response:
        answer = response.read(most_bytes + 1)
        if response.length and len(answer) <= most_bytes:
            raise http.client.IncompleteRead(answer, response.length)
    return answer
