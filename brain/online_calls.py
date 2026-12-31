import contextlib
import hashlib
import http.client
import json
import logging
import socket
import threading
import time
from urllib.parse import urlsplit

import main_calls
import online_budget
import online_models
import online_sharing
import online_trust
import online_wire
import secret_scrub
import turn_trace

log = logging.getLogger("brain.online_calls")

LONGEST_REPLY_SECONDS = 600
LONGEST_WAIT_AFTER_THE_END_SECONDS = 5
MOST_REPLY_BYTES = 8 * 1024 * 1024
MOST_LINE_BYTES = 1024 * 1024
MOST_ERROR_BYTES = 16 * 1024
SHOWN_ERROR_CHARS = 300
OK = 200
REDIRECTS = range(300, 400)
KEY_REFUSALS = frozenset({401, 403})
TOO_SLOW_STATUSES = frozenset({408, 504})
RATE_LIMITED_STATUS = 429
SERVER_FAULT_STATUS = 500
MAYBE_REFUSED_FOR_ITS_TOOLS = frozenset({400, 422})
TOOL_REFUSAL_KEPT_SECONDS = 3600
MAYBE_BILLED_STATUSES = frozenset({408, 502, 504})
DATA_FIELD = b"data:"

DOWN = "couldn't be reached"
SLOW = "took too long"
RATE_LIMITED = "is rate limited just now"
KEY_REFUSED = "didn't accept its key"
FAILED = "had a server error"
REFUSED = "didn't accept the request"
REDIRECTED = "tried to pass the request to another address"
CUT = "stopped part way"
UNREADABLE = "sent back something I couldn't read"
OVER_BUDGET = "would have gone over its monthly spending limit"
NO_PRICES = "has a monthly spending limit but no prices, so I can't tell what a call would cost"
SPENDING_UNKNOWN = "has a monthly spending limit and I couldn't check what is left"
NOTHING_TO_ASK = "wasn't asked, as this message has to stay at home"


class OnlineFailure(Exception):
    pass


class RefusedRequest(OnlineFailure):
    pass


class ToolsRefused(Exception):
    pass


_tool_refusals: dict[tuple[str, str, str, str], float] = {}


def account_and_model(choice: online_models.Choice) -> tuple[str, str, str, str]:
    credentials = json.dumps([choice.key, sorted(choice.headers.items())])
    return choice.name, choice.address, choice.style, hashlib.sha256(credentials.encode()).hexdigest()


def refuses_tools(choice: online_models.Choice) -> bool:
    refused_at = _tool_refusals.get(account_and_model(choice))
    return refused_at is not None and time.monotonic() - refused_at < TOOL_REFUSAL_KEPT_SECONDS


def remember_refused_tools(choice: online_models.Choice) -> None:
    log.info("%s answers only without tools; it gets none for a while", choice.name)
    _tool_refusals[account_and_model(choice)] = time.monotonic()


class Line:
    def __init__(self, choice: online_models.Choice):
        parts = urlsplit(choice.address)
        make = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self.connection = make(parts.hostname, parts.port, timeout=choice.timeout_seconds)
        self.path = parts.path + online_models.STYLE_PATHS[choice.style]
        self.sock = None
        self.ran_out_of_time = False
        self.was_sent = False
        self.watchdog = threading.Timer(LONGEST_REPLY_SECONDS, self.give_up)
        self.watchdog.daemon = True

    def give_up(self) -> None:
        self.ran_out_of_time = True
        self.hang_up()

    def hang_up(self) -> None:
        if self.sock is not None:
            with contextlib.suppress(OSError, ValueError):
                self.sock.shutdown(socket.SHUT_RDWR)

    def wait_no_longer_than(self, seconds: float) -> None:
        if self.sock is not None:
            with contextlib.suppress(OSError, ValueError):
                self.sock.settimeout(min(seconds, self.connection.timeout))

    def send(self, data: bytes, headers: dict, trace: turn_trace.TurnTrace | None) -> http.client.HTTPResponse:
        self.watchdog.start()
        self.connection.connect()
        self.connection.auto_open = 0
        self.sock = self.connection.sock
        if trace is not None:
            trace.hang_up_on_cancel(self.hang_up)
            turn_trace.end_if_stopped(trace)
        self.was_sent = True
        self.connection.request("POST", self.path, body=data, headers=headers)
        return self.connection.getresponse()

    def close(self, trace: turn_trace.TurnTrace | None) -> None:
        self.watchdog.cancel()
        if trace is not None:
            trace.forget_hang_up(self.hang_up)
        self.connection.close()


def status_failure(status: int) -> str:
    if status in REDIRECTS:
        return REDIRECTED
    if status in KEY_REFUSALS:
        return KEY_REFUSED
    if status == RATE_LIMITED_STATUS:
        return RATE_LIMITED
    if status in TOO_SLOW_STATUSES:
        return SLOW
    return FAILED if status >= SERVER_FAULT_STATUS else REFUSED


def without_secrets(choice: online_models.Choice, text: str) -> str:
    for secret in sorted([choice.key, *choice.headers.values()], key=len, reverse=True):
        text = text.replace(secret, secret_scrub.MASK) if secret else text
    shown = secret_scrub.scrubbed(text)
    return " ".join("".join(character if character.isprintable() else " " for character in shown).split())[:SHOWN_ERROR_CHARS]


def events_in(response):
    held, size = [], 0
    while line := response.readline(MOST_LINE_BYTES + 1):
        size += len(line)
        if len(line) > MOST_LINE_BYTES or size > MOST_REPLY_BYTES:
            raise online_wire.BadReply("the reply is far too long")
        line = line.strip()
        if line.startswith(DATA_FIELD):
            held.append(line.removeprefix(DATA_FIELD).strip().decode())
        elif not line and held:
            yield "\n".join(held)
            held = []
    if held:
        yield "\n".join(held)


def whole_reply(response, reader) -> online_wire.Reply:
    data = response.read(MOST_REPLY_BYTES + 1)
    if len(data) > MOST_REPLY_BYTES:
        raise online_wire.BadReply("the reply is far too long")
    return reader.read_whole(json.loads(data))


def failure_for(error: Exception, line: Line) -> str:
    if isinstance(error, TimeoutError) or line.ran_out_of_time:
        return SLOW
    if isinstance(error, http.client.IncompleteRead):
        return CUT
    if isinstance(error, (OSError, http.client.HTTPException)):
        return CUT if line.was_sent else DOWN
    return FAILED if isinstance(error, online_wire.ReportedError) else UNREADABLE


BROKEN_REPLIES = (OSError, http.client.HTTPException, online_wire.ReportedError, ValueError, KeyError, TypeError,
                  AttributeError, IndexError, RecursionError)


@contextlib.contextmanager
def failures_named(choice: online_models.Choice, line: Line, trace: turn_trace.TurnTrace | None):
    try:
        yield
    except BROKEN_REPLIES as error:
        turn_trace.end_if_stopped(trace)
        log.warning("%s failed: %s: %s", choice.name, type(error).__name__, without_secrets(choice, str(error)))
        raise OnlineFailure(failure_for(error, line)) from None


def reserved(choice: online_models.Choice, most: online_budget.Usage, zone) -> online_budget.Reservation | None:
    try:
        return online_budget.reserve(choice, most, zone)
    except online_budget.NoPrices:
        raise OnlineFailure(NO_PRICES) from None
    except online_budget.OverBudget:
        raise OnlineFailure(OVER_BUDGET) from None
    except online_budget.SpendingUnknown:
        raise OnlineFailure(SPENDING_UNKNOWN) from None


def refusal_text(response) -> str:
    try:
        return response.read(MOST_ERROR_BYTES).decode(errors="replace")
    except (OSError, http.client.HTTPException):
        return ""


def opened(choice: online_models.Choice, line: Line, data: bytes, trace, held) -> http.client.HTTPResponse:
    headers = {**choice.headers, **online_wire.key_headers(choice), "Content-Type": "application/json"}
    try:
        with failures_named(choice, line, trace):
            response = line.send(data, headers, trace)
    finally:
        if line.was_sent:
            online_trust.note_sent(choice)
        else:
            online_budget.settle(held, 0)
    if response.status == OK:
        return response
    if response.status not in MAYBE_BILLED_STATUSES:
        online_budget.settle(held, 0)
    log.warning("%s answered %d: %s", choice.name, response.status, without_secrets(choice, refusal_text(response)))
    raise (RefusedRequest if response.status in MAYBE_REFUSED_FOR_ITS_TOOLS else OnlineFailure)(status_failure(response.status))


def next_event(choice, line, trace, events, reader) -> tuple[str | None, str]:
    try:
        with failures_named(choice, line, trace):
            event = next(events, None)
            return event, reader.read_event(event) if event is not None else ""
    except OnlineFailure:
        if not reader.reply.finished:
            raise
        log.info("%s had finished its reply before its stream broke off", choice.name)
        return None, ""


def streamed_reply(choice, line, trace, response, reader, on_text) -> None:
    events = events_in(response)
    while True:
        event, text = next_event(choice, line, trace, events, reader)
        turn_trace.end_if_stopped(trace)
        if text:
            on_text(text)
        if event is None or event == online_wire.STREAM_END:
            return
        if reader.reply.finished:
            line.wait_no_longer_than(LONGEST_WAIT_AFTER_THE_END_SECONDS)


def has_used_tools(body: dict) -> bool:
    return any(message.get("tool_calls") or message.get("role") == "tool" for message in body["messages"])


def request_data(choice: online_models.Choice, body: dict, streams: bool) -> bytes:
    cleared = online_sharing.on_its_way_out(main_calls.GENERATION_PATHS[0], body)
    if not cleared.asks_something:
        raise OnlineFailure(NOTHING_TO_ASK)
    return json.dumps(online_wire.request_for(choice, cleared, streams), ensure_ascii=False).encode()


def call(choice: online_models.Choice, body: dict, zone, on_text=None) -> dict:
    try:
        return one_call(choice, body, zone, on_text)
    except RefusedRequest:
        if not body.get("tools"):
            _tool_refusals.pop(account_and_model(choice), None)
            raise
        if has_used_tools(body):
            raise
    log.info("%s didn't accept a request with tools; it gets none for the rest of this turn", choice.name)
    raise ToolsRefused(choice.name)


def one_call(choice: online_models.Choice, body: dict, zone, on_text=None) -> dict:
    with contextlib.ExitStack() as cleanup:
        trace, reader = turn_trace.current(), online_wire.reader_for(choice, body.get("tools"))
        try:
            data = request_data(choice, body, on_text is not None)
        except (ValueError, KeyError, TypeError) as error:
            log.warning("a chat couldn't be written for %s: %s", choice.name, type(error).__name__)
            raise OnlineFailure(REFUSED) from None
        most = online_budget.most_usage(len(data), online_wire.reply_tokens(body))
        held = reserved(choice, most, zone)
        line = Line(choice)
        cleanup.callback(line.close, trace)
        response = opened(choice, line, data, trace, held)
        if on_text is None:
            with failures_named(choice, line, trace):
                whole_reply(response, reader)
        else:
            streamed_reply(choice, line, trace, response, reader, turn_trace.timing_tokens(on_text))
            if not reader.reply.finished:
                turn_trace.end_if_stopped(trace)
                log.warning("%s ended its reply before it was finished", choice.name)
                raise OnlineFailure(SLOW if line.ran_out_of_time else CUT)
        reply = reader.reply
        online_trust.note_who_answered(choice, reply.answered_as)
        reply.usage = online_budget.checked_usage(reply.usage, most, online_budget.likely_usage(len(data), reply.written_bytes()))
        online_budget.settle_usage(held, choice, reply.usage)
        with failures_named(choice, line, trace):
            raw = reply.raw(choice.name)
        turn_trace.engine_answered(raw)
        return raw
