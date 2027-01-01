import asyncio
import io
import os
import sys
import threading
import time
import types
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import numpy
import pytest

import chosen_voice
import kokoro_voice
from chosen_voice import PIPER, AnswerVoice, ChosenVoice, chosen_voice_from_settings, known_voice, seconds_to_speak
from kokoro_voice import AMERICAN, BRITISH

LINE = "The heating is off now."


class Engine:

    def __init__(self):
        self.said, self.seconds, self.error = [], 0.0, None
        self.may_go_on = threading.Event()
        self.may_go_on.set()

    def wav(self, text, name):
        self.may_go_on.wait(10)
        time.sleep(self.seconds)
        if self.error:
            raise self.error
        self.said.append((text, name))
        return text.encode()


@pytest.fixture
def engine():
    made = Engine()
    yield made
    made.may_go_on.set()


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(chosen_voice, "seconds_to_speak", lambda text, pace=1.0: 0.3)
    monkeypatch.setattr(chosen_voice, "seconds_until_ready", lambda text: 0.1)
    monkeypatch.setattr(chosen_voice, "LONGEST_WAIT_SECONDS", 0.6)


def run(work):
    return asyncio.run(asyncio.wait_for(work, 10))


def test_it_is_loaded_only_when_it_is_first_wanted(engine):
    loads = []
    voice = ChosenVoice(lambda: loads.append(1) or engine)
    assert not loads and not voice.engine.loaded
    assert run(voice.sound(LINE, BRITISH)) == LINE.encode()
    assert run(voice.sound(LINE, AMERICAN)) == LINE.encode()
    assert (loads, engine.said) == ([1], [(LINE, BRITISH), (LINE, AMERICAN)])


def test_a_sentence_has_twice_its_expected_time_and_a_second_but_never_over_five():
    assert seconds_to_speak("x" * 15) == pytest.approx(2 * (0.3 + 0.75) + 1)
    assert seconds_to_speak("x" * 80) == 5


def test_a_late_sentence_gives_up_in_time_and_the_engine_is_used_again_once_it_is_free(engine, quick):
    voice = ChosenVoice(lambda: engine)
    engine.may_go_on.clear()

    async def both():
        began = time.monotonic()
        assert await voice.sound(LINE, BRITISH) is None
        assert time.monotonic() - began < 0.5
        assert await voice.sound(LINE, BRITISH) is None
        engine.may_go_on.set()
        await asyncio.wrap_future(voice.late)
        return await voice.sound(LINE, BRITISH)

    assert run(both()) == LINE.encode()


def test_two_late_sentences_in_a_row_and_any_error_give_the_engine_a_rest(engine, quick, caplog):
    now = [0.0]
    voice = ChosenVoice(lambda: engine, lambda: now[0])
    engine.seconds = 0.5

    async def late_twice():
        for _ in range(2):
            assert await voice.sound(LINE, BRITISH) is None
            await asyncio.wrap_future(voice.late)

    run(late_twice())
    assert voice.is_resting()
    now[0] = chosen_voice.REST_SECONDS
    engine.seconds, engine.error = 0, RuntimeError("out of memory")
    assert run(voice.sound(LINE, BRITISH)) is None and voice.is_resting()
    assert "out of memory" in caplog.text and LINE not in caplog.text


def test_the_wait_follows_how_fast_the_last_pieces_were_made(engine):
    now = [0.0]
    voice = ChosenVoice(lambda: engine, lambda: now[0])
    assert voice.expected_seconds([LINE]) == pytest.approx(chosen_voice.seconds_until_ready(LINE))
    for pace in (2, 4):
        voice.measured.append((0.0, pace))
    assert voice.expected_seconds([LINE]) == pytest.approx(3 * chosen_voice.seconds_until_ready(LINE))
    assert seconds_to_speak("x" * 15, 0.5) == pytest.approx(0.3 + 0.75 + 1)
    voice.measured.append((0.0, 40))
    assert run(voice.sound(LINE, BRITISH)) is None and not engine.said
    now[0] = chosen_voice.MEASURED_KEPT_SECONDS
    assert run(voice.sound(LINE, BRITISH)) and len(voice.measured) == 4


def test_a_piece_is_measured_without_the_wait_for_the_one_before(engine):
    voice = ChosenVoice(lambda: engine)
    monotonic = iter([10.0, 13.0])
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(chosen_voice.time, "monotonic", lambda: next(monotonic))
        voice.made(engine, "x" * 15, BRITISH)
    assert voice.pace() == pytest.approx(3 / 1.05)


def test_a_first_sound_gives_up_a_second_earlier_than_a_later_one():
    assert (chosen_voice.longest_wait(True), chosen_voice.longest_wait(False)) == (4, 5)


def test_nothing_is_queued_behind_an_engine_that_hangs(engine, quick):
    voice = ChosenVoice(lambda: engine)
    engine.may_go_on.clear()

    async def both():
        assert await voice.sound(LINE, BRITISH) is None
        assert voice.late is not None and voice.is_resting()
        assert await voice.sound("Another one.", BRITISH) is None
        engine.may_go_on.set()
        await asyncio.wrap_future(voice.late)
        return voice.is_resting()

    assert run(both()) is False
    assert [text for text, _ in engine.said] == [LINE]


def test_what_nobody_waits_for_is_never_made(engine):
    voice = ChosenVoice(lambda: engine)

    async def stopped():
        engine.may_go_on.clear()
        answer = AnswerVoice(voice)
        sounds = [asyncio.create_task(answer.sound(piece)) for piece in ("One.", "Two.", "Three.")]
        await asyncio.sleep(0.05)
        others = [asyncio.create_task(voice.sound(piece, BRITISH, is_first=False)) for piece in ("Four.", "Five.")]
        await asyncio.sleep(0.1)
        for task in (*sounds, *others):
            task.cancel()
        await asyncio.wait({*sounds, *others})
        engine.may_go_on.set()
        await asyncio.sleep(0.1)
        await asyncio.wrap_future(voice.worker.submit(lambda: None))

    run(stopped())
    assert [text for text, _ in engine.said] == ["One."] and not voice.awaited


def test_the_time_of_a_piece_begins_when_the_one_before_it_is_made(engine, quick):
    async def answer():
        said, engine.seconds = AnswerVoice(ChosenVoice(lambda: engine)), 0.2
        return await asyncio.gather(*(said.sound(piece) for piece in ("One.", "Two.", "Three.", "Four.")))

    assert run(answer()) == [b"One.", b"Two.", b"Three.", b"Four."]


def test_help_ends_the_wait_for_the_engine_at_once(engine):
    async def answer():
        said = AnswerVoice(ChosenVoice(lambda: engine))
        engine.may_go_on.clear()
        waiting = [asyncio.create_task(said.sound(piece)) for piece in ("One.", "Two.")]
        await asyncio.sleep(0.05)
        said.give_help()
        ended, _ = await asyncio.wait(waiting, timeout=1)
        engine.may_go_on.set()
        return [task.result() for task in ended]

    assert run(answer()) == [None, None]


def test_an_engine_that_does_not_load_is_left_alone_for_a_while(quick):
    tries = []

    def load():
        tries.append(1)
        raise OSError("damaged")

    voice = ChosenVoice(load)
    assert run(voice.sound(LINE, BRITISH)) is None
    assert run(voice.sound(LINE, BRITISH)) is None
    assert voice.is_resting() and len(tries) <= 2


def test_a_timer_alarm_does_not_wait_behind_a_long_answer(engine):
    voice = ChosenVoice(lambda: engine)

    async def both():
        voice.prepare()
        await asyncio.wrap_future(voice.loading)
        engine.may_go_on.clear()
        answer = asyncio.create_task(voice.sound("A long answer.", BRITISH))
        await asyncio.sleep(0.05)
        began = time.monotonic()
        alarm = await voice.sound("Your timer is done.", BRITISH)
        waited = time.monotonic() - began
        engine.may_go_on.set()
        return alarm, waited, await answer

    alarm, waited, answer = run(both())
    assert alarm is None and waited < 1 and answer
    assert [text for text, _ in engine.said] == ["A long answer."]


def test_a_voice_note_in_the_making_does_not_send_an_answer_to_piper(engine):
    voice = ChosenVoice(lambda: engine)

    async def both():
        voice.prepare()
        await asyncio.wrap_future(voice.loading)
        engine.seconds = 0.5
        note = asyncio.create_task(voice.sound("A story.", BRITISH, is_in_no_hurry=True))
        await asyncio.sleep(0.05)
        return await voice.sound(LINE, BRITISH), await note

    assert all(run(both()))


def test_an_answer_that_was_stopped_does_not_make_the_next_one_wait_as_if_it_were_wanted(engine):
    voice = ChosenVoice(lambda: engine)

    async def both():
        engine.seconds = 0.5
        stopped = asyncio.create_task(voice.sound("Stopped.", BRITISH))
        await asyncio.sleep(0.1)
        stopped.cancel()
        await asyncio.wait({stopped})
        return await voice.sound(LINE, BRITISH)

    assert run(both()) == LINE.encode()


def test_an_answer_keeps_to_piper_once_the_engine_failed_and_keeps_its_voice_when_the_choice_changes(engine):
    voice = ChosenVoice(lambda: engine)

    async def answer():
        said = AnswerVoice(voice)
        assert await said.sound("One.")
        voice.wish = AMERICAN
        assert await said.sound("Two.")
        engine.error = RuntimeError("broke")
        assert await said.sound("Three.") is None and said.is_piper
        engine.error, voice.rests_until = None, 0
        assert await said.sound("Four.") is None

    run(answer())
    assert engine.said == [("One.", BRITISH), ("Two.", BRITISH)]


def test_piper_keeps_other_languages_and_everything_without_the_engine(engine):
    async def check():
        french = AnswerVoice(ChosenVoice(lambda: engine))
        assert french.pieces("One moment.", is_answer=False) == ["One moment."] and not french.is_piper
        assert french.pieces("Bonjour, je suis très content de vous voir.") and french.is_piper
        english = AnswerVoice(ChosenVoice(lambda: engine))
        english.pieces("It is raining.")
        english.pieces("Bonjour, je suis très content de vous voir.")
        assert not english.is_piper
        assert AnswerVoice(None).pieces("One. Two.") == ["One. Two."] and AnswerVoice(None).name == PIPER

    run(check())


@pytest.mark.parametrize("name", [None, "", "scottish", "piper", 3, ["british"], {}])
def test_an_unknown_voice_is_the_british_one(name):
    assert known_voice(name) == BRITISH


def test_the_wish_follows_the_brain_and_stays_when_it_is_away(engine):
    voice, answers = ChosenVoice(lambda: engine), [{"voice": "american"}, OSError(), {"voice": "odd"}]
    seen = []

    async def fetch():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def sleep(_seconds):
        seen.append(voice.wish)
        if not answers:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(voice.keep_fresh(fetch, sleep))
    assert seen == [AMERICAN, AMERICAN, BRITISH]


def files_in(folder):
    for name in (kokoro_voice.MODEL_FILE, kokoro_voice.VOICES_FILE):
        (folder / name).write_bytes(b"x")


def test_it_is_on_as_soon_as_the_files_and_packages_are_there(tmp_path, monkeypatch, engine):
    settings = {"KOKORO_MODEL": str(tmp_path)}
    monkeypatch.setattr(kokoro_voice.importlib.util, "find_spec", lambda name: object())
    assert chosen_voice_from_settings(settings) is None
    files_in(tmp_path)
    asked = []
    voice = chosen_voice_from_settings(settings, lambda folder, expressive: asked.append((folder, expressive)) or engine)
    assert voice.wish == BRITISH and not asked
    assert run(voice.sound(LINE, BRITISH)) and asked == [(tmp_path, True)]
    assert chosen_voice_from_settings({**settings, "VOICE_ENGINE": "Piper"}) is None
    assert chosen_voice_from_settings({**settings, "VOICE_ENGINE": "other"}) is None
    monkeypatch.setattr(kokoro_voice.importlib.util, "find_spec", lambda name: None)
    assert chosen_voice_from_settings(settings) is None


def samples_of(wav):
    with wave.open(io.BytesIO(wav)) as reader:
        return numpy.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2") / 32768, reader.getframerate()


def test_the_sound_is_louder_never_clipped_faded_and_ends_with_a_short_pause():
    tone = 0.9 * numpy.cos(numpy.arange(24000) / 20)
    sound, rate = samples_of(kokoro_voice.as_wav(tone, 24000, 0.2))
    assert rate == 24000 and len(sound) == 24000 + 4800
    assert abs(sound[0]) < 0.01 and not sound[-4800:].any()
    assert 0.9 < numpy.abs(sound).max() < 1
    quiet, _ = samples_of(kokoro_voice.as_wav(tone / 9, 24000, 0))
    assert numpy.abs(quiet).max() == pytest.approx(0.1 * kokoro_voice.AS_LOUD_AS_PIPER, abs=0.005)


@pytest.mark.parametrize("samples", [[], [0.0] * 100, [float("nan")] * 100])
def test_silence_and_broken_sound_count_as_a_failure(samples):
    with pytest.raises(RuntimeError):
        kokoro_voice.as_wav(numpy.array(samples), 24000, 0)


def test_a_sentence_is_followed_by_a_longer_pause_than_a_part_of_one():
    assert kokoro_voice.pause_after("It is off.") == kokoro_voice.pause_after("\"Is it off?\"") > kokoro_voice.pause_after("It is off,")


def test_the_engine_gets_a_limit_to_its_memory_that_its_session_uses():
    registered, entries, sessions = [], {}, []

    class Options:
        def add_session_config_entry(self, name, value):
            entries[name] = value

    runtime = type("Runtime", (), dict(
        OrtMemoryInfo=lambda *about: about, OrtAllocatorType=types.SimpleNamespace(ORT_ARENA_ALLOCATOR="arena"), OrtMemType=types.SimpleNamespace(DEFAULT="default"),
        OrtArenaCfg=lambda limits: limits, create_and_register_allocator=lambda memory, limits: registered.append(limits), SessionOptions=Options,
        InferenceSession=lambda path, options, providers: sessions.append(options)))
    kokoro_voice.opened_session(runtime, kokoro_voice.Path("model.onnx"))
    assert registered == [{"max_mem": 500 * 1024 * 1024, "arena_extend_strategy": 1}]
    assert entries == {"session.use_env_allocators": "1"} and len(sessions) == 1
