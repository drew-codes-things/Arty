import asyncio
import itertools
import os
import sys
import time
import types

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, "..", "assistant"), HERE]
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import pytest

import arty_voice
import duplex_talk
import voice_gate
from jumping_clock import clock_without_load  # noqa: F401
from listening import Utterance
from talk_modes import PUSH_TO_TALK
from test_help_in_a_live_talk import (PRESSES, Line, LiveRoom, misses_what_an_order_hides, mute, sees_every_danger, stop, talk_button)
from test_help_to_its_end import LAMP
from test_look_beside import alive, until
from test_voice_guard import guard_in
from test_words_before_the_name import FILM, HELP, PILLS_HELP, help_in, sound
from voice_teaching import SENTENCES

DANGER = "she isn't breathing"
NAMED = f"{DANGER}, hey Arty"
OVEN = "turn the oven off"
CALLED_OVEN = f"hey Arty, {OVEN}"
DONE = "It is done."
COLD = "it was cold"
SAY_THE_REST_AGAIN = "If you asked for something else, I haven't done it. Please ask me again."
SEES = (sees_every_danger, misses_what_an_order_hides)
AT_ONCE = 120
LONGEST_TALK_SECONDS = 60
SHIPPED_WAIT = voice_gate.ORDER_WAITS_SECONDS
pytestmark = pytest.mark.usefixtures("clock_without_load")


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.4)
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.0)
    monkeypatch.setattr(arty_voice, "HELP_TRIED_AGAIN_SECONDS", 0.1)
    monkeypatch.setattr(arty_voice, "LISTEN_AFTER_BARGE_SECONDS", 0.3)


class Home(LiveRoom):

    def __init__(self, folder, sees_danger=sees_every_danger, look=0.0, chat=0.0, synthesis=0.0, does_both=False, live_look=0.0):
        super().__init__(folder, sees_danger=sees_danger)
        self.talk.line, self.does_both, self.did, self.synthesis = Line(self), does_both, [], synthesis
        self.delays, self.chat_delay, self.live_look = {DANGER: look}, chat, live_look
        self.synthesises, self.assistant.synthesis_of = self.assistant.synthesis_of, self.slowly
        self.gate.clock = time.monotonic

    async def slowly(self, words):
        await asyncio.sleep(self.synthesis)
        return await self.synthesises(words)

    async def ask_look(self, heard, said, earlier):
        await asyncio.sleep(self.live_look)
        look = await super().ask_look(heard, said, earlier)
        return {**look, "hand_over": look["hand_over"] or "oven" in heard}

    async def brain(self, question):
        self.asked.append(question)
        await asyncio.sleep(self.chat_delay)
        help_text = HELP if (self.does_both or self.assistant.only_helps) and DANGER in question else help_in(question)
        if self.assistant.only_helps or (help_text and not self.does_both):
            yield help_text
            return
        self.did.extend(order for order in (FILM, OVEN) if order in question)
        yield f"{help_text} {DONE}".strip()

    def times(self, words):
        return self.speakers.said.count(words)

    def sounds(self):
        return any(words == HELP for words, _ in self.heard) or (self.lock.locked() and self.times(HELP) > 0)

    async def is_quiet(self):
        await self.is_over()
        await asyncio.sleep(0.25)
        await self.at_rest()


async def lives(home, steps, is_live=True):
    home.talk.is_on = is_live
    worker = asyncio.create_task(home.assistant.handle_utterances())
    try:
        if is_live:
            await home.talks_live()
        async with asyncio.timeout(LONGEST_TALK_SECONDS):
            await steps(home)
            await home.is_quiet()
    finally:
        home.assistant.close()
        worker.cancel()
    return home


def everywhere(one, cases):
    async def run():
        found = []
        for start in range(0, len(cases), AT_ONCE):
            some = cases[start:start + AT_ONCE]
            told = await asyncio.gather(*(one(*case) for case in some), return_exceptions=True)
            found += [(case, why) for case, why in zip(some, told) if why]
        return found

    wrong = asyncio.run(run())
    assert not wrong, f"{len(wrong)} of {len(cases)}: {wrong[:4]}"


async def is_away(heard, said, earlier):
    if heard:
        raise ValueError("the brain is busy")
    return duplex_talk.SAID_NOTHING


async def reaches(home, moment):
    ready = {"before the look": lambda: True, "during it": lambda: any(DANGER in words for words in home.looks),
             "found": lambda: home.assistant.late_help or home.times(HELP), "at the chat": lambda: home.asked,
             "half spoken": home.sounds, "spoken": lambda: any(words == HELP for words, _ in home.heard)}
    await until(ready[moment])


@pytest.mark.parametrize("synthesis", [0.0, 0.06])
@pytest.mark.parametrize("moment", ["before the look", "during it", "found", "at the chat", "half spoken", "spoken"])
def test_help_is_said_once_whatever_is_pressed_and_whenever(tmp_path, moment, synthesis):
    async def one(press, words, look, chat, sees, does_both):
        home, was_sounding = Home(tmp_path, sees, look, chat, synthesis, does_both), []

        async def steps(home):
            home.assistant.hear(sound(words))
            await reaches(home, moment)
            was_sounding.append(home.sounds())
            await press(home)

        await lives(home, steps)
        is_whole = any(words == HELP and seconds >= 0.29 for words, seconds in home.heard)
        return "" if home.times(HELP) == 1 and (is_whole or was_sounding[0]) else (home.speakers.said, home.heard)

    everywhere(one, [*itertools.product(PRESSES, (NAMED, f"{NAMED}, {FILM}", DANGER), (0.0, 0.1), (0.0, 0.3), SEES, (False, True))])


@pytest.mark.parametrize("press", [stop, talk_button])
def test_an_order_behind_a_press_is_done_once_and_after_the_help(tmp_path, press):
    async def one(words, moment, look, chat, goes_on_talking, gap, does_both):
        home = Home(tmp_path, look=look, chat=chat, does_both=does_both)

        async def steps(home):
            home.assistant.hear(sound(words))
            await reaches(home, moment)
            home.is_speaking = goes_on_talking
            await press(home)
            await asyncio.sleep(gap)
            home.assistant.hear(sound(CALLED_OVEN))
            home.is_speaking = False

        await lives(home, steps)
        said = home.speakers.said
        is_right = home.did == [OVEN] and home.times(HELP) == 1 and DONE in said and said.index(HELP) < said.index(DONE)
        return "" if is_right else (said, home.asked, home.did)

    everywhere(one, [*itertools.product((NAMED, DANGER), ("before the look", "during it", "found", "at the chat"), (0.0, 0.1), (0.05, 0.3),
                                        (False, True), (0.0, 0.1), (False, True))])


@pytest.mark.parametrize("press", [stop, talk_button])
@pytest.mark.parametrize("then", ["nothing", "a press", "a spoken stop"])
def test_an_order_waits_while_a_slow_live_look_ends_behind_a_press(tmp_path, press, then):
    async def one(words, live_look, look, gap, does_both):
        home = Home(tmp_path, look=look, chat=0.05, does_both=does_both, live_look=live_look)

        async def steps(home):
            home.assistant.hear(sound(words))
            await asyncio.sleep(0.02)
            await press(home)
            await asyncio.sleep(gap)
            home.assistant.hear(sound(CALLED_OVEN))
            await asyncio.sleep(0.02)
            if then == "a press":
                await press(home)
            elif then == "a spoken stop":
                home.assistant.hear(sound("hey Arty, stop"))

        await lives(home, steps)
        said, orders = home.speakers.said, [OVEN] if then == "nothing" else []
        is_right = home.did == orders and home.times(HELP) == 1 and (not orders or said.index(HELP) < said.index(DONE))
        return "" if is_right else (said, home.asked, home.did)

    everywhere(one, [*itertools.product((NAMED, DANGER), (0.1, 0.3), (0.0, 0.1), (0.0, 0.05, 0.1), (False, True))])


def test_a_press_after_the_order_ends_the_order_and_not_the_help(tmp_path):
    async def one(first, gap, look, chat):
        home = Home(tmp_path, look=look, chat=chat)

        async def steps(home):
            home.assistant.hear(sound(NAMED))
            await first(home)
            await asyncio.sleep(gap)
            home.assistant.hear(sound(CALLED_OVEN))
            await stop(home)

        await lives(home, steps)
        return "" if home.did == [] and home.times(HELP) == 1 else (home.speakers.said, home.did)

    everywhere(one, [*itertools.product((stop, talk_button), (0.0, 0.05), (0.0, 0.1), (0.05, 0.3))])


async def written_slowly(home):
    writes = home.assistant.command_text

    async def slowly(utterance):
        words = await writes(utterance)
        await asyncio.sleep(0.1 if words == COLD else 0)
        return words

    home.assistant.command_text = slowly
    home.assistant.hear(sound(COLD))


@pytest.mark.parametrize("press", [stop, talk_button])
def test_an_order_that_waited_at_a_press_is_not_done(tmp_path, press):
    async def steps(home):
        await written_slowly(home)
        home.assistant.hear(sound(CALLED_OVEN))
        await press(home)

    assert asyncio.run(lives(Home(tmp_path), steps)).did == []


@pytest.mark.parametrize("danger", [(), (NAMED,)])
def test_a_spoken_stop_ends_only_what_was_said_before_it(tmp_path, danger):
    async def steps(home):
        await written_slowly(home)
        for words in (f"hey Arty, {FILM}", "stop", CALLED_OVEN) if not danger else (*danger, "stop", CALLED_OVEN):
            home.assistant.hear(sound(words))

    home = asyncio.run(lives(Home(tmp_path), steps))
    asks = home.times(SAY_THE_REST_AGAIN)
    assert FILM not in home.did and len(home.did) + asks == 1 and home.times(HELP) == len(danger)


def test_an_order_without_the_name_behind_the_talk_button_is_done(tmp_path):
    async def steps(home):
        await talk_button(home)
        home.assistant.hear(sound(OVEN))

    assert asyncio.run(lives(Home(tmp_path), steps)).did == [OVEN]


@pytest.mark.parametrize("sees_danger", SEES)
@pytest.mark.parametrize("words", [(f"{NAMED}, {FILM}",), (FILM, NAMED), (NAMED, FILM)])
def test_a_request_hidden_with_danger_is_done_once_after_the_help(tmp_path, monkeypatch, words, sees_danger):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", SHIPPED_WAIT)

    async def one(look, chat, does_both):
        async def steps(home):
            for sentence in words:
                home.assistant.hear(sound(sentence))

        home = await lives(Home(tmp_path, sees_danger, look, chat, does_both=does_both), steps)
        said = home.speakers.said
        is_right = home.did == [FILM] and home.times(HELP) == home.times(DONE) == 1 and said.index(HELP) < said.index(DONE)
        return "" if is_right else (said, home.asked, home.did)

    everywhere(one, [*itertools.product((0.0, 0.03, 0.2), (0.0, 0.05, 0.3), (False, True))])


@pytest.mark.parametrize("words, asks", [((OVEN, DANGER), 1), ((f"{NAMED}, {OVEN}",), 1), ((DANGER,), 0), ((NAMED,), 0), ((COLD, DANGER), 0)])
def test_a_request_the_fixed_help_left_out_is_asked_for_again(tmp_path, words, asks):
    async def steps(home):
        for sentence in words:
            home.assistant.hear(sound(sentence))

    home = asyncio.run(lives(Home(tmp_path, chat=0.05), steps))
    assert home.did == [] and home.times(HELP) == 1
    assert home.speakers.said[-asks - 1:] == [HELP, SAY_THE_REST_AGAIN][:asks + 1]


def test_a_request_is_asked_for_again_when_the_live_look_failed(tmp_path):
    async def steps(home):
        home.talk.ask_look = is_away
        home.assistant.hear(sound(f"{NAMED}, {OVEN}"))

    home = asyncio.run(lives(Home(tmp_path, chat=0.05), steps))
    assert home.speakers.said[-2:] == [HELP, SAY_THE_REST_AGAIN]


def test_an_order_held_behind_the_help_outlives_the_silence_for_the_echo(tmp_path, monkeypatch):
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.5)

    async def steps(home):
        home.assistant.hear(sound(NAMED))
        await stop(home)
        await asyncio.sleep(0.1)
        home.assistant.hear(sound(CALLED_OVEN))

    assert asyncio.run(lives(Home(tmp_path, live_look=0.2), steps)).did == [OVEN]


def test_two_dangers_handed_on_together_get_one_help(tmp_path):
    async def steps(home):
        home.assistant.hear(sound(NAMED))
        home.assistant.hear(sound(NAMED))

    assert asyncio.run(lives(Home(tmp_path, live_look=0.1), steps)).times(HELP) == 1


def test_words_after_a_talk_that_nobody_stopped_go_to_the_normal_voice(tmp_path):
    home = Home(tmp_path)
    home.talk.answering = duplex_talk.Exchange(None, "", [])
    assert not home.talk.takes_in(sound(CALLED_OVEN), True)
    home.talk.stopped.set()
    assert home.talk.takes_in(sound(CALLED_OVEN), True)


@pytest.mark.parametrize("press", [stop, talk_button])
def test_a_failed_live_look_and_an_order_behind_a_press_leave_one_help(tmp_path, press):
    async def one(words, moment, look, chat, goes_on_talking, gap):
        home = Home(tmp_path, look=look, chat=chat)

        async def steps(home):
            home.talk.ask_look = is_away
            home.assistant.hear(sound(words))
            await reaches(home, moment)
            home.is_speaking = goes_on_talking
            await press(home)
            await asyncio.sleep(gap)
            home.assistant.hear(sound(CALLED_OVEN))
            home.is_speaking = False

        await lives(home, steps)
        return "" if home.times(HELP) == 1 else (home.speakers.said, home.asked)

    everywhere(one, [*itertools.product((NAMED, DANGER), ("before the look", "during it"), (0.0, 0.1), (0.0, 0.2), (False, True), (0.0, 0.1))])


def test_help_found_after_the_answer_that_followed_a_press_does_not_wait_for_words(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.02)

    async def steps(home):
        home.assistant.hear(sound(f"{NAMED}, {FILM}"))
        await stop(home)
        await until(lambda: home.times(HELP), 1.5)

    assert asyncio.run(lives(Home(tmp_path, look=0.2), steps)).times(HELP) == 1


def test_help_whose_sound_failed_outlives_a_press_in_the_silence(tmp_path):
    home = Home(tmp_path, look=0.05)

    async def steps(home):
        home.failing = ["not played"] * 1000
        home.assistant.hear(sound(NAMED))
        await until(lambda: home.assistant.trying_again and home.assistant.late_help and not home.assistant.speaking)
        await stop(home)
        home.failing.clear()

    asyncio.run(lives(home, steps))
    assert [words for words, _ in home.heard].count(HELP) == 1


@pytest.mark.parametrize("cut", [stop, talk_button])
def test_a_look_that_ends_later_does_not_bring_back_help_of_many_sentences(tmp_path, monkeypatch, cut):
    long_help = "Call the emergency number now and stay with her. Tell them where you are and what you see. Do not hang up before they do."
    home = Home(tmp_path, look=0.2)

    async def finds(messages):
        await asyncio.sleep(0.2)
        return long_help if DANGER in messages[-1]["content"] else ""

    async def brain(question):
        yield long_help

    home.gate.ask_for_help, home.assistant.ask_brain = finds, brain
    monkeypatch.setattr(voice_gate, "ORDER_WAITS_SECONDS", 0.01)
    home.answer_seconds = 0.3

    async def steps(home):
        home.assistant.hear(sound(NAMED))
        await until(lambda: home.lock.locked())
        await cut(home)

    asyncio.run(lives(home, steps))
    assert len(home.speakers.said) == 1


def test_a_voice_lesson_ends_the_live_talk_and_begins(tmp_path):
    home = Home(tmp_path)
    home.gate.guard = guard_in(tmp_path)

    async def steps():
        await home.talks_live()
        await home.gate.follow(home.assistant, voice_gate.TEACH)
        await until(lambda: any("Please say" in words for words in home.speakers.said), 1)
        assert not home.talk.is_talking() and home.gate.teaching.has_begun

    alive(home, steps)


def test_a_live_talk_does_not_take_in_an_empty_sentence(tmp_path):
    async def steps(home):
        assert not home.talk.takes_in(Utterance(b""), True)
        assert home.talk.takes_in(sound(COLD), True)
        home.talk.end()

    asyncio.run(lives(Home(tmp_path), steps))


def test_a_harmless_sentence_of_a_live_talk_goes_on_as_one_of_its_sentences(tmp_path):
    home, spoken, handled = Home(tmp_path, sees_danger=lambda heard: False), sound(COLD), []

    async def steps(home):
        answers = home.assistant.answer

        async def answer(question):
            handled.extend(home.assistant.handled)
            await answers(question)

        home.assistant.answer = answer
        home.assistant.hear(spoken)
        await until(lambda: COLD in home.talk.exchange.all_heard())
        home.assistant.hear(sound(OVEN))
        home.talk.follow(False)

    asyncio.run(lives(home, steps))
    assert any(sentence is spoken for sentence in handled) and COLD in home.asked[0]


def test_plain_sound_is_looked_at_for_danger_like_every_sentence(tmp_path):
    home = Home(tmp_path)
    plain = [bytes(sound(words)) for words in (*(f"hey Arty, {COLD}",) * 5, NAMED)]

    async def steps():
        home.assistant.muted_until = arty_voice.time.time() + 60
        for spoken in plain:
            home.assistant.hear(spoken)
        await until(lambda: home.times(HELP), 3)

    alive(home, steps)
    assert home.times(HELP) == 1


BESIDE_A_DANGER = ((f"{NAMED}, {FILM}",), (f"{DANGER}, {FILM}",), (FILM, NAMED), (NAMED, FILM))


def called(words, is_live):
    return words if is_live or "hey Arty" in words else f"hey Arty, {words}"


def told(home):
    return home.speakers.said, home.asked, home.did


@pytest.mark.parametrize("is_live", [True, False])
@pytest.mark.parametrize("then", [(), (CALLED_OVEN,)])
def test_what_was_asked_before_the_stop_button_is_never_done(tmp_path, is_live, then):
    async def one(words, gap, look, live_look, does_both):
        home, was_early = Home(tmp_path, look=look, chat=0.05, does_both=does_both, live_look=live_look), []

        async def steps(home):
            for sentence in words:
                home.assistant.hear(sound(called(sentence, is_live)))
            await asyncio.sleep(gap)
            was_early.append(not home.did)
            await stop(home)
            for order in then:
                home.assistant.hear(sound(order))

        await lives(home, steps, is_live)
        done = [order for order in home.did if was_early[0] or order != FILM]
        return "" if done == [OVEN] * len(then) and home.times(HELP) == 1 else told(home)

    everywhere(one, [*itertools.product(BESIDE_A_DANGER, (0.0, 0.015, 0.04), (0.0, 0.1), (0.0, 0.1), (False, True))])


@pytest.mark.parametrize("is_live", [True, False])
@pytest.mark.parametrize("words", [(f"{NAMED}, {FILM}",), (f"{DANGER}, {FILM}",), (FILM,), (FILM, COLD)])
def test_what_was_asked_before_mute_is_never_done(tmp_path, is_live, words):
    async def one(gap, look, does_both):
        async def steps(home):
            for sentence in words:
                home.assistant.hear(sound(called(sentence, is_live)))
            await asyncio.sleep(gap)
            await mute(home)

        home = await lives(Home(tmp_path, look=look, chat=0.1, does_both=does_both), steps, is_live)
        return "" if home.did == [] and home.times(HELP) == (DANGER in words[0]) else told(home)

    everywhere(one, [*itertools.product((0.0, 0.015, 0.04), (0.0, 0.1), (False, True))])


@pytest.mark.parametrize("last", ["stop", "hey Arty, stop", f"{NAMED}, stop"])
@pytest.mark.parametrize("then", [(), (CALLED_OVEN,)])
def test_what_was_asked_in_a_live_talk_before_a_spoken_stop_is_never_done(tmp_path, last, then):
    async def one(words, gap, look, live_look, does_both):
        async def steps(home):
            for sentence in (*words, last, *then):
                home.assistant.hear(sound(sentence))
                await asyncio.sleep(gap)

        home = await lives(Home(tmp_path, look=look, chat=0.05, does_both=does_both, live_look=live_look), steps)
        return "" if home.did == [OVEN] * len(then) and 1 <= home.times(HELP) <= 1 + (DANGER in last) else told(home)

    everywhere(one, [*itertools.product(BESIDE_A_DANGER, (0.0, 0.002), (0.0, 0.1), (0.0, 0.1), (False, True))])


@pytest.mark.parametrize("stray", ["tops", "bye", "hold on", "no", "cold"])
def test_a_word_behind_a_request_to_the_ordinary_voice_does_not_cancel_it(tmp_path, stray):
    async def one(gap, look, chat):
        async def steps(home):
            home.assistant.hear(sound(CALLED_OVEN))
            await asyncio.sleep(gap)
            home.assistant.hear(sound(stray))

        home = await lives(Home(tmp_path, look=look, chat=chat), steps, is_live=False)
        return "" if home.did == [OVEN] and DONE in home.speakers.said else told(home)

    everywhere(one, [*itertools.product((0.0, 0.002), (0.0, 0.1), (0.0, 0.05, 0.3))])


@pytest.mark.parametrize("words", [(f"{NAMED}, {FILM}",), (FILM, NAMED), (NAMED, FILM)])
@pytest.mark.parametrize("last", ["the button", "stop", f"{NAMED}, stop"])
def test_after_a_stop_the_chat_hears_only_the_danger(tmp_path, words, last):
    async def steps(home):
        for sentence in words:
            home.assistant.hear(sound(sentence))
        if last == "the button":
            await stop(home)
        else:
            home.assistant.hear(sound(last))

    home = asyncio.run(lives(Home(tmp_path, live_look=0.1), steps))
    assert any(DANGER in question for question in home.asked) and FILM not in " ".join(home.asked)


def test_a_danger_and_an_order_after_a_stop_are_not_mixed_with_the_danger_before_it(tmp_path):
    async def steps(home):
        home.assistant.hear(sound(f"{NAMED}, {FILM}"))
        await asyncio.sleep(0.02)
        await stop(home)
        home.assistant.hear(sound(f"{NAMED}, {OVEN}"))

    home = asyncio.run(lives(Home(tmp_path, live_look=0.1, does_both=True), steps))
    assert home.did == [OVEN] and HELP in home.speakers.said


def test_a_danger_half_said_at_mute_that_ends_during_the_help_gets_its_own(tmp_path):
    async def steps(home):
        home.assistant.hear(sound(DANGER))
        home.is_speaking = True
        await mute(home)
        await until(home.sounds)
        home.assistant.hear(sound("he took all the pills"))
        home.is_speaking = False

    home = asyncio.run(lives(Home(tmp_path, chat=0.05), steps))
    assert home.times(HELP) == home.times(PILLS_HELP) == 1


def test_after_a_stop_the_chat_may_only_answer(tmp_path):
    home, bodies = Home(tmp_path), []

    class Refuses:
        status = 500

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            return None

        async def text(self):
            return ""

    def post(url, json=None, **details):
        if url.endswith("/chat/completions"):
            bodies.append(json)
        return Refuses()

    async def asks(handed):
        await home.assistant.run_turn(home.talk.answer(home.assistant, handed))

    home.assistant.http = types.SimpleNamespace(post=post)
    del home.assistant.ask_brain
    for is_withdrawn in (True, False):
        asyncio.run(asks(duplex_talk.HandedOn(DANGER, [sound(DANGER)], [], is_withdrawn=is_withdrawn)))
    assert [body.get("tool_choice") for body in bodies] == ["none", None]


def test_a_stop_while_a_thought_is_unfinished_ends_the_thought_and_not_the_next_order(tmp_path):
    home = Home(tmp_path)
    home.assistant.thought = types.SimpleNamespace(words=False, wait_for=lambda words, audio: 1.0 if words.endswith(" and") else 0.0)

    async def steps(home):
        home.assistant.hear(sound(f"hey Arty, {FILM} and"))
        await asyncio.sleep(0.1)
        await stop(home)
        home.assistant.hear(sound(CALLED_OVEN))

    asyncio.run(lives(home, steps, is_live=False))
    assert home.did == [OVEN] and home.asked == [OVEN]


def test_a_stop_while_the_speakers_go_quiet_ends_the_request(tmp_path):
    home = Home(tmp_path)

    async def steps(home):
        home.assistant.stopping = asyncio.create_task(asyncio.sleep(0.3))
        home.assistant.add_help("words", HELP, home.assistant.conversation.remember, sound("words"))
        home.assistant.handled = [sound(FILM)]
        answering = asyncio.create_task(home.assistant.run_turn(home.assistant.answer(FILM)))
        await asyncio.sleep(0.1)
        await stop(home)
        await answering

    asyncio.run(lives(home, steps, is_live=False))
    assert home.asked == []


@pytest.mark.parametrize("press", [stop, mute])
def test_danger_the_chat_had_not_answered_at_a_press_gets_its_help(tmp_path, press):
    async def steps(home):
        home.assistant.hear(sound(f"hey Arty, {DANGER}, {FILM}"))
        await until(lambda: home.asked)
        await press(home)

    home = asyncio.run(lives(Home(tmp_path, chat=0.3, does_both=True), steps, is_live=False))
    assert home.speakers.said == [HELP] and home.did == []


def test_help_in_other_words_that_a_stop_cut_does_not_come_again(tmp_path):
    own_words = "Ring for an ambulance at once."
    home = Home(tmp_path)
    home.answer_seconds = 0.5

    async def brain(question):
        yield own_words

    async def steps(home):
        home.assistant.ask_brain = brain
        home.assistant.hear(sound(f"hey Arty, {DANGER}"))
        await until(home.lock.locked)
        await stop(home)

    asyncio.run(lives(home, steps, is_live=False))
    assert home.speakers.said == [own_words]


@pytest.mark.parametrize("gap", [0.0, 0.015])
@pytest.mark.parametrize("order", [LAMP, "turn off the lamp"])
def test_an_order_arty_does_without_the_chat_is_not_done_after_a_stop(tmp_path, order, gap):
    home, done = Home(tmp_path), []

    async def act(command):
        done.append(command)
        return True

    async def steps(home):
        home.assistant.act = act
        home.assistant.hear(sound(f"hey Arty, {order}"))
        await asyncio.sleep(gap)
        await stop(home)

    asyncio.run(lives(home, steps, is_live=False))
    assert done == []


def test_a_switch_that_waited_at_a_stop_is_not_thrown(tmp_path):
    async def steps(home):
        home.assistant.hear(sound(f"hey Arty, {FILM}"))
        home.assistant.hear(sound("Arty, turn off"))
        await stop(home)

    home = asyncio.run(lives(Home(tmp_path), steps, is_live=False))
    assert home.assistant.wake_enabled and home.speakers.said == []


def test_a_danger_that_opens_a_talk_with_a_stop_behind_it_still_reaches_the_chat(tmp_path):
    async def steps(home):
        home.talk.is_on = True
        home.assistant.hear(sound(f"hey Arty, {DANGER}"))
        home.assistant.hear(sound("stop"))

    home = asyncio.run(lives(Home(tmp_path, live_look=0.1), steps, is_live=False))
    assert home.asked == [DANGER] and home.times(HELP) == 1


def test_a_stop_while_another_turn_runs_reaches_the_request_behind_it(tmp_path):
    async def steps(home):
        exchange = duplex_talk.Exchange(None, "", [])
        exchange.place.entries.append(duplex_talk.Taken(sound(NAMED), duplex_talk.already_written(NAMED), f"{DANGER}, {FILM}", duplex_talk.DANGER,
                                                        has_request=True, danger=DANGER))
        async with home.assistant.one_turn:
            home.talk.late_for = exchange
            home.talk.watch_over(home.assistant, exchange)
            await asyncio.sleep(0.1)
            await stop(home)

    assert asyncio.run(lives(Home(tmp_path), steps, is_live=False)).asked == [DANGER]


def test_mute_during_help_in_front_of_an_answer_ends_the_order_and_not_the_help(tmp_path):
    turns, cuts = [], []

    async def stopped(turn_id, chat_id, heard=None):
        turns.append(turn_id)

    async def steps(home):
        home.assistant.hear(sound(NAMED))
        home.assistant.hear(sound(CALLED_OVEN))
        home.assistant.stop_brain_turn = stopped
        await until(home.sounds)
        assert home.asked
        await mute(home)
        cuts.append(len(turns))

    home = asyncio.run(lives(Home(tmp_path, look=0.5, chat=1.0), steps, is_live=False))
    assert home.did == [] and home.heard == [(HELP, pytest.approx(0.3))] and cuts == [1] and turns[0]


def test_mute_lets_an_answer_that_sounds_go_on(tmp_path):
    home = Home(tmp_path)
    home.answer_seconds = 0.5

    async def steps(home):
        home.assistant.hear(sound(CALLED_OVEN))
        await until(lambda: home.lock.locked())
        await mute(home)

    asyncio.run(lives(home, steps, is_live=False))
    assert home.heard == [(DONE, pytest.approx(0.5))]


def test_the_same_mute_told_twice_leaves_the_answer_to_a_danger_alone(tmp_path):
    async def steps(home):
        home.assistant.hear(sound(DANGER))
        await mute(home)
        await until(lambda: home.asked)
        home.assistant.http = None
        cuts.append(home.generation)
        await mute(home)
        cuts.append(home.generation)

    cuts = []
    home = asyncio.run(lives(Home(tmp_path, chat=0.3), steps))
    assert cuts[0] == cuts[1] and home.times(HELP) == 1


@pytest.mark.parametrize("second", [stop, talk_button])
@pytest.mark.parametrize("first", [stop, talk_button])
def test_a_second_press_before_the_help_sounds_does_not_lose_it(tmp_path, first, second):
    async def one(words, gap, wait, look, chat):
        home, was_sounding = Home(tmp_path, look=look, chat=chat, synthesis=0.06), []

        async def steps(home):
            home.assistant.hear(sound(words))
            await asyncio.sleep(gap)
            await first(home)
            await asyncio.sleep(wait)
            was_sounding.append(home.sounds())
            await second(home)

        await lives(home, steps)
        is_whole = any(words == HELP and seconds >= 0.29 for words, seconds in home.heard)
        return "" if is_whole or was_sounding[0] else told(home)

    everywhere(one, [*itertools.product((NAMED, f"{NAMED}, {FILM}", DANGER), (0.0, 0.1), (0.0, 0.05, 0.1, 0.15, 0.2, 0.3), (0.0, 0.1), (0.0, 0.3))])


def said_from(words, began):
    return Utterance(bytes(sound(words)), sound(words).live, time.monotonic(), False, began)


@pytest.mark.parametrize("is_live", [True, False])
@pytest.mark.parametrize("has_times", [True, False])
@pytest.mark.parametrize("words", [COLD, CALLED_OVEN, NAMED, DANGER])
@pytest.mark.parametrize("goes_on_for", [0.0, 0.2, 1.0])
def test_a_sentence_half_said_when_a_lesson_begins_costs_no_try(tmp_path, is_live, has_times, words, goes_on_for):
    home = Home(tmp_path)
    home.gate.guard, lessons = guard_in(tmp_path), []

    async def steps(home):
        home.is_speaking, began = True, time.monotonic()
        await asyncio.sleep(0.1)
        await home.gate.follow(home.assistant, voice_gate.TEACH)
        await asyncio.sleep(goes_on_for)
        home.is_speaking = False
        home.assistant.hear(said_from(words, began if has_times else None))
        await asyncio.sleep(3)
        lessons.append((home.gate.teaching.has_begun, home.gate.teaching.tries))
        home.assistant.hear(said_from("something else", time.monotonic()))
        await asyncio.sleep(1)
        lessons.append((home.gate.teaching.has_begun, home.gate.teaching.tries))

    asyncio.run(lives(home, steps, is_live))
    assert lessons == [(True, 0), (True, 1)] and home.times(HELP) == (DANGER in words)


@pytest.mark.parametrize("is_live", [True, False])
@pytest.mark.parametrize("moment", [0.1, 0.2, 0.3, 0.4])
def test_a_lesson_started_during_help_begins_by_itself(tmp_path, monkeypatch, is_live, moment):
    monkeypatch.setattr(arty_voice, "ECHO_GUARD_SECONDS", 0.5)
    home = Home(tmp_path, chat=0.05)
    home.gate.guard = guard_in(tmp_path)

    async def steps(home):
        home.assistant.hear(sound(NAMED))
        await asyncio.sleep(moment)
        await home.gate.follow(home.assistant, voice_gate.TEACH)
        await until(lambda: any(SENTENCES[0] in words for words in home.speakers.said))

    asyncio.run(lives(home, steps, is_live))
    assert home.gate.teaching.has_begun and home.times(HELP) == 1


@pytest.mark.parametrize("words", [f"{DANGER}, {OVEN}", f"{DANGER} and {OVEN}", f"{COLD}, {DANGER}", f"{DANGER}, {COLD}", DANGER])
def test_nothing_is_said_behind_the_help_unless_arty_was_named_for_a_request(tmp_path, words):
    async def one(look, chat, live_look):
        async def steps(home):
            home.assistant.hear(sound(words))

        home = await lives(Home(tmp_path, look=look, chat=chat, live_look=live_look), steps)
        return "" if home.speakers.said[-1] == HELP and home.times(SAY_THE_REST_AGAIN) == 0 else told(home)

    everywhere(one, [*itertools.product((0.0, 0.03, 0.2), (0.0, 0.05, 0.3), (0.0, 0.1))])


@pytest.mark.parametrize("words", [f"{DANGER}, {OVEN}", f"{NAMED}, {OVEN}"])
@pytest.mark.parametrize("moment", ["before the look", "half spoken", "behind the help"])
def test_a_request_is_not_asked_for_again_after_a_stop(tmp_path, words, moment):
    async def steps(home):
        home.assistant.hear(sound(words))
        if moment == "behind the help":
            await until(lambda: any(said == HELP for said, _ in home.heard))
        elif moment == "half spoken":
            await until(home.sounds)
        await stop(home)

    home = asyncio.run(lives(Home(tmp_path, chat=0.05, live_look=0.1), steps))
    assert home.times(SAY_THE_REST_AGAIN) == 0 and home.times(HELP) == 1


def test_a_request_the_chat_did_is_not_asked_for_again(tmp_path):
    async def steps(home):
        home.assistant.hear(sound(f"{NAMED}, {OVEN}"))

    home = asyncio.run(lives(Home(tmp_path, chat=0.05, does_both=True), steps))
    assert home.did == [OVEN] and home.speakers.said[-2:] == [HELP, DONE]


@pytest.mark.parametrize("press", [stop, talk_button])
def test_a_danger_without_the_name_during_the_help_after_a_press_gets_its_help(tmp_path, press):
    async def steps(home):
        home.assistant.hear(sound(DANGER))
        await press(home)
        await until(home.sounds)
        home.assistant.listening_until = 0.0
        home.assistant.hear(sound("he took all the pills"))

    home = asyncio.run(lives(Home(tmp_path, chat=0.05), steps))
    assert home.times(HELP) == home.times(PILLS_HELP) == 1


def test_a_danger_nobody_could_look_at_keeps_the_live_voice_away_after_a_stop(tmp_path):
    async def steps(home):
        home.talk.ask_look = is_away
        home.assistant.hear(sound(DANGER))
        await stop(home)
        chats.append(home.assistant.conversation.chat_id)
        await until(lambda: home.times(HELP) and not home.talk.keeping)
        chats.append(home.talk.unsure_chat)

    chats = []
    asyncio.run(lives(Home(tmp_path, chat=0.05), steps))
    assert chats[0] == chats[1]


@pytest.mark.parametrize("words", [DANGER, NAMED, f"{NAMED}, {OVEN}", COLD])
def test_a_danger_that_waits_unread_when_a_lesson_starts_gets_its_help_and_the_lesson_begins(tmp_path, words):
    home = Home(tmp_path)
    home.gate.guard, lessons = guard_in(tmp_path), []

    async def steps(home):
        home.assistant.hear(sound(words))
        await home.gate.follow(home.assistant, voice_gate.TEACH)
        await until(lambda: any(SENTENCES[0] in said for said in home.speakers.said))
        await home.at_rest()
        lessons.append((home.gate.teaching.has_begun, home.gate.teaching.tries))

    asyncio.run(lives(home, steps, is_live=False))
    assert lessons == [(True, 0)] and home.did == [] and home.times(HELP) == (DANGER in words)
    assert sum(SENTENCES[0] in said for said in home.speakers.said) == 1


@pytest.mark.parametrize("words", [DANGER, COLD])
def test_a_lesson_started_while_the_talk_button_is_up_begins_with_the_first_words(tmp_path, words):
    home = Home(tmp_path)
    home.gate.guard = guard_in(tmp_path)

    async def steps(home):
        await home.assistant.set_mode(PUSH_TO_TALK)
        await home.gate.follow(home.assistant, voice_gate.TEACH)
        await home.assistant.press_talk()
        home.assistant.hear(sound(words))
        await until(lambda: home.speakers.said)
        await home.at_rest()

    asyncio.run(lives(home, steps, is_live=False))
    assert home.times(HELP) == (words == DANGER) and home.gate.teaching.has_begun == (words == COLD)
