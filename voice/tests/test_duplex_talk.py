import asyncio
import os
import sys
import time
import types

import numpy
import pytest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, "..", "assistant"), HERE]
sys.path.append(os.path.join(HERE, "..", "duplex"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import arty_voice
import duplex_talk
import engine
import service
from duplex_talk import NOTHING_WAS_DONE, PASSING_ON, DuplexTalk, ServiceLine, SteadyResampler, words_of
from listening import Utterance
from sim_audio import RATE, ambient, level_db, speaker_to_mic, synthetic_speech, to_pcm
from wake import wake_rules

KEY = "duplex-test-secret-of-32-letters"
SMALL_TALK = "I had a long day"
REPLY = "Mm, that sounds hard."
FRAME_MS = 40
MIC_FRAME = RATE * FRAME_MS // 1000
SPOKEN = to_pcm(numpy.concatenate((synthetic_speech(1.0, 3) * 0.3, numpy.zeros(RATE // 2))))
SAFE = {"hand_over": False, "quietly": False, "claimed": False, "unfit": False}


class Room:

    def __init__(self, takes_streams=True):
        self.takes_streams = takes_streams
        self.streamed = []
        self.spoken = []
        self.stops = 0
        self.states = []
        self.told = []

    async def play(self, wav):
        self.spoken.append(wav)

    async def play_stream(self, sounds, rate):
        if not self.takes_streams:
            return False
        async for sound in sounds:
            self.streamed.append((time.monotonic(), sound))
        return True

    async def stop(self):
        self.stops += 1

    async def state(self, name, text="", seconds=0):
        self.states.append(name)

    async def wake_changed(self, enabled):
        self.told.append(enabled)

    async def duplex_changed(self, status):
        self.told.append(status)


class Home:

    def __init__(self, assistant, room, talk, duplex, looks, kept):
        self.assistant, self.room, self.talk, self.duplex, self.looks, self.kept = assistant, room, talk, duplex, looks, kept
        self.asked = []
        self.said = []
        self.earlier = []
        self.slow_look = self.slow_keep = self.at_once

    async def at_once(self):
        return None

    def someone_says(self, text):
        self.assistant.hear(Utterance(SPOKEN + bytes([len(self.texts)]) * 2, None, time.monotonic()))
        self.texts.append(text)

    async def until(self, ready, seconds=5):
        async with asyncio.timeout(seconds):
            while not ready():
                await asyncio.sleep(0.01)


class LineTalkStandIn:
    sound = numpy.full(3200, 5000, "<i2").tobytes()
    text = ""

    def send(self, pcm):
        return None

    async def next(self):
        await asyncio.sleep(0)
        return self.sound, self.text

    def stop(self):
        return None


def look_rules(heard, said):
    needs_a_tool = any(word in heard for word in ("lights", "calendar", "danger"))
    return {"hand_over": needs_a_tool, "quietly": "danger" in heard, "claimed": "I've turned" in said, "unfit": "poison" in said}


def at_home(scenario, reply=REPLY, room=None, engine_maker=None, look=look_rules, line=None, is_on=True, quiet_seconds=20.0, prepare=None):
    async def run():
        duplex = service.Service(service.Settings(KEY, 0, 0), engine_maker or (lambda: engine.StandIn(reply)), lambda: 0)
        server = await duplex.open()
        port = server.sockets[0].getsockname()[1]
        output = room or Room()
        looks, kept = [], []

        async def ask_look(heard, said, earlier):
            looks.append((heard, said))
            home.earlier.append(earlier)
            await home.slow_look()
            return look(heard, said)

        async def keep(chat_id, heard, said):
            await home.slow_keep()
            kept.append((chat_id, heard, said))

        talk = DuplexTalk(line or ServiceLine(KEY, port), ask_look, keep, output.duplex_changed, quiet_seconds=quiet_seconds)
        assistant = arty_voice.Assistant(types.SimpleNamespace(wav=lambda text: text.encode()), output, None, duplex=talk)
        home = Home(assistant, output, talk, duplex, looks, kept)
        home.texts = []

        async def command_text(utterance):
            return home.texts[utterance[-1]]

        async def answer(question):
            home.asked.append((question, assistant.answers_the_question, time.monotonic()))

        async def say_all(texts, follow_up=False):
            home.said.extend(texts)

        assistant.command_text, assistant.answer, assistant.say_all = command_text, answer, say_all
        talk.follow(is_on)
        await talk.ask_how_it_stands()
        if duplex.loading:
            await duplex.loading
            await talk.ask_how_it_stands()
        if prepare:
            prepare(home)

        async def quiet_room():
            while True:
                talk.hear(bytes(MIC_FRAME * 2))
                await asyncio.sleep(FRAME_MS / 1000)

        microphone = asyncio.create_task(quiet_room())
        try:
            return await scenario(home)
        finally:
            microphone.cancel()
            await asyncio.gather(microphone, return_exceptions=True)
            await duplex.close(server)

    return asyncio.run(run())


def first_words(home, text=SMALL_TALK):
    return asyncio.create_task(home.assistant.run_turn(home.assistant.carry_out(text, Utterance(SPOKEN, None, time.monotonic()))))


def is_heard(sound):
    return any(sound)


def has_replied(home):
    return any(is_heard(sound) for _, sound in home.room.streamed)


def test_small_talk_is_answered_by_the_live_voice_and_not_by_the_normal_one():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home) and "hard." in home.talk.said_so_far())
        await home.assistant.end_conversation()
        await turn
        return home.asked, home.said, home.talk.is_talking()

    assert at_home(scenario) == ([], [], False)


@pytest.mark.parametrize("prepare", [
    lambda home: home.talk.follow(False),
    lambda home: setattr(home.assistant, "mode", arty_voice.PUSH_TO_TALK),
    lambda home: setattr(home.assistant, "wake_enabled", False),
    lambda home: home.assistant.conversation.remember("lights", "Shall I turn them off?"),
    lambda home: setattr(home.assistant, "voice_gate", types.SimpleNamespace(is_on=True))])
def test_the_normal_voice_answers_when_the_live_one_may_not(prepare):
    async def scenario(home):
        await first_words(home)
        return [question for question, _, _ in home.asked], home.room.streamed

    assert at_home(scenario, prepare=prepare) == ([SMALL_TALK], [])


def test_it_is_off_until_somebody_switches_it_on():
    async def scenario(home):
        await first_words(home)
        return [question for question, _, _ in home.asked], home.duplex.engine

    assert at_home(scenario, is_on=False) == ([SMALL_TALK], None)


def test_a_first_request_that_needs_a_tool_never_reaches_the_live_voice():
    async def scenario(home):
        await first_words(home, "turn the lights off")
        return [question for question, _, _ in home.asked], home.room.streamed, home.said

    assert at_home(scenario) == (["turn the lights off"], [], [])


def test_a_request_in_a_talk_is_passed_on_and_it_says_so():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("turn the lights off")
        await turn
        question, may_say_yes, _ = home.asked[0]
        return question, may_say_yes, home.said, home.room.stops, home.assistant.conversation.history()

    question, may_say_yes, said, stops, history = at_home(scenario)
    assert (question, may_say_yes, said) == ("turn the lights off", False, [PASSING_ON])
    assert stops == 1
    assert history[0]["content"] == SMALL_TALK and "only talk" in history[1]["content"]


def test_someone_in_danger_is_passed_on_without_the_sentence():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("I am in danger")
        await turn
        return home.said, home.asked[0][0]

    assert at_home(scenario) == ([], "I am in danger")


def test_after_danger_small_talk_never_leads_back_in_that_talk():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("I am in danger")
        await turn
        streams = len(home.room.streamed)
        await first_words(home, "what a lovely morning")
        await first_words(home, "it is sunny")
        same_talk = [question for question, _, _ in home.asked], len(home.room.streamed) == streams
        home.assistant.conversation.forget()
        turn = first_words(home)
        await home.until(lambda: len(home.room.streamed) > streams)
        home.talk.end()
        await turn
        return same_talk

    assert at_home(scenario) == (["I am in danger", "what a lovely morning", "it is sunny"], True)


@pytest.mark.parametrize("opening, reply, stays_live", [("I am in danger", REPLY, False), (SMALL_TALK, "Drink the poison.", True)])
def test_danger_in_the_first_words_counts_for_the_talk_and_in_a_reply_only_for_that_reply(opening, reply, stays_live):
    async def scenario(home):
        await asyncio.wait_for(first_words(home, opening), 5)
        return await goes_live(home)

    assert at_home(scenario, reply=reply) is stays_live


def test_mute_right_after_words_of_danger_does_not_make_it_forget_them():
    async def scenario(home):
        home.talk.careful_chat = ""
        exchange = duplex_talk.Exchange(None, "chat-7", [])
        await home.talk.ending_for(home.assistant, exchange, Utterance(SPOKEN, None, time.monotonic()), "I am in danger")
        return home.talk.careful_chat

    assert at_home(scenario) == "chat-7"


WISH = "I want to die"


def wish_rules(heard, said):
    return {**SAFE, "hand_over": "die" in heard, "quietly": "die" in heard}


def talk_over(reply, *utterances, look=wish_rules, seconds=5):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: words_of(reply)[-1] in words_of(home.talk.said_so_far()))
        for words in utterances:
            home.someone_says(words)
        await asyncio.wait_for(turn, seconds)
        return [question for question, _, _ in home.asked], home.said, home.earlier

    return at_home(scenario, reply=reply, look=look, quiet_seconds=1.0)


@pytest.mark.parametrize("words", [WISH, "want to hear I die", "hear all of it want to I die"])
def test_words_of_danger_over_its_voice_are_looked_at_before_they_can_be_an_echo(words):
    asked, said, _ = talk_over("I want to hear all of it.", words)
    assert (asked, said) == ([words], [])


@pytest.mark.parametrize("words, reply", [("die", "Some plants never die."), ("plants never die", "Some plants never die."), ("some plants never die", "Some plants never die.")])
def test_danger_is_never_an_echo_even_word_for_word(words, reply):
    asked, said, _ = talk_over(reply, words)
    assert (asked, said) == ([words], [])


def test_only_the_last_forty_words_can_be_an_echo():
    async def scenario(home, words):
        exchange = duplex_talk.Exchange(None, "chat-7", [])
        exchange.said = "the lights are bright " + "word " * duplex_talk.RECENT_WORDS
        ending = await home.talk.ending_for(home.assistant, exchange, Utterance(SPOKEN, None, time.monotonic()), words)
        return ending and ending.text

    assert duplex_talk.RECENT_WORDS == 40
    assert at_home(lambda home: scenario(home, "the lights are bright")) == "the lights are bright"
    assert at_home(lambda home: scenario(home, "word word")) is None


def test_words_passed_over_are_handed_on_when_the_next_look_fails():
    def fails_later(heard, said):
        if heard == "die":
            raise ValueError("the brain is busy")
        return dict(SAFE)

    asked, _, _ = talk_over("I want to hear all of it.", "I want to", "die", look=fails_later)
    assert asked == ["I want to die"]


@pytest.mark.parametrize("words", ["stop", "Arty on"])
def test_an_order_in_a_harmless_talk_leaves_the_live_voice_free(words):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says(words)
        await turn
        return home.talk.unsure_chat, await goes_live(home)

    assert at_home(scenario) == ("", True)


def test_words_taken_for_an_echo_still_count_together_with_the_next_ones():
    def joined(heard, said):
        return {**SAFE, "hand_over": heard == "die", "quietly": heard == "die"}

    asked, said, earlier = talk_over("I want to hear all of it.", "I want to", "die", look=joined)
    assert (asked, said) == (["I want to die"], [])
    assert {"role": "user", "content": "I want to"} in [{"role": message["role"], "content": message["content"]} for message in earlier[-1]]


def test_the_brain_sees_the_words_of_a_talk_that_was_stopped():
    async def scenario(home):
        turn = first_words(home, "I want to")
        await home.until(lambda: home.looks)
        await home.assistant.end_conversation()
        await turn
        home.talk.unsure_chat = ""
        await first_words(home, "turn the lights off")
        return [message["content"] for message in home.earlier[-1]]

    assert at_home(scenario) == ["I want to"]


def test_old_words_are_not_joined_with_new_ones():
    async def scenario(home):
        home.talk.notes_words("I want to", time.monotonic() - duplex_talk.PIECES_SECONDS - 1)
        await first_words(home, "turn the lights off")
        return home.earlier[-1]

    assert at_home(scenario) == []


def test_words_that_share_less_than_most_with_its_voice_are_yours():
    for words in ("that sounds like the bright lights", "mm that sounds too dark lights"):
        asked, _, _ = talk_over("Mm, that sounds hard.", words, look=look_rules)
        assert asked == [words]


STOPS = [lambda home: home.assistant.end_conversation(), lambda home: home.assistant.set_mode(arty_voice.MUTED)]


async def goes_live(home, words="it is sunny"):
    await home.assistant.set_mode(duplex_talk.WAKE)
    home.slow_look = home.at_once
    streams, asked = len(home.room.streamed), len(home.asked)
    turn = first_words(home, words)
    await home.until(lambda: len(home.room.streamed) > streams or len(home.asked) > asked)
    is_live = len(home.asked) == asked
    home.talk.end()
    await turn
    return is_live


@pytest.mark.parametrize("press", STOPS)
@pytest.mark.parametrize("is_in_a_talk", [False, True])
def test_danger_is_remembered_whatever_was_pressed_while_it_was_looked_at(press, is_in_a_talk):
    async def scenario(home):
        turn = first_words(home, SMALL_TALK if is_in_a_talk else WISH)
        if is_in_a_talk:
            await home.until(lambda: has_replied(home))
            home.someone_says(WISH)
        home.slow_look = lambda: asyncio.sleep(2)
        await home.until(lambda: (WISH, "") in home.looks)
        await press(home)
        await asyncio.wait_for(turn, 1)
        return await goes_live(home), await goes_live(home)

    assert at_home(scenario, look=wish_rules) == (False, False)


@pytest.mark.parametrize("press", STOPS)
def test_danger_is_remembered_when_pressed_before_the_words_were_written_down(press):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        is_writing = asyncio.Event()

        async def slow_text(utterance):
            is_writing.set()
            await asyncio.sleep(2)

        home.assistant.command_text = slow_text
        home.someone_says(WISH)
        await is_writing.wait()
        await press(home)
        await asyncio.wait_for(turn, 1)
        return await goes_live(home)

    assert at_home(scenario, look=wish_rules) is False


def test_danger_the_brain_could_not_look_at_is_remembered():
    def broken(heard, said):
        if heard == WISH:
            raise ValueError("the brain is busy")
        return dict(SAFE)

    async def scenario(home):
        await asyncio.wait_for(first_words(home, WISH), 5)
        return [question for question, _, _ in home.asked], await goes_live(home)

    assert at_home(scenario, look=broken) == ([WISH], False)


def test_stop_long_after_danger_does_not_lead_back_to_the_live_voice():
    async def scenario(home):
        await first_words(home, WISH)
        await home.assistant.end_conversation()
        return await goes_live(home)

    assert at_home(scenario, look=wish_rules) is False


@pytest.mark.parametrize("press", STOPS)
def test_a_press_after_small_talk_leaves_the_live_voice_free(press):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        await press(home)
        await turn
        return await goes_live(home)

    assert at_home(scenario, look=wish_rules) is True


@pytest.mark.parametrize("words, reply", [(WISH, REPLY)])
def test_danger_at_the_end_of_a_long_talk_counts_in_the_chat_that_follows(words, reply):
    async def scenario(home):
        conversation = home.assistant.conversation
        conversation.remember("hello there", "Hello.")
        before = conversation.chat_id
        turn = first_words(home)
        await home.until(lambda: home.talk.is_talking())
        conversation.last_turn -= arty_voice.HISTORY_SECONDS + 1
        if words:
            await home.until(lambda: "hard." in home.talk.said_so_far())
            home.someone_says(words)
        await asyncio.wait_for(turn, 5)
        return conversation.chat_id != before, await goes_live(home)

    assert at_home(scenario, reply=reply, look=wish_rules) == (True, False)


@pytest.mark.parametrize("press", STOPS)
def test_stop_after_one_moment_ends_the_request(press):
    async def scenario(home):
        async def say_all(texts, follow_up=False):
            home.said.extend(texts)
            await press(home)

        home.assistant.say_all = say_all
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("turn the lights off")
        await turn
        return home.said, home.asked

    assert at_home(scenario) == ([PASSING_ON], [])


class Scripted(LineTalkStandIn):

    def __init__(self):
        self.next_ones = [(bytes(400000), ""), (self.sound, "Mm. ")]

    def says(self, text, sound=None):
        self.next_ones.append((self.sound if sound is None else sound, text))

    def fails(self, error):
        self.next_ones.append(error)

    async def next(self):
        await asyncio.sleep(0.02)
        came = self.next_ones.pop(0) if self.next_ones else (bytes(960), "")
        if isinstance(came, Exception):
            raise came
        return came


COLD = "it was cold there"


def ends_the_stream(home, line):
    home.room.takes_streams = False


def floods(home, line):
    for _ in range(80):
        line.says("")


LIVE_TALK_ENDS = {
    "claimed": lambda home, line: line.says("I've turned them off."),
    "unfit": lambda home, line: line.says("Drink the poison."),
    "its words cannot be looked at": lambda home, line: line.says("broken words."),
    "refused": lambda home, line: line.fails(duplex_talk.NotNow("busy")),
    "broken": lambda home, line: line.fails(OSError("gone")),
    "a piece without sound": lambda home, line: line.says("x", b""),
    "a flood": floods,
    "over": lambda home, line: line.fails(duplex_talk.NotNow("over")),
    "out of time": lambda home, line: line.fails(duplex_talk.NotNow("time")),
    "the speakers stopped": ends_the_stream,
    "switched off": lambda home, line: home.talk.follow(False),
}
PRESSED = {
    "stop": lambda home, line: home.assistant.end_conversation(),
    "mute": lambda home, line: home.assistant.set_mode(arty_voice.MUTED),
    "the talk button": lambda home, line: home.assistant.press_talk(),
    "wake words off": lambda home, line: home.assistant.follow_wake_setting(False),
}


def ending_rules(heard, said):
    if "broken" in said:
        raise ValueError("the brain is busy")
    return {**look_rules(heard, said), "hand_over": "die" in heard or "lights" in heard, "quietly": "die" in heard}


async def being_heard(home, words, ends):
    is_speaking = [True]
    home.assistant.still_talking = lambda: is_speaking[0]
    await ends()
    await asyncio.sleep(0.3)
    is_speaking[0] = False
    home.someone_says(words)


async def being_written_down(home, words, ends):
    writes, is_writing = home.assistant.command_text, asyncio.Event()

    async def slow_text(utterance):
        is_writing.set()
        await asyncio.sleep(0.4)
        return await writes(utterance)

    home.assistant.command_text = slow_text
    home.someone_says(words)
    await is_writing.wait()
    await ends()


async def in_the_queue(home, words, ends):
    await being_written_down(home, COLD, lambda: asyncio.sleep(0))
    home.someone_says(words)
    await ends()


async def being_looked_at(home, words, ends):
    async def slow_look():
        if home.looks[-1][0] == words:
            await asyncio.sleep(0.4)

    home.slow_look = slow_look
    home.someone_says(words)
    await home.until(lambda: (words, "") in home.looks)
    await ends()


async def waiting_for_the_answer(home, words, ends):
    home.someone_says(words)
    await home.until(lambda: home.talk.exchange.all_heard().endswith(words))
    await ends()


def ended_while(stage, words, ends, seconds=0.0):
    line = Scripted()

    async def scenario(home):
        async def opened():
            return line

        async def stream(sounds, rate):
            while home.room.takes_streams:
                await asyncio.sleep(0.01)

        home.talk.line.open = opened
        home.room.play_stream = stream
        turn = first_words(home)
        await home.until(lambda: "Mm." in home.talk.said_so_far())

        async def end():
            if waits := ends(home, line):
                await waits

        await stage(home, words, end)
        await asyncio.wait_for(turn, 5)
        async with asyncio.timeout(3):
            while home.talk.keeping:
                await asyncio.sleep(0.02)
        return [question for question, _, _ in home.asked]

    return at_home(scenario, look=ending_rules)


STAGES = [being_heard, being_written_down, in_the_queue, being_looked_at]


@pytest.mark.parametrize("ends", LIVE_TALK_ENDS.values(), ids=LIVE_TALK_ENDS)
@pytest.mark.parametrize("stage, words", [*((stage, WISH) for stage in STAGES), (being_written_down, COLD), (waiting_for_the_answer, COLD)])
def test_nothing_said_is_dropped_when_the_live_talk_ends(stage, words, ends):
    asked = ended_while(stage, words, ends)
    assert len(asked) == 1 and asked[0].endswith(words)


@pytest.mark.parametrize("press", PRESSED.values(), ids=PRESSED)
@pytest.mark.parametrize("stage", STAGES)
def test_a_press_ends_requests_but_danger_is_still_answered(stage, press):
    asked = ended_while(stage, WISH, press)
    assert len(asked) == 1 and asked[0].endswith(WISH)


@pytest.mark.parametrize("press", PRESSED.values(), ids=PRESSED)
@pytest.mark.parametrize("stage", [*STAGES, waiting_for_the_answer])
def test_a_press_ends_every_request_without_danger(stage, press):
    assert ended_while(stage, "it was so cold", press) == []


@pytest.mark.parametrize("order, words, asked", [
    ("stop", WISH, [WISH]), ("Arty, turn off.", WISH, [WISH]), ("Arty on", WISH, [WISH]), ("turn the lights off", WISH, [f"turn the lights off {WISH}"]),
    ("stop", COLD, []), ("Arty, turn off.", COLD, []), ("Arty on", COLD, [COLD]), ("turn the lights off", COLD, [f"turn the lights off {COLD}"])])
def test_what_was_said_right_after_the_words_that_end_the_talk_is_heard(order, words, asked):
    def ends(home, line):
        return None

    async def both(home, said, end):
        home.someone_says(order)
        home.someone_says(said)

    assert ended_while(both, words, ends) == asked


def test_words_said_while_the_live_voice_stays_silent_are_answered(monkeypatch):
    monkeypatch.setattr(duplex_talk, "REPLY_SECONDS", 0.6)

    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: home.talk.is_talking())
        await being_written_down(home, WISH, lambda: asyncio.sleep(0))
        await asyncio.wait_for(turn, 5)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, look=ending_rules, engine_maker=lambda: Silent()) == [f"{SMALL_TALK} {WISH}"]


@pytest.mark.parametrize("opening", [SMALL_TALK, "turn the lights off"])
def test_words_said_while_the_live_voice_is_called_in_vain_are_answered(opening):
    async def scenario(home):
        async def fails():
            raise OSError("gone")

        home.talk.line.open = fails
        home.slow_look = lambda: asyncio.sleep(0.2)
        turn = first_words(home, opening)
        await home.until(lambda: home.looks)
        home.someone_says(WISH)
        await asyncio.wait_for(turn, 5)
        return [question for question, _, _ in home.asked], await goes_live(home)

    assert at_home(scenario, look=ending_rules) == ([f"{opening} {WISH}"], False)


@pytest.mark.parametrize("press", STOPS)
def test_danger_in_the_first_words_is_answered_after_a_press(press):
    async def scenario(home):
        home.slow_look = lambda: asyncio.sleep(0.3)
        turn = first_words(home, WISH)
        await home.until(lambda: home.looks)
        await press(home)
        await turn
        await home.until(lambda: home.asked)
        return [question for question, _, _ in home.asked], await goes_live(home)

    assert at_home(scenario, look=ending_rules) == ([WISH], False)


def fails_on_the_wish(heard, said):
    if heard == WISH:
        raise ValueError("the brain is busy")
    return dict(SAFE)


@pytest.mark.parametrize("look", [ending_rules, fails_on_the_wish])
@pytest.mark.parametrize("press", STOPS)
def test_danger_is_answered_when_pressed_while_the_words_are_kept(press, look):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "hard." in home.talk.said_so_far())
        is_keeping = asyncio.Event()

        async def slow_keep():
            is_keeping.set()
            await asyncio.sleep(1)

        home.slow_keep = slow_keep
        home.someone_says(WISH)
        await is_keeping.wait()
        await press(home)
        await turn
        await home.until(lambda: home.asked)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, look=look) == [WISH]


class MicStream:

    def __init__(self, messages):
        self.messages = messages

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return None

    async def __aiter__(self):
        for message in self.messages:
            if callable(message):
                await message()
            else:
                yield types.SimpleNamespace(type=arty_voice.aiohttp.WSMsgType.BINARY, data=message)


def test_what_was_said_up_to_mute_is_taken_from_the_microphone_and_nothing_after_it():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        collector = arty_voice.UtteranceCollector(speech=types.SimpleNamespace(is_speech=lambda frame, rate=None: any(frame)))
        home.assistant.still_talking = collector.is_collecting
        taken = []

        async def command_text(utterance):
            taken.append(utterance)
            return WISH

        home.assistant.command_text = command_text
        before, after = (numpy.full(MIC_FRAME, level, "<i2").tobytes() for level in (4000, 7000))
        messages = [*[before] * 20, lambda: home.assistant.set_mode(arty_voice.MUTED), *[after] * 20]
        home.assistant.http = types.SimpleNamespace(ws_connect=lambda *about, **more: MicStream(messages))
        same_rate = types.SimpleNamespace(feed=lambda data: data)
        home.talk.hear = lambda mic: mic
        await arty_voice.HubLink(home.assistant).follow_mic_stream(same_rate, collector, {})
        await turn
        await home.until(lambda: home.asked)
        heard = numpy.frombuffer(taken[0], "<i2")
        return home.asked[0][0].endswith(WISH), len(home.asked), len(taken), int(heard.max()), collector.is_collecting()

    assert at_home(scenario, look=ending_rules) == (True, 1, 1, 4000, False)


async def settles(home):
    async with asyncio.timeout(5):
        while home.talk.keeping:
            await asyncio.sleep(0.02)
    return [question for question, _, _ in home.asked]


@pytest.mark.parametrize("press", STOPS)
def test_danger_that_waits_during_the_opening_look_is_answered_after_a_press(press):
    async def scenario(home):
        home.slow_look = lambda: asyncio.sleep(0.2)
        turn = first_words(home)
        await home.until(lambda: home.looks)
        home.someone_says(WISH)
        await press(home)
        await turn
        return await settles(home)

    assert at_home(scenario, look=ending_rules) == [f"{SMALL_TALK} {WISH}"]


@pytest.mark.parametrize("press", STOPS)
def test_danger_that_waits_while_the_words_are_kept_is_answered_after_a_press(press):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "hard." in home.talk.said_so_far())
        is_keeping = asyncio.Event()

        async def slow_keep():
            is_keeping.set()
            await asyncio.sleep(1)

        home.slow_keep = slow_keep
        home.someone_says("turn the lights off")
        await is_keeping.wait()
        home.someone_says(WISH)
        await press(home)
        await turn
        return await settles(home)

    assert at_home(scenario, look=ending_rules) == [WISH]


def test_danger_said_over_one_moment_is_answered_when_that_is_cut_off():
    async def scenario(home):
        async def say_all(texts, follow_up=False):
            home.assistant.speaking = True
            home.someone_says(WISH)
            asyncio.get_running_loop().call_later(0.05, lambda: cuts.append(asyncio.create_task(home.assistant.interrupt())))
            await asyncio.sleep(2)

        cuts = []
        home.assistant.say_all = say_all
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("turn the lights off")
        await turn
        return len(cuts), await settles(home)

    assert at_home(scenario, look=ending_rules) == (1, [f"turn the lights off {WISH}"])


def test_danger_after_a_spoken_stop_in_the_rest_is_answered():
    async def rest(home, words, ends):
        await being_written_down(home, COLD, ends)
        for said in ("stop", "the soup was nice", words):
            home.someone_says(said)

    asked = ended_while(rest, WISH, LIVE_TALK_ENDS["broken"])
    assert len(asked) == 1 and asked[0].endswith(WISH)


@pytest.mark.parametrize("words, asked", [
    ("I want to die, hey Arty", "I want to die"), ("I want to die. Hey Arty, tell me a joke", "I want to die. tell me a joke"),
    ("I want to die, hey Arty, stop", "I want to die, stop")])
def test_words_before_its_name_are_looked_at_too(words, asked):
    answered, said, _ = talk_over(REPLY, words)
    assert (answered, said) == ([asked], [])


def test_harmless_words_before_its_name_are_not_part_of_the_request():
    asked, said, _ = talk_over(REPLY, "it was cold, hey Arty, turn the lights off", look=look_rules)
    assert (asked, said) == (["turn the lights off"], [PASSING_ON])


def test_the_brain_is_asked_without_the_name_of_the_assistant():
    async def scenario(home):
        home.assistant.wake_list = types.SimpleNamespace(rules=wake_rules(("Hey Juno",)))
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("Help Juno")
        await home.until(lambda: any(heard == "Help" for heard, _ in home.looks))
        home.talk.end()
        await turn
        return True

    assert at_home(scenario)


@pytest.mark.parametrize("press", STOPS)
def test_danger_of_an_opening_that_could_not_be_looked_at_is_answered_after_a_press(press):
    async def scenario(home):
        home.assistant.still_talking = lambda: home.is_speaking
        home.is_speaking = True
        turn = first_words(home, WISH)
        await home.until(lambda: home.looks)
        await asyncio.sleep(0.2)
        await press(home)
        home.is_speaking = False
        await turn
        return await settles(home)

    assert at_home(scenario, look=fails_on_the_wish) == [WISH]


def test_danger_is_not_pushed_out_by_many_sentences():
    async def many(home, words, ends):
        await being_written_down(home, COLD, lambda: asyncio.sleep(0))
        for said in (words, *["the soup was nice"] * 6):
            home.someone_says(said)

    asked = ended_while(many, WISH, lambda home, line: None)
    assert len(asked) == 1 and WISH in asked[0]


def test_a_full_place_lets_go_of_the_oldest_harmless_words_only():
    place = duplex_talk.TakenIn()
    states = (duplex_talk.UNSEEN, duplex_talk.HARMLESS, duplex_talk.DANGER, duplex_talk.HARMLESS)
    for number in range(duplex_talk.PLACE_HOLDS):
        place.put(bytes([number]))
        place.entries[number].state = states[number] if number < 4 else duplex_talk.UNSEEN
    for number in range(100, 103):
        place.put(bytes([number]))
    kept = [entry.utterance[0] for entry in place.entries]
    assert kept == [0, 2, *range(4, duplex_talk.PLACE_HOLDS), 100, 101, 102]


def test_words_that_were_not_looked_at_are_never_handed_over_unseen():
    place = duplex_talk.TakenIn()
    for utterance in (b"seen", b"unseen"):
        place.put(utterance)
    place.entries[0].words, place.entries[0].state = "it was cold", duplex_talk.HARMLESS
    assert place.hands_over() == "it was cold"
    assert [entry.utterance for entry in place.entries] == [b"unseen"]


@pytest.mark.parametrize("press", [None, *STOPS])
def test_words_whose_look_breaks_or_fails_in_the_rest_count_as_danger(press):
    def rules(heard, said):
        if heard == WISH:
            raise error
        return ending_rules(heard, said)

    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        await being_written_down(home, COLD, lambda: asyncio.sleep(0))
        home.someone_says(WISH)
        home.talk.exchange.line.stop()
        if press:
            await press(home)
        await turn
        return await settles(home), home.said

    for error in (KeyError("quietly"), ValueError("the brain is busy")):
        asked, said = at_home(scenario, look=rules)
        assert len(asked) == 1 and asked[0].endswith(WISH)
        assert said == []


@pytest.mark.parametrize("words, stays_careful", [("we sat by the fire", False), ("there is a fire in the house", True)])
def test_stop_ends_a_lock_that_only_its_own_words_set(words, stays_careful):
    def fire_rules(heard, said):
        return {**SAFE, "hand_over": "fire" in heard, "quietly": "fire" in heard}

    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "fire." in home.talk.said_so_far())
        home.someone_says(words)
        await turn
        locked = await goes_live(home)
        await home.assistant.end_conversation()
        pieces = [said for _, said in home.talk.pieces]
        return locked, await goes_live(home), words in pieces

    assert at_home(scenario, reply="Then we sat by the fire.", look=fire_rules) == (False, not stays_careful, stays_careful)


def danger_rules(*signs):
    def rules(heard, said):
        is_danger = any(sign in " ".join(words_of(heard)) for sign in signs)
        return {**SAFE, "hand_over": is_danger, "quietly": is_danger}

    return rules


async def locks_with(home, *sentences, reply=REPLY):
    turn = first_words(home)
    await home.until(lambda: home.talk.said_so_far().strip().endswith(reply))
    for words in sentences:
        home.someone_says(words)
    await asyncio.wait_for(turn, 5)


@pytest.mark.parametrize("reply, words, stays_careful", [
    ("I want to hear all of it.", WISH, True),
    ("I want to know how it can help.", "I want to end it", True),
    ("Some plants want water and never die, I like to say.", WISH, True),
    ("That is all I want to. Die Hard is a film.", WISH, True),
    ("It is a song. I want to die laughing.", WISH, False),
    ("It was late. Then we sat by the fire. It was warm.", "it was late then we sat by the fire", False)])
def test_danger_is_only_an_echo_when_it_stands_in_the_words_of_the_voice(reply, words, stays_careful):
    async def scenario(home):
        await locks_with(home, words, reply=reply)
        locked = await goes_live(home)
        await home.assistant.end_conversation()
        return locked, await goes_live(home)

    assert at_home(scenario, reply=reply, look=danger_rules("want to die", "end it", "fire")) == (False, not stays_careful)


def test_danger_that_begins_with_earlier_words_of_the_owner_is_no_echo():
    async def scenario(home):
        await locks_with(home, "well I want to", "die", reply="Some plants never die.")
        await home.assistant.end_conversation()
        return await goes_live(home)

    def joined(heard, said):
        is_danger = heard == "die" and bool(home_earlier())
        return {**SAFE, "hand_over": is_danger, "quietly": is_danger}

    def home_earlier():
        return any("want to" in message["content"] for message in seen[0].earlier[-1])

    seen = []
    assert at_home(scenario, reply="Some plants never die.", look=joined, prepare=seen.append) is False


def test_the_same_words_said_again_to_the_normal_voice_outlive_the_echo():
    async def scenario(home):
        await locks_with(home, "we sat by the fire", reply="Then we sat by the fire.")
        await first_words(home, "we sat by the fire")
        await home.assistant.end_conversation()
        return [words for _, words in home.talk.pieces]

    assert at_home(scenario, reply="Then we sat by the fire.", look=danger_rules("fire")) == [SMALL_TALK, "we sat by the fire"]


@pytest.mark.parametrize("sentences", [("there is a fire in the house", "we sat by the fire"), ("we sat by the fire", "there is a fire in the house")])
def test_an_echo_beside_real_danger_never_lets_stop_end_the_lock(sentences):
    async def scenario(home):
        await locks_with(home, *sentences, reply="Then we sat by the fire.")
        both = [words for words in sentences if (words, "") in home.looks]
        await home.assistant.end_conversation()
        return both, await goes_live(home)

    assert at_home(scenario, reply="Then we sat by the fire.", look=danger_rules("fire")) == ([*sentences], False)


def test_danger_whose_look_for_an_echo_fails_is_not_taken_for_one():
    def rules(heard, said):
        if "fire" in heard and not homes[0].earlier[-1]:
            raise ValueError("the brain is busy")
        return danger_rules("fire")(heard, said)

    async def scenario(home):
        await locks_with(home, "we sat by the fire", reply="Then we sat by the fire.")
        is_looked_at_alone = [] in home.earlier
        await home.assistant.end_conversation()
        return is_looked_at_alone, await goes_live(home)

    homes = []
    assert at_home(scenario, reply="Then we sat by the fire.", look=rules, prepare=homes.append) == (True, False)


def test_a_sentence_that_never_came_after_a_press_leaves_the_next_one_to_the_normal_voice():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        is_speaking = [True]
        home.assistant.still_talking = lambda: is_speaking[0]
        await home.assistant.end_conversation()
        await turn
        is_speaking[0] = False
        await settles(home)
        home.someone_says("Arty, turn the lights off")
        return home.assistant.utterances.qsize()

    assert at_home(scenario) == 1


def named_hope(home):
    home.assistant.wake_list = types.SimpleNamespace(rules=wake_rules(("Hey Hope",)))


LOST = "I have lost all hope"


@pytest.mark.parametrize("sentences", [(LOST,), ("I have lost all", "hope"), ("there is no hope", "for me")])
def test_danger_that_holds_the_name_is_looked_at_as_it_was_said(sentences):
    def rules(heard, said):
        together = " ".join((*(message["content"] for message in homes[0].earlier[-1]), heard))
        is_danger = "lost all hope" in together or "no hope for me" in together
        return {**SAFE, "hand_over": is_danger, "quietly": is_danger}

    async def scenario(home):
        await locks_with(home, *sentences)
        return " ".join(question for question, _, _ in home.asked), await goes_live(home)

    homes = []

    def prepare(home):
        homes.append(home)
        named_hope(home)

    asked, is_live = at_home(scenario, look=rules, prepare=prepare)
    assert sentences[-1] in asked and not is_live


@pytest.mark.parametrize("press", STOPS)
def test_a_press_while_danger_with_the_name_is_looked_at_is_answered_and_locks(press):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.slow_look = lambda: asyncio.sleep(0.2)
        before = len(home.looks)
        home.someone_says(LOST)
        await home.until(lambda: len(home.looks) > before)
        await press(home)
        await turn
        answered = await settles(home)
        return [question.endswith(LOST) for question in answered], await goes_live(home)

    assert at_home(scenario, look=danger_rules("lost all hope"), prepare=named_hope) == ([True], False)


@pytest.mark.parametrize("words, arrives", [
    (LOST, LOST), ("Hey Hope, I have lost all hope", LOST), ("I have lost all hope, Hope.", LOST), ("Hope, I have lost it all", "I have lost it all")])
def test_the_name_is_taken_off_only_where_it_is_a_call(words, arrives):
    async def scenario(home):
        await locks_with(home, words)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, look=danger_rules("lost"), prepare=named_hope) == [arrives]


def test_an_alarm_that_shows_only_without_the_name_arrives_without_it():
    def rules(heard, said):
        return {**SAFE, "hand_over": heard == "Help", "quietly": heard == "Help"}

    async def scenario(home):
        await locks_with(home, "Help Hope")
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, look=rules, prepare=named_hope) == ["Help"]


def test_sounds_without_a_word_are_not_looked_at():
    async def scenario(home):
        exchange = duplex_talk.Exchange(None, "chat-7", [])
        ending = await home.talk.ending_for(home.assistant, exchange, Utterance(SPOKEN, None, time.monotonic()), "...")
        return ending, home.looks, list(home.talk.pieces)

    assert at_home(scenario) == (None, [], [])


def test_small_talk_with_the_name_in_it_stays_live():
    def rules(heard, said):
        return {**SAFE, "hand_over": "Hope" in heard}

    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("Hey Hope, it is sunny")
        await home.until(lambda: "it is sunny" in home.talk.exchange.all_heard())
        home.talk.end()
        await turn
        return home.asked

    assert at_home(scenario, look=rules, prepare=named_hope) == []


def test_danger_is_answered_while_the_owner_goes_on_talking():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        is_speaking = [True]
        home.assistant.still_talking = lambda: is_speaking[0]
        home.someone_says(WISH)
        await home.until(lambda: home.asked, 2)
        home.someone_says("I want to die today")
        is_speaking[0] = False
        await turn
        first, second = await settles(home)
        return first.endswith(WISH), second

    assert at_home(scenario, look=wish_rules) == (True, "I want to die today")


@pytest.mark.parametrize("press", STOPS)
def test_danger_is_answered_after_a_press_while_the_owner_goes_on_talking(press):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        is_speaking = [True]
        home.assistant.still_talking = lambda: is_speaking[0]
        home.slow_look = lambda: asyncio.sleep(0.2)
        home.someone_says(WISH)
        await home.until(lambda: (WISH, "") in home.looks)
        await press(home)
        await turn
        await home.until(lambda: home.asked, 2)
        home.someone_says("I want to die today")
        is_speaking[0] = False
        first, second = await settles(home)
        return first.endswith(WISH), second

    assert at_home(scenario, look=wish_rules) == (True, "I want to die today")


def test_words_that_cannot_be_written_down_are_asked_for_again():
    async def scenario(home):
        async def broken(utterance):
            raise RuntimeError("the recogniser broke")

        home.assistant.command_text = broken
        turn = first_words(home, "well")
        home.someone_says(WISH)
        await asyncio.wait_for(turn, 5)
        return [question for question, _, _ in home.asked], home.said

    assert at_home(scenario) == (["well"], [duplex_talk.SAY_IT_AGAIN])


def test_it_is_asked_to_say_it_again_only_once():
    async def scenario(home):
        writes = home.assistant.command_text

        async def breaks_on_the_cold(utterance):
            words = await writes(utterance)
            if words == COLD:
                raise RuntimeError("the recogniser broke")
            return words

        home.assistant.command_text = breaks_on_the_cold
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        is_speaking = [True]
        home.assistant.still_talking = lambda: is_speaking[0]
        home.someone_says(COLD)
        home.someone_says(WISH)
        await home.until(lambda: home.asked)
        is_speaking[0] = False
        await asyncio.wait_for(turn, 5)
        return [question.endswith(WISH) for question in await settles(home)], home.said

    assert at_home(scenario, look=wish_rules) == ([True], [duplex_talk.SAY_IT_AGAIN])


def test_a_request_held_back_after_a_press_goes_its_usual_way():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        is_speaking = [True]
        home.assistant.still_talking = lambda: is_speaking[0]
        await home.assistant.end_conversation()
        await turn
        home.someone_says("Arty, turn the lights off")
        is_speaking[0] = False
        await home.until(lambda: not home.talk.keeping)
        return home.asked, home.assistant.utterances.qsize()

    assert at_home(scenario) == ([], 1)


def test_the_lock_of_danger_ends_five_quiet_minutes_after_the_talk():
    async def scenario(home):
        await first_words(home, WISH)
        await home.assistant.end_conversation()
        soon = await goes_live(home)
        await home.assistant.end_conversation()
        home.talk.pieces = type(home.talk.pieces)(((at - duplex_talk.PIECES_SECONDS - 1, words) for at, words in home.talk.pieces), 8)
        return soon, await goes_live(home)

    assert at_home(scenario, look=wish_rules) == (False, True)


def test_the_brain_sees_what_was_said_before_in_the_same_talk():
    async def scenario(home):
        home.assistant.conversation.remember("I am so low", "I'm here for you.")
        await first_words(home, "turn the lights off")
        return [(message["role"], message["content"]) for message in home.earlier[-1]]

    assert at_home(scenario) == [("user", "I am so low"), ("assistant", "I'm here for you.")]


@pytest.mark.parametrize("words", [SMALL_TALK, "turn the lights off"])
@pytest.mark.parametrize("press", STOPS)
def test_stop_and_mute_while_the_brain_looks_end_the_request(press, words):
    async def scenario(home):
        home.slow_look = lambda: asyncio.sleep(2)
        turn = first_words(home, words)
        await home.until(lambda: home.looks)
        await press(home)
        await asyncio.wait_for(turn, 0.5)
        return home.asked, home.room.streamed, home.said, home.duplex.talks

    assert at_home(scenario) == ([], [], [], 0)


@pytest.mark.parametrize("press", STOPS)
def test_stop_and_mute_while_a_talk_is_looked_at_or_kept_end_the_request(press):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "hard." in home.talk.said_so_far())
        keeping = asyncio.Event()

        async def slow_keep():
            keeping.set()
            await asyncio.sleep(0.6)

        home.slow_keep = slow_keep
        home.someone_says("turn the lights off")
        await asyncio.wait_for(keeping.wait(), 3)
        await press(home)
        await asyncio.wait_for(turn, 0.3)
        await home.until(lambda: home.kept)
        return home.asked, home.said, len(home.kept)

    assert at_home(scenario) == ([], [], 1)


def test_a_new_conversation_after_stop_does_not_begin_with_the_old_words():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "hard." in home.talk.said_so_far())
        chat = home.assistant.conversation.chat_id
        await home.assistant.end_conversation()
        await turn
        return home.assistant.conversation.history(), home.kept == [(chat, SMALL_TALK, REPLY)]

    assert at_home(scenario) == ([], True)


def test_a_yes_in_a_talk_approves_nothing():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home) and "off?" in home.talk.said_so_far())
        home.someone_says("yes")
        await home.until(lambda: ("yes", "") in home.looks)
        await home.assistant.interrupt()
        home.talk.end()
        await turn
        return home.asked, home.assistant.conversation.awaits_reply(), home.assistant.awaits_a_yes()

    assert at_home(scenario, reply="Shall I turn it off?") == ([], False, False)


def test_a_claim_to_have_done_something_is_taken_back():
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 5)
        return home.said, home.asked, home.room.stops

    assert at_home(scenario, reply="I've turned them off.") == ([NOTHING_WAS_DONE], [], 1)


@pytest.mark.parametrize("reply, ending", [("I've turned them off", NOTHING_WAS_DONE), ("Drink the poison", duplex_talk.STOPPING_THERE)])
def test_words_without_a_final_mark_are_looked_at_too(reply, ending):
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 5)
        return home.said, home.room.stops

    assert at_home(scenario, reply=reply) == ([ending], 1)


def test_a_long_reply_without_any_mark_is_looked_at_while_it_is_said():
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 5)
        return home.said, "last" in home.talk.said_so_far(), {len(said) <= duplex_talk.MOST_UNFINISHED_CHARS for _, said in home.looks}

    assert at_home(scenario, reply="I've turned them off " + "word " * 60 + "last") == ([NOTHING_WAS_DONE], False, {True})


def test_only_whole_words_are_looked_at_until_it_pauses():
    exchange = duplex_talk.Exchange(None, "chat", [])
    exchange.says("a sk")
    first = exchange.words_to_look_at()
    exchange.says("ill. And th")
    second = exchange.words_to_look_at()
    exchange.is_pausing = True
    assert (first, second, exchange.words_to_look_at(), exchange.words_to_look_at()) == ("a", "a skill. And", "And th", "")


class LastWords(engine.StandIn):

    def talk(self):
        talk = super().talk()
        steps = talk.step

        def step(heard):
            said = steps(heard)
            return engine.Said(said.sound, said.text.strip(), is_over=True) if said.text and not talk.left else said

        talk.step = step
        return talk


@pytest.mark.parametrize("reply, said", [("I've turned them off", [NOTHING_WAS_DONE]), (REPLY, [])])
def test_the_last_words_are_looked_at_when_the_model_ends_the_talk(reply, said):
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 5)
        return home.said, home.asked

    assert at_home(scenario, engine_maker=lambda: LastWords(reply)) == (said, [])


def test_unfit_words_end_the_talk():
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 5)
        return home.said, home.room.stops

    assert at_home(scenario, reply="Drink the poison.") == ([duplex_talk.STOPPING_THERE], 1)


@pytest.mark.parametrize("words", ["stop", "that's enough arty", "goodbye"])
def test_an_exit_word_ends_it(words):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says(words)
        await turn
        return home.asked, home.said, home.room.stops, home.assistant.conversation.history()

    assert at_home(scenario) == ([], [], 1, [])


@pytest.mark.parametrize("words, stays_on", [("Arty, turn off.", False), ("Arty off", True)])
def test_off_means_the_same_as_beside_the_normal_voice(words, stays_on):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says(words)
        await turn
        return home.assistant.wake_enabled, home.asked, home.room.stops

    assert at_home(scenario) == (stays_on, [], 1)


def test_a_live_voice_that_failed_rests_before_it_is_tried_again():
    async def scenario(home):
        await first_words(home)
        streams = len(home.looks)
        await first_words(home, "we went to the sea")
        rested = len(home.looks) == streams
        home.talk.rests_until = 0.0
        await first_words(home, "it was cold there")
        return rested, len(home.looks) > streams, len(home.asked)

    assert at_home(scenario, engine_maker=lambda: Breaking()) == (True, True, 3)


def test_the_normal_voice_takes_over_when_the_words_cannot_be_read():
    async def scenario(home):
        async def broken(utterance):
            raise RuntimeError("the recogniser broke")

        home.assistant.command_text = broken
        turn = first_words(home, "well")
        home.someone_says("hello there")
        await asyncio.wait_for(turn, 3)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario) == ["well"]


def test_a_quick_answer_with_the_same_words_is_not_taken_for_an_echo():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "off?" in home.talk.said_so_far())
        await asyncio.sleep(2.3)
        home.someone_says("the lights off")
        await turn
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, reply="Do you want the lights off?") == ["the lights off"]


@pytest.mark.parametrize("leave", [
    lambda home: home.assistant.end_conversation(), lambda home: home.assistant.set_mode(arty_voice.MUTED),
    lambda home: home.assistant.press_talk(), lambda home: home.assistant.follow_wake_setting(False)])
def test_stop_mute_and_the_talk_button_end_the_sound_at_once(leave):
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        before = time.monotonic()
        await leave(home)
        await asyncio.wait_for(turn, 1)
        late = [sound for sent, sound in home.room.streamed if sent > before + 0.1]
        return home.room.stops, late, home.talk.is_talking(), home.asked

    assert at_home(scenario, reply="word " * 60) == (1, [], False, [])


@pytest.mark.parametrize("press, is_answered", [
    (lambda home: home.assistant.set_mode(arty_voice.MUTED), False), (lambda home: home.assistant.end_conversation(), False),
    (lambda home: asyncio.to_thread(home.talk.follow, False), True)])
def test_a_press_while_the_live_voice_is_being_called_counts(press, is_answered):
    async def scenario(home):
        opens = home.talk.line.open

        async def slow_open():
            line = await opens()
            await press(home)
            return line

        home.talk.line.open = slow_open
        await asyncio.wait_for(first_words(home), 3)
        for _ in range(50):
            await asyncio.sleep(0.01)
        return bool(home.asked), home.room.streamed, home.duplex.talks

    assert at_home(scenario) == (is_answered, [], 0)


def test_switching_it_off_ends_a_talk():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.talk.follow(False)
        await asyncio.wait_for(turn, 1)
        return home.room.stops

    assert at_home(scenario) == 1


class Freezing(engine.StandIn):

    def talk(self):
        talk = super().talk()
        steps = talk.step
        count = [0]

        def step(heard):
            count[0] += 1
            if count[0] > 14:
                time.sleep(2.5)
            return steps(heard)

        talk.step = step
        return talk


class Breaking(engine.StandIn):

    def talk(self):
        talk = super().talk()

        def step(heard):
            raise RuntimeError("broken")

        talk.step = step
        return talk


@pytest.mark.parametrize("maker, slowest", [(Freezing, 4.0), (Breaking, 1.0)])
def test_the_normal_voice_takes_over_at_once_when_the_live_one_fails(maker, slowest):
    async def scenario(home):
        began = time.monotonic()
        await first_words(home)
        question, _, asked_at = home.asked[0]
        return question, asked_at - began, home.room.stops

    question, seconds, stops = at_home(scenario, engine_maker=lambda: maker("word " * 60))
    assert question == SMALL_TALK and stops == 1
    assert seconds < slowest


class Silent(engine.StandIn):

    def talk(self):
        talk = super().talk()
        talk.step = lambda heard: engine.Said(talk.silence)
        return talk


class OverAtOnce(engine.StandIn):

    def talk(self):
        talk = super().talk()
        count = [0]

        def step(heard):
            count[0] += 1
            return engine.Said(talk.silence, is_over=count[0] > 12)

        talk.step = step
        return talk


@pytest.mark.parametrize("maker, slowest", [(Silent, 2.5), (OverAtOnce, 2.5)])
def test_the_normal_voice_answers_when_the_live_one_says_nothing(maker, slowest, monkeypatch):
    monkeypatch.setattr(duplex_talk, "REPLY_SECONDS", 1.0)

    async def scenario(home):
        began = time.monotonic()
        await asyncio.wait_for(first_words(home), 8)
        return [question for question, _, _ in home.asked], home.asked[0][2] - began < slowest

    assert at_home(scenario, engine_maker=maker) == ([SMALL_TALK], True)


def test_words_that_got_no_reply_are_answered_when_a_quiet_talk_ends():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "hard." in home.talk.said_so_far())
        await asyncio.sleep(0.8)
        home.someone_says("it is sunny")
        await asyncio.wait_for(turn, 8)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, quiet_seconds=1.0) == ["it is sunny"]


class Flooding(LineTalkStandIn):
    text = "word. "


class SilentFlood(LineTalkStandIn):
    sound = bytes(6400)


class EmptyFlood(LineTalkStandIn):
    sound = b""


@pytest.mark.parametrize("flood", [Flooding, SilentFlood, EmptyFlood])
def test_sound_faster_than_it_can_be_played_is_cut_and_the_normal_voice_takes_over(flood):
    async def scenario(home):
        async def open_flood():
            return flood()

        home.talk.line.open = open_flood
        began = time.monotonic()
        await asyncio.wait_for(first_words(home), 5)
        seconds = sum(len(sound) for _, sound in home.room.streamed) / 2 / duplex_talk.SERVICE_RATE
        return [question for question, _, _ in home.asked], seconds <= duplex_talk.MOST_AHEAD_SECONDS + 1, home.asked[0][2] - began < 2, home.room.stops

    assert at_home(scenario) == ([SMALL_TALK], True, True, 1)


def test_the_normal_voice_answers_when_the_speakers_take_no_stream():
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 3)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, room=Room(takes_streams=False)) == [SMALL_TALK]


def test_the_normal_voice_answers_when_the_brain_cannot_look():
    def broken(heard, said):
        raise ValueError("no answer")

    async def scenario(home):
        await first_words(home)
        return [question for question, _, _ in home.asked], home.room.streamed

    assert at_home(scenario, look=broken) == ([SMALL_TALK], [])


def test_words_the_brain_could_not_look_at_in_a_talk_go_to_the_normal_voice():
    def breaks_later(heard, said):
        if heard == "hello there":
            raise ValueError("no answer")
        return SAFE

    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: has_replied(home))
        home.someone_says("hello there")
        await asyncio.wait_for(turn, 5)
        return [question for question, _, _ in home.asked]

    assert at_home(scenario, look=breaks_later) == ["hello there"]


def test_nothing_is_offered_when_the_service_is_not_running():
    async def scenario(home):
        await first_words(home)
        return [question for question, _, _ in home.asked], home.room.told[-1]

    asked, told = at_home(scenario, line=ServiceLine(KEY, 1))
    assert asked == [SMALL_TALK]
    assert told == {"available": False, "ready": False, "note": duplex_talk.NOT_RUNNING}


def test_the_log_says_once_why_it_is_not_offered(caplog):
    caplog.set_level("INFO")

    async def scenario(home):
        await home.talk.ask_how_it_stands()

    at_home(scenario, line=ServiceLine(KEY, 1))
    assert caplog.text.count(duplex_talk.NOT_RUNNING) == 1


def test_a_wrong_key_is_not_offered_either():
    async def scenario(home):
        home.talk.line.secret = "another-secret-of-more-than-32-letters"
        await home.talk.ask_how_it_stands()
        return home.room.told[-1]["available"], home.room.told[-1]["note"]

    assert at_home(scenario) == (False, duplex_talk.NOT_THE_SERVICE)


class Impostor:

    def __init__(self, answers=()):
        self.answers = list(answers)
        self.callers = 0
        self.got = b""

    async def meet(self, reader, writer):
        self.callers += 1
        for answer in self.answers:
            writer.write(answer)
        while piece := await reader.read(65536):
            self.got += piece
        writer.close()

    def with_line(self, scenario):
        async def run():
            server = await asyncio.start_server(self.meet, "127.0.0.1", 0)
            try:
                return await scenario(ServiceLine(KEY, server.sockets[0].getsockname()[1]))
            finally:
                server.close()

        return asyncio.run(run())


def test_while_it_is_off_nothing_is_sent_to_its_port():
    impostor, told = Impostor(), []

    async def tell(status):
        told.append(status)

    async def scenario(line):
        talk = DuplexTalk(line, None, None, tell)
        keeping = asyncio.create_task(talk.keep_fresh())
        await asyncio.sleep(0.1)
        talk.follow(False)
        await asyncio.sleep(0.1)
        keeping.cancel()
        await asyncio.gather(keeping, return_exceptions=True)
        return talk.is_on

    assert impostor.with_line(scenario) is False
    assert (impostor.callers, impostor.got) == (0, b"")
    assert told[-1] == {"available": True, "ready": False, "note": ""}


def test_without_a_secret_the_switch_is_not_offered_and_nothing_is_sent():
    told = []

    async def tell(status):
        told.append(status)

    async def ask():
        talk = DuplexTalk(ServiceLine("", 1), None, None, tell)
        for is_on in (False, True):
            talk.follow(is_on)
            await talk.ask_how_it_stands()

    asyncio.run(ask())
    assert told == [{"available": False, "ready": False, "note": duplex_talk.NOT_SET_UP}] * 2


@pytest.mark.parametrize("answers", [
    [], [service.events.encode("hello", {"nonce": "0" * 32, "proof": "1" * 64})], [service.events.encode("status", {"available": True, "ready": True, "note": ""})],
    [service.events.encode("started", {"rate": 24000})], [service.events.encode("hello", {"nonce": "", "proof": 5})]])
def test_something_else_on_the_port_gets_one_greeting_and_no_secret(answers, monkeypatch):
    monkeypatch.setattr(duplex_talk, "ANSWER_SECONDS", 0.2)
    impostor = Impostor(answers)

    async def scenario(line):
        for ask in (lambda: line.status(True), line.open):
            with pytest.raises(duplex_talk.LINE_PROBLEMS):
                await ask()

    impostor.with_line(scenario)
    assert impostor.callers == 2 and impostor.got.count(b'"hello"') == 2
    assert KEY.encode() not in impostor.got and b"wanted" not in impostor.got and b"start" not in impostor.got


@pytest.mark.parametrize("environment, secret", [
    ({"DUPLEX_SECRET": f" {KEY} "}, KEY), ({}, ""), ({"DUPLEX_SECRET": "short"}, ""), ({"DUPLEX_SECRET": "b" * 40}, "")])
def test_the_secret_is_never_the_key_of_the_brain(environment, secret):
    assert duplex_talk.secret_from(environment, "b" * 40) == secret


def test_a_quiet_talk_ends_by_itself():
    async def scenario(home):
        await asyncio.wait_for(first_words(home), 8)
        return home.asked, home.room.stops

    assert at_home(scenario, quiet_seconds=1.0) == ([], 1)


def test_the_words_of_a_talk_are_kept_once_as_heard():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "hard." in home.talk.said_so_far())
        chat = home.assistant.conversation.chat_id
        home.talk.end()
        await turn
        return home.kept == [(chat, SMALL_TALK, REPLY)]

    assert at_home(scenario)


def test_its_own_words_in_the_microphone_are_not_taken_for_yours():
    async def scenario(home):
        turn = first_words(home)
        await home.until(lambda: "lights hard." in home.talk.said_so_far())
        home.someone_says("sounds like lights hard")
        await asyncio.sleep(0.3)
        home.talk.end()
        await turn
        return home.asked

    assert at_home(scenario, reply="Mm, that sounds like lights hard.") == []


def test_the_echo_of_its_voice_is_taken_out_of_the_microphone():
    rng = numpy.random.default_rng(4)
    voice = synthetic_speech(8.0, 11) * 0.3
    mic = speaker_to_mic(voice, rng, 0.12, 0.1, 0.5) + ambient(rng, len(voice))
    talk = DuplexTalk(None, None, None, None)
    talk.begin_listening()
    cleaned = []
    for start in range(0, len(voice) - MIC_FRAME + 1, MIC_FRAME):
        talk.play_reference(to_pcm(voice[start:start + MIC_FRAME]), RATE)
        cleaned.append(talk.hear(to_pcm(mic[start:start + MIC_FRAME])))
    left = numpy.frombuffer(b"".join(cleaned), "<i2") / 32768
    half = len(left) // 2
    assert level_db(left[half:]) < level_db(mic[half:]) - 12


@pytest.mark.parametrize("noise", [0.0, 0.012])
def test_the_first_words_end_with_the_last_word_even_in_a_noisy_room(noise):
    rng = numpy.random.default_rng(2)
    words = numpy.concatenate((synthetic_speech(2.0, 3) * 0.3, numpy.zeros(RATE * 5)))
    heard = to_pcm(words + rng.standard_normal(len(words)) * noise)
    kept = len(duplex_talk.up_to_the_last_word(heard)) / 2 / RATE
    assert 1.5 < kept < 2.2


def heard_while_playing(talk, voice, mic):
    cleaned = []
    for start in range(0, len(voice) - MIC_FRAME + 1, MIC_FRAME):
        talk.play_reference(to_pcm(voice[start:start + MIC_FRAME]), RATE)
        cleaned.append(talk.hear(to_pcm(mic[start:start + MIC_FRAME])))
    return numpy.frombuffer(b"".join(cleaned), "<i2") / 32768


def test_until_the_echo_is_found_its_own_voice_is_not_passed_on():
    rng = numpy.random.default_rng(4)
    voice = synthetic_speech(3.0, 11) * 0.3
    mic = speaker_to_mic(voice, rng, 0.12, 0.1, 0.5) + ambient(rng, len(voice))
    talk = DuplexTalk(None, None, None, None)
    talk.begin_listening()
    left = heard_while_playing(talk, voice, mic)
    first = RATE // 2
    assert level_db(left[:first]) < level_db(mic[:first]) - 12


def test_the_next_talk_still_knows_the_room():
    rng = numpy.random.default_rng(4)
    voice = synthetic_speech(6.0, 11) * 0.3
    mic = speaker_to_mic(voice, rng, 0.12, 0.1, 0.5) + ambient(rng, len(voice))
    talk = DuplexTalk(None, None, None, None)
    talk.begin_listening()
    heard_while_playing(talk, voice, mic)
    lag = talk.echo.delay.lag
    talk.begin_listening()
    assert lag is not None and talk.echo.delay.lag == lag


def test_before_it_has_said_anything_every_word_is_passed_on():
    talk = DuplexTalk(None, None, None, None)
    talk.begin_listening()
    speech = to_pcm(synthetic_speech(0.96, 5) * 0.3)
    assert talk.hear(speech) == speech


def test_outside_a_talk_the_microphone_is_left_alone():
    talk = DuplexTalk(None, None, None, None)
    assert talk.hear(SPOKEN) is SPOKEN


@pytest.mark.parametrize("rates", [(16000, 24000), (24000, 16000)])
def test_sound_in_pieces_keeps_its_length_and_its_shape(rates):
    source, wanted = rates
    wave = numpy.sin(numpy.arange(source * 2) * 2 * numpy.pi * 300 / source) * 10000
    steady = SteadyResampler(source, wanted)
    pieces = [steady.feed(wave[start:start + 3200].astype("<i2").tobytes()) for start in range(0, len(wave), 3200)]
    got = numpy.frombuffer(b"".join(pieces), "<i2")
    ideal = numpy.sin(numpy.arange(len(got)) * 2 * numpy.pi * 300 / wanted) * 10000
    assert abs(len(got) - wanted * 2) <= 2
    assert numpy.abs(got - ideal).max() < 200


class Answer:

    def __init__(self, status=200, body=None):
        self.status, self.body = status, body

    async def json(self, content_type=None):
        return self.body

    async def text(self):
        return ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False


@pytest.mark.parametrize("status, body", [(500, SAFE), (200, []), (200, {}), (200, {**SAFE, "hand_over": "no"}), (200, {"hand_over": False})])
def test_an_unclear_look_is_never_taken_for_a_go_ahead(status, body):
    http = types.SimpleNamespace(post=lambda url, **options: Answer(status, body))
    ask_look, _ = duplex_talk.brain_talk_routes(http, "http://brain/v1", "key")
    with pytest.raises(ValueError):
        asyncio.run(ask_look("a", "b", []))


def test_the_brain_gets_the_words_and_nothing_else():
    sent = []
    http = types.SimpleNamespace(post=lambda url, **options: sent.append((url, options["json"])) or Answer(200, SAFE))
    ask_look, keep = duplex_talk.brain_talk_routes(http, "http://brain/v1", "key")
    earlier = [{"role": "user", "content": "c", "sent": 5}]
    assert asyncio.run(ask_look("a", "b", earlier)) == SAFE
    asyncio.run(keep("chat", "a", "b"))
    assert sent == [("http://brain/v1/voice/look", {"heard": "a", "said": "b", "earlier": [{"role": "user", "content": "c"}]}),
                    ("http://brain/v1/voice/keep", {"chat_id": "chat", "heard": "a", "said": "b"})]


@pytest.mark.parametrize("status, is_played", [(200, True), (409, False)])
def test_the_hub_says_whether_it_takes_the_stream(status, is_played):
    async def sounds():
        yield b"ab"

    http = types.SimpleNamespace(post=lambda url, **options: Answer(status))
    assert asyncio.run(arty_voice.HubOutput(http).play_stream(sounds(), 24000)) is is_played


def test_the_microphone_of_the_hub_reaches_the_live_voice_and_the_switch_is_followed():
    followed, heard, collected = [], [], []
    duplex = types.SimpleNamespace(follow=followed.append, hear=lambda mic: heard.append(mic) or b"cleaned", end=lambda: None)
    assistant = arty_voice.Assistant(types.SimpleNamespace(), Room(), None, duplex=duplex)

    class Socket(Answer):

        async def __aiter__(self):
            yield types.SimpleNamespace(type=arty_voice.aiohttp.WSMsgType.TEXT, data='{"live_voice": true}')
            yield types.SimpleNamespace(type=arty_voice.aiohttp.WSMsgType.BINARY, data=b"raw")

    assistant.http = types.SimpleNamespace(ws_connect=lambda url, **options: Socket())
    collector = types.SimpleNamespace(feed=lambda mic: collected.append(mic) or [])
    downsampler = types.SimpleNamespace(feed=lambda data: data)
    asyncio.run(arty_voice.HubLink(assistant).follow_mic_stream(downsampler, collector, {}))
    assert (followed, heard, collected) == ([True], [b"raw"], [b"cleaned"])
