import asyncio
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import aiohttp
import pytest

import arty_voice
from speaking import SentenceBuffer
from test_interruptions import SENTENCE_SECONDS, FakeClock, FakeSenses, Speakers, StopReply, no_playback_latency, until

DESKTOP_SPEECH = Path(__file__).resolve().parents[2] / "apps" / "desktop" / "server" / "process" / "text_func" / "speech.py"
LINE = "Let me look back."
BUSY = "I'm searching the web."
LATER = "I've read two of the pages."
ANSWER = "You have two meetings today, and both of them are in the afternoon."
QUESTION = "Shall I send the message to Sam now?"
WAIT, LOST = object(), object()


def text(content):
    return {"choices": [{"delta": {"content": content}}]}


def busy(line):
    return {"choices": [], "arty": {"busy_line": {"text": line}}}


class StreamedReply:
    status = 200

    def __init__(self, events, go_on):
        self.content = self.lines(events, go_on)

    async def lines(self, events, go_on):
        for event in events:
            if event is WAIT:
                await go_on.wait()
                go_on.clear()
                continue
            if event is LOST:
                raise aiohttp.ClientError("the connection was lost")
            yield f"data: {json.dumps(event)}\n".encode()
        yield b"data: [DONE]\n"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False


class Brain:

    def __init__(self, *events):
        self.events = events
        self.go_on = asyncio.Event()
        self.bodies = []
        self.posted = []

    def post(self, url, **options):
        if url.endswith("/chat/completions"):
            self.bodies.append(options["json"])
            return StreamedReply(self.events, self.go_on)
        self.posted.append((url, options["json"]))
        return StopReply()


class SlowVoice(FakeSenses):

    def __init__(self, slow_words=()):
        super().__init__()
        self.slow_words = slow_words
        self.begun = []
        self.may_finish = None

    def wav(self, words):
        self.begun.append(words)
        if words in self.slow_words:
            asyncio.run_coroutine_threadsafe(self.may_finish.wait(), self.loop).result()
        return super().wav(words)


def assistant_with(brain, monkeypatch, hold=False, slow_words=()):
    no_playback_latency(monkeypatch)
    senses = SlowVoice(slow_words)
    senses.loop, senses.may_finish = asyncio.get_running_loop(), asyncio.Event()
    speakers = Speakers(hold=hold)
    assistant = arty_voice.Assistant(senses, speakers, brain)
    assistant.cue_seconds = None
    return assistant, speakers


def spoken(speakers):
    return [event[2] for event in speakers.events if event[:2] == ("state", "speaking")]


def answered(monkeypatch, *events):
    async def run():
        assistant, speakers = assistant_with(Brain(*events), monkeypatch)
        await asyncio.wait_for(assistant.answer("What's on today?"), 5)
        return assistant, spoken(speakers)

    return asyncio.run(run())


def test_the_room_asks_the_brain_for_quick_first_words_and_busy_lines(monkeypatch):
    async def run():
        brain = Brain(text(ANSWER))
        assistant, _ = assistant_with(brain, monkeypatch)
        await assistant.answer("What's on today?")
        return brain.bodies[0]

    body = asyncio.run(run())
    assert (body.get("arty_quick_first"), body.get("arty_busy_voice")) == (True, True)


def test_a_busy_line_is_said_while_the_answer_takes_long_and_is_never_kept(monkeypatch):
    async def run():
        brain = Brain(busy(BUSY), WAIT, busy(LATER), WAIT, text(ANSWER))
        assistant, speakers = assistant_with(brain, monkeypatch)
        answering = asyncio.create_task(assistant.answer("What's on today?"))
        await until(lambda: spoken(speakers) == [BUSY])
        brain.go_on.set()
        await until(lambda: spoken(speakers) == [BUSY, LATER])
        marked_before_the_answer = list(brain.posted)
        brain.go_on.set()
        await asyncio.wait_for(answering, 5)
        await asyncio.sleep(0)
        return assistant, spoken(speakers), marked_before_the_answer, brain.posted

    assistant, said, marked_before_the_answer, posted = asyncio.run(run())
    assert said == [BUSY, LATER, ANSWER]
    assert [message["content"] for message in assistant.conversation.messages] == ["What's on today?", ANSWER]
    assert marked_before_the_answer == [] and [body["mark"] for _, body in posted] == ["first_audio"]


@pytest.mark.parametrize("beginning", [LINE, "You have", "(not for", QUESTION])
def test_no_busy_line_once_the_answer_has_begun(monkeypatch, beginning):
    assistant, said = answered(monkeypatch, text(beginning), busy(BUSY), text(" one more thing."))
    assert said and BUSY not in said and BUSY not in assistant.senses.begun


def test_a_busy_line_that_is_not_ready_when_the_answer_begins_is_dropped(monkeypatch):
    async def run():
        brain = Brain(busy(BUSY), WAIT, text(f"{QUESTION} "), WAIT)
        assistant, speakers = assistant_with(brain, monkeypatch, slow_words=(BUSY,))
        answering = asyncio.create_task(assistant.answer("Tell Sam I'm late"))
        await until(lambda: assistant.senses.begun == [BUSY])
        brain.go_on.set()
        await until(lambda: QUESTION in assistant.senses.begun)
        assistant.senses.may_finish.set()
        await until(lambda: QUESTION in spoken(speakers))
        brain.go_on.set()
        await asyncio.wait_for(answering, 5)
        return spoken(speakers), len(speakers.played)

    assert asyncio.run(run()) == ([QUESTION], 1)


@pytest.mark.parametrize("ending, said_after", [(text("(not for me)"), []), (LOST, [arty_voice.BRAIN_UNREACHABLE])])
def test_a_waiting_busy_line_is_dropped_when_no_answer_comes(monkeypatch, ending, said_after):
    async def run():
        brain = Brain(busy(BUSY), busy(LATER), WAIT, ending)
        assistant, speakers = assistant_with(brain, monkeypatch, hold=True)
        answering = asyncio.create_task(assistant.answer("pass the salt"))
        await until(lambda: speakers.played)
        brain.go_on.set()
        await until(lambda: assistant.senses.begun == [BUSY, LATER])
        await asyncio.sleep(0.05)
        speakers.release.set()
        await asyncio.wait_for(answering, 5)
        return spoken(speakers)

    assert asyncio.run(run()) == [BUSY, *said_after]


def test_a_busy_line_takes_the_place_of_the_hum(monkeypatch):
    async def run():
        brain = Brain(busy(BUSY), WAIT, text(ANSWER))
        assistant, speakers = assistant_with(brain, monkeypatch)
        assistant.cue_seconds = 0.1
        answering = asyncio.create_task(assistant.answer("What's on today?"))
        await asyncio.sleep(0.3)
        played = len(speakers.played)
        brain.go_on.set()
        await asyncio.wait_for(answering, 5)
        return played, spoken(speakers)

    assert asyncio.run(run()) == (1, [BUSY, ANSWER])


def test_a_busy_line_that_becomes_ready_in_the_moment_of_a_stop_is_dropped(monkeypatch):
    async def run():
        assistant, speakers = assistant_with(Brain(), monkeypatch)
        assistant.interrupted = True
        await assistant.say(arty_voice.BusyLine(BUSY))
        return speakers.played

    assert asyncio.run(run()) == []


async def stopped_during(monkeypatch, slow_words):
    brain = Brain(busy(BUSY), busy(LATER), WAIT, text(ANSWER))
    assistant, speakers = assistant_with(brain, monkeypatch, hold=True, slow_words=slow_words)
    assistant.clock = FakeClock()

    async def turn(_utterance):
        await assistant.answer("What's on today?")

    monkeypatch.setattr(assistant, "handle_utterance", turn)
    worker = asyncio.create_task(assistant.handle_utterances())
    assistant.hear(b"asked")
    await until(lambda: BUSY in assistant.senses.begun if slow_words else speakers.played)
    assistant.clock.now += SENTENCE_SECONDS
    await assistant.interrupt()
    assistant.senses.may_finish.set()
    brain.go_on.set()
    speakers.release.set()
    await asyncio.sleep(0.1)
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)
    return assistant, spoken(speakers), dict(brain.posted)


@pytest.mark.parametrize("slow_words, said_before", [((), [BUSY]), ((BUSY,), [])])
def test_no_busy_line_after_a_stop_and_none_counts_as_heard(monkeypatch, slow_words, said_before):
    assistant, said, posted = asyncio.run(stopped_during(monkeypatch, slow_words))
    assert said == said_before
    [stop] = [body for url, body in posted.items() if url.endswith("/stop")]
    assert stop["heard"] == ""
    assert assistant.conversation.messages == []


@pytest.mark.parametrize("line", [None, 7, "", "   ", {"text": BUSY}])
def test_a_busy_line_without_words_is_nothing(monkeypatch, line):
    assert answered(monkeypatch, busy(line), text(ANSWER))[1] == [ANSWER]


def test_the_quick_first_words_are_said_before_the_rest_is_there(monkeypatch):
    async def run():
        brain = Brain(text(LINE), WAIT, text(f"\n\n{ANSWER}"))
        assistant, speakers = assistant_with(brain, monkeypatch)
        answering = asyncio.create_task(assistant.answer("What did I ask yesterday?"))
        await until(lambda: spoken(speakers) == [LINE])
        brain.go_on.set()
        await asyncio.wait_for(answering, 5)
        return assistant, spoken(speakers)

    assistant, said = asyncio.run(run())
    assert said == [LINE, ANSWER]
    assert assistant.conversation.messages[-1]["content"] == f"{LINE}\n\n{ANSWER}"


def desktop_speech():
    spec = importlib.util.spec_from_file_location("desktop_speech", DESKTOP_SPEECH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("piece", [
    LINE, "Let me check your calendar.", "Is that right?", "Let me", "It costs about 3.", "Here is the list (short.", "Here is *one thing.",
    "> A draft to copy.", "Hm.", "Well then...", "He said \"yes, please.\""])
def test_the_first_whole_sentence_follows_the_rule_of_the_desktop_window(piece):
    assert SentenceBuffer().add(piece) == desktop_speech().SentenceSplitter().feed_whole_sentence(piece)


def test_only_the_first_sentence_goes_out_before_the_next_one_begins():
    buffer = SentenceBuffer()
    assert buffer.add(LINE) == [LINE]
    assert buffer.add(f"\n\n{ANSWER}") == []
    assert buffer.flush() == [ANSWER]


def test_a_busy_line_is_never_longer_than_three_hundred_characters():
    assert arty_voice.busy_line_in(busy("a" * 500)) == "a" * 300


def test_a_busy_line_is_said_in_the_second_answer_too(monkeypatch):
    async def run():
        brain = Brain(busy(BUSY), WAIT, text(ANSWER))
        assistant, speakers = assistant_with(brain, monkeypatch)
        for answers in (1, 2):
            answering = asyncio.create_task(assistant.answer("What's on today?"))
            await until(lambda: spoken(speakers).count(BUSY) == answers)
            brain.go_on.set()
            await asyncio.wait_for(answering, 5)
        return spoken(speakers)

    assert asyncio.run(run()) == [BUSY, ANSWER] * 2
