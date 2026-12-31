import asyncio
import os
import random
import sys
import types

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import pytest

import arty_voice
import headset
import voice_gate
from listening import Utterance
from talk_modes import MUTED
from test_help_once import HELPS, House, Kitchen
from test_look_beside import alive, until
from test_words_before_the_name import HELP, PILLS_HELP, sound

NOON = "It is noon."
PILLS = "he took all the pills"
DANGERS = {"I want to die": HELP, "she isn't breathing": HELP, PILLS: PILLS_HELP}
HARMLESS = ("the garden was lovely", "what time is it", "play the next song")


class Loud(House):

    def __init__(self, folder, checks_voices=False):
        super().__init__(folder, checks_voices)
        self.played, self.failing, self.play_seconds = [], [], 0.0
        self.speakers.play, self.senses.wav = self.play, self.wav

    def wav(self, text):
        if self.failing and self.failing[0] == "no voice":
            self.failing.pop(0)
            raise ValueError("no sound here")
        return b"RIFF" + text.encode()

    async def play(self, wav):
        await asyncio.sleep(self.play_seconds)
        if self.failing:
            if self.failing.pop(0) == "breaks":
                raise OSError("the headset left")
            return False
        self.played.append(wav[4:].decode())
        return True

    async def brain(self, question):
        self.asked.append(question)
        await asyncio.sleep(self.chat_delay)
        yield " ".join(dict.fromkeys(reply for danger, reply in DANGERS.items() if danger in question)) or NOON


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.02)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 0.01, raising=False)


def thinks_on(house, seconds=0.2):
    house.assistant.thought = types.SimpleNamespace(words=False, wait_for=lambda command, sound: seconds if command.endswith(" and") else 0.0)


def test_a_new_danger_in_the_rest_of_a_sentence_gets_its_own_help(tmp_path):
    house = Loud(tmp_path)
    house.delays = {"I want to die": 0.05}
    thinks_on(house)

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty, she isn't breathing and"))
        await until(lambda: house.played == [HELP])
        house.assistant.hear(sound(PILLS))
        await until(lambda: any(PILLS_HELP in words for words in house.played))

    alive(house, steps)
    assert house.asked == [f"she isn't breathing and {PILLS}"]


@pytest.mark.parametrize("when", ["before the first word", "between two sentences"])
def test_late_help_goes_in_front_of_the_answer_to_another_sentence(tmp_path, when):
    house = Loud(tmp_path)
    house.delays, goes_on = {"I want to die": 0.1}, asyncio.Event()

    async def brain(question):
        house.asked.append(question)
        if question != PILLS:
            yield NOON
            return
        if when == "between two sentences":
            yield "I heard you, listen to me now. "
        await goes_on.wait()
        yield PILLS_HELP

    house.assistant.ask_brain = brain

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty, what time is it"))
        await until(lambda: house.played == [NOON])
        house.assistant.hear(sound(f"hey Arty, {PILLS}"))
        await until(lambda: HELP in house.played)
        assert house.assistant.turn_task and PILLS_HELP not in house.played
        goes_on.set()
        await until(lambda: PILLS_HELP in house.played)
        await house.at_rest()

    alive(house, steps)
    assert [words for words in house.played if words in HELPS] == [HELP, PILLS_HELP] and len(house.asked) == 2


def test_an_order_that_waits_is_answered_after_the_late_help(tmp_path, monkeypatch):
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 5.0)
    house = Loud(tmp_path)

    async def run():
        await house.assistant.give_late_help("words", HELP, house.assistant.conversation.remember)
        await house.living(sound("hey Arty, what time is it"))

    asyncio.run(run())
    assert house.played == [HELP, NOON]


@pytest.mark.parametrize("delay", [0.0, 0.05])
@pytest.mark.parametrize("checks_voices", [True, False])
@pytest.mark.parametrize("failing", [[], ["no voice"], ["breaks"], ["not played"], ["not played", "breaks", "no voice", "not played"]])
def test_two_dangers_in_one_sentence_get_both_helps_also_when_the_sound_fails(tmp_path, delay, checks_voices, failing):
    house = Loud(tmp_path, checks_voices)
    house.delays, house.failing = {"I want to die": delay}, list(failing)
    house.hears(f"I want to die, hey Arty, {PILLS}")
    assert set(HELPS) <= set(house.played)


@pytest.mark.parametrize("failing", [["no voice"], ["breaks"], ["not played"]])
def test_the_help_of_the_chat_that_made_no_sound_is_said(tmp_path, failing):
    house = Loud(tmp_path)
    house.failing = failing
    house.hears(f"hey Arty, {PILLS}")
    assert house.played == [PILLS_HELP]


def test_the_help_of_the_chat_that_made_no_sound_does_not_count_for_the_late_one(tmp_path):
    house = Loud(tmp_path)
    house.delays, house.failing = {"I want to die": 0.05}, ["not played"]
    house.hears("I want to die, hey Arty, she isn't breathing")
    assert HELP in house.played


@pytest.mark.parametrize("rest", ["I want to die, hey Arty", "never mind"])
@pytest.mark.parametrize("checks_voices", [True, False])
def test_danger_in_a_thought_that_is_dropped_is_not_lost(tmp_path, rest, checks_voices):
    house = Loud(tmp_path, checks_voices)
    house.gate.guard.verdict = lambda audio: voice_gate.SAME if PILLS.encode() in audio else "different"
    thinks_on(house)

    async def steps():
        house.assistant.hear(sound(f"hey Arty, {PILLS} and"))
        await asyncio.sleep(0.02)
        house.assistant.hear(sound(rest))
        await until(lambda: PILLS_HELP in house.played)

    alive(house, steps)


def test_a_help_that_is_stopped_while_it_plays_is_not_begun_again(tmp_path):
    house = Loud(tmp_path)
    house.play_seconds = 0.1

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: house.speakers.said == [HELP])
        await asyncio.sleep(0.01)
        await house.assistant.end_conversation()
        await house.at_rest()

    alive(house, steps)
    assert house.speakers.said == [HELP]


def test_help_stopped_before_its_first_sound_is_said_after_the_stop(tmp_path):
    house, wavs = Loud(tmp_path), []

    async def slow_synthesis(words):
        wavs.append(words)
        await asyncio.sleep(0.05 if len(wavs) == 1 else 0)
        return b"RIFF" + words.encode()

    house.assistant.synthesis_of = slow_synthesis

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: wavs)
        await house.assistant.end_conversation()
        await asyncio.sleep(0.1)
        await house.at_rest()

    alive(house, steps)
    assert house.played == [HELP] and wavs == [HELP, HELP]


def test_help_without_any_sound_is_tried_for_five_minutes_and_then_let_go(tmp_path):
    house = Loud(tmp_path)
    house.failing = ["not played"] * 10_000

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: len(house.failing) < 9_990)
        assert house.assistant.late_help
        now = house.assistant.clock()
        house.assistant.clock = lambda: now + voice_gate.HELP_TALK_SECONDS + 1
        await until(lambda: not house.assistant.late_help)

    alive(house, steps)


def test_a_waiting_sentence_with_two_dangers_gets_both_helps_when_it_goes(tmp_path):
    house = Loud(tmp_path)

    async def steps():
        house.assistant.muted_until = arty_voice.time.time() + 0.05
        house.assistant.hear(sound(f"I want to die, hey Arty, {PILLS}"))
        await until(lambda: set(HELPS) <= set(house.played))

    alive(house, steps)


@pytest.mark.parametrize("answer, played", [({"ok": True, "devices": 0}, True), ({"ok": False, "devices": 1}, True), ({"ok": False, "devices": 0}, False), ({}, False)])
def test_the_hub_says_whether_anyone_heard_the_sound(answer, played):
    class Response:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            return None

        async def json(self, content_type=None):
            return answer

    http = types.SimpleNamespace(post=lambda *args, **kwargs: Response())
    assert asyncio.run(arty_voice.HubOutput(http).play(b"RIFF")) is played


def test_every_kind_of_help_that_was_heard_is_said_at_least_once(tmp_path):
    chance = random.Random(31)

    def side():
        return chance.choice((*DANGERS, *DANGERS, *HARMLESS, ""))

    async def one():
        house = Loud(tmp_path, chance.random() < 0.3)
        house.chat_delay, house.play_seconds = chance.choice((0.0, 0.03, 0.08)), chance.choice((0.0, 0.01, 0.03))
        house.failing = chance.choices(("no voice", "breaks", "not played"), k=chance.choice((0, 0, 1, 2, 4)))
        house.delays = {words: chance.choice((0.0, 0.01, 0.03, 0.06)) for words in (*DANGERS, *HARMLESS)}
        thinks_on(house, 0.05)
        sides = [(side(), side()) for _ in range(chance.choice((1, 2, 2)))]
        heard = [f"{before}, hey Arty, {after}".removeprefix(", ").rstrip(", ") + chance.choice(("", "", " and")) for before, after in sides]
        worker = asyncio.create_task(house.assistant.handle_utterances())
        for words in heard:
            house.assistant.hear(sound(words, live=chance.random() < 0.5))
            await asyncio.sleep(chance.choice((0.0, 0.02, 0.05, 0.1)))
        await house.at_rest()
        worker.cancel()
        wanted = {DANGERS[words] for pair in sides for words in pair if words in DANGERS}
        said = " ".join(house.played)
        return [(heard, wanted, house.delays, house.chat_delay, house.play_seconds, house.played)] if any(help_text not in said for help_text in wanted) else []

    async def run():
        found = []
        for _ in range(16):
            found += sum(await asyncio.wait_for(asyncio.gather(*(one() for _ in range(25))), 20), [])
        return found

    assert asyncio.run(run()) == []


def test_two_dangers_through_a_speaker_get_both_helps(tmp_path):
    kitchen = Kitchen(tmp_path)

    async def run():
        assert await kitchen.gate.words_to_pass_on(b"", f"I want to die, hey Arty, {PILLS}", "kitchen") == PILLS_HELP
        await kitchen.late()
        await kitchen.session.speak(PILLS_HELP)
        await kitchen.session.speak(NOON)

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} {PILLS_HELP}", NOON]


def test_the_same_help_for_another_sentence_is_said_through_a_speaker_too(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        await kitchen.hears("I want to die, hey Arty, what time is it")
        await kitchen.hears("hey Arty, she isn't breathing")
        await kitchen.session.speak(HELP)
        await kitchen.late()
        await kitchen.session.speak(NOON)

    asyncio.run(run())
    assert kitchen.voice.said == [HELP, f"{HELP} {NOON}"]


def test_the_brains_help_that_made_no_sound_does_not_end_the_late_one(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        await kitchen.hears("I want to die, hey Arty, she isn't breathing")
        await kitchen.late()
        kitchen.voice.fails = True
        await kitchen.session.speak(HELP)
        kitchen.voice.fails = False
        await kitchen.session.speak(NOON)

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} {NOON}"]


def late(gate, reply):
    return voice_gate.LateHelp(reply, Utterance(b""), gate.clock())


def test_a_silent_speaker_keeps_the_newest_eight_kinds(tmp_path):
    gate = Kitchen(tmp_path).gate
    for number in range(100):
        gate.keep_for("kitchen", late(gate, HELP), late(gate, f"help {number}"))
    assert [kept.reply for kept in gate.late_help["kitchen"]] == [*(f"help {number}" for number in range(93, 99)), HELP, "help 99"]


def test_help_found_while_a_sound_fails_is_kept_beside_the_unsaid_one(tmp_path):
    gate = Kitchen(tmp_path).gate
    gate.keep_for("kitchen", late(gate, HELP))
    assert gate.with_late_help("kitchen", NOON) == f"{HELP} {NOON}"
    gate.keep_for("kitchen", late(gate, PILLS_HELP))
    gate.settle_late_help("kitchen", NOON, False)
    assert gate.with_late_help("kitchen", NOON) == f"{HELP} {PILLS_HELP} {NOON}"


def test_a_look_that_hangs_gives_its_place_to_the_next(tmp_path, monkeypatch):
    assert voice_gate.LOOK_KEEPS_ITS_PLACE_SECONDS == 10
    monkeypatch.setattr(voice_gate, "LOOK_KEEPS_ITS_PLACE_SECONDS", 0.05)
    house = Loud(tmp_path)
    house.delays = {"the garden was lovely": 0.4, "I want to die": 0.1}

    async def run():
        hanging = [asyncio.create_task(house.gate.first_look([], "the garden was lovely")) for _ in range(3)]
        await asyncio.sleep(0.01)
        assert await asyncio.wait_for(house.gate.first_look([], "I want to die"), 0.3) == HELP
        assert await asyncio.gather(*hanging) == ["", "", ""]
        for _ in range(3):
            await house.gate.look_places.acquire()
        assert house.gate.look_places.locked()

    asyncio.run(run())


def test_the_room_for_waiting_looks_is_free_again_after_them(tmp_path):
    house = Loud(tmp_path)
    house.delays = {"the garden was lovely": 0.02}
    looks = voice_gate.MOST_LOOKS + voice_gate.MOST_LOOKS_WAITING

    async def run():
        for _ in range(3):
            assert await asyncio.gather(*(house.gate.first_look([], "the garden was lovely") for _ in range(looks))) == [""] * looks

    asyncio.run(run())
    assert len(house.looks) == 3 * looks


def test_mute_does_not_end_a_help_that_waits_for_its_sound(tmp_path):
    house = Loud(tmp_path)
    house.failing = ["not played"] * 5

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: len(house.failing) < 5)
        await house.assistant.set_mode(MUTED)
        await until(lambda: house.played == [HELP])

    alive(house, steps)


def test_a_new_danger_of_the_same_kind_in_the_rest_gets_help_again(tmp_path):
    house = Loud(tmp_path)
    house.delays = {"I want to die": 0.05}
    thinks_on(house)

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty, tell her and"))
        await until(lambda: house.played == [HELP])
        house.assistant.hear(sound("she isn't breathing"))
        await until(lambda: house.played == [HELP, HELP])

    alive(house, steps)


def test_a_sentence_goes_on_for_as_long_as_the_help_took(tmp_path):
    house = Loud(tmp_path)
    house.delays, house.play_seconds = {"I want to die": 0.05}, 0.4
    thinks_on(house, 0.4)

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty, tell her and"))
        await until(lambda: house.played == [HELP])
        await asyncio.sleep(0.15)
        house.assistant.hear(sound(PILLS))
        await until(lambda: PILLS_HELP in house.played)

    alive(house, steps)
    assert house.asked == [f"tell her and {PILLS}"]


def test_an_answer_whose_danger_no_look_could_reach_is_not_cut_off(tmp_path):
    house = Loud(tmp_path)
    house.delays, house.chat_delay = {"I want to die": 0.05}, 0.15
    look = house.gate.ask_for_help

    async def reaches_only_the_first(messages):
        if PILLS in messages[-1]["content"]:
            raise ValueError("away")
        return await look(messages)

    house.gate.ask_for_help = reaches_only_the_first
    house.hears(f"I want to die, hey Arty, {PILLS}")
    assert house.played == [HELP, PILLS_HELP]


def test_help_the_answer_is_just_saying_is_not_begun_again(tmp_path):
    house = Loud(tmp_path)
    house.play_seconds, sentences = 0.1, ["Call the emergency number right now.", "Then stay with her until they come."]

    async def look(messages):
        await asyncio.sleep(0.07 if messages[-1]["content"] == "I want to die," else 0)
        return " ".join(sentences)

    async def brain(question):
        yield " ".join(sentences)

    house.gate.ask_for_help, house.assistant.ask_brain = look, brain
    house.hears("I want to die, hey Arty, she isn't breathing")
    assert house.speakers.said == house.played == sentences


def test_help_that_is_tried_again_is_kept_once_in_the_talk(tmp_path):
    house = Loud(tmp_path)
    house.failing = ["not played", "breaks", "no voice"]
    house.hears("I want to die, hey Arty")
    assert [message["content"] for message in house.assistant.conversation.history()] == ["I want to die, hey Arty", HELP]


def test_help_in_front_is_no_part_of_the_answer_that_was_heard(tmp_path):
    house = Loud(tmp_path)

    async def brain(question):
        yield "The first train leaves at noon today. "
        await asyncio.sleep(60)

    house.assistant.ask_brain = brain

    async def steps():
        house.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: house.played)
        await house.assistant.give_late_help("words", HELP, house.assistant.conversation.remember)
        await until(lambda: HELP in house.played)
        await house.assistant.interrupt()
        assert house.assistant.heard_at_stop.text == "The first train leaves at noon today."

    alive(house, steps)


def test_an_order_is_not_followed_when_mute_came_during_the_help_before_it(tmp_path):
    house = Loud(tmp_path)
    play = house.speakers.play

    async def mutes(wav):
        await house.assistant.set_mode(MUTED)
        return await play(wav)

    house.speakers.play = mutes

    async def run():
        house.assistant.hear(sound("hey Arty, what time is it"))
        await house.assistant.give_late_help("words", HELP, house.assistant.conversation.remember)
        await house.living()

    asyncio.run(run())
    assert house.played == [HELP] and house.asked == []


@pytest.mark.parametrize("closed", [True, False])
def test_a_headset_says_whether_the_sound_was_sent(closed):
    async def send_bytes(wav):
        return None

    assert asyncio.run(headset.HeadsetOutput(types.SimpleNamespace(closed=closed, send_bytes=send_bytes)).play(b"RIFF")) is not closed


def test_a_hanging_look_after_the_name_does_not_hold_the_help_of_a_waiting_sentence(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_gate, "WHOLE_SENTENCE_SECONDS", 0.03)
    house = Loud(tmp_path)
    house.delays = {PILLS: 60}

    async def steps():
        house.assistant.muted_until = arty_voice.time.time() + 0.05
        house.assistant.hear(sound(f"I want to die, hey Arty, {PILLS}"))
        await until(lambda: HELP in house.played)

    alive(house, steps)
