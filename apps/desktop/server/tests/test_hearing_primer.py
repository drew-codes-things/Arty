import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from process.asr_func.primer import PRIMER_MAX_CHARS, HearingPrimer, clean_words, compose_primer

WAKE = "Arty."


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def inline(work):
    work()


def test_names_come_before_the_wake_word():
    assert compose_primer(["Robin", "Nova"], WAKE) == "Robin. Nova. Arty."


def test_no_names_and_no_fixed_text_is_no_prompt():
    assert compose_primer([], None) is None


def test_repeated_names_are_dropped_whatever_their_case():
    assert clean_words(["Robin", "ROBIN", " robin "]) == ["Robin"]


def test_garbage_is_ignored():
    assert clean_words(None) == []
    assert clean_words({"a": 1}) == []


def test_the_prompt_never_passes_the_cap_and_keeps_the_wake_word():
    names = [f"Name{index:03d}{'x' * 20}" for index in range(200)]
    prompt = compose_primer(names, WAKE)
    assert len(prompt) <= PRIMER_MAX_CHARS
    assert prompt.endswith(WAKE)


def test_a_refresh_is_started_once_and_again_only_when_due(capsys):
    clock, fetched = Clock(), []

    def fetch():
        fetched.append(clock.now)
        return ["Robin"]

    primer = HearingPrimer(fetch, clock, refresh_seconds=900, start=inline)
    assert primer.prompt(WAKE) == "Arty."
    assert primer.prompt(WAKE) == "Robin. Arty."
    clock.now += 899
    primer.prompt(WAKE)
    assert fetched == [100.0]
    clock.now += 2
    primer.prompt(WAKE)
    assert fetched == [100.0, 1001.0]


def test_the_refresh_never_runs_on_the_calling_thread_by_default():
    started = []
    primer = HearingPrimer(lambda: ["Robin"], Clock(), start=started.append)
    primer.prompt(WAKE)
    primer.prompt(WAKE)
    assert len(started) == 1


def test_a_failed_refresh_keeps_old_words_waits_a_minute_and_prints_no_names(capsys):
    clock = Clock()
    outcomes = [["Robin"], RuntimeError("Robin private-detail")]

    def fetch():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    primer = HearingPrimer(fetch, clock, refresh_seconds=900, start=inline)
    primer.prompt(WAKE)
    clock.now += 901
    primer.prompt(WAKE)
    assert primer.prompt(WAKE) == "Robin. Arty."
    printed = capsys.readouterr().out
    assert "Robin" not in printed and "private-detail" not in printed
    assert primer.next_try == pytest.approx(clock.now + 60)


def test_without_a_source_only_the_fixed_text_is_used():
    primer = HearingPrimer(None, Clock(), start=inline)
    assert primer.prompt(WAKE) == WAKE


def test_failures_back_off_one_five_then_fifteen_minutes_and_print_once(capsys):
    clock = Clock()

    def fetch():
        raise RuntimeError("down")

    primer = HearingPrimer(fetch, clock, refresh_seconds=900, start=inline)
    waits = []
    for _ in range(5):
        primer.next_try = 0.0
        primer.prompt(WAKE)
        waits.append(primer.next_try - clock.now)
    assert waits == [60, 300, 900, 900, 900]
    assert capsys.readouterr().out.count("couldn't refresh") == 1


def test_recovery_is_printed_once_and_resets_the_wait(capsys):
    clock = Clock()
    outcomes = [RuntimeError("x"), ["Robin"]]

    def fetch():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    primer = HearingPrimer(fetch, clock, refresh_seconds=900, start=inline)
    primer.prompt(WAKE)
    primer.next_try = 0.0
    primer.prompt(WAKE)
    assert primer.next_try - clock.now == 900
    assert capsys.readouterr().out.count("are back") == 1


def test_names_stay_out_of_the_wake_check_and_go_into_the_request(monkeypatch, tmp_path):
    import arty_server
    from process.wake_words import SharedWakeWords

    class Words:
        def prompt(self, fixed=None):
            return f"Robin. {fixed}"

    monkeypatch.setattr(arty_server, "HEARING", Words())
    monkeypatch.setattr(arty_server, "WAKE_LIST", SharedWakeWords(None, None, tmp_path / "wake_words.json"))
    assert arty_server._phrase_prompt(False) == "Arty."
    assert arty_server._phrase_prompt(True) == "Robin. Arty."
