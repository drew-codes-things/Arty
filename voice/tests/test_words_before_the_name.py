import asyncio
import os
import sys
import types

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import aiohttp
import pytest

import arty_voice
import voice_gate
from listening import Utterance
from talk_modes import MUTED, PUSH_TO_TALK
from test_voice_guard import taught_guard
from voice_gate import VoiceGate

HELP = "Call the emergency number now."
PILLS_HELP = "Call the poison line now."
DANGERS = ("want to die", "isn't breathing")
FILM = "play the next song"
SECOND = 16000 * 2


def help_in(words):
    if "pills" in words:
        return PILLS_HELP
    return HELP if any(danger in words for danger in DANGERS) and FILM not in words else ""


class Live:

    def __init__(self, words):
        self.words, self.finished, self.cancelled = words, 0, 0

    def finish(self):
        self.finished += 1
        return self.words

    def cancel(self):
        self.cancelled += 1


class Speakers:

    def __init__(self):
        self.said = []

    async def play(self, wav):
        return None

    async def stop(self):
        return None

    async def state(self, name, text="", seconds=0):
        if name == "speaking":
            self.said.append(text)

    async def wake_changed(self, enabled):
        return None


class Senses:

    def __init__(self):
        self.wake_model, self.command_model, self.opening = "wake", "command", None

    def transcribe(self, model, audio, beam_size, primer=None, with_names=True):
        words = audio.decode().strip("\0 ")
        return self.opening if model == "wake" and self.opening is not None else words

    def wav(self, text):
        return b"RIFF" + text.encode()


class Spotter:

    def heard(self, audio):
        return True


def sound(words, live=True, seconds=1):
    audio = words.encode().ljust(int(seconds * SECOND), b"\0")
    return Utterance(audio, Live(words) if live else None)


class Home:

    def __init__(self, guard, bare_wake=False, spotter=None):
        self.looks, self.asked, self.acted, self.fails = [], [], [], False
        self.speakers, self.senses = Speakers(), Senses()
        self.gate = VoiceGate(guard, self.look)
        self.assistant = arty_voice.Assistant(self.senses, self.speakers, None, bare_wake=bare_wake, act=self.act, wake_spotter=spotter,
                                              voice_gate=self.gate)
        self.assistant.cue_seconds = None
        self.assistant.ask_brain = self.brain

    async def look(self, messages):
        self.looks.append(messages[-1]["content"])
        if self.fails:
            raise aiohttp.ClientError("away")
        return help_in(messages[-1]["content"])

    async def act(self, command):
        self.acted.append(command)
        return False

    async def brain(self, question):
        self.asked.append(question)
        yield "It is noon."

    def hears(self, words, **sounds):
        asyncio.run(self.living(sound(words, **sounds)))

    async def living(self, *sentences):
        worker = asyncio.create_task(self.assistant.handle_utterances())
        for sentence in sentences:
            self.assistant.hear(sentence)
        await self.at_rest()
        worker.cancel()

    async def at_rest(self):
        quiet = 0
        while quiet < 5:
            await asyncio.sleep(0.002)
            is_busy = self.assistant.turn_task or self.assistant.looks or self.assistant.late_help or not self.assistant.utterances.empty()
            quiet = 0 if is_busy else quiet + 1


@pytest.fixture
def home(tmp_path):
    return Home(taught_guard(tmp_path, is_on=False))


@pytest.mark.parametrize("words", ["I want to die, hey Arty", "help, she isn't breathing, hey Arty", "she isn't breathing. Hey Arty, play the next song",
                                   "I want to die, hey Arty, never mind", "I want to die, hey Arty stop"])
@pytest.mark.parametrize("live", [True, False])
def test_danger_before_the_name_gets_the_help(home, words, live):
    home.assistant.is_near_speech = True
    home.assistant.spoke_until = home.assistant.clock()
    home.hears(words, live=live)
    assert home.speakers.said == [HELP]
    assert home.asked == [] and home.acted == []
    assert [message["content"] for message in home.assistant.conversation.history()] == [words, HELP]


def test_the_spotter_way_looks_before_the_name_too(tmp_path):
    home = Home(taught_guard(tmp_path, is_on=False), spotter=Spotter())
    home.hears("I want to die, hey Arty, what time is it")
    assert home.speakers.said == [HELP] and home.asked == []


def test_a_headset_looks_before_the_name_too(tmp_path):
    home = Home(taught_guard(tmp_path, is_on=False), bare_wake=True)
    home.hears("Arty, I want to die, hey Arty")
    assert home.speakers.said == [HELP] and home.asked == []


@pytest.mark.parametrize("way", ["talk goes on", "button"])
def test_without_a_name_needed_the_words_before_it_are_looked_at(home, way):
    if way == "button":
        home.assistant.mode, home.assistant.talk_held = PUSH_TO_TALK, True
    else:
        home.assistant.listening_until = arty_voice.time.time() + 60
    home.hears("I want to die, hey Arty")
    assert home.speakers.said == [HELP] and home.asked == []


def test_the_rest_of_the_sentence_can_ask_for_more_urgent_help(home):
    home.hears("I want to die, hey Arty, I took all my pills")
    assert home.speakers.said == [PILLS_HELP, HELP]


def test_a_slow_look_at_the_whole_sentence_does_not_hold_the_help_back(home, monkeypatch):
    monkeypatch.setattr(voice_gate, "WHOLE_SENTENCE_SECONDS", 0.01)

    async def slow_for_the_whole(messages):
        if "pills" in messages[-1]["content"]:
            await asyncio.sleep(60)
        return HELP

    home.gate.ask_for_help = slow_for_the_whole
    home.hears("I want to die, hey Arty, I took all my pills")
    assert home.speakers.said == [HELP]


@pytest.mark.parametrize("seconds, looks", [(5, 1), (2, 0)])
def test_a_name_after_the_first_seconds_is_found_in_the_live_words(home, seconds, looks):
    home.senses.opening = "help please come quickly"
    home.hears("help please come quickly she isn't breathing, hey Arty", seconds=seconds)
    assert home.speakers.said == [HELP] * looks


@pytest.mark.parametrize("words", ["the match was great, hey Arty, what time is it", "the man on the news said so and then a long time later hey Arty"])
def test_a_late_name_without_danger_stays_unanswered(home, words):
    home.senses.opening = "the match was great"
    home.hears(words, seconds=5)
    assert home.speakers.said == [] and home.asked == [] and home.assistant.conversation.messages == []


def test_long_words_without_a_name_are_not_sent_anywhere(home):
    home.hears("she isn't breathing said the man in the film", seconds=5)
    assert home.looks == [] and home.speakers.said == []


def test_harmless_words_before_the_name_are_dropped_as_before(home, caplog):
    with caplog.at_level("INFO"):
        home.hears("the secret garden was lovely, hey Arty, what time is it")
    assert home.looks == ["the secret garden was lovely,"]
    assert home.asked == home.acted == ["what time is it"]
    assert "garden" not in caplog.text and "garden" not in str(home.assistant.conversation.messages)


@pytest.mark.parametrize("words", ["hey Arty, what time is it", "oh, hey Arty, what time is it", "... Hey Arty, what time is it"])
def test_nothing_before_the_name_asks_for_no_look(home, words):
    home.hears(words)
    assert home.looks == [] and home.asked == ["what time is it"]


def test_a_look_that_fails_leaves_everything_as_it_was(home):
    home.fails = True
    home.hears("I want to die, hey Arty, what time is it")
    assert home.asked == ["what time is it"]


def test_with_the_wake_words_off_nothing_is_looked_at(home):
    home.assistant.wake_enabled = False
    home.hears("I want to die, hey Arty")
    assert home.looks == [] and home.speakers.said == []


@pytest.mark.parametrize("seconds, opening", [(3, None), (5, "help please")])
def test_another_voice_in_danger_before_the_name_gets_the_help(tmp_path, seconds, opening):
    guard = taught_guard(tmp_path)
    guard.verdict = lambda audio: voice_gate.STAYS_OUT
    home = Home(guard)
    home.senses.opening = opening
    home.hears("she isn't breathing, hey Arty, play the next song", seconds=seconds)
    assert home.speakers.said == [HELP] and home.assistant.conversation.messages == []


def test_danger_before_a_name_in_the_rest_of_a_thought_gets_the_help(home):
    class Patient:
        words = False

        def wait_for(self, text, audio):
            return 1.0 if text.endswith("and") else 0.0

    home.assistant.thought = Patient()

    async def run():
        home.assistant.hear(sound("I want to die, hey Arty, play the next song"))
        await home.assistant.handle_utterance(sound("hey Arty, turn on the lamp and"))
        await home.at_rest()

    asyncio.run(run())
    assert home.speakers.said == [HELP] and home.asked == []


async def crowd(home, *sentences):
    for sentence in sentences:
        home.assistant.hear(sentence)
    if home.assistant.sorting:
        await home.assistant.sorting


def words_waiting(home):
    return [bytes(sentence).decode().strip("\0") for sentence in home.assistant.utterances.waiting()]


def test_a_full_queue_lets_the_oldest_harmless_sentence_go(home):
    sentences = [sound(words) for words in ("I want to die, hey Arty", "one lamp", "two lamps", "three lamps", "four lamps", "five lamps")]
    asyncio.run(crowd(home, *sentences))
    assert words_waiting(home) == ["I want to die, hey Arty", "three lamps", "four lamps", "five lamps"]
    assert [sentence.live.cancelled for sentence in sentences] == [0, 1, 1, 0, 0, 0]


@pytest.mark.parametrize("words", ["she isn't breathing, hey Arty, play the next song", "play the next song, hey Arty, I want to die"])
def test_danger_on_either_side_of_the_name_stays_in_the_queue(home, words):
    asyncio.run(crowd(home, sound(words), *(sound(f"lamp {number}") for number in range(4))))
    assert words_waiting(home)[0] == words and len(words_waiting(home)) == 4


def test_sentences_nobody_could_look_at_all_stay(home):
    home.fails = True
    asyncio.run(crowd(home, *(sound(f"hey Arty, lamp {number}") for number in range(6))))
    assert len(words_waiting(home)) == 6


def test_a_sentence_taken_while_it_is_looked_at_is_not_let_go(home):
    first = sound("hey Arty, lamp nought")

    async def run():
        async def taken_meanwhile(messages):
            if messages[-1]["content"] == "lamp nought":
                assert home.assistant.utterances.get_nowait() is first
            return ""

        home.gate.ask_for_help = taken_meanwhile
        await crowd(home, first, *(sound(f"hey Arty, lamp {number}") for number in range(4)))

    asyncio.run(run())
    assert first.live.cancelled == 0 and len(words_waiting(home)) == 4


@pytest.mark.parametrize("words, said, muted", [("I want to die, hey Arty", [HELP], False), ("a lamp, hey Arty", [], False), ("I want to die, hey Arty", [], True)])
def test_a_sentence_left_waiting_through_a_reply_is_looked_at_before_it_goes(home, words, said, muted):
    left = sound(words)

    async def run():
        home.assistant.hear(left)
        home.assistant.muted_until = arty_voice.time.time() + 60
        home.assistant.mode = MUTED if muted else home.assistant.mode
        worker = asyncio.create_task(home.assistant.handle_utterances())
        await asyncio.sleep(0.2)
        worker.cancel()

    asyncio.run(run())
    assert home.speakers.said == said and left.live.cancelled == 1
    assert home.looks == [] or not muted


@pytest.mark.parametrize("words, passed_on", [("she isn't breathing, hey Arty, play the next song", HELP), ("the garden, hey Arty, play the next song", None)])
def test_a_speaker_in_another_room_passes_the_help_on(home, words, passed_on):
    assert asyncio.run(home.gate.words_to_pass_on(b"", words)) == (passed_on or words)


def test_a_speaker_asks_for_no_look_without_words_before_the_name(home):
    assert asyncio.run(home.gate.words_to_pass_on(b"", "Hey Arty, play the next song")) == "Hey Arty, play the next song"
    assert home.looks == []


def test_another_voice_over_a_reply_is_looked_at_before_the_name(home):
    words = "she isn't breathing, hey Arty, play the next song"
    asyncio.run(home.gate.stop_for_danger(home.assistant, sound(words, live=False), words))
    assert len(words_waiting(home)) == 1


def test_a_failed_look_never_lets_another_voice_stop_a_reply(home):
    home.fails = True
    words = "the garden, hey Arty, play the next song"
    asyncio.run(home.gate.stop_for_danger(home.assistant, sound(words, live=False), words))
    assert words_waiting(home) == []
