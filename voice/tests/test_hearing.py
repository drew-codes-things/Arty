import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import pytest

from hearing import (PRIMER_MAX_CHARS, REFRESH_SECONDS, HearingPrimer, RouteMissing, clean_words, compose_primer,
                     hearing_setting)
from lazy_model import LazyModel

WAKE = "Hey Arty. Arty on. Arty off."


def test_names_come_before_the_wake_phrases_so_truncation_keeps_the_wake_phrases():
    assert compose_primer(["Robin", "Nova"], WAKE) == f"Robin. Nova. {WAKE}"


def test_no_names_leaves_just_the_fixed_text():
    assert compose_primer([], WAKE) == WAKE


def test_nothing_at_all_is_no_prompt():
    assert compose_primer([], "") is None
    assert compose_primer([], None) is None


def test_repeated_names_are_dropped_whatever_their_case():
    assert clean_words(["Robin", "robin", " ROBIN ", "Nova"]) == ["Robin", "Nova"]


def test_the_prompt_never_passes_the_length_cap():
    names = [f"Name{index:03d}{'x' * 20}" for index in range(200)]
    prompt = compose_primer(names, WAKE)
    assert len(prompt) <= PRIMER_MAX_CHARS
    assert prompt.endswith(WAKE)


def test_a_small_cap_keeps_whole_names_only():
    prompt = compose_primer(["Alpha", "Bravo", "Charlie"], "", max_chars=16)
    assert prompt == "Alpha. Bravo."


def test_garbage_from_the_brain_is_ignored():
    assert clean_words(None) == []
    assert clean_words("Robin") == []
    assert clean_words(["", "  ", "Robin"]) == ["Robin"]


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def run(coroutine):
    return asyncio.run(coroutine)


def test_the_words_are_fetched_once_then_only_when_due():
    clock, fetched = Clock(), []

    async def fetch():
        fetched.append(clock.now)
        return ["Robin"]

    primer = HearingPrimer(fetch, clock, refresh_seconds=900)
    assert primer.due()
    assert run(primer.refresh())
    assert not primer.due()
    clock.now += 899
    assert not primer.due()
    clock.now += 2
    assert primer.due()
    assert fetched == [100.0]
    assert primer.prompt(WAKE) == f"Robin. {WAKE}"


def test_a_failed_refresh_keeps_the_old_words_and_logs_no_names(caplog):
    outcomes = [["Robin"], RuntimeError("Robin secret-detail")]

    async def fetch():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    primer = HearingPrimer(fetch, Clock())
    assert run(primer.refresh())
    with caplog.at_level(logging.INFO, logger="arty-voice"):
        assert not run(primer.refresh())
    assert primer.words == ["Robin"]
    assert "Robin" not in caplog.text
    assert "secret-detail" not in caplog.text


def test_a_successful_refresh_logs_only_the_count(caplog):
    async def fetch():
        return ["Robin", "Nova"]

    with caplog.at_level(logging.INFO, logger="arty-voice"):
        run(HearingPrimer(fetch, Clock()).refresh())
    assert "2 names" in caplog.text
    assert "Robin" not in caplog.text and "Nova" not in caplog.text


def test_without_a_source_nothing_is_fetched_and_the_loop_ends():
    primer = HearingPrimer()
    assert not run(primer.refresh())
    run(primer.keep_fresh())
    assert primer.prompt(WAKE) == WAKE


def test_the_loop_waits_the_refresh_interval_between_fetches():
    sleeps = []

    async def fetch():
        return ["Robin"]

    async def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    primer = HearingPrimer(fetch, Clock(), refresh_seconds=900)
    with pytest.raises(asyncio.CancelledError):
        run(primer.keep_fresh(sleep))
    assert sleeps == [900, 900]


@pytest.mark.parametrize("value,expected", [("on", True), ("off", False), ("false", False), ("", True)])
def test_the_hearing_setting_defaults_on(value, expected):
    assert hearing_setting({"HEARING_WORDS": value}) is expected
    assert hearing_setting({}) is True


def test_failures_back_off_one_five_then_fifteen_minutes(caplog):
    async def fetch():
        raise RuntimeError("down")

    primer = HearingPrimer(fetch, Clock(), refresh_seconds=900)
    waits = []
    for _ in range(5):
        run(primer.refresh())
        waits.append(primer.wait_seconds())
    assert waits == [60, 300, 900, 900, 900]


def test_a_down_brain_is_logged_once_and_the_recovery_once(caplog):
    outcomes = [RuntimeError("x"), RuntimeError("x"), RuntimeError("x"), ["Robin"]]

    async def fetch():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    primer = HearingPrimer(fetch, Clock())
    with caplog.at_level(logging.INFO, logger="arty-voice"):
        for _ in range(4):
            run(primer.refresh())
    assert caplog.text.count("couldn't refresh") == 1
    assert caplog.text.count("are back") == 1
    assert primer.wait_seconds() == REFRESH_SECONDS


def test_a_brain_without_the_route_is_asked_again_only_after_the_full_interval(caplog):
    async def fetch():
        raise RouteMissing()

    primer = HearingPrimer(fetch, Clock())
    with caplog.at_level(logging.INFO, logger="arty-voice"):
        for _ in range(3):
            run(primer.refresh())
    assert primer.wait_seconds() == REFRESH_SECONDS
    assert caplog.text.count("no hearing words route") == 1


def test_names_stay_out_of_the_wake_check_prompt_and_go_into_the_command_prompt():
    import types
    sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))
    os.environ.setdefault("HUB_TOKEN", "hub-test")
    os.environ.setdefault("ARTY_API_KEY", "brain-test")
    import arty_voice

    prompts = []

    class Model:
        def transcribe(self, audio, **options):
            prompts.append(options["initial_prompt"])
            return [], None

    senses = arty_voice.Senses.__new__(arty_voice.Senses)
    senses.hearing = HearingPrimer()
    senses.hearing.words = ["Robin"]
    model = LazyModel(Model, 0)
    senses.transcribe(model, bytes(3200), 1, WAKE, False)
    senses.transcribe(model, bytes(3200), 2, "")
    assert prompts == [WAKE, "Robin."]
