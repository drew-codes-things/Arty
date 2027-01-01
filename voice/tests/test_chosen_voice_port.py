import asyncio
import io
import os
import sys
import threading
import time
import types
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import pytest

import chosen_voice
import satellite
import voice_gate
from chosen_voice import ChosenVoice

LONG = "The front door is locked, so you can go to sleep now."
PIECES = ["The front door is locked,", "so you can go to sleep now."]
HELP_LINE = "Please call 999 now, and stay with them."
HELP = "You matter to me. Please ring someone now."
KOKORO_RATE, PIPER_RATE = 24000, 22050


def wav_at(rate, text):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(b"\x01\x00" * 10 * len(text))
    return buffer.getvalue()


class Engine:

    def __init__(self, fails_at=None):
        self.said, self.fails_at = [], fails_at

    def wav(self, text, name):
        if self.fails_at == len(self.said):
            raise RuntimeError("broke")
        self.said.append((text, name))
        return wav_at(KOKORO_RATE, text)


class Senses:

    def __init__(self, engine):
        self.chosen_voice = ChosenVoice(lambda: engine) if engine else None
        if engine:
            self.chosen_voice.prepare()
            self.chosen_voice.loading.result(5)
        self.by_piper = []

    def wav(self, text):
        self.by_piper.append(text)
        return wav_at(PIPER_RATE, text)


def seconds_of(by_the_engine, by_piper):
    return 10 * sum(map(len, by_the_engine)) / KOKORO_RATE + 10 * sum(map(len, by_piper)) / PIPER_RATE


def seconds_in(sent):
    return sum(len(payload) / 2 / data["rate"] for _, data, payload in sent if payload)


def asked(senses, data, gate=None):
    sent = []
    session = satellite.Session(senses, None, None, "speaker", gate)

    async def send(kind, data=None, payload=b""):
        sent.append((kind, data or {}, payload))

    session.send = send
    asyncio.run(session.speak(data.get("text", LONG), satellite.wanted_from(data)))
    return sent


@pytest.mark.parametrize("voice,name", [
    (None, "british"), ({}, "british"), ({"name": "arty"}, "british"), ({"name": "arty-british"}, "british"),
    ({"name": "arty-american"}, "american"), ({"name": "arty-odd"}, "british"), ({"name": ["x"]}, "british"), ("arty-american", "british")])
def test_a_voice_is_asked_for_by_name_and_everything_else_is_the_british_one(voice, name):
    engine = Engine()
    senses = Senses(engine)
    sent = asked(senses, {"voice": voice})
    assert engine.said == [(piece, name) for piece in PIECES] and not senses.by_piper
    assert [kind for kind, _, _ in sent].count("audio-start") == 1 and sent[0][1]["rate"] == KOKORO_RATE
    assert sent[-1] == ("audio-stop", {"voice": {"name": f"arty-{name}"}, "is_help": False}, b"")
    assert sum(len(payload) for _, _, payload in sent) == sum(20 * len(piece) for piece in PIECES)


def test_piper_speaks_when_asked_for_and_where_there_is_no_engine():
    engine = Engine()
    for senses, voice in ((Senses(engine), {"name": "arty-piper"}), (Senses(None), {"name": "arty-american"})):
        sent = asked(senses, {"voice": voice})
        assert senses.by_piper == [LONG] and sent[-1][1] == {"voice": {"name": "arty-piper"}, "is_help": False}
    assert not engine.said


@pytest.mark.parametrize("fails_at", [0, 1])
def test_one_who_waits_for_the_whole_sound_gets_only_the_rest_from_piper_when_the_engine_breaks(fails_at):
    senses = Senses(Engine(fails_at))
    sent = asked(senses, {})
    assert senses.by_piper == [" ".join(PIECES[fails_at:])]
    assert {data["rate"] for kind, data, _ in sent if kind == "audio-chunk"} == {KOKORO_RATE if fails_at else PIPER_RATE}
    assert seconds_in(sent) == pytest.approx(seconds_of(PIECES[:fails_at], senses.by_piper), abs=0.0005)


def test_pieces_go_out_as_they_are_made_and_piper_says_only_the_rest_at_the_same_rate():
    sent = asked(Senses(Engine()), {"in_pieces": True})
    assert [data.get("characters") for kind, data, _ in sent if kind == "audio-chunk"] == [len(piece) for piece in PIECES]
    senses = Senses(Engine(1))
    sent = asked(senses, {"in_pieces": True})
    assert [kind for kind, _, _ in sent] == ["audio-start", "audio-chunk", "audio-chunk", "audio-stop"]
    assert {data["rate"] for kind, data, _ in sent if kind == "audio-chunk"} == {KOKORO_RATE}
    assert seconds_in(sent) == pytest.approx(seconds_of(PIECES[:1], PIECES[1:]), abs=0.0005)
    assert senses.by_piper == PIECES[1:] and sent[-1][1] == {"voice": {"name": "arty-piper"}, "is_help": False}
    sent = asked(Senses(Engine(0)), {"in_pieces": True})
    assert [kind for kind, _, _ in sent] == ["audio-start", "audio-chunk", "audio-stop"]


@pytest.mark.parametrize("text", ["Please call 999 now, and stay with them.", "Samaritans are free on 116 123.", "You can talk to Childline on 0800 1111.",
                                  "Bonjour, je suis tr\u00e8s content de vous voir."])
def test_lines_of_help_and_other_languages_stay_with_piper(text):
    engine = Engine()
    senses = Senses(engine)
    sent = asked(senses, {"text": text})
    assert senses.by_piper == [text] and not engine.said
    assert sent[-1][1]["is_help"] is not text.startswith("Bonjour")


def test_an_ordinary_number_is_no_line_of_help():
    engine = Engine()
    senses = Senses(engine)
    for text in ("Bus 112 leaves at nine.", "It costs 999 euros."):
        assert asked(senses, {"text": text})[-1][1]["is_help"] is False
    assert not senses.by_piper


def test_late_help_is_said_by_piper():
    engine = Engine()
    senses = Senses(engine)
    gate = voice_gate.VoiceGate.__new__(voice_gate.VoiceGate)
    gate.clock, gate.being_said, gate.newest = time.monotonic, {}, {}
    gate.late_help = {"speaker": [types.SimpleNamespace(reply=HELP, found_at=time.monotonic(), utterance=types.SimpleNamespace(heard=[]))]}
    sent = asked(senses, {}, gate)
    assert not engine.said and senses.by_piper == [f"{HELP} {LONG}"] and sent[-1][1]["is_help"] is True


def test_a_sentence_that_goes_on_with_an_answer_waits_for_the_engine_instead_of_changing_the_voice():
    async def while_the_engine_is_busy(goes_on):
        engine, may_go_on = Engine(), threading.Event()
        senses, made = Senses(engine), engine.wav
        engine.wav = lambda text, name: may_go_on.wait(5) and made(text, name)
        answer = asyncio.create_task(senses.chosen_voice.sound("A long answer.", "british"))
        await asyncio.sleep(0.1)
        asyncio.get_running_loop().call_later(0.6, may_go_on.set)
        session = satellite.Session(senses, None, None, "speaker")

        async def send(kind, data=None, payload=b""):
            return None

        session.send = send
        await session.speak("It goes on.", satellite.wanted_from({"goes_on": goes_on}))
        await answer
        return senses.by_piper

    assert asyncio.run(while_the_engine_is_busy(False)) == ["It goes on."]
    assert asyncio.run(while_the_engine_is_busy(True)) == []


def test_the_choice_is_listed_only_where_there_is_one():
    def names(has_a_choice):
        [program] = satellite.describe(has_a_choice)["tts"]
        return [voice["name"] for voice in program["voices"]]

    assert names(False) == ["arty"]
    assert names(True) == ["arty", "arty-british", "arty-american"]


def test_an_alarm_at_the_port_goes_to_piper_while_the_room_hears_a_long_answer():
    engine, may_go_on = Engine(), threading.Event()
    senses = Senses(engine)
    made = engine.wav
    engine.wav = lambda text, name: may_go_on.wait(5) and made(text, name)

    async def both():
        answer = asyncio.create_task(senses.chosen_voice.sound("A long answer.", "british"))
        await asyncio.sleep(0.1)
        session, sent = satellite.Session(senses, None, None, "speaker"), []

        async def send(kind, data=None, payload=b""):
            sent.append(kind)

        session.send = send
        began = time.monotonic()
        await session.speak("Your timer is done.")
        waited = time.monotonic() - began
        may_go_on.set()
        return waited, await answer

    waited, answer = asyncio.run(both())
    assert waited < 1 and answer and senses.by_piper == ["Your timer is done."]


WHOLE = ("The heating is off now. " * 20).strip()


@pytest.mark.parametrize("text", [WHOLE[:185], WHOLE])
def test_piper_says_all_of_a_text_the_engine_cannot_make_in_time(text):
    senses = Senses(engine := Engine())
    sent = asked(senses, {"text": text})
    assert senses.by_piper == [text] and not engine.said and sent[-1][1]["voice"]["name"] == "arty-piper"
    senses = Senses(engine)
    asked(senses, {"text": text, "in_no_hurry": True})
    assert not senses.by_piper and " ".join(piece for piece, _ in engine.said) == text


def test_the_time_for_a_whole_text_is_measured_and_piper_speaks_while_the_engine_loads():
    senses = Senses(engine := Engine())
    senses.chosen_voice.measured.append((senses.chosen_voice.clock(), 3.0))
    asked(senses, {})
    assert senses.by_piper == [LONG] and not engine.said
    senses = Senses(engine)
    may_load = threading.Event()
    senses.chosen_voice = ChosenVoice(lambda: may_load.wait(5) and engine)
    asked(senses, {})
    may_load.set()
    assert senses.by_piper == [LONG]


def test_a_whole_text_that_turns_out_slow_is_finished_by_piper_in_time(monkeypatch):
    monkeypatch.setattr(chosen_voice, "FIRST_SOUND_SECONDS", 0.5)
    monkeypatch.setattr(chosen_voice, "seconds_until_ready", lambda text: 0.1)
    senses = Senses(engine := Engine())
    made = engine.wav
    engine.wav = lambda text, name: time.sleep(0.35) or made(text, name)
    began = time.monotonic()
    asked(senses, {"text": "One is here. Two is here. Three is here. Four is here."})
    assert time.monotonic() - began < 1.2
    assert senses.by_piper == ["Two is here. Three is here. Four is here."]


def test_a_text_without_a_sound_is_silence_and_does_not_give_up_the_engine():
    senses = Senses(Engine())
    sent = asked(senses, {"text": "..."})
    assert sent[-1][1]["voice"]["name"] == "arty-british" and not senses.by_piper
    assert not any(b"".join(payload for _, _, payload in sent)) and seconds_in(sent) > 0


def through_the_port(senses, ask, hang_up_after):
    async def talk():
        server = await satellite.start_server(senses, {"127.0.0.1"}, "127.0.0.1", 0)
        reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        writer.write(satellite.encode_event("synthesize", ask))
        await hang_up_after(reader)
        writer.close()
        await asyncio.sleep(0.2)
        senses.may_go_on.set()
        await asyncio.to_thread(senses.chosen_voice.worker.submit(lambda: None).result, 5)
        await asyncio.sleep(0.1)
        server.close()

    asyncio.run(asyncio.wait_for(talk(), 15))


@pytest.mark.parametrize("more", [{"in_pieces": True}, {"in_no_hurry": True}])
def test_after_a_hang_up_no_further_piece_is_made(more):
    senses = Senses(engine := Engine())
    senses.may_go_on, made = threading.Event(), engine.wav
    engine.wav = lambda text, name: senses.may_go_on.wait(5) and made(text, name)
    through_the_port(senses, {"text": WHOLE, **more}, lambda reader: asyncio.sleep(0.2))
    assert len(engine.said) == 1 and not senses.by_piper


def test_a_second_request_sent_ahead_is_still_answered():
    async def talk():
        server = await satellite.start_server(Senses(Engine()), {"127.0.0.1"}, "127.0.0.1", 0)
        reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        for _ in range(3):
            writer.write(satellite.encode_event("synthesize", {"text": "It is off now."}))
        stops = 0
        while stops < 3:
            kind, _, _ = await satellite.read_event(reader)
            stops += kind == "audio-stop"
        writer.close()
        server.close()

    asyncio.run(asyncio.wait_for(talk(), 5))


@pytest.mark.parametrize("help_line,marked", [(HELP_LINE, {}), ("Please call nine nine nine now.", {"is_help": True})])
def test_help_waits_neither_for_the_engine_nor_for_a_long_text_of_piper(help_line, marked):
    senses = Senses(Engine())
    may_go_on, said = threading.Event(), senses.wav
    senses.wav = lambda text: (text == help_line or may_go_on.wait(5)) and said(text)

    async def both():
        session = satellite.Session(senses, None, None, "speaker")

        async def send(kind, data=None, payload=b""):
            return None

        session.send = send
        long_ones = [asyncio.create_task(session.speak(f"{number} {LONG}", satellite.wanted_from({"voice": {"name": "arty-piper"}}))) for number in range(12)]
        await asyncio.sleep(0.1)
        began = time.monotonic()
        await session.speak(help_line, satellite.wanted_from(marked))
        waited = time.monotonic() - began
        may_go_on.set()
        await asyncio.gather(*long_ones)
        return waited

    assert asyncio.run(both()) < 1 and senses.by_piper[0] == help_line
