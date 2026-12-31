import asyncio
import json
import logging
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

from wake import DEFAULT_RULES, DEFAULT_WAKE_WORDS, find_switch, find_wake, rules_for, wake_rules, without_calls
from wake_list import RETRY_BACKOFF_SECONDS, WakeList

MATCH_BUDGET_SECONDS = 0.5


class FakeBrain:

    def __init__(self, words=("Arty",), version=1):
        self.words = list(words)
        self.version = version
        self.asked: list[int | None] = []
        self.down = False

    async def fetch(self, since):
        self.asked.append(since)
        if self.down:
            raise ConnectionError("no route to the brain")
        if since == self.version:
            return {"version": self.version, "changed": False}
        return {"words": list(self.words), "version": self.version, "changed": True}


def refreshed(wake_list):
    return asyncio.run(wake_list.refresh())


def test_the_default_rules_keep_the_old_spellings_and_spelled_out_name():
    assert DEFAULT_RULES.primer == "Hey Arty. Arty on. Arty off."
    assert find_wake("hey ardy what's on") == (True, "what's on")
    assert find_wake("Hey Harty, lights off") == (True, "lights off")
    assert find_wake("Hey hearty, lights off") == (True, "lights off")
    assert find_wake("RT turn it up", bare_name=True) == (True, "turn it up")
    assert find_wake("hearty soup please", bare_name=True)[0] is False
    assert find_switch("R.T. off") is False


def test_a_new_name_wakes_and_the_old_one_no_longer_does():
    rules = wake_rules(["Jarvis"])
    assert find_wake("Hey Jarvis, what's the time?", rules=rules) == (True, "what's the time?")
    assert find_wake("Hey Arty, what's the time?", rules=rules)[0] is False
    assert find_wake("RT turn it up", bare_name=True, rules=rules)[0] is False
    assert find_switch("Jarvis off", rules=rules) is False
    assert find_switch("Arty off", rules=rules) is None
    assert rules.primer == "Hey Jarvis. Jarvis on. Jarvis off."


def test_a_listed_hey_is_not_doubled_and_two_word_names_allow_a_pause():
    rules = wake_rules(["Hey Jarvis", "Mister Bot"])
    assert find_wake("Hey Jarvis lights on", rules=rules) == (True, "lights on")
    assert find_wake("ok mister, bot what's up", rules=rules) == (True, "what's up")
    assert rules.primer == "Hey Jarvis. Jarvis on. Jarvis off."


def test_a_name_that_is_also_a_word_goes_only_where_it_is_a_call():
    rules = wake_rules(["Hey Hope"])
    for said, left in (("I have lost all hope", "I have lost all hope"), ("there is no hope for me", "there is no hope for me"), ("hope is gone", "hope is gone"),
                       ("Hey Hope, it is sunny", "it is sunny"), ("it is sunny, hey hope", "it is sunny"), ("it was cold. Hey Hope what now", "it was cold. what now"),
                       ("Hope, it is sunny", "it is sunny"), ("it is sunny, Hope.", "it is sunny"), ("well, Hope, it is sunny", "well, it is sunny"), ("Hope", "")):
        assert without_calls(said, rules) == left, said


def test_names_are_matched_literally_not_as_patterns():
    rules = wake_rules(["J.R.R"])
    assert find_wake("hey J.R.R what now", rules=rules) == (True, "what now")
    assert find_wake("hey JxRxR what now", rules=rules)[0] is False


def test_a_word_with_a_part_of_only_dots_or_hyphens_is_never_used():
    assert wake_rules(["Arty " + ". " * 40 + "x"]) is DEFAULT_RULES
    assert wake_rules(["Jarvis", "Arty - x"]).words == ("Jarvis",)


def test_common_words_greetings_and_short_names_are_never_used():
    for word in ("the", "I", "a", "you", "off", "hey", "ok", "Hey you", "Al"):
        assert wake_rules([word]) is DEFAULT_RULES, word
    assert wake_rules(["Jarvis", "the"]).words == ("Jarvis",)
    assert wake_rules(["\u0410rty"]) is DEFAULT_RULES


def test_fillers_even_stretched_and_smart_apostrophes_are_handled_like_the_brain():
    assert wake_rules(["Ummm", "Yeahhh", "Hmm"]) is DEFAULT_RULES
    assert wake_rules(["Jarvis", "Sooo"]).words == ("Jarvis",)
    assert wake_rules(["O\u2019Neil"]).words == ("O'Neil",)


def test_a_long_run_of_dots_after_the_name_is_matched_quickly():
    hostile = rules_for(("Arty x",), ["Arty " + ". " * 60 + "x"])
    said = "hey arty" + " ." * 20000 + " y"
    for rules in (hostile, DEFAULT_RULES, wake_rules(["Jean-Luc Picard"])):
        started = time.perf_counter()
        find_wake(said, bare_name=True, rules=rules)
        find_switch(said, rules=rules)
        assert time.perf_counter() - started < MATCH_BUDGET_SECONDS


def test_a_list_of_only_words_too_common_to_say_alone_never_wakes_bare():
    rules = wake_rules(["Hearty"])
    assert find_wake("hearty soup", bare_name=True, rules=rules)[0] is False
    assert find_wake("hey hearty soup", bare_name=True, rules=rules) == (True, "soup")


def test_an_unusable_list_falls_back_to_the_built_in_words():
    assert wake_rules([]).words == DEFAULT_WAKE_WORDS
    assert wake_rules(["Hey", "  "]).words == DEFAULT_WAKE_WORDS


def test_it_starts_on_the_built_in_words_with_no_cache(tmp_path):
    wake_list = WakeList(None, tmp_path / "wake-words.json")
    assert wake_list.rules.words == DEFAULT_WAKE_WORDS
    assert wake_list.version is None


def test_a_fetch_swaps_the_words_and_saves_a_cache(tmp_path):
    brain = FakeBrain(["Jarvis"], version=3)
    cache = tmp_path / "wake-words.json"
    wake_list = WakeList(brain.fetch, cache)
    assert refreshed(wake_list) is True
    assert find_wake("hey jarvis lights", rules=wake_list.rules) == (True, "lights")
    assert json.loads(cache.read_text()) == {"words": ["Jarvis"], "version": 3}


def test_later_fetches_send_the_known_version_and_keep_the_words_when_unchanged(tmp_path):
    brain = FakeBrain(["Jarvis"], version=3)
    wake_list = WakeList(brain.fetch, tmp_path / "wake-words.json")
    refreshed(wake_list)
    rules = wake_list.rules
    assert refreshed(wake_list) is True
    assert brain.asked == [None, 3]
    assert wake_list.rules is rules


def test_offline_it_keeps_the_last_good_copy(tmp_path):
    brain = FakeBrain(["Jarvis"], version=3)
    cache = tmp_path / "wake-words.json"
    refreshed(WakeList(brain.fetch, cache))
    brain.down = True
    restarted = WakeList(brain.fetch, cache)
    assert restarted.rules.words == ("Jarvis",)
    assert restarted.version == 3
    assert refreshed(restarted) is False
    assert restarted.rules.words == ("Jarvis",)
    assert restarted.wait_seconds() < restarted.refresh_seconds


def test_a_damaged_cache_is_ignored(tmp_path):
    cache = tmp_path / "wake-words.json"
    for damaged in ("not json", json.dumps({"words": [], "version": 2}), json.dumps(["Jarvis"]),
                    json.dumps({"words": ["Jarvis"], "version": "two"}), json.dumps({"words": ["the"], "version": 2})):
        cache.write_text(damaged)
        wake_list = WakeList(None, cache)
        assert wake_list.rules.words == DEFAULT_WAKE_WORDS
        assert wake_list.version is None


def test_an_answer_without_usable_words_keeps_the_old_list(tmp_path):
    async def empty(since):
        return {"words": [], "version": 9, "changed": True}

    wake_list = WakeList(empty, tmp_path / "wake-words.json")
    assert refreshed(wake_list) is False
    assert wake_list.rules.words == DEFAULT_WAKE_WORDS
    assert wake_list.version is None


def test_only_usable_words_from_the_brain_are_kept(tmp_path):
    for sent, kept in ((["the", "I"], DEFAULT_WAKE_WORDS), (["Jarvis", "you"], ("Jarvis",))):
        wake_list = WakeList(FakeBrain(sent, version=4).fetch, tmp_path / "wake-words.json")
        refreshed(wake_list)
        assert wake_list.rules.words == kept


def test_a_dropped_word_is_logged_with_the_rule_it_broke(tmp_path, caplog):
    wake_list = WakeList(FakeBrain(["Jarvis", "Ummm"], version=4).fetch, tmp_path / "wake-words.json")
    with caplog.at_level(logging.WARNING, logger="arty-voice"):
        refreshed(wake_list)
    assert wake_list.rules.words == ("Jarvis",)
    dropped = [record.getMessage() for record in caplog.records if '"Ummm"' in record.getMessage()]
    assert dropped and "filler" in dropped[0]


def test_each_failure_waits_longer_up_to_the_last_step(tmp_path):
    brain = FakeBrain()
    brain.down = True
    wake_list = WakeList(brain.fetch, tmp_path / "wake-words.json", refresh_seconds=60)
    waits = []
    for _ in range(len(RETRY_BACKOFF_SECONDS) + 1):
        refreshed(wake_list)
        waits.append(wake_list.wait_seconds())
    assert waits == [*RETRY_BACKOFF_SECONDS, RETRY_BACKOFF_SECONDS[-1]]
    assert max(waits) > wake_list.refresh_seconds


def test_a_change_on_the_brain_reaches_a_running_list(tmp_path):
    brain = FakeBrain(["Jarvis"], version=3)
    wake_list = WakeList(brain.fetch, tmp_path / "wake-words.json")
    refreshed(wake_list)
    brain.words, brain.version = ["Friday"], 4
    refreshed(wake_list)
    assert find_wake("hey friday play music", rules=wake_list.rules) == (True, "play music")
    assert find_wake("hey jarvis play music", rules=wake_list.rules)[0] is False
