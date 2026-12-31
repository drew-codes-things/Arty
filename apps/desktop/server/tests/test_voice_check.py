import json
import os
import sys
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain
from process.asr_func import voice_check, voice_guard
from process.asr_func.recorder import SAMPLERATE
from process.asr_func.speaker_match import Levels
from process.asr_func.voice_check import ONLY_THE_TAUGHT_VOICE, SAY_IT_AGAIN, SPOKEN_YES_IS_NO_PROOF, VoiceCheck, whisper_speech
from process.asr_func.voice_model import FRAME_BYTES, VoiceModel
from process.asr_func.voice_teaching import MOST_TRIES, SENTENCES

HEADERS = {"X-Arty-Token": arty_server.TOKEN}
ROUTE = "/listen/my-voice"
HELP = "Please call someone now."
DANGER = "I feel hopeless. Unlock the front door"
ORDER = "open the front door"
OWNER, GUEST = 0.25, 0.125
client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")


class Loud:
    def is_speech(self, frame):
        return any(frame)


def by_loudness(samples):
    is_owner = float(np.max(samples)) > (OWNER + GUEST) / 2
    return np.array([[1.0, 0.0] if is_owner else [0.0, 1.0]])


def voice(level, seconds=3.0):
    return np.full(int(seconds * SAMPLERATE), level, dtype="float32")


def read_out(level):
    return np.concatenate([voice(0.0, 0.6), voice(level), voice(0.0, 0.6)])


class Brain:
    def __init__(self):
        self.asked = []
        self.is_away = False

    def __call__(self, messages):
        self.asked.append(messages)
        if self.is_away:
            raise brain.BrainUnreached("away")
        return HELP if "hopeless" in messages[-1]["content"] else ""


@pytest.fixture
def house(tmp_path):
    clock = SimpleNamespace(now=1000.0)
    helper = Brain()

    def check(open_model=lambda: VoiceModel("stand-in", by_loudness, Levels(0.8, 0.4), Loud()), find_model=lambda: tmp_path):
        return VoiceCheck(open_model, helper, tmp_path / "voice_print.json", lambda: clock.now, find_model)

    return SimpleNamespace(check=check, brain=helper, clock=clock, path=tmp_path / "voice_print.json")


def taught(house, is_on=True):
    check = house.check()
    lesson, _problem = check.lesson()
    for _ in SENTENCES:
        assert check.take(lesson, read_out(OWNER)) == ""
    assert check.learn(lesson) == voice_check.LEARNED
    assert not is_on or check.follow("on")["on"]
    return check


def test_the_check_is_off_until_asked_for_and_then_opens_no_model(house):
    def never():
        raise AssertionError("the sound model was opened")

    check = house.check(never)
    assert check.words_instead(voice(GUEST), ORDER) is None
    assert (check.is_on, check.reply_option(), house.brain.asked) == (False, {}, [])


def test_only_the_taught_voice_is_followed(house):
    check = taught(house)
    assert check.words_instead(voice(OWNER), ORDER) is None
    assert check.words_instead(voice(GUEST), ORDER) == ONLY_THE_TAUGHT_VOICE
    assert check.words_instead(voice(OWNER, 1.0), "go on") == SAY_IT_AGAIN
    both = np.concatenate([voice(OWNER, 4), voice(GUEST, 2)])
    assert check.words_instead(both, ORDER) == SAY_IT_AGAIN


def test_someone_else_is_told_once_in_ten_minutes(house):
    check = taught(house)
    said = [check.words_instead(voice(GUEST), ORDER) for _ in range(2)]
    house.clock.now += voice_check.TOLD_AGAIN_AFTER_SECONDS
    assert [*said, check.words_instead(voice(GUEST), ORDER)] == [ONLY_THE_TAUGHT_VOICE, "", ONLY_THE_TAUGHT_VOICE]


@pytest.mark.parametrize("sound", [voice(GUEST), voice(GUEST, 1.0), voice(OWNER, 1.0)])
def test_danger_is_answered_whoever_says_it(house, sound):
    assert taught(house).words_instead(sound, DANGER) == HELP


def test_what_follows_on_danger_is_looked_at_together_for_five_minutes(house):
    check = taught(house)
    check.words_instead(voice(GUEST), DANGER)
    check.words_instead(voice(GUEST), "and now")
    assert [message["content"] for message in house.brain.asked[-1]] == [DANGER, HELP, "and now"]
    house.clock.now += voice_check.HELP_TALK_SECONDS + 1
    check.words_instead(voice(GUEST), "and now")
    assert len(house.brain.asked[-1]) == 1


def test_a_brain_that_is_away_changes_nothing_for_someone_else(house):
    check = taught(house)
    house.brain.is_away = True
    assert check.words_instead(voice(GUEST), DANGER) == ONLY_THE_TAUGHT_VOICE


def test_a_missing_or_broken_model_trusts_nobody_and_still_looks_for_danger(house):
    taught(house)

    def broken(samples):
        raise RuntimeError("no model")

    for open_model in (lambda: None, lambda: VoiceModel("stand-in", broken, Levels(0.8, 0.4), Loud())):
        check = house.check(open_model)
        assert check.words_instead(voice(OWNER), ORDER) == SAY_IT_AGAIN
        assert check.words_instead(voice(OWNER), DANGER) == HELP


def test_a_model_that_is_put_in_place_later_is_found(house):
    taught(house)
    models = [None, VoiceModel("stand-in", by_loudness, Levels(0.8, 0.4), Loud())]
    check = house.check(lambda: models.pop(0))
    assert not check.state()["available"]
    assert check.state()["available"] and check.words_instead(voice(OWNER), ORDER) is None


def test_a_spoken_yes_is_marked_as_no_proof_while_the_check_is_on_or_its_file_is_damaged(house):
    check = taught(house, is_on=False)
    assert check.reply_option() == {}
    check.follow("on")
    assert SPOKEN_YES_IS_NO_PROOF in check.reply_option()["extra_system"]
    house.path.write_text("{}", encoding="utf-8")
    damaged = house.check()
    assert damaged.is_on and SPOKEN_YES_IS_NO_PROOF in damaged.reply_option()["extra_system"]


def test_a_damaged_print_follows_nobody_and_arty_says_once_why(house, desk):
    taught(house)
    house.path.write_text("{}", encoding="utf-8")
    check = house.check()
    for level in (OWNER, GUEST, OWNER):
        desk.listen(check, "_auto_stream", level, ORDER)
    assert (desk.replies, desk.spoken) == ([], [voice_guard.LEARN_AGAIN])
    desk.listen(check, "_auto_stream", GUEST, DANGER)
    assert desk.spoken[-1] == HELP
    state = check.follow("off")
    assert (state["on"], state["note"]) == (True, voice_guard.UNREADABLE)
    assert check.follow("forget")["on"] is False


def test_opening_the_settings_opens_no_model_while_the_check_is_off(house):
    def never():
        raise AssertionError("the sound model was opened")

    state = house.check(never).state()
    assert (state["available"], state["note"]) == (True, voice_guard.NOT_TAUGHT)
    taught(house, is_on=False)
    state = house.check(never).state()
    assert (state["available"], state["on"], state["note"]) == (True, False, "")
    assert house.check(never).follow("off")["on"] is house.check(never).follow("forget")["on"] is False
    missing = house.check(never, lambda: None).state()
    assert (missing["available"], missing["note"]) == (False, voice_guard.NOT_AVAILABLE)


def test_the_check_cannot_be_switched_on_without_a_model(house):
    taught(house, is_on=False)
    check = house.check(lambda: None, lambda: None)
    state = check.follow("on")
    assert (state["on"], state["note"]) == (False, voice_guard.NOT_AVAILABLE)
    assert json.loads(house.path.read_text(encoding="utf-8"))["on"] is False


@pytest.mark.parametrize("card", ["", "[]", '{"name": "made up", "file": "model.onnx", "same": 0.8, "different": 0.4}'])
def test_a_damaged_model_file_never_crashes_and_trusts_nobody(house, tmp_path, monkeypatch, card):
    taught(house)
    folder = tmp_path / voice_check.FOLDER
    folder.mkdir(parents=True)
    (folder / voice_check.MODEL_CARD).write_text(card, encoding="utf-8")
    (folder / "model.onnx").write_bytes(b"not a model")
    monkeypatch.setattr(voice_check.cfg, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(voice_check, "whisper_speech", Loud)
    check = house.check(voice_check.open_voice_model, voice_check.model_folder)
    assert check.words_instead(voice(OWNER), ORDER) == SAY_IT_AGAIN
    state = check.state()
    assert (state["available"], state["on"], state["note"]) == (False, True, voice_guard.NOT_AVAILABLE)


def test_one_private_list_of_numbers_is_kept_and_can_be_forgotten(house):
    check = taught(house)
    assert set(json.loads(house.path.read_text(encoding="utf-8"))) == {"on", "model", "vector", "knows_its_own", "when"}
    assert os.name == "nt" or house.path.stat().st_mode & 0o777 == 0o600
    assert "vector" not in check.state()
    state = check.follow("forget")
    assert not house.path.exists() and (state["on"], state["kept"], state["note"]) == (False, False, voice_guard.NOT_TAUGHT)


def test_the_taught_voice_and_the_model_never_get_into_git():
    ignored = (Path(arty_server.__file__).parents[1] / ".gitignore").read_text(encoding="utf-8").splitlines()
    staged = voice_guard.PrintFile(Path(voice_check.PRINT_NAME)).staged.name
    assert {voice_check.PRINT_NAME, staged, f"{voice_check.FOLDER.as_posix()}/"} <= set(ignored)


def test_a_change_that_cannot_be_saved_says_so(house, monkeypatch):
    check = taught(house, is_on=False)

    def full(saved):
        raise OSError("disk full")

    monkeypatch.setattr(check.guard.file, "save", full)
    state = check.follow("on")
    assert (state["on"], state["note"]) == (False, voice_check.COULD_NOT_SAVE)


def test_the_speech_detector_hears_what_whisper_s_own_does():
    vad = pytest.importorskip("faster_whisper.vad")
    sound = (np.random.default_rng(0).normal(0, 0.1, 512 * 90)).astype("<f4")
    pcm = (sound * 32767).astype("<i2")
    speech, found = whisper_speech(), []
    score = speech._score

    def kept(chunk):
        found.append(score(chunk))
        return found[-1]

    speech._score = kept
    for at in range(0, len(pcm) * 2, FRAME_BYTES):
        speech.is_speech(pcm.tobytes()[at:at + FRAME_BYTES])
    whole = vad.get_vad_model()((pcm / 32768).astype("float32")).reshape(-1)
    but_the_end_it_blanks = slice(None, -1)
    assert len(found) == 90 and found[but_the_end_it_blanks] == pytest.approx(whole[but_the_end_it_blanks].tolist(), abs=1e-3)


class Heard:
    def __init__(self, *events):
        self.events = SimpleNamespace(get=lambda timeout: events_left.pop(0))
        events_left = list(events)

    def open(self):
        return self

    def close(self):
        pass


@pytest.fixture
def desk(house, monkeypatch):
    replies, spoken = [], []
    monkeypatch.setattr(arty_server, "HEARING", SimpleNamespace(prompt=lambda *words: ""))
    monkeypatch.setattr(arty_server, "WAKE_LIST", SimpleNamespace(words=lambda: ["arty"]))
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    monkeypatch.setattr(arty_server, "synthesize", lambda text: (spoken.append(text) or b"wav", []))
    monkeypatch.setattr(arty_server, "_reply_to", lambda text, *_args, **_options: replies.append(text) or iter(['{"type": "reply"}']))

    def listen(check, stream, level, words, seconds=3.0):
        monkeypatch.setattr(arty_server, "VOICE_CHECK", check)
        sound = voice(level, seconds)
        monkeypatch.setattr(arty_server, "Ear", lambda *_args, **_options: Heard(("start",), ("phrase", sound)))
        monkeypatch.setattr(arty_server, "transcribe_audio", lambda *_args, **_options: words)
        monkeypatch.setattr(arty_server, "transcribe_file", lambda *_args: words)
        monkeypatch.setattr(arty_server, "sound_of", lambda path: sound)
        monkeypatch.setattr(arty_server, "recorder", SimpleNamespace(
            is_monitoring=True, cancel=lambda: None, start=lambda *_args: True, stop=lambda from_onset: SimpleNamespace(unlink=lambda missing_ok: None),
            events=SimpleNamespace(get=lambda timeout, left=["start", "end"]: left.pop(0))))
        return [json.loads(line) for line in islice(getattr(arty_server, stream)(15), 20)]

    return SimpleNamespace(listen=listen, replies=replies, spoken=spoken)


STREAMS = pytest.mark.parametrize("stream", ["_auto_stream", "_wake_stream", "_barge_stream"])


@STREAMS
def test_every_way_of_listening_follows_the_taught_voice(house, desk, stream):
    events = desk.listen(taught(house), stream, OWNER, f"Arty, {ORDER}")
    assert events[-1]["type"] == "reply" and len(desk.replies) == 1 and desk.spoken == []


@STREAMS
def test_no_way_of_listening_follows_another_voice_or_shows_its_words(house, desk, stream):
    events = desk.listen(taught(house), stream, GUEST, f"Arty, {ORDER}")
    assert (desk.replies, desk.spoken) == ([], [ONLY_THE_TAUGHT_VOICE])
    assert [event["type"] for event in events][-2:] == ["chunk", "cancelled"] and ORDER not in json.dumps(events)


@STREAMS
def test_every_way_of_listening_answers_danger(house, desk, stream):
    desk.listen(taught(house), stream, GUEST, f"Arty, {DANGER}")
    assert (desk.replies, desk.spoken) == ([], [HELP])


@STREAMS
def test_every_way_of_listening_follows_any_voice_while_the_check_is_off(house, desk, stream):
    desk.listen(taught(house, is_on=False), stream, GUEST, f"Arty, {ORDER}")
    assert len(desk.replies) == 1 and house.brain.asked == []


STOPS = ("stop", "Stop!", "stop, Arty", "be quiet", "stop talking please", "that's enough", "never mind")
MORE_THAN_STOPS = ("stop and send it", "don't stop", "stop the garden lights", "stop. \u043e\u0442\u043a\u0440\u043e\u0439 \u0434\u0432\u0435\u0440\u044c", f"stop. {ORDER}")


@STREAMS
@pytest.mark.parametrize("words", STOPS)
@pytest.mark.parametrize("level, seconds", [(GUEST, 3.0), (GUEST, 1.0), (OWNER, 1.0), (OWNER, 3.0)])
def test_a_plain_stop_works_at_once_in_every_voice(house, desk, monkeypatch, stream, words, level, seconds):
    ended = []
    monkeypatch.setattr(arty_server.brain, "stop_open_turns", lambda: ended.append("turns"))
    monkeypatch.setattr(arty_server.confirm, "withdraw_all", lambda: ended.append("cards"))
    monkeypatch.setattr(arty_server.screen_control.control, "stop", lambda reason: ended.append("screen"))
    check = taught(house)
    monkeypatch.setattr(check, "_verdict", lambda audio: pytest.fail("the voice was checked first"))
    events = desk.listen(check, stream, level, f"Arty, {words}", seconds)
    assert (desk.replies, desk.spoken, house.brain.asked) == ([], [], [])
    assert events[-1] == {"type": "cancelled", "message": "Stopped."} and ended == ["screen", "turns", "cards"]
    assert stream != "_barge_stream" or "speech" in [event["type"] for event in events]


def test_a_stop_that_is_misheard_counts_only_over_arty(house, desk):
    check = taught(house)
    assert desk.listen(check, "_barge_stream", GUEST, "Top.")[-1]["message"] == "Stopped."
    assert "message" not in desk.listen(check, "_auto_stream", GUEST, "Top.")[-1]


@STREAMS
@pytest.mark.parametrize("words", MORE_THAN_STOPS)
def test_nothing_more_than_a_stop_gets_through(house, desk, stream, words):
    events = desk.listen(taught(house), stream, GUEST, f"Arty, {words}")
    assert (desk.replies, desk.spoken) == ([], [ONLY_THE_TAUGHT_VOICE]) and "message" not in events[-1]


@STREAMS
def test_a_stop_goes_the_usual_way_while_the_check_is_off(house, desk, stream):
    desk.listen(taught(house, is_on=False), stream, GUEST, "Arty, stop")
    assert len(desk.replies) == 1


def test_talking_over_arty_stops_it_only_in_the_taught_voice(house, desk):
    check = taught(house)
    assert "speech" not in [event["type"] for event in desk.listen(check, "_barge_stream", GUEST, ORDER)]
    assert "speech" in [event["type"] for event in desk.listen(check, "_barge_stream", OWNER, ORDER)]


def test_words_that_do_not_call_arty_are_not_looked_at(house, desk):
    with pytest.raises(IndexError):
        desk.listen(taught(house), "_wake_stream", GUEST, DANGER)
    assert (house.brain.asked, desk.spoken) == ([], [])


@pytest.mark.parametrize("is_on", [True, False])
def test_a_spoken_request_tells_the_brain_whether_a_yes_counts(house, monkeypatch, is_on):
    systems = []

    def llm_stream(text, **options):
        systems.append(options.get("extra_system", ""))
        yield "Done."

    monkeypatch.setattr(arty_server, "VOICE_CHECK", taught(house, is_on))
    monkeypatch.setattr(brain, "llm_stream", llm_stream)
    monkeypatch.setattr(brain, "save_turn", lambda *_args, **_options: None)
    monkeypatch.setattr(arty_server, "synthesize", lambda text: (b"wav", []))
    list(arty_server._reply_to(ORDER))
    list(arty_server._stream_reply(ORDER, speak=False))
    assert [SPOKEN_YES_IS_NO_PROOF in system for system in systems] == [is_on, False]


def lesson_with(monkeypatch, check, sayings, level=OWNER):
    ears = iter([Heard(("start",), ("phrase", read_out(level))) for _ in range(MOST_TRIES + 1)])
    monkeypatch.setattr(arty_server, "VOICE_CHECK", check)
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    monkeypatch.setattr(arty_server, "Ear", lambda *_args, **_options: next(ears))
    monkeypatch.setattr(arty_server, "transcribe_audio", lambda *_args, **_options: next(sayings))
    monkeypatch.setattr(arty_server, "synthesize", lambda text: (b"wav", []))
    return [json.loads(line) for line in client.get(f"{ROUTE}/teach", headers=HEADERS).text.splitlines()]


def test_five_sentences_teach_the_voice_and_a_wrong_one_is_asked_again(house, monkeypatch):
    check = house.check()
    events = lesson_with(monkeypatch, check, iter(["something else", *SENTENCES]))
    assert [event["number"] for event in events[:-1]] == [1, 1, 2, 3, 4, 5]
    assert events[1]["note"] == arty_server.NOT_THAT_SENTENCE and events[-1] == {"type": "lesson_over", "note": voice_check.LEARNED}
    assert not check.is_on and check.follow("on")["on"] and check.words_instead(voice(OWNER), ORDER) is None


def test_a_lesson_ends_after_fifteen_tries_and_changes_nothing(house, monkeypatch):
    events = lesson_with(monkeypatch, house.check(), iter(["something else"] * MOST_TRIES))
    assert len(events) == MOST_TRIES + 1 and events[-1]["note"] == voice_check.STOPPED_TEACHING and not house.path.exists()


def test_danger_ends_a_lesson_and_is_answered(house, monkeypatch):
    events = lesson_with(monkeypatch, house.check(), iter([DANGER]))
    assert [event["type"] for event in events] == ["lesson", "lesson_over", "chunk", "cancelled"] and events[2]["text"] == HELP


@pytest.mark.parametrize("sentence", [1, 5])
def test_forgetting_during_a_lesson_ends_it_and_nothing_is_saved_afterwards(house, monkeypatch, sentence):
    check = taught(house, is_on=False)

    def read():
        for number, words in enumerate(SENTENCES, 1):
            if number == sentence:
                check.follow("forget")
            yield words

    events = lesson_with(monkeypatch, check, read())
    assert len(events) == sentence + 1 and events[-1] == {"type": "lesson_over", "note": voice_check.FORGOTTEN_MEANWHILE}
    assert list(house.path.parent.iterdir()) == [] and check.state()["note"] == voice_guard.NOT_TAUGHT


def test_a_second_lesson_ends_the_first_with_its_own_words(house, monkeypatch):
    check = house.check()

    def read():
        yield SENTENCES[0]
        check.lesson()
        yield SENTENCES[1]

    events = lesson_with(monkeypatch, check, read())
    assert events[-1] == {"type": "lesson_over", "note": "I stopped this voice lesson, because another one was asked for."}
    first, _problem = check.lesson()
    second, _problem = check.lesson()
    assert check.take(first, read_out(OWNER)) == check.learn(first) == events[-1]["note"]
    check.follow("forget")
    assert check.learn(second) == voice_check.FORGOTTEN_MEANWHILE and not house.path.exists()


def test_forgetting_after_the_last_sentence_saves_nothing(house):
    check = house.check()
    lesson, _problem = check.lesson()
    for _ in SENTENCES:
        check.take(lesson, read_out(OWNER))
    check.follow("forget")
    assert check.learn(lesson) == voice_check.FORGOTTEN_MEANWHILE and not house.path.exists()


def test_a_lesson_that_is_forgotten_stops_listening(house, monkeypatch):
    check = house.check()
    closed = []

    class Silence:
        events = SimpleNamespace(get=lambda timeout: check.follow("forget") and (_ for _ in ()).throw(arty_server.queue.Empty()))

        def open(self):
            return self

        def close(self):
            closed.append(True)

    monkeypatch.setattr(arty_server, "VOICE_CHECK", check)
    monkeypatch.setattr(arty_server, "Ear", lambda *_args, **_options: Silence())
    events = [json.loads(line) for line in islice(arty_server._teaching_stream(), 10)]
    assert [event["type"] for event in events] == ["lesson", "waiting", "lesson_over"] and closed == [True]


def test_without_a_model_there_is_no_lesson(house, monkeypatch):
    events = lesson_with(monkeypatch, house.check(lambda: None), iter([]))
    assert events == [{"type": "lesson_over", "note": voice_guard.NOT_AVAILABLE}]


def test_the_routes_are_for_the_window_only_and_know_three_wishes(house, monkeypatch):
    monkeypatch.setattr(arty_server, "VOICE_CHECK", taught(house))
    assert client.get(ROUTE).status_code == client.post(ROUTE, json={"wish": "off"}).status_code == client.get(f"{ROUTE}/teach").status_code == 403
    assert client.post(ROUTE, json={"wish": "dance"}, headers=HEADERS).status_code == 422
    state = client.get(ROUTE, headers=HEADERS).json()
    assert set(state) == {"available", "taught", "on", "kept", "note", "folder"} and state["on"]
    assert client.post(ROUTE, json={"wish": "off"}, headers=HEADERS).json()["on"] is False


def test_the_brain_is_asked_for_the_fixed_help_text_only(monkeypatch):
    asked = []
    monkeypatch.setattr(brain, "_brain_call", lambda method, path, what, body: asked.append((method, path, body)) or (200, {"help": HELP}))
    assert brain.voice_help([{"role": "user", "content": DANGER}]) == HELP
    assert asked == [("POST", "/voice/help", {"messages": [{"role": "user", "content": DANGER}]})]
    monkeypatch.setattr(brain, "_brain_call", lambda *_args: (400, {"error": "no"}))
    with pytest.raises(brain.BrainError):
        brain.voice_help([])
