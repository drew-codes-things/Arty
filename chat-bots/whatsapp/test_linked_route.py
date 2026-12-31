import io
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import arty_whatsapp as bot_module  # noqa: E402
import whatsapp_helper as helpers  # noqa: E402
import whatsapp_routes as routes  # noqa: E402
import linked_route  # noqa: E402

HERE = Path(__file__).resolve().parent
OWNER, STRANGER = "4915550000001", "4915550007777"
CHAT = f"{OWNER}@s.whatsapp.net"
BUTTONS = [("c:0123456789abcdef:allow", "Allow"), ("c:0123456789abcdef:deny", "Deny")]
HIDING = "\u202e"


class Clock:
    def __init__(self):
        self.now, self.slept, self.most = 0, [], 1000

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        if len(self.slept) >= self.most:
            raise KeyboardInterrupt


@pytest.fixture
def clock(monkeypatch):
    made = Clock()
    monkeypatch.setattr(linked_route, "time", made)
    return made


class World:
    def __init__(self, folder):
        self.folder, self.state = folder, folder / "linked"
        self.state.mkdir(mode=0o700)
        program = self.state / "helper"
        program.write_text(f"#!{sys.executable}\n{(HERE / 'stand_in_helper.py').read_text()}")
        program.chmod(0o700)
        (self.state / "state.db").touch()
        self.taken, self.route, self.running = [], None, None

    def plan(self, **plan):
        (self.state / "plan.json").write_text(json.dumps(plan))

    def make(self):
        self.route = linked_route.make_route(self.folder)
        return self.route

    def start(self, take=None, **plan):
        self.plan(**plan)
        route = self.make()
        self.running = threading.Thread(target=route.run, args=(take or self.taken.extend,), daemon=True)
        self.running.start()
        wait_until(lambda: route.helper is not None)
        return route

    def heard(self, do=None):
        path = self.state / "heard.jsonl"
        lines = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [line for line in lines if do is None or line["do"] == do]

    def started(self):
        path = self.state / "started"
        return path.read_text().split() if path.exists() else []

    def stop(self):
        if self.route and self.route.helper:
            self.plan(why="in_use")
            self.route.helper.stop()
        if self.running:
            self.running.join(5)
            assert not self.running.is_alive()


def wait_until(is_done):
    ends = time.monotonic() + 10
    while not is_done():
        assert time.monotonic() < ends
        time.sleep(0.005)


@pytest.fixture
def world(tmp_path, clock):
    made = World(tmp_path)
    yield made
    made.stop()


def incoming(world, **message):
    return linked_route.make_route(world.folder).incoming_of({"id": "M1", "chat": CHAT, "sender": OWNER, "sent_at": 5, "text": "hi", "is_readable": True,
                                     "is_vouched_for": True, "is_passed_on": False, **message})


def test_a_message_is_handed_over_and_confirmed(world):
    world.start(messages=[{}, {"id": "M2", "sender": STRANGER}])
    wait_until(lambda: len(world.heard("taken")) == 2)
    assert [(message.message_id, message.sender, message.text) for message in world.taken] == [(f"{CHAT}:M1", OWNER, "hi"), (f"{CHAT}:M2", STRANGER, "hi")]
    assert all(message.is_typed_by_the_sender() for message in world.taken)


def test_the_same_message_is_handed_over_again_until_it_could_be_kept(world, clock):
    tried = []

    def take(messages):
        tried.append(messages)
        if len(tried) < 4:
            assert world.heard("taken") == []
            raise OSError("disk full")

    world.start(take, messages=[{}])
    wait_until(lambda: world.heard("taken"))
    assert len(tried) == 4 and all(messages == tried[0] for messages in tried) and clock.slept == [2, 4, 8]


def test_a_message_the_bot_can_not_use_is_confirmed_and_left_out(world):
    world.start(messages=[{"sender": "me"}, {"sender": None}, {"id": ""}, {"id": "x" * 400}, {"sent_at": "now"}, {"chat": 5}])
    wait_until(lambda: len(world.heard("taken")) == 6)
    assert world.taken == []


@pytest.mark.parametrize("message, is_typed", [
    ({}, True), ({"is_vouched_for": False}, False), ({"is_vouched_for": "yes"}, False), ({"is_passed_on": True}, False), ({"is_passed_on": None}, False)])
def test_only_what_the_helper_vouches_for_counts_as_typed(world, message, is_typed):
    assert incoming(world, **message).is_typed_by_the_sender() is is_typed


def test_text_is_sent_and_its_id_and_delivery_are_known(world):
    route = world.start(says=[{"say": "shown", "id": "SENT1", "at": 90}, {"say": "shown", "id": "SENT1", "at": 70}, {"say": "shown", "id": 5, "at": "x"}])
    assert route.send_text(OWNER, "grüße") == "SENT1"
    assert route.shown_at("SENT1") == 70 and route.shown_at("SENT2") is None
    assert [(asked["to"], asked["text"]) for asked in world.heard("text")] == [(OWNER, "grüße")]


@pytest.mark.parametrize("answer, error", [
    ({"why": "code 479", "is_refused": True}, routes.MessageRefused), ({"why": "offline"}, routes.RouteError),
    ({"why": "offline", "is_refused": "yes"}, routes.RouteError)])
def test_what_could_not_be_sent_is_told(world, answer, error):
    route = world.start(answers={"text": answer, "file": answer})
    for send in (lambda: route.send_text(OWNER, "hi"), lambda: route.send_file(OWNER, "a.txt", b"x")):
        with pytest.raises(routes.RouteError, match=answer["why"]) as raised:
            send()
        assert type(raised.value) is error


def test_nothing_is_sent_before_the_helper_runs(world):
    with pytest.raises(routes.RouteError):
        world.make().send_text(OWNER, "hi")


def test_files_go_out_with_a_clean_name_and_come_in_whole(world):
    route = world.start(file_bytes=300_000)
    route.send_file(OWNER, "../../etc/pass\nwd.png", b"abc")
    asked = world.heard("file")[0]
    assert (asked["name"], asked["mime"], asked["bytes"]) == ("passwd.png", "image/png", 3)
    assert route.download(routes.Attachment("token", "a.jpg", "image/jpeg")) == b"x" * 300_000
    assert world.heard("fetch")[0]["file"] == "token"


def test_a_file_over_the_limit_is_not_even_passed_on(world):
    route = world.start()
    with pytest.raises(routes.RouteError, match="too big"):
        route.send_file(OWNER, "a.bin", bytes(routes.MOST_FILE_BYTES + 1))
    assert route.send_text(OWNER, "still there") == "SENT1" and world.heard("file") == []


@pytest.mark.parametrize("sent, name", [
    ("report.pdf", "report.pdf"), ("../../.bashrc", "bashrc"), ("C:\\Windows\\a.exe", "a.exe"), ("/etc/passwd", "passwd"), ("..", "voice-note.ogg"),
    ("", "voice-note.ogg"), ("a\r\nX-Key: 1.txt", "aX-Key 1.txt"), (f"cod{HIDING}gpj.exe", "codgpj.exe"), ("a" * 500 + ".pdf", "a" * 116 + ".pdf"), (7, "voice-note.ogg")])
def test_the_name_of_a_file_holds_no_path_and_nothing_hidden(world, sent, name):
    assert incoming(world, file_kind="audio", file="token", file_name=sent).attachment.name == name


@pytest.mark.parametrize("sent, mime", [("audio/ogg; codecs=opus", "audio/ogg"), ("text/html\r\nX: 1", "audio/ogg"), ("", "audio/ogg"), ("AUDIO/MP4", "audio/mp4")])
def test_the_kind_of_a_file_is_a_plain_one(world, sent, mime):
    assert incoming(world, file_kind="audio", file="token", mime=sent).attachment.mime == mime


def test_only_a_voice_note_counts_as_recorded(world):
    assert incoming(world, file_kind="audio", file="token", is_recorded=True).attachment.is_recorded
    assert not incoming(world, file_kind="audio", file="token").attachment.is_recorded
    assert not incoming(world, file_kind="document", file="token", is_recorded=True).attachment.is_recorded
    assert incoming(world, file_kind="other", file="token").attachment is None


def test_a_card_is_answered_by_a_reply_with_its_word(world):
    route = world.start()
    route.send_buttons(OWNER, "Send the mail?", BUTTONS)
    asked = world.heard("text")[0]
    assert asked["text"].startswith("Send the mail?\n\n") and asked["text"].endswith("Allow or Deny")
    pressed = route.incoming_of({"id": "M2", "chat": CHAT, "sender": OWNER, "sent_at": 5, "text": " allow. ", "is_readable": True,
                                 "is_vouched_for": True, "is_passed_on": False, "replies_to": "SENT1"})
    assert (pressed.pressed, pressed.text) == (BUTTONS[0][0], "")
    assert incoming(world, text="Deny", replies_to="SENT1").pressed == BUTTONS[1][0]


@pytest.mark.parametrize("message", [
    {"replies_to": ""}, {"replies_to": "SENT2"}, {"sender": STRANGER}, {"text": "yes"}, {"text": "allow it"}, {"is_vouched_for": False},
    {"is_passed_on": True}, {"file_kind": "image", "file": "token"}])
def test_anything_else_presses_nothing(world, message):
    world.start().send_buttons(OWNER, "Send the mail?", BUTTONS)
    found = incoming(world, **{"text": "Allow", "replies_to": "SENT1", **message})
    assert found.pressed == "" and found.text


def test_a_damaged_list_of_choices_presses_nothing(world):
    for damaged in ("[]", "{", '{"SENT1": 5}', f'{{"SENT1": {{"to": "{OWNER}", "buttons": {{"allow": 5}}}}}}'):
        (world.state / "choices.json").write_text(damaged)
        assert incoming(world, text="Allow", replies_to="SENT1").pressed == ""


def test_only_the_newest_choices_are_kept(tmp_path):
    choices = linked_route.Choices(tmp_path / "choices.json")
    for number in range(linked_route.MOST_CHOICES_KEPT + 5):
        choices.keep(f"S{number}", OWNER, BUTTONS)
    assert len(choices.kept) == linked_route.MOST_CHOICES_KEPT and choices.pressed_by(OWNER, "S4", "allow") == ""
    assert choices.pressed_by(OWNER, "S5", "allow") == BUTTONS[0][0]


def test_a_message_is_marked_as_read_once(world):
    route = world.start()
    for _ in range(3):
        route.show_typing(f"{CHAT}:M:1")
    assert [(asked["chat"], asked["message"]) for asked in world.heard("read")] == [(CHAT, "M:1")]


def test_a_helper_that_dies_is_started_again_with_growing_waits(world, clock):
    clock.most = 10
    world.plan(dies=True)
    with pytest.raises(KeyboardInterrupt):
        world.make().run(world.taken.extend)
    assert clock.slept == [2, 4, 8, 16, 32, 64, 128, 256, 300, 300] and world.started() == ["run"] * 10


def test_the_waits_begin_anew_after_a_helper_that_ran_long(world, clock, monkeypatch):
    clock.most = 4

    def ran(take):
        clock.now += linked_route.STEADY_SECONDS if len(clock.slept) == 2 else 0
        return ""

    route = world.make()
    monkeypatch.setattr(route, "run_helper", ran)
    with pytest.raises(KeyboardInterrupt):
        route.run(world.taken.extend)
    assert clock.slept == [2, 4, 2, 4]


@pytest.mark.parametrize("why", ["not_linked", "unlinked", "banned", "refused", "replaced", "outdated", "in_use", "bad_state"])
def test_a_final_no_ends_the_bot_with_its_reason(world, clock, caplog, why):
    world.plan(why=why)
    world.make().run(world.taken.extend)
    assert linked_route.FINAL_REASONS[why] in caplog.text and clock.slept == [] and world.started() == ["run"]


def test_a_helper_of_another_version_is_not_used(world, caplog):
    world.plan(version=2, messages=[{}])
    world.make().run(world.taken.extend)
    assert "another version" in caplog.text and world.taken == []


@pytest.mark.parametrize("raw, said", [
    ("ffffffff00000000", "too much at once"), ("00000002ffffffff", "too much at once"), ("000000010000000078", "didn't understand"), ("0000000900", "no reason")])
def test_a_helper_that_talks_nonsense_is_ended(world, clock, caplog, raw, said):
    clock.most = 1
    world.plan(raw=raw, dies=said == "no reason")
    with pytest.raises(KeyboardInterrupt):
        world.make().run(world.taken.extend)
    assert said in caplog.text and world.route.helper.process.returncode is not None


def test_a_flood_of_messages_ends_the_helper(world, clock, caplog):
    clock.most, may_go_on = 1, threading.Event()
    world.plan(messages=[{"id": f"M{number}"} for number in range(helpers.MOST_WAITING_MESSAGES + 50)])

    def take(messages):
        world.taken.extend(messages)
        may_go_on.wait(10)

    route = world.make()
    threading.Thread(target=lambda: (wait_until(lambda: route.helper is not None), route.helper.is_over.wait(10), may_go_on.set()), daemon=True).start()
    with pytest.raises(KeyboardInterrupt):
        route.run(take)
    assert "too many messages" in caplog.text and len(world.taken) == 1


def test_a_call_ends_when_the_helper_dies_or_never_answers(world):
    route = world.start(is_silent=True)
    began = time.monotonic()
    with pytest.raises(routes.RouteError, match="stopped"):
        route.call("text", 0.3, to=OWNER, text="hi")
    assert time.monotonic() - began < 5


def test_a_helper_that_never_reads_holds_nobody_up(world):
    route = world.start(is_deaf=True)
    with pytest.raises(routes.RouteError, match="stopped"):
        route.call("file", 0.3, bytes(5_000_000), to=OWNER, name="a", mime="b")


def test_the_helper_gets_none_of_the_bots_keys(world, monkeypatch):
    monkeypatch.setenv("ARTY_API_KEY", "secret")
    world.start(messages=[{}])
    wait_until(lambda: world.heard("taken"))
    assert set(json.loads((world.state / "settings.json").read_text())) <= {*helpers.KEPT_SETTINGS, "LC_CTYPE"}


def test_the_helper_ends_with_the_bot(world):
    process = world.start().helper.process
    world.plan(why="in_use")
    process.stdin.close()
    assert process.wait(10) == 0


def test_numbers_and_words_stay_out_of_the_log(world, clock, caplog):
    caplog.set_level("DEBUG")
    tried = []

    def take(messages):
        tried.append(messages)
        if len(tried) == 1:
            raise OSError("disk full")

    route = world.start(take, messages=[{"text": "private words"}], answers={"text": {"why": "offline"}})
    wait_until(lambda: world.heard("taken"))
    with pytest.raises(routes.RouteError):
        route.send_text(OWNER, "private answer")
    assert "disk full" in caplog.text and OWNER not in caplog.text and "private" not in caplog.text


def test_the_last_words_of_a_crashed_helper_stay_out_of_the_log(world, clock, capfd):
    clock.most = 1
    world.plan(cries="panic: private words", dies=True)
    with pytest.raises(KeyboardInterrupt):
        world.make().run(world.taken.extend)
    assert world.started() == ["run"] and "private" not in "".join(capfd.readouterr())


def test_a_message_of_a_sender_without_a_number_is_one_line_in_the_log(world, caplog):
    caplog.set_level("INFO")
    world.start(says=[{"say": "no_number", "id": "HIDDEN9", "message": {"text": "private words"}}, {"say": "connected"}])
    wait_until(lambda: "is connected" in caplog.text)
    assert [record.message for record in caplog.records][:-1] == [linked_route.NO_NUMBER]
    assert world.taken == [] and world.heard() == []


@pytest.mark.parametrize("missing", ["helper", "state.db"])
def test_without_a_link_the_route_says_what_to_do(world, missing):
    (world.state / missing).unlink()
    with pytest.raises(routes.NoAdapter, match="no number is linked.*setup"):
        world.make()


def test_the_bot_loads_the_route_from_beside_it(world):
    shutil.copy(HERE / "linked_route.py", world.folder)
    assert type(bot_module.chosen_route({"WHATSAPP_ROUTE": "linked"}, world.folder)).__name__ == "LinkedRoute"


def test_an_owners_yes_counts_from_end_to_end(world, monkeypatch):
    asked = []
    monkeypatch.setattr(bot_module.arty_bot, "ask_brain", lambda url, key, client, messages, chat: asked.append(messages[-1]) or "Shall I?")
    world.plan()
    route = world.make()
    bot = bot_module.Bot(route, OWNER, "http://brain.test/v1/chat/completions", "k", world.folder, lambda: 1_800_000_100)
    world.running = threading.Thread(target=route.run, args=(bot.take,), daemon=True)
    world.running.start()
    wait_until(lambda: route.helper is not None)
    for number, (text, replies_to) in enumerate([("clean up", ""), ("yes", ""), ("yes", "SENT1")]):
        bot.take([route.incoming_of({"id": f"M{number}", "chat": CHAT, "sender": OWNER, "sent_at": 1_800_000_000, "text": text, "is_readable": True,
                                     "is_vouched_for": True, "is_passed_on": False, "replies_to": replies_to})])
        bot.work_once(bot.from_owner, bot.handle_owner)
    assert [message["content"] for message in asked] == ["clean up", "yes"] and "answers_another" not in asked[-1]
    assert [message["text"] for message in world.heard("text")] == ["Shall I?", bot_module.YES_TOO_EARLY, "Shall I?"]


def test_a_frame_cut_short_is_an_end_and_not_an_error():
    whole = helpers.frame_of({"say": "x"}, b"data")
    assert helpers.read_frame(io.BytesIO(whole)) == ({"say": "x"}, b"data")
    assert [helpers.read_frame(io.BytesIO(whole[:length])) for length in (0, 5, 9, len(whole) - 1)] == [None] * 4
