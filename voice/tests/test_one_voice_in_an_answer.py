import asyncio
import io
import os
import sys
import threading
import types
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import pytest

import arty_voice
from arty_voice import BusyLine
from chosen_voice import ChosenVoice

FIRST = "The front door is locked and the lamp is off."
SECOND = "The heating is off and the windows in the kitchen are closed."
THIRD = "Nothing else is planned for the rest of the evening."
HELP = "You matter to me. Please ring someone now, and stay where people are."
KOKORO, PIPER = "kokoro", "piper"
RATES = {KOKORO: 24000, PIPER: 22050}


def sound_of(engine, text):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATES[engine])
        writer.writeframes(text.encode().ljust(len(text.encode()) + len(text.encode()) % 2))
    return buffer.getvalue()


def heard_in(wav):
    with wave.open(io.BytesIO(wav)) as reader:
        engine = next(name for name, rate in RATES.items() if rate == reader.getframerate())
        return engine, reader.readframes(reader.getnframes()).decode().strip()


class Engine:

    def __init__(self, fails_on=""):
        self.fails_on = fails_on
        self.may_go_on = threading.Event()
        self.may_go_on.set()
        self.names = set()

    def wav(self, text, name):
        self.names.add(name)
        self.may_go_on.wait(5)
        if self.fails_on and self.fails_on in text:
            raise RuntimeError("broke")
        return sound_of(KOKORO, text)


class Speakers:

    def __init__(self):
        self.heard, self.states, self.while_playing = [], [], None

    async def play(self, wav):
        self.heard.append(heard_in(wav))
        if self.while_playing:
            await self.while_playing(self.heard[-1][1])
        await asyncio.sleep(0.01)

    async def stop(self):
        return None

    async def state(self, name, text="", seconds=0):
        self.states.append((name, text))

    async def wake_changed(self, enabled):
        return None


def assistant_with(engine, chunks=()):
    voice = ChosenVoice(lambda: engine) if engine else None
    senses = types.SimpleNamespace(wav=lambda text: sound_of(PIPER, text))
    assistant = arty_voice.Assistant(senses, Speakers(), None, chosen_voice=voice)
    assistant.cue_seconds = None

    async def brain(_question):
        for chunk in chunks:
            if callable(chunk):
                chunk(assistant)
                continue
            yield chunk
            await asyncio.sleep(0)

    assistant.ask_brain = brain
    return assistant


def answered(engine, *chunks, prepare=lambda assistant: None):
    async def run():
        assistant = assistant_with(engine, chunks)
        prepare(assistant)
        await asyncio.wait_for(assistant.answer("hello"), 10)
        return assistant

    return asyncio.run(run())


def voices_and_words(assistant):
    heard = assistant.output.heard
    return [engine for engine, _ in heard], " ".join(text for _, text in heard)


def test_a_whole_answer_has_the_chosen_voice():
    voices, words = voices_and_words(answered(Engine(), f"{FIRST} ", f"{SECOND} ", THIRD))
    assert set(voices) == {KOKORO} and words == f"{FIRST} {SECOND} {THIRD}"


def test_without_the_engine_piper_says_whole_sentences_as_before():
    assert answered(None, f"{FIRST} ", f"{SECOND} ", THIRD).output.heard[0] == (PIPER, FIRST)


def test_an_engine_that_breaks_at_the_first_sentence_leaves_the_whole_answer_to_piper():
    voices, words = voices_and_words(answered(Engine("front door"), f"{FIRST} ", f"{SECOND} ", THIRD))
    assert set(voices) == {PIPER} and words == f"{FIRST} {SECOND} {THIRD}"


@pytest.mark.parametrize("fails_on,rest", [("heating", f"{SECOND} {THIRD}"), ("windows", f"and the windows in the kitchen are closed. {THIRD}"), ("Nothing", THIRD)])
def test_an_engine_that_breaks_later_has_piper_say_only_the_rest(fails_on, rest):
    voices, words = voices_and_words(assistant := answered(Engine(fails_on), f"{FIRST} ", f"{SECOND} ", THIRD))
    assert words == f"{FIRST} {SECOND} {THIRD}"
    assert voices == sorted(voices), voices
    assert " ".join(text for name, text in assistant.output.heard if name == PIPER) == rest


def test_a_list_and_what_has_no_sound_do_not_give_up_the_engine():
    numbers = f"The numbers are {', '.join(map(str, range(1, 50)))}."
    voices, words = voices_and_words(answered(Engine(), "It is nine o'clock now. ", "... ", f"{numbers} ", THIRD))
    assert set(voices) == {KOKORO}
    assert words.replace("... ", "") == f"It is nine o'clock now. {numbers} {THIRD}"


def test_the_screen_shows_the_whole_sentence():
    assert ("speaking", FIRST) in answered(Engine(), FIRST).output.states


def test_an_answer_in_another_language_is_pipers():
    voices, _ = voices_and_words(answered(Engine(), "Bonjour, je suis tr\u00e8s content de vous voir. ", "Merci pour tout."))
    assert set(voices) == {PIPER}


def test_help_the_brain_marks_is_pipers():
    def mark(assistant):
        assert arty_voice.needs_the_plain_voice({"arty": {"plain_voice": True}})
        assistant.say_the_rest_in_the_plain_voice()

    voices, words = voices_and_words(answered(Engine(), mark, HELP))
    assert set(voices) == {PIPER} and words == HELP


def test_a_help_number_is_pipers_without_a_mark_of_the_brain():
    line = "Please call 999 now, and stay with them."
    voices, words = voices_and_words(answered(Engine(), f"{FIRST} ", f"{line} ", THIRD))
    assert words == f"{FIRST} {line} {THIRD}"
    assert voices == sorted(voices) and PIPER in voices


def test_help_the_brain_marks_ends_the_wait_for_the_sentence_before_it():
    engine = Engine()
    engine.may_go_on.clear()

    async def run():
        assistant = assistant_with(engine)
        ended = asyncio.Event()

        async def brain(_question):
            yield f"{FIRST} "
            await asyncio.sleep(0.2)
            assistant.say_the_rest_in_the_plain_voice()
            yield HELP
            ended.set()

        assistant.ask_brain = brain
        answering = asyncio.create_task(assistant.answer("hello"))
        await ended.wait()
        await asyncio.sleep(0.5)
        heard = list(assistant.output.heard)
        engine.may_go_on.set()
        await asyncio.wait_for(answering, 10)
        return heard

    assert asyncio.run(run()) == [(PIPER, FIRST), (PIPER, HELP)]


def test_help_does_not_wait_for_a_sentence_piper_is_making():
    may_go_on = threading.Event()

    async def run():
        assistant = assistant_with(Engine("front door"), [FIRST])
        assistant.senses.wav = lambda text: (text == HELP or may_go_on.wait(5)) and sound_of(PIPER, text)
        answering = asyncio.create_task(assistant.answer("hello"))
        await asyncio.sleep(0.2)
        await assistant.give_late_help("hello", HELP, arty_voice.no_note)
        await asyncio.sleep(0.5)
        heard = list(assistant.output.heard)
        may_go_on.set()
        await asyncio.wait_for(answering, 10)
        return heard, assistant.output.heard

    at_once, in_the_end = asyncio.run(run())
    assert at_once == [(PIPER, HELP)] and in_the_end == [(PIPER, HELP), (PIPER, FIRST)]


def test_help_found_during_fixed_lines_is_said_between_them():
    async def run():
        assistant = assistant_with(Engine())

        async def while_playing(_text):
            assistant.output.while_playing = None
            await assistant.give_late_help("hello", HELP, arty_voice.no_note)

        assistant.output.while_playing = while_playing
        await asyncio.wait_for(assistant.say_all([FIRST, THIRD]), 5)
        return assistant.output.heard

    heard = asyncio.run(run())
    assert heard.count((PIPER, HELP)) == 1 and heard.index((PIPER, HELP)) == 1
    assert " ".join(text for name, text in heard if name == KOKORO) == f"{FIRST} {THIRD}"


def test_help_found_during_an_answer_is_pipers_and_the_answer_keeps_its_voice():
    engine = Engine()

    def prepare(assistant):
        async def while_playing(text):
            if text.startswith("Nothing"):
                return
            assistant.output.while_playing = None
            await assistant.give_late_help("hello", HELP, arty_voice.no_note)

        assistant.output.while_playing = while_playing

    heard = answered(engine, f"{FIRST} ", f"{SECOND} ", THIRD, prepare=prepare).output.heard
    assert (PIPER, HELP) in heard
    assert {engine for engine, text in heard if text != HELP} == {KOKORO}


def test_help_does_not_wait_for_an_engine_that_hangs():
    engine = Engine()
    engine.may_go_on.clear()

    async def run():
        assistant = assistant_with(engine, [FIRST])
        answering = asyncio.create_task(assistant.answer("hello"))
        await asyncio.sleep(0.2)
        await assistant.give_late_help("hello", HELP, arty_voice.no_note)
        await asyncio.sleep(0.5)
        heard = list(assistant.output.heard)
        engine.may_go_on.set()
        await asyncio.wait_for(answering, 10)
        return heard, assistant.output.heard

    at_once, in_the_end = asyncio.run(run())
    assert at_once == [(PIPER, HELP)]
    assert " ".join(text for _, text in in_the_end[1:]) == FIRST


def test_a_stop_ends_the_answer_and_leaves_nothing_prepared():
    async def run():
        assistant = assistant_with(Engine(), [f"{FIRST} ", f"{SECOND} ", THIRD])
        began = asyncio.Event()

        async def while_playing(_text):
            began.set()
            await asyncio.sleep(5)

        assistant.output.while_playing = while_playing
        answering = asyncio.create_task(assistant.answer("hello"))
        await asyncio.wait_for(began.wait(), 5)
        answering.cancel()
        await asyncio.wait({answering}, timeout=2)
        return assistant, answering

    assistant, answering = asyncio.run(run())
    assert answering.cancelled() and len(assistant.output.heard) == 1
    assert not assistant.pieces_ahead and not assistant.prepared


def test_a_stop_takes_back_the_piece_that_is_waited_for():
    async def run():
        assistant = assistant_with(engine := Engine(), [FIRST])
        said, made, may_go_on = [], engine.wav, threading.Event()
        engine.wav = lambda text, name: said.append(text) or made(text, name)
        assistant.chosen_voice.prepare()
        assistant.chosen_voice.worker.submit(may_go_on.wait, 5)
        answering = asyncio.create_task(assistant.answer("hello"))
        await asyncio.sleep(0.2)
        answering.cancel()
        await asyncio.wait({answering}, timeout=2)
        may_go_on.set()
        await asyncio.sleep(0.2)
        return said

    assert asyncio.run(run()) == []


def test_help_found_while_a_piece_is_heard_comes_before_the_next_one_that_is_ready():
    def prepare(assistant):
        async def while_playing(_text):
            assistant.output.while_playing = None
            await asyncio.sleep(0.3)
            await assistant.give_late_help("hello", HELP, arty_voice.no_note)

        assistant.output.while_playing = while_playing

    heard = answered(Engine(), FIRST, prepare=prepare).output.heard
    assert heard == [(KOKORO, "The front door is locked"), (PIPER, HELP), (KOKORO, "and the lamp is off.")]


def test_fixed_lines_have_the_chosen_voice_and_help_on_its_own_is_pipers():
    async def run():
        assistant = assistant_with(Engine())
        await assistant.say_all(["Yes?"])
        await assistant.give_help("hello", [HELP], arty_voice.no_note, b"")
        return assistant.output.heard

    assert asyncio.run(run()) == [(KOKORO, "Yes?"), (PIPER, HELP)]


def test_a_waiting_line_is_not_said_again_when_piper_takes_over():
    voices, words = voices_and_words(answered(Engine("front door"), BusyLine("I'm still looking."), FIRST))
    assert words.endswith(FIRST) and words.count("still looking") <= 1


def test_the_brain_is_asked_for_the_mark_only_with_the_engine():
    sent = []

    class Http:
        def post(self, url, json, headers, timeout):
            sent.append(json)
            raise arty_voice.aiohttp.ClientError

    async def run(engine):
        assistant = arty_voice.Assistant(None, Speakers(), Http(), chosen_voice=engine)
        with pytest.raises(arty_voice.aiohttp.ClientError):
            async for _ in assistant.ask_brain("hello"):
                pass

    asyncio.run(run(None))
    asyncio.run(run(ChosenVoice(lambda: Engine())))
    assert [body.get("arty_plain_voice") for body in sent] == [None, True]
