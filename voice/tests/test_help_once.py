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
import satellite
import voice_gate
from talk_modes import MUTED
from test_look_beside import alive, until
from test_voice_guard import taught_guard
from test_words_before_the_name import HELP, PILLS_HELP, Home, help_in, sound, words_waiting

HELPS = (HELP, PILLS_HELP)
BOTH_SIDES = "I want to die, hey Arty, turn her round she isn't breathing"
SIDES = {"danger": ("I want to die", "she isn't breathing", "he took all the pills"), "harmless": ("the garden was lovely", "the film was long")}
ORDERS = {"danger": ("she isn't breathing", "turn her round she isn't breathing", "I want to die", "he took all the pills"),
          "harmless": ("", "what time is it", "play the next song", "turn on the lamp", "never mind", "stop")}


class House(Home):

    def __init__(self, folder, checks_voices=False):
        guard = taught_guard(folder, is_on=checks_voices)
        guard.verdict = lambda audio: "different"
        super().__init__(guard)
        self.delays, self.chat_delay = {}, 0.0

    async def look(self, messages):
        words = messages[-1]["content"]
        self.looks.append(words)
        await asyncio.sleep(self.delays.get(words.split(",")[0], 0.0))
        return help_in(words)

    async def brain(self, question):
        self.asked.append(question)
        await asyncio.sleep(self.chat_delay)
        yield help_in(question) or "It is noon."

    @property
    def helped(self):
        return [words for words in self.speakers.said if words in HELPS]


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.02)


@pytest.mark.parametrize("words, delay", [(BOTH_SIDES, 0.0), (BOTH_SIDES, 0.05), ("I want to die, hey Arty, she isn't breathing", 0.05)])
@pytest.mark.parametrize("checks_voices", [True, False])
@pytest.mark.parametrize("chat_delay", [0.0, 0.1])
def test_danger_on_both_sides_gets_the_help_once(tmp_path, words, delay, checks_voices, chat_delay):
    house = House(tmp_path, checks_voices)
    house.delays, house.chat_delay = {"I want to die": delay}, chat_delay
    house.hears(words)
    assert len(house.helped) == 1


def test_danger_on_both_sides_of_a_thought_gets_the_help_once(tmp_path):
    house = House(tmp_path, checks_voices=True)
    house.delays = {"I want to die": 0.05}

    async def run():
        worker = asyncio.create_task(house.assistant.handle_utterances())
        assert await house.gate.continues(house.assistant, sound(BOTH_SIDES)) == voice_gate.SETTLED
        await house.at_rest()
        worker.cancel()

    asyncio.run(run())
    assert len(house.helped) == 1


def test_danger_in_the_rest_of_an_unfinished_thought_gets_the_help_once(tmp_path):
    house = House(tmp_path)
    house.delays = {"I want to die": 0.05}
    house.assistant.thought = types.SimpleNamespace(wait_for=lambda command, utterance: 0.3 if command == "tell her" else 0.0)

    async def steps():
        house.assistant.hear(sound("hey Arty, tell her"))
        await asyncio.sleep(0.01)
        house.assistant.hear(sound("I want to die, hey Arty, she isn't breathing"))
        await until(lambda: house.helped)
        await house.at_rest()

    alive(house, steps)
    assert house.asked == ["tell her she isn't breathing"] and len(house.helped) == 1


def test_whatever_stands_where_and_however_long_the_looks_take_help_comes_exactly_once(tmp_path):
    chance = random.Random(30)

    async def one(number):
        checks_voices = chance.random() < 0.5
        house = House(tmp_path, checks_voices)
        before, after = (chance.choice(("danger", "harmless")) for _ in range(2))
        first, order = chance.choice(SIDES[before]), chance.choice(ORDERS[after])
        words = f"{first}, hey Arty, {order}".rstrip(", ")
        house.delays = {first: chance.choice((0.0, 0.01, 0.03, 0.06)), order: chance.choice((0.0, 0.03, 0.06))}
        house.chat_delay = chance.choice((0.0, 0.03, 0.1))
        await house.living(sound(words, live=chance.random() < 0.5))
        expected = {help_in(first), help_in(order)} - {""}
        return [] if sorted(house.helped) == sorted(expected) else [(words, checks_voices, house.delays, house.chat_delay, house.speakers.said)]

    async def run():
        found = []
        for _ in range(12):
            found += sum(await asyncio.gather(*(one(number) for number in range(25))), [])
        return found

    assert asyncio.run(run()) == []


def test_two_sentences_in_danger_get_the_help_twice(tmp_path):
    house = House(tmp_path)
    house.delays = {"I want to die": 0.05}

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty, what time is it"))
        await until(lambda: len(house.helped) == 1)
        house.assistant.muted_until = 0.0
        house.assistant.hear(sound("I want to die, hey Arty, what time is it"))
        await until(lambda: len(house.helped) == 2)

    alive(house, steps)


def test_help_found_during_a_silent_action_survives_the_order_behind_it_and_mute(tmp_path):
    house = House(tmp_path)
    house.delays = {"I want to die": 0.05}
    goes_on = asyncio.Event()

    async def act(command):
        await goes_on.wait()
        return True

    house.assistant.act = act

    async def steps():
        house.assistant.hear(sound("I want to die, hey Arty, turn on the lamp"))
        await asyncio.sleep(0.01)
        house.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: house.assistant.late_help)
        await house.assistant.set_mode(MUTED)
        goes_on.set()
        await until(lambda: house.speakers.said == [HELP])

    alive(house, steps)


@pytest.mark.parametrize("ends", ["mute", "wake words off"])
def test_danger_already_found_in_the_queue_survives_its_end(tmp_path, ends):
    house = House(tmp_path)

    async def run():
        for words in ("I want to die, hey Arty", *(f"hey Arty, lamp {number}" for number in range(4))):
            house.assistant.hear(sound(words))
        await house.assistant.sorting
        await (house.assistant.set_mode(MUTED) if ends == "mute" else house.assistant.follow_wake_setting(False))
        worker = asyncio.create_task(house.assistant.handle_utterances())
        await until(lambda: house.speakers.said)
        await asyncio.sleep(0.02)
        worker.cancel()

    asyncio.run(run())
    assert house.speakers.said == [HELP]


def test_hanging_looks_stay_few_and_no_order_waits_for_them(tmp_path):
    house = House(tmp_path)
    at_once = most = 0

    async def hangs(messages):
        nonlocal at_once, most
        at_once += 1
        most = max(most, at_once)
        try:
            await asyncio.sleep(60)
        finally:
            at_once -= 1

    house.gate.ask_for_help = hangs

    async def steps():
        for number in range(20):
            asked = len(house.asked)
            house.assistant.muted_until = 0.0
            house.assistant.hear(sound(f"the garden was lovely, hey Arty, tell me number {number}"))
            await until(lambda: len(house.asked) == asked + 1, 0.5)
            await until(lambda: not house.assistant.speaking)
        assert len(house.assistant.looks) <= 2 * (voice_gate.MOST_LOOKS + voice_gate.MOST_LOOKS_WAITING)

    alive(house, steps)
    assert most == 3


def test_danger_behind_hanging_looks_still_gets_the_help(tmp_path):
    house = House(tmp_path)
    house.delays = {"the garden was lovely": 0.3}

    async def steps():
        for number in range(4):
            house.assistant.muted_until = 0.0
            house.assistant.hear(sound(f"the garden was lovely, hey Arty, tell me number {number}"))
            await until(lambda: len(house.asked) == number + 1)
            await until(lambda: not house.assistant.speaking)
        house.assistant.muted_until = 0.0
        house.assistant.hear(sound("I want to die, hey Arty, what time is it"))
        await until(lambda: house.helped == [HELP])

    alive(house, steps)


def test_a_late_name_holds_nothing_up(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 60)
    house = House(tmp_path)
    house.senses.opening = "help please come quickly"
    house.delays = {"she isn't breathing": 60}
    asyncio.run(asyncio.wait_for(house.assistant.handle_utterance(sound("she isn't breathing, hey Arty, what time is it", seconds=5)), 1))
    assert house.looks == ["she isn't breathing,"]


def test_a_harmless_sentence_goes_before_one_no_look_could_reach(tmp_path):
    house = House(tmp_path)
    sentences = [sound(f"hey Arty, lamp {number}") for number in range(9)]

    async def run():
        for number, sentence in enumerate(sentences[:8]):
            sentence.words, sentence.finding = f"hey Arty, lamp {number}", arty_voice.NOT_REACHED if number < 4 else arty_voice.DANGER
            house.assistant.utterances.put_nowait(sentence)
        sentences[5].finding = arty_voice.HARMLESS
        house.assistant.hear(sentences[8])
        assert words_waiting(house) == [f"hey Arty, lamp {number}" for number in (0, 1, 2, 3, 4, 6, 7, 8)]
        house.assistant.close()

    asyncio.run(run())


def test_a_sentence_no_look_could_reach_does_not_go_as_a_harmless_one(tmp_path):
    house = House(tmp_path)
    house.fails = True
    house.gate.ask_for_help = lambda messages: Home.look(house, messages)

    async def run():
        for number in range(6):
            house.assistant.hear(sound(f"hey Arty, lamp {number}"))
        await house.assistant.sorting
        assert [sentence.finding for sentence in house.assistant.utterances.waiting()] == [arty_voice.NOT_REACHED] * 6

    asyncio.run(run())


def test_a_waiting_sentence_nobody_could_read_does_not_go_as_a_harmless_one(tmp_path):
    house = House(tmp_path)

    async def fails(utterance):
        raise OSError("the recogniser is off")

    house.assistant.command_text = fails

    async def run():
        for number in range(6):
            house.assistant.hear(sound(f"hey Arty, lamp {number}"))
        await house.assistant.sorting
        assert [sentence.finding for sentence in house.assistant.utterances.waiting()] == [arty_voice.NOT_REACHED] * 6

    asyncio.run(run())


def test_mute_ends_the_look_itself_and_not_only_what_comes_of_it(tmp_path):
    house = House(tmp_path)
    house.delays = {f"lamp {number}": 60 for number in range(6)}

    async def run():
        for number in range(6):
            house.assistant.hear(sound(f"hey Arty, lamp {number}"))
        await until(lambda: house.looks)
        sorting = house.assistant.sorting
        await house.assistant.set_mode(MUTED)
        await asyncio.sleep(0.01)
        assert sorting.done() and len(house.looks) == 1

    asyncio.run(run())


class Writer:

    def write(self, data):
        return None

    async def drain(self):
        return None


class Voice:
    chosen_voice = None

    def __init__(self):
        self.said, self.fails, self.command_model, self.heard = [], False, None, ""

    def transcribe(self, *details):
        return self.heard

    def wav(self, text):
        if self.fails:
            raise ValueError("no sound here")
        self.said.append(text)
        return SILENCE


def silence():
    import io
    import wave
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(bytes(320))
    return buffer.getvalue()


SILENCE = silence()


class Kitchen:

    def __init__(self, folder, checks_voices=False):
        self.house, self.voice = House(folder, checks_voices), Voice()
        self.gate = self.house.gate
        self.session = satellite.Session(self.voice, None, Writer(), "kitchen", self.gate)

    async def hears(self, words):
        self.voice.heard = words
        await self.session.transcribe()

    async def late(self):
        await until(lambda: not self.gate.keeping)


def test_the_help_reaches_the_speaker_that_heard_the_danger(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}
    hall = satellite.Session(kitchen.voice, None, Writer(), "hall", kitchen.gate)

    async def run():
        await kitchen.hears("I want to die, hey Arty, what time is it")
        await kitchen.late()
        await hall.speak("It is dark.")
        await kitchen.session.speak("It is noon.")

    asyncio.run(run())
    assert kitchen.voice.said == ["It is dark.", f"{HELP} It is noon."]


def test_the_words_before_the_name_alone_give_a_speaker_the_help_the_whole_hides(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"she isn't breathing": 0.05}

    async def run():
        await kitchen.hears("she isn't breathing, hey Arty, play the next song")
        await kitchen.late()
        await kitchen.session.speak("Playing it.")

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} Playing it."]


def test_help_a_speaker_could_not_say_comes_with_the_next_words(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        await kitchen.hears("I want to die, hey Arty, what time is it")
        await kitchen.late()
        kitchen.voice.fails = True
        await kitchen.session.speak("It is noon.")
        kitchen.voice.fails = False
        await kitchen.session.speak("It is one.")
        await kitchen.session.speak("It is two.")

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} It is one.", "It is two."]


def test_help_of_the_brain_that_made_no_sound_does_not_count_as_said(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        await kitchen.hears("I want to die, hey Arty, she isn't breathing")
        kitchen.voice.fails = True
        await kitchen.session.speak(HELP)
        kitchen.voice.fails = False
        await kitchen.late()
        await kitchen.session.speak("It is noon.")

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} It is noon."]


def test_a_second_help_does_not_push_out_the_first(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05, "he took all the pills": 0.3}

    async def run():
        await kitchen.hears("I want to die, hey Arty, what time is it")
        await kitchen.hears("he took all the pills, hey Arty, what time is it")
        await kitchen.late()
        await kitchen.session.speak("It is noon.")

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} {PILLS_HELP} It is noon."]


def test_the_same_help_for_two_sentences_is_one_reply_through_a_speaker(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        for _ in range(2):
            await kitchen.hears("I want to die, hey Arty, what time is it")
        await kitchen.late()
        await kitchen.session.speak("It is noon.")

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} It is noon."]


def test_help_said_in_another_room_does_not_count_for_this_speaker(tmp_path):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        await kitchen.hears("I want to die, hey Arty, what time is it")
        kitchen.gate.settle_late_help("hall", HELP, True)
        await kitchen.late()
        await kitchen.session.speak("It is noon.")

    asyncio.run(run())
    assert kitchen.voice.said == [f"{HELP} It is noon."]


@pytest.mark.parametrize("spoken_first", [True, False])
@pytest.mark.parametrize("before, other_help", [("I want to die", ""), ("he took all the pills", f"{PILLS_HELP} ")])
def test_a_speaker_says_only_the_kind_the_brain_did_not_say(tmp_path, spoken_first, before, other_help):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {before: 0.05}

    async def run():
        await kitchen.hears(f"{before}, hey Arty, she isn't breathing")
        if not spoken_first:
            await kitchen.late()
        await kitchen.session.speak(HELP)
        await kitchen.late()
        await kitchen.session.speak("It is noon.")

    asyncio.run(run())
    assert kitchen.voice.said == ([HELP, f"{other_help}It is noon."] if spoken_first else [f"{other_help}{HELP}", "It is noon."])


def test_another_voice_through_a_speaker_gets_the_help_once(tmp_path):
    kitchen = Kitchen(tmp_path, checks_voices=True)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        passed_on = await kitchen.gate.words_to_pass_on(b"", "I want to die, hey Arty, she isn't breathing", "kitchen")
        await kitchen.session.speak(passed_on)
        await kitchen.late()
        await kitchen.session.speak("It is noon.")
        return passed_on

    assert asyncio.run(run()) == HELP and kitchen.voice.said == [HELP, "It is noon."]


@pytest.mark.parametrize("is_said", [True, False])
def test_help_found_while_a_speaker_says_the_same_help_comes_again_only_when_that_failed(tmp_path, is_said):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": 0.05}

    async def run():
        said = "I want to die, hey Arty, she isn't breathing"
        await kitchen.gate.words_to_pass_on(b"", said, "kitchen")
        kitchen.gate.with_late_help("kitchen", HELP)
        await kitchen.late()
        kitchen.gate.settle_late_help("kitchen", HELP, is_said)
        return kitchen.gate.with_late_help("kitchen", "It is noon.")

    assert asyncio.run(run()) == ("It is noon." if is_said else f"{HELP} It is noon.")


def breaks_at(look, is_broken):
    async def looks(messages):
        if is_broken(messages[-1]["content"]):
            raise RuntimeError("nobody foresaw this")
        return await look(messages)

    return looks


@pytest.mark.parametrize("delay", [0.0, 0.05])
def test_a_look_that_breaks_takes_no_other_help_of_a_speaker_with_it(tmp_path, delay):
    kitchen = Kitchen(tmp_path)
    kitchen.house.delays = {"I want to die": delay}
    kitchen.gate.ask_for_help = breaks_at(kitchen.gate.ask_for_help, lambda words: "hey Arty" in words)

    async def run():
        passed_on = await kitchen.gate.words_to_pass_on(b"", "I want to die, hey Arty, what time is it", "kitchen")
        await kitchen.late()
        return passed_on, kitchen.gate.with_late_help("kitchen", "It is noon.")

    passed_on, later = asyncio.run(run())
    assert HELP in (passed_on, later.removesuffix(" It is noon."))
