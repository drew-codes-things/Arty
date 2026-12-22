import contextlib
import http.client
import io
import os
import socket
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


class ThroughTheProxy(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    def http_open(self, request):
        request.selector = request.full_url.partition("#")[0]
        return self.do_open(SocketConnection, request)

    https_open = http_open


def opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), ThroughTheProxy())


def opened(request: urllib.request.Request, timeout: float, context=None):
    if not is_on():
        return urllib.request.urlopen(request, timeout=timeout, context=context)
    try:
        with opener().open(request, timeout=timeout) as response:
            return io.BytesIO(response.read())
    except urllib.error.HTTPError as error:
        if REFUSED_HEADER not in error.headers:
            raise
        raise urllib.error.URLError(f"the key proxy didn't pass this on: {error.read().decode(errors='replace')}") from None
    except (http.client.HTTPException, ConnectionError) as error:
        raise urllib.error.URLError(f"the key proxy stopped in the middle ({type(error).__name__}). {LOOK_HERE}") from None
