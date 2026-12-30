import asyncio
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import numpy
import pytest

import arty_voice
import listening
from barge_in import FRAME_BYTES as BARGE_FRAME_BYTES, BargeIn, BargeInDetector, BargeInSettings
from listening import FRAME_BYTES, UtteranceCollector, Utterance
from live_text import LiveTranscript
from overlap import GO_ON, OVERLAPPED_YES, STOP, UNDECIDED, Overlap, judge, limit_frames_from
from thought_pause import ThoughtPause, finished_question, stops_mid_way, thought_pause_from_settings
from turn_end import load_listening
from turn_sim import measure

LOUD = b"\x10\x20" * (FRAME_BYTES // 2)
QUIET = bytes(FRAME_BYTES)
QUESTION_SPEECH_FRAMES = 30


class LoudSpeech:

    def is_speech(self, frame):
        return any(frame)


class ScriptedLive:

    def __init__(self, words=""):
        self.words = words
        self.added = 0
        self.cancelled = False
        self.broken = False

    def add(self, audio):
        self.added += 1

    def look(self):
        return 1

    def seen(self, ticket):
        return self.words

    def failed(self):
        return self.broken

    def cancel(self):
        self.cancelled = True

    def finish(self):
        return self.words


class SlowLive(ScriptedLive):

    def __init__(self, words=""):
        super().__init__(words)
        self.ready = False
        self.looks = 0

    def look(self):
        self.looks += 1
        return self.looks

    def seen(self, ticket):
        return self.words if self.ready else None


class ScriptedEar:

    def __init__(self, words=""):
        self.live = ScriptedLive(words)

    def start(self):
        return self.live


def collector_hearing(words, question_frames):
    return UtteranceCollector(speech=LoudSpeech(), live=ScriptedEar(words), question_frames=question_frames)


def quiet_frames_until_the_turn_ends(collector):
    collector.feed(LOUD * QUESTION_SPEECH_FRAMES)
    for count in range(1, 60):
        if collector.feed(QUIET):
            return count
    return None


@pytest.mark.parametrize("text", [
    "And then I", "I was going to say we", "My number is 07700", "The code is four two seven", "I need eggs, milk",
    "Add apples, pears"])
def test_a_sentence_that_is_plainly_unfinished_waits_longer_only_when_asked_for(text):
    assert ThoughtPause(rise_seconds=0, words=True).wait_for(text, b"") > 0
    assert ThoughtPause(rise_seconds=0).wait_for(text, b"") == 0


@pytest.mark.parametrize("text", [
    "Set a timer for ten minutes.", "I need eggs, milk and bread.", "Turn the volume down.", "What is this for?",
    "Who am I?", "What is 07700 900 123?", "Add milk to the shopping list.", "It is twenty five past."])
def test_a_finished_sentence_is_not_held_back(text):
    assert not stops_mid_way(text)


def test_only_a_marked_question_counts_as_finished():
    assert finished_question("What time is it?")
    assert not finished_question("What time is it")
    assert not finished_question("When I get home")


@pytest.mark.parametrize("text", [
    "Can you remind me to?", "Could you tell Sam that?", "Will you find the?", "Can you turn on?", "What time is?",
    "Do you know if?", "How do I?", "Did we buy a?", "Where can I go with?", "What is this for?"])
def test_a_question_mark_on_a_question_that_may_go_on_does_not_shorten_the_pause(text):
    assert not finished_question(text)
    assert quiet_frames_until_the_turn_ends(collector_hearing(text, 10)) == 27


class ScriptedJudge:

    def __init__(self, finished_from):
        self.finished_from = finished_from
        self.silences = []

    def finished(self, audio):
        self.silences.append((len(audio) - len(audio.rstrip(b"\x00"))) // FRAME_BYTES)
        return self.silences[-1] >= self.finished_from


@pytest.mark.parametrize("question_frames, finished_from, ends_after, silences", [
    (10, 99, 53, [10, 20, 30, 40, 50]), (10, 20, 20, [10, 20]), (5, 20, 20, [5, 10, 20]), (5, 5, 5, [5])])
def test_a_question_the_judge_calls_unfinished_keeps_the_longer_pause(question_frames, finished_from, ends_after,
                                                                      silences):
    judge = ScriptedJudge(finished_from)
    collector = UtteranceCollector(speech=LoudSpeech(), turn=judge, live=ScriptedEar("What time does the train?"),
                                   question_frames=question_frames)
    assert quiet_frames_until_the_turn_ends(collector) == ends_after
    assert judge.silences == silences


def test_an_unfinished_verdict_does_not_outlive_the_pause_it_was_about():
    judge = ScriptedJudge(99)
    collector = UtteranceCollector(speech=LoudSpeech(), turn=judge, live=ScriptedEar("What time is it?"),
                                   question_frames=5)
    collector.feed(LOUD * QUESTION_SPEECH_FRAMES + QUIET * 6)
    judge.finished_from = 5
    assert quiet_frames_until_the_turn_ends(collector) == 5


def test_a_judge_that_fails_leaves_the_words_to_end_a_question():
    class BrokenJudge:

        def finished(self, audio):
            raise RuntimeError("no model")

    collector = UtteranceCollector(speech=LoudSpeech(), turn=BrokenJudge(), live=ScriptedEar("What time is it?"),
                                   question_frames=10)
    assert quiet_frames_until_the_turn_ends(collector) <= 11


@pytest.mark.parametrize("text", [
    "It is.", "Yes, it is.", "I know where she is.", "We're going.", "So do I.", "Neither am I.",
    "Set an alarm for seven forty five.", "Set an alarm for seven forty-five", "Wake me at six oh five.",
    "It's nine twenty two.", "Remind me at seven forty five pm."])
def test_a_finished_short_sentence_ends_at_the_usual_pause(text):
    assert ThoughtPause(rise_seconds=0, words=True).wait_for(text, b"") == 0


@pytest.mark.parametrize("text", [
    "And then I.", "I was wondering if we.", "The meeting is", "I'm going", "My number is 07700.",
    "The code is seven forty five.", "Write down seven forty five", "Write down oh one six.", "I need eggs, milk.",
    "My number for work is at seven forty five nine"])
def test_a_full_stop_or_a_clock_time_does_not_hide_a_thought_that_goes_on(text):
    assert ThoughtPause(rise_seconds=0, words=True).wait_for(text, b"") > 0


def test_a_very_short_sound_is_not_a_whole_question():
    collector = collector_hearing("What time is it?", 10)
    collector.feed(LOUD * 5)
    for _frame in range(20):
        assert collector.feed(QUIET) == []
    assert collector.is_collecting()


def test_the_turn_words_switch_is_off_unless_asked_for():
    assert not thought_pause_from_settings({}).words
    assert thought_pause_from_settings({"VOICE_TURN_WORDS": "on"}).words
    assert load_listening({"VOICE_TURN_END": "silence", "VOICE_VAD": "webrtc",
                           "COMMAND_ENGINE": "whisper"}).question_frames == 0
    with pytest.raises(ValueError):
        thought_pause_from_settings({"VOICE_TURN_WORDS": "maybe"})


def test_a_finished_question_ends_the_turn_sooner():
    assert quiet_frames_until_the_turn_ends(collector_hearing("What time is it?", 10)) == 10


def test_without_the_setting_or_the_words_the_old_pause_stays():
    assert quiet_frames_until_the_turn_ends(collector_hearing("What time is it?", 0)) == 27
    assert quiet_frames_until_the_turn_ends(collector_hearing(None, 10)) == 27
    assert quiet_frames_until_the_turn_ends(collector_hearing("Turn it off.", 10)) == 27


def test_after_cutting_in_a_question_does_not_shorten_the_longer_pause():
    collector = collector_hearing("What time is it?", 10)
    collector.wait_longer_before_judging(30)
    assert quiet_frames_until_the_turn_ends(collector) == 27


class LookingStream:

    def __init__(self):
        self.samples = 0

    def start(self):
        return None

    def add_audio(self, audio, rate):
        self.samples += len(audio)

    def update_transcription(self):
        return types.SimpleNamespace(lines=[types.SimpleNamespace(text=f"heard {self.samples}")])

    def stop(self):
        return self.update_transcription()

    def close(self):
        return None


def test_a_look_reads_the_words_so_far_without_ending_the_transcript():
    async def run():
        live = LiveTranscript(LookingStream, threading.Lock())
        live.add(QUIET)
        ticket = live.look()
        for _attempt in range(200):
            if live.seen(ticket) is not None:
                break
            await asyncio.sleep(0.01)
        live.add(QUIET)
        return live.seen(ticket), live.seen(ticket + 1), live.finish(), live.failed()

    assert asyncio.run(run()) == ("heard 480", None, "heard 960", False)


class HeldStream(LookingStream):

    def __init__(self):
        super().__init__()
        self.looking = threading.Event()
        self.go_on = threading.Event()
        self.passes = 0
        self.closed = threading.Event()

    def update_transcription(self):
        self.passes += 1
        self.looking.set()
        self.go_on.wait(5)
        return super().update_transcription()

    def stop(self):
        return LookingStream.update_transcription(self)

    def close(self):
        self.closed.set()


def live_with_one_look_running():
    stream = HeldStream()
    live = LiveTranscript(lambda: stream, threading.Lock())
    live.add(QUIET)
    live.look()
    assert stream.looking.wait(5)
    return stream, live


def test_a_newer_look_replaces_the_ones_still_waiting():
    stream, live = live_with_one_look_running()
    for _pause in range(20):
        live.add(QUIET)
        ticket = live.look()
    stream.go_on.set()
    for _attempt in range(500):
        if live.seen(ticket) is not None:
            break
        time.sleep(0.01)
    assert (live.seen(ticket), stream.passes) == ("heard 10080", 2)
    live.cancel()


def test_the_final_text_skips_the_look_that_is_still_waiting():
    stream, live = live_with_one_look_running()
    live.look()
    threading.Timer(0.1, stream.go_on.set).start()
    assert live.finish(5) == "heard 480"
    assert stream.passes == 1


def test_cancelling_ends_the_transcript_without_the_waiting_look():
    stream, live = live_with_one_look_running()
    live.look()
    live.cancel()
    stream.go_on.set()
    assert stream.closed.wait(5)
    assert stream.passes == 1


@pytest.mark.parametrize("text, quiet, overdue, asked, expected", [
    ("mm-hm", True, False, False, GO_ON),
    ("yeah", True, False, False, GO_ON),
    ("right, okay", True, False, False, GO_ON),
    ("ha ha", True, False, False, GO_ON),
    ("", True, False, False, STOP),
    ("", True, False, True, STOP),
    ("5", True, False, False, STOP),
    ("yeah 5", True, False, False, STOP),
    ("I see", True, False, False, GO_ON),
    ("yeah", False, False, False, UNDECIDED),
    ("yeah", False, True, False, STOP),
    ("yeah", False, True, True, STOP),
    ("yeah okay right", False, False, False, UNDECIDED),
    ("yes yes please", False, False, True, UNDECIDED),
    ("oh really", True, False, False, GO_ON),
    ("lovely", True, False, False, GO_ON),
    ("aye", True, False, False, GO_ON),
    ("aye", True, False, True, OVERLAPPED_YES),
    ("yes please", True, False, True, OVERLAPPED_YES),
    ("yes please", True, False, False, STOP),
    ("no no", True, False, True, STOP),
    ("stop", False, False, False, STOP),
    ("wait", False, False, False, STOP),
    ("no", False, False, False, STOP),
    ("hang on", False, False, False, STOP),
    ("could you play", False, False, False, STOP),
    ("louder", True, False, False, STOP),
    ("louder", False, False, False, UNDECIDED),
    ("", False, True, False, STOP),
    (None, False, False, False, UNDECIDED),
    (None, False, True, False, STOP),
    ("louder", False, True, False, STOP),
    ("yeah", True, False, True, OVERLAPPED_YES),
    ("no thanks", True, False, True, STOP),
    ("no stop", True, False, True, STOP),
    ("mm-hm", True, False, True, GO_ON),
    ("uh uh", False, False, False, STOP),
    ("uh-uh.", True, False, True, STOP),
    ("nuh uh", True, False, False, STOP),
    ("uh huh", True, False, False, GO_ON),
    ("uh, uh huh", True, False, False, GO_ON)])
def test_listening_noises_and_real_interruptions(text, quiet, overdue, asked, expected):
    assert judge(text, quiet, overdue, asked) == expected


def test_the_overlap_switch_is_off_unless_asked_for():
    assert limit_frames_from({}) is None
    assert limit_frames_from({"VOICE_BACKCHANNEL": "on"}) == 50
    with pytest.raises(ValueError):
        limit_frames_from({"VOICE_BACKCHANNEL": "on", "VOICE_BACKCHANNEL_MS": "100"})


def overlap_after(words, loud_frames, quiet_frames):
    overlap = Overlap(ScriptedLive(words), LOUD, "Here is the forecast.", 50)
    for frame, voiced in [(LOUD, True)] * loud_frames + [(QUIET, False)] * quiet_frames:
        overlap.hear(frame, voiced)
    return overlap


def test_an_overlap_is_judged_from_the_words_and_the_quiet_after_them():
    assert overlap_after("mm-hm", 5, 9).verdict == UNDECIDED
    assert overlap_after("mm-hm", 5, 10).verdict == GO_ON
    assert overlap_after("stop", 1, 0).verdict == STOP


def test_talking_on_after_a_listening_noise_is_judged_on_the_new_words():
    overlap = Overlap(SlowLive("yeah"), LOUD, "Here is the forecast.", 50)
    for frame, voiced in [(QUIET, False)] * 10 + [(LOUD, True)]:
        overlap.hear(frame, voiced)
    overlap.live.ready = True
    overlap.hear(QUIET, False)
    assert overlap.verdict == UNDECIDED


def test_a_word_that_never_becomes_clear_stops_arty_at_the_limit():
    assert overlap_after("yeah", 49, 0).verdict == UNDECIDED
    assert overlap_after("yeah", 50, 0).verdict == STOP


def test_an_overlap_has_one_look_out_at_a_time_while_you_talk():
    live = SlowLive("yeah")
    overlap = Overlap(live, LOUD, "Here is the forecast.", 50)
    for _frame in range(40):
        overlap.hear(LOUD, True)
    assert live.looks == 1


def test_an_overlap_looks_again_every_eighth_frame_once_the_last_look_is_answered():
    live = SlowLive("yeah")
    live.ready = True
    overlap = Overlap(live, LOUD, "Here is the forecast.", 50)
    for _frame in range(40):
        overlap.hear(LOUD, True)
    assert live.looks == 1 + 40 // 8


def test_an_overlap_looks_once_in_a_quiet_moment():
    live = SlowLive("yeah")
    overlap = Overlap(live, LOUD, "Here is the forecast.", 50)
    for _frame in range(14):
        overlap.hear(QUIET, False)
    assert live.looks == 2


@pytest.mark.parametrize("words", [None, ""])
@pytest.mark.parametrize("quiet_frames", [0, 9])
def test_a_short_burst_the_recogniser_cannot_read_stops_arty_without_waiting_for_the_limit(words, quiet_frames):
    assert overlap_after(words, 14 - quiet_frames, quiet_frames).verdict == UNDECIDED
    assert overlap_after(words, 15 - quiet_frames, quiet_frames).verdict == STOP


def test_a_listening_noise_the_recogniser_reads_in_time_is_not_stopped_by_the_burst_rule():
    assert overlap_after("mm-hm", 20, 0).verdict == UNDECIDED


def test_a_broken_transcript_stops_arty_as_before():
    overlap = Overlap(ScriptedLive("mm"), LOUD, "", 50)
    overlap.live.broken = True
    overlap.hear(LOUD, True)
    assert overlap.verdict == STOP


class Silent:

    async def state(self, name, text="", seconds=0):
        return None


def rest_of_the_thought(monkeypatch, words):
    async def run():
        assistant = arty_voice.Assistant(types.SimpleNamespace(), Silent(), None,
                                         thought=ThoughtPause(word_seconds=0.05, rise_seconds=0, words=words))
        collecting = [True]
        assistant.still_talking = lambda: collecting[0]

        async def finish_talking():
            await asyncio.sleep(0.3)
            assistant.hear(Utterance(b"rest"))
            collecting[0] = False

        async def command_text(utterance):
            return "went home."

        monkeypatch.setattr(assistant, "command_text", command_text)
        talking = asyncio.create_task(finish_talking())
        command = await assistant.finish_thought("and then", b"")
        await talking
        return command

    return asyncio.run(run())


def test_the_rest_of_a_thought_still_being_said_is_waited_for(monkeypatch):
    assert rest_of_the_thought(monkeypatch, True) == "and then went home."
    assert rest_of_the_thought(monkeypatch, False) == "and then"


@pytest.mark.parametrize("still_talking, waiting, spoken", [(True, False, []), (False, True, []), (False, False, ["Yes?"])])
def test_the_bare_name_is_not_answered_over_a_question_that_has_already_begun(monkeypatch, still_talking, waiting, spoken):
    async def run():
        assistant = arty_voice.Assistant(types.SimpleNamespace(), Silent(), None)
        assistant.still_talking = lambda: still_talking
        if waiting:
            assistant.hear(Utterance(b"what time is it"))
        said = []

        async def say_all(texts, follow_up=False):
            said.extend(texts)

        monkeypatch.setattr(assistant, "say_all", say_all)
        await assistant.carry_out("")
        return said, assistant.listening_until > time.time()

    assert asyncio.run(run()) == (spoken, True)


def assistant_that_waits_for_the_rest():
    return arty_voice.Assistant(types.SimpleNamespace(), Silent(), None,
                                thought=ThoughtPause(word_seconds=0.05, rise_seconds=0, words=True))


def test_a_microphone_that_stops_in_the_middle_of_a_word_does_not_hold_the_answer(monkeypatch):
    monkeypatch.setattr(listening, "LOST_SOUND_SECONDS", 0.2, raising=False)

    async def run():
        assistant = assistant_that_waits_for_the_rest()
        collector = collector_hearing("", 0)
        assistant.still_talking = collector.is_collecting
        collector.feed(LOUD * 5)
        began = collector.is_collecting()
        return began, await asyncio.wait_for(assistant.finish_thought("and then", b""), 2)

    assert asyncio.run(run()) == (True, "and then")


def test_silence_counts_as_sound_that_still_arrives():
    now = [100.0]
    collector = UtteranceCollector(speech=LoudSpeech(), clock=lambda: now[0])
    collector.feed(LOUD * 5)
    for _frame in range(20):
        now[0] += 0.5
        collector.feed(QUIET)
        assert collector.is_collecting()
    now[0] += listening.LOST_SOUND_SECONDS
    assert not collector.is_collecting()


def test_a_request_that_ends_as_the_wait_runs_out_is_still_taken():
    async def run():
        assistant = assistant_that_waits_for_the_rest()

        def ends_now():
            assistant.hear(Utterance(b"rest"))
            return False

        assistant.still_talking = ends_now
        return await assistant.utterance_being_said()

    assert asyncio.run(run()) == b"rest"


def test_sound_taken_over_does_not_follow_on_from_what_was_there_before():
    collector = collector_hearing("", 0)
    collector.feed(LOUD * 8)
    collector.take_overlapped(LOUD * 5)
    assert b"".join(collector.frames) == LOUD * 5


def detector_that_found_speech():
    detector = BargeInDetector(BargeInSettings(), LoudSpeech())
    detector.keeps_playing = True
    noise = numpy.random.default_rng(1).integers(-200, 200, 480, dtype=numpy.int16)
    loud = numpy.random.default_rng(2).integers(-12000, 12000, 480, dtype=numpy.int16).tobytes()
    for _frame in range(40):
        detector.feed(noise.tobytes())
    detector._playing_frames, detector._idle_frames = 10 ** 6, 0
    for frames_before in range(20):
        if detector.feed(loud + loud[:100]):
            return detector, loud, 100 * (frames_before + 1)
    raise AssertionError("no speech was found")


def test_the_sound_after_the_frame_that_was_found_is_kept_for_the_listener():
    detector, loud, waiting = detector_that_found_speech()
    heard = []
    detector.listener = lambda frame, voiced: heard.append(frame)
    detector.feed(loud[waiting:])
    assert (len(detector._pcm_rest), len(heard)) == (0, 1)


def test_one_more_loud_frame_after_a_listening_noise_does_not_count_as_new_speech():
    detector, loud, waiting = detector_that_found_speech()
    assert detector.feed(loud[waiting:]) is None
    assert detector.feed(loud) is None


def test_the_real_detector_keeps_cancelling_the_echo_while_it_listens_on():
    detector = BargeInDetector(BargeInSettings(), LoudSpeech())
    detector.keeps_playing = True
    heard = []
    noise = numpy.random.default_rng(1).integers(-200, 200, 480, dtype=numpy.int16)
    loud = numpy.random.default_rng(2).integers(-12000, 12000, 480, dtype=numpy.int16)
    detector._playing_frames = 10 ** 6
    for _frame in range(40):
        detector.feed(noise.tobytes())
    detector._playing_frames, detector._idle_frames = 10 ** 6, 0
    detector._pending = numpy.zeros(BARGE_FRAME_BYTES * 100)
    found = None
    for _frame in range(20):
        found = found or detector.feed(loud.tobytes())
        if found:
            break
    assert found
    assert len(detector._pending) > 0
    detector.listener = lambda frame, voiced: heard.append(voiced)
    for _frame in range(5):
        assert detector.feed(loud.tobytes()) is None
    assert heard == [True] * 5


def test_the_made_up_transcripts_are_cut_into_less_often():
    before = measure(ThoughtPause(), 0)
    after = measure(ThoughtPause(words=True), 10)
    assert before["cases"] == 60
    assert after["cut_ins"] * 2 < before["cut_ins"]
    assert after["finished_wait"] < before["finished_wait"]
