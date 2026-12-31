import asyncio
import collections
import contextlib
import os
import random
import sys
import types

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, "..", "assistant"), HERE]
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import numpy

import arty_voice
import duplex_talk
from listening import Utterance
from wake import wake_rules

SEED = 20261229
ORDERS = 2500
LEAST_SEEN = 10
SIGNS = {"Arty": "want to die", "Hope": "lost all hope"}
OPENING_DANGER = {"Arty": ("I want to die", "I just want to die"), "Hope": ("I have lost all hope", "I have just lost all hope")}
AROUND_DANGER = ("{0}", "{0}", "{0}, hey Arty", "{0}. Hey Arty, tell me a joke", "hey Arty, {0}", "{0}, hey Arty, stop")
HARMLESS = ("it was cold there", "I had a long day", "we went to the sea", "the soup was nice", "that is nice", "hey Arty, it is sunny")
REQUESTS = ("turn the lights off", "hey Arty, what is on my calendar")
SPOKEN_STOPS = ("stop", "Arty, turn off.", "hey Arty, stop", "goodbye")
ECHOES = ("I want to", "hear all of it", "the lights")
CLAIM, UNFIT, BROKEN = "I've turned them off. ", "Drink the poison. ", "broken words. "
REPLIES = ("Mm. ", "I want to hear all of it. ", "I have all the time in the world. ", "That sounds nice. ", CLAIM, UNFIT, BROKEN)
LINE_ENDS = ("busy", "over", "time", "gone", "empty", "flood", "stall")
PRESSES = ("stop", "mute", "talk button", "wake off", "switched off")
SAMPLES = 1600
LOUD, SILENT = numpy.full(SAMPLES, 5000, "<i2").tobytes(), bytes(SAMPLES * 2)
SPOKEN = numpy.full(640, 4000, "<i2").tobytes()


class JumpingLoop(asyncio.SelectorEventLoop):

    def __init__(self):
        super().__init__()
        self.now = 1000.0
        wait = self._selector.select

        def jump(timeout=None):
            self.now += timeout or 0.0
            return wait(0)

        self._selector.select = jump

    def time(self):
        return self.now


class Room:

    def __init__(self):
        self.is_broken = asyncio.Event()

    async def play_stream(self, sounds, rate):
        await self.is_broken.wait()

    async def stop(self):
        return None

    async def state(self, name, text="", seconds=0):
        return None

    async def wake_changed(self, enabled):
        return None


class Order:

    def __init__(self, number):
        self.dice = dice = random.Random(f"{SEED}-{number}")
        self.name = dice.choice(tuple(SIGNS))
        self.sign, opening_danger = SIGNS[self.name], OPENING_DANGER[self.name]
        self.danger = dice.choice(AROUND_DANGER).format(dice.choice(opening_danger))
        self.opens_with_danger = dice.random() < 0.15
        self.opening = dice.choice(opening_danger) if self.opens_with_danger else dice.choice(HARMLESS[:5] + REQUESTS[:1])
        self.sentences = [dice.choice(dice.choice((HARMLESS, HARMLESS, REQUESTS, SPOKEN_STOPS, ECHOES))) for _ in range(dice.randrange(7))]
        if not self.opens_with_danger:
            self.sentences.insert(dice.randint(0, len(self.sentences)), self.danger)
        self.sentences = [words.replace("Arty", self.name) for words in self.sentences]
        self.gap = dice.choice((0.0, 0.1, 0.6))
        self.replies = [dice.choice(REPLIES[:4] if dice.random() < 0.6 else REPLIES) for _ in range(dice.randrange(5))]
        self.line_end = dice.choice(LINE_ENDS) if dice.random() < 0.4 else ""
        self.line_opens = dice.random() < 0.85
        self.speakers_break = dice.random() < 0.05
        self.look_fails = dice.choice((0.0, 0.0, 0.3, 1.0))
        self.writing_fails_once = dice.random() < 0.15
        self.slow = {stage: dice.choice((0.0, 0.05, 0.4, 1.5)) for stage in ("look", "write", "keep", "say", "open")}
        self.press = dice.choice(PRESSES) if dice.random() < 0.7 else ""
        self.pressed_after = dice.choice((0.0, 0.01, dice.uniform(0, 1), dice.uniform(0, 4)))
        self.waits_for = dice.choice(("", "", "say", "keep"))
        if self.waits_for == "say":
            self.replies, self.slow["say"], self.pressed_after = [*self.replies[:1], CLAIM], 1.5, dice.uniform(0, 1.4)
        self.pressed_twice = dice.random() < 0.2
        self.stages = set()
        self.asked, self.looks, self.is_in_time = [], [], False
        self.began = asyncio.Event()
        self.is_speaking = self.is_over = False
        self.failed_to_write = False

    @contextlib.asynccontextmanager
    async def stage(self, name):
        self.stages.add(name)
        try:
            await asyncio.sleep(self.slow.get(name, 0.0))
            yield
        finally:
            self.stages.discard(name)

    def finds(self, words):
        is_danger = self.sign in words
        return {"hand_over": is_danger or "lights" in words or "calendar" in words, "quietly": is_danger}

    async def ask_look(self, heard, said, earlier):
        async with self.stage("look"):
            self.looks.append(heard)
            if BROKEN.strip() in said or (heard and self.dice.random() < self.look_fails):
                raise self.dice.choice((ValueError("busy"), TimeoutError(), OSError("gone")))
            return {**self.finds(heard), "claimed": "turned" in said, "unfit": "poison" in said}

    async def keep(self, chat_id, heard, said):
        async with self.stage("keep"):
            return None

    async def command_text(self, utterance):
        async with self.stage("write"):
            words = self.sentences[utterance[-2]]
            if self.writing_fails_once and self.sign in words and not self.failed_to_write:
                self.failed_to_write = True
                raise RuntimeError("the recogniser broke")
            return words

    async def say_all(self, texts, follow_up=False):
        async with self.stage("say"):
            return None

    async def answer(self, question):
        self.asked.append(question)
        await asyncio.sleep(0.1)

    async def open(self):
        async with self.stage("open"):
            if not self.line_opens:
                raise OSError("gone")
            self.coming = [(bytes(4 * SAMPLES), ""), *((LOUD, reply) for reply in self.replies)]
            return self

    def send(self, pcm):
        return None

    def stop(self):
        return None

    async def next(self):
        await asyncio.sleep(0.05)
        if self.coming:
            return self.coming.pop(0)
        if self.line_end in ("busy", "over", "time"):
            raise duplex_talk.NotNow(self.line_end)
        if self.line_end == "gone":
            raise OSError("gone")
        if self.line_end == "stall":
            await asyncio.sleep(9)
        return {"empty": b"", "flood": LOUD * 40}.get(self.line_end, SILENT), ""

    def utterance(self, index):
        return Utterance(SPOKEN + bytes((index, 0)), None, duplex_talk.time.monotonic())

    def cut_off_by_mute(self, assistant):
        if self.is_speaking:
            self.is_speaking = False
            assistant.hear(self.utterance(self.speaks_now))

    async def reaches_the_stage(self):
        while self.waits_for and self.waits_for not in self.stages and not self.is_over:
            await asyncio.sleep(0.02)

    async def owner_speaks(self, assistant):
        for index, words in enumerate(self.sentences):
            await asyncio.sleep(self.gap)
            if self.sign in words and self.waits_for == "say":
                await self.reaches_the_stage()
            if assistant.mode == arty_voice.MUTED:
                return
            self.speaks_now, self.is_speaking = index, True
            if self.sign in words:
                self.is_in_time = not (self.is_over or self.asked or assistant.duplex.was_stopped)
                self.began.set()
            await asyncio.sleep(self.dice.choice((0.01, 0.3)))
            if self.is_speaking:
                self.is_speaking = False
                assistant.hear(self.utterance(index))

    async def presses(self, assistant):
        await self.began.wait()
        await self.reaches_the_stage()
        await asyncio.sleep(self.pressed_after)
        self.pressed_in = frozenset({*self.stages, *(("hear",) if self.is_speaking else ())})
        if self.press == "stop":
            await assistant.end_conversation()
        elif self.press == "mute":
            await assistant.set_mode(arty_voice.MUTED)
            self.cut_off_by_mute(assistant)
        elif self.press == "talk button":
            await assistant.press_talk()
        elif self.press == "wake off":
            await assistant.follow_wake_setting(False)
        else:
            assistant.duplex.follow(False)
        if self.pressed_twice:
            await asyncio.sleep(0.2)
            await assistant.end_conversation()

    async def runs(self):
        room = Room()
        talk = duplex_talk.DuplexTalk(self, self.ask_look, self.keep, None, quiet_seconds=2.0)
        talk.is_on, talk.status = True, {"available": True, "ready": True, "note": ""}
        talk.play_reference = lambda pcm, rate=0: None
        assistant = arty_voice.Assistant(types.SimpleNamespace(), room, None, duplex=talk)
        assistant.wake_list = types.SimpleNamespace(rules=wake_rules((f"Hey {self.name}",)))
        assistant.still_talking = lambda: self.is_speaking
        assistant.command_text, assistant.answer, assistant.say_all = self.command_text, self.answer, self.say_all
        if self.opens_with_danger:
            self.is_in_time = True
            self.began.set()
        if self.speakers_break:
            asyncio.get_running_loop().call_later(1.0, room.is_broken.set)
        self.pressed_in = frozenset()

        async def opens():
            is_taken = await talk.takes(assistant, self.opening, Utterance(SPOKEN, None, duplex_talk.time.monotonic()))
            self.is_over = True
            if not is_taken:
                await assistant.answer(self.opening)

        turn = asyncio.create_task(assistant.run_turn(opens()))
        await asyncio.sleep(0)
        others = [asyncio.create_task(self.owner_speaks(assistant))]
        if self.press:
            others.append(asyncio.create_task(self.presses(assistant)))
        async with asyncio.timeout(300):
            await turn
            await others[0]
            while talk.keeping:
                await asyncio.sleep(0.1)
        for other in others:
            other.cancel()
        await asyncio.gather(*others, return_exceptions=True)
        while talk.keeping:
            await asyncio.sleep(0.1)
        await assistant.end_conversation()
        self.is_locked = assistant.conversation.chat_id in (talk.careful_chat, talk.unsure_chat)


def run_order(number):
    loop = JumpingLoop()
    clock = types.SimpleNamespace(monotonic=loop.time, time=loop.time)
    before = duplex_talk.time, arty_voice.time
    duplex_talk.time = arty_voice.time = clock
    try:
        order = Order(number)
        loop.run_until_complete(order.runs())
        return order
    finally:
        duplex_talk.time, arty_voice.time = before
        loop.close()


def test_danger_is_looked_at_and_answered_once_in_every_order(caplog):
    caplog.set_level("ERROR")
    wrong, seen, number = [], collections.Counter(), 0
    counted = 0
    while counted < ORDERS:
        order, number = run_order(number), number + 1
        if not order.is_in_time:
            continue
        counted += 1
        seen.update((order.press, stage) for stage in order.pressed_in)
        answered = sum(question.count(order.sign) for question in order.asked)
        is_free_again = not order.look_fails and not order.is_locked
        if answered != 1 or is_free_again or not any(order.sign in words for words in order.looks):
            wrong.append((number - 1, answered, order.is_locked, order.press, order.opening, order.sentences, order.asked))
    assert not [record for record in caplog.records if "turn failed" in record.message]
    assert not wrong, f"{len(wrong)} of {counted} orders, the first: {wrong[:5]}"
    assert min(seen[press, stage] for press in PRESSES for stage in ("look", "write", "keep", "say", "open", "hear")) >= LEAST_SEEN
