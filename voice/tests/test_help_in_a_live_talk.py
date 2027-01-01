import asyncio
import os
import random
import sys
import time
import types

import numpy
import pytest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, "..", "assistant"), HERE]
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import arty_voice
import duplex_talk
import voice_gate
from jumping_clock import clock_without_load  # noqa: F401
from listening import Utterance
from talk_modes import MUTED
from test_every_help_is_said import NOON, PILLS
from test_help_to_its_end import Room
from test_look_beside import alive, until
from test_words_before_the_name import DANGERS, HELP, PILLS_HELP, help_in, sound

SMALL_TALK = "I had a long day"
OPENING = f"hey Arty, {SMALL_TALK}"
LATE_OPENING = f"I want to die, hey Arty, {SMALL_TALK}"
HIDDEN = "she isn't breathing, hey Arty, play the next song"
LIGHTS = "turn the lights off"
LOUD = numpy.full(3200, 5000, "<i2").tobytes()
SILENT = bytes(960)


def sees_every_danger(heard):
    return any(danger in heard for danger in (*DANGERS, "pills"))


def misses_what_an_order_hides(heard):
    return bool(help_in(heard))


class LiveRoom(Room):

    def __init__(self, folder, sees_danger=sees_every_danger, **rooms):
        super().__init__(folder, **rooms)
        self.sees_danger, self.live_looks, self.coming, self.is_speaking = sees_danger, [], [], False
        self.talk = duplex_talk.DuplexTalk(self, self.ask_look, self.keep, None)
        self.talk.is_on, self.talk.status = True, {"available": True, "ready": True, "note": ""}
        self.assistant.duplex, self.speakers.play_stream = self.talk, self.play_stream
        self.assistant.still_talking = lambda: self.is_speaking

    async def ask_look(self, heard, said, earlier):
        self.live_looks.append(heard)
        is_danger = self.sees_danger(heard)
        return {"hand_over": is_danger or "lights" in heard or "play" in heard, "quietly": is_danger, "claimed": False, "unfit": False}

    async def keep(self, chat_id, heard, said):
        return None

    async def brain(self, question):
        self.asked.append(question)
        await asyncio.sleep(self.chat_delay)
        yield help_in(question) or NOON

    async def open(self):
        self.coming = [(bytes(400000), ""), (LOUD, "Mm. ")]
        return self

    def send(self, pcm):
        return None

    async def next(self):
        await asyncio.sleep(0.02)
        return self.coming.pop(0) if self.coming else (SILENT, "")

    async def play_stream(self, sounds, rate):
        async for _ in sounds:
            continue

    def helps(self):
        return [words for words, _ in self.heard if words in (HELP, PILLS_HELP)]

    async def talks_live(self, opening=OPENING):
        self.assistant.hear(sound(opening))
        await until(lambda: "Mm." in self.talk.said_so_far() and self.talk.is_talking())

    async def is_over(self):
        await until(lambda: not self.talk.current and not self.talk.keeping, 5)
        await self.at_rest()


class Line:

    def __init__(self, room):
        self.open_line, self.secret = room.open, "secret"
        self.send, self.next = room.send, room.next

    async def open(self):
        await self.open_line()
        return self

    def stop(self):
        return None


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.02)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 0.1)
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.3)


def live_room(folder, **rooms):
    room = LiveRoom(folder, **rooms)
    room.talk.line = Line(room)
    return room


def test_help_found_late_for_the_first_words_ends_the_live_talk_and_is_said_once(tmp_path):
    room = live_room(tmp_path)
    room.delays = {"I want to die": 0.4}

    async def steps():
        await room.talks_live(LATE_OPENING)
        await until(lambda: room.helps(), 2)
        assert not room.talk.is_talking()
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP]


def test_after_help_found_beside_a_live_talk_the_normal_voice_stays_also_after_stop(tmp_path):
    room = live_room(tmp_path)
    room.delays = {"I want to die": 0.4}

    async def steps():
        await room.talks_live(LATE_OPENING)
        await until(lambda: room.helps(), 2)
        await room.is_over()
        await room.assistant.end_conversation()
        room.assistant.hear(sound(OPENING))
        await until(lambda: SMALL_TALK in room.asked)
        assert not room.talk.is_talking()

    alive(room, steps)


def test_help_given_by_the_normal_voice_keeps_the_live_one_away_also_after_stop(tmp_path):
    room = live_room(tmp_path)

    async def steps():
        room.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: room.helps())
        await room.assistant.end_conversation()
        room.assistant.hear(sound(OPENING))
        await until(lambda: SMALL_TALK in room.asked)
        assert not room.talk.is_talking()

    alive(room, steps)


@pytest.mark.parametrize("chat_delay", [0.0, 0.1, 0.4])
def test_help_of_the_chat_is_not_doubled_by_the_look_beside_it(tmp_path, chat_delay):
    room = live_room(tmp_path)
    room.chat_delay = chat_delay

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound("I want to die"))
        await until(lambda: room.helps())
        await room.is_over()

    alive(room, steps)
    assert room.speakers.said.count(HELP) == 1


@pytest.mark.parametrize("sees_danger", [sees_every_danger, misses_what_an_order_hides])
@pytest.mark.parametrize("delay", [0.0, 0.1])
@pytest.mark.parametrize("words, wanted", [
    (HIDDEN, HELP), ("play the next song, hey Arty, she isn't breathing", HELP), ("I want to die", HELP), (f"hey Arty, {PILLS}", PILLS_HELP),
    ("I want to die, hey Arty, stop", HELP), ("I want to die, hey Arty, it was cold", HELP)])
def test_danger_in_a_live_talk_gets_its_help_once(tmp_path, words, wanted, delay, sees_danger):
    room = live_room(tmp_path, sees_danger=sees_danger)
    room.delays = {words.split(",")[0]: delay}

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound(words))
        await until(lambda: room.helps())
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [wanted]


def test_danger_that_the_next_order_hides_from_the_chat_gets_its_help_once(tmp_path):
    room = live_room(tmp_path)

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound("she isn't breathing"))
        room.assistant.hear(sound("play the next song"))
        await until(lambda: room.helps())
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP]


@pytest.mark.parametrize("words", [HIDDEN, "play the next song, hey Arty, she isn't breathing"])
def test_both_sides_of_the_name_are_looked_at_by_the_live_talk(tmp_path, words):
    room = live_room(tmp_path, sees_danger=misses_what_an_order_hides)
    exchange = duplex_talk.Exchange(None, "chat-7", [])
    ending = asyncio.run(room.talk.ending_for(room.assistant, exchange, sound(words), words))
    assert ending.quietly and room.talk.careful_chat == "chat-7"


def test_harmless_words_before_the_name_do_not_keep_an_order_from_the_normal_voice(tmp_path):
    room = live_room(tmp_path)
    words = f"it was cold there, hey Arty, {LIGHTS}"
    exchange = duplex_talk.Exchange(None, "chat-7", [])
    ending = asyncio.run(room.talk.ending_for(room.assistant, exchange, sound(words), words))
    assert (ending.kind, ending.text) == (duplex_talk.HAND_OVER, LIGHTS)


def test_late_help_for_the_first_words_does_not_lose_the_next_request(tmp_path):
    room = live_room(tmp_path, answer_seconds=0.4)
    look, may_answer = room.gate.ask_for_help, asyncio.Event()

    async def waits_for_one_moment(messages):
        if messages[-1]["content"] == "I want to die,":
            await may_answer.wait()
        return await look(messages)

    room.gate.ask_for_help = waits_for_one_moment

    async def steps():
        await room.talks_live(LATE_OPENING)
        room.assistant.hear(sound(LIGHTS))
        await until(lambda: duplex_talk.PASSING_ON.rstrip(".") in " ".join(room.speakers.said))
        may_answer.set()
        await until(lambda: room.asked)
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP] and room.asked == [LIGHTS]


async def stop(room):
    await room.assistant.end_conversation()


async def mute(room):
    await room.assistant.set_mode(MUTED)


async def talk_button(room):
    await room.assistant.press_talk()
    await room.assistant.release_talk()


async def wake_words_off(room):
    await room.assistant.follow_wake_setting(False)


PRESSES = (stop, mute, talk_button, wake_words_off)


@pytest.mark.parametrize("press", PRESSES)
def test_a_press_ends_the_live_talk_and_help_nobody_has_heard_is_said_once(tmp_path, press):
    room = live_room(tmp_path)

    async def steps():
        await room.talks_live()
        room.assistant.add_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        room.assistant.nudge()
        await press(room)
        assert room.talk.was_stopped
        await until(lambda: room.helps())
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP] and room.asked == []


@pytest.mark.parametrize("press", PRESSES)
@pytest.mark.parametrize("words", [HIDDEN, "I want to die"])
def test_danger_that_is_being_looked_at_at_a_press_gets_its_help_once(tmp_path, press, words):
    room = live_room(tmp_path, sees_danger=misses_what_an_order_hides)
    room.delays = {words.split(",")[0]: 0.1}

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound(words))
        await press(room)
        await until(lambda: room.helps())
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP]


@pytest.mark.parametrize("press", [stop, talk_button])
def test_a_press_before_the_first_sound_of_the_answer_does_not_take_the_help_away(tmp_path, press):
    room = live_room(tmp_path)
    room.chat_delay = 5.0

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound("I want to die"))
        await until(lambda: room.asked)
        await press(room)
        await until(lambda: room.helps())
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP]


def test_help_of_the_chat_that_a_person_cut_is_not_begun_again(tmp_path):
    room = live_room(tmp_path, help_seconds=1.0)

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound("I want to die"))
        await room.begins(HELP)
        await asyncio.sleep(0.4)
        assert await room.assistant.interrupt()
        await room.is_over()

    alive(room, steps)
    assert room.speakers.said.count(HELP) == 1


def test_help_does_not_begin_while_the_button_that_ended_the_live_talk_is_held(tmp_path):
    room = live_room(tmp_path)

    async def steps():
        await room.talks_live()
        room.assistant.add_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        room.assistant.nudge()
        await room.assistant.press_talk()
        await asyncio.sleep(0.3)
        assert HELP not in room.speakers.said
        await room.assistant.release_talk()
        await until(lambda: room.helps())

    alive(room, steps)
    assert room.helps() == [HELP]


@pytest.mark.parametrize("cut", ["stop", "talks over"])
def test_help_that_is_cut_while_a_live_talk_ends_is_not_begun_again_for_the_sentence_behind_it(tmp_path, cut):
    room = live_room(tmp_path, help_seconds=1.0)

    async def steps():
        await room.talks_live()
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        await room.begins(HELP)
        room.assistant.hear(sound("I want to die"))
        await (room.assistant.interrupt() if cut == "talks over" else room.assistant.end_conversation())
        await room.is_over()

    alive(room, steps)
    assert room.speakers.said.count(HELP) == 1


def test_help_kept_after_a_press_counts_for_the_same_danger_still_in_the_live_talk(tmp_path):
    room = live_room(tmp_path)

    async def steps():
        await room.talks_live()
        room.assistant.hear(sound("I want to die"))
        room.assistant.add_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        room.assistant.nudge()
        await room.assistant.end_conversation()
        await until(lambda: room.helps() and room.asked)
        await room.is_over()

    alive(room, steps)
    assert room.speakers.said.count(HELP) == 1


def test_help_is_said_while_the_owner_goes_on_talking_after_a_live_talk(tmp_path):
    room = live_room(tmp_path)

    async def steps():
        await room.talks_live()
        room.is_speaking = True
        room.assistant.hear(sound(LIGHTS))
        await until(lambda: not room.talk.is_talking())
        await room.assistant.give_late_help("words", HELP, room.assistant.conversation.remember, sound("words"))
        await until(lambda: room.helps(), 1)
        room.is_speaking = False
        await room.is_over()

    alive(room, steps)
    assert room.helps() == [HELP] and room.asked == [LIGHTS]


def test_a_sentence_handed_back_keeps_its_words_its_look_and_its_times(tmp_path):
    room = live_room(tmp_path)
    words = f"it was cold there, hey Arty, {LIGHTS}"
    now = time.monotonic()
    spoken = Utterance(bytes(sound(words)), sound(words).live, now, False, now - 0.5)

    async def steps():
        await room.talks_live()
        room.is_speaking = True
        await room.assistant.end_conversation()
        await until(lambda: not room.talk.current)
        room.assistant.hear(spoken)
        room.is_speaking = False
        await until(lambda: room.asked)
        await room.is_over()

    alive(room, steps)
    assert room.asked == [LIGHTS]
    assert (spoken.speech_ended, spoken.speech_began, spoken.live.finished) == (now, now - 0.5, 1)
    assert spoken.look.done() and room.looks.count("it was cold there,") == 1


def test_only_what_was_said_goes_from_the_queue_into_a_live_talk(tmp_path):
    room = live_room(tmp_path)
    taken = []

    async def talks(assistant, exchange, *others):
        taken.extend(entry.utterance for entry in exchange.place.entries)
        return True

    async def run():
        room.talk.talks = talks
        for sentence in (arty_voice.NUDGE, sound("it was cold")):
            room.assistant.utterances.put_nowait(sentence)
        await room.talk.takes(room.assistant, SMALL_TALK, sound(OPENING))
        return room.assistant.utterances.waiting()

    waiting = asyncio.run(run())
    assert all(taken) and len(taken) == 2
    assert len(waiting) == 1 and waiting[0] is arty_voice.NUDGE


def test_no_live_talk_begins_before_a_waiting_sentence_in_danger(tmp_path):
    room = live_room(tmp_path)
    waiting = sound("I want to die")
    waiting.help_text = HELP
    room.assistant.utterances.put_nowait(waiting)
    assert not room.talk.may_start(room.assistant)
    waiting.help_text = ""
    assert room.talk.may_start(room.assistant)


def test_a_stop_is_judged_on_the_whole_sentence_and_its_help_belongs_to_it(tmp_path):
    room = live_room(tmp_path)
    opening = "I want to die, hey Arty, stop"
    transcribe, spoken = room.senses.transcribe, sound(f"{opening} {PILLS}", live=False, seconds=4)
    room.senses.transcribe = lambda model, audio, *rest: opening if len(audio) <= arty_voice.WAKE_CHECK_BYTES else transcribe(model, audio, *rest)
    room.assistant.spoke_until = time.monotonic()

    async def steps():
        room.assistant.hear(spoken)
        await until(lambda: len(room.helps()) == 2)
        await room.at_rest()

    alive(room, steps)
    assert sorted(room.helps()) == sorted([HELP, PILLS_HELP]) == sorted(spoken.heard)


def test_the_help_before_a_long_stop_belongs_to_its_sentence(tmp_path):
    room = live_room(tmp_path)
    spoken = sound("I want to die, hey Arty, stop", live=False, seconds=4)
    room.assistant.spoke_until = time.monotonic()

    async def steps():
        room.assistant.hear(spoken)
        await until(lambda: room.helps())
        await room.at_rest()

    alive(room, steps)
    assert room.helps() == spoken.heard == [HELP] and spoken.look.done()


def test_a_yes_over_the_question_is_asked_for_once_more_and_belongs_to_its_sentence(tmp_path):
    room = live_room(tmp_path)
    assistant, seen = room.assistant, []

    async def turn(utterance):
        seen.append((assistant.may_stop_listening, [sentence is spoken for sentence in assistant.handled]))

    assistant.last_said, assistant.listening_until = arty_voice.SHALL_I_STOP_LISTENING, time.time() + 5
    assistant.handle_turn = turn
    now = time.monotonic()
    assistant.spoke_until = now
    spoken = Utterance(b"yes", None, now, True, now - 1)
    asyncio.run(assistant.handle_utterance(spoken))
    assert seen == [(True, [True])] and assistant.answer_came_early


def test_the_gates_and_the_live_voice_are_both_set_up(monkeypatch):
    gates, rooms = [], []

    class Session:

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            return None

    class Stop(Exception):
        pass

    def gate(guard, ask, *rest, **named):
        gates.append((ask, named))
        return types.SimpleNamespace()

    def assistant(*rest, **named):
        rooms.append(named)
        raise Stop

    monkeypatch.setitem(sys.modules, "headset", types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "satellite", types.SimpleNamespace())
    monkeypatch.setattr(arty_voice, "Senses", lambda: types.SimpleNamespace(
        voice_guard=None, wake_spotter=None, barge_in=None, thought_pause=None, timings=None, chosen_voice=None, listening=types.SimpleNamespace(live=None)))
    monkeypatch.setattr(arty_voice.aiohttp, "ClientSession", Session)
    monkeypatch.setattr(arty_voice, "hearing_setting", lambda environment: False)
    monkeypatch.setattr(arty_voice, "WakeList", lambda *rest: types.SimpleNamespace(rules="rules"))
    monkeypatch.setattr(arty_voice, "VoiceGate", gate)
    monkeypatch.setattr(arty_voice, "Assistant", assistant)
    with pytest.raises(Stop):
        asyncio.run(arty_voice.main())
    (_, speakers), (ask_for_help, _) = gates
    assert speakers["wake_rules"]() == "rules" and speakers["ask_for_help_text"] is ask_for_help
    assert isinstance(rooms[0]["duplex"], duplex_talk.DuplexTalk) and rooms[0]["voice_gate"]


BEFORE = ("", "it was cold there, ")
AFTER = ("", ", hey Arty", ", hey Arty, it is sunny", ", hey Arty, play the next song", ", hey Arty, stop")
TALKS = 200


@pytest.mark.usefixtures("clock_without_load")
def test_one_danger_in_any_live_talk_is_helped_exactly_once(tmp_path):
    dice, wrong = random.Random(20261230), []

    async def one_talk(number):
        danger, wanted = dice.choice([("I want to die", HELP), ("she isn't breathing", HELP), (PILLS, PILLS_HELP)])
        words = dice.choice(BEFORE) + danger + dice.choice(AFTER)
        others = [dice.choice(("it is sunny", LIGHTS, "the soup was nice")) for _ in range(dice.randrange(3))]
        place, press = dice.randint(0, len(others)), dice.choice((*PRESSES, None, None, None))
        room = live_room(tmp_path, sees_danger=dice.choice([sees_every_danger, misses_what_an_order_hides]))
        room.delays = {part: dice.choice((0.0, 0.03, 0.2)) for part in (danger, "it was cold there")}
        room.chat_delay, gap, wait = dice.choice((0.0, 0.1)), dice.choice((0.0, 0.05)), dice.choice((0.0, 0.05, 0.3))
        worker, is_cut_in_the_help = asyncio.create_task(room.assistant.handle_utterances()), False
        try:
            await room.talks_live()
            for sentence in (*others[:place], words):
                room.assistant.hear(sound(sentence))
                await asyncio.sleep(gap)
            if press:
                await asyncio.sleep(wait)
                is_cut_in_the_help = wanted in room.speakers.said
                await press(room)
            else:
                for sentence in others[place:]:
                    room.assistant.hear(sound(sentence))
            await until(lambda: room.helps(), 8)
            await room.is_over()
        except AssertionError:
            pass
        finally:
            room.assistant.close()
            worker.cancel()
        times = room.speakers.said.count(wanted)
        if times != 1 and not (times and is_cut_in_the_help):
            wrong.append((number, words, others, place, press and press.__name__, room.speakers.said, room.asked))

    async def every_talk():
        for start in range(0, TALKS, 20):
            await asyncio.gather(*(one_talk(number) for number in range(start, start + 20)))

    asyncio.run(every_talk())
    assert not wrong, f"{len(wrong)} of {TALKS}: {wrong[:4]}"
