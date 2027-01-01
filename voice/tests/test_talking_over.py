import asyncio
import io
import json
import os
import sys
import time
import types
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "..", "brain"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import aiohttp
import pytest

import arty_voice
import headset
from barge_in import BargeIn
from jumping_clock import clock_without_load  # noqa: F401
from listening import DOWNSAMPLE, FRAME_BYTES, UtteranceCollector

LOUD = b"\x10\x20" * (FRAME_BYTES // 2)
QUIET = bytes(FRAME_BYTES)
STATEMENT = "Here is the forecast for today."
QUESTION = "Shall I turn the heating off in the hall?"
APPROVAL = "Before I do that, I need your OK: paying 500 pounds to Sam. Shall I go ahead?"
LONG_AFTER_QUESTION = "The kitchen is warm and the hall is cold, so it would save a little money today."
CLEAR_YES = "Sorry, was that a yes?"
LOUD_FRAMES = 15
SETTLING_FRAMES = 40
STOP_PHRASES = (
    "stop", "wait", "no", "no no", "enough", "hang on", "hold on", "pause", "quiet", "shut up", "never mind", "cancel",
    "Arty", "Arty stop", "no wait", "stop talking", "that's enough", "actually no", "yeah no", "not now", "")
NOISES = ("mm-hm", "yeah", "right", "okay", "ha ha", "I see", "oh really", "lovely", "aye")
YES_ANSWERS = ("yeah", "yes", "okay", "yep", "sure")
pytestmark = pytest.mark.usefixtures("clock_without_load")


class LoudSpeech:

    def is_speech(self, frame):
        return any(frame)


class Live:

    def __init__(self, ear):
        self.ear = ear

    def add(self, audio):
        return None

    def look(self):
        return 1

    def seen(self, ticket):
        return self.ear.words

    def failed(self):
        return False

    def finish(self):
        return self.ear.words

    def cancel(self):
        self.ear.cancelled += 1


class Ear:

    def __init__(self):
        self.words = ""
        self.cancelled = 0

    def start(self):
        return Live(self)


class Barge:

    def __init__(self):
        self.listener = None
        self.keeps_playing = False
        self.pause_frames = 10
        self.echo_delay_ms = 0.0

    def feed(self, audio):
        if self.listener is not None:
            self.listener(audio, any(audio))
            return None
        return BargeIn(audio * 3, 3) if any(audio) else None

    def reset_turn(self):
        self.listener = None

    def forget_room(self):
        self.reset_turn()

    def play(self, wav):
        return None


class Senses:

    def __init__(self, ear):
        self.ear = ear
        self.wake_model = self.command_model = None

    def new_collector(self):
        return UtteranceCollector(speech=LoudSpeech(), live=self.ear)

    def transcribe(self, model, audio, beam_size, primer=None, with_names=True):
        return self.ear.words

    def wav(self, text):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(16000)
            writer.writeframes(bytes(3200))
        return buffer.getvalue()


class Speakers:

    def __init__(self):
        self.said = []
        self.stops = 0
        self.plays_through = False
        self.finish_sentence = asyncio.Event()

    async def play(self, wav):
        self.finish_sentence.clear()
        if not self.plays_through:
            await self.finish_sentence.wait()

    async def stop(self):
        self.stops += 1

    async def state(self, name, text="", seconds=0):
        if name == "speaking":
            self.said.append(text)

    async def wake_changed(self, enabled):
        return None


class Reply:
    status = 200

    def __init__(self, text=""):
        self.content = self.lines(text)

    async def lines(self, text):
        yield f"data: {json.dumps({'choices': [{'delta': {'content': text}}]})}\n".encode()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False


class Microphone:

    def __init__(self):
        self.messages = asyncio.Queue()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.messages.get()
        if message is None:
            raise StopAsyncIteration
        return message


class Network:

    def __init__(self):
        self.replies = []
        self.requests = []
        self.microphone = Microphone()

    def ws_connect(self, url, **options):
        return self.microphone

    def post(self, url, **options):
        if not url.endswith("/chat/completions"):
            return Reply()
        self.requests.append([m for m in options["json"]["messages"] if m["role"] != "system"])
        return Reply(self.replies.pop(0) if self.replies else "Done, that is all sorted out now.")


async def until(condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("waited too long")
        await asyncio.sleep(0.002)


class Room:

    def __init__(self, monkeypatch, switched_on=True):
        monkeypatch.setenv("VOICE_BACKCHANNEL", "on" if switched_on else "off")
        monkeypatch.setenv("VOICE_THINKING_CUE", "off")
        monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)
        monkeypatch.setattr(arty_voice, "PLAYBACK_START_SECONDS", -10.0)
        monkeypatch.setattr(arty_voice, "CLEAR_YES_SECONDS", 0.05)
        self.ear, self.speakers, self.network = Ear(), Speakers(), Network()
        senses = Senses(self.ear)
        self.assistant = arty_voice.Assistant(senses, self.speakers, self.network, barge=Barge(), live=self.ear)
        self.assistant.cue_seconds = None
        self.link = arty_voice.HubLink(self.assistant)

    async def __aenter__(self):
        self.worker = asyncio.create_task(self.assistant.handle_utterances())
        self.listening = asyncio.create_task(self.link.listen())
        return self

    async def __aexit__(self, *details):
        self.worker.cancel()
        self.listening.cancel()
        await asyncio.gather(self.worker, self.listening, return_exceptions=True)

    async def ask(self, *replies):
        self.network.replies = list(replies)
        self.assistant.listening_until = time.time() + 60
        spoken = len(self.speakers.said)
        self.ear.words = "tell me about the house"
        self.microphone(LOUD, LOUD_FRAMES)
        self.microphone(QUIET, SETTLING_FRAMES)
        await self.starts_speaking(spoken + 1)

    async def starts_speaking(self, count):
        await until(lambda: len(self.speakers.said) >= count)
        await asyncio.sleep(0.005)

    def microphone(self, frame, count=1):
        data = b"".join(frame[at:at + 2] * DOWNSAMPLE for at in range(0, len(frame), 2))
        for _frame in range(count):
            self.network.microphone.messages.put_nowait(
                types.SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=data))

    def hub_says(self, **settings):
        self.network.microphone.messages.put_nowait(
            types.SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=json.dumps(settings)))

    async def heard(self):
        await until(self.network.microphone.messages.empty)
        await asyncio.sleep(0.03)

    async def say(self, words, loud=LOUD_FRAMES):
        self.ear.words = words
        self.microphone(LOUD, loud)
        self.microphone(QUIET, SETTLING_FRAMES)
        await self.heard()

    async def reach_the_last_sentence(self, reply):
        while not reply.endswith(self.speakers.said[-1]):
            spoken = len(self.speakers.said)
            self.speakers.finish_sentence.set()
            await self.starts_speaking(spoken + 1)

    async def let_her_finish(self):
        self.speakers.plays_through = True
        self.speakers.finish_sentence.set()
        await until(lambda: not self.assistant.speaking)
        await asyncio.sleep(0.1)
        self.speakers.plays_through = False

    def approved(self):
        import policy
        return [reason for request in self.network.requests
                if (reason := policy.approved_reason(request, lambda message: message["content"]))]


def in_room(monkeypatch, steps, switched_on=True):
    async def run():
        async with Room(monkeypatch, switched_on) as room:
            return await steps(room)

    return asyncio.run(run())


def said_over(monkeypatch, words, reply, switched_on=True):
    async def steps(room):
        await room.ask(reply)
        await room.reach_the_last_sentence(reply)
        await room.say(words)
        stopped = room.speakers.stops > 0
        await room.let_her_finish()
        return stopped, room.approved(), room.speakers.said.count(CLEAR_YES)

    return in_room(monkeypatch, steps, switched_on)


@pytest.mark.parametrize("reply", [STATEMENT, QUESTION, APPROVAL], ids=["statement", "question", "approval"])
@pytest.mark.parametrize("words", STOP_PHRASES)
def test_a_word_that_means_stop_always_stops_her(monkeypatch, words, reply):
    assert said_over(monkeypatch, words, reply) == (True, [], 0)


@pytest.mark.parametrize("words", NOISES)
def test_a_listening_noise_over_a_statement_lets_her_go_on(monkeypatch, words):
    assert said_over(monkeypatch, words, STATEMENT) == (False, [], 0)


@pytest.mark.parametrize("reply", [QUESTION, APPROVAL], ids=["question", "approval"])
@pytest.mark.parametrize("words", YES_ANSWERS)
def test_a_yes_over_a_question_approves_nothing_and_she_asks_once_more(monkeypatch, words, reply):
    assert said_over(monkeypatch, words, reply) == (False, [], 1)


@pytest.mark.parametrize("reply", [STATEMENT, QUESTION, APPROVAL], ids=["statement", "question", "approval"])
@pytest.mark.parametrize("words", (*STOP_PHRASES[:4], *NOISES, *YES_ANSWERS))
def test_with_the_setting_off_anything_stops_her_as_before(monkeypatch, words, reply):
    assert said_over(monkeypatch, words, reply, switched_on=False) == (True, [], 0)


@pytest.mark.parametrize("switched_on", [True, False])
@pytest.mark.parametrize("words", YES_ANSWERS)
def test_a_yes_in_the_quiet_after_the_question_approves(monkeypatch, words, switched_on):
    async def steps(room):
        await room.ask(APPROVAL)
        await room.reach_the_last_sentence(APPROVAL)
        room.speakers.finish_sentence.set()
        await until(lambda: not room.assistant.speaking)
        await room.say(words)
        await room.let_her_finish()
        return room.approved(), room.speakers.said.count(CLEAR_YES)

    assert in_room(monkeypatch, steps, switched_on) == (["paying 500 pounds to Sam"], 0)


@pytest.mark.parametrize("switched_on", [True, False])
def test_words_in_a_silent_room_without_her_name_go_nowhere(monkeypatch, switched_on):
    async def steps(room):
        for words in (*STOP_PHRASES, *NOISES, *YES_ANSWERS):
            await room.say(words)
        return room.network.requests, room.speakers.stops, room.speakers.said

    assert in_room(monkeypatch, steps, switched_on) == ([], 0, [])


def test_a_clear_yes_after_she_asks_once_more_approves(monkeypatch):
    async def steps(room):
        await room.ask(APPROVAL)
        await room.reach_the_last_sentence(APPROVAL)
        await room.say("yeah")
        room.speakers.finish_sentence.set()
        await until(lambda: CLEAR_YES in room.speakers.said)
        before = room.approved()
        await room.let_her_finish()
        await room.say("yes")
        return before, room.approved()

    assert in_room(monkeypatch, steps) == ([], ["paying 500 pounds to Sam"])


def test_she_asks_for_a_clear_yes_only_once(monkeypatch):
    async def steps(room):
        await room.ask(APPROVAL)
        await room.reach_the_last_sentence(APPROVAL)
        await room.say("yeah")
        room.speakers.finish_sentence.set()
        await until(lambda: CLEAR_YES in room.speakers.said)
        await room.say("okay")
        await room.let_her_finish()
        await asyncio.sleep(0.2)
        return room.speakers.said.count(CLEAR_YES), room.approved()

    assert in_room(monkeypatch, steps) == (1, [])


def cut_short_by_the_end(monkeypatch, words, reply):
    async def steps(room):
        await room.ask(reply)
        await room.reach_the_last_sentence(reply)
        room.ear.words = words
        room.microphone(LOUD, LOUD_FRAMES)
        await room.heard()
        room.speakers.finish_sentence.set()
        await until(lambda: not room.assistant.speaking)
        room.microphone(QUIET, SETTLING_FRAMES)
        await room.heard()
        asked = [request[-1]["content"] for request in room.network.requests[1:]]
        await room.let_her_finish()
        return asked, room.approved(), room.speakers.said.count(CLEAR_YES)

    return in_room(monkeypatch, steps)


def test_words_that_run_past_the_end_of_her_reply_are_taken_as_overlapped(monkeypatch):
    assert cut_short_by_the_end(monkeypatch, "yeah", APPROVAL) == ([], [], 1)
    assert cut_short_by_the_end(monkeypatch, "yeah", STATEMENT) == ([], [], 0)
    assert cut_short_by_the_end(monkeypatch, "go ahead", APPROVAL) == (["go ahead"], [], 0)
    assert cut_short_by_the_end(monkeypatch, "could you say that again", STATEMENT) == (
        ["could you say that again"], [], 0)


def test_a_yes_before_the_question_was_asked_counts_for_nothing(monkeypatch):
    async def steps(room):
        await room.ask(APPROVAL)
        await room.say("yeah")
        await room.let_her_finish()
        return room.approved(), room.speakers.said.count(CLEAR_YES)

    assert in_room(monkeypatch, steps) == ([], 0)


def test_a_yes_to_an_earlier_question_is_not_kept_for_the_last_one(monkeypatch):
    async def steps(room):
        await room.ask(f"{QUESTION} {LONG_AFTER_QUESTION} {APPROVAL}")
        first = list(room.speakers.said)
        await room.say("yeah")
        await room.let_her_finish()
        return first, room.approved(), room.speakers.said.count(CLEAR_YES)

    assert in_room(monkeypatch, steps) == ([QUESTION], [], 0)


@pytest.mark.parametrize("switched_on", [True, False])
def test_an_okay_over_a_later_remark_does_not_approve_the_question_before_it(monkeypatch, switched_on):
    async def steps(room):
        async def act(command):
            if command != "volume down":
                return False
            await room.assistant.say_all(["Volume 30 percent."])
            return True

        room.assistant.act = act
        await room.ask(APPROVAL)
        await room.let_her_finish()
        spoken = len(room.speakers.said)
        await room.say("volume down")
        await room.starts_speaking(spoken + 1)
        await room.say("okay")
        await room.let_her_finish()
        return room.approved()

    assert in_room(monkeypatch, steps, switched_on) == []


def test_a_yes_begun_over_one_sentence_and_read_during_the_question_is_not_kept(monkeypatch):
    async def steps(room):
        await room.ask(f"{QUESTION} {APPROVAL}")
        room.ear.words = "yeah"
        room.microphone(LOUD, 5)
        await room.heard()
        await room.reach_the_last_sentence(APPROVAL)
        room.microphone(QUIET, SETTLING_FRAMES)
        await room.heard()
        ended = room.link.overlap is None
        await room.let_her_finish()
        return ended, room.speakers.stops, room.speakers.said.count(CLEAR_YES), room.approved()

    assert in_room(monkeypatch, steps) == (True, 0, 0, [])


def test_losing_the_microphone_ends_the_talking(monkeypatch):
    async def steps(room):
        room.microphone(LOUD, 5)
        await room.heard()
        before = room.assistant.still_talking()
        room.network.microphone.messages.put_nowait(None)
        await asyncio.wait([room.listening], timeout=2)
        return before, room.assistant.still_talking()

    assert in_room(monkeypatch, steps) == (True, False)


def test_uh_uh_is_not_a_listening_noise():
    assert not arty_voice.is_only_listening_noise(["uh", "uh"])


@pytest.mark.parametrize("ending", ["mute", "stop", "failure"])
def test_an_overlapped_yes_is_forgotten_after_a_mute_a_stop_or_a_failure(monkeypatch, ending):
    async def steps(room):
        room.assistant.conversation.remember("pay sam", APPROVAL)
        await room.ask(APPROVAL)
        await room.reach_the_last_sentence(APPROVAL)
        await room.say("yeah")
        noted = room.assistant.heard_overlapped_yes
        if ending == "mute":
            await room.assistant.set_mode(arty_voice.MUTED)
        elif ending == "stop":
            await room.assistant.interrupt()
        else:
            room.assistant.conversation.remember = None
        await room.let_her_finish()
        return noted, room.assistant.heard_overlapped_yes, room.speakers.said.count(CLEAR_YES)

    assert in_room(monkeypatch, steps) == (True, False, 0)


@pytest.mark.parametrize("ending", ["mute", "lost microphone", "push to talk"])
def test_the_overlap_ends_with_the_listening(monkeypatch, ending):
    async def steps(room):
        await room.ask(STATEMENT)
        room.ear.words = None
        room.microphone(LOUD, 5)
        await room.heard()
        began = room.link.overlap is not None
        cancelled = room.ear.cancelled
        if ending == "lost microphone":
            room.network.microphone.messages.put_nowait(None)
            await asyncio.wait([room.listening], timeout=2)
        else:
            room.hub_says(listen_mode="muted" if ending == "mute" else "push_to_talk")
            room.microphone(LOUD, 1)
            await room.heard()
        return (began, room.link.overlap, room.assistant.barge.listener, room.speakers.stops,
                room.ear.cancelled - cancelled)

    assert in_room(monkeypatch, steps) == (True, None, None, 0, 1)


def test_she_does_not_ask_while_a_clear_answer_is_being_said(monkeypatch):
    async def steps(room):
        await room.ask(APPROVAL)
        await room.reach_the_last_sentence(APPROVAL)
        await room.say("yeah")
        room.speakers.finish_sentence.set()
        await until(lambda: not room.assistant.speaking)
        room.ear.words = "yes go ahead"
        room.microphone(LOUD, LOUD_FRAMES)
        await room.heard()
        await asyncio.sleep(0.2)
        room.microphone(QUIET, SETTLING_FRAMES)
        await room.heard()
        await room.let_her_finish()
        return room.speakers.said.count(CLEAR_YES), room.approved()

    assert in_room(monkeypatch, steps) == (0, ["paying 500 pounds to Sam"])


def test_after_she_was_stopped_the_words_go_to_the_brain_and_the_next_reply_starts_afresh(monkeypatch):
    async def steps(room):
        await room.ask(STATEMENT)
        room.ear.words = "wait"
        room.microphone(LOUD, 5)
        await until(lambda: room.speakers.stops == 1)
        spoken = len(room.speakers.said)
        await room.say("yeah")
        await room.starts_speaking(spoken + 1)
        after_the_stop = room.network.requests[-1][-1]["content"]
        room.microphone(LOUD, LOUD_FRAMES)
        await room.heard()
        room.speakers.finish_sentence.set()
        await until(lambda: not room.assistant.speaking)
        room.microphone(QUIET, SETTLING_FRAMES)
        await room.heard()
        return after_the_stop, len(room.network.requests)

    assert in_room(monkeypatch, steps) == ("yeah", 2)


def test_losing_track_of_her_echo_stops_her(monkeypatch):
    async def steps(room):
        await room.ask(STATEMENT)
        room.ear.words = None
        room.microphone(LOUD, 5)
        await room.heard()
        before = room.speakers.stops
        room.assistant.barge.reset_turn()
        room.microphone(QUIET, 1)
        await room.heard()
        return before, room.speakers.stops

    assert in_room(monkeypatch, steps) == (0, 1)


def test_no_sound_is_lost_when_she_finishes_while_you_talk(monkeypatch):
    async def steps(room):
        room.listening.cancel()
        collector = room.assistant.senses.new_collector()
        room.assistant.muted_until = time.time() + 60
        room.link.overlap = room.assistant.overlap_for(LOUD * 5)
        await room.link.listen_for_barge_in(LOUD, collector)
        return len(b"".join(collector.frames)) // FRAME_BYTES, room.assistant.muted()

    assert in_room(monkeypatch, steps) == (6, False)


def test_push_to_talk_does_not_listen_for_noises(monkeypatch):
    async def steps(room):
        await room.ask(STATEMENT)
        judged = room.assistant.judges_overlaps()
        await room.assistant.set_mode(arty_voice.PUSH_TO_TALK)
        return judged, room.assistant.judges_overlaps()

    assert in_room(monkeypatch, steps) == (True, False)


def test_with_the_wake_words_off_she_does_not_ask_again(monkeypatch):
    async def steps(room):
        await room.ask(APPROVAL)
        await room.reach_the_last_sentence(APPROVAL)
        await room.say("yeah")
        room.hub_says(wake_enabled=False)
        await room.heard()
        await room.let_her_finish()
        return room.speakers.said.count(CLEAR_YES)

    assert in_room(monkeypatch, steps) == 0


def test_an_answer_that_repeats_her_last_words_is_taken(monkeypatch):
    async def steps(room):
        await room.ask("Would you like a glass of water or a cup of coffee?")
        room.speakers.finish_sentence.set()
        await until(lambda: not room.assistant.speaking)
        await room.say("a cup of coffee")
        return room.network.requests[-1][-1]["content"]

    assert in_room(monkeypatch, steps) == "a cup of coffee"


class Wired(Exception):
    pass


def test_the_room_assistant_gets_the_ear_that_reads_overlaps(monkeypatch):
    ear, given = Ear(), {}

    class RecordedAssistant:

        def __init__(self, *positional, **named):
            given.update(named)
            raise Wired

    senses = types.SimpleNamespace(wake_spotter=None, barge_in=None, thought_pause=None, timings=None, chosen_voice=None,
                                   listening=types.SimpleNamespace(live=ear), voice_guard=object())
    monkeypatch.setenv("VOICE_HEARING", "off")
    monkeypatch.setattr(arty_voice, "hearing_setting", lambda environment: False)
    monkeypatch.setattr(arty_voice, "Senses", lambda: senses)
    monkeypatch.setattr(arty_voice, "Assistant", RecordedAssistant)
    with pytest.raises(Wired):
        asyncio.run(arty_voice.main())
    assert given["live"] is ear
    assert given["voice_gate"].guard is senses.voice_guard


def test_a_headset_knows_when_you_are_still_talking():
    async def run():
        senses = Senses(Ear())
        senses.thought_pause = senses.timings = senses.chosen_voice = None
        session = headset.HeadsetSession(senses, None, types.SimpleNamespace(closed=True))
        before = session.assistant.still_talking()
        session.collector.feed(LOUD * 5)
        return before, session.assistant.still_talking()

    assert asyncio.run(run()) == (False, True)
