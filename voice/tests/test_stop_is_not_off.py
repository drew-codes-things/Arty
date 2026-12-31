import asyncio
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import pytest

import arty_voice
import wake
from listening import WHISPER_RATE, Utterance
from test_interruptions import SENTENCE_SECONDS, FakeClock, FakeSenses, Speakers, no_playback_latency, scripted_brain, until
from test_wake_spotter import Spotter

SOUNDS_LIKE_STOP = ("Arty, off.", "Arty of.", "Hey Arty, off", "Hearty off.", "Arty, stop.", "Arty, top.", "Artie stopped.")
CLEARLY_OFF = ("Arty, turn off.", "Hey Arty, switch off.", "Arty, stop listening.", "Arty, turn off please.", "Arty, stop listening, thank you.")
MAY_BE_OFF = ("Arty, off.", "Arty of.", "Hey Arty, off")
STATEMENT = "It is ten past three."


class Transcript:

    def __init__(self, words):
        self.words = words

    def finish(self):
        return self.words

    def cancel(self):
        return None


class Hears(FakeSenses):

    def __init__(self):
        super().__init__()
        self.words = ""

    def transcribe(self, model, audio, beam_size, primer=None, with_names=True):
        return self.words


class HearsTheWholeSentence(FakeSenses):

    def __init__(self, opening, whole):
        super().__init__()
        self.opening, self.whole = opening, whole

    def transcribe(self, model, audio, beam_size, primer=None, with_names=True):
        return self.opening if len(audio) <= arty_voice.WAKE_CHECK_BYTES else self.whole


class Speaking(Speakers):

    def __init__(self, clock, hold=False, plays_through=True):
        super().__init__(hold=hold, clock=clock)
        self.plays_through = plays_through
        self.switched = []

    async def play(self, wav):
        await super().play(wav)
        if self.plays_through:
            self.clock.now += SENTENCE_SECONDS

    async def wake_changed(self, enabled):
        self.switched.append(enabled)

    def said(self):
        return [event[2] for event in self.events if event[:2] == ("state", "speaking")]


def assistant_in_a_room(monkeypatch, wake_spotter=None, hold=False, reply=STATEMENT, plays_through=True):
    no_playback_latency(monkeypatch)
    clock = FakeClock()
    assistant = arty_voice.Assistant(Hears(), Speaking(clock, hold, plays_through), None, wake_spotter=wake_spotter)
    assistant.cue_seconds = None
    assistant.clock = clock
    asked, ask = scripted_brain(assistant, reply)
    monkeypatch.setattr(assistant, "ask_brain", ask)
    return assistant, asked


async def hears(assistant, words, seconds_later=0.0, seconds=1.0, overlapped=False):
    assistant.senses.words = words
    began = assistant.clock.now + seconds_later
    assistant.clock.now = began + seconds
    sound = Utterance(bytes(int(seconds * WHISPER_RATE) * 2), Transcript(words), assistant.clock.now, overlapped=overlapped)
    await assistant.handle_utterance(sound)


def said_after_an_answer(monkeypatch, words, seconds_later, **room):
    async def run():
        assistant, asked = assistant_in_a_room(monkeypatch, **room)
        await assistant.answer("what time is it")
        await hears(assistant, words, seconds_later)
        return assistant, len(asked)

    return asyncio.run(run())


@pytest.mark.parametrize("spotter", [None, Spotter(True)])
@pytest.mark.parametrize("words", SOUNDS_LIKE_STOP)
def test_words_that_sound_like_stop_only_stop_just_after_arty_spoke(monkeypatch, words, spotter):
    assistant, asked = said_after_an_answer(monkeypatch, words, 4.5, wake_spotter=spotter)
    assert assistant.wake_enabled and assistant.output.switched == []
    assert asked == 1 and assistant.conversation.messages == [] and assistant.listening_until == 0.0
    assert assistant.output.said() == [STATEMENT]


def test_words_that_sound_like_stop_only_stop_while_arty_speaks(monkeypatch):
    async def run():
        assistant, asked = assistant_in_a_room(monkeypatch, hold=True)
        assistant.senses.words = "hey arty what time is it"
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(Utterance(bytes(WHISPER_RATE), Transcript(assistant.senses.words)))
        await assistant.output.play_started.wait()
        await assistant.interrupt()
        chat = assistant.conversation.chat_id
        assistant.senses.words = "Arty, off."
        assistant.clock.now += 9.0
        assistant.hear(Utterance(bytes(WHISPER_RATE * 2 * 9), Transcript("Arty, off."), assistant.clock.now, overlapped=True))
        await until(lambda: assistant.conversation.chat_id != chat)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return assistant, len(asked)

    assistant, asked = asyncio.run(run())
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 1


@pytest.mark.parametrize("words", CLEARLY_OFF)
def test_a_clear_sentence_switches_off_at_any_time_and_says_how_to_come_back(monkeypatch, words):
    assistant, _ = said_after_an_answer(monkeypatch, words, 1.0)
    assert not assistant.wake_enabled and assistant.output.switched == [False]
    assert "Say Arty on" in assistant.output.said()[-1]


def said_slowly_after_an_answer(monkeypatch, opening, whole, seconds_later=1.0):
    async def run():
        assistant, asked = assistant_in_a_room(monkeypatch)
        await assistant.answer("what time is it")
        assistant.senses = HearsTheWholeSentence(opening, whole)
        await hears(assistant, whole, seconds_later, seconds=4.0)
        return assistant, [question for question, *_ in asked[1:]]

    return asyncio.run(run())


@pytest.mark.parametrize("opening, whole, request_made", [
    ("Hey Arty, switch off.", "Hey Arty, switch off the lights.", "switch off the lights."),
    ("Hey Arty, stop.", "Hey Arty, stop the timer.", "stop the timer."),
    ("Hey Arty, off.", "Hey Arty, off to bed, set an alarm.", "off to bed, set an alarm.")])
def test_what_comes_after_the_first_seconds_is_part_of_the_request(monkeypatch, opening, whole, request_made):
    assistant, asked = said_slowly_after_an_answer(monkeypatch, opening, whole)
    assert assistant.wake_enabled and assistant.output.switched == []
    assert asked == [request_made]


@pytest.mark.parametrize("whole", ["Arty, switch off.", ""])
def test_a_slow_switch_off_with_nothing_after_it_still_switches_off(monkeypatch, whole):
    assistant, asked = said_slowly_after_an_answer(monkeypatch, "Arty, switch off.", whole)
    assert assistant.output.switched == [False] and asked == []


def test_a_slow_stop_with_nothing_after_it_still_only_stops(monkeypatch):
    assistant, asked = said_slowly_after_an_answer(monkeypatch, "Arty, stop.", "Arty, stop.")
    assert assistant.wake_enabled and asked == [] and assistant.conversation.messages == []


@pytest.mark.parametrize("spotter", [None, Spotter(True)])
@pytest.mark.parametrize("words", MAY_BE_OFF)
def test_a_short_off_is_asked_about_once_arty_has_been_quiet(monkeypatch, words, spotter):
    assistant, asked = said_after_an_answer(monkeypatch, words, 5.5, wake_spotter=spotter)
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 1
    assert assistant.output.said() == [STATEMENT, arty_voice.SHALL_I_STOP_LISTENING]


def replies_to_the_question(monkeypatch, *replies, overlapped=False, seconds_later=0.5):
    async def run():
        assistant, asked = assistant_in_a_room(monkeypatch)
        await hears(assistant, "Arty, off.", 5.5)
        for words in replies:
            await hears(assistant, words, seconds_later, overlapped=overlapped)
        return assistant, len(asked)

    return asyncio.run(run())


@pytest.mark.parametrize("reply", ["Yes.", "Yes please.", "Okay.", "Turn off.", "Yes, stop listening.", "Arty, turn off.",
                                   "Yes, Arty.", "Arty, yes, please do it.", "Yeah, do it.", "Yes, yes."])
def test_a_yes_or_a_clear_sentence_after_the_question_switches_off(monkeypatch, reply):
    assistant, asked = replies_to_the_question(monkeypatch, reply)
    assert assistant.output.switched == [False] and not assistant.wake_enabled and asked == 0
    assert "Say Arty on" in assistant.output.said()[-1]


@pytest.mark.parametrize("reply", ["Arty, off.", "Arty, stop.", "Off.", "No.", "No thanks."])
def test_anything_less_clear_after_the_question_leaves_it_on_and_is_not_asked_again(monkeypatch, reply):
    assistant, asked = replies_to_the_question(monkeypatch, reply)
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 0
    assert assistant.output.said() == [arty_voice.SHALL_I_STOP_LISTENING]
    assert assistant.listening_until == 0.0


@pytest.mark.parametrize("reply", ["Okay, cool.", "Oh yes, lovely.", "Yeah, right.", "Sure, thanks.", "Okay, great.", "Yes, good."])
def test_a_reply_that_only_contains_a_yes_leaves_it_on(monkeypatch, reply):
    assistant, asked = replies_to_the_question(monkeypatch, reply)
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 0
    assert assistant.output.said() == [arty_voice.SHALL_I_STOP_LISTENING]
    assert assistant.listening_until == 0.0


@pytest.mark.parametrize("reply", ["Yes, what time is it?", "Do it."])
def test_a_reply_with_other_words_is_a_request_and_no_yes(monkeypatch, reply):
    assistant, asked = replies_to_the_question(monkeypatch, reply)
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 1


def test_a_request_after_the_question_is_answered_as_usual(monkeypatch):
    assistant, asked = replies_to_the_question(monkeypatch, "What time is it?", "Yes.")
    assert assistant.wake_enabled and asked >= 1 and assistant.output.said()[1] == STATEMENT


def test_a_yes_said_over_the_question_does_not_switch_off(monkeypatch):
    assistant, _ = replies_to_the_question(monkeypatch, "Yes.", overlapped=True, seconds_later=-0.1)
    assert assistant.wake_enabled and assistant.output.switched == []
    assert assistant.output.said() == [arty_voice.SHALL_I_STOP_LISTENING] * 2


def test_a_second_yes_said_over_the_question_leaves_it_on_and_is_not_asked_a_third_time(monkeypatch):
    assistant, asked = replies_to_the_question(monkeypatch, "Yes.", "Yes.", overlapped=True, seconds_later=-0.1)
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 0
    assert assistant.output.said() == [arty_voice.SHALL_I_STOP_LISTENING] * 2
    assert assistant.listening_until == 0.0


def test_a_yes_that_comes_too_late_does_not_switch_off(monkeypatch):
    async def run():
        assistant, asked = assistant_in_a_room(monkeypatch)
        await hears(assistant, "Arty, off.", 5.5)
        assistant.listening_until = 0.0
        await hears(assistant, "Hey Arty, yes please.", 20.0)
        return assistant, len(asked)

    assistant, asked = asyncio.run(run())
    assert assistant.wake_enabled and assistant.output.switched == [] and asked == 1


def test_the_five_seconds_begin_when_a_headset_has_played_what_it_was_sent(monkeypatch):
    assistant, _ = said_after_an_answer(monkeypatch, "Arty, off.", SENTENCE_SECONDS + 4.5, plays_through=False)
    assert assistant.wake_enabled and assistant.output.switched == []


def test_the_five_seconds_begin_at_once_when_arty_was_cut_off(monkeypatch):
    async def run():
        assistant, _ = assistant_in_a_room(monkeypatch, hold=True)
        assistant.turn_task = asyncio.create_task(assistant.answer("what time is it"))
        await assistant.output.play_started.wait()
        await assistant.interrupt()
        await asyncio.gather(assistant.turn_task, return_exceptions=True)
        await assistant.finish_interrupted()
        assistant.output.hold = False
        await hears(assistant, "Arty, off.", 5.1)
        return assistant

    assert asyncio.run(run()).output.said()[-1] == arty_voice.SHALL_I_STOP_LISTENING


def test_a_word_like_stop_does_nothing_while_the_wake_word_is_off(monkeypatch):
    async def run():
        assistant, _ = assistant_in_a_room(monkeypatch)
        await hears(assistant, "Arty, turn off.")
        chat = assistant.conversation.chat_id
        await hears(assistant, "Arty, stop.", 1.0)
        return assistant.wake_enabled, assistant.conversation.chat_id == chat

    assert asyncio.run(run()) == (False, True)


def test_the_way_back_names_the_name_arty_goes_by(monkeypatch):
    async def run():
        assistant, _ = assistant_in_a_room(monkeypatch)
        assistant.wake_list = types.SimpleNamespace(rules=wake.wake_rules(["Hey Jarvis"]))
        await hears(assistant, "Jarvis, turn off.")
        return assistant

    assistant = asyncio.run(run())
    assert not assistant.wake_enabled and "Say Jarvis on" in assistant.output.said()[-1]


@pytest.mark.parametrize("chosen, called", [(["Hey Jarvis"], "Hey Jarvis"), (["Computer"], "Hey Computer"), (None, "Hey Arty")])
def test_switched_on_it_names_the_name_arty_goes_by(monkeypatch, chosen, called):
    async def run():
        assistant, _ = assistant_in_a_room(monkeypatch)
        if chosen:
            assistant.wake_list = types.SimpleNamespace(rules=wake.wake_rules(chosen))
        assistant.wake_enabled = False
        await hears(assistant, f"{called.split()[1]} on.")
        return assistant

    assistant = asyncio.run(run())
    assert assistant.wake_enabled and assistant.output.said() == [f"I'm on. Say {called} when you need me."]


@pytest.mark.parametrize("words", ["Off.", "Top."])
def test_a_bare_word_like_stop_stops_after_a_statement(monkeypatch, words):
    assistant, asked = said_after_an_answer(monkeypatch, words, 1.0)
    assert asked == 1 and assistant.conversation.messages == []


def test_a_bare_off_answers_the_question_arty_just_asked(monkeypatch):
    _, asked = said_after_an_answer(monkeypatch, "Off.", 1.0, reply="Do you want the lights on or off?")
    assert asked == 2


@pytest.mark.parametrize("words", ["Arty, turn off the lights.", "Arty, stop the timer.", "Arty, on.", "Arty", "", "off", "the top"])
def test_other_words_do_not_sound_like_stop(words):
    assert not wake.sounds_like_stop(words)


def test_the_five_seconds_begin_after_all_sentences_a_headset_was_sent(monkeypatch):
    async def run():
        assistant, _ = assistant_in_a_room(monkeypatch, plays_through=False)
        await assistant.say_all([STATEMENT, STATEMENT])
        await hears(assistant, "Arty, off.", 2 * SENTENCE_SECONDS + 4.5)
        return assistant.output.said()

    assert asyncio.run(run()) == [STATEMENT, STATEMENT]


@pytest.mark.parametrize("sound_ends_after_the_failure", [-9.0, 3.0])
def test_the_five_seconds_begin_when_the_sound_of_a_failed_turn_is_over(monkeypatch, sound_ends_after_the_failure):
    async def run():
        assistant, _ = assistant_in_a_room(monkeypatch)

        async def fails_while_speaking():
            assistant.speaking = True
            assistant.spoke_until = assistant.clock.now + sound_ends_after_the_failure
            raise RuntimeError("the speakers went away")

        await assistant.run_turn(fails_while_speaking())
        await hears(assistant, "Arty, off.", max(0.0, sound_ends_after_the_failure) + 4.5)
        return assistant.output.said()

    assert asyncio.run(run()) == []
