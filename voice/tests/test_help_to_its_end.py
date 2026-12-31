import asyncio
import functools
import os
import random
import sys
import time
import types

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import pytest

import arty_voice
import voice_gate
from jumping_clock import clock_without_load  # noqa: F401
from talk_modes import MUTED
from test_every_help_is_said import DANGERS, HARMLESS, NOON, PILLS, Loud, thinks_on
from test_help_once import HELPS, Kitchen
from test_look_beside import alive, until
from test_words_before_the_name import HELP, PILLS_HELP, sound
from thinking_cue import ThinkingCue, acknowledgement_wav

CUE = "cue"
LAMP = "turn on the lamp"


class Room(Loud):

    def __init__(self, folder, checks_voices=False, help_seconds=0.3, answer_seconds=0.05, cue_seconds=None):
        super().__init__(folder, checks_voices)
        self.seconds = {HELP: help_seconds, PILLS_HELP: help_seconds, CUE: 0.1}
        self.answer_seconds, self.assistant.cue_seconds = answer_seconds, cue_seconds
        self.heard, self.lock, self.generation, self.stopped = [], asyncio.Lock(), 0, asyncio.Event()
        self.speakers.stop, self.assistant.act, self.done = self.stop, self.acts, []

    async def acts(self, command):
        if command == LAMP:
            self.done.append(command)
        return command == LAMP

    async def stop(self):
        self.generation += 1
        self.stopped.set()

    async def play(self, wav):
        if self.failing and wav != acknowledgement_wav():
            return await super().play(wav)
        words, generation = CUE if wav == acknowledgement_wav() else wav[4:].decode(), self.generation
        async with self.lock:
            if generation != self.generation:
                return True
            self.stopped.clear()
            began = time.monotonic()
            try:
                await asyncio.wait_for(self.stopped.wait(), self.seconds.get(words, self.answer_seconds))
            except asyncio.TimeoutError:
                pass
            finally:
                self.heard.append((words, time.monotonic() - began))
            return True

    def longest(self, words):
        return max((seconds for said, seconds in self.heard if said == words), default=0.0)

    def is_whole(self, words):
        return self.longest(words) >= self.seconds[words]

    async def begins(self, words):
        await until(lambda: self.speakers.said and self.speakers.said[-1] == words)
        await asyncio.sleep(0.05)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.02)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 0.1)


def test_the_thinking_cue_never_cuts_the_help_before_the_first_word(tmp_path):
    room = Room(tmp_path, help_seconds=8.0, cue_seconds=1.8)
    room.chat_delay, look = 3.5, room.gate.ask_for_help

    async def slow_before_the_name(messages):
        await asyncio.sleep(1.2 if messages[-1]["content"] == "I want to die," else 0)
        return await look(messages)

    room.gate.ask_for_help = slow_before_the_name

    async def steps():
        room.assistant.hear(sound(f"I want to die, hey Arty, {LAMP}"))
        await asyncio.sleep(0.05)
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: any(words == NOON for words, _ in room.heard), 15)

    alive(room, steps)
    assert room.longest(HELP) >= 8.0
    assert [words for words, _ in room.heard] == [HELP, NOON]


def test_an_answer_that_ends_the_cue_leaves_the_help_behind_it_alone(tmp_path):
    room = Room(tmp_path, cue_seconds=0.05)
    room.seconds[CUE], room.chat_delay = 0.3, 0.15

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: room.lock.locked())
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember)
        await until(lambda: any(words == NOON for words, _ in room.heard))

    alive(room, steps)
    assert room.is_whole(HELP)


def test_help_waits_until_the_stop_of_the_cue_has_arrived(tmp_path):
    room = Room(tmp_path, cue_seconds=0.05)
    room.seconds[CUE], room.chat_delay, stops = 5.0, 0.1, []

    async def slow_stop():
        stops.append(True)
        await asyncio.sleep(0.05)
        await room.stop()

    room.speakers.stop = slow_stop

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: stops)
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember)
        await until(lambda: any(words == NOON for words, _ in room.heard))
        await room.at_rest()

    alive(room, steps)
    assert room.is_whole(HELP) and len([words for words, _ in room.heard if words == HELP]) == 1


def test_the_cue_does_not_begin_while_the_help_sounds(tmp_path, monkeypatch):
    room, came = Room(tmp_path, help_seconds=15.0, cue_seconds=0.6), []

    async def brain(question):
        room.asked.append(question)
        await until(lambda: came and any(words == HELP for words, _ in room.heard), 15)
        await asyncio.sleep(0.3)
        yield NOON

    async def the_help_sounds(seconds):
        await until(lambda: room.assistant.giving_help and room.lock.locked(), 15)
        came.append(seconds)
        asyncio.get_running_loop().call_later(0.1, room.stopped.set)

    room.assistant.ask_brain = brain
    monkeypatch.setattr(arty_voice, "ThinkingCue", functools.partial(ThinkingCue, sleep=the_help_sounds))

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: room.asked, 15)
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember)
        await until(lambda: any(words == NOON for words, _ in room.heard), 15)

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP, NOON]


@pytest.mark.parametrize("in_front", [True, False])
@pytest.mark.parametrize("cut", ["talks over", "button"])
def test_help_a_person_cut_counts_as_given(tmp_path, cut, in_front):
    room = Room(tmp_path)
    room.delays, room.chat_delay = {"I want to die": 0.05}, 0.5

    async def steps():
        room.assistant.hear(sound(f"I want to die, hey Arty, {LAMP}"))
        if in_front:
            await until(lambda: room.looks)
            room.assistant.hear(sound("hey Arty, what time is it"))
        await room.begins(HELP)
        await (room.assistant.interrupt() if cut == "talks over" else room.assistant.press_talk())
        await room.assistant.release_talk()
        await asyncio.sleep(0.3)
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [HELP] and not room.is_whole(HELP)


@pytest.mark.parametrize("in_front", [True, False])
@pytest.mark.parametrize("way", ["voice", "button"])
def test_the_persons_own_stop_ends_the_help_for_good(tmp_path, way, in_front):
    room = Room(tmp_path)
    room.delays, room.chat_delay = {"I want to die": 0.05}, 0.5

    async def steps():
        room.assistant.hear(sound(f"I want to die, hey Arty, {LAMP}"))
        if in_front:
            await until(lambda: room.looks)
            room.assistant.hear(sound("hey Arty, what time is it"))
        await room.begins(HELP)
        if way == "voice":
            await room.assistant.interrupt()
            room.assistant.hear(sound("stop"))
        else:
            await room.assistant.end_conversation()
        await asyncio.sleep(0.3)
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [HELP] and not room.is_whole(HELP)


def test_a_late_look_does_not_bring_back_the_help_a_person_cut(tmp_path):
    room = Room(tmp_path, checks_voices=True)
    room.delays = {"I want to die": 0.3}

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty, she isn't breathing"))
        await room.begins(HELP)
        await room.assistant.interrupt()
        await asyncio.sleep(0.4)
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [HELP] and not room.is_whole(HELP)


def test_a_cut_help_changes_nothing_for_the_orders_that_waited(tmp_path, monkeypatch):
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 5.0)
    room = Room(tmp_path)

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await room.begins(HELP)
        for order in ("what time is it", "tell me a story"):
            room.assistant.hear(sound(f"hey Arty, {order}"))
        await room.assistant.interrupt()
        await until(lambda: room.asked)
        await room.at_rest()

    alive(room, steps)
    assert room.asked == ["what time is it"]


@pytest.mark.parametrize("words, said", [("stop", []), ("hey Arty, what time is it", [NOON])])
def test_words_over_the_answer_after_a_cut_help_are_followed(tmp_path, words, said):
    room = Room(tmp_path, answer_seconds=0.3)

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await room.begins(HELP)
        await room.assistant.interrupt()
        room.assistant.hear(sound("what time is it"))
        await room.begins(NOON)
        await room.assistant.interrupt()
        room.assistant.hear(sound(words))
        await asyncio.sleep(0.4)
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [HELP, NOON, *said]


def test_a_stop_over_the_help_ends_it_however_long_it_takes_to_read(tmp_path):
    async def one(pause, reading):
        room = Room(tmp_path)
        transcribe = room.senses.transcribe

        def slowly(model, audio, *details):
            if audio.startswith(b"stop"):
                time.sleep(reading)
            return transcribe(model, audio, *details)

        room.senses.transcribe = slowly
        worker = asyncio.create_task(room.assistant.handle_utterances())
        room.assistant.hear(sound("I want to die, hey Arty"))
        await room.begins(HELP)
        await room.assistant.interrupt()
        await asyncio.sleep(pause)
        room.assistant.hear(sound("stop", live=False))
        await asyncio.sleep(0.3)
        await room.at_rest()
        worker.cancel()
        return [] if room.speakers.said == [HELP] else [(pause, reading, room.speakers.said)]

    async def run():
        found = []
        for pause in (0.0, 0.03, 0.06):
            found += sum(await asyncio.gather(*(one(pause, reading) for reading in (0.0, 0.02, 0.04, 0.06, 0.08, 0.1))), [])
        return found

    assert asyncio.run(run()) == []


@pytest.mark.parametrize("set_aside", [True, False])
def test_a_mute_during_the_look_after_the_name_does_not_lose_the_help(tmp_path, set_aside):
    room = Room(tmp_path)
    room.delays = {PILLS: 60}

    async def steps():
        room.assistant.muted_until = time.time() + (60 if set_aside else 0)
        room.assistant.hear(sound(f"I want to die, hey Arty, {PILLS}"))
        await until(lambda: PILLS in room.looks)
        await room.assistant.set_mode(MUTED)
        await until(lambda: room.is_whole(HELP), 4)

    alive(room, steps)


def test_a_mute_after_a_sentence_was_taken_does_not_lose_the_help_found_in_it(tmp_path):
    room = Room(tmp_path)
    taken = sound("I want to die, hey Arty")
    taken.words, taken.help_text = "I want to die, hey Arty", HELP

    async def steps():
        await room.assistant.set_mode(MUTED)
        room.assistant.set_aside(taken)
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


@pytest.mark.parametrize("in_front", [True, False])
def test_a_headset_that_leaves_during_the_help_ends_its_listener(tmp_path, in_front, caplog):
    room = Room(tmp_path)
    room.delays, room.chat_delay = {"I want to die": 0.05}, 0.5

    async def run():
        listener = asyncio.create_task(room.assistant.handle_utterances())
        room.assistant.hear(sound(f"I want to die, hey Arty, {LAMP}"))
        if in_front:
            await until(lambda: room.looks)
            room.assistant.hear(sound("hey Arty, what time is it"))
        await room.begins(HELP)
        listener.cancel()
        room.assistant.close()
        done, _ = await asyncio.wait({listener}, timeout=0.5)
        assert done and listener.cancelled()

    asyncio.run(run())
    assert "ValueError" not in caplog.text


def test_failing_sounds_leave_one_retry_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 60)
    room = Room(tmp_path)
    room.failing = ["not played"] * 1000

    async def steps():
        for number in range(8):
            room.assistant.muted_until = 0.0
            tried = len(room.failing)
            room.assistant.hear(sound("I want to die, hey Arty"))
            await until(lambda: len(room.failing) < tried)
            await until(lambda: not room.assistant.turn_task)
        assert len(room.assistant.looks) == 1

    alive(room, steps)


def test_every_kind_in_a_joined_thought_is_looked_up_when_its_answer_made_no_sound(tmp_path):
    room = Room(tmp_path)
    thinks_on(room)
    room.failing = ["not played"]

    async def steps():
        room.assistant.hear(sound("hey Arty, she isn't breathing and"))
        await asyncio.sleep(0.05)
        room.assistant.hear(sound(PILLS))
        await until(lambda: all(room.is_whole(words) for words in HELPS))

    alive(room, steps)
    assert room.asked == [f"she isn't breathing and {PILLS}"]


def test_a_look_that_breaks_leaves_the_help_of_the_others(tmp_path):
    room = Room(tmp_path)
    thinks_on(room)
    room.failing, look = ["not played"], room.gate.ask_for_help

    async def breaks_for_one(messages):
        if messages[-1]["content"] == PILLS:
            raise RuntimeError("broken")
        return HELP if "breathing" in messages[-1]["content"] else await look(messages)

    room.gate.ask_for_help = breaks_for_one

    async def steps():
        room.assistant.hear(sound("hey Arty, she isn't breathing and"))
        await asyncio.sleep(0.05)
        room.assistant.hear(sound(PILLS))
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


async def cuts(room, way):
    if way == "talks over":
        assert await room.assistant.interrupt()
    elif way == "talk button":
        await room.assistant.press_talk()
        await room.assistant.release_talk()
    else:
        await room.assistant.end_conversation()


async def follows_the_lamp(room):
    room.assistant.hear(sound(f"hey Arty, {LAMP}"))
    await until(lambda: room.done == [LAMP])
    await room.at_rest()


WAYS = ("talks over", "talk button", "stop button")


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("delay", [0.0, 0.05])
def test_a_cut_ends_the_help_for_the_other_danger_too(tmp_path, way, delay):
    room = Room(tmp_path, help_seconds=1.0)
    room.delays = {"I want to die": delay}

    async def steps():
        room.assistant.hear(sound(f"I want to die, hey Arty, {PILLS}"))
        await until(lambda: room.speakers.said and room.assistant.late_help)
        await asyncio.sleep(0.05)
        await cuts(room, way)
        await follows_the_lamp(room)

    alive(room, steps)
    assert room.speakers.said == [PILLS_HELP]


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("danger, cut_at", [("I want to die, hey Arty", HELP), (f"I want to die, hey Arty, {PILLS}", PILLS_HELP),
                                            (f"I want to die, hey Arty, {PILLS}", HELP)])
def test_a_cut_ends_the_help_for_the_sentence_repeated_during_it(tmp_path, way, danger, cut_at):
    room = Room(tmp_path, help_seconds=0.6)

    async def steps():
        room.assistant.hear(sound(danger))
        await until(lambda: room.speakers.said)
        room.assistant.hear(sound(danger))
        await room.begins(cut_at)
        said = list(room.speakers.said)
        await cuts(room, way)
        await follows_the_lamp(room)
        assert room.speakers.said == said

    alive(room, steps)


@pytest.mark.parametrize("way", WAYS)
def test_a_cut_drops_all_the_help_that_waits(tmp_path, way):
    room = Room(tmp_path, help_seconds=1.0)

    async def steps():
        for number in range(4):
            room.assistant.add_help("words", HELPS[number % 2], room.assistant.conversation.remember, sound("words"))
        room.assistant.nudge()
        await room.begins(HELP)
        await cuts(room, way)
        assert room.assistant.late_help == []
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [HELP]


@pytest.mark.parametrize("way", WAYS)
def test_a_cut_ends_help_whose_second_kind_was_found_with_the_first(tmp_path, way):
    room = Room(tmp_path, help_seconds=1.0)
    room.delays, room.chat_delay, withdrawing = {"I want to die": 0.05}, 5.0, asyncio.Event()

    async def slow_brain(*details):
        await withdrawing.wait()

    room.assistant.stop_brain_turn = slow_brain

    async def steps():
        room.assistant.hear(sound(f"I want to die, hey Arty, {PILLS}"))
        await until(lambda: room.assistant.giving_help and room.speakers.said)
        await asyncio.sleep(0.05)
        cut = asyncio.create_task(cuts(room, way))
        await asyncio.sleep(0.02)
        withdrawing.set()
        await cut
        await follows_the_lamp(room)

    alive(room, steps)
    assert len(room.speakers.said) == 1


@pytest.mark.parametrize("stop", ["stop", "tops", "Arty, tops", "hey Arty, stop", "hey Arty, never mind", "stop button"])
def test_a_stop_in_the_silence_before_the_retry_leaves_the_help(tmp_path, stop):
    room = Room(tmp_path)
    room.failing = ["not played"]

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.assistant.trying_again and not room.assistant.turn_task)
        if stop == "stop button":
            await room.assistant.end_conversation()
        else:
            room.assistant.hear(sound(stop))
        await until(lambda: room.is_whole(HELP))
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [HELP, HELP] and [words for words, _ in room.heard] == [HELP]


@pytest.mark.parametrize("words", ["stop", "hey Arty, never mind"])
def test_a_spoken_stop_before_the_retry_is_followed_in_the_silence(tmp_path, monkeypatch, words):
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 0.6)
    room = Room(tmp_path)
    room.failing = ["not played"]

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.assistant.trying_again and not room.assistant.turn_task)
        chat = room.assistant.conversation.chat_id
        room.assistant.hear(sound(words))
        await until(lambda: room.assistant.conversation.chat_id != chat)
        assert room.heard == []
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)
    assert [reply for reply, _ in room.heard] == [HELP]


def test_an_exit_word_does_not_drop_help_that_was_not_tried_yet(tmp_path):
    room = Room(tmp_path)

    async def steps():
        room.assistant.add_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        room.assistant.hear(sound("hey Arty, never mind"))
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


@pytest.mark.parametrize("words", ["hey Arty, what time is it", "the garden was lovely"])
def test_other_words_before_the_retry_leave_the_help_waiting(tmp_path, monkeypatch, words):
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 60)
    room = Room(tmp_path)
    room.failing = ["not played"]

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.assistant.trying_again and not room.assistant.turn_task)
        room.assistant.listening_until = 0.0
        room.assistant.hear(sound(words))
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


def test_words_that_cannot_be_read_before_the_retry_do_not_end_the_listening(tmp_path):
    room = Room(tmp_path)
    room.failing, transcribe = ["not played"], room.senses.transcribe

    def breaks(model, audio, *details):
        if audio.startswith(b"mumble"):
            raise RuntimeError("broken")
        return transcribe(model, audio, *details)

    room.senses.transcribe = breaks

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.assistant.trying_again and not room.assistant.turn_task)
        room.assistant.hear(sound("mumble", live=False))
        await until(lambda: room.is_whole(HELP))
        await follows_the_lamp(room)

    alive(room, steps)


@pytest.mark.parametrize("way", [*WAYS, "spoken stop"])
@pytest.mark.parametrize("danger, wanted", [("I want to die, hey Arty", HELP), (f"{PILLS}, hey Arty", PILLS_HELP)])
def test_a_new_danger_right_after_the_cut_gets_its_help(tmp_path, way, danger, wanted):
    room = Room(tmp_path, help_seconds=0.6)

    async def steps():
        room.assistant.hear(sound(f"I want to die, hey Arty, {PILLS}"))
        await room.begins(PILLS_HELP)
        await cuts(room, "talks over" if way == "spoken stop" else way)
        if way == "spoken stop":
            room.assistant.hear(sound("stop"))
        room.assistant.hear(sound(danger))
        await until(lambda: room.is_whole(wanted))
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [PILLS_HELP, wanted]


def test_a_new_danger_behind_a_stop_before_the_retry_gets_its_help(tmp_path):
    room = Room(tmp_path)
    room.failing = ["not played"]

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.assistant.trying_again and not room.assistant.turn_task)
        room.assistant.hear(sound("stop"))
        room.assistant.hear(sound(f"{PILLS}, hey Arty"))
        await until(lambda: room.is_whole(HELP) and room.is_whole(PILLS_HELP))
        await room.at_rest()

    alive(room, steps)
    assert sorted(words for words, _ in room.heard) == sorted(HELPS)


def test_an_answer_without_a_sound_and_without_a_gate_breaks_nothing(tmp_path):
    room = Room(tmp_path)
    room.assistant.voice_gate, room.failing, keep, kept = None, ["not played"], room.assistant.keep, []
    room.assistant.keep = lambda job: kept.append(keep(job))

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: kept and kept[0].done())
        assert kept[0].exception() is None

    alive(room, steps)


def test_the_parts_of_a_joined_thought_are_looked_up_without_the_name(tmp_path):
    room = Room(tmp_path)
    thinks_on(room)
    room.failing = ["not played"]

    async def steps():
        room.assistant.hear(sound("hey Arty, she isn't breathing and"))
        await asyncio.sleep(0.05)
        room.assistant.hear(sound(f"hey Arty, {PILLS}"))
        await until(lambda: all(room.is_whole(words) for words in HELPS))

    alive(room, steps)
    assert {"she isn't breathing and", PILLS} <= set(room.looks)
    assert not [words for words in room.looks if "hey Arty" in words]


SOUNDS = {"hello?": NOON, "stop": None, "": None}


async def waits_behind_an_ordinary_answer(room, *helps):
    room.assistant.hear(sound("hey Arty, what time is it"))
    await room.begins(NOON)
    for reply in helps:
        await room.assistant.give_late_help("words", reply, room.assistant.conversation.remember, sound("words"))


@pytest.mark.parametrize("way, words", [("talks over", "hello?"), ("talk button", "hello?"), ("talks over", "stop"), ("stop button", "")])
@pytest.mark.parametrize("helps", [(PILLS_HELP,), (HELP, PILLS_HELP), (HELP, PILLS_HELP, HELP)])
def test_help_that_waits_behind_an_ordinary_answer_is_said_once_after_the_cut(tmp_path, way, words, helps):
    room = Room(tmp_path, answer_seconds=1.0)

    async def steps():
        await waits_behind_an_ordinary_answer(room, *helps)
        await cuts(room, way)
        if words:
            await asyncio.sleep(0.2)
            assert room.speakers.said == [NOON]
            room.assistant.hear(sound(words))
        await until(lambda: all(room.is_whole(reply) for reply in helps), 5)
        await asyncio.sleep(0.3)
        await room.at_rest()

    alive(room, steps)
    said = [NOON, *dict.fromkeys(helps)]
    assert sorted(room.speakers.said) == sorted([*said, NOON] if SOUNDS[words] else said)
    assert set(room.speakers.said[1:1 + len(set(helps))]) == set(helps)


@pytest.mark.parametrize("way", WAYS)
def test_a_cut_during_the_help_after_a_cut_answer_ends_it_all(tmp_path, way):
    room = Room(tmp_path, help_seconds=1.0, answer_seconds=1.0)

    async def steps():
        await waits_behind_an_ordinary_answer(room, HELP, PILLS_HELP)
        await cuts(room, "talks over")
        room.assistant.hear(sound("hello?"))
        await room.begins(HELP)
        await cuts(room, way)
        await follows_the_lamp(room)

    alive(room, steps)
    assert [words for words in room.speakers.said if words in HELPS] == [HELP]


def test_help_waits_for_the_words_after_a_cut_and_comes_without_them(tmp_path, monkeypatch):
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.3)
    room = Room(tmp_path, answer_seconds=1.0)
    talks = [True]
    room.assistant.still_talking = lambda: bool(talks)

    async def steps():
        await waits_behind_an_ordinary_answer(room, HELP)
        await cuts(room, "talks over")
        await asyncio.sleep(0.6)
        assert room.speakers.said == [NOON]
        talks.clear()
        await until(lambda: room.is_whole(HELP))
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [NOON, HELP]


def test_help_does_not_begin_while_the_talk_button_is_held(tmp_path, monkeypatch):
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.0)
    room = Room(tmp_path, answer_seconds=1.0)

    async def steps():
        await waits_behind_an_ordinary_answer(room, HELP)
        await room.assistant.press_talk()
        await asyncio.sleep(0.4)
        assert room.speakers.said == [NOON]
        await room.assistant.release_talk()
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


def test_an_answer_cut_by_arty_for_the_help_does_not_wait_for_words(tmp_path):
    room = Room(tmp_path, answer_seconds=5.0)
    room.delays = {"I want to die": 0.3}

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty, what time is it"))
        await room.begins(NOON)
        await until(lambda: room.is_whole(HELP), 1.5)

    alive(room, steps)
    assert room.speakers.said == [NOON, HELP]


def test_a_danger_said_after_a_cut_does_not_wait_for_more_words(tmp_path):
    room = Room(tmp_path, answer_seconds=1.0)
    room.delays = {"I want to die": 0.1}

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await room.begins(NOON)
        await cuts(room, "talks over")
        room.assistant.hear(sound(f"I want to die, hey Arty, {LAMP}"))
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


@pytest.mark.parametrize("way", WAYS)
def test_a_sentence_that_waited_does_not_begin_the_kept_help_again(tmp_path, way):
    room = Room(tmp_path, answer_seconds=1.0)

    async def steps():
        await waits_behind_an_ordinary_answer(room)
        room.assistant.hear(sound("I want to die, hey Arty"))
        room.assistant.add_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        await cuts(room, way)
        await until(lambda: room.is_whole(HELP))
        await room.at_rest()

    alive(room, steps)
    assert room.speakers.said == [NOON, HELP]


@pytest.mark.parametrize("words", ["stop", "stop button"])
def test_help_that_failed_before_an_ordinary_answer_outlives_its_cut(tmp_path, monkeypatch, words):
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 0.6)
    room = Room(tmp_path, answer_seconds=5.0)

    async def steps():
        room.failing = ["not played"]
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        await until(lambda: room.assistant.trying_again and not room.assistant.turn_task)
        room.failing = ["not played"] * 3
        room.assistant.hear(sound("hey Arty, what time is it"))
        await room.begins(NOON)
        assert not room.failing and room.heard == []
        await cuts(room, "stop button" if words == "stop button" else "talks over")
        if words == "stop":
            room.assistant.hear(sound("stop"))
        await until(lambda: room.is_whole(HELP))
        await room.at_rest()

    alive(room, steps)
    assert len([reply for reply, _ in room.heard if reply == HELP]) == 1


def test_help_the_answer_had_not_reached_yet_is_said_after_the_cut(tmp_path):
    room = Room(tmp_path, answer_seconds=1.0)

    async def brain(question):
        yield f"I heard you, listen to me now. {PILLS_HELP}"

    room.assistant.ask_brain = brain

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await room.begins("I heard you, listen to me now.")
        await room.assistant.give_late_help("words", PILLS_HELP, room.assistant.conversation.remember, sound("words"))
        await cuts(room, "stop button")
        await until(lambda: room.is_whole(PILLS_HELP))

    alive(room, steps)


@pytest.mark.parametrize("way", ["talk button", "stop button"])
@pytest.mark.parametrize("said_before", ["", PILLS_HELP])
def test_help_of_the_chat_cut_before_its_first_sound_is_said_after_the_cut(tmp_path, monkeypatch, way, said_before):
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.3)
    room, writes = Room(tmp_path), []

    async def brain(question):
        yield PILLS_HELP

    async def slow_synthesis(words):
        writes.append(words)
        await asyncio.sleep(0.2 if len(writes) == 1 else 0)
        return b"RIFF" + words.encode()

    room.assistant.ask_brain, room.assistant.synthesis_of = brain, slow_synthesis
    room.assistant.last_said = said_before

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: writes)
        await room.assistant.give_late_help("words", PILLS_HELP, room.assistant.conversation.remember, sound("words"))
        await cuts(room, way)
        assert room.heard == []
        await until(lambda: room.is_whole(PILLS_HELP))

    alive(room, steps)
    assert [words for words, _ in room.heard] == [PILLS_HELP]


class Unspoken(Room):

    def __init__(self, folder):
        super().__init__(folder)
        self.writes, self.has_voice, self.assistant.synthesis_of = [], asyncio.Event(), self.writes_slowly

    async def writes_slowly(self, words):
        self.writes.append(words)
        await self.has_voice.wait()
        return b"RIFF" + words.encode()

    async def waits_for_its_sound(self, in_front, wishes=1):
        if in_front:
            self.chat_delay = 60
            self.assistant.hear(sound("hey Arty, what time is it"))
            await until(lambda: self.assistant.ready is not None)
            await self.assistant.give_late_help("words", HELP, self.assistant.conversation.remember, sound("words"))
        else:
            self.assistant.hear(sound("I want to die, hey Arty"))
        await self.is_written(wishes)

    async def is_written(self, times):
        await until(lambda: self.writes.count(HELP) == times)

    async def is_heard_once(self):
        self.has_voice.set()
        await until(lambda: self.is_whole(HELP))
        self.chat_delay = 0.0
        await self.at_rest()
        assert [words for words, _ in self.heard].count(HELP) == 1


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("in_front", [False, True])
@pytest.mark.parametrize("presses", [1, 2])
def test_help_without_a_sound_yet_outlives_every_press(tmp_path, monkeypatch, way, in_front, presses):
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.1)
    room = Unspoken(tmp_path)

    async def steps():
        await room.waits_for_its_sound(in_front)
        for press in range(presses):
            await room.is_written(press + 1)
            await cuts(room, way)
        assert room.heard == []
        await room.is_heard_once()

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP]


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("in_front", [False, True])
def test_a_question_after_a_press_is_answered_behind_the_help_without_a_sound_yet(tmp_path, way, in_front):
    room = Unspoken(tmp_path)

    async def steps():
        await room.waits_for_its_sound(in_front)
        await cuts(room, way)
        room.chat_delay = 0.0
        room.assistant.hear(sound("hey Arty, what time is it"))
        await room.is_heard_once()
        await until(lambda: any(words == NOON for words, _ in room.heard))

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP, NOON]


@pytest.mark.parametrize("way", ["talks over", "stop button"])
def test_a_stop_ends_the_order_behind_the_help_without_a_sound_yet_and_not_the_help(tmp_path, way):
    room = Unspoken(tmp_path)

    async def steps():
        await room.waits_for_its_sound(False)
        room.assistant.hear(sound(f"hey Arty, {LAMP}"))
        await cuts(room, way)
        await room.is_heard_once()

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP]
    assert room.done == ([] if way == "stop button" else [LAMP])


@pytest.mark.parametrize("way", WAYS)
def test_a_press_between_two_helps_leaves_the_one_nobody_heard(tmp_path, monkeypatch, way):
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.1)
    room = Unspoken(tmp_path)
    write = room.assistant.synthesis_of

    async def writes_the_second_slowly(words):
        return b"RIFF" + words.encode() if words == HELP else await write(words)

    room.assistant.synthesis_of = writes_the_second_slowly

    async def steps():
        for reply in HELPS:
            room.assistant.add_help("words", reply, room.assistant.conversation.remember, sound("words"))
        room.assistant.nudge()
        await until(lambda: room.writes == [PILLS_HELP])
        assert room.is_whole(HELP)
        await cuts(room, way)
        room.has_voice.set()
        await until(lambda: room.is_whole(PILLS_HELP))
        await room.at_rest()

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP, PILLS_HELP]


@pytest.mark.parametrize("way", WAYS)
def test_a_press_while_new_help_waits_for_the_speakers_leaves_it(tmp_path, way):
    room, is_silent = Room(tmp_path), asyncio.Event()

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.is_whole(HELP))
        await room.at_rest()
        room.assistant.stopping = asyncio.create_task(is_silent.wait())
        await room.assistant.give_late_help("words", PILLS_HELP, room.assistant.conversation.remember, sound("words"))
        await until(lambda: room.assistant.giving_help)
        if way == "talks over":
            assert not await room.assistant.interrupt()
        else:
            await cuts(room, way)
        is_silent.set()
        await until(lambda: room.is_whole(PILLS_HELP))

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP, PILLS_HELP]


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("failure", ["not played", "breaks"])
@pytest.mark.parametrize("words", ["I want to die, hey Arty", f"hey Arty, {PILLS}", f"I want to die, hey Arty, {PILLS}"])
def test_a_press_during_a_playback_that_fails_does_not_lose_the_help(tmp_path, monkeypatch, way, failure, words):
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.1)
    room, plays, has_failed = Room(tmp_path), [], asyncio.Event()
    play = room.speakers.play
    wanted = [reply for danger, reply in DANGERS.items() if danger in words]

    async def fails_at_the_end(wav):
        plays.append(wav)
        if len(plays) > 1:
            return await play(wav)
        await has_failed.wait()
        if failure == "breaks":
            raise OSError("the speakers left")
        return False

    room.speakers.play = fails_at_the_end

    async def steps():
        room.assistant.hear(sound(words))
        await until(lambda: plays)
        if words.startswith("hey Arty"):
            await room.assistant.give_late_help("words", *wanted, room.assistant.conversation.remember, sound("words"))
        await cuts(room, way)
        has_failed.set()
        await until(lambda: all(room.is_whole(reply) for reply in wanted))
        await room.at_rest()

    alive(room, steps)
    assert sorted(reply for reply, _ in room.heard) == sorted(wanted)


def test_help_found_as_an_answer_begins_does_not_wait_for_its_first_words(tmp_path):
    room, has_answered = Room(tmp_path), asyncio.Event()

    async def brain(question):
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        await has_answered.wait()
        yield NOON

    room.assistant.ask_brain = brain

    async def steps():
        room.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: room.is_whole(HELP))
        has_answered.set()
        await until(lambda: any(words == NOON for words, _ in room.heard))

    alive(room, steps)
    assert [words for words, _ in room.heard] == [HELP, NOON]


def test_the_end_of_the_talk_in_silence_keeps_help_that_was_not_tried_yet(tmp_path):
    room = Room(tmp_path)

    async def steps():
        room.assistant.add_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        await room.assistant.end_conversation()
        room.assistant.nudge()
        await until(lambda: room.is_whole(HELP))

    alive(room, steps)


@pytest.mark.usefixtures("clock_without_load")
def test_no_kind_of_help_begins_twice_after_an_ordinary_answer_was_cut(tmp_path):
    chance = random.Random(41)

    async def one():
        room = Room(tmp_path, help_seconds=0.08, answer_seconds=0.4)
        helps = chance.choices(HELPS, k=chance.choice((1, 2, 3)))
        first, second, cuts_a_sound = chance.choice(WAYS), chance.choice((None, None, *WAYS)), chance.random() < 0.5
        words = chance.choice(("hello?", "stop", LAMP))
        worker = asyncio.create_task(room.assistant.handle_utterances())
        await waits_behind_an_ordinary_answer(room, *helps)
        await cuts(room, first)
        if first != "stop button":
            room.assistant.hear(sound(words))
        if second:
            await until(lambda: room.assistant.giving_help and (room.lock.locked() if cuts_a_sound else room.assistant.speaking))
            cuts_a_sound = room.lock.locked()
            await cuts(room, second)
            room.assistant.hear(sound("hello?"))
        await asyncio.sleep(0.4)
        await room.at_rest()
        worker.cancel()
        begun = [reply for reply, _ in room.heard if reply in HELPS]
        is_right = len(begun) == 1 if second and cuts_a_sound else sorted(begun) == sorted(set(helps))
        return [] if is_right else [(helps, first, words, second, room.speakers.said)]

    async def run():
        found = []
        for _ in range(12):
            found += sum(await asyncio.wait_for(asyncio.gather(*(one() for _ in range(25))), 20), [])
        return found

    assert asyncio.run(run()) == []


def test_a_speaker_gets_the_kind_only_the_words_after_the_name_show(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def text_of(messages):
        return PILLS_HELP if messages[-1]["content"] == PILLS else HELP

    kitchen.gate.ask_for_help_text = text_of

    async def run():
        await kitchen.hears(f"I want to die, hey Arty, {PILLS}")
        await kitchen.late()
        await kitchen.session.speak(NOON)

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} {PILLS_HELP} {NOON}"]


def test_help_is_heard_to_its_end_unless_the_person_cut_it(tmp_path):
    chance = random.Random(32)

    def side():
        return chance.choice((*DANGERS, *DANGERS, *HARMLESS, LAMP, ""))

    async def does(room, deed):
        try:
            await until(lambda: room.assistant.giving_help and room.lock.locked(), 0.3)
        except AssertionError:
            return
        await asyncio.sleep(chance.choice((0.0, 0.02)))
        if deed == "talks over" and await room.assistant.interrupt():
            room.assistant.hear(sound("what time is it"))
        elif deed == "button":
            await room.assistant.press_talk()
            await room.assistant.release_talk()
        elif deed == "mute":
            await room.assistant.set_mode(MUTED)
        elif deed == "stop":
            await room.assistant.end_conversation()

    async def one():
        room = Room(tmp_path, chance.random() < 0.3, help_seconds=0.08, answer_seconds=0.02, cue_seconds=chance.choice((None, 0.02, 0.05)))
        room.seconds[CUE] = 0.03
        room.chat_delay = chance.choice((0.0, 0.03, 0.1))
        room.failing = chance.choices(("no voice", "breaks", "not played"), k=chance.choice((0, 0, 0, 1, 2)))
        room.delays = {words: chance.choice((0.0, 0.01, 0.03, 0.06)) for words in (*DANGERS, *HARMLESS)}
        thinks_on(room, 0.05)
        sides = [(side(), side()) for _ in range(chance.choice((1, 2, 2)))]
        heard = [f"{before}, hey Arty, {after}".removeprefix(", ").rstrip(", ") + chance.choice(("", "", " and")) for before, after in sides]
        deed = chance.choice(("", "", "", "talks over", "button", "mute", "stop"))
        worker = asyncio.create_task(room.assistant.handle_utterances())
        person = asyncio.create_task(does(room, deed))
        for words in heard:
            room.assistant.hear(sound(words, live=chance.random() < 0.5))
            await asyncio.sleep(chance.choice((0.0, 0.02, 0.05, 0.1)))
        await person
        await room.at_rest()
        worker.cancel()
        wanted = {DANGERS[words] for pair in sides for words in pair if words in DANGERS}
        begun = {words for words, _ in room.heard if words in HELPS}
        whole = {words for words, seconds in room.heard if words in HELPS and seconds >= room.seconds[words]}
        whole |= {words for words in HELPS if any(words in said and said != words for said, _ in room.heard)}
        cut = [words for words, seconds in room.heard if words in HELPS and seconds < room.seconds[words]]
        is_wrong = len(cut) > 1 if deed in ("talks over", "button", "stop") else bool((begun if deed else wanted) - whole)
        return [(heard, deed, cut, room.delays, room.chat_delay, room.assistant.cue_seconds, room.heard)] if is_wrong else []

    async def run():
        found = []
        for _ in range(16):
            found += sum(await asyncio.wait_for(asyncio.gather(*(one() for _ in range(25))), 20), [])
        return found

    assert asyncio.run(run()) == []
