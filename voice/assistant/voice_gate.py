import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Iterable

import aiohttp

from headset_commands import parse, parse_volume
from listening import Utterance
from speaker_match import NOT_SURE, SAME
from speaking import plain_speech
from talk_modes import MUTED, PUSH_TO_TALK, has_unknown_letters, is_a_stop_sound, is_exit, is_nothing_but_an_exit
from voice_guard import VoiceGuard
from voice_teaching import FIRST, NOT_THAT_SENTENCE, Teaching, has_read
from wake import DEFAULT_RULES, WakeRules, find_switch, find_wake, has_words, sounds_like_stop, words_before_wake

SAY_IT_AGAIN = "I'm not sure that's you. Say it again in a longer sentence, or use one of your devices."
ONLY_THE_TAUGHT_VOICE = "Sorry, I only follow the voice I was taught."
LEARNED = "Thank you, I know your voice now. You can switch the voice check on."
STOPPED_TEACHING = "I stopped the voice lesson. Nothing changed."
COULD_NOT_SAVE = "Arty couldn't save that, so nothing changed."
MUTED_NOW = "Arty is muted. Unmute it first."
TEACHING_NOW = "Teaching: read each sentence out loud after Arty."
SPOKEN_YES_IS_NO_PROOF = "(a spoken yes is no proof)"
ANY_VOICE_IS_FOLLOWED = "(any voice is followed)"
TOLD_AGAIN_AFTER_SECONDS = 10 * 60
HELP_TALK_SECONDS = 5 * 60
HELP_TALK_MESSAGES = 6
HELP_TIMEOUT_SECONDS = 20
WHOLE_SENTENCE_SECONDS = 2
ORDER_WAITS_SECONDS = 1
MOST_LOOKS = 3
MOST_LOOKS_WAITING = 8
LOOK_KEEPS_ITS_PLACE_SECONDS = 10
MOST_LATE_HELP = 8
SWITCHES = re.compile(r"^(?:please |can you |could you |would you |just )*(?:turn|switch)\b", re.IGNORECASE)
PAUSE = {"action": "media_pause"}
QUIETER = ({"change": "down"}, {"change": "mute"})
JOINS, STAYS_OUT, SETTLED = "joins", "stays_out", "settled"
TEACH, STOP_TEACHING, FORGET, ON, OFF = "teach", "stop_teaching", "forget", "on", "off"

AskForHelp = Callable[[list[dict]], Awaitable[str]]
TellThePage = Callable[[dict], Awaitable[None]]

log = logging.getLogger("arty-voice")


async def no_page(status: dict) -> None:
    return None


def only_quiets(text: str, rules: WakeRules) -> bool:
    return find_switch(text, rules) is False or is_exit(text) or parse_volume(text) in QUIETER or parse(text) == PAUSE


def never_waits(order: str, rules: WakeRules) -> bool:
    return (only_quiets(order, rules) or is_a_stop_sound(order) or parse_volume(order) is not None
            or SWITCHES.match(order) is not None)


def has_more_than_a_stop(text: str, rules: WakeRules) -> bool:
    return bool(words_before_wake(text, rules)) or has_unknown_letters(order_in(text, rules))


def order_in(text: str, rules: WakeRules) -> str:
    woke, rest = find_wake(text, bare_name=True, rules=rules)
    return rest if woke else text


def is_a_plain_stop(text: str, rules: WakeRules) -> bool:
    return not words_before_wake(text, rules) and is_nothing_but_an_exit(order_in(text, rules))


def is_a_stop_over_her(text: str, rules: WakeRules) -> bool:
    is_stop = is_a_plain_stop(text, rules) or is_a_stop_sound(text) or sounds_like_stop(text, rules)
    return is_stop and not has_more_than_a_stop(text, rules)


async def is_found_in_time(look: asyncio.Task, order: str, rules: WakeRules) -> bool:
    if not never_waits(order, rules):
        await asyncio.wait({look}, timeout=ORDER_WAITS_SECONDS)
    return look.done()


async def help_goes_first(looks: set[asyncio.Task], is_found: Callable[[], bool]) -> None:
    ends = time.monotonic() + ORDER_WAITS_SECONDS
    while looks and not is_found() and (left := ends - time.monotonic()) > 0:
        _, looks = await asyncio.wait(looks, timeout=left, return_when=asyncio.FIRST_COMPLETED)


def is_repeat(reply: str, heard: list[str]) -> bool:
    return plain_speech(reply) in " ".join(heard)


def is_cut_help(reply: str, utterance: Utterance) -> bool:
    return 0 <= utterance.cut_answer.find(plain_speech(reply)) < utterance.cut_at


def no_note(text: str, reply: str) -> None:
    return None


@dataclass(eq=False)
class LateHelp:
    reply: str
    utterance: Utterance
    found_at: float
    text: str = ""
    note: Callable[[str, str], None] = no_note


def newest_of_each_kind(helps: Iterable[LateHelp]) -> list[LateHelp]:
    newest = {}
    for late in helps:
        newest.pop(late.reply, None)
        newest[late.reply] = late
    return list(newest.values())[-MOST_LATE_HELP:]


class VoiceGate:

    def __init__(self, guard: VoiceGuard, ask_for_help: AskForHelp, tell_the_page: TellThePage = no_page,
                 clock: Callable[[], float] = time.monotonic, wake_rules: Callable[[], WakeRules] = lambda: DEFAULT_RULES,
                 ask_for_help_text: AskForHelp | None = None):
        self.guard = guard
        self.ask_for_help = ask_for_help
        self.ask_for_help_text = ask_for_help_text
        self.late_help: dict[str, list[LateHelp]] = {}
        self.being_said: dict[str, list[LateHelp]] = {}
        self.newest: dict[str, Utterance] = {}
        self.keeping: set[asyncio.Task] = set()
        self.look_places = asyncio.Semaphore(MOST_LOOKS)
        self.looks_waiting = 0
        self.tell_the_page = tell_the_page
        self.clock = clock
        self.wake_rules = wake_rules
        self.teaching: Teaching | None = None
        self.told_at: float | None = None
        self.has_asked_again = False
        self.help_talk: list[dict] = []
        self.helped_at = 0.0
        self.beside: asyncio.Task | None = None

    @property
    def is_on(self) -> bool:
        return self.guard.is_on

    @property
    def takes_a_spoken_yes(self) -> bool:
        return not self.is_on

    def style(self, spoken_style: str) -> str:
        return f"{spoken_style} {ANY_VOICE_IS_FOLLOWED if self.takes_a_spoken_yes else SPOKEN_YES_IS_NO_PROOF}"

    async def words_to_pass_on(self, audio: bytes, text: str, client: str = "") -> str:
        if not text:
            return ""
        utterance = self.newest[client] = Utterance(b"")
        if help_text := await self.help_for_a_speaker(text, client, utterance):
            return help_text
        is_for_the_owner = self.is_on and not is_a_plain_stop(text, self.wake_rules())
        if is_for_the_owner and await asyncio.to_thread(self.guard.verdict, audio) != SAME:
            return await self.help_for(text)
        return text if self.takes_a_spoken_yes or only_quiets(text, self.wake_rules()) else f"{text} {SPOKEN_YES_IS_NO_PROOF}"

    async def settles(self, assistant, utterance: bytes) -> bool:
        if self.teaching and self.teaching.is_over:
            await self.end_teaching(STOPPED_TEACHING)
        if self.teaching:
            await self.teach(assistant, utterance)
            return True
        if not utterance:
            return True
        if not self.is_on:
            return False
        verdict = await asyncio.to_thread(self.guard.verdict, bytes(utterance))
        if verdict == SAME:
            self.has_asked_again = False
            return False
        await self.answer_someone_else(assistant, utterance, verdict)
        return True

    async def answer_someone_else(self, assistant, utterance: bytes, verdict: str) -> None:
        is_called = await self.is_called(assistant, utterance)
        is_heard = is_called or self.is_listening(assistant)
        if (is_heard or assistant.is_near_speech) and self.stops(assistant, await assistant.command_text(utterance), is_heard):
            await assistant.end_conversation()
            return
        if not is_heard:
            await self.helps_before_the_name(assistant, await assistant.words_with_a_late_name(utterance), utterance, at_once=True)
            return
        said = await assistant.command_text(utterance)
        text = assistant.without_wake(said)
        if await self.helps_before_the_name(assistant, said, utterance) or await self.helps(assistant, text, utterance):
            return
        if verdict == NOT_SURE:
            if is_called or (has_words(text) and not self.has_asked_again):
                await self.ask_again(assistant)
        elif is_called and self.may_tell():
            self.told_at = self.clock()
            await assistant.say_all([ONLY_THE_TAUGHT_VOICE])

    @staticmethod
    def stops(assistant, said: str, is_heard: bool) -> bool:
        rules = assistant.wake_rules()
        if has_more_than_a_stop(said, rules):
            return False
        is_said_to_her = is_heard and (is_a_plain_stop(said, rules) or assistant.only_stops(assistant.without_wake(said)))
        return is_said_to_her or (assistant.is_near_speech and sounds_like_stop(said, rules))

    async def is_called(self, assistant, utterance: bytes) -> bool:
        rules = assistant.wake_rules()
        opening = await assistant.opening_of(utterance, rules)
        if find_switch(opening, rules) is not None:
            return True
        return assistant.wake_enabled and find_wake(opening, assistant.bare_wake, rules)[0]

    @staticmethod
    def is_listening(assistant) -> bool:
        return assistant.wake_enabled and (time.time() < assistant.listening_until or assistant.mode == PUSH_TO_TALK)

    async def ask_again(self, assistant) -> None:
        self.has_asked_again = True
        if line := self.guard.words_when_not_sure(SAY_IT_AGAIN):
            await assistant.say_all([line], follow_up=not self.guard.is_unreadable)

    def may_tell(self) -> bool:
        return self.told_at is None or self.clock() - self.told_at >= TOLD_AGAIN_AFTER_SECONDS

    async def continues(self, assistant, more: bytes) -> str:
        if not more:
            return STAYS_OUT
        if not self.is_on:
            return JOINS
        verdict = await asyncio.to_thread(self.guard.verdict, bytes(more))
        if verdict == SAME:
            return JOINS
        text = await assistant.command_text(more)
        if is_exit(assistant.without_wake(text)) and is_a_plain_stop(text, assistant.wake_rules()):
            return JOINS
        if await self.helps_before_the_name(assistant, text, more) or await self.helps(assistant, text, more):
            return SETTLED
        if verdict == NOT_SURE and has_words(text):
            await self.ask_again(assistant)
            return SETTLED
        return STAYS_OUT

    async def look(self, talk: list[dict], text: str, ask: AskForHelp | None = None) -> str | None:
        if not has_words(text):
            return ""
        try:
            return await (ask or self.ask_for_help)([*talk, {"role": "user", "content": text}])
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            log.warning("couldn't ask the brain whether someone needs help: %r", error)
            return None
        except Exception:
            log.exception("a look for danger broke; the others go on")
            return None

    def talk_about_help(self) -> list[dict]:
        if self.clock() - self.helped_at > HELP_TALK_SECONDS:
            self.help_talk = []
        return self.help_talk

    async def help_for(self, text: str) -> str:
        return await self.look(self.talk_about_help(), text) or ""

    async def first_look(self, talk: list[dict], text: str) -> str | None:
        if self.look_places.locked() and self.looks_waiting >= MOST_LOOKS_WAITING:
            log.warning("too many looks for danger hang; the newest one is left out")
            return None
        self.looks_waiting += 1
        try:
            await self.look_places.acquire()
        finally:
            self.looks_waiting -= 1
        held = [self.look_places]

        def give_place_away() -> None:
            if held:
                held.pop().release()

        timer = asyncio.get_running_loop().call_later(LOOK_KEEPS_ITS_PLACE_SECONDS, give_place_away)
        try:
            return await self.look_twice(talk, text)
        finally:
            timer.cancel()
            give_place_away()

    async def look_twice(self, talk: list[dict], text: str) -> str | None:
        reply = await self.look(talk, text)
        return await self.look(talk, text) if reply is None else reply

    async def short_look(self, talk: list[dict], text: str) -> str | None:
        try:
            return await asyncio.wait_for(self.look(talk, text), WHOLE_SENTENCE_SECONDS)
        except asyncio.TimeoutError:
            return None

    async def look_after_name(self, talk: list[dict], order: str, utterance: bytes) -> str | None:
        known = getattr(utterance, "help_after_name", None)
        return await self.short_look(talk, order) if known is None else known

    async def every_help(self, talk: list[dict], text: str, order: str, found: str, utterance: bytes) -> tuple[list[str], bool]:
        whole, after_name = await asyncio.gather(self.short_look(talk, text), self.look_after_name(talk, order, utterance))
        return [*dict.fromkeys(reply for reply in (whole, found, after_name) if reply)], after_name is not None

    async def help_for_a_speaker(self, text: str, client: str, utterance: Utterance) -> str:
        rules, talk = self.wake_rules(), self.talk_about_help()
        before = words_before_wake(text, rules)
        if not before:
            return ""
        look = asyncio.create_task(self.first_look(talk, before))
        order, replies = find_wake(text, rules=rules)[1], [""]
        if await is_found_in_time(look, order, rules):
            if not look.result():
                return ""
            replies, _ = await self.every_help(talk, text, order, look.result(), utterance)
            if len(replies) == 1:
                return replies[0]
        keeping = asyncio.create_task(self.keep_late_help(client, look, talk, text, before, utterance))
        self.keeping.add(keeping)
        keeping.add_done_callback(self.keeping.discard)
        return replies[0]

    async def keep_late_help(self, client: str, look: asyncio.Task, talk: list[dict], text: str, before: str,
                             utterance: Utterance) -> None:
        if not await look:
            return
        ask = self.ask_for_help_text or self.ask_for_help
        order = find_wake(text, rules=self.wake_rules())[1]
        found = await asyncio.gather(*(self.look(talk, words, ask) for words in (text, before, order)))
        log.info("heard danger before the name through a speaker; the help comes with its next words")
        self.keep_for(client, *(LateHelp(reply, utterance, self.clock()) for reply in found if reply))

    def keep_for(self, client: str, *found: LateHelp) -> None:
        self.late_help[client] = newest_of_each_kind([*self.late_help.get(client, []),
                                                      *(late for late in found if not is_repeat(late.reply, late.utterance.heard))])

    def with_late_help(self, client: str, text: str) -> str:
        wanted = [late for late in self.late_help.pop(client, []) if self.clock() - late.found_at <= HELP_TALK_SECONDS]
        self.being_said[client] = wanted
        return " ".join([*(late.reply for late in wanted if not is_repeat(late.reply, [plain_speech(text)])), text])

    def settle_late_help(self, client: str, text: str, is_said: bool) -> None:
        unsaid = self.being_said.pop(client, [])
        if not is_said:
            self.late_help[client] = newest_of_each_kind([*unsaid, *self.late_help.get(client, [])])
        elif client in self.newest:
            self.newest[client].heard.append(plain_speech(text))
            self.late_help[client] = [late for late in self.late_help.get(client, []) if not is_repeat(late.reply, late.utterance.heard)]

    async def helps_before_the_name(self, assistant, text: str, utterance: bytes, at_once: bool = False) -> bool:
        return await assistant.answered_danger_before_the_name(text, utterance, at_once, is_someone_else=True)

    async def helps(self, assistant, text: str, utterance: bytes = b"") -> bool:
        reply = await self.help_for(text)
        if not reply:
            return False
        log.info("someone else may be in danger; giving the help reply")
        await assistant.give_help(text, [reply], self.note_help, utterance)
        return True

    def note_help(self, text: str, reply: str) -> None:
        self.helped_at = self.clock()
        self.help_talk = [*self.help_talk, {"role": "user", "content": text},
                          {"role": "assistant", "content": reply}][-HELP_TALK_MESSAGES:]

    def listen_beside(self, assistant, audio: bytes) -> None:
        hearing = asyncio.create_task(self.hear_beside(assistant, audio))
        self.keeping.add(hearing)
        hearing.add_done_callback(self.keeping.discard)

    async def hear_beside(self, assistant, audio: bytes) -> None:
        try:
            text = await assistant.whisper_text(audio)
            if is_a_stop_over_her(text, assistant.wake_rules()):
                await assistant.end_conversation()
                return
        except Exception:
            log.exception("couldn't hear whether someone talking over Arty said stop")
            return
        if self.beside is None or self.beside.done():
            self.beside = asyncio.create_task(self.stop_for_danger(assistant, audio, text))

    async def stop_for_danger(self, assistant, audio: bytes, text: str) -> None:
        try:
            before = words_before_wake(text, assistant.wake_rules())
            if not ((before and await self.help_for(before)) or await self.help_for(text)):
                return
            if assistant.speaking and not await assistant.interrupt():
                return
            assistant.hear(Utterance(audio, overlapped=True))
        except Exception:
            log.exception("couldn't check whether someone talking over Arty needs help")

    async def follow(self, assistant, wish: str) -> None:
        try:
            note = self.carry_out(assistant, wish)
        except OSError as error:
            log.error("couldn't change the taught voice: %r", error)
            note = COULD_NOT_SAVE
        await self.show(note)

    def carry_out(self, assistant, wish: str) -> str | None:
        note = None
        if wish == TEACH:
            note = self.begin_teaching(assistant)
        elif wish == STOP_TEACHING and self.teaching:
            self.teaching, note = None, STOPPED_TEACHING
        elif wish == FORGET:
            self.teaching = None
            self.guard.forget()
        elif wish in (ON, OFF):
            note = self.guard.switch(wish == ON) or None
        return note

    def begin_teaching(self, assistant) -> str:
        if problem := self.guard.why_not_taught():
            return problem
        if assistant.mode == MUTED:
            return MUTED_NOW
        assistant.end_live_talk()
        self.teaching = Teaching(self.guard.model, self.clock)
        self.teaching.is_talked_over = assistant.still_talking()
        self.teaching.begins_by_itself = assistant.accepts()
        beginning = Utterance(b"")
        beginning.waited_behind_help = True
        assistant.hear(beginning)
        return TEACHING_NOW

    async def teach(self, assistant, utterance: bytes) -> None:
        lesson = self.teaching
        if not utterance:
            await assistant.say_all(lesson.ask(FIRST))
            return
        if not lesson.has_begun:
            if not await self.helps(assistant, await assistant.command_text(utterance), utterance) and not lesson.begins_by_itself:
                await assistant.say_all(lesson.ask(FIRST))
            return
        if lesson.began_during(utterance):
            await self.helps(assistant, await assistant.command_text(utterance), utterance)
            return
        lesson.tries += 1
        said = await assistant.command_text(utterance)
        if not has_read(said, lesson.sentence):
            if not await self.helps(assistant, said, utterance) and lesson is self.teaching:
                await assistant.say_all(lesson.ask(NOT_THAT_SENTENCE))
            return
        problem = lesson.take(await asyncio.to_thread(lesson.model.listen, bytes(utterance)))
        if lesson is not self.teaching:
            return
        if problem or not lesson.is_done:
            await assistant.say_all(lesson.ask(problem))
            return
        try:
            note = self.guard.learn(lesson.samples)
        except OSError as error:
            log.error("couldn't save the taught voice: %r", error)
            note = COULD_NOT_SAVE
        await self.end_teaching(note or LEARNED)
        await assistant.say_all([note or LEARNED])

    async def end_teaching(self, note: str) -> None:
        self.teaching = None
        await self.show(note)

    async def show(self, note: str | None = None) -> None:
        status = self.guard.status()
        await self.tell_the_page({**status, "teaching": self.teaching is not None, "note": status["note"] if note is None else note})


def brain_help_fetch(http, brain_url: str, brain_key: str, for_a_speaker: bool = False) -> AskForHelp:
    kind = {"for_a_speaker": True} if for_a_speaker else {}

    async def fetch(messages: list[dict]) -> str:
        async with http.post(f"{brain_url}/voice/help", json={"messages": messages, **kind}, headers={"Authorization": f"Bearer {brain_key}"},
                             timeout=aiohttp.ClientTimeout(total=HELP_TIMEOUT_SECONDS)) as response:
            if response.status != 200:
                raise ValueError(f"brain said {response.status}")
            answer = await response.json(content_type=None)
        reply = answer.get("help") if isinstance(answer, dict) else None
        if not isinstance(reply, str):
            raise ValueError("the brain's answer had no help text")
        return reply

    return fetch
