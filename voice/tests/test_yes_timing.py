import asyncio
import itertools
import types
from collections import deque

import numpy
import pytest

from test_talking_over import APPROVAL, CLEAR_YES, LOUD, QUIET, Room, Senses, until

import arty_voice
import headset
from barge_in import BargeIn
from listening import FRAME_BYTES, FRAME_MS, PAUSE_FRAMES, RUNS_ON_FRAMES, START_FRAMES, UtteranceCollector
from overlap import GO_ON, OVERLAPPED_YES, YES_WORDS, is_a_yes, judge

ECHO_GUARD_SECONDS = 0.6
LOOK_SECONDS = 0.12
BARGE_FRAMES = 6
PREROLL_FRAMES = 15
WORD_MS = 300
LEAD_MS = 300
SETTLE_MS = 1800
TASK_TURNS = 25
CLEAR_AFTER_MS = 1200
VOCABULARY = ("yes", "yeah", "okay", "mm", "volume down", "pay sam", "arty off")
LEVEL_STEP = 1000
SPOKEN_APPROVAL = ["paying 500 pounds to Sam"]
SETTINGS = [pytest.param(backchannel, eager, id=f"backchannel {backchannel}, eager judge {eager}")
            for backchannel, eager in itertools.product((True, False), repeat=2)]
YES_STARTS = (-900, -600, -420, -300, -210, -120, -60, -30, 0, 60, 150, 300, 450, 570)
NOISE_GAPS = (300, 330, 360, 600)
YES_STARTS_AFTER_A_NOISE = (-600, -300, -90, 30, 210)


def after_a_noise(noise, gap, yes_at):
    return (noise, yes_at - gap - WORD_MS), ("yes", yes_at)


SCRIPTS = [
    *((("yes", start),) for start in YES_STARTS),
    *(after_a_noise("mm", gap, start) for gap in NOISE_GAPS for start in YES_STARTS_AFTER_A_NOISE),
    (("yeah", -900), ("yes", -240)),
    (("yeah", -600), ("yes", 60)),
    (("okay", -1200), ("mm", -600), ("yes", 30)),
    (("mm", -1260), ("mm", -630), ("yes", -30)),
    (("mm", -330), ("okay", 0), ("yes", 330)),
]


def frame_saying(word):
    return numpy.full(FRAME_BYTES // 2, (VOCABULARY.index(word) + 1) * LEVEL_STEP, dtype=numpy.int16).tobytes()


def words_in(audio):
    levels = numpy.frombuffer(bytes(audio), dtype=numpy.int16)[::FRAME_BYTES // 2]
    return " ".join(VOCABULARY[level // LEVEL_STEP - 1] for level, _run in itertools.groupby(levels) if level)


class Clock:

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def monotonic(self):
        return self.now


class TimedLive:

    def __init__(self, clock):
        self.clock = clock
        self.audio = b""
        self.looks = []

    def add(self, audio):
        self.audio += audio

    def look(self):
        self.looks.append((self.clock.now + LOOK_SECONDS, words_in(self.audio)))
        return len(self.looks)

    def seen(self, ticket):
        ready = [words for at, words in self.looks[ticket - 1:] if at <= self.clock.now]
        return ready[-1] if ready else None

    def failed(self):
        return False

    def finish(self):
        return words_in(self.audio)

    def cancel(self):
        return None


class ScoredBarge:

    def __init__(self):
        self.keeps_playing = False
        self.pause_frames = PAUSE_FRAMES
        self.echo_delay_ms = 0.0
        self.reset_turn()

    def feed(self, frame):
        self.preroll.append(frame)
        if self.listener is not None:
            self.listener(frame, any(frame))
            return None
        self.score = self.score + 1 if any(frame) else max(0, self.score - 0.5)
        if self.score < BARGE_FRAMES:
            return None
        self.score = 0
        return BargeIn(b"".join(self.preroll), len(self.preroll))

    def reset_turn(self):
        self.listener = None
        self.score = 0
        self.preroll = deque(maxlen=PREROLL_FRAMES)

    def play(self, wav):
        return None


class EagerJudge:

    def finished(self, audio):
        return True


class TimedSenses(Senses):

    def __init__(self, ear, eager, clock):
        super().__init__(ear)
        self.clock = clock
        self.turn = EagerJudge() if eager else None

    def new_collector(self):
        return UtteranceCollector(speech=Loudness(), turn=self.turn, live=self.ear, clock=self.clock)

    def transcribe(self, model, audio, beam_size, primer=None, with_names=True):
        return words_in(audio)


class Loudness:

    def is_speech(self, frame):
        return any(frame)


async def let_the_tasks_run():
    for _turn in range(TASK_TURNS):
        await asyncio.sleep(0)


async def run_in_the_loop(job, *details):
    return job(*details)


class TimedRoom(Room):

    def __init__(self, monkeypatch, backchannel, eager, barges=True):
        super().__init__(monkeypatch, backchannel)
        self.sim = Clock()
        monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", ECHO_GUARD_SECONDS)
        monkeypatch.setattr(arty_voice, "time", self.sim)
        monkeypatch.setattr(asyncio, "to_thread", run_in_the_loop)
        self.ear = types.SimpleNamespace(start=lambda: TimedLive(self.sim))
        self.assistant = arty_voice.Assistant(TimedSenses(self.ear, eager, self.sim.monotonic), self.speakers, self.network,
                                              barge=ScoredBarge() if barges else None, live=self.ear)
        self.assistant.cue_seconds = None
        self.link = arty_voice.HubLink(self.assistant)

    async def asks_for_approval(self):
        self.assistant.conversation.remember("pay sam", APPROVAL)
        self.network.replies = [APPROVAL]
        self.assistant.listening_until = self.sim.now + 60
        for frame in [frame_saying("pay sam")] * 15 + [QUIET] * 40:
            await self.frame(frame)
        await until(lambda: bool(self.speakers.said))
        await self.reach_the_last_sentence(APPROVAL)

    async def asks_whether_to_stop_listening(self):
        for frame in [frame_saying("arty off")] * 15 + [QUIET] * 40:
            await self.frame(frame)
        await until(lambda: self.speakers.said == [arty_voice.SHALL_I_STOP_LISTENING])

    async def frame(self, frame):
        self.sim.now += FRAME_MS / 1000
        self.microphone(frame)
        await let_the_tasks_run()

    async def play_out(self, script, ends_at=0):
        first = min(start for _word, start in script)
        last = max(start for _word, start in script)
        for now in range(min(first, ends_at) - LEAD_MS, max(last, ends_at) + SETTLE_MS, FRAME_MS):
            if now >= ends_at and not self.speakers.plays_through:
                self.speakers.plays_through = True
                self.speakers.finish_sentence.set()
                await let_the_tasks_run()
            said = [word for word, start in script if start <= now < start + WORD_MS]
            await self.frame(frame_saying(said[0]) if said else QUIET)
        await asyncio.sleep(0.08)

    def times_asked_again(self):
        sent_back = [request for request in self.network.requests[1:]
                     if YES_WORDS.intersection(request[-1]["content"].split())]
        return self.speakers.said.count(CLEAR_YES) + len(sent_back)


def in_timed_room(monkeypatch, steps, *settings):
    async def run():
        async with TimedRoom(monkeypatch, *settings) as room:
            await room.asks_for_approval()
            return await steps(room)

    return asyncio.run(run())


@pytest.mark.parametrize("backchannel, eager", SETTINGS)
@pytest.mark.parametrize("script", SCRIPTS, ids=str)
def test_a_yes_that_began_over_the_question_or_just_after_it_never_approves(monkeypatch, script, backchannel, eager):
    async def steps(room):
        await room.play_out(script)
        return room.approved(), room.speakers.said.count(CLEAR_YES) <= 1, room.times_asked_again() >= 1

    assert in_timed_room(monkeypatch, steps, backchannel, eager) == ([], True, True)


@pytest.mark.parametrize("said", ["mm yes", "hmm, okay", "uh yeah", "mhm sure"])
def test_a_hesitating_yes_over_a_question_is_no_yes_but_is_asked_about(said):
    assert not is_a_yes(said.replace(",", "").split())
    assert judge(said, quiet=True, overdue=False, asked=True) == OVERLAPPED_YES
    assert judge(said, quiet=True, overdue=False, asked=False) == GO_ON


@pytest.mark.parametrize("said", ["mm", "hmm hm", "mm nice"])
def test_a_listening_noise_over_a_question_is_not_asked_about(said):
    assert judge(said, quiet=True, overdue=False, asked=True) == GO_ON


@pytest.mark.parametrize("start", YES_STARTS)
def test_without_barge_in_such_a_yes_does_not_approve_either(monkeypatch, start):
    async def steps(room):
        await room.play_out((("yes", start),))
        return room.approved(), room.speakers.said.count(CLEAR_YES) <= 1

    assert in_timed_room(monkeypatch, steps, False, True, False) == ([], True)


def approved_after(monkeypatch, script, backchannel, eager):
    async def steps(room):
        await room.play_out(script)
        return room.approved(), room.speakers.said.count(CLEAR_YES)

    return in_timed_room(monkeypatch, steps, backchannel, eager)


@pytest.mark.parametrize("backchannel, eager", SETTINGS)
@pytest.mark.parametrize("word", ["yes", "yeah"])
def test_a_yes_after_the_grace_still_approves(monkeypatch, word, backchannel, eager):
    assert approved_after(monkeypatch, ((word, CLEAR_AFTER_MS),), backchannel, eager) == (SPOKEN_APPROVAL, 0)


@pytest.mark.parametrize("eager", [True, False])
def test_a_listening_noise_over_the_question_does_not_spoil_a_clear_yes_after_it(monkeypatch, eager):
    script = (("mm", -1200), ("yes", CLEAR_AFTER_MS))
    assert approved_after(monkeypatch, script, True, eager) == (SPOKEN_APPROVAL, 0)


@pytest.mark.parametrize("backchannel, eager", SETTINGS)
@pytest.mark.parametrize("remark", ["Volume 30 percent.", ""])
def test_a_quiet_yes_after_a_later_remark_does_not_approve_the_question_before_it(monkeypatch, remark, backchannel,
                                                                                  eager):
    async def steps(room):
        async def act(command):
            if command != "volume down":
                return False
            await room.assistant.say_all([remark])
            return True

        room.assistant.act = act
        await room.play_out((("volume down", CLEAR_AFTER_MS), ("yes", CLEAR_AFTER_MS + 3000)))
        return room.approved(), len(room.network.requests)

    assert in_timed_room(monkeypatch, steps, backchannel, eager) == ([], 2)


def after_being_asked_whether_to_stop_listening(monkeypatch, *script, settings=(True, True), then=()):
    async def run():
        async with TimedRoom(monkeypatch, *settings) as room:
            await room.asks_whether_to_stop_listening()
            await room.play_out(script)
            for later in then:
                await room.play_out([later])
            return not room.assistant.wake_enabled, room.speakers.said.count(arty_voice.SHALL_I_STOP_LISTENING)

    return asyncio.run(run())


@pytest.mark.parametrize("backchannel, eager", SETTINGS)
@pytest.mark.parametrize("start", [start for start in YES_STARTS if start > 0])
def test_a_yes_that_began_after_the_last_word_of_the_question_switches_off(monkeypatch, start, backchannel, eager):
    switched_off = after_being_asked_whether_to_stop_listening(monkeypatch, ("yes", start), settings=(backchannel, eager))
    assert switched_off == (True, 1)


@pytest.mark.parametrize("backchannel, eager", SETTINGS)
@pytest.mark.parametrize("start", [start for start in YES_STARTS if start < 0])
def test_a_yes_that_began_over_the_question_is_asked_about_once_more(monkeypatch, start, backchannel, eager):
    settings = (backchannel, eager)
    assert after_being_asked_whether_to_stop_listening(monkeypatch, ("yes", start), settings=settings) == (False, 2)
    clear_yes = [("yes", CLEAR_AFTER_MS)]
    assert after_being_asked_whether_to_stop_listening(monkeypatch, ("yes", start), settings=settings, then=clear_yes) == (True, 2)


def test_without_barge_in_a_yes_that_runs_on_from_over_the_question_does_not_switch_off(monkeypatch):
    settings = (False, True, False)
    assert after_being_asked_whether_to_stop_listening(monkeypatch, ("mm", -150), ("yes", 390), settings=settings) == (False, 2)


def test_a_headset_does_not_take_the_end_of_a_word_said_over_the_question_as_a_clear_one():
    async def run():
        senses = Senses(types.SimpleNamespace(start=lambda: TimedLive(Clock())))
        senses.thought_pause = senses.timings = senses.chosen_voice = None
        session = headset.HeadsetSession(senses, None, types.SimpleNamespace(closed=True))
        heard = []
        session.assistant.hear = heard.append
        for muted in (True, False):
            session.assistant.speaking = muted
            session.hear(LOUD * 15)
        session.hear(QUIET * 40)
        session.hear(LOUD * 15 + QUIET * 40)
        return [utterance.overlapped for utterance in heard]

    assert asyncio.run(run()) == [True, False]


def collector_after(audio_not_taken):
    collector = UtteranceCollector(speech=Loudness())
    collector.pass_over(audio_not_taken)
    return collector


@pytest.mark.parametrize("gap, overlapped", [(0, True), (PAUSE_FRAMES - 1, True), (PAUSE_FRAMES + 1, False)])
def test_only_speech_that_runs_on_from_the_part_not_taken_is_overlapped(gap, overlapped):
    collector = collector_after(LOUD * 5 + QUIET * gap)
    [utterance] = collector.feed(LOUD * 15 + QUIET * 40)
    assert utterance.overlapped is overlapped


def test_the_mark_does_not_leak_into_a_later_request_or_survive_a_reset():
    collector = collector_after(LOUD * 5)
    first, second = collector.feed((LOUD * 15 + QUIET * 40) * 2)
    collector.pass_over(LOUD * 5)
    collector.reset()
    [third] = collector.feed(LOUD * 15 + QUIET * 40)
    assert (first.overlapped, second.overlapped, third.overlapped) == (True, False, False)


def test_the_mark_covers_every_request_in_the_sound_taken_over_and_the_grace_after_it():
    collector = UtteranceCollector(speech=Loudness())
    talk = LOUD * 15 + QUIET * 30
    found = collector.take_overlapped(talk * 2, grace_frames=20)
    found += collector.feed(QUIET * (20 - START_FRAMES) + talk + talk)
    assert [utterance.overlapped for utterance in found] == [True, True, True, False]


@pytest.mark.parametrize("passed_over, gap, taken, began_frames_ago", [
    (0, 0, 15, 15), (5, 0, 15, 20), (5, RUNS_ON_FRAMES, 15, 5 + RUNS_ON_FRAMES + 15), (5, RUNS_ON_FRAMES + 1, 15, 15)])
def test_a_request_knows_when_its_first_word_began(passed_over, gap, taken, began_frames_ago):
    collector = UtteranceCollector(speech=Loudness(), clock=lambda: 100.0)
    collector.pass_over(LOUD * passed_over + QUIET * gap)
    [utterance] = [found for frame in [LOUD] * taken + [QUIET] * 40 for found in collector.feed(frame)]
    assert utterance.speech_began == pytest.approx(utterance.speech_ended - began_frames_ago * FRAME_MS / 1000)


def test_a_request_taken_over_whole_knows_when_its_first_word_began():
    collector = UtteranceCollector(speech=Loudness(), clock=lambda: 100.0)
    [utterance] = collector.take_overlapped(QUIET * 5 + LOUD * 15 + QUIET * 40)
    assert utterance.speech_began == pytest.approx(100.0 - 55 * FRAME_MS / 1000)
