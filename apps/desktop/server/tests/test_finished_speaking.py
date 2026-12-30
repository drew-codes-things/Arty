import hashlib
import sys
import json
import os
import threading
import weakref
from concurrent.futures import Future
from contextlib import suppress
from itertools import islice, takewhile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import config as cfg
from process.asr_func import finished_speaking, listen, recorder
from process.asr_func.finished_speaking import FILES, FinishedSpeaking, ModelFile
from process.asr_func.listen import Ear
from process.asr_func.recorder import SAMPLERATE, Recorder
from process.asr_func.turn_watch import TurnWatch, no_watch, pcm_of
from process.asr_func.vad import VAD

HEADERS = {"X-Arty-Token": arty_server.TOKEN}
client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
BLOCK = 480
LOUD = 0.2
LOUD_PCM = 1000
ROUTE = "/listen/finished-speaking"
LONGEST_EXTRA_WAIT = 0.9
TELEVISION_DB = -22
RNG = np.random.default_rng(0)


def tone(seconds, level=LOUD, pitch=220):
    return (level * np.sin(2 * np.pi * pitch * np.arange(int(seconds * SAMPLERATE)) / SAMPLERATE)).astype("float32")


def silence(seconds):
    return np.zeros(int(seconds * SAMPLERATE), dtype="float32")


def noise(seconds, level=LOUD, below_db=0):
    return (RNG.standard_normal(int(seconds * SAMPLERATE)) * level * 10 ** (below_db / 20)).astype("float32")


class AlwaysVoice:
    def is_speech(self, pcm):
        return True


class Voice:
    def __init__(self, hears=True, breaks=False):
        self.hears = hears
        self.breaks = breaks
        self.runs = 0

    def is_speech(self, pcm):
        self.runs += 1
        if self.breaks:
            raise RuntimeError("no")
        return self.hears and bool(np.abs(np.frombuffer(pcm, dtype="int16")).max() > LOUD_PCM)


class AlwaysAfter(Voice):
    def __init__(self, seconds):
        super().__init__()
        self.quiet_runs = round(seconds * SAMPLERATE / BLOCK)

    def is_speech(self, pcm):
        return super().is_speech(pcm) or self.runs > self.quiet_runs


class Judge:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.heard = []

    def finished(self, audio):
        self.heard.append(audio)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def at_once(work, *arguments):
    done = Future()
    try:
        done.set_result(work(*arguments))
    except Exception as error:
        done.set_exception(error)
    return done


def watches(voice, judge):
    return lambda: TurnWatch(voice, judge, ask=at_once)


@pytest.fixture(autouse=True)
def no_microphone(monkeypatch):
    for module in (listen, recorder):
        monkeypatch.setattr(module, "open_input", lambda callback: object())
        monkeypatch.setattr(module, "close_input", lambda stream: None)


def feed(ear, audio):
    for start in range(0, len(audio), BLOCK):
        ear._callback(audio[start:start + BLOCK].reshape(-1, 1), None, None, None)


def drain(events):
    found = []
    while not events.empty():
        found.append(events.get())
    return found


def button(voice, judge, max_seconds=10):
    return Ear(max_seconds=max_seconds, new_watch=watches(voice, judge)).open()


def wake_ear(voice, judge):
    return Ear(VAD(SAMPLERATE, margin_db=10, speech_ms=200, silence_ms=600), max_seconds=8,
               new_watch=watches(voice, judge)).open()


def names(events):
    return [event[0] for event in events]


def test_a_finished_sentence_ends_at_the_loudness_pause():
    ear = button(Voice(), Judge(True))
    feed(ear, np.concatenate([silence(0.3), tone(1.2), silence(0.8)]))
    assert names(drain(ear.events)) == ["start"]
    feed(ear, silence(0.15))
    assert names(drain(ear.events)) == ["phrase"]


def test_the_button_waits_past_the_loudness_pause_for_an_unfinished_sentence():
    ear = button(Voice(), Judge(False))
    feed(ear, np.concatenate([tone(1.2), silence(1.4)]))
    assert names(drain(ear.events)) == ["start"]
    feed(ear, silence(0.4))
    assert names(drain(ear.events)) == ["phrase"]


def test_a_few_words_after_a_thinking_pause_stay_in_the_request():
    judge = Judge(False, False, False, True)
    ear = button(Voice(), judge)
    feed(ear, np.concatenate([tone(1), silence(1.1), tone(0.3), silence(0.45)]))
    [_start, (_name, audio)] = drain(ear.events)
    assert len(audio) / SAMPLERATE > 2.6


def test_an_answer_from_before_they_carried_on_is_ignored():
    late, never = Future(), Future()
    asked = [late, never]
    ear = Ear(new_watch=lambda: TurnWatch(Voice(), Judge(False), ask=lambda work, audio: asked.pop(0))).open()
    feed(ear, np.concatenate([tone(1), silence(0.4)]))
    feed(ear, tone(0.5))
    late.set_result(False)
    feed(ear, np.concatenate([tone(0.5), silence(0.95)]))
    assert names(drain(ear.events)) == ["start", "phrase"]


def test_a_pause_they_talked_past_adds_no_wait_to_the_next_one():
    ear = Ear(new_watch=watches(AlwaysAfter(1.4), Judge(False))).open()
    feed(ear, np.concatenate([tone(1), silence(0.4), tone(1), silence(0.95)]))
    assert names(drain(ear.events)) == ["start", "phrase"]


def test_the_judge_runs_off_the_sound_thread():
    ran_on = []
    sound_went_on = threading.Event()

    class Slow(Judge):
        def finished(self, audio):
            ran_on.append(threading.current_thread())
            return sound_went_on.wait(timeout=5)

    watch = TurnWatch(Voice(), Slow(True))
    for _ in range(20):
        watch.is_over(tone(0.03), False)
    for _ in range(11):
        watch.is_over(silence(0.03), False)
    sound_went_on.set()
    assert watch.answer.result(timeout=5) is True
    assert ran_on and ran_on[0] is not threading.current_thread()


def test_the_judge_never_gets_more_than_its_last_eight_seconds():
    judge = Judge(True)
    ear = button(Voice(), judge, max_seconds=15)
    feed(ear, np.concatenate([tone(11), silence(0.45)]))
    assert 7.9 < len(judge.heard[0]) / 2 / SAMPLERATE <= 8


@pytest.mark.parametrize("voice", [Voice(hears=False), Voice(breaks=True)])
def test_with_no_voice_found_the_loudness_rule_decides_as_before(voice):
    sound = np.concatenate([tone(1.2), silence(0.8)])
    ear, plain = button(voice, Judge(True)), Ear(max_seconds=10).open()
    for each in (ear, plain):
        feed(each, sound)
        assert names(drain(each.events)) == ["start"]
        feed(each, silence(0.15))
    [(_, audio)], [(_, expected)] = drain(ear.events), drain(plain.events)
    assert np.array_equal(audio, expected)


def test_a_failing_judge_leaves_the_turn_to_the_quiet_after_it(capsys):
    judge = Judge(RuntimeError("no"))
    ear = button(Voice(), judge)
    feed(ear, np.concatenate([tone(1.2), silence(0.7)]))
    assert names(drain(ear.events)) == ["start"]
    feed(ear, silence(0.2))
    assert names(drain(ear.events)) == ["phrase"]
    assert len(judge.heard) == 1
    assert "end-of-turn model failed" in capsys.readouterr().out


def test_an_unfinished_answer_does_not_outlive_a_failing_judge():
    ear = button(Voice(), Judge(False, RuntimeError("no")))
    feed(ear, np.concatenate([tone(1.2), silence(0.95)]))
    assert names(drain(ear.events)) == ["start", "phrase"]


def test_an_unfinished_answer_does_not_outlive_a_failing_voice_detector():
    voice = Voice()
    ear = button(voice, Judge(False))
    feed(ear, np.concatenate([tone(1.2), silence(0.5)]))
    voice.breaks = True
    feed(ear, silence(0.45))
    assert names(drain(ear.events)) == ["start", "phrase"]


def test_the_wake_ear_still_hears_what_follows_a_finished_sentence():
    ear = wake_ear(Voice(), Judge(True))
    feed(ear, np.concatenate([silence(1.5), tone(0.8), silence(0.7), tone(1), silence(0.7)]))
    assert names(drain(ear.events)) == ["start", "phrase", "start", "phrase"]


def test_the_wake_ear_hears_the_rest_when_the_extra_wait_runs_out_mid_sentence():
    ear = wake_ear(Voice(), Judge(False, False, False, False, True))
    feed(ear, np.concatenate([silence(1.5), tone(0.8), silence(1), tone(2), silence(1.6)]))
    assert names(drain(ear.events)) == ["start", "phrase", "start", "phrase"]


def test_pressing_the_button_again_ends_it_during_the_extra_wait():
    ear = button(Voice(), Judge(False))
    feed(ear, np.concatenate([tone(1.2), silence(1.2)]))
    assert names(drain(ear.events)) == ["start"]
    ear.finish()
    feed(ear, silence(0.03))
    assert names(drain(ear.events)) == ["phrase"]


def test_the_wake_ear_never_keeps_more_than_its_limit():
    ear = wake_ear(Voice(), Judge(False))
    feed(ear, np.concatenate([silence(1.5), tone(9)]))
    [_start, (_name, audio), *_rest] = drain(ear.events)
    assert len(audio) == 8 * SAMPLERATE - 8 * SAMPLERATE % BLOCK + BLOCK


def test_the_models_hear_the_sound_from_just_before_the_wake_ear_noticed():
    voice, judge = Voice(), Judge(True)
    ear = wake_ear(voice, judge)
    feed(ear, np.concatenate([silence(1.5), tone(0.8), silence(0.7)]))
    [_start, (_name, audio)] = drain(ear.events)
    assert voice.runs == len(audio) / BLOCK
    assert judge.heard[0] == pcm_of(audio)[:len(judge.heard[0])]


def test_too_little_speech_is_never_judged_and_adds_no_wait():
    judge = Judge(False)
    ear = button(Voice(), judge)
    feed(ear, np.concatenate([tone(0.27), silence(0.95)]))
    assert names(drain(ear.events)) == ["start", "phrase"]
    assert judge.heard == []


def test_sound_past_full_scale_is_clipped_not_wrapped():
    assert np.frombuffer(pcm_of(np.array([2.0, -2.0, 1.0, 0.0], dtype="float32")), "int16").tolist() == [32767, -32767, 32767, 0]


SOUNDS = {
    "television": lambda: [noise(1.5), noise(14, below_db=TELEVISION_DB)],
    "television with gaps": lambda: [noise(1.5)] + [noise(0.5, below_db=TELEVISION_DB), silence(0.5)] * 12,
    "fan": lambda: [noise(1.5), noise(14, level=0.004)],
    "echo": lambda: [noise(1.5) + noise(1.5, level=0.02), noise(14, level=0.02)],
    "whisper": lambda: [noise(1.5, level=0.015), silence(14)],
    "long pause": lambda: [noise(1.5), silence(1.2), noise(6), silence(4)],
    "many pauses": lambda: [noise(1), silence(1.2)] * 6,
}
TELEVISION = LOUD * 10 ** (TELEVISION_DB / 20)
ROOMS = {"television": TELEVISION, "television with gaps": TELEVISION, "fan": 0.004, "echo": 0.02, "whisper": 0.0005,
         "long pause": 0.0005, "many pauses": 0.0005}


def button_end(sound, new_watch):
    ear = Ear(max_seconds=15, new_watch=new_watch).open()
    return first_end(lambda block: feed(ear, block), ear.events, sound)


def wake_end(sound, new_watch):
    ear = Ear(VAD(SAMPLERATE, margin_db=10, speech_ms=200, silence_ms=600), max_seconds=15, new_watch=new_watch).open()
    return first_end(lambda block: feed(ear, block), ear.events, sound)


def talking_over_end(sound, new_watch):
    listener = Recorder()
    listener.start(VAD(SAMPLERATE, speech_ms=300, silence_ms=800), new_watch)
    return first_end(listener._analyse, listener.events, sound)


def first_end(listen_to, events, sound):
    for start in range(0, len(sound), BLOCK):
        listen_to(sound[start:start + BLOCK])
        if any(event == "end" or event[0] == "phrase" for event in drain(events)):
            return (start + BLOCK) / SAMPLERATE
    return None


@pytest.mark.parametrize("judge", [True, False], ids=["finished", "unfinished"])
@pytest.mark.parametrize("voice", [AlwaysVoice, Voice], ids=["all is a voice", "loud is a voice"])
@pytest.mark.parametrize("end_of", [button_end, wake_end, talking_over_end])
@pytest.mark.parametrize("sound", SOUNDS)
def test_it_never_listens_longer_than_by_loudness_plus_one_small_wait(sound, end_of, voice, judge):
    heard = np.concatenate([noise(1.5, level=ROOMS[sound]), *SOUNDS[sound]()])
    by_loudness = end_of(heard, no_watch)
    watched = end_of(heard, watches(voice(), Judge(judge)))
    assert by_loudness is not None and watched is not None
    assert by_loudness <= watched <= by_loudness + LONGEST_EXTRA_WAIT + 1e-6


@pytest.mark.parametrize("judge", [True, False], ids=["finished", "unfinished"])
def test_a_television_after_the_request_does_not_keep_the_button_listening(judge):
    heard = np.concatenate([noise(1.5), noise(14, below_db=TELEVISION_DB)])
    assert button_end(heard, watches(AlwaysVoice(), Judge(judge))) == pytest.approx(2.4)


def kept_track_of(made):
    def new_watch():
        watch = TurnWatch(Voice(), Judge(False), ask=at_once)
        made.append(weakref.ref(watch))
        return watch
    return new_watch


def test_no_sound_is_kept_after_talking_over_stops():
    made = []
    listener = Recorder()
    listener.start(VAD(SAMPLERATE), kept_track_of(made))
    listener._analyse(np.concatenate([silence(1.5), tone(1)]))
    assert made[0]() is not None
    listener.stop()
    assert made[0]() is None


def test_no_sound_is_kept_by_the_models_after_a_phrase_is_handed_over():
    made = []
    ear = Ear(new_watch=kept_track_of(made)).open()
    feed(ear, tone(1))
    assert made[0]() is not None
    ear.finish()
    feed(ear, silence(0.03))
    assert made[0]() is None


def test_no_sound_is_kept_by_the_models_after_talking_over_ends():
    made = []
    listener = Recorder()
    listener.start(VAD(SAMPLERATE), kept_track_of(made))
    listener._analyse(np.concatenate([silence(1.5), tone(1)]))
    assert made[0]() is not None
    listener._analyse(silence(2))
    assert "end" in drain(listener.events)
    assert made[0]() is None


def closing_fails(stream):
    raise OSError("the microphone is gone")


@pytest.mark.parametrize("closing", [lambda stream: None, closing_fails], ids=["closed", "closing fails"])
@pytest.mark.parametrize("vad", [None, lambda: VAD(SAMPLERATE, margin_db=10, speech_ms=200, silence_ms=600)],
                         ids=["button", "wake word"])
def test_no_sound_is_kept_after_an_ear_is_closed(monkeypatch, vad, closing):
    made = []
    ear = Ear(vad and vad(), new_watch=kept_track_of(made)).open()
    feed(ear, np.concatenate([silence(1.5), tone(0.6), silence(0.7), tone(0.4)]))
    assert made and all(watch() is not None for watch in made)
    monkeypatch.setattr(listen, "close_input", closing)
    with suppress(OSError):
        ear.close()
    assert [watch() for watch in made] == [None] * len(made)
    assert (ear._phrase, ear._resumed, len(ear._preroll), len(ear._pending)) == (None, None, 0, 0)


def test_no_recording_is_kept_when_closing_the_microphone_fails(monkeypatch):
    made = []
    listener = Recorder()
    listener.start(VAD(SAMPLERATE), kept_track_of(made))
    listener._frames.put(tone(1).reshape(-1, 1))
    listener._analyse(np.concatenate([silence(1.5), tone(1)]))
    monkeypatch.setattr(recorder, "close_input", closing_fails)
    with pytest.raises(OSError):
        listener.stop()
    assert (listener._frames, made[0](), len(listener._pending)) == (None, None, 0)
    assert not listener.is_recording and not listener.is_monitoring
    assert listener.start()


@pytest.fixture
def server_with_models(monkeypatch):
    callbacks = []

    def opened(callback):
        callbacks.append(callback)
        return object()

    for module in (listen, recorder):
        monkeypatch.setattr(module, "open_input", opened)
    monkeypatch.setattr(arty_server, "FINISHED", SimpleNamespace(watch_maker=lambda: watches(Voice(), Judge(False))))
    monkeypatch.setattr(arty_server, "HEARING", SimpleNamespace(prompt=lambda *words: ""))
    monkeypatch.setattr(arty_server, "WAKE_LIST", SimpleNamespace(words=lambda: ["arty"]))
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    monkeypatch.setattr(arty_server, "transcribe_audio", lambda *_args, **_options: "arty, stop")
    monkeypatch.setattr(arty_server, "transcribe_file", lambda *_args: "stop")
    monkeypatch.setattr(arty_server, "_reply_to", lambda *_args, **_options: iter(['{"type": "reply"}']))

    def hear(sound):
        for start in range(0, len(sound), BLOCK):
            callbacks[-1](sound[start:start + BLOCK].reshape(-1, 1), None, None, None)

    return hear


@pytest.mark.parametrize("stream", ["_auto_stream", "_wake_stream", "_barge_stream"])
def test_every_way_of_listening_waits_for_an_unfinished_sentence(server_with_models, stream):
    said = (json.loads(line)["type"] for line in getattr(arty_server, stream)(15))
    assert next(said) == "armed"
    server_with_models(np.concatenate([silence(1.5), tone(1.2), silence(1.4)]))
    assert next(kind for kind in said if kind != "speech") == "waiting"
    server_with_models(silence(0.5))
    assert "reply" in islice(said, 8)


CALL_LEVEL = 0.2
REQUEST_LEVEL = 0.4
BETWEEN_LEVELS = 0.3
PAUSES = (0.3, 0.5, 0.7, 0.9, 1.1, 1.3, 1.5, 2.0)
REQUESTS = (0.5, 1.0, 2.5, 4.0)


def steady(seconds, level):
    return np.full(int(seconds * SAMPLERATE), level, dtype="float32")


def called(pause, *request):
    return np.concatenate([silence(1.5), steady(0.6, CALL_LEVEL), silence(pause), *request, silence(3)])


def last_phrase(sound, new_watch):
    ear = Ear(VAD(SAMPLERATE, margin_db=10, speech_ms=200, silence_ms=600), max_seconds=15, new_watch=new_watch).open()
    last = None
    for start in range(0, len(sound), BLOCK):
        feed(ear, sound[start:start + BLOCK])
        for event in drain(ear.events):
            if event[0] == "phrase":
                last = ((start + BLOCK) / SAMPLERATE, event[1])
    return last


def written_down(_model, audio, **_options):
    loudness = np.abs(audio)
    has_call = ((loudness > CALL_LEVEL / 2) & (loudness < BETWEEN_LEVELS)).any()
    seconds = (loudness > BETWEEN_LEVELS).sum() / SAMPLERATE
    return " ".join((["arty,"] if has_call else []) + ([f"{seconds:.1f} seconds"] if seconds else []))


@pytest.fixture
def answered(server_with_models, monkeypatch):
    def answer(sound, judge, write_down=written_down):
        requests = []
        monkeypatch.setattr(arty_server, "FINISHED", SimpleNamespace(watch_maker=lambda: watches(Voice(), Judge(judge))))
        monkeypatch.setattr(arty_server, "transcribe_audio", write_down)
        monkeypatch.setattr(arty_server, "_reply_to", lambda request, **_options: requests.append(request) or iter(()))
        said = (json.loads(line)["type"] for line in arty_server._wake_stream(15))
        assert next(said) == "armed"
        server_with_models(sound)
        kinds = list(islice(takewhile(lambda kind: kind != "waiting", said), 8))
        return kinds, requests

    return answer


@pytest.mark.parametrize("judge", [True, False], ids=["finished", "unfinished"])
@pytest.mark.parametrize("request_seconds", REQUESTS)
@pytest.mark.parametrize("pause", PAUSES)
def test_a_pause_after_the_wake_word_never_cuts_the_request(answered, pause, request_seconds, judge):
    sound = called(pause, steady(request_seconds, REQUEST_LEVEL))
    _kinds, requests = answered(sound, judge)
    assert requests == [f"{request_seconds:.1f} seconds"]


@pytest.mark.parametrize("judge", [True, False], ids=["finished", "unfinished"])
@pytest.mark.parametrize("request_seconds", REQUESTS)
@pytest.mark.parametrize("pause", PAUSES)
def test_a_request_after_the_wake_word_is_heard_as_by_loudness_plus_one_small_wait(pause, request_seconds, judge):
    sound = called(pause, steady(request_seconds, REQUEST_LEVEL))
    by_loudness, plain = last_phrase(sound, no_watch)
    watched, audio = last_phrase(sound, watches(Voice(), Judge(judge)))
    assert by_loudness <= watched <= by_loudness + LONGEST_EXTRA_WAIT + 1e-6
    assert np.array_equal(audio[:len(plain)], plain)


def test_a_few_more_words_still_fit_in_a_request_said_with_the_wake_word(answered):
    request = [steady(1, REQUEST_LEVEL), silence(0.8), steady(0.4, REQUEST_LEVEL)]
    assert answered(called(0.1, *request), False) == ([], ["1.4 seconds"])


def test_a_short_sound_before_the_request_does_not_cut_it(answered):
    def only_words(model, audio, **options):
        text = written_down(model, audio, **options)
        return "" if text == "0.3 seconds" else text

    request = [steady(0.3, REQUEST_LEVEL), silence(0.8), steady(2.5, REQUEST_LEVEL)]
    _kinds, requests = answered(called(2, *request), False, only_words)
    assert requests == ["2.5 seconds"]


def test_a_request_is_still_answered_when_the_longer_sound_cannot_be_written_down(answered):
    def nothing_after_the_pause(model, audio, **options):
        text = written_down(model, audio, **options)
        return "" if "1.4" in text else text

    request = [steady(1, REQUEST_LEVEL), silence(0.8), steady(0.4, REQUEST_LEVEL)]
    assert answered(called(0.1, *request), False, nothing_after_the_pause) == ([], ["1.0 seconds"])


def test_the_models_hear_all_of_a_request_that_began_during_the_extra_wait():
    judge = Judge(False)
    _end, audio = last_phrase(called(0.7, steady(1, REQUEST_LEVEL)), watches(Voice(), judge))
    assert judge.heard[-1] == pcm_of(audio)[:len(judge.heard[-1])]


def test_a_second_pause_during_the_extra_wait_ends_both_phrases():
    ear = wake_ear(Voice(), Judge(False))
    feed(ear, np.concatenate([silence(1.5), tone(0.6), silence(0.63), tone(0.24), silence(3)]))
    [_start, first, _second_start, second] = drain(ear.events)
    assert (first[0], second[0]) == ("phrase", "phrase")
    assert np.abs(second[1]).max() == pytest.approx(LOUD, rel=0.01)


def test_talking_over_ends_by_the_same_rule():
    listener = Recorder()
    listener.start(VAD(SAMPLERATE, speech_ms=220, silence_ms=800), watches(Voice(), Judge(False)))
    listener._analyse(np.concatenate([silence(1.5), tone(1.2), silence(1.4)]))
    assert drain(listener.events) == ["start"]
    listener._analyse(silence(0.4))
    assert "end" in drain(listener.events)


@pytest.mark.parametrize("room", [silence(20), tone(20, level=0.02)], ids=["silence", "steady hum"])
def test_neither_model_runs_while_the_wake_ear_hears_nobody(room):
    voice, judge = Voice(), Judge(True)
    ear = wake_ear(voice, judge)
    feed(ear, room)
    assert (voice.runs, judge.heard, drain(ear.events)) == (0, [], [])


def test_neither_model_runs_while_the_button_hears_silence():
    voice, judge = Voice(), Judge(True)
    ear = button(voice, judge)
    feed(ear, silence(9))
    assert (voice.runs, judge.heard) == (0, [])


@pytest.fixture
def own_folder(monkeypatch, tmp_path):
    settings = tmp_path / "arty_config.yaml"
    settings.write_text("listen:\n  max_seconds: 15\n", encoding="utf-8")
    monkeypatch.setattr(cfg, "CONFIG_PATH", settings)
    monkeypatch.setattr(cfg, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(cfg, "REPO_ROOT", tmp_path / "app")
    monkeypatch.setattr(cfg, "_value_overrides", {})
    return tmp_path


def put_files(monkeypatch, folder, wrong=False):
    contents = b"made up"
    checksum = hashlib.sha256(b"other" if wrong else contents).hexdigest()
    voice, turn = (ModelFile(file.name, checksum) for file in FILES)
    monkeypatch.setattr(finished_speaking, "VOICE_FILE", voice)
    monkeypatch.setattr(finished_speaking, "TURN_FILE", turn)
    monkeypatch.setattr(finished_speaking, "FILES", (voice, turn))
    place = folder / "models" / "turn"
    place.mkdir(parents=True)
    for file in (voice, turn):
        (place / file.name).write_bytes(contents)


def stand_ins(voice=Voice, judge=Judge(True)):
    return FinishedSpeaking(open_voice=lambda path: voice, open_turn=lambda path: judge)


def test_without_the_files_it_stays_simple_and_says_so_once(own_folder, capsys):
    finished = stand_ins()
    state = finished.state()
    assert (state["choice"], state["using"]) == ("automatic", "simple")
    assert "silero_vad.onnx and smart-turn-v3.2-cpu.onnx are not on this computer" in state["line"]
    assert "does not offer a download yet" in state["line"]
    assert [(file["size"], file["offered"], file["present"]) for file in state["files"]] == [(None, False, False)] * 2
    assert finished.watch_maker()() is None
    assert capsys.readouterr().out.splitlines() == [f"[listen] noticing when you have finished speaking. {state['line']}"]


def test_with_the_files_it_is_automatic(own_folder, monkeypatch):
    put_files(monkeypatch, own_folder)
    finished = stand_ins()
    assert finished.state()["using"] == "automatic"
    make = finished.watch_maker()
    assert isinstance(make(), TurnWatch) and make() is not make()


def test_a_file_with_another_checksum_is_never_opened(own_folder, monkeypatch):
    put_files(monkeypatch, own_folder, wrong=True)
    finished = FinishedSpeaking(open_voice=pytest.fail, open_turn=pytest.fail)
    state = finished.state()
    assert state["using"] == "simple" and "not the file Arty expects" in state["line"]


def test_a_file_that_cannot_be_opened_leaves_it_simple(own_folder, monkeypatch, capsys):
    def broken(path):
        raise RuntimeError("no")

    put_files(monkeypatch, own_folder)
    state = FinishedSpeaking(open_voice=broken, open_turn=broken).state()
    assert state["using"] == "simple"
    assert state["line"] == "Simple, by how loud it is: the files could not be opened."
    assert capsys.readouterr().out == f"[listen] noticing when you have finished speaking. {state['line']} (RuntimeError)\n"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a folder this user cannot open")
def test_a_models_folder_that_cannot_be_read_leaves_it_simple(own_folder, monkeypatch):
    put_files(monkeypatch, own_folder)
    monkeypatch.setattr(arty_server, "FINISHED", stand_ins())
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    monkeypatch.setattr(arty_server, "warmup_tts", lambda: None)
    answering = TestClient(arty_server.app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
    models = own_folder / "models"
    models.chmod(0)
    try:
        shown = answering.get(ROUTE, headers=HEADERS)
        warmed = answering.post("/warmup", headers=HEADERS)
    finally:
        models.chmod(0o700)
    assert (shown.status_code, warmed.status_code) == (200, 200)
    assert shown.json()["using"] == "simple"
    assert [file["present"] for file in shown.json()["files"]] == [False, False]


def test_the_window_can_choose_simple_and_it_is_kept(own_folder, monkeypatch):
    put_files(monkeypatch, own_folder)
    monkeypatch.setattr(arty_server, "FINISHED", stand_ins())
    assert client.get(ROUTE, headers=HEADERS).json()["using"] == "automatic"
    answer = client.put(ROUTE, json={"choice": "simple"}, headers=HEADERS).json()
    assert (answer["choice"], answer["using"]) == ("simple", "simple")
    assert "finished_speaking: \"simple\"" in cfg.CONFIG_PATH.read_text(encoding="utf-8")
    assert arty_server.FINISHED.watch_maker()() is None


def test_the_setting_needs_the_window_and_one_of_the_two_choices(own_folder):
    assert client.get(ROUTE).status_code == 403
    assert client.put(ROUTE, json={"choice": "simple"}).status_code == 403
    assert client.put(ROUTE, json={"choice": "guess"}, headers=HEADERS).status_code == 422


def test_the_models_wanted_are_the_ones_the_room_assistant_pins():
    script = (Path(__file__).resolve().parents[4] / "voice" / "fetch-models.sh").read_text(encoding="utf-8")
    for file in FILES:
        assert file.name in script and file.sha256 in script
