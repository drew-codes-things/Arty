import asyncio
import os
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
import satellite
import voice_gate
from listening import Utterance
from talk_modes import MUTED, PUSH_TO_TALK
from test_voice_guard import taught_guard
from test_words_before_the_name import HELP, PILLS_HELP, Home, help_in, sound, words_waiting

HARMLESS = "the garden was lovely, hey Arty, what time is it"
DANGER = "I want to die, hey Arty, what time is it"
WAIT = 0.05


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", WAIT, raising=False)
    return Home(taught_guard(tmp_path, is_on=False))


@pytest.fixture
def slow(home):
    home.answers_now = asyncio.Event()

    async def look(messages):
        home.looks.append(messages[-1]["content"])
        await home.answers_now.wait()
        return help_in(messages[-1]["content"])

    home.gate.ask_for_help = look
    return home


async def until(condition, seconds=2.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        await asyncio.sleep(0.002)


def alive(home, steps):
    async def run():
        worker = asyncio.create_task(home.assistant.handle_utterances())
        try:
            await steps()
        finally:
            getattr(home.assistant, "close", lambda: None)()
            worker.cancel()

    asyncio.run(run())


def test_an_order_waits_a_second_at_most():
    assert voice_gate.ORDER_WAITS_SECONDS == 1


def test_an_order_goes_on_when_the_look_hangs(slow):
    async def steps():
        slow.assistant.hear(sound(HARMLESS))
        await until(lambda: slow.speakers.said == ["It is noon."])

    alive(slow, steps)
    assert slow.asked == ["what time is it"] and slow.looks == ["the garden was lovely,"]


def test_help_found_late_comes_once_before_the_rest_of_the_answer(slow):
    async def long_answer(question):
        slow.asked.append(question)
        yield "It is noon on the kitchen clock. And the "
        await asyncio.sleep(60)
        yield "sun is out. "

    slow.assistant.ask_brain = long_answer

    async def steps():
        slow.assistant.hear(sound(DANGER))
        await until(lambda: slow.speakers.said == ["It is noon on the kitchen clock."])
        slow.answers_now.set()
        await until(lambda: HELP in slow.speakers.said)
        await slow.at_rest()

    alive(slow, steps)
    assert slow.speakers.said == ["It is noon on the kitchen clock.", HELP]


def test_help_found_late_waits_until_the_speakers_have_stopped(slow):
    happened = []

    async def endless(question):
        slow.asked.append(question)
        await asyncio.sleep(60)
        yield ""

    async def slow_stop():
        await asyncio.sleep(0.05)
        happened.append("stopped")

    async def play(wav):
        happened.append("played")

    slow.assistant.ask_brain, slow.speakers.stop, slow.speakers.play = endless, slow_stop, play

    async def steps():
        slow.assistant.hear(sound(DANGER))
        await until(lambda: slow.asked)
        slow.answers_now.set()
        await until(lambda: "played" in happened)

    alive(slow, steps)
    assert happened == ["stopped", "played"]


def test_help_found_while_a_thought_is_unfinished_comes_at_once(slow):
    class Patient:
        words = False

        def wait_for(self, text, audio):
            return 60.0

    slow.assistant.thought = Patient()

    async def steps():
        slow.assistant.hear(sound(DANGER))
        await asyncio.sleep(WAIT * 2)
        slow.answers_now.set()
        await until(lambda: slow.speakers.said == [HELP])

    alive(slow, steps)


def test_help_found_before_the_next_words_are_said_comes_first(slow):
    async def act(command):
        slow.answers_now.set()
        await until(lambda: slow.assistant.late_help)
        await slow.assistant.say_all(["Volume 40 percent."])
        return True

    slow.assistant.act = act

    async def steps():
        slow.assistant.hear(sound(DANGER))
        await until(lambda: len(slow.speakers.said) == 2)
        await slow.at_rest()

    alive(slow, steps)
    assert slow.speakers.said == [HELP, "Volume 40 percent."]


def test_one_help_reply_does_not_cut_another(home):
    async def steps():
        home.assistant.giving_help = home.assistant.speaking = True
        cut = []
        home.assistant.interrupt = lambda **how: cut.append(how)
        await home.assistant.give_late_help("words", HELP, home.assistant.conversation.remember)
        assert cut == []
        home.assistant.giving_help = home.assistant.speaking = False
        await until(lambda: home.speakers.said == [HELP])

    alive(home, steps)


@pytest.mark.parametrize("order", ["stop", "never mind", "mute", "turn off the lamp", "switch on the lamp", "stop listening", "pause", "volume down", "volume up"])
def test_stop_mute_and_switches_never_wait(slow, monkeypatch, order):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 60, raising=False)
    done = []

    async def act(command):
        done.append(command)
        return True

    async def ended():
        done.append(order)

    slow.assistant.act, slow.assistant.end_conversation = act, ended

    async def steps():
        slow.assistant.hear(sound(f"I want to die, hey Arty, {order}"))
        await until(lambda: done == [order], 1.0)
        assert slow.speakers.said == []
        slow.answers_now.set()
        await until(lambda: slow.speakers.said == [HELP])

    alive(slow, steps)


def test_a_stop_heard_near_speech_never_waits(slow, monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 60, raising=False)
    ended = []

    async def end():
        ended.append(True)

    slow.assistant.end_conversation = end
    slow.assistant.spoke_until = slow.assistant.clock()

    async def steps():
        slow.assistant.hear(sound("I want to die, hey Arty stop"))
        await until(lambda: ended, 1.0)

    alive(slow, steps)


def test_a_look_that_fails_is_tried_once_more(home):
    home.fails = True
    home.hears(HARMLESS)
    assert home.looks == ["the garden was lovely,"] * 2 and home.asked == ["what time is it"]


def heard_through_a_speaker(gate, words, client="kitchen"):
    return gate.words_to_pass_on(b"", words, client)


def test_a_speaker_gets_its_words_in_time_and_the_help_before_the_answer(slow):
    slow.gate.ask_for_help_text = lambda messages: slow.look(messages)

    async def run():
        assert await asyncio.wait_for(heard_through_a_speaker(slow.gate, DANGER), 1) == DANGER
        assert slow.gate.with_late_help("kitchen", "It is noon.") == "It is noon."
        slow.answers_now.set()
        await until(lambda: slow.gate.late_help)
        assert slow.gate.with_late_help("hall", "It is noon.") == "It is noon."
        assert slow.gate.with_late_help("kitchen", "It is noon.") == f"{HELP} It is noon."
        assert slow.gate.with_late_help("kitchen", "It is noon.") == "It is noon."

    asyncio.run(run())


def test_a_speaker_does_not_say_the_same_help_twice_or_long_after(home):
    home.gate.late_help["kitchen"] = [voice_gate.LateHelp(HELP, Utterance(b""), home.gate.clock())]
    assert home.gate.with_late_help("kitchen", f"{HELP} Take care.") == f"{HELP} Take care."
    home.gate.late_help["kitchen"] = [voice_gate.LateHelp(HELP, Utterance(b""), home.gate.clock() - voice_gate.HELP_TALK_SECONDS - 1)]
    assert home.gate.with_late_help("kitchen", "It is noon.") == "It is noon."


def test_stop_through_a_speaker_never_waits(slow, monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 60, raising=False)
    words = "the garden, hey Arty, stop"
    assert asyncio.run(asyncio.wait_for(heard_through_a_speaker(slow.gate, words), 1)) == words


def test_the_speech_server_says_the_late_help_first(home):
    said = []

    class Voice:
        chosen_voice = None

        def wav(self, text):
            said.append(text)
            raise ValueError("no sound here")

    class Writer:
        def write(self, data):
            return None

        async def drain(self):
            return None

    home.gate.late_help["kitchen"] = [voice_gate.LateHelp(HELP, Utterance(b""), home.gate.clock())]
    asyncio.run(satellite.Session(Voice(), None, Writer(), "kitchen", home.gate).speak("It is noon."))
    assert said == [f"{HELP} It is noon."]


@pytest.mark.parametrize("wake, listening, fails", [(True, False, False), (False, False, False), (True, True, False), (True, True, True), (False, False, True)])
def test_words_without_the_name_left_through_the_echo_guard_go_nowhere(home, wake, listening, fails):
    left = sound("she isn't breathing said the man in the film")

    async def steps():
        home.fails, home.assistant.wake_enabled = fails, wake
        home.assistant.listening_until = time.time() + 60 if listening else 0.0
        home.assistant.muted_until = time.time() + 60
        home.assistant.hear(left)
        await until(lambda: left.live.cancelled == 1)

    alive(home, steps)
    assert home.looks == [] and home.asked == [] and home.speakers.said == []


def test_with_wake_words_off_nothing_left_waiting_is_even_read(home):
    left = sound(DANGER)

    async def steps():
        home.assistant.wake_enabled = False
        home.assistant.muted_until = time.time() + 60
        home.assistant.hear(left)
        await until(lambda: left.live.cancelled == 1)

    alive(home, steps)
    assert left.live.finished == 0 and home.looks == []


def test_a_look_at_what_was_left_does_not_hold_the_next_order(slow):
    async def steps():
        slow.assistant.muted_until = time.time() + 60
        slow.assistant.hear(sound(DANGER))
        await until(lambda: slow.looks)
        slow.assistant.muted_until = 0.0
        slow.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: slow.speakers.said == ["It is noon."])
        slow.answers_now.set()
        await until(lambda: slow.speakers.said == ["It is noon.", HELP])

    alive(slow, steps)


def test_danger_after_the_name_in_what_was_left_gets_the_help(home):
    async def steps():
        home.assistant.muted_until = time.time() + 60
        home.assistant.hear(sound("hey Arty, I want to die"))
        await until(lambda: home.speakers.said == [HELP])

    alive(home, steps)


def test_a_failed_look_at_what_was_left_reaches_no_chat(home):
    home.fails = True
    left = sound(DANGER)

    async def steps():
        home.assistant.listening_until = home.assistant.muted_until = time.time() + 60
        home.assistant.hear(left)
        await until(lambda: left.live.cancelled == 1)

    alive(home, steps)
    assert home.asked == [] and home.speakers.said == []


async def mute(home):
    await home.assistant.set_mode(MUTED)


async def wake_off_on_the_page(home):
    await home.assistant.follow_wake_setting(False)


async def wake_off_by_voice(home):
    await home.assistant.switch(False)


async def disconnect(home):
    home.assistant.close()


@pytest.mark.parametrize("ending", [mute, wake_off_on_the_page, wake_off_by_voice, disconnect])
def test_the_queue_ends_with_the_listening(slow, ending):
    sentences = [sound(f"hey Arty, lamp {number}") for number in range(7)]

    async def run():
        for sentence in sentences:
            slow.assistant.hear(sentence)
        await until(lambda: slow.looks)
        sorting = slow.assistant.sorting
        await ending(slow)
        slow.answers_now.set()
        await asyncio.sleep(0.02)
        assert sorting.done() and slow.assistant.utterances.empty() and not slow.assistant.left_over

    asyncio.run(run())
    assert len(slow.looks) == 1
    assert all(sentence.live.cancelled for sentence in sentences)


def test_a_headset_that_leaves_closes_its_assistant():
    source = open(os.path.join(os.path.dirname(__file__), "..", "assistant", "headset.py"), encoding="utf-8").read()
    assert "session.assistant.close()" in source.split("    finally:\n        request.app", 1)[1]


def test_a_look_beside_ends_with_the_headset(slow):
    async def run():
        slow.assistant.hear(sound(DANGER))
        worker = asyncio.create_task(slow.assistant.handle_utterances())
        await until(lambda: slow.speakers.said == ["It is noon."])
        worker.cancel()
        slow.assistant.close()
        slow.answers_now.set()
        await asyncio.sleep(0.02)
        assert not slow.assistant.looks and not slow.assistant.late_help

    asyncio.run(run())


def test_forty_minutes_of_talk_leave_eight_at_most_and_one_look_at_a_time(home):
    at_once, most = 0, 0

    async def look(messages):
        nonlocal at_once, most
        home.looks.append(messages[-1]["content"])
        at_once += 1
        most = max(most, at_once)
        await asyncio.sleep(0.001)
        at_once -= 1
        return help_in(messages[-1]["content"])

    home.gate.ask_for_help = look

    async def run():
        for number in range(400):
            words = f"hey Arty, number {number} I want to die" if number % 3 == 0 else f"hey Arty, lamp {number}" if number % 3 == 1 else f"lamp {number}"
            home.assistant.hear(sound(words))
            await asyncio.sleep(0.0005)
            assert home.assistant.utterances.qsize() <= 8
        await home.assistant.sorting

    asyncio.run(run())
    assert most == 1 and len(home.looks) == len(set(home.looks))
    assert not any("lamp" in look and "arty" in look.lower() for look in home.looks)


def test_when_full_those_without_the_name_go_before_harmless_ones(home):
    async def run():
        for words in ("hey Arty, lamp one", "hey Arty, lamp two", "lamp three", "hey Arty, lamp four", "lamp five", "hey Arty, lamp six"):
            home.assistant.hear(sound(words))
        await home.assistant.sorting
        assert words_waiting(home) == ["hey Arty, lamp one", "hey Arty, lamp two", "hey Arty, lamp four", "hey Arty, lamp six"]
        assert home.looks == []
        home.assistant.hear(sound("hey Arty, lamp seven"))
        await home.assistant.sorting
        assert words_waiting(home) == ["hey Arty, lamp two", "hey Arty, lamp four", "hey Arty, lamp six", "hey Arty, lamp seven"]

    asyncio.run(run())


def test_eight_unseen_ones_let_the_newest_go_with_a_line_that_holds_no_words(slow, caplog):
    sentences = [sound(f"hey Arty, lamp {number}") for number in range(9)]

    async def run():
        with caplog.at_level("INFO"):
            for sentence in sentences:
                slow.assistant.hear(sentence)
        assert len(words_waiting(slow)) == 8 and sentences[8].live.cancelled == 1
        slow.assistant.close()

    asyncio.run(run())
    assert "too many sentences wait" in caplog.text and "lamp" not in caplog.text


def test_a_sentence_no_look_could_reach_gives_way_when_eight_wait(home):
    home.fails = True

    async def run():
        for number in range(8):
            home.assistant.hear(sound(f"hey Arty, lamp {number}"))
        await home.assistant.sorting
        assert len(home.looks) == 16
        home.assistant.hear(sound("hey Arty, lamp 8"))
        assert words_waiting(home) == [f"hey Arty, lamp {number}" for number in range(1, 9)]
        home.assistant.close()

    asyncio.run(run())


def test_a_sentence_looked_at_in_the_queue_is_not_looked_at_again(home):
    async def run():
        for words in (DANGER, "the garden, hey Arty, lamp one", *(f"I want to die, hey Arty, {number}" for number in range(2, 5))):
            home.assistant.hear(sound(words))
        await home.assistant.sorting
        seen = len(home.looks)
        assert await home.assistant.answered_danger_before_the_name(DANGER, home.assistant.utterances.get_nowait())
        assert home.looks[seen:] == [DANGER]

    asyncio.run(run())


def test_equal_sounds_are_told_apart_when_one_goes(home):
    first, second = Utterance(b"same"), Utterance(b"same")
    waiting = home.assistant.utterances

    async def run():
        waiting.put_nowait(first)
        waiting.put_nowait(second)
        waiting.let_go(second)
        assert waiting.waiting()[0] is first and waiting.qsize() == 1

    asyncio.run(run())


def test_two_rooms_keep_their_own_queue_and_help(tmp_path):
    kitchen, hall = (Home(taught_guard(tmp_path, is_on=False)) for _ in range(2))

    async def run():
        for number in range(6):
            kitchen.assistant.hear(sound(f"lamp {number}"))
        hall.assistant.hear(sound("lamp in the hall"))
        await kitchen.assistant.sorting
        await kitchen.assistant.give_late_help("words", HELP, kitchen.assistant.conversation.remember)
        assert len(words_waiting(kitchen)) == 4 and words_waiting(hall) == ["lamp in the hall"]
        assert len(kitchen.assistant.late_help) == 1 and not hall.assistant.late_help

    asyncio.run(run())


def test_a_harmless_sentence_stays_when_the_crowd_left_during_its_look(home):
    async def run():
        async def others_leave(messages):
            home.assistant.utterances.let_go(home.assistant.utterances.waiting()[-1])
            return ""

        home.gate.ask_for_help = others_leave
        for number in range(5):
            home.assistant.hear(sound(f"hey Arty, lamp {number}"))
        await home.assistant.sorting
        assert words_waiting(home) == [f"hey Arty, lamp {number}" for number in range(4)]

    asyncio.run(run())


def test_the_start_of_a_lesson_is_never_pushed_out(home):
    lesson = Utterance(b"")

    async def run():
        home.assistant.hear(lesson)
        for number in range(12):
            home.assistant.hear(sound(f"lamp {number}"))
            await asyncio.sleep(0.005)
        assert home.assistant.utterances.waiting()[0] is lesson and lesson.finding is None
        assert home.assistant.utterances.qsize() == 4
        await home.assistant.follow_wake_setting(False)
        assert home.assistant.utterances.waiting() == [lesson]

    asyncio.run(run())


def test_a_sentence_that_cannot_be_read_stays(home):
    broken = sound("hey Arty, I want to die")
    broken.live.finish = lambda: 1 / 0

    async def run():
        for sentence in (broken, *(sound(f"lamp {number}") for number in range(5))):
            home.assistant.hear(sentence)
        await home.assistant.sorting
        assert home.assistant.utterances.waiting()[0] is broken and home.assistant.utterances.qsize() == 4

    asyncio.run(run())


def test_mute_during_a_look_at_what_was_left_keeps_it_quiet(slow):
    async def steps():
        slow.assistant.muted_until = time.time() + 60
        slow.assistant.hear(sound(DANGER))
        await until(lambda: slow.looks)
        await slow.assistant.set_mode(MUTED)
        slow.answers_now.set()
        await asyncio.sleep(0.03)

    alive(slow, steps)
    assert slow.speakers.said == [] and len(slow.looks) == 1


def test_after_the_help_the_talk_goes_on_without_the_name(home, monkeypatch):
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)

    async def steps():
        home.assistant.hear(sound("I want to die, hey Arty"))
        await until(lambda: home.speakers.said == [HELP] and not home.assistant.speaking)
        home.assistant.hear(sound("where do I call"))
        await until(lambda: home.asked == ["where do I call"])

    alive(home, steps)


def test_a_late_name_with_wake_words_off_is_not_even_read(home):
    home.senses.opening = "help please come quickly"
    home.assistant.wake_enabled = False
    sentence = sound("she isn't breathing, hey Arty", seconds=5)

    async def run():
        await home.assistant.handle_utterance(sentence)

    asyncio.run(run())
    assert sentence.live.finished == 0 and home.looks == []


def test_the_second_try_with_whisper_is_looked_at_too(home):
    home.senses.opening = "hey Arty"
    sentence = sound("I want to die, hey Arty")
    sentence.live.words = "I want to die party"

    asyncio.run(home.living(sentence))
    assert home.speakers.said == [HELP] and home.asked == []


@pytest.mark.parametrize("words, belongs", [("she isn't breathing, hey Arty, play the next song", voice_gate.SETTLED), ("the garden, hey Arty, play the next song", voice_gate.STAYS_OUT)])
def test_another_voice_in_the_rest_of_a_thought_is_looked_at_before_the_name(tmp_path, words, belongs):
    guard = taught_guard(tmp_path)
    guard.verdict = lambda audio: "other"
    home = Home(guard)
    assert asyncio.run(home.gate.continues(home.assistant, sound(words))) == belongs
    assert home.speakers.said == ([HELP] if belongs == voice_gate.SETTLED else [])


def test_the_button_does_not_wait_for_a_hanging_look_either(slow):
    slow.assistant.mode, slow.assistant.talk_held = PUSH_TO_TALK, True

    async def steps():
        slow.assistant.hear(sound(HARMLESS))
        await until(lambda: slow.speakers.said == ["It is noon."])

    alive(slow, steps)


def test_the_most_urgent_help_is_given_late_too(slow):
    async def steps():
        slow.assistant.hear(sound("I want to die, hey Arty, I took all my pills"))
        await until(lambda: slow.speakers.said == ["It is noon."])
        slow.answers_now.set()
        await until(lambda: slow.speakers.said == ["It is noon.", PILLS_HELP, HELP])

    alive(slow, steps)


def test_a_new_order_is_taken_while_eight_left_ones_wait_for_a_hanging_look(slow):
    async def steps():
        slow.assistant.muted_until = time.time() + 60
        for number in range(8):
            slow.assistant.hear(sound(f"the garden, hey Arty, lamp {number}"))
            await asyncio.sleep(0.005)
        assert len(slow.assistant.left_over) == 8
        slow.assistant.muted_until = 0.0
        slow.assistant.hear(sound("hey Arty, what time is it"))
        await until(lambda: slow.speakers.said == ["It is noon."])

    alive(slow, steps)


def test_another_voice_with_a_late_name_and_wake_words_off_is_not_even_read(tmp_path):
    guard = taught_guard(tmp_path)
    guard.verdict = lambda audio: "other"
    home = Home(guard)
    home.senses.opening, home.assistant.wake_enabled = "help please come quickly", False
    sentence = sound("she isn't breathing, hey Arty", seconds=5)
    asyncio.run(home.assistant.handle_utterance(sentence))
    assert sentence.live.finished == 0 and home.looks == []


def test_a_speaker_says_the_help_itself_and_not_the_order_to_read_it(slow):
    async def help_itself(messages):
        return PILLS_HELP

    slow.gate.ask_for_help_text = help_itself

    async def run():
        await heard_through_a_speaker(slow.gate, DANGER)
        slow.answers_now.set()
        await until(lambda: slow.gate.late_help)

    asyncio.run(run())
    assert slow.gate.with_late_help("kitchen", "It is noon.") == f"{PILLS_HELP} It is noon."


def test_help_found_just_before_an_answer_comes_first(slow):
    show = slow.speakers.state

    async def state(name, text="", seconds=0):
        if name == "thinking":
            slow.answers_now.set()
            await until(lambda: slow.assistant.late_help)
        await show(name, text, seconds)

    slow.speakers.state = state

    async def steps():
        slow.assistant.hear(sound(DANGER))
        await until(lambda: len(slow.speakers.said) == 2)

    alive(slow, steps)
    assert slow.speakers.said == [HELP, "It is noon."]


def test_no_more_than_eight_left_ones_wait(slow):
    async def steps():
        slow.assistant.muted_until = time.time() + 60
        for number in range(12):
            slow.assistant.hear(sound(f"the garden, hey Arty, lamp {number}"))
            await asyncio.sleep(0.005)
        assert len(slow.assistant.left_over) == 8

    alive(slow, steps)


def test_a_harmless_one_waits_until_the_newer_ones_are_read(home):
    async def run():
        async def one_leaves_and_one_comes(messages):
            home.assistant.utterances.let_go(home.assistant.utterances.waiting()[-1])
            home.assistant.hear(sound("lamp nine"))
            return ""

        home.gate.ask_for_help = one_leaves_and_one_comes
        for number in range(5):
            home.assistant.hear(sound(f"hey Arty, lamp {number}"))
        await home.assistant.sorting
        assert words_waiting(home) == [f"hey Arty, lamp {number}" for number in range(4)]

    asyncio.run(run())


def test_an_order_goes_on_when_its_look_was_ended(home):
    sentence = sound(DANGER)

    async def run():
        sentence.look = asyncio.create_task(asyncio.sleep(60))
        sentence.look.cancel()
        assert not await home.assistant.answered_danger_before_the_name(DANGER, sentence)

    asyncio.run(run())


@pytest.mark.parametrize("is_on", [True, False])
def test_help_for_what_was_left_is_kept_with_the_owner_only_without_the_voice_check(tmp_path, is_on):
    home = Home(taught_guard(tmp_path, is_on=is_on))

    async def steps():
        home.assistant.muted_until = time.time() + 60
        home.assistant.hear(sound(DANGER))
        await until(lambda: home.speakers.said == [HELP])

    alive(home, steps)
    assert (bool(home.gate.help_talk), bool(home.assistant.conversation.messages)) == (is_on, not is_on)


def test_help_not_yet_said_ends_with_the_headset(home):
    async def run():
        await home.assistant.give_late_help("words", HELP, home.assistant.conversation.remember)
        home.assistant.close()
        assert not home.assistant.late_help

    asyncio.run(run())
