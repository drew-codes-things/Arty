import asyncio
import io
import json
import logging
import os
import sys
import time
import types
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import numpy
import pytest

import arty_voice
import test_barge_in as room
from barge_in import BargeInDetector
from listening import FRAME_MS, WHISPER_RATE, Utterance, UtteranceCollector
from sim_audio import RATE, scale_to_db, synthetic_speech, to_pcm
from speaking import NOT_FOR_ME

FIRST = "Sure, I can book a table for Friday at seven for the two of you."
SECOND = "The restaurant opens at five and the kitchen closes at ten tonight."
THIRD = "I will also send you a reminder an hour before so you are not late."
SENTENCE_SECONDS = 1.0
SHORT_WAIT_SECONDS = 2.0
BACKGROUND_BELOW_ECHO_DB = 15.0
NEAR_VOICE_OVER_ECHO_DB = 0.0
ARTY_REPLY_SEED = 4


def silent_wav(seconds=SENTENCE_SECONDS):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(WHISPER_RATE)
        writer.writeframes(bytes(int(seconds * WHISPER_RATE) * 2))
    return buffer.getvalue()


class FakeClock:

    def __init__(self, now=100.0):
        self.now = now

    def __call__(self):
        return self.now


class FakeLive:

    def __init__(self, text):
        self.text = text

    def add(self, audio):
        return None

    def finish(self):
        return self.text

    def cancel(self):
        return None


def said(text, speech_ended=None):
    utterance = Utterance(text.encode(), FakeLive(text))
    utterance.speech_ended = speech_ended
    return utterance


class FakeSenses:

    def __init__(self, wav=None):
        self.wake_model = "wake"
        self.command_model = "command"
        self.speech_wav = wav or silent_wav()

    def wav(self, text):
        return self.speech_wav

    def transcribe(self, model, audio, beam_size, primer=None, with_names=True):
        return bytes(audio).decode(errors="replace")

    def new_collector(self):
        return UtteranceCollector(speech=Loudness())


class Loudness:

    def is_speech(self, frame):
        samples = numpy.frombuffer(frame, dtype="<i2").astype(numpy.float64) / 32768.0
        return float(numpy.sqrt(numpy.mean(samples ** 2))) > 0.003


class Speakers:

    def __init__(self, hold=True, clock=None, stop_seconds=0.0):
        self.events = []
        self.played = []
        self.hold = hold
        self.clock = clock
        self.stop_seconds = stop_seconds
        self.play_started = asyncio.Event()
        self.release = asyncio.Event()
        self.stop_gate = None

    async def play(self, wav):
        self.played.append(wav)
        self.events.append(("play",))
        self.play_started.set()
        if self.hold:
            await self.release.wait()

    async def stop(self):
        self.events.append(("stop",))
        if self.stop_gate is not None:
            await self.stop_gate.wait()
        if self.clock is not None:
            self.clock.now += self.stop_seconds
        self.events.append(("silent",))

    async def state(self, name, text="", seconds=0):
        self.events.append(("state", name, text))

    async def wake_changed(self, enabled):
        return None

    def states(self):
        return [event[1] for event in self.events if event[0] == "state"]


class StopReply:
    status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False


class BrainStops:

    def __init__(self, gate=None):
        self.posted = []
        self.marked = []
        self.gate = gate

    def post(self, url, **options):
        sent = self.marked if url.endswith("/trace") else self.posted
        sent.append((url, options.get("json")))
        return StopReply()


def scripted_brain(assistant, *replies):
    asked = []

    async def ask(question):
        asked.append((question, assistant.conversation.history()))
        yield replies[min(len(asked), len(replies)) - 1]

    return asked, ask


async def until(condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("waited too long")
        await asyncio.sleep(0.01)


def no_playback_latency(monkeypatch):
    monkeypatch.setattr(arty_voice, "PLAYBACK_START_SECONDS", 0.0)


def test_a_mid_sentence_correction_stops_her_and_the_next_turn_knows_only_what_was_heard(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()
        brain = BrainStops()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, brain)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND} {THIRD}", "Okay, Saturday at seven instead.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table for friday at seven"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        await asyncio.sleep(0.5)
        assert await assistant.interrupt() is True
        speakers.hold = False
        assistant.hear(said("no, I meant saturday"))
        await until(lambda: len(asked) == 2)
        await until(lambda: assistant.turn_task is None)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return assistant, speakers, brain, asked

    assistant, speakers, brain, asked = asyncio.run(run())
    question, history = asked[1]
    assert question == "no, I meant saturday"
    remembered = history[-1]["content"]
    assert remembered.startswith("Sure, I can book") and remembered.endswith("...")
    assert SECOND not in remembered and THIRD not in remembered
    heard = remembered.removesuffix("...")
    assert brain.posted[0][1]["heard"] == heard
    assert ("state", "interrupted", heard) in speakers.events


def test_she_does_not_answer_a_thought_left_hanging_on_and_during_a_short_pause(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers(hold=False)
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, "Added milk and eggs to your list.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty add milk and"))
        await asyncio.sleep(0.4)
        spoken_during_pause = list(speakers.played)
        asked_during_pause = list(asked)
        assistant.hear(said("eggs to my shopping list"))
        await until(lambda: len(asked) == 1)
        await until(lambda: assistant.turn_task is None)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return asked, asked_during_pause, spoken_during_pause

    asked, asked_during_pause, spoken_during_pause = asyncio.run(run())
    assert asked_during_pause == [] and spoken_during_pause == []
    assert [question for question, _ in asked] == ["add milk and eggs to my shopping list"]


def test_saying_her_name_again_when_carrying_on_is_not_part_of_the_request(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        asked, ask = scripted_brain(assistant, "Added.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty add milk and"))
        await asyncio.sleep(0.1)
        assistant.hear(said("hey arty eggs"))
        await until(lambda: len(asked) == 1)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return asked[0][0]

    assert asyncio.run(run()) == "add milk and eggs"


def test_a_finished_request_is_answered_without_the_thinking_wait(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        asked, ask = scripted_brain(assistant, "It is ten past three.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        began = time.monotonic()
        assistant.hear(said("hey arty what time is it"))
        await until(lambda: len(asked) == 1)
        waited = time.monotonic() - began
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return waited

    assert asyncio.run(run()) < 0.5


def test_a_thought_left_hanging_is_answered_as_it_is_once_the_longer_wait_runs_out(monkeypatch):
    from thought_pause import ThoughtPause
    no_playback_latency(monkeypatch)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None, thought=ThoughtPause(0.3, 0.0))
        asked, ask = scripted_brain(assistant, "What else should I add?")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        began = time.monotonic()
        assistant.hear(said("hey arty add milk and"))
        await until(lambda: len(asked) == 1)
        waited = time.monotonic() - began
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return asked, waited

    asked, waited = asyncio.run(run())
    assert asked[0][0] == "add milk and"
    assert 0.25 <= waited < SHORT_WAIT_SECONDS


def run_room_reply(monkeypatch, mic_extra=None, extra_at=3.0):
    no_playback_latency(monkeypatch)
    reply = room.arty_reply(ARTY_REPLY_SEED)
    detector = room.warmed_up("living")
    detector.reset_turn()
    parameters = room.ROOMS["living"]
    echo = scale_to_db(room.speaker_to_mic(reply, numpy.random.default_rng(0), parameters["delay"],
                                           parameters["reverb"], 1.0, parameters["distortion"]), room.ECHO_DB)
    mic = echo + room.ambient(numpy.random.default_rng(0), len(echo))
    if mic_extra is not None:
        start = int(extra_at * RATE)
        mic[start:start + len(mic_extra)] += mic_extra[:len(mic) - start]

    async def run():
        speakers = Speakers()
        assistant = arty_voice.Assistant(FakeSenses(room.wav_of(reply)), speakers, BrainStops(), barge=detector)
        asked, ask = scripted_brain(assistant, FIRST)
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        link = arty_voice.HubLink(assistant)
        collector = UtteranceCollector(speech=Loudness())
        chunk = int(0.1 * RATE)
        for start in range(0, len(mic) - chunk + 1, chunk):
            if not assistant.speaking:
                break
            await link.listen_for_barge_in(to_pcm(mic[start:start + chunk]), collector)
        stopped = ("stop",) in speakers.events
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return stopped, speakers

    return asyncio.run(run())


def test_her_own_voice_from_the_speakers_never_counts_as_an_interruption(monkeypatch):
    stopped, speakers = run_room_reply(monkeypatch)
    assert stopped is False
    assert "interrupted" not in speakers.states()


def two_people_chatting(level_db, seconds=4.0, turn=1.2, gap=0.3):
    chatter = numpy.zeros(int(seconds * RATE))
    at, seed = 0, 70
    while at < len(chatter):
        voice = scale_to_db(synthetic_speech(turn, seed), level_db)
        chatter[at:at + len(voice)] += voice[:len(chatter) - at]
        at += len(voice) + int(gap * RATE)
        seed = 71 if seed == 70 else 70
    return chatter


def test_two_people_chatting_further_away_do_not_stop_her(monkeypatch):
    stopped, _ = run_room_reply(monkeypatch, two_people_chatting(room.ECHO_DB - BACKGROUND_BELOW_ECHO_DB), extra_at=1.5)
    assert stopped is False


def test_the_person_talking_to_her_stops_her_in_the_same_room(monkeypatch):
    stopped, speakers = run_room_reply(monkeypatch, room.drew_speech(over_echo_db=NEAR_VOICE_OVER_ECHO_DB))
    assert stopped is True
    assert "interrupted" in speakers.states()


def test_overheard_chat_after_an_interruption_gets_no_answer(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}", NOT_FOR_ME)
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        await assistant.interrupt()
        played_before = len(speakers.played)
        assistant.hear(said("did you feed the cat this morning"))
        await until(lambda: len(asked) == 2)
        await until(lambda: assistant.turn_task is None)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return len(speakers.played) - played_before

    assert asyncio.run(run()) == 0


def test_one_stop_signal_reaches_the_speakers_the_face_and_the_brain_together(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()
        speakers.stop_gate = asyncio.Event()
        brain = BrainStops()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, brain)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        stopping = asyncio.create_task(assistant.interrupt())
        await until(lambda: brain.posted and ("stop",) in speakers.events)
        while_speakers_stop = (list(speakers.events), list(brain.posted), assistant.speaking)
        speakers.stop_gate.set()
        await stopping
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return while_speakers_stop

    events, posted, speaking = asyncio.run(run())
    assert ("silent",) not in events
    assert any(event[:2] == ("state", "interrupted") for event in events)
    assert posted and posted[0][0].endswith("/stop")
    assert speaking is False


def test_the_time_from_end_of_speech_to_her_first_word_is_recorded(monkeypatch):
    from voice_metrics import END_OF_SPEECH_TO_FIRST_WORD
    monkeypatch.setattr(arty_voice, "PLAYBACK_START_SECONDS", 0.15)
    clock = FakeClock(100.0)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        assistant.clock = clock

        async def ask(_question):
            clock.now = 100.75
            yield "It is ten past three."

        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty what time is it", speech_ended=100.0))
        await until(lambda: assistant.timings.recent(END_OF_SPEECH_TO_FIRST_WORD))
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return assistant.timings.recent(END_OF_SPEECH_TO_FIRST_WORD)

    assert asyncio.run(run()) == [pytest.approx(900.0)]


def test_the_time_from_an_interruption_to_silence_is_recorded(monkeypatch):
    from voice_metrics import INTERRUPTION_TO_SILENCE
    no_playback_latency(monkeypatch)
    clock = FakeClock(200.0)

    async def run():
        speakers = Speakers(clock=clock, stop_seconds=0.12)
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        assistant.clock = clock
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        await assistant.interrupt()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return assistant.timings.recent(INTERRUPTION_TO_SILENCE)

    assert asyncio.run(run()) == [pytest.approx(120.0)]


def test_a_stop_the_speakers_never_confirmed_is_not_recorded_as_silence(monkeypatch):
    from voice_metrics import INTERRUPTION_TO_SILENCE
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()

        async def broken_stop():
            raise ConnectionError("hub unreachable")

        speakers.stop = broken_stop
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        stopped = await assistant.interrupt()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return stopped, assistant.timings.recent(INTERRUPTION_TO_SILENCE)

    assert asyncio.run(run()) == (True, [])


def test_timings_are_kept_with_a_summary_and_written_one_line_each(tmp_path):
    from voice_metrics import END_OF_SPEECH_TO_FIRST_WORD, VoiceTimings
    path = tmp_path / "timings.jsonl"
    timings = VoiceTimings(path, wall=lambda: 1_800_000_000.0)
    for seconds in (0.9, 1.1, 0.7):
        timings.record(END_OF_SPEECH_TO_FIRST_WORD, seconds)
    assert timings.summary(END_OF_SPEECH_TO_FIRST_WORD) == {"count": 3, "median_ms": 900.0, "slowest_ms": 1100.0,
                                                           "last_ms": 700.0}
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert lines[0] == {"at": 1_800_000_000.0, "name": END_OF_SPEECH_TO_FIRST_WORD, "ms": 900.0}
    assert len(lines) == 3


def test_timings_stay_in_memory_when_the_file_cannot_be_written(tmp_path, caplog):
    from voice_metrics import INTERRUPTION_TO_SILENCE, VoiceTimings
    timings = VoiceTimings(tmp_path / "missing" / "timings.jsonl")
    with caplog.at_level(logging.WARNING, logger="arty-voice"):
        timings.record(INTERRUPTION_TO_SILENCE, 0.2)
        timings.record(INTERRUPTION_TO_SILENCE, 0.3)
    assert timings.recent(INTERRUPTION_TO_SILENCE) == [200.0, 300.0]
    assert sum("timings" in record.message for record in caplog.records) == 1


def test_only_the_most_recent_timings_are_kept_and_an_unknown_name_has_an_empty_summary():
    from voice_metrics import INTERRUPTION_TO_SILENCE, VoiceTimings
    timings = VoiceTimings(keep=2)
    for seconds in (0.1, 0.2, 0.3):
        timings.record(INTERRUPTION_TO_SILENCE, seconds)
    assert timings.recent(INTERRUPTION_TO_SILENCE) == [200.0, 300.0]
    assert timings.summary("nothing yet") == {"count": 0}


def test_the_timings_file_comes_from_the_environment():
    from voice_metrics import timings_from_settings
    assert timings_from_settings({}).path is None
    assert str(timings_from_settings({"VOICE_TIMINGS_FILE": "/var/lib/arty-voice/timings.jsonl"}).path).endswith(
        "timings.jsonl")


def test_what_was_heard_is_counted_in_words_and_characters():
    from speaking import SpokenTurn
    turn = SpokenTurn()
    turn.begin("one two three four", 2.0, 10.0)
    turn.end()
    turn.begin("five six seven eight", 2.0, 12.0)
    position = turn.position(13.0)
    assert position.text == "one two three four five six"
    assert (position.words, position.characters) == (6, len("one two three four five six"))
    assert SpokenTurn().position(1.0).text == ""


def test_an_exit_phrase_ends_the_conversation_without_asking_the_brain(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers(hold=False)
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, "Anything else?")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        assistant.listening_until = time.time() + 30
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("that's all, thanks"))
        await until(lambda: speakers.states())
        await asyncio.sleep(0.1)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return asked, assistant, speakers

    asked, assistant, speakers = asyncio.run(run())
    assert asked == []
    assert assistant.listening_until == 0.0
    assert speakers.states()[-1] == "idle"
    assert speakers.played == []


def test_exit_phrases_are_recognised_and_commands_that_start_with_stop_are_not():
    from talk_modes import is_exit
    for phrase in ("stop", "Stop.", "that's all, thanks", "never mind", "goodbye Arty", "stop talking", "be quiet"):
        assert is_exit(phrase), phrase
    for request in ("stop the timer", "stop the music in the kitchen", "what's all this", ""):
        assert not is_exit(request), request


def test_muted_she_hears_nothing_and_cannot_be_talked_over(monkeypatch):
    from talk_modes import MUTED
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        await assistant.set_mode(MUTED)
        refused = await assistant.interrupt()
        speakers.hold = False
        speakers.release.set()
        await until(lambda: assistant.turn_task is None)
        assistant.hear(said("hey arty what time is it"))
        await asyncio.sleep(0.2)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return refused, asked, assistant, speakers

    refused, asked, assistant, speakers = asyncio.run(run())
    assert refused is False
    assert len(asked) == 1
    assert assistant.muted() is True
    assert "muted" in speakers.states()


def test_push_to_talk_needs_the_button_and_no_wake_word(monkeypatch):
    from talk_modes import PUSH_TO_TALK
    no_playback_latency(monkeypatch)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        asked, ask = scripted_brain(assistant, "It is sunny.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        await assistant.set_mode(PUSH_TO_TALK)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("what's the weather like"))
        await asyncio.sleep(0.2)
        before_pressing = list(asked)
        await assistant.press_talk()
        assistant.hear(said("what's the weather like"))
        await assistant.release_talk()
        await until(lambda: len(asked) == 1)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return before_pressing, asked

    before_pressing, asked = asyncio.run(run())
    assert before_pressing == []
    assert asked[0][0] == "what's the weather like"


def test_pressing_talk_while_she_speaks_stops_her_but_voice_alone_does_not_in_push_to_talk(monkeypatch):
    from talk_modes import PUSH_TO_TALK
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        await assistant.set_mode(PUSH_TO_TALK)
        await assistant.press_talk()
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("book a table"))
        await assistant.release_talk()
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        by_voice = await assistant.interrupt()
        await assistant.press_talk()
        stops = speakers.events.count(("stop",))
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return by_voice, stops, assistant.speaking

    by_voice, stops, speaking = asyncio.run(run())
    assert by_voice is False
    assert stops == 1
    assert speaking is False


def test_the_hub_can_switch_modes_hold_talk_and_end_the_conversation():
    from talk_modes import MUTED, PUSH_TO_TALK, WAKE

    async def run():
        speakers = Speakers(hold=False)
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        link = arty_voice.HubLink(assistant)
        seen = []
        await link.follow_hub_settings(json.dumps({"listen_mode": "push_to_talk"}))
        seen.append(assistant.mode)
        await link.follow_hub_settings(json.dumps({"talk": True}))
        seen.append(assistant.talk_held)
        await link.follow_hub_settings(json.dumps({"talk": False}))
        seen.append(assistant.talk_held)
        await link.follow_hub_settings(json.dumps({"listen_mode": "shouting"}))
        seen.append(assistant.mode)
        await link.follow_hub_settings(json.dumps({"listen_mode": "muted"}))
        seen.append(assistant.mode)
        await link.follow_hub_settings(json.dumps({"listen_mode": "wake"}))
        assistant.listening_until = time.time() + 30
        await link.follow_hub_settings(json.dumps({"end": True}))
        seen.append((assistant.mode, assistant.listening_until))
        return seen

    assert asyncio.run(run()) == [PUSH_TO_TALK, True, False, PUSH_TO_TALK, MUTED, (WAKE, 0.0)]


def test_the_collector_marks_when_speech_ended_not_when_the_pause_was_long_enough():
    clock = FakeClock(50.0)
    collector = UtteranceCollector(speech=Loudness(), clock=clock)
    whole_frames = WHISPER_RATE // (WHISPER_RATE * FRAME_MS // 1000) * (WHISPER_RATE * FRAME_MS // 1000)
    tone = (numpy.sin(2 * numpy.pi * 220 * numpy.arange(whole_frames) / WHISPER_RATE) * 8000).astype("<i2").tobytes()
    collector.feed(tone)
    silence_frames = 0
    found = []
    while not found:
        clock.now += FRAME_MS / 1000
        silence_frames += 1
        found = collector.feed(bytes(WHISPER_RATE * FRAME_MS // 1000 * 2))
    assert found[0].speech_ended == pytest.approx(clock.now - silence_frames * FRAME_MS / 1000)


def test_stopping_the_listener_in_the_middle_of_an_interruption_really_stops_it(monkeypatch):
    no_playback_latency(monkeypatch)

    async def run():
        speakers = Speakers()
        speakers.stop_gate = asyncio.Event()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, None)
        asked, ask = scripted_brain(assistant, f"{FIRST} {SECOND}")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        stopping = asyncio.create_task(assistant.interrupt())
        await asyncio.sleep(0)
        worker.cancel()
        await asyncio.wait_for(asyncio.gather(worker, return_exceptions=True), 2)
        speakers.stop_gate.set()
        await stopping
        return worker.cancelled()

    assert asyncio.run(run()) is True


def test_a_trailing_and_or_um_leaves_the_thought_unfinished():
    from thought_pause import trails_off
    for text in ("add milk and", "so um", "I was thinking...", "remind me to, uh", "call mum because"):
        assert trails_off(text), text
    for text in ("add milk and eggs", "what time is it", "thanks", ""):
        assert not trails_off(text), text


def voiced(pitch_from, pitch_to, seconds=0.3, steady_seconds=0.9, quiet_seconds=0.8):
    steady = numpy.full(int(steady_seconds * RATE), float(pitch_from))
    glide = numpy.geomspace(pitch_from, pitch_to, int(seconds * RATE))
    pitch = numpy.concatenate((steady, glide))
    phase = 2 * numpy.pi * numpy.cumsum(pitch) / RATE
    voice = sum(numpy.sin(phase * harmonic) / harmonic for harmonic in range(1, 8)) * 0.2
    return to_pcm(numpy.concatenate((voice, numpy.zeros(int(quiet_seconds * RATE)))))


def test_a_voice_that_rises_at_the_end_is_heard_as_rising():
    from thought_pause import pitch_rises
    assert pitch_rises(voiced(120, 190))
    assert not pitch_rises(voiced(190, 120))
    assert not pitch_rises(voiced(150, 150))
    assert not pitch_rises(bytes(RATE * 2))
    assert not pitch_rises(b"")


def test_a_rise_waits_a_little_unless_the_words_already_ask_a_question():
    from thought_pause import ThoughtPause
    pause = ThoughtPause(1.6, 0.8)
    rising = voiced(120, 190)
    assert pause.wait_for("add milk and", b"") == 1.6
    assert pause.wait_for("the meeting is at three", rising) == 0.8
    assert pause.wait_for("is the meeting at three", rising) == 0.0
    assert pause.wait_for("the meeting is at three", voiced(190, 120)) == 0.0


def test_the_thinking_waits_come_from_the_environment_and_bad_values_name_the_setting():
    from thought_pause import ThoughtPause, thought_pause_from_settings
    assert thought_pause_from_settings({}) == ThoughtPause()
    assert thought_pause_from_settings({"VOICE_THOUGHT_WAIT_MS": "0", "VOICE_RISE_WAIT_MS": "0"}) == ThoughtPause(0.0, 0.0)
    with pytest.raises(ValueError, match="VOICE_THOUGHT_WAIT_MS"):
        thought_pause_from_settings({"VOICE_THOUGHT_WAIT_MS": "soon"})
    with pytest.raises(ValueError, match="VOICE_RISE_WAIT_MS"):
        thought_pause_from_settings({"VOICE_RISE_WAIT_MS": "-5"})


OPEN_QUESTIONS = ("What would you like the message to say?",
                  "Before I do that, I need your OK: sending a message to Sam. Shall I go ahead?")


def exit_cases():
    from talk_modes import EXIT_PHRASES
    return [(question, phrase) for question in OPEN_QUESTIONS for phrase in sorted(EXIT_PHRASES)]


@pytest.mark.parametrize("question, phrase", exit_cases())
def test_an_exit_word_after_her_question_never_reaches_the_brain_and_closes_the_question(monkeypatch, question, phrase):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        brain = BrainStops()
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), brain)
        asked, turns = [], []

        async def ask(words):
            asked.append((words, assistant.conversation.history()))
            turns.append(assistant.turn_id)
            yield question if len(asked) == 1 else "The lights are on."

        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty send a message to sam"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        first_chat = assistant.conversation.chat_id
        assistant.hear(said(f"okay {phrase}, thanks"))
        await until(lambda: assistant.conversation.chat_id != first_chat and assistant.turn_task is None)
        after_exit = (len(asked), assistant.conversation.history(), assistant.listening_until)
        assistant.hear(said("hey arty turn on the lights"))
        await until(lambda: len(asked) == 2)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return asked, turns[0], first_chat, after_exit, brain.posted

    asked, asking_turn, first_chat, after_exit, posted = asyncio.run(run())
    assert after_exit == (1, [], 0.0)
    assert asked[1] == ("turn on the lights", [])
    assert posted == [(f"{arty_voice.BRAIN_URL}/chat/turns/{asking_turn}/stop", {"chat_id": first_chat})]


def test_the_hub_end_button_also_closes_her_open_question(monkeypatch):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        brain = BrainStops()
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), brain)
        asked, ask = scripted_brain(assistant, OPEN_QUESTIONS[1])
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty send a message to sam"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        first_chat = assistant.conversation.chat_id
        await arty_voice.HubLink(assistant).follow_hub_settings(json.dumps({"end": True}))
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return first_chat, assistant.conversation, brain.posted

    first_chat, conversation, posted = asyncio.run(run())
    assert conversation.history() == [] and conversation.chat_id != first_chat
    [(url, body)] = posted
    assert url.endswith("/stop") and body == {"chat_id": first_chat}


def test_an_exit_word_after_a_plain_answer_is_not_sent_to_the_brain_and_starts_a_new_chat(monkeypatch):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        asked, ask = scripted_brain(assistant, "It is ten past three.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty what time is it"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        first_chat = assistant.conversation.chat_id
        assistant.hear(said("that's all"))
        await asyncio.sleep(0.2)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return len(asked), first_chat, assistant.conversation

    count, first_chat, conversation = asyncio.run(run())
    assert count == 1
    assert conversation.history() == [] and conversation.chat_id != first_chat


def test_interrupting_a_short_reply_stops_no_older_brain_turn_and_counts_only_that_reply(monkeypatch):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        speakers = Speakers(hold=False)
        brain = BrainStops()
        assistant = arty_voice.Assistant(FakeSenses(), speakers, brain)
        asked, ask = scripted_brain(assistant, FIRST)
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty book a table"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        speakers.hold = True
        speakers.play_started.clear()
        assistant.hear(said("hey arty"))
        await asyncio.wait_for(speakers.play_started.wait(), 2)
        await asyncio.sleep(0.3)
        await assistant.interrupt()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return brain.posted, assistant.heard_at_stop.text

    posted, heard = asyncio.run(run())
    assert posted == []
    assert FIRST not in heard and "Sure" not in heard


def contour(pitches, seconds_each, quiet_seconds=0.8):
    pitch = numpy.concatenate([numpy.geomspace(start, end, int(seconds * RATE))
                               for (start, end), seconds in zip(pitches, seconds_each)])
    phase = 2 * numpy.pi * numpy.cumsum(pitch) / RATE
    voice = sum(numpy.sin(phase * harmonic) / harmonic for harmonic in range(1, 8)) * 0.2
    return to_pcm(numpy.concatenate((voice, numpy.zeros(int(quiet_seconds * RATE)))))


def test_plain_commands_on_clean_contours_do_not_wait():
    from thought_pause import ThoughtPause
    pause = ThoughtPause(1.6, 0.8)
    plain = {
        "falling at the end": contour([(140, 150), (150, 110)], [0.8, 0.5]),
        "level": contour([(130, 130)], [1.2]),
        "rise in the middle then fall": contour([(120, 170), (170, 115)], [0.6, 0.6]),
        "rise then a level last syllable": contour([(120, 170), (170, 168)], [0.6, 0.4]),
    }
    for name, audio in plain.items():
        assert pause.wait_for("turn on the kitchen lights", audio) == 0.0, name


@pytest.mark.parametrize("seconds", [1.0, 1.2, 1.6, 2.0, 3.0, 4.0])
def test_made_up_speech_almost_never_counts_as_a_rising_voice_whatever_its_length(seconds):
    from thought_pause import pitch_rises
    risen = sum(pitch_rises(to_pcm(numpy.concatenate((synthetic_speech(seconds, seed) * 0.3, numpy.zeros(RATE // 2)))))
                for seed in range(100))
    assert risen <= 10


def test_a_question_that_ends_in_a_small_word_is_not_a_thought_left_hanging():
    from thought_pause import ThoughtPause, trails_off
    for question in ("What is this for?", "what is this for", "who is it from", "what are you looking at"):
        assert not trails_off(question), question
    pause = ThoughtPause(1.6, 0.8)
    assert pause.wait_for("What is this for?", voiced(120, 190)) == 0.0
    assert pause.wait_for("the meeting is at three, right?", voiced(120, 190)) == 0.0
    assert pause.wait_for("the meeting is at three right", voiced(120, 190)) == 0.0
    assert pause.wait_for("what is the weather and", b"") == 1.6


def test_the_headset_assistant_uses_the_same_waits_and_timings_as_the_room():
    import headset
    from thought_pause import ThoughtPause
    from voice_metrics import VoiceTimings

    senses = FakeSenses()
    senses.thought_pause = ThoughtPause(0.4, 0.0)
    senses.timings = VoiceTimings()
    senses.chosen_voice = None
    session = headset.HeadsetSession(senses, None, types.SimpleNamespace(closed=True))
    assert session.assistant.thought is senses.thought_pause
    assert session.assistant.timings is senses.timings


class ClosingMic:

    def __init__(self, messages):
        self.messages = messages

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False

    def __aiter__(self):
        return self.read()

    async def read(self):
        for message in self.messages:
            yield message


class MicHttp:

    def __init__(self, messages):
        self.messages = messages

    def ws_connect(self, url, **options):
        return ClosingMic(self.messages)


def test_push_to_talk_is_let_go_when_the_hub_connection_drops():
    from talk_modes import PUSH_TO_TALK
    text = arty_voice.aiohttp.WSMsgType.TEXT
    messages = [types.SimpleNamespace(type=text, data=json.dumps({"listen_mode": PUSH_TO_TALK})),
                types.SimpleNamespace(type=text, data=json.dumps({"talk": True}))]

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), MicHttp(messages))
        await arty_voice.HubLink(assistant).listen()
        return assistant.mode, assistant.talk_held

    assert asyncio.run(run()) == (PUSH_TO_TALK, False)


def hub_module(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub"))
    import voice_hub
    monkeypatch.setattr(voice_hub, "DATA_DIR", str(tmp_path))
    return voice_hub


class MicSocket:

    def __init__(self):
        self.sent = []
        self.closed = False

    async def send_json(self, message):
        self.sent.append(message)
        self.closed = True

    async def send_bytes(self, data):
        return None


def test_the_hub_keeps_mute_across_a_restart_and_sends_the_mode_when_the_assistant_connects(tmp_path, monkeypatch):
    voice_hub = hub_module(tmp_path, monkeypatch)
    assert voice_hub.ListenModeSwitch(set()).mode == "wake"

    async def run():
        listening = MicSocket()
        await voice_hub.ListenModeSwitch({listening}).set("muted", "the website")
        restarted = voice_hub.ListenModeSwitch(set())
        connecting = MicSocket()
        await voice_hub.forward_mic(connecting, asyncio.Queue(), True, restarted.mode)
        return listening.sent, restarted.mode, connecting.sent

    pushed, mode_after_restart, first_message = asyncio.run(run())
    assert pushed == [{"listen_mode": "muted"}]
    assert mode_after_restart == "muted"
    assert first_message[0]["listen_mode"] == "muted" and first_message[0]["wake_enabled"] is True


def test_the_hub_refuses_an_unknown_listening_mode_and_ignores_a_broken_file(tmp_path, monkeypatch):
    voice_hub = hub_module(tmp_path, monkeypatch)
    switch = voice_hub.ListenModeSwitch(set())
    with pytest.raises(ValueError, match="listening mode"):
        asyncio.run(switch.set("shouting", "the website"))
    (tmp_path / "listen_mode.json").write_text('{"mode": "shouting"}')
    assert switch.mode == "wake"
    (tmp_path / "listen_mode.json").write_text("not json")
    assert switch.mode == "wake"


def test_a_muted_assistant_is_still_muted_after_the_hub_link_comes_back():
    from talk_modes import MUTED
    text = arty_voice.aiohttp.WSMsgType.TEXT
    first = types.SimpleNamespace(type=text, data=json.dumps({"format": "s16le", "rate": 16000, "channels": 1,
                                                              "wake_enabled": True, "listen_mode": MUTED}))

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), MicHttp([first]))
        await arty_voice.HubLink(assistant).listen()
        return assistant.mode

    assert asyncio.run(run()) == MUTED


@pytest.mark.parametrize("ending", ["never mind", "that's all, thanks", "hey arty forget it", "goodbye"])
def test_an_exit_word_after_a_thinking_pause_drops_the_whole_request(monkeypatch, ending):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        brain = BrainStops()
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), brain)
        asked, ask = scripted_brain(assistant, OPEN_QUESTIONS[0], "The lights are on.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty send a message to sam"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        first_chat = assistant.conversation.chat_id
        assistant.hear(said("tell him I'm late and"))
        await asyncio.sleep(0.1)
        assistant.hear(said(ending))
        await until(lambda: assistant.conversation.chat_id != first_chat and assistant.turn_task is None)
        after_exit = (len(asked), assistant.conversation.history(), assistant.listening_until)
        assistant.hear(said("hey arty turn on the lights"))
        await until(lambda: len(asked) == 2)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return asked, after_exit, brain.posted

    asked, after_exit, posted = asyncio.run(run())
    assert after_exit == (1, [], 0.0)
    assert asked[1] == ("turn on the lights", [])
    [(url, body)] = posted
    assert url.endswith("/stop") and "heard" not in body


@pytest.mark.parametrize("hushing", ["shh", "shush", "hush", "shh, thanks"])
def test_hushing_her_in_the_follow_up_window_ends_the_conversation(monkeypatch, hushing):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        asked, ask = scripted_brain(assistant, "It is ten past three.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty what time is it"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        first_chat = assistant.conversation.chat_id
        listening_before = assistant.listening_until > time.time()
        assistant.hear(said(hushing))
        await until(lambda: assistant.conversation.chat_id != first_chat)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return listening_before, assistant.listening_until, len(asked)

    assert asyncio.run(run()) == (True, 0.0, 1)


def test_plain_filler_in_the_follow_up_window_is_still_ignored(monkeypatch):
    no_playback_latency(monkeypatch)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def run():
        assistant = arty_voice.Assistant(FakeSenses(), Speakers(hold=False), None)
        asked, ask = scripted_brain(assistant, "It is ten past three.")
        monkeypatch.setattr(assistant, "ask_brain", ask)
        worker = asyncio.create_task(assistant.handle_utterances())
        assistant.hear(said("hey arty what time is it"))
        await until(lambda: len(asked) == 1 and assistant.turn_task is None)
        first_chat = assistant.conversation.chat_id
        assistant.hear(said("hmm"))
        await asyncio.sleep(0.2)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        return assistant.conversation.chat_id == first_chat, assistant.listening_until > time.time(), len(asked)

    assert asyncio.run(run()) == (True, True, 1)


@pytest.mark.parametrize("start, end, seconds", [(130, 185, 0.5), (110, 155, 0.5), (200, 280, 0.5), (130, 175, 0.4)])
def test_a_slow_or_small_rise_at_the_end_still_counts(start, end, seconds):
    from thought_pause import pitch_rises
    assert pitch_rises(contour([(start, start), (start, end)], [0.8, seconds]))
