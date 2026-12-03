import os
import sys
import threading
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import arty_voice
from lazy_model import LazyModel

IDLE_SECONDS = 300


class Clock:

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Loader:

    def __init__(self, delay: threading.Event | None = None):
        self.calls = 0
        self.delay = delay
        self.started = threading.Event()

    def __call__(self):
        self.calls += 1
        self.started.set()
        if self.delay is not None:
            self.delay.wait(5)
        return object()


def lazy(loader=None, clock=None, idle=IDLE_SECONDS) -> LazyModel:
    return LazyModel(loader or Loader(), idle, clock=clock or Clock(), trim=lambda: None)


def test_nothing_is_loaded_until_first_use():
    loader = Loader()
    model = lazy(loader)
    assert loader.calls == 0
    assert not model.loaded
    model.use(lambda loaded: None)
    assert loader.calls == 1
    assert model.loaded


def test_a_second_use_reuses_the_loaded_model():
    loader = Loader()
    model = lazy(loader)
    seen = [model.use(lambda loaded: loaded) for _ in range(3)]
    assert loader.calls == 1
    assert seen[0] is seen[1] is seen[2]


def test_unloads_after_the_idle_time_and_loads_again_on_next_use():
    loader, clock = Loader(), Clock()
    model = lazy(loader, clock)
    model.use(lambda loaded: None)
    clock.now += IDLE_SECONDS - 1
    assert not model.unload_if_idle()
    assert model.loaded
    clock.now += 2
    assert model.unload_if_idle()
    assert not model.loaded
    model.use(lambda loaded: None)
    assert loader.calls == 2


def test_use_restarts_the_idle_countdown():
    clock = Clock()
    model = lazy(clock=clock)
    model.use(lambda loaded: None)
    clock.now += IDLE_SECONDS - 1
    model.use(lambda loaded: None)
    clock.now += IDLE_SECONDS - 1
    assert not model.unload_if_idle()


def test_unloading_drops_the_reference_and_trims_memory():
    trimmed = []
    model = LazyModel(Loader(), IDLE_SECONDS, clock=Clock(), trim=lambda: trimmed.append(True))
    model.use(lambda loaded: None)
    model.unload_if_idle(force=True)
    assert trimmed == [True]
    assert model.loaded is False


def test_a_zero_idle_time_never_unloads():
    clock = Clock()
    model = lazy(clock=clock, idle=0)
    model.use(lambda loaded: None)
    clock.now += 10 ** 6
    assert not model.unload_if_idle()
    assert model.loaded


def test_racing_first_uses_load_once():
    release = threading.Event()
    loader = Loader(release)
    model = lazy(loader)
    results = []
    threads = [threading.Thread(target=lambda: results.append(model.use(lambda loaded: loaded))) for _ in range(6)]
    for thread in threads:
        thread.start()
    loader.started.wait(5)
    release.set()
    for thread in threads:
        thread.join(5)
    assert loader.calls == 1
    assert len(results) == 6
    assert len({id(result) for result in results}) == 1


def test_a_model_in_use_is_not_unloaded_under_the_caller():
    clock = Clock()
    model = lazy(clock=clock)
    entered, leave = threading.Event(), threading.Event()
    outcome = []

    def work(loaded):
        entered.set()
        leave.wait(5)
        outcome.append(model.loaded)

    user = threading.Thread(target=lambda: model.use(work))
    user.start()
    entered.wait(5)
    clock.now += IDLE_SECONDS * 2
    unloader = threading.Thread(target=model.unload_if_idle)
    unloader.start()
    leave.set()
    user.join(5)
    unloader.join(5)
    assert outcome == [True]


def test_a_failed_load_is_retried_on_the_next_use():
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("disk")
        return object()

    model = lazy(flaky)
    try:
        model.use(lambda loaded: None)
    except OSError:
        pass
    model.use(lambda loaded: None)
    assert len(attempts) == 2
    assert model.loaded


def test_the_idle_unload_default_is_five_minutes():
    assert arty_voice.COMMAND_IDLE_UNLOAD_SECONDS == IDLE_SECONDS


def make_senses(monkeypatch, loads):
    class FakeModel:
        def __init__(self, name, **options):
            loads.append(name)

        def transcribe(self, audio, **options):
            return [], None

    class FakeVoice:
        def __init__(self, path, expressive):
            pass

    monkeypatch.setattr(arty_voice, "WhisperModel", FakeModel)
    monkeypatch.setattr(arty_voice, "Voice", FakeVoice)
    return arty_voice.Senses()


def test_senses_keeps_the_wake_model_loaded_and_leaves_the_command_model_for_later(monkeypatch):
    loads = []
    senses = make_senses(monkeypatch, loads)
    assert loads == [arty_voice.WAKE_MODEL, arty_voice.COMMAND_MODEL]
    assert senses.wake_model.loaded
    assert not senses.command_model.loaded
    senses.transcribe(senses.command_model, b"\x00\x00" * 10, 2)
    senses.transcribe(senses.command_model, b"\x00\x00" * 10, 2)
    assert loads.count(arty_voice.COMMAND_MODEL) == 2


def test_senses_command_model_unloads_when_idle_and_the_wake_model_stays(monkeypatch):
    loads = []
    senses = make_senses(monkeypatch, loads)
    senses.transcribe(senses.command_model, b"\x00\x00" * 10, 2)
    senses.command_model.unload_if_idle(force=True)
    assert not senses.command_model.loaded
    assert senses.wake_model.loaded
    senses.transcribe(senses.command_model, b"\x00\x00" * 10, 2)
    assert loads.count(arty_voice.COMMAND_MODEL) == 3


def test_a_command_model_that_cannot_load_stops_start_up(monkeypatch):
    class FakeModel:
        def __init__(self, name, **options):
            if name == arty_voice.COMMAND_MODEL:
                raise RuntimeError("no such model")

    monkeypatch.setattr(arty_voice, "WhisperModel", FakeModel)
    monkeypatch.setattr(arty_voice, "Voice", lambda *arguments: None)
    with pytest.raises(RuntimeError, match="no such model"):
        arty_voice.Senses()


def test_a_zero_idle_time_keeps_the_command_model_loaded_from_start_up(monkeypatch):
    loads = []
    monkeypatch.setattr(arty_voice, "COMMAND_IDLE_UNLOAD_SECONDS", 0)
    senses = make_senses(monkeypatch, loads)
    assert senses.command_model.loaded
    assert loads.count(arty_voice.COMMAND_MODEL) == 1
