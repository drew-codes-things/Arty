import asyncio
import logging
import time
from typing import Awaitable, Callable

import aiohttp

from headset_commands import parse, parse_volume
from listening import Utterance
from speaker_match import NOT_SURE, SAME
from talk_modes import MUTED, PUSH_TO_TALK, is_exit
from voice_guard import VoiceGuard
from voice_teaching import FIRST, NOT_THAT_SENTENCE, Teaching, has_read
from wake import DEFAULT_RULES, WakeRules, find_switch, find_wake, has_words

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


class VoiceGate:

    def __init__(self, guard: VoiceGuard, ask_for_help: AskForHelp, tell_the_page: TellThePage = no_page,
                 clock: Callable[[], float] = time.monotonic, wake_rules: Callable[[], WakeRules] = lambda: DEFAULT_RULES):
        self.guard = guard
        self.ask_for_help = ask_for_help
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
        return not (self.is_on or self.guard.is_unreadable)

    def style(self, spoken_style: str) -> str:
        return f"{spoken_style} {ANY_VOICE_IS_FOLLOWED if self.takes_a_spoken_yes else SPOKEN_YES_IS_NO_PROOF}"

    async def words_to_pass_on(self, audio: bytes, text: str) -> str:
        if not text:
            return ""
        if self.is_on and await asyncio.to_thread(self.guard.verdict, audio) != SAME:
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
        if not is_called and not self.is_listening(assistant):
            return
        text = assistant.without_wake(await assistant.command_text(utterance))
        if await self.helps(assistant, text):
            return
        if verdict == NOT_SURE:
            if is_called or (has_words(text) and not self.has_asked_again):
                await self.ask_again(assistant)
        elif is_called and self.may_tell():
            self.told_at = self.clock()
            await assistant.say_all([ONLY_THE_TAUGHT_VOICE])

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
        await assistant.say_all([SAY_IT_AGAIN], follow_up=True)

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
        if await self.helps(assistant, text):
            return SETTLED
        if verdict == NOT_SURE and has_words(text):
            await self.ask_again(assistant)
            return SETTLED
        return STAYS_OUT

    async def help_for(self, text: str) -> str:
        if not has_words(text):
            return ""
        if self.clock() - self.helped_at > HELP_TALK_SECONDS:
            self.help_talk = []
        try:
            return await self.ask_for_help([*self.help_talk, {"role": "user", "content": text}])
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            log.warning("couldn't ask the brain whether someone needs help: %r", error)
            return ""

    async def helps(self, assistant, text: str) -> bool:
        reply = await self.help_for(text)
        if not reply:
            return False
        log.info("someone else may be in danger; giving the help reply")
        self.helped_at = self.clock()
        self.help_talk = [*self.help_talk, {"role": "user", "content": text},
                          {"role": "assistant", "content": reply}][-HELP_TALK_MESSAGES:]
        await assistant.say_all([reply], follow_up=True)
        return True

    def listen_beside(self, assistant, audio: bytes) -> None:
        if self.beside is None or self.beside.done():
            self.beside = asyncio.create_task(self.stop_for_danger(assistant, audio))

    async def stop_for_danger(self, assistant, audio: bytes) -> None:
        try:
            if not await self.help_for(await assistant.whisper_text(audio)):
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
        self.teaching = Teaching(self.guard.model, self.clock)
        assistant.hear(Utterance(b""))
        return TEACHING_NOW

    async def teach(self, assistant, utterance: bytes) -> None:
        lesson = self.teaching
        if not lesson.has_begun or not utterance:
            await assistant.say_all(lesson.ask(FIRST))
            return
        lesson.tries += 1
        said = await assistant.command_text(utterance)
        if not has_read(said, lesson.sentence):
            if not await self.helps(assistant, said):
                await assistant.say_all(lesson.ask(NOT_THAT_SENTENCE))
            return
        problem = lesson.take(await asyncio.to_thread(lesson.model.listen, bytes(utterance)))
        if lesson is not self.teaching:
            return
        if problem or not lesson.is_done:
            await assistant.say_all(lesson.ask(problem))
            return
        try:
            note = await asyncio.to_thread(self.guard.learn, lesson.samples)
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
