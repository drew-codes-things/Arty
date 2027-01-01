import itertools
import os
import queue
import threading
import time
from collections import namedtuple
from urllib.parse import unquote

from process import shown_text

try:
    from jeepney import DBusAddress, MessageType, Properties, new_method_call
    from jeepney.io.blocking import open_dbus_connection
    from jeepney.low_level import HeaderFields
except ImportError:
    open_dbus_connection = None

LIMIT_SECONDS = 0.5
STATUS = ("/org/a11y/bus", "org.a11y.Bus", "org.a11y.Status")
BUS = ("/org/a11y/bus", "org.a11y.Bus", "org.a11y.Bus")
REGISTRY_NAME = "org.a11y.atspi.Registry"
ROOT_PATH = "/org/a11y/atspi/accessible/root"
NULL_PATH = "/org/a11y/atspi/null"
ACCESSIBLE = "org.a11y.atspi.Accessible"
ACTIVE_STATE = 1 << 1
MOST_WINDOWS = 500
MAX_APP_CHARS = 80
MAX_TITLE_CHARS = 300
FIRST_SERIAL = 1000
SHELL_NAME = "gnome-shell"

Accessible = namedtuple("Accessible", "bus_name path")
OpenWindow = namedtuple("OpenWindow", "program window")


class AccessibilityError(RuntimeError):
    pass


class AccessibilityOff(AccessibilityError):
    pass


class GnomeItselfInFront(AccessibilityError):
    pass


class NamesNoWindow(AccessibilityError):
    pass


class _Refused(AccessibilityError):
    pass


def reachable():
    return open_dbus_connection is not None and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")


def plain_text(text, most_characters):
    spaced = "".join(" " if character.isspace() else character for character in text[:most_characters])
    return " ".join("".join(character for character in spaced if not shown_text.is_hidden(character)).split())


class _Bus:
    def __init__(self, connection, deadline):
        self._connection = connection
        self._deadline = deadline
        self._serials = itertools.count(FIRST_SERIAL)

    def ask_all(self, messages):
        waiting = {}
        for message in messages:
            serial = next(self._serials)
            self._connection.send(message, serial=serial)
            waiting[serial] = message.header.fields[HeaderFields.destination]
        bodies = dict.fromkeys(waiting)
        while waiting:
            reply = self._connection.receive(timeout=_time_left(self._deadline))
            fields = reply.header.fields
            serial = fields.get(HeaderFields.reply_serial)
            if serial not in waiting or not _is_from(waiting[serial], fields.get(HeaderFields.sender)):
                continue
            if reply.header.message_type is MessageType.error:
                raise _Refused("a program refused to answer")
            del waiting[serial]
            bodies[serial] = reply.body
        return list(bodies.values())

    def ask(self, message):
        return self.ask_all([message])[0]


def _is_from(asked, sender):
    return not asked.startswith(":") or sender == asked


def _time_left(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def _call(accessible, method):
    return new_method_call(DBusAddress(accessible.path, accessible.bus_name, ACCESSIBLE), method)


def _name_of(accessible):
    return Properties(DBusAddress(accessible.path, accessible.bus_name, ACCESSIBLE)).get("Name")


def _children_in(body):
    found = [Accessible(*child) for child in body[0]]
    if not all(isinstance(part, str) and part for child in found for part in child):
        raise ValueError("a child without an address")
    return list(dict.fromkeys(child for child in found if child.path != NULL_PATH))


def _limited(found):
    if len(found) > MOST_WINDOWS:
        raise AccessibilityError("it lists too many windows")
    return found


def _open_windows(bus):
    registry = Accessible(REGISTRY_NAME, ROOT_PATH)
    programs = _limited(_children_in(bus.ask(_call(registry, "GetChildren"))))
    listed = bus.ask_all([_call(program, "GetChildren") for program in programs])
    return _limited([OpenWindow(program, window) for program, body in zip(programs, listed) for window in _children_in(body)])


def _is_active(body):
    return bool(body[0][0] & ACTIVE_STATE)


def _records(bus, windows):
    names = bus.ask_all([_name_of(accessible) for window in windows for accessible in window])
    texts = [name for ((_signature, name),) in names]
    return [{"id": window.bus_name + window.path, "app": plain_text(app, MAX_APP_CHARS), "title": plain_text(title, MAX_TITLE_CHARS)}
            for (_program, window), app, title in zip(windows, texts[::2], texts[1::2])]


def _front_record(bus):
    windows = _open_windows(bus)
    states = bus.ask_all([_call(window, "GetState") for _program, window in windows])
    active = [window for window, state in zip(windows, states) if _is_active(state)]
    if len(active) > 1:
        raise NamesNoWindow("it names more than one window")
    if not active:
        raise NamesNoWindow("it names no window; a program that was open before accessibility was switched on may have to be restarted")
    record = _records(bus, active)[0]
    if record["app"] == SHELL_NAME:
        raise GnomeItselfInFront("a menu or a prompt of GNOME itself is in front")
    if not record["app"] and not record["title"]:
        raise NamesNoWindow("the window has no name")
    return record


def _window_records(bus):
    return [record for record in _records(bus, _open_windows(bus)) if record["app"] != SHELL_NAME]


def _socket_names(address):
    for each in address.split(";"):
        parts = dict(part.split("=", 1) for part in each.partition(":")[2].split(",") if "=" in part)
        if "path" in parts:
            yield unquote(parts["path"])
        elif "abstract" in parts:
            yield "\0" + unquote(parts["abstract"])


def _connect(address, deadline):
    for written in (address, *_socket_names(address)):
        try:
            return open_dbus_connection(bus=written, auth_timeout=_time_left(deadline))
        except TimeoutError:
            raise
        except (OSError, ValueError, RuntimeError) as error:
            failure = error
    raise failure


def _address_of_the_bus(deadline):
    with open_dbus_connection(bus="SESSION", auth_timeout=_time_left(deadline)) as connection:
        session_bus = _Bus(connection, deadline)
        try:
            is_enabled = session_bus.ask(Properties(DBusAddress(*STATUS)).get("IsEnabled"))[0][1]
        except _Refused:
            raise AccessibilityOff("this desktop has no accessibility service") from None
        if is_enabled is not True:
            raise AccessibilityOff("accessibility is switched off")
        return session_bus.ask(new_method_call(DBusAddress(*BUS), "GetAddress"))[0]


def _read(question, deadline):
    with _connect(_address_of_the_bus(deadline), deadline) as connection:
        return question(_Bus(connection, deadline))


def _answer_into(answers, question, deadline):
    try:
        answers.put((_read(question, deadline), None))
    except AccessibilityError as error:
        answers.put((None, error))
    except TimeoutError:
        answers.put((None, AccessibilityError("it was too slow")))
    except Exception as error:
        answers.put((None, AccessibilityError(f"it couldn't be asked: {type(error).__name__}")))


def _ask_within_the_limit(question):
    answers = queue.SimpleQueue()
    deadline = time.monotonic() + LIMIT_SECONDS
    threading.Thread(target=_answer_into, args=(answers, question, deadline), daemon=True).start()
    try:
        found, error = answers.get(timeout=LIMIT_SECONDS)
    except queue.Empty:
        raise AccessibilityError("it was too slow") from None
    if error is not None:
        raise error
    return found


def front_window_record():
    return _ask_within_the_limit(_front_record)


def window_records():
    return _ask_within_the_limit(_window_records)
