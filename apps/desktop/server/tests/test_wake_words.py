import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain
from process import wake_words
from process.wake_words import DEFAULT_WORDS, SharedWakeWords, WakeWordsRefused

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}


class FakeBrain:

    def __init__(self, words=("Jarvis",), version=3):
        self.words = list(words)
        self.version = version
        self.asked = []
        self.saved = []
        self.down = False
        self.refusal = None

    def fetch(self, since):
        self.asked.append(since)
        if self.down:
            raise brain.BrainError("Couldn't read the wake words: no route")
        if since == self.version:
            return 200, {"version": self.version, "changed": False}
        return 200, {"words": list(self.words), "version": self.version, "default": False, "changed": True}

    def save(self, words, version):
        self.saved.append((words, version))
        if self.down:
            raise brain.BrainError("Couldn't save the wake words: no route")
        if self.refusal:
            return self.refusal
        self.words, self.version = [" ".join(word.split()) for word in words], self.version + 1
        return 200, {"words": list(self.words), "version": self.version, "default": False}


def inline(work):
    work()


def shared(tmp_path, fake, start=inline, **options):
    return SharedWakeWords(fake.fetch, fake.save, tmp_path / "wake_words.json", start=start, **options)


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def test_with_no_cache_and_no_brain_it_uses_the_built_in_words(tmp_path):
    fake = FakeBrain()
    fake.down = True
    words = shared(tmp_path, fake)
    assert words.words() == list(DEFAULT_WORDS)
    assert words.state()["source"] == "built-in"


def test_reading_the_words_fetches_the_shared_list_and_caches_it(tmp_path):
    fake = FakeBrain()
    words = shared(tmp_path, fake)
    words.words()
    assert words.words() == ["Jarvis"]
    assert words.state() == {"words": ["Jarvis"], "version": 3, "source": "brain"}
    assert json.loads((tmp_path / "wake_words.json").read_text()) == {"words": ["Jarvis"], "version": 3}


def test_it_only_asks_again_when_due_and_sends_the_version_it_has(tmp_path):
    fake, clock = FakeBrain(), Clock()
    words = shared(tmp_path, fake, clock=clock, refresh_seconds=60)
    words.words()
    words.words()
    assert fake.asked == [None]
    clock.now += 61
    words.words()
    assert fake.asked == [None, 3]
    assert words.words() == ["Jarvis"]


def test_offline_it_starts_from_the_last_good_copy(tmp_path):
    fake = FakeBrain()
    shared(tmp_path, fake).words()
    fake.down = True
    restarted = shared(tmp_path, fake)
    assert restarted.words() == ["Jarvis"]
    assert restarted.state() == {"words": ["Jarvis"], "version": 3, "source": "cache"}


def test_a_failed_refresh_retries_sooner_than_the_normal_wait(tmp_path):
    fake, clock = FakeBrain(), Clock()
    fake.down = True
    words = shared(tmp_path, fake, clock=clock, refresh_seconds=600)
    words.words()
    clock.now += wake_words.RETRY_BACKOFF_SECONDS[0] + 1
    fake.down = False
    words.words()
    assert words.words() == ["Jarvis"]


def test_a_damaged_cache_is_ignored(tmp_path):
    fake = FakeBrain()
    fake.down = True
    for damaged in ("{", json.dumps({"words": [], "version": 1}), json.dumps({"words": ["Jarvis"], "version": -1}),
                    json.dumps({"words": ["the"], "version": 1})):
        (tmp_path / "wake_words.json").write_text(damaged)
        assert shared(tmp_path, fake).words() == list(DEFAULT_WORDS)


def test_an_answer_without_usable_words_keeps_the_last_good_list(tmp_path):
    fake = FakeBrain()
    words = shared(tmp_path, fake)
    words.words()
    fake.fetch = lambda since: (200, {"words": [], "version": 9, "changed": True})
    words.refresh()
    assert words.state()["words"] == ["Jarvis"] and words.state()["version"] == 3


def test_only_words_that_pass_the_shared_rules_are_used(tmp_path):
    for sent, kept in ((["the", "I"], list(DEFAULT_WORDS)), (["Jarvis", "you", "Arty . . x"], ["Jarvis"])):
        words = shared(tmp_path / str(len(sent)), FakeBrain(sent))
        words.words()
        assert words.words() == kept


def test_a_refresh_in_flight_never_puts_back_an_older_list_over_a_newer_save(tmp_path):
    fake = FakeBrain(["Jarvis"], version=3)
    words = shared(tmp_path, fake)
    words.words()
    old_answer = (200, {"words": ["Jarvis"], "version": 3, "changed": True})

    def slow_fetch(since):
        words.save(["Friday"], 3)
        return old_answer

    words.fetch = slow_fetch
    words.refresh()
    assert words.state()["words"] == ["Friday"] and words.state()["version"] == 4


def test_a_refresh_inside_a_save_s_last_step_never_puts_back_the_older_list(tmp_path):
    fake = FakeBrain(["Jarvis"], version=3)
    words = shared(tmp_path, fake)
    words.words()
    old_answer = (200, {"words": ["Jarvis"], "version": 3, "changed": True})
    words.fetch = lambda since: old_answer
    write_cache = words._save_cache
    refreshes = []

    def write_cache_then_refresh(saved, version):
        write_cache(saved, version)
        if not refreshes:
            refreshes.append(words.refresh())

    words._save_cache = write_cache_then_refresh
    words.save(["Friday"], 3)
    assert refreshes
    assert words.state()["words"] == ["Friday"] and words.state()["version"] == 4


def test_a_dropped_word_is_logged_with_the_rule_it_broke(tmp_path, capsys):
    words = shared(tmp_path, FakeBrain(["Jarvis", "Yeahhh"]))
    words.words()
    assert words.words() == ["Jarvis"]
    printed = capsys.readouterr().out
    assert '"Yeahhh"' in printed and "filler" in printed


def test_smart_apostrophes_from_a_phone_are_kept_as_plain_ones(tmp_path):
    words = shared(tmp_path, FakeBrain(["O\u2019Neil"]))
    words.words()
    assert words.words() == ["O'Neil"]


def test_each_failure_waits_longer_up_to_the_last_step(tmp_path):
    fake, clock = FakeBrain(), Clock()
    fake.down = True
    words = shared(tmp_path, fake, clock=clock, refresh_seconds=60)
    waits = []
    for _ in range(len(wake_words.RETRY_BACKOFF_SECONDS) + 1):
        words.refresh()
        waits.append(words.next_try - clock.now)
    assert waits == [*wake_words.RETRY_BACKOFF_SECONDS, wake_words.RETRY_BACKOFF_SECONDS[-1]]
    assert max(waits) > 60


def test_on_first_start_an_old_config_list_is_copied_to_a_brain_still_on_the_built_in_list(tmp_path, capsys):
    fake = FakeBrain(list(DEFAULT_WORDS), version=0)
    words = shared(tmp_path, fake, legacy_words=["jarvis", "Friday"])
    words.words()
    assert fake.saved == [(["jarvis", "Friday"], 0)]
    assert words.words() == ["jarvis", "Friday"]
    assert "copied wake.words" in capsys.readouterr().out
    shared(tmp_path, fake, legacy_words=["Robin"]).words()
    assert len(fake.saved) == 1


def test_an_old_config_list_never_replaces_a_list_already_set(tmp_path, capsys):
    fake = FakeBrain(["Friday"], version=2)
    words = shared(tmp_path, fake, legacy_words=["jarvis"])
    words.words()
    assert fake.saved == []
    assert words.words() == ["Friday"]
    assert "no longer read" in capsys.readouterr().out


def test_the_old_example_list_and_unusable_words_are_not_copied(tmp_path):
    for legacy in (["arty", "artie", "arti", "hearty"], ["the", "I"]):
        fake = FakeBrain(list(DEFAULT_WORDS), version=0)
        shared(tmp_path / str(len(legacy)), fake, legacy_words=legacy).words()
        assert fake.saved == [], legacy


def test_an_old_config_list_waits_for_the_brain_when_it_is_away(tmp_path):
    fake, clock = FakeBrain(list(DEFAULT_WORDS), version=0), Clock()
    fake.down = True
    words = shared(tmp_path, fake, clock=clock, legacy_words=["jarvis"])
    words.words()
    fake.down = False
    clock.now += wake_words.RETRY_BACKOFF_SECONDS[0] + 1
    words.words()
    assert fake.saved == [(["jarvis"], 0)]


def test_an_edit_here_writes_through_to_the_brain_and_the_cache(tmp_path):
    fake = FakeBrain()
    words = shared(tmp_path, fake)
    words.words()
    state = words.save(["Friday", "Jarvis"], 3)
    assert fake.saved == [(["Friday", "Jarvis"], 3)]
    assert state == {"words": ["Friday", "Jarvis"], "version": 4, "source": "brain"}
    assert words.words() == ["Friday", "Jarvis"]
    assert json.loads((tmp_path / "wake_words.json").read_text())["version"] == 4


def test_a_refused_edit_changes_nothing_here(tmp_path):
    fake = FakeBrain()
    words = shared(tmp_path, fake)
    words.words()
    fake.refusal = (409, {"error": {"message": "changed on another device"}, "current": {"words": ["Friday"], "version": 5}})
    with pytest.raises(WakeWordsRefused) as refused:
        words.save(["Robin"], 2)
    assert refused.value.status == 409
    assert words.words() == ["Jarvis"]


def test_an_edit_with_the_brain_unreachable_is_refused_not_kept_locally(tmp_path):
    fake = FakeBrain()
    words = shared(tmp_path, fake)
    words.words()
    fake.down = True
    with pytest.raises(brain.BrainError):
        words.save(["Robin"], 3)
    assert words.words() == ["Jarvis"]


def test_the_brain_client_reads_and_writes_the_shared_route(monkeypatch):
    calls = []
    monkeypatch.setattr(brain, "_brain_call", lambda *args, **kwargs: calls.append((args, kwargs)) or (200, {}))
    brain.wake_words(None)
    brain.wake_words(4)
    brain.save_wake_words(["Jarvis"], 4)
    brain.save_wake_words(["Jarvis"], None)
    assert calls[0] == (("GET", "/wake-words", "read the wake words"), {"params": {}})
    assert calls[1] == (("GET", "/wake-words", "read the wake words"), {"params": {"since": 4}})
    assert calls[2] == (("PUT", "/wake-words", "save the wake words"), {"body": {"words": ["Jarvis"], "version": 4}})
    assert calls[3] == (("PUT", "/wake-words", "save the wake words"), {"body": {"words": ["Jarvis"]}})


def test_the_window_reads_the_shared_list_through_the_local_service(monkeypatch, tmp_path):
    fake = FakeBrain()
    monkeypatch.setattr(arty_server, "WAKE_LIST", shared(tmp_path, fake))
    response = client.get("/wake/words", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"words": ["Jarvis"], "version": 3, "source": "brain"}


def test_opening_the_page_waits_for_the_shared_list_also_after_a_failed_try(monkeypatch, tmp_path):
    fake = FakeBrain()
    later = []
    words = shared(tmp_path, fake, start=later.append)
    monkeypatch.setattr(arty_server, "WAKE_LIST", words)
    fake.down = True
    assert arty_server.wake_words()["source"] == "built-in"
    fake.down = False
    assert arty_server.wake_words() == {"words": ["Jarvis"], "version": 3, "source": "brain"}
    assert later == []


def test_the_window_s_edit_goes_to_the_brain(monkeypatch, tmp_path):
    fake = FakeBrain()
    monkeypatch.setattr(arty_server, "WAKE_LIST", shared(tmp_path, fake))
    response = client.put("/wake/words", json={"words": ["Friday"], "version": 3}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["words"] == ["Friday"]
    assert fake.saved == [(["Friday"], 3)]


def test_the_brain_s_refusal_reaches_the_window(monkeypatch, tmp_path):
    fake = FakeBrain()
    fake.refusal = (400, {"error": {"message": "keep at least one wake word"}})
    monkeypatch.setattr(arty_server, "WAKE_LIST", shared(tmp_path, fake))
    response = client.put("/wake/words", json={"words": ["Robin"]}, headers=HEADERS)
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "keep at least one wake word"


def test_an_unreachable_brain_is_a_502_for_the_window(monkeypatch, tmp_path):
    fake = FakeBrain()
    fake.down = True
    monkeypatch.setattr(arty_server, "WAKE_LIST", shared(tmp_path, fake))
    response = client.put("/wake/words", json={"words": ["Robin"]}, headers=HEADERS)
    assert response.status_code == 502


def test_the_local_wake_routes_need_the_window_s_token(monkeypatch, tmp_path):
    monkeypatch.setattr(arty_server, "WAKE_LIST", shared(tmp_path, FakeBrain()))
    assert client.get("/wake/words").status_code == 403
    assert client.put("/wake/words", json={"words": ["Robin"]}).status_code == 403


def test_the_edit_body_must_be_a_list_of_text(monkeypatch, tmp_path):
    fake = FakeBrain()
    monkeypatch.setattr(arty_server, "WAKE_LIST", shared(tmp_path, fake))
    for bad in ({"words": "Robin"}, {"words": [3]}, {}, {"words": ["Robin"], "version": "two"}):
        assert client.put("/wake/words", json=bad, headers=HEADERS).status_code == 422
    assert fake.saved == []


def heard_by_the_wake_listener(monkeypatch, tmp_path, words, said):
    from test_reply_mode import OnePhrase, recorded_replies

    seen, prompts = recorded_replies(monkeypatch), []
    listed = shared(tmp_path, FakeBrain(words))

    def transcribe(model, audio, prompt=None):
        prompts.append(prompt)
        return said

    monkeypatch.setattr(arty_server, "WAKE_LIST", listed)
    monkeypatch.setattr(arty_server, "Ear", OnePhrase)
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    monkeypatch.setattr(arty_server, "transcribe_audio", transcribe)
    monkeypatch.setattr(arty_server, "HEARING", arty_server.HearingPrimer(None))
    client.get("/wake/listen?timeout=1", headers=HEADERS)
    return [text for text, _ in seen], prompts


def test_the_wake_listener_answers_to_the_shared_list(monkeypatch, tmp_path):
    asked, prompts = heard_by_the_wake_listener(monkeypatch, tmp_path, ["Jarvis"], "Jarvis, what's the time")
    assert asked == ["what's the time"]
    assert prompts == ["Jarvis."]


def test_the_wake_listener_ignores_a_name_no_longer_on_the_list(monkeypatch, tmp_path):
    asked, _ = heard_by_the_wake_listener(monkeypatch, tmp_path, ["Jarvis"], "Arty, what's the time")
    assert asked == []


def test_the_service_offers_an_old_config_list_to_the_shared_list():
    source = (Path(__file__).resolve().parents[1] / "arty_server.py").read_text(encoding="utf-8")
    assert 'legacy_words=_wake_cfg.get("words")' in source
