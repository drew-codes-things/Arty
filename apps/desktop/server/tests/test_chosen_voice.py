import json
import socket
import threading
import time

import pytest

import arty_server
from process import brain
from process.text_func.speech import short_opening
from process.tts_func import engine, server_voice
from test_server_voice import PCM_ONE_SECOND, RATE, use_server, wyoming  # noqa: F401
from test_voice_lines import ask, text  # noqa: F401

BOTH = {"voice": "american", "default": "british", "choices": ["british", "american"]}
FIRST, SECOND, THIRD = ("The bank in the old town opens at nine in the morning. ", "It closes again at five in the late afternoon, and on a Saturday it is only open until noon, so go there early if you can. ",
                        "Bring your card and something that shows your name.")


SILENT = ("start", "done", "numbers", "timeline")


class Port:
    def __init__(self, breaks_at=None, help_at=None):
        self.breaks_at, self.help_at, self.count = breaks_at, help_at, 0

    def __call__(self, kind, data):
        fmt = {"rate": RATE, "width": 2, "channels": 1}
        number, self.count = self.count, self.count + 1
        is_piper = number in (self.breaks_at, self.help_at) or data.get("voice", {}).get("name") == "arty-piper"
        yield "audio-start", fmt, b""
        yield "audio-chunk", fmt, PCM_ONE_SECOND
        yield "audio-stop", {"voice": {"name": "arty-piper"} if is_piper else data.get("voice", {"name": "arty"}), "is_help": number == self.help_at}, b""


@pytest.fixture(autouse=True)
def quiet_voice(monkeypatch):
    monkeypatch.setattr(server_voice, "_down_until", 0.0)
    monkeypatch.setattr(server_voice, "_wish", "american")
    monkeypatch.setattr(engine, "PROVIDER", "kokoro")
    monkeypatch.setattr(engine, "_kokoro_gen", lambda text: (b"local", []))
    monkeypatch.setattr(arty_server, "_keep_the_voice_fresh", lambda: None)
    monkeypatch.setattr(brain, "save_turn", lambda *args, **options: None)


def reply_of(monkeypatch, *pieces):
    monkeypatch.setattr(brain, "llm_stream", lambda text, **options: iter(pieces))
    return [json.loads(line) for made in arty_server._reply_events("hello") for line in made.splitlines()]


def kinds(events):
    return [event["type"] for event in events if event["type"] not in SILENT]


def names(server):
    return [data["voice"]["name"] for _, data in server.asked]


def test_an_answer_is_asked_for_in_the_chosen_voice(wyoming, monkeypatch):  # noqa: F811
    server = wyoming(Port())
    use_server(monkeypatch, server.port)
    events = reply_of(monkeypatch, FIRST, SECOND, THIRD)
    assert kinds(events) == ["chunk"] * 3
    assert names(server) == ["arty-american"] * 3
    assert [data["goes_on"] for _, data in server.asked] == [False, True, True]


def test_an_answer_whose_voice_breaks_is_finished_by_piper_and_nothing_is_said_twice(wyoming, monkeypatch):  # noqa: F811
    server = wyoming(Port(breaks_at=1))
    use_server(monkeypatch, server.port)
    events = reply_of(monkeypatch, FIRST, SECOND, THIRD)
    assert kinds(events) == ["chunk"] * 3
    assert names(server) == ["arty-american", "arty-american", "arty-piper"]
    assert [data["text"] for _, data in server.asked] == [FIRST.strip(), SECOND.strip(), THIRD]


@pytest.mark.parametrize("wish", ["american", ""])
def test_a_server_that_goes_away_leaves_only_the_rest_to_the_local_voice(wyoming, monkeypatch, wish):  # noqa: F811
    monkeypatch.setattr(server_voice, "_wish", wish)
    server = wyoming(Port())
    use_server(monkeypatch, server.port)
    made, tries, local = server_voice._request, [], []
    monkeypatch.setattr(engine, "_kokoro_gen", lambda text: local.append(text) or (b"local", []))
    monkeypatch.setattr(server_voice, "RETRY_AFTER_SECONDS", 0)

    def goes_away(text, settings, answer):
        tries.append(text)
        if len(tries) == 2:
            raise ConnectionRefusedError()
        return made(text, settings, answer)

    monkeypatch.setattr(server_voice, "_request", goes_away)
    events = reply_of(monkeypatch, FIRST, SECOND, THIRD)
    assert kinds(events) == ["chunk"] * 3
    assert (tries, local) == ([FIRST.strip(), SECOND.strip()], [SECOND.strip(), THIRD])


def test_help_is_piper_for_the_rest(wyoming, monkeypatch):  # noqa: F811
    for port, pieces in ((Port(help_at=1), (FIRST, SECOND, THIRD)), (Port(), (FIRST, brain.PlainVoice(), SECOND, THIRD))):
        server = wyoming(port)
        use_server(monkeypatch, server.port)
        assert kinds(reply_of(monkeypatch, *pieces)) == ["chunk"] * 3
        assert names(server)[-1] == "arty-piper" and names(server)[0] == "arty-american"
        assert [data["is_help"] for _, data in server.asked] == [False, *[port.help_at is None] * 2]


def test_a_server_without_a_choice_is_asked_as_before(wyoming, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server_voice, "_wish", "")
    asked = []

    def plain(kind, data):
        asked.append(data)
        fmt = {"rate": RATE, "width": 2, "channels": 1}
        yield "audio-start", fmt, b""
        yield "audio-chunk", fmt, PCM_ONE_SECOND
        yield "audio-stop", None, b""

    use_server(monkeypatch, wyoming(plain).port)
    assert kinds(reply_of(monkeypatch, FIRST, SECOND)) == ["chunk"] * 2
    assert asked == [{"text": FIRST.strip()}, {"text": SECOND.strip()}]


def test_a_long_first_sentence_is_cut_so_that_talking_starts_early(wyoming, monkeypatch):  # noqa: F811
    server = wyoming(Port())
    use_server(monkeypatch, server.port)
    events = reply_of(monkeypatch, SECOND, THIRD)
    asked = [data for _, data in server.asked]
    assert asked[0]["text"] == "It closes again at five in the late afternoon," and " ".join(data["text"] for data in asked) == f"{SECOND}{THIRD}"
    assert [data["in_pieces"] for data in asked] == [False, True, True]
    assert "".join(event["text"] for event in events if event["type"] == "chunk") == f"{SECOND}{THIRD}"


@pytest.mark.parametrize("text", ["Short, and sweet.", "**" + "word " * 20 + "** ends", "> " + "word " * 20, "x" * 100])
def test_an_opening_that_cannot_be_cut_stays_whole(text):
    assert short_opening(text) == [text]


def test_an_opening_without_a_comma_ends_at_a_space():
    opening, rest = short_opening("word " * 30)
    assert len(opening) <= 60 and f"{opening} {rest}" == "word " * 30


def test_a_server_that_hangs_holds_up_the_first_sound_for_five_seconds_at_most(monkeypatch):
    waited = []

    def connect(address, timeout):
        waited.append(timeout)
        raise TimeoutError

    monkeypatch.setattr(server_voice, "_server_cfg", lambda: {"host": "127.0.0.1", "timeout_seconds": 8})
    monkeypatch.setattr(server_voice.socket, "create_connection", connect)
    answer = server_voice.AnswerVoice()
    for answer.has_begun in (False, True):
        with pytest.raises(OSError), server_voice.one_voice(answer):
            server_voice.speak_or_raise("Hello.")
    assert waited == [5, 8]


def test_a_stop_hangs_up_on_the_server_and_nothing_else_speaks(monkeypatch):
    listener, local, hung_up = socket.create_server(("127.0.0.1", 0)), [], threading.Event()
    use_server(monkeypatch, listener.getsockname()[1])
    monkeypatch.setattr(engine, "_kokoro_gen", lambda text: local.append(text) or (b"local", []))

    def wait_for_the_end():
        connection, _ = listener.accept()
        with connection:
            arty_server._stream["stop_at"] = 0
            while connection.recv(4096):
                continue
            hung_up.set()

    threading.Thread(target=wait_for_the_end, daemon=True).start()
    began = time.monotonic()
    events = reply_of(monkeypatch, FIRST, SECOND)
    assert hung_up.wait(2) and time.monotonic() - began < 4
    time.sleep(0.3)
    assert "chunk" not in kinds(events) and not local
    listener.close()


def test_the_choice_is_passed_on_and_kept_for_the_next_answer(monkeypatch):
    saved = []
    use_server(monkeypatch, 1)
    monkeypatch.setattr(brain, "speaking_voice", lambda: (200, {**BOTH, "voice": "british"}))
    monkeypatch.setattr(brain, "save_speaking_voice", lambda voice: saved.append(voice) or (200, BOTH))
    assert arty_server.speaking_voice()["voice"] == "british" and server_voice._wish == "british"
    assert arty_server.save_speaking_voice(arty_server.SpeakingVoiceIn(voice="american")) == BOTH
    assert saved == ["american"] and server_voice._wish == "american"


def test_nothing_is_offered_by_an_older_server_or_when_this_computer_speaks_by_itself(monkeypatch):
    monkeypatch.setattr(brain, "speaking_voice", lambda: (404, {}))
    assert arty_server.speaking_voice()["choices"] == []
    monkeypatch.setattr(brain, "speaking_voice", lambda: (200, BOTH))
    monkeypatch.setattr(server_voice, "_server_cfg", lambda: {})
    assert arty_server.speaking_voice()["choices"] == []


def test_the_help_mark_of_the_brain_is_asked_for_and_read(ask, monkeypatch):  # noqa: F811
    given = []
    monkeypatch.setattr(server_voice.AnswerVoice, "give_help", lambda self: given.append(self))
    ask([{"choices": [], "arty": {"plain_voice": True}}, text("Nothing today.")])
    assert ask.sent[0]["arty_plain_voice"] is True and len(given) == 1
    ask([text("Nothing today.")], speak=False)
    assert "arty_plain_voice" not in ask.sent[1] and len(given) == 1
