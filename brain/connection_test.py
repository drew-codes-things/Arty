import collections
import dataclasses
import ipaddress
import json
import socket
import threading
import time
from urllib.parse import urlsplit

import online_budget
import online_calls
import online_models
import online_wire

TEST_SECONDS = 20
TEST_REPLY_TOKENS = 16
MOST_TESTS_A_MINUTE = 6
MINUTE = 60
TEST_WORDS = "Reply with the word OK."
WORKS = "{name} answered in {seconds:.1f} seconds."
FAILS = "{name} {why}."
TOO_MANY = "That was a lot of tests in a row. Wait a minute and try again."
INSIDE = "{host} is inside your own network. Arty's server would send the test question there, with the key and headers you typed."
_lock = threading.Lock()
_recent: collections.deque[float] = collections.deque()


class TooManyTests(Exception):
    pass


def _refuse_one_too_many() -> None:
    while _recent and time.monotonic() - _recent[0] > MINUTE:
        _recent.popleft()
    if len(_recent) >= MOST_TESTS_A_MINUTE:
        raise TooManyTests(TOO_MANY)


def refuse_too_many_tests() -> None:
    with _lock:
        _refuse_one_too_many()


def count_a_test() -> None:
    with _lock:
        _refuse_one_too_many()
        _recent.append(time.monotonic())


def addresses_of(host: str) -> set:
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return {ipaddress.ip_address(place[0].partition("%")[0]) for *_, place in found}
    except (OSError, ValueError):
        return set()


def question_about(address: str) -> str | None:
    host = urlsplit(address).hostname
    is_inside = any(not found.is_global for found in addresses_of(host))
    return INSIDE.format(host=host) if is_inside else None


def test_body() -> dict:
    return {"messages": [{"role": "user", "content": TEST_WORDS}], "options": {"num_predict": TEST_REPLY_TOKENS}}


def asked(choice: online_models.Choice, zone) -> None:
    body = test_body()
    data = json.dumps(online_wire.request_for(choice, body, False)).encode()
    most = online_budget.most_usage(len(data), online_wire.reply_tokens(body))
    held = online_calls.reserved(choice, most, zone)
    line = online_calls.Line(choice)
    line.watchdog = threading.Timer(TEST_SECONDS, line.give_up)
    line.watchdog.daemon = True
    reader = online_wire.reader_for(choice)
    try:
        response = online_calls.opened(choice, line, data, None, held)
        with online_calls.failures_named(choice, line, None):
            reply = online_calls.whole_reply(response, reader)
    finally:
        line.close(None)
    likely = online_budget.likely_usage(len(data), reply.written_bytes())
    online_budget.settle_usage(held, choice, online_budget.checked_usage(reply.usage, most, likely))


def tried(provider_id: str, provider: dict, model: dict, zone) -> dict:
    choice = online_models.choice_of(provider_id, provider, model)
    choice = dataclasses.replace(choice, timeout_seconds=min(choice.timeout_seconds, TEST_SECONDS))
    count_a_test()
    started = time.monotonic()
    try:
        asked(choice, zone)
    except online_calls.OnlineFailure as failure:
        return {"works": False, "model": choice.model, "message": FAILS.format(name=choice.label, why=failure)}
    return {"works": True, "model": choice.model, "message": WORKS.format(name=choice.label, seconds=time.monotonic() - started)}
