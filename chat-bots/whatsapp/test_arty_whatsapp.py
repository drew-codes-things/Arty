import hashlib
import hmac
import http.client
import http.server
import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import arty_whatsapp as bot_module  # noqa: E402
import whatsapp_routes as routes  # noqa: E402
import whatsapp_setup as setup  # noqa: E402

NOW = 1_800_000_000
OWNER, STRANGER = "4915550000001", "4915550007777"
SECRET, VERIFY, TOKEN, PHONE = "made-up-app-secret", "made-up-verify", "made-up-token", "100200300"
CARD = {"id": "0123456789abcdef", "kind": "task", "state": "pending", "task_id": 7, "text": "Send the mail?"}
BUTTONS = [("c:0123456789abcdef:allow", "Allow"), ("c:0123456789abcdef:deny", "Deny")]
PICTURE = routes.Attachment("55", "a.jpg", "image/jpeg")


def raising(error):
    def fail(*parts):
        raise error
    return fail


class FakeRoute(routes.Route):
    window_seconds = routes.DAY_SECONDS

    def __init__(self):
        self.sent, self.typing_for, self.fails, self.downloads = [], [], [], []
        self.shown, self.delivered_at = {}, lambda: NOW

    def note(self, *sent):
        if self.fails:
            raise self.fails.pop(0)
        self.sent.append(sent)

    def run(self, take):
        self.take = take

    def send_text(self, to, text):
        self.note(to, text)
        message_id = f"wamid.sent{len(self.sent)}"
        self.shown[message_id] = self.delivered_at()
        return message_id

    def shown_at(self, message_id):
        return self.shown.get(message_id)

    def send_buttons(self, to, text, buttons):
        self.note(to, text, buttons)

    def send_file(self, to, name, data):
        self.note(to, name, data)

    def download(self, attachment):
        self.downloads.append(attachment)
        return b"picture"

    def show_typing(self, message_id):
        self.typing_for.append(message_id)


class FakeBrain:
    def __init__(self):
        self.calls, self.asked, self.answers = [], [], {}

    def call(self, base, api_key, method, path, body=None, http_timeout=30):
        self.calls.append((method, path, body))
        answer = self.answers.get(path.partition("?")[0], (200, {}))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def ask(self, url, api_key, client, messages, chat_key):
        self.asked.append(messages)
        return "Hello owner"

    def paths(self):
        return [path.partition("?")[0] for _, path, _ in self.calls]


class World:
    def __init__(self, folder):
        self.brain, self.route, self.folder, self.now, self.count = FakeBrain(), FakeRoute(), folder, NOW, 0
        self.route.delivered_at = lambda: self.now
        self.restart()

    def restart(self):
        self.bot = bot_module.Bot(self.route, OWNER, "http://brain.test/v1/chat/completions", "k", self.folder, lambda: self.now)

    def send(self, sender, text="", message_id=None, sent_at=None, **more):
        self.count += 1
        self.bot.take([routes.Incoming(message_id or f"wamid.{self.count}", sender, self.now if sent_at is None else sent_at, text, **{"is_vouched_for": True, **more})])
        self.work()

    def work(self):
        for waiting, handle in ((self.bot.pressed, self.bot.handle_press), (self.bot.from_owner, self.bot.handle_owner),
                                (self.bot.from_others, self.bot.handle_other)):
            while not waiting.empty():
                self.bot.work_once(waiting, handle)

    def cards(self, *cards, last=1):
        self.brain.answers["/v1/allow-cards"] = (200, {"cards": list(cards), "last": last})
        self.bot.cards.follow_once()

    def guest_is(self, state, **more):
        self.brain.answers["/v1/guests/ask"] = (200, {"state": state, **more})

    def approve(self, **answer):
        self.guest_is("approved")
        self.brain.answers["/v1/groups/chat"] = (200, {"reply": "Hello guest", "keep_history": True, **answer})

    def guest_turns(self):
        return [body for _, path, body in self.brain.calls if path == "/v1/groups/chat"]

    def texts(self):
        return [sent[1] for sent in self.route.sent]


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path)
    monkeypatch.setattr(bot_module.arty_bot, "brain_call", made.brain.call)
    monkeypatch.setattr(bot_module.arty_bot, "ask_brain", made.brain.ask)
    monkeypatch.setattr(bot_module.arty_bot, "upload_to_brain", lambda base, key, data, name, mime: f"file-of-{name}")
    return made


def payload(*messages, phone=PHONE):
    value = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": phone}, "messages": list(messages)}
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]}


def text_message(text="hi", sender=OWNER, sent_at=NOW, **more):
    return {"id": "wamid.A", "from": sender, "timestamp": str(sent_at), "type": "text", "text": {"body": text}, **more}


def signed(body, secret=SECRET):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def official(verify=VERIFY):
    return routes.OfficialRoute(TOKEN, PHONE, SECRET, verify, "v1.0", "127.0.0.1", 0)


class Webhook:
    def __init__(self, route=None):
        self.taken, self.is_failing = [], False
        self.server = (route or official()).server(self.take)

    def take(self, messages):
        if self.is_failing:
            raise OSError("disk full")
        self.taken.extend(messages)

    def ask(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=10)
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, response.read().decode()
        finally:
            connection.close()

    def post(self, body, signature, path="/whatsapp"):
        return self.ask("POST", path, body, {} if signature is None else {"X-Hub-Signature-256": signature})[0]


    def handling(self):
        return sum("process_request_thread" in thread.name for thread in threading.enumerate())


@pytest.fixture
def webhook():
    made = Webhook()
    threading.Thread(target=made.server.serve_forever, args=(0.05,), daemon=True).start()
    yield made
    made.server.shutdown()
    made.server.server_close()


@pytest.fixture
def quick_webhook(monkeypatch, request):
    monkeypatch.setattr(routes, "CONNECTION_SECONDS", 0.6)
    monkeypatch.setattr(routes, "MOST_CALLS_AT_ONCE", 2, raising=False)
    return request.getfixturevalue("webhook")


def test_a_signed_message_is_taken(webhook):
    body = json.dumps(payload(text_message("hello"))).encode()
    assert webhook.post(body, signed(body)) == 200
    assert [(message.sender, message.text) for message in webhook.taken] == [(OWNER, "hello")]


def test_the_signature_is_over_the_bytes_as_sent(webhook):
    body = json.dumps(payload(text_message("grüße")), indent=3).encode()
    written_again = json.dumps(json.loads(body)).encode()
    assert webhook.post(body, signed(written_again)) == 401
    assert webhook.post(body, signed(body)) == 200


@pytest.mark.parametrize("signature", [None, "", "sha256=", "sha256=" + "0" * 64, "\u00e9", signed(b"{}", "another-secret")])
def test_a_call_without_a_right_signature_is_turned_away(webhook, signature):
    assert webhook.post(json.dumps(payload(text_message())).encode(), signature) == 401
    assert webhook.taken == []


def test_a_bare_digest_or_an_empty_secret_never_counts_as_signed():
    assert not routes.is_signed(SECRET, b"x", signed(b"x").removeprefix("sha256="))
    assert not routes.is_signed("", b"x", signed(b"x", ""))


def test_only_the_webhook_path_is_answered(webhook):
    body = json.dumps(payload(text_message())).encode()
    assert webhook.post(body, signed(body), "/") == 404
    assert webhook.ask("GET", "/")[0] == 404
    assert webhook.taken == []


def test_a_signed_call_that_is_not_understood_is_refused_or_ignored(webhook):
    assert webhook.post(b"not json", signed(b"not json")) == 400
    for strange in (b"[]", b"null", b'{"entry":[7,{"changes":"x"}]}', json.dumps(payload(7, {"from": 5}, {"id": "a"})).encode()):
        assert webhook.post(strange, signed(strange)) == 200
    assert webhook.taken == []


def test_a_call_that_is_too_big_is_not_read(webhook):
    status, _ = webhook.ask("POST", "/whatsapp", None, {"Content-Length": str(routes.MOST_WEBHOOK_BYTES + 1)})
    assert status == 413


def seconds_until_closed(connection, drip):
    began = time.monotonic()
    connection.settimeout(0.05)
    while time.monotonic() - began < 5:
        try:
            connection.sendall(drip)
            if connection.recv(1) == b"":
                break
        except TimeoutError:
            continue
        except OSError:
            break
    return time.monotonic() - began


@pytest.mark.parametrize("begins, drip", [
    (b"", b""), (b"", b"x"), (b"POST /whatsapp HTTP/1.1\r\nX: ", b"x"),
    (b"POST /whatsapp HTTP/1.1\r\nContent-Length: 100000\r\n\r\n", b"x")])
def test_a_call_that_drips_in_is_closed_in_time_as_a_whole(quick_webhook, begins, drip):
    with socket.create_connection(quick_webhook.server.server_address[:2]) as connection:
        connection.sendall(begins)
        assert 0.3 < seconds_until_closed(connection, drip) < 3


def test_only_so_many_calls_are_taken_at_once_and_places_come_free(quick_webhook):
    address, body = quick_webhook.server.server_address[:2], json.dumps(payload(text_message())).encode()
    waiting = [socket.create_connection(address) for _ in range(2)]
    wait_until(lambda: quick_webhook.handling() == 2)
    with socket.create_connection(address) as one_too_many:
        one_too_many.settimeout(0.25)
        assert one_too_many.recv(1) == b""
    wait_until(lambda: quick_webhook.handling() == 0)
    assert quick_webhook.post(body, signed(body)) == 200
    for connection in waiting:
        connection.close()


class Call:
    def __init__(self):
        self.closed = 0

    def shutdown(self, how):
        return None

    def close(self):
        self.closed += 1


@pytest.fixture
def held_server(monkeypatch):
    server, started = official().server(lambda messages: None), []
    monkeypatch.setattr(server, "process_request_thread", lambda request, address: None)
    monkeypatch.setattr(threading.Thread, "start", lambda thread: started.append(thread))
    yield server, started
    server.server_close()


def test_there_are_32_places_and_a_call_past_them_is_closed(held_server):
    server, started = held_server
    calls = [Call() for _ in range(33)]
    for call in calls:
        server.process_request(call, ("127.0.0.1", 1))
    assert len(started) == 32
    assert [call.closed for call in calls] == [0] * 32 + [1]


def test_a_place_comes_free_when_a_call_could_not_be_started(held_server, monkeypatch):
    server, started = held_server
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", raising(RuntimeError("can't start new thread")))
        for _ in range(40):
            with pytest.raises(RuntimeError):
                server.process_request(Call(), ("127.0.0.1", 1))
    call = Call()
    server.process_request(call, ("127.0.0.1", 1))
    assert len(started) == 1 and call.closed == 0


def test_whatsapp_is_asked_to_send_again_what_could_not_be_kept(webhook):
    body = json.dumps(payload(text_message())).encode()
    webhook.is_failing = True
    assert webhook.post(body, signed(body)) == 500


def test_the_handshake_needs_the_verify_token(webhook):
    asked = "/whatsapp?hub.mode=subscribe&hub.challenge=12345&hub.verify_token="
    assert webhook.ask("GET", asked + VERIFY) == (200, "12345")
    assert webhook.ask("GET", asked + "wrong")[0] == 403
    assert webhook.ask("GET", asked)[0] == 403
    assert webhook.ask("GET", f"/whatsapp?hub.mode=subscribe&hub.challenge=<b>&hub.verify_token={VERIFY}")[0] == 403


@pytest.mark.parametrize("mode", ["hub.mode=unsubscribe&", "hub.mode=&", ""])
def test_the_handshake_is_only_for_subscribing(webhook, mode):
    assert webhook.ask("GET", f"/whatsapp?{mode}hub.challenge=12345&hub.verify_token={VERIFY}")[0] == 403


def test_without_a_verify_token_of_its_own_the_bot_shakes_no_hand():
    made = Webhook(official(verify=""))
    threading.Thread(target=made.server.serve_forever, args=(0.05,), daemon=True).start()
    asked = "/whatsapp?hub.mode=subscribe&hub.challenge=12345"
    statuses = [made.ask("GET", asked + offered)[0] for offered in ("", "&hub.verify_token=", "&hub.verify_token=x")]
    made.server.shutdown()
    made.server.server_close()
    assert statuses == [403] * 3


@pytest.mark.parametrize("sender", ["", "12345", "1" * 21, f"+{OWNER}", f"{OWNER}\n", "49155500a0001", "whatsapp:4915550000001", None, 4915550000001])
def test_a_message_from_an_odd_sender_is_left_out(sender):
    assert routes.messages_in(payload(text_message(sender=sender)), PHONE) == []


def test_a_message_forwarded_many_times_is_someone_elses_words():
    message, = routes.messages_in(payload(text_message(context={"frequently_forwarded": True})), PHONE)
    assert message.is_passed_on


def test_messages_for_another_number_groups_and_reactions_are_left_out():
    assert len(routes.messages_in(payload(text_message()), PHONE)) == 1
    assert routes.messages_in(payload(text_message(), phone="999"), PHONE) == []
    assert routes.messages_in(payload(text_message(group_id="g1")), PHONE) == []
    assert routes.messages_in(payload({**text_message(), "type": "reaction"}), PHONE) == []


def test_buttons_forwards_and_files_are_read():
    press = {**text_message(), "type": "interactive", "text": None,
             "interactive": {"type": "button_reply", "button_reply": {"id": BUTTONS[0][0], "title": "Allow"}}}
    picture = {**text_message(), "type": "image", "text": None, "image": {"id": "55", "mime_type": "image/png; x=y", "caption": "look"}}
    place = {**text_message(), "type": "location", "text": None, "location": {"latitude": 1}}
    pressed, seen, unread, passed_on = routes.messages_in(payload(press, picture, place, text_message(context={"forwarded": True})), PHONE)
    assert pressed.pressed == BUTTONS[0][0]
    assert (seen.text, seen.attachment) == ("look", routes.Attachment("55", "photo.jpg", "image/png"))
    assert not unread.is_readable
    assert passed_on.is_passed_on and not seen.is_passed_on


class Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return None

    def read(self, most=-1):
        return self.data[:most] if most >= 0 else self.data

    def close(self):
        return None


class FakeGraph:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def open(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def refused(code):
    return urllib.error.HTTPError("https://graph.facebook.com", 400, "no", {}, Reply(json.dumps({"error": {"code": code}}).encode()))


def test_text_and_buttons_go_to_whatsapp_with_the_token(monkeypatch):
    graph = FakeGraph(Reply(b"{}"), Reply(b"{}"))
    monkeypatch.setattr(routes, "opener", graph)
    official().send_text(OWNER, "hello")
    official().send_buttons(OWNER, "ok?", BUTTONS)
    text, buttons = (json.loads(request.data) for request in graph.requests)
    assert graph.requests[0].full_url == f"https://graph.facebook.com/v1.0/{PHONE}/messages"
    assert graph.requests[0].get_header("Authorization") == f"Bearer {TOKEN}"
    assert (text["to"], text["text"]["body"]) == (OWNER, "hello")
    assert [button["reply"]["id"] for button in buttons["interactive"]["action"]["buttons"]] == [button_id for button_id, _ in BUTTONS]


def test_the_id_of_a_sent_text_is_known(monkeypatch):
    answers = (b'{"messages": [{"id": "wamid.B"}]}', b"{}", b"[]", b"no", b'{"messages": [{"id": 5}]}')
    monkeypatch.setattr(routes, "opener", FakeGraph(*map(Reply, answers)))
    assert [official().send_text(OWNER, "hello") for _ in answers] == ["wamid.B", "", "", "", ""]


def test_what_a_message_answers_is_read():
    found = [message.replies_to for more in ({}, {"context": {"from": PHONE, "id": "wamid.B"}}, {"context": {"id": 5}})
             for message in routes.messages_in(payload(text_message(**more)), PHONE)]
    assert found == ["", "wamid.B", ""]


def test_the_brain_is_told_when_an_answer_is_not_to_artys_last_message(world, monkeypatch):
    sent_ids = iter(("wamid.first", "wamid.second", "wamid.third", "wamid.fourth", "wamid.fifth"))
    monkeypatch.setattr(world.route, "send_text", lambda to, text: next(sent_ids))
    monkeypatch.setattr(world.route, "shown_at", lambda message_id: NOW)
    for replies_to in ("", "wamid.first", "wamid.first", "", "wamid.second"):
        world.now += 1
        world.send(OWNER, "yes", replies_to=replies_to)
    assert [messages[-1].get("answers_another", False) for messages in world.brain.asked] == [False, False, True, False, True]


def test_a_made_file_is_uploaded_and_then_sent(monkeypatch):
    graph = FakeGraph(Reply(b'{"id": "77"}'), Reply(b"{}"))
    monkeypatch.setattr(routes, "opener", graph)
    official().send_file(OWNER, "notes.pdf", b"made file")
    upload, message = graph.requests
    assert upload.full_url.endswith(f"/{PHONE}/media") and b"made file" in upload.data
    assert json.loads(message.data)["document"] == {"id": "77", "filename": "notes.pdf"}


def test_a_closed_window_is_told_apart_from_other_refusals(monkeypatch):
    monkeypatch.setattr(routes, "opener", FakeGraph(refused(131047), refused(100), http.client.IncompleteRead(b"")))
    with pytest.raises(routes.WindowClosed):
        official().send_text(OWNER, "x")
    for _ in range(2):
        with pytest.raises(routes.RouteError) as raised:
            official().send_text(OWNER, "x")
        assert not isinstance(raised.value, routes.WindowClosed)


@pytest.mark.parametrize("address", ["http://lookaside.fbsbx.com/x", "https://evil.test/x", "https://evilfbsbx.com/x",
                                     "https://lookaside.fbsbx.com@evil.test/x", "https://lookaside.fbsbx.com:8443/x", "https://[x", None])
def test_the_token_never_follows_a_file_to_another_address(monkeypatch, address):
    graph = FakeGraph(Reply(json.dumps({"url": address}).encode()), Reply(b"data"))
    monkeypatch.setattr(routes, "opener", graph)
    with pytest.raises(routes.RouteError):
        official().download(PICTURE)
    assert len(graph.requests) == 1


def test_a_file_is_fetched_from_whatsapp_and_has_a_size_limit(monkeypatch):
    place = Reply(b'{"url": "https://lookaside.fbsbx.com/x"}')
    monkeypatch.setattr(routes, "opener", FakeGraph(place, Reply(b"data"), place, Reply(b"12345")))
    assert official().download(PICTURE) == b"data"
    monkeypatch.setattr(routes, "MOST_FILE_BYTES", 4)
    with pytest.raises(routes.RouteError, match="too big"):
        official().download(PICTURE)


def test_redirects_are_not_followed():
    visited = []

    class Redirecting(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            visited.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *arguments):
            return None

    with http.server.HTTPServer(("127.0.0.1", 0), Redirecting) as server:
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        with pytest.raises(routes.RouteError):
            official().call(f"http://127.0.0.1:{server.server_address[1]}/first")
        server.shutdown()
    assert visited == ["/first"]


def test_a_repeated_message_is_handled_once_even_after_a_restart(world):
    world.send(OWNER, "hi", "wamid.same")
    world.send(OWNER, "hi", "wamid.same")
    world.restart()
    world.send(OWNER, "hi", "wamid.same")
    assert len(world.brain.asked) == 1


@pytest.mark.parametrize("age, taken", [(0, 1), (routes.DAY_SECONDS - 1, 1), (routes.DAY_SECONDS, 0), (-300, 1), (-301, 0)])
def test_old_and_future_messages_are_left_out(world, age, taken):
    world.send(OWNER, "hi", sent_at=NOW - age)
    assert len(world.brain.asked) == taken


def test_a_message_that_could_not_be_noted_is_handled_when_it_comes_again(world, monkeypatch):
    message = routes.Incoming("wamid.1", OWNER, NOW, "hi")
    with monkeypatch.context() as patch:
        patch.setattr(bot_module.arty_bot, "save_json", raising(OSError("full")))
        with pytest.raises(OSError):
            world.bot.take([message])
    world.bot.take([message])
    world.work()
    assert len(world.brain.asked) == 1


def test_seen_ids_are_dropped_once_they_are_too_old_to_come_back(world):
    world.send(OWNER, "hi", "wamid.old")
    world.now += routes.DAY_SECONDS
    world.send(OWNER, "hi", "wamid.new")
    assert list(json.loads((world.folder / "seen-messages.json").read_text())["times"]) == ["wamid.new"]


def test_a_stranger_gets_one_code_and_their_words_go_nowhere(world, caplog):
    caplog.set_level(logging.DEBUG)
    world.guest_is("waiting", code="ABCD-EFGH", lasts_seconds=3600)
    world.send(STRANGER, "my secret words")
    world.guest_is("waiting")
    world.send(STRANGER, "more secret words")
    assert len(world.route.sent) == 1 and world.route.sent[0][0] == STRANGER
    assert "ABCD-EFGH" in world.texts()[0] and "60 minutes" in world.texts()[0]
    assert world.brain.asked == [] and set(world.brain.paths()) == {"/v1/guests/ask"}
    assert "secret" not in json.dumps(world.brain.calls) + "".join(path.read_text() for path in world.folder.iterdir()) + caplog.text
    assert world.route.typing_for == [] and world.bot.guest_histories == {}


def test_the_pairing_text_says_nothing_about_the_owner(world):
    world.guest_is("waiting", code="ABCD-EFGH", lasts_seconds=3600)
    world.send(STRANGER, "hi")
    assert OWNER not in world.texts()[0] and "Arty" not in world.texts()[0]


@pytest.mark.parametrize("state", ["denied", "limited", "waiting"])
def test_nothing_is_said_without_a_new_code(world, state):
    world.guest_is(state)
    world.send(STRANGER, "hi")
    assert world.route.sent == [] and world.brain.paths() == ["/v1/guests/ask"]


@pytest.mark.parametrize("answer", [OSError("down"), (500, {}), (200, {})])
def test_a_stranger_hears_nothing_when_the_brain_cannot_say_who_they_are(world, answer):
    world.brain.answers["/v1/guests/ask"] = answer
    world.send(STRANGER, "hi")
    assert world.route.sent == [] and world.brain.paths() == ["/v1/guests/ask"]


def test_a_strangers_file_is_never_fetched(world):
    world.guest_is("waiting")
    world.send(STRANGER, attachment=PICTURE)
    assert world.route.downloads == [] and world.brain.paths() == ["/v1/guests/ask"]


def test_an_approved_guest_has_the_guest_turn_and_not_the_owners(world):
    world.approve()
    world.send(STRANGER, "hello")
    world.send(STRANGER, "again", is_passed_on=True)
    first, second = world.guest_turns()
    assert world.brain.asked == [] and world.texts() == ["Hello guest", "Hello guest"]
    assert (first["client"], first["group"], first["speaker"]) == ("whatsapp", f"whatsapp:{STRANGER}", {"id": f"whatsapp:{STRANGER}"})
    assert (first["own_words"], second["own_words"]) == (True, False)
    assert [message["content"] for message in second["messages"][1:]] == ["hello", "Hello guest", "again"]


def test_a_guests_history_ends_when_the_brain_says_so_or_the_guest_is_removed(world):
    world.approve(keep_history=False)
    world.send(STRANGER, "one")
    world.approve()
    world.send(STRANGER, "two")
    world.guest_is("denied")
    world.send(STRANGER, "three")
    world.approve()
    world.send(STRANGER, "four")
    assert [len(turn["messages"]) for turn in world.guest_turns()] == [2, 2, 2]


def test_a_guest_the_owner_removes_starts_with_no_history(world):
    world.approve()
    world.send(STRANGER, "one")
    world.brain.answers["/v1/guests/remove"] = (200, {"removed": True})
    world.send(OWNER, f"/guests remove {STRANGER}")
    world.send(STRANGER, "two")
    assert [message["content"] for message in world.guest_turns()[1]["messages"][1:]] == ["two"]


def test_a_history_dropped_in_mid_turn_does_not_come_back(world, monkeypatch):
    world.approve()
    world.send(STRANGER, "one")

    def removed_meanwhile(*parts, **more):
        if parts[3] == "/v1/groups/chat":
            world.bot.guests_answer("remove", STRANGER)
        return world.brain.call(*parts, **more)
    with monkeypatch.context() as patch:
        patch.setattr(bot_module.arty_bot, "brain_call", removed_meanwhile)
        world.send(STRANGER, "two")
    assert STRANGER not in world.bot.guest_histories
    world.send(STRANGER, "three")
    assert [message["content"] for message in world.guest_turns()[-1]["messages"][1:]] == ["three"]


def test_a_guest_who_is_removed_in_mid_turn_hears_nothing(world):
    world.approve()
    world.brain.answers["/v1/groups/chat"] = (409, {})
    world.send(STRANGER, "hello")
    assert len(world.guest_turns()) == 1 and world.route.sent == [] and STRANGER not in world.bot.guest_histories


def test_guests_send_text_only(world):
    world.approve()
    world.send(STRANGER, "look", attachment=PICTURE)
    world.send(STRANGER, is_readable=False)
    assert world.texts() == [bot_module.GUESTS_SEND_TEXT] * 2 and world.guest_turns() == [] and world.route.downloads == []


@pytest.mark.parametrize("state", ["approved", "waiting"])
def test_a_button_pressed_by_anyone_else_answers_no_card(world, state):
    world.guest_is(state)
    world.send(STRANGER, pressed=BUTTONS[0][0])
    assert world.brain.paths() == ["/v1/guests/ask"]


@pytest.mark.parametrize("text", ["/new", "/guests", "/guests remove 4915550008888", "/guests code 4915550008888"])
def test_the_owners_commands_are_only_for_the_owner(world, text):
    world.guest_is("waiting")
    world.send(STRANGER, text)
    assert world.brain.paths() == ["/v1/guests/ask"] and world.route.sent == []


@pytest.mark.parametrize("sender", ["9915550000001", "50000001", f"1{OWNER}", OWNER[2:]])
def test_a_number_that_only_ends_like_the_owners_is_a_stranger(world, sender):
    world.guest_is("waiting")
    world.send(sender, "/guests")
    assert world.brain.paths() == ["/v1/guests/ask"] and world.route.sent == []
    assert world.bot.seen.owner_wrote == 0 and world.bot.last_heard == {OWNER: 0}


def test_a_flood_from_others_does_not_reach_the_owners_line(world):
    messages = [routes.Incoming(f"wamid.{number}", STRANGER, NOW, "hi") for number in range(bot_module.MOST_WAITING_FROM_OTHERS + 5)]
    world.bot.take([*messages, routes.Incoming("wamid.owner", OWNER, NOW, "hi")])
    assert (world.bot.from_others.qsize(), world.bot.from_owner.qsize()) == (bot_module.MOST_WAITING_FROM_OTHERS, 1)


def test_the_owner_chats_with_history_and_can_start_afresh(world):
    for text in ("one", "two", "/new", "three"):
        world.send(OWNER, text)
    assert [[message["content"] for message in asked[1:]] for asked in world.brain.asked] == [
        ["one"], ["one", "Hello owner", "two"], ["three"]]
    assert world.texts() == ["Hello owner", "Hello owner", bot_module.FRESH_START, "Hello owner"]


def test_a_forward_is_marked_as_someone_elses_words(world):
    world.send(OWNER, "forwarded", is_passed_on=True)
    world.send(OWNER, "mine")
    first, second = world.brain.asked
    assert bot_module.OTHER_PERSON_NOTE in first[0]["content"] and bot_module.OTHER_PERSON_NOTE not in second[0]["content"]
    assert second[1][bot_module.arty_bot.PASSED_ON_FIELD] is True


@pytest.mark.parametrize("text", ["/new", "/guests", f"/guests remove {STRANGER}", f"/guests code {STRANGER}"])
def test_a_forwarded_command_is_not_carried_out(world, text):
    world.send(OWNER, "one")
    world.send(OWNER, text, is_passed_on=True)
    assert world.brain.paths() == [] and world.texts() == ["Hello owner"] * 2
    assert [message["content"] for message in world.brain.asked[1][1:]] == ["one", "Hello owner", text]
    assert bot_module.OTHER_PERSON_NOTE in world.brain.asked[1][0]["content"]


def test_the_vouch_reaches_the_brain_only_for_what_the_owner_typed(world):
    world.send(OWNER, "yes")
    world.send(OWNER, "yes", is_vouched_for=False)
    world.send(OWNER, "yes", is_passed_on=True)
    assert ["own_words" in asked[-1] for asked in world.brain.asked] == [True, False, False]


@pytest.mark.parametrize("text, more", [("/new", {"is_vouched_for": False}), ("/guests", {"is_vouched_for": False}), ("> /new", {}), (">>> hello\n/new", {})])
def test_a_command_nobody_vouched_for_or_only_quoted_is_not_carried_out(world, text, more):
    world.send(OWNER, "one")
    world.send(OWNER, text, **more)
    assert world.brain.paths() == [] and world.texts() == ["Hello owner"] * 2


@pytest.mark.parametrize("more, is_vouched_for", [
    ({}, True), ({"context": {"from": OWNER, "id": "wamid.B"}}, True), ({"context": {"made_up_later": True}}, False),
    ({"type": "made_up_later"}, False), ({"type": "image", "image": {"id": "5"}}, True),
    ({"type": "image", "image": {"id": "5", "caption": "yes"}}, True),
    ({"type": "image", "image": {"id": "5", "caption": "yes"}, "context": {"forwarded": True}}, False)])
def test_only_what_the_official_route_knows_is_vouched_for(more, is_vouched_for):
    message, = routes.messages_in(payload({**text_message("" if "image" in more else "yes"), **more}), PHONE)
    assert message.is_typed_by_the_sender() is is_vouched_for


@pytest.mark.parametrize("kind, found, more, is_recorded", [
    ("audio", {"voice": True}, {}, True), ("audio", {"voice": False}, {}, False), ("audio", {}, {}, False), ("image", {"voice": True}, {}, False),
    ("audio", {"voice": True}, {"context": {"forwarded": True}}, False)])
def test_only_a_voice_note_of_the_owner_reaches_the_brain_as_theirs(world, kind, found, more, is_recorded):
    message, = routes.messages_in(payload({**text_message(""), "type": kind, kind: {"id": "5", **found}, **more}), PHONE)
    [text, part] = world.bot.content_of(message)
    assert part.get("own_words", False) is is_recorded and text["text"] == bot_module.arty_bot.NO_WORDS


def test_a_command_beside_a_quote_is_carried_out(world):
    world.send(OWNER, "> hello\n/new")
    assert world.texts() == [bot_module.FRESH_START]


def test_an_adapter_that_vouches_for_nothing_gets_no_command_and_no_press():
    assert not routes.Incoming("wamid.1", OWNER, NOW, "yes").is_typed_by_the_sender()


def test_a_button_nobody_vouched_for_answers_no_card(world):
    world.send(OWNER, pressed=BUTTONS[0][0], is_vouched_for=False)
    assert world.brain.calls == [] and world.route.sent == []


def test_a_forwarded_button_answers_no_card(world):
    world.send(OWNER, pressed=BUTTONS[0][0], is_passed_on=True)
    assert world.brain.calls == [] and world.route.sent == []


def test_the_owners_files_go_to_the_brain(world):
    world.send(OWNER, "what is this", attachment=PICTURE)
    text, file = world.brain.asked[0][1]["content"]
    assert (text["text"], file["file"]["file_id"]) == ("what is this", "file-of-a.jpg")


def test_what_cannot_be_read_is_said_plainly(world):
    world.send(OWNER, is_readable=False)
    assert world.texts() == [bot_module.CANNOT_READ] and world.brain.asked == []


def test_long_answers_are_cut_to_what_whatsapp_takes(world):
    world.send(OWNER, "/new")
    world.bot.say(OWNER, "x" * (bot_module.TEXT_LIMIT + 1))
    assert [len(text) for text in world.texts()[1:]] == [bot_module.TEXT_LIMIT, 1]


def test_the_owner_sees_and_removes_guests(world):
    world.brain.answers["/v1/guests"] = (200, {"guests": [{"person": f"whatsapp:{STRANGER}", "state": "approved", "asked": NOW}]})
    world.brain.answers["/v1/guests/remove"] = (200, {"removed": True})
    world.send(OWNER, "/guests")
    world.send(OWNER, "/guests remove +49 155 5000 7777")
    assert f"{STRANGER}: approved" in world.texts()[0] and world.texts()[1] == bot_module.GUEST_REMOVED
    assert world.brain.calls[-1] == ("POST", "/v1/guests/remove", {"client": "whatsapp", "person": f"whatsapp:{STRANGER}"})
    assert world.brain.asked == []


@pytest.mark.parametrize("answer, said", [
    ((200, {"state": "expected", "lasts_seconds": 86400}), "within 24 hours"), ((200, {"state": "approved"}), "a guest already"),
    ((200, {"state": "waiting"}), "has a code already"), ((500, {}), "couldn't look after")])
def test_the_owner_can_have_a_code_made_for_a_number(world, answer, said):
    world.brain.answers["/v1/guests/expect"] = answer
    world.send(OWNER, "/guests code +49 155 5000 7777")
    assert world.brain.calls == [("POST", "/v1/guests/expect", {"client": "whatsapp", "person": f"whatsapp:{STRANGER}"})]
    assert said in world.texts()[0] and world.brain.asked == []


@pytest.mark.parametrize("typed", ["+49 (0)155 5000 7777", "0049 155 50007777", "0049 (0) 155-5000-7777", "+4915550007777", "(+49) 155 5000 7777"])
@pytest.mark.parametrize("action", ["code", "remove"])
def test_every_way_to_write_a_full_number_means_the_same_person(world, action, typed):
    world.send(OWNER, f"/guests {action} {typed}")
    assert [body["person"] for _, _, body in world.brain.calls] == [f"whatsapp:{STRANGER}"]


@pytest.mark.parametrize("typed", ["+49 0155 50007777", "0049 0155 50007777", "+44 07700 900123", "+353 085 0123456", "+1 0555 0100123"])
@pytest.mark.parametrize("action", ["code", "remove"])
def test_a_zero_after_the_country_code_is_refused_and_explained(world, action, typed):
    world.send(OWNER, f"/guests {action} {typed}")
    assert world.brain.calls == [] and world.texts() == [bot_module.ZERO_IN_NUMBER]


@pytest.mark.parametrize("typed", ["+39 06 555 0100", "+225 01 02 03 04 05", "+229 01 02 03 04 05", "+242 06 555 0100", "+378 0549 555010"])
def test_a_zero_that_belongs_to_the_number_is_kept(world, typed):
    world.send(OWNER, f"/guests code {typed}")
    assert [body["person"] for _, _, body in world.brain.calls] == [f"whatsapp:{bot_module.digits_of(typed)}"]


@pytest.mark.parametrize("typed", ["0155 5000 7777", "(0)155 5000 7777", "155 5000 7777", STRANGER, "+0155 5000 7777", "+0049 155 50007777",
                                   "+49 155", "+49 155 5000 7777 0000", "49+155 5000 7777"])
def test_no_code_is_promised_for_a_number_without_a_clear_country_code(world, typed):
    world.send(OWNER, f"/guests code {typed}")
    assert world.brain.calls == [] and world.texts() == [bot_module.NUMBER_UNCLEAR]


@pytest.mark.parametrize("command", ["/guests CODE", "/GUESTS Code", "/guests code"])
def test_the_command_for_a_code_is_read_in_any_case(world, command):
    world.send(OWNER, f"{command} +{STRANGER}")
    assert world.brain.paths() == ["/v1/guests/expect"]


def test_a_guest_is_removed_by_the_number_as_the_list_shows_it(world):
    world.send(OWNER, f"/guests remove {STRANGER}")
    assert [body["person"] for _, _, body in world.brain.calls] == [f"whatsapp:{STRANGER}"]


def test_a_card_comes_with_buttons_and_is_answered_from_here(world):
    world.send(OWNER, "hi")
    world.cards(CARD)
    assert world.route.sent[-1][0] == OWNER and world.route.sent[-1][2] == BUTTONS
    world.brain.answers[f"/v1/allow-cards/{CARD['id']}/allow"] = (200, {"card": {**CARD, "state": "allowed"}, "message": "Allowed."})
    world.send(OWNER, pressed=BUTTONS[0][0])
    assert world.brain.calls[-1] == ("POST", f"/v1/allow-cards/{CARD['id']}/allow", {"via": "whatsapp"})
    assert world.texts()[-1] == "Task #7: Allowed."
    count = len(world.route.sent)
    world.cards({**CARD, "state": "allowed", "answered_by": "WhatsApp", "line": "Allowed by WhatsApp"}, last=2)
    assert len(world.route.sent) == count


@pytest.mark.parametrize("change", [{"kind": "chat"}, {"kind": None}, {"id": "0123456789ABCDEF"}, {"id": "0123456789abcde"},
                                    {"id": "0123456789abcdef0"}, {"id": "0123456789abcde:"}, {"id": 7}, {"id": None}])
def test_chat_cards_and_odd_ids_are_never_sent(world, change):
    world.send(OWNER, "hi")
    world.cards({**CARD, **change})
    assert len(world.route.sent) == 1 and world.bot.cards.held == {}


def test_a_card_answered_elsewhere_is_closed_here(world):
    world.send(OWNER, "hi")
    world.cards(CARD)
    world.cards({**CARD, "state": "denied", "answered_by": "Phone", "line": "Denied by Phone"}, last=2)
    assert world.texts()[-1] == "Task #7: Denied by Phone"


def test_a_card_is_sent_once_also_after_a_restart(world):
    world.send(OWNER, "hi")
    world.cards(CARD)
    world.restart()
    world.cards(CARD)
    assert sum(len(sent) == 3 for sent in world.route.sent) == 1


def test_a_long_card_is_shown_whole_before_its_buttons(world):
    world.send(OWNER, "hi")
    long_text = "word " * 400
    world.cards({**CARD, "text": long_text})
    full, asks = world.route.sent[-2:]
    assert long_text in full[1] and asks[1] == bot_module.CARD_ASKS.format(task=7) and asks[2] == BUTTONS


@pytest.mark.parametrize("short", ["What it may do.", ""])
def test_a_card_that_has_to_be_cut_says_so_and_offers_no_allow(world, short):
    world.send(OWNER, "hi")
    before = len(world.route.sent)
    world.cards({**CARD, "text": "words of the plugin " * 300, "short": short})
    sent = world.route.sent[before:]
    assert bot_module.arty_bot.CARD_OPEN_THE_APP in sent[0][1]
    assert (short or bot_module.arty_bot.CARD_CUT_MARK) in sent[0][1]
    assert sent[-1][2] == BUTTONS[1:]
    assert short or sent[-1][1] == bot_module.CARD_ASKS_WHEN_CUT.format(task=7)


def test_the_text_of_a_long_card_is_not_repeated_when_only_its_buttons_failed(world, monkeypatch):
    world.send(OWNER, "hi")
    with monkeypatch.context() as patch:
        patch.setattr(world.route, "send_buttons", raising(routes.RouteError("down")))
        world.cards({**CARD, "text": "word " * 400})
        world.cards()
    world.cards()
    assert [len(sent) for sent in world.route.sent] == [2, 2, 3]


def refusing_buttons_for(route, task):
    send_buttons = route.send_buttons

    def send(to, text, buttons):
        if f"task #{task}" in text:
            raise routes.MessageRefused("refused")
        send_buttons(to, text, buttons)
    return send


def test_a_card_that_whatsapp_keeps_refusing_is_set_aside_and_told_once(world, monkeypatch):
    world.send(OWNER, "hi")
    count, later = len(world.route.sent), {**CARD, "id": "f" * 16, "task_id": 8}
    monkeypatch.setattr(world.route, "send_buttons", refusing_buttons_for(world.route, 7))
    world.cards(CARD, later)
    world.restart()
    for _ in range(bot_module.MOST_CARD_TRIES - 2):
        world.cards()
    assert len(world.route.sent) == count
    world.cards()
    refused, sent = world.route.sent[count:]
    assert refused == (OWNER, bot_module.CARD_REFUSED.format(task=7)) and "task #8" in sent[1] and len(sent) == 3
    world.restart()
    world.cards(CARD, later)
    assert len(world.route.sent) == count + 2


def test_no_card_is_set_aside_while_whatsapp_takes_nothing_at_all(world):
    world.send(OWNER, "hi")
    world.route.fails = [routes.RouteError("down")] * 20
    for _ in range(bot_module.MOST_CARD_TRIES + 3):
        world.cards(CARD)
    world.route.fails = []
    world.cards()
    assert world.route.sent[-1][2] == BUTTONS and len(world.route.sent) == 2


def test_a_card_is_given_up_at_the_third_refusal(world, monkeypatch):
    world.send(OWNER, "hi")
    monkeypatch.setattr(world.route, "send_buttons", raising(routes.MessageRefused("refused")))
    said = []
    for _ in range(4):
        world.cards(CARD)
        said.append(len(world.route.sent) - 1)
    assert said == [0, 0, 1, 1] and world.texts()[-1] == bot_module.CARD_REFUSED.format(task=7)


def test_a_closed_window_counts_as_no_refusal_of_a_card(world):
    world.send(OWNER, "hi")
    for _ in range(4):
        world.route.fails = [routes.WindowClosed("closed")]
        world.cards(CARD)
        world.bot.last_heard[OWNER] = NOW
        world.bot.cards.held[CARD["id"]]["is_late"] = False
    for _ in range(2):
        world.route.fails = [routes.MessageRefused("refused")]
        world.cards()
    world.cards()
    assert world.route.sent[-1][2] == BUTTONS and len(world.route.sent) == 2


def test_an_outage_counts_as_no_refusal_of_a_card(world):
    world.send(OWNER, "hi")
    world.route.fails = [routes.RouteError("down"), OSError("no route"), TimeoutError("slow")] * 2
    for _ in range(6):
        world.cards(CARD)
    for _ in range(2):
        world.route.fails = [routes.MessageRefused("refused")]
        world.cards()
    assert len(world.route.sent) == 1
    world.cards()
    assert world.route.sent[-1][2] == BUTTONS and len(world.route.sent) == 2


@pytest.mark.parametrize("status, code, is_refused", [
    (400, 100, True), (400, 131009, True), (404, 131026, True), (400, None, False), (401, 190, False), (400, 190, False), (403, 131009, False),
    (429, 130429, False), (400, 131056, False), (500, 131000, False), (503, None, False), (502, 100, False),
    (400, 131042, False), (400, 133010, False), (400, 999999, False)])
def test_only_a_refusal_of_the_message_itself_is_one(monkeypatch, status, code, is_refused):
    error = urllib.error.HTTPError("https://graph.facebook.com", status, "no", {}, Reply(json.dumps({"error": {"code": code}}).encode()))
    monkeypatch.setattr(routes, "opener", FakeGraph(error))
    with pytest.raises(routes.RouteError) as raised:
        official().send_text(OWNER, "x")
    assert isinstance(raised.value, routes.MessageRefused) is is_refused


def test_a_number_that_may_not_send_is_no_refusal_of_the_message(monkeypatch):
    told = {"error": {"code": 100, "error_subcode": routes.NO_SUCH_SENDER}}
    monkeypatch.setattr(routes, "opener", FakeGraph(urllib.error.HTTPError("https://graph.facebook.com", 400, "no", {}, Reply(json.dumps(told).encode()))))
    with pytest.raises(routes.RouteError) as raised:
        official().send_text(OWNER, "x")
    assert not isinstance(raised.value, routes.MessageRefused)


def test_outside_the_24_hours_a_card_waits_and_says_why(world):
    world.send(OWNER, "hi")
    world.now += routes.DAY_SECONDS
    count = len(world.route.sent)
    world.cards(CARD, {**CARD, "id": "f" * 16, "task_id": 8})
    world.cards({**CARD, "id": "f" * 16, "state": "expired", "line": "Expired"}, last=2)
    assert len(world.route.sent) == count
    world.restart()
    world.send(OWNER, "back")
    why, card, answer = world.route.sent[count:]
    assert "24 hours" in why[1] and why[1].endswith(": 1")
    assert card[2] == BUTTONS and answer[1] == "Hello owner"


def test_whatsapp_saying_the_window_is_closed_counts_too(world):
    world.send(OWNER, "hi")
    world.route.fails = [routes.WindowClosed("closed")]
    world.cards(CARD)
    count = len(world.route.sent)
    world.cards()
    assert len(world.route.sent) == count
    world.send(OWNER, "back")
    assert "24 hours" in world.route.sent[count][1]


def test_a_restart_within_the_24_hours_still_sends_cards_at_once(world):
    world.send(OWNER, "hi")
    world.restart()
    world.cards(CARD)
    assert world.route.sent[-1][2] == BUTTONS


def test_logs_hold_no_words_and_no_whole_numbers(world, caplog):
    caplog.set_level(logging.DEBUG)
    world.approve()
    world.route.fails = [routes.RouteError("down")]
    world.send(STRANGER, "private words")
    assert "...7777" in caplog.text and STRANGER not in caplog.text and "private words" not in caplog.text


def test_the_line_about_a_closed_window_holds_no_whole_number(world, caplog):
    world.approve()
    world.route.fails = [routes.WindowClosed("closed")]
    world.send(STRANGER, "hi")
    assert "couldn't answer ...7777: closed" in caplog.text and STRANGER not in caplog.text


def answers(*typed):
    left = list(typed)
    return lambda question: left.pop(0)


def test_setup_writes_the_official_route_and_keeps_the_rest(tmp_path):
    path, told = tmp_path / "config.env", []
    path.write_text("ARTY_API_KEY=k\nWHATSAPP_ROUTE=linked\n")
    assert setup.run(path, answers("1"), told.append) == "official"
    assert path.read_text().splitlines() == ["ARTY_API_KEY=k", "WHATSAPP_ROUTE=official", "WHATSAPP_LINKED_RISK_ACCEPTED="]
    assert "24 hours" in told[0] and "terms" in told[0]


@pytest.mark.parametrize("typed", [("2", "no"), ("2", ""), ("2", "y"), ("3",), ("",)])
def test_the_linked_route_needs_a_typed_yes(tmp_path, typed):
    told = []
    assert setup.run(tmp_path / "config.env", answers(*typed), told.append) == ""
    assert list(tmp_path.iterdir()) == [] and told == [setup.NOTHING_CHANGED]


def test_the_linked_route_warns_of_a_ban_and_takes_yes(tmp_path):
    asked, typed = [], answers("2", "yes")
    assert setup.run(tmp_path / "config.env", lambda question: asked.append(question) or typed(question), lambda text: None) == "linked"
    assert "against WhatsApp's terms" in asked[1] and "ban your number" in asked[1]
    assert "WHATSAPP_LINKED_RISK_ACCEPTED=yes" in (tmp_path / "config.env").read_text()


LINKED = {"WHATSAPP_ROUTE": "linked", "WHATSAPP_LINKED_RISK_ACCEPTED": "yes", "WHATSAPP_OWNER_NUMBER": OWNER, "ARTY_API_KEY": "k"}
OFFICIAL = {"WHATSAPP_ROUTE": "official", "WHATSAPP_OWNER_NUMBER": f"+{OWNER}", "ARTY_API_KEY": "k", "WHATSAPP_TOKEN": TOKEN,
            "WHATSAPP_PHONE_NUMBER_ID": PHONE, "WHATSAPP_APP_SECRET": SECRET, "WHATSAPP_VERIFY_TOKEN": VERIFY}


@pytest.mark.parametrize("settings, said", [
    ({}, "not set up"), ({"WHATSAPP_ROUTE": "other"}, "not set up"), ({**LINKED, "WHATSAPP_LINKED_RISK_ACCEPTED": ""}, "your yes"),
    (LINKED, "linked_route.py"), *(({**OFFICIAL, name: ""}, name) for name in OFFICIAL if name != "WHATSAPP_ROUTE"),
    ({**OFFICIAL, "WHATSAPP_OWNER_NUMBER": "me"}, "digits only"), ({**OFFICIAL, "WHATSAPP_LISTEN_PORT": "x"}, "WHATSAPP_LISTEN_PORT")])
def test_nothing_starts_until_it_is_set_up(tmp_path, monkeypatch, capsys, settings, said):
    for name in {*OFFICIAL, *LINKED, "WHATSAPP_LISTEN_PORT"}:
        monkeypatch.delenv(name, raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(bot_module, "HERE", tmp_path)
    monkeypatch.setattr(bot_module, "Bot", lambda *parts: pytest.fail("the bot was started"))
    bot_module.main([])
    assert said in capsys.readouterr().out


def test_a_finished_setup_starts_the_official_route_on_this_computer_only():
    assert bot_module.why_not_ready(OFFICIAL) == ""
    route = bot_module.chosen_route(OFFICIAL)
    assert isinstance(route, routes.OfficialRoute) and route.address == ("127.0.0.1", 8092)
    assert bot_module.owner_number(OFFICIAL) == OWNER


def test_the_linked_route_needs_its_adapter_beside_the_bot(tmp_path):
    with pytest.raises(routes.NoAdapter):
        bot_module.chosen_route(LINKED, tmp_path)


def test_a_linked_number_that_is_the_owners_own_starts_nothing():
    assert bot_module.why_not_ready({**LINKED, "WHATSAPP_LINKED_NUMBER": STRANGER}) == ""
    assert "Link a spare one" in bot_module.why_not_ready({**LINKED, "WHATSAPP_LINKED_NUMBER": OWNER})


ADAPTER = """from whatsapp_routes import Route


class Mine(Route):
    run = send_text = send_buttons = send_file = download = lambda self, *parts: None


def make_route(folder):
    return Mine()
"""


def test_the_linked_route_uses_the_owners_own_adapter(tmp_path):
    adapter = tmp_path / "linked_route.py"
    adapter.write_text("def make_route(folder):\n    return 'not a route'\n")
    with pytest.raises(routes.NoAdapter):
        bot_module.chosen_route(LINKED, tmp_path)
    adapter.write_text(ADAPTER)
    assert bot_module.chosen_route(LINKED, tmp_path).window_seconds is None


def wait_until(is_done):
    ends = time.monotonic() + 10
    while not is_done():
        assert time.monotonic() < ends
        time.sleep(0.01)


def test_a_signed_message_is_answered_from_end_to_end(tmp_path, monkeypatch):
    graph, brain, route, servers = FakeGraph(*[Reply(b"{}")] * 20), FakeBrain(), official(), []
    make_server = route.server
    monkeypatch.setattr(routes, "opener", graph)
    monkeypatch.setattr(bot_module.arty_bot, "ask_brain", brain.ask)
    monkeypatch.setattr(bot_module.Bot, "follow_cards", lambda self: None)
    monkeypatch.setattr(route, "server", lambda take: servers.append(make_server(take)) or servers[0])
    bot = bot_module.Bot(route, OWNER, "http://brain.test/v1/chat/completions", "k", tmp_path)
    threading.Thread(target=bot.run, daemon=True).start()
    wait_until(lambda: servers)
    body = json.dumps(payload(text_message("hello", sent_at=int(time.time())))).encode()
    address = f"http://127.0.0.1:{servers[0].server_address[1]}/whatsapp"
    with urllib.request.urlopen(urllib.request.Request(address, body, {"X-Hub-Signature-256": signed(body)}), timeout=10) as response:
        assert response.status == 200
    wait_until(lambda: any(b"Hello owner" in request.data for request in graph.requests))
    servers[0].shutdown()


def test_an_allow_card_shows_characters_that_turn_or_hide_words():
    shown = bot_module.arty_bot.shown_words({"text": "pay \u202eneves\u202c pounds\u200b"}, bot_module.CARD_TEXT_CHARS)
    assert shown == "pay [U+202E]neves[U+202C] pounds[U+200B]"


@pytest.mark.parametrize("hidden, shown", [("\u3164", "[U+3164]"), ("\u2800", "[U+2800]"), ("\u2028", "[U+2028]"), ("a\u200cb", "a[U+200C]b")])
def test_an_allow_card_shows_blank_letters_and_joiners_between_plain_ones(hidden, shown):
    assert bot_module.arty_bot.shown_words({"text": f"pay{hidden}pounds"}, bot_module.CARD_TEXT_CHARS) == f"pay{shown}pounds"


def asked_then(world, monkeypatch, *messages, seconds=5):
    def ask(url, api_key, client, asked, chat_key):
        world.now += seconds
        return world.brain.ask(url, api_key, client, asked, chat_key)

    monkeypatch.setattr(bot_module.arty_bot, "ask_brain", ask)
    world.bot.take([routes.Incoming(f"wamid.o{number}", OWNER, NOW + sent_after, text, **{"is_vouched_for": True, **more})
                    for number, (text, sent_after, more) in enumerate(messages)])
    world.work()
    return [asked[-1] for asked in world.brain.asked]


@pytest.mark.parametrize("yes", ["yes", "Ja!", "\U0001f44d", "> older words\nok"])
def test_a_yes_written_before_the_next_question_was_shown_does_not_answer_it(world, monkeypatch, yes):
    asked = asked_then(world, monkeypatch, ("clean up my notes", 0, {}), (yes, 2, {}))
    assert [message["content"] for message in asked] == ["clean up my notes"]
    assert world.texts() == ["Hello owner", bot_module.YES_TOO_EARLY]
    world.now += 1
    world.send(OWNER, "yes")
    assert world.brain.asked[-1][-2]["content"] == "Hello owner" and "answers_another" not in world.brain.asked[-1][-1]


@pytest.mark.parametrize("text, more", [("no", {}), ("yes", {"is_vouched_for": False}), ("yes", {"attachment": PICTURE})])
def test_other_early_messages_reach_the_brain_marked(world, monkeypatch, text, more):
    asked = asked_then(world, monkeypatch, ("clean up my notes", 0, {}), (text, 2, more))
    assert asked[-1]["answers_another"] is True and bot_module.YES_TOO_EARLY not in world.texts()


@pytest.mark.parametrize("shown_after, sent_after, is_early", [(30, 20, True), (30, 30, True), (30, 31, False), (1, 3, False), (None, 4, True), (None, 6, True), (None, 300, True)])
def test_only_the_time_whatsapp_gives_for_a_delivery_decides_never_the_bots_own_clock(world, monkeypatch, shown_after, sent_after, is_early):
    monkeypatch.setattr(world.route, "send_text", lambda to, text: world.route.note(to, text) or "wamid.B")
    monkeypatch.setattr(world.route, "shown_at", lambda message_id: {"wamid.B": shown_after and NOW + shown_after}[message_id])
    asked = asked_then(world, monkeypatch, ("clean up my notes", 0, {}), ("yes", sent_after, {}))
    assert (len(asked), bot_module.YES_TOO_EARLY in world.texts()) == ((1, True) if is_early else (2, False))


def test_a_yes_under_the_last_answer_is_never_too_early(world, monkeypatch):
    monkeypatch.setattr(world.route, "send_text", lambda to, text: world.route.note(to, text) or "wamid.B")
    asked = asked_then(world, monkeypatch, ("clean up my notes", 0, {}), ("yes", 2, {"replies_to": "wamid.B"}))
    assert len(asked) == 2 and "answers_another" not in asked[-1]


@pytest.mark.parametrize("first, last, replies_to, counts", [
    (5, 7, "", True), (5, 30, "", False), (30, 5, "", False), (5, None, "", False), (None, 5, "", False), (None, None, "", False),
    (5, None, "wamid.1", False), (5, 30, "wamid.1", False), (5, 7, "wamid.1", True), (None, None, "wamid.2", True), (5, 30, "wamid.2", True)])
def test_every_part_of_the_question_has_to_be_delivered_or_the_last_one_answered(world, monkeypatch, first, last, replies_to, counts):
    parts = {"wamid.1": first, "wamid.2": last}
    sent_ids = iter([*parts, "wamid.3"])
    monkeypatch.setattr(bot_module, "chunks", lambda text, limit: ["one", "two"] if text == "Hello owner" else [text])
    monkeypatch.setattr(world.route, "send_text", lambda to, text: world.route.note(to, text) or next(sent_ids, "wamid.4"))
    monkeypatch.setattr(world.route, "shown_at", lambda message_id: parts[message_id] and NOW + parts[message_id])
    asked = asked_then(world, monkeypatch, ("clean up my notes", 0, {}), ("yes", 20, {"replies_to": replies_to}))
    assert (len(asked), bot_module.YES_TOO_EARLY in world.texts()) == ((2, False) if counts else (1, True))
    assert not counts or "answers_another" not in asked[-1]


@pytest.mark.parametrize("ids", [("wamid.1", None), (None, "wamid.2"), ("wamid.1", ""), (None, None)])
def test_a_part_without_an_id_is_never_known_to_be_delivered(world, monkeypatch, ids):
    sent_ids = iter(ids)
    monkeypatch.setattr(bot_module, "chunks", lambda text, limit: ["one", "two"] if text == "Hello owner" else [text])
    monkeypatch.setattr(world.route, "send_text", lambda to, text: world.route.note(to, text) or next(sent_ids, None))
    monkeypatch.setattr(world.route, "shown_at", lambda message_id: NOW + 5)
    asked = asked_then(world, monkeypatch, ("clean up my notes", 0, {}), ("yes", 20, {}))
    assert len(asked) == 1 and world.texts()[-1] == bot_module.YES_TOO_EARLY


def test_without_any_delivery_a_yes_counts_as_a_reply_and_the_bot_says_so(world):
    world.route.delivered_at = lambda: None
    world.send(OWNER, "clean up my notes")
    for _ in range(3):
        world.now += 1000
        world.send(OWNER, "yes")
        assert len(world.brain.asked) == 1 and world.texts()[-1] == bot_module.YES_TOO_EARLY
    assert "as a reply to that message" in bot_module.YES_TOO_EARLY
    world.send(OWNER, "yes", replies_to="wamid.sent1")
    assert len(world.brain.asked) == 2 and "answers_another" not in world.brain.asked[-1][-1]


def test_a_second_yes_reaches_the_brain_marked_where_messages_have_no_id(world, monkeypatch):
    monkeypatch.setattr(world.route, "send_text", world.route.note)
    for text in ("clean up my notes", "yes", "yes"):
        world.now += 1
        world.send(OWNER, text)
    assert len(world.brain.asked) == 2 and world.brain.asked[-1][-1]["answers_another"] is True


def test_a_second_yes_to_an_answer_that_was_never_sent_reaches_the_brain_marked(world):
    for _ in range(2):
        world.route.fails.append(routes.RouteError("no"))
        world.send(OWNER, "clean up my notes")
        for _ in range(2):
            world.now += 100
            world.send(OWNER, "yes")
        assert world.brain.asked[-1][-1]["content"] == "yes" and world.brain.asked[-1][-1]["answers_another"] is True
        assert world.texts()[-2:] == [bot_module.YES_TOO_EARLY, "Hello owner"]
        world.now += 100
        world.send(OWNER, "yes")
        assert "answers_another" not in world.brain.asked[-1][-1]


def test_a_yes_to_an_answer_that_was_never_sent_counts_for_nothing(world, monkeypatch):
    world.send(OWNER, "notes?")
    world.now += 1
    world.route.fails.append(routes.RouteError("no"))
    world.send(OWNER, "clean up my notes")
    world.now += 100
    world.send(OWNER, "yes")
    assert len(world.brain.asked) == 2 and world.texts()[-1] == bot_module.YES_TOO_EARLY


def test_a_yes_after_a_fresh_start_is_never_too_early(world):
    world.send(OWNER, "notes?")
    world.send(OWNER, "/new")
    world.send(OWNER, "yes")
    assert len(world.brain.asked) == 2


def status_call(*statuses, phone=PHONE):
    call = payload(phone=phone)
    call["entry"][0]["changes"][0]["value"]["statuses"] = list(statuses)
    return json.dumps(call).encode()


def status(kind="delivered", at=str(NOW), message_id="wamid.B"):
    return {"id": message_id, "status": kind, "timestamp": at, "recipient_id": OWNER}


def test_the_webhook_notes_when_a_message_was_first_shown():
    route = official()
    hook = Webhook(route)
    threading.Thread(target=hook.server.serve_forever, args=(0.05,), daemon=True).start()
    calls = [status_call(status("sent", str(NOW - 9))), status_call(status("read", str(NOW + 5)), status(at=str(NOW + 2))),
             status_call(status("read", str(NOW + 7))), status_call(status(at=str(NOW - 5)), phone="999"),
             status_call(7, status(at=5), status(at="x"), status(message_id=5), status(message_id=""), {"status": []}, status(["read"]))]
    try:
        assert route.shown_at("wamid.B") is None
        assert [hook.post(call, signed(call)) for call in calls] == [200] * 5
        assert hook.post(status_call(status(at="1")), signed(b"{}")) == 401
    finally:
        hook.server.shutdown()
        hook.server.server_close()
    assert route.shown == {"wamid.B": NOW + 2} and route.shown_at("wamid.B") == NOW + 2


def test_only_the_newest_times_are_kept():
    route = official()
    route.note_shown([(f"wamid.{number}", NOW) for number in range(routes.MOST_SHOWN_KEPT + 5)])
    assert len(route.shown) == routes.MOST_SHOWN_KEPT and route.shown_at("wamid.4") is None and route.shown_at("wamid.5") == NOW
