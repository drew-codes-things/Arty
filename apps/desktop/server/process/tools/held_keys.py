import contextlib
import ctypes
from types import SimpleNamespace

from process.tools import session

KEYMAP_BYTES = 32
BITS = 8
FIRST_BUTTON_BIT = 8
BUTTONS = range(1, 4)
RELEASED, CURRENT_TIME = 0, 0


@contextlib.contextmanager
def opened_screen():
    x11, xtst = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    display = ctypes.c_void_p(x11.XOpenDisplay(None))
    if not display:
        raise OSError("the X11 screen could not be opened")
    try:
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        yield SimpleNamespace(x11=x11, xtst=xtst, display=display)
    finally:
        x11.XCloseDisplay(display)


def keys_down(screen):
    keymap = ctypes.create_string_buffer(KEYMAP_BYTES)
    screen.x11.XQueryKeymap(screen.display, keymap)
    return [key for key in range(KEYMAP_BYTES * BITS) if keymap.raw[key // BITS] >> key % BITS & 1]


def buttons_down(screen):
    root = ctypes.c_ulong(screen.x11.XDefaultRootWindow(screen.display))
    windows = ctypes.c_ulong(), ctypes.c_ulong()
    places = [ctypes.c_int() for _ in range(4)]
    mask = ctypes.c_uint()
    screen.x11.XQueryPointer(screen.display, root, *map(ctypes.byref, (*windows, *places, mask)))
    return [button for button in BUTTONS if mask.value >> FIRST_BUTTON_BIT + button - 1 & 1]


def let_go():
    if session.kind() != "x11":
        return
    try:
        with opened_screen() as screen:
            for key in keys_down(screen):
                screen.xtst.XTestFakeKeyEvent(screen.display, key, RELEASED, CURRENT_TIME)
            for button in buttons_down(screen):
                screen.xtst.XTestFakeButtonEvent(screen.display, button, RELEASED, CURRENT_TIME)
            screen.x11.XSync(screen.display, 0)
    except OSError as error:
        print(f"[computer] keys that may be held could not be let go: {error}", flush=True)
