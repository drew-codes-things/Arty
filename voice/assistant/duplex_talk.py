import asyncio
import contextlib
import hashlib
import hmac
import logging
import re
import secrets
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TypeVar

import aiohttp
import numpy

from barge_in import FRAME_BYTES, FRAME_SECONDS, BargeInDetector
from listening import WHISPER_RATE
from satellite import HungUp, encode_event, read_event
from speaking import plain_speech
from talk_modes import WAKE, is_exit
from voice_gate import is_repeat
from wake import (WakeRules, find_switch, find_wake, has_words, is_a_stop_sound, parts_of, sounds_like_stop, without_calls,
                  without_names, words_before_wake)

SERVICE_HOST = "127.0.0.1"
SERVICE_PORT = 10310
SERVICE_RATE = 24000
SAMPLE_BYTES = 2
MOST_CHUNK_BYTES = 32 * 1024
STATUS_SECONDS = 15
ANSWER_SECONDS = 3
STALL_SECONDS = 1.5
QUIET_SECONDS = 20.0
LOOK_SECONDS = 5
REST_SECONDS = 300
AUDIBLE_LEVEL = 200
END_OF_SPEECH_SHARE = 0.1
ROOM_NOISE_PERCENTILE = 20
ABOVE_THE_NOISE = 1.5
ECHO_TAIL_SECONDS = 0.5
ECHO_WORDS_SHARE = 0.7
RECENT_WORDS = 40
PIECES_KEPT = 8
PIECES_SECONDS = 300
FRAMES_TO_FIND_THE_ECHO = 60
MOST_KEPT_CHARS = 8000
MOST_UNFINISHED_CHARS = 400
MOST_AHEAD_SECONDS = 3.0
REPLY_SECONDS = 5.0
PAUSE_SECONDS = 0.5
STILL_COMING_SECONDS = 0.05
PLACE_HOLDS = 32
TRIES_TO_WRITE = 2
WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)?")
SENTENCE_END = re.compile(r"[.!?]\s*$")
BETWEEN_SENTENCES = re.compile(r"[.!?]+\s+")
NOT_RUNNING = "The service for talking at the same time isn't running on this machine."
NOT_SET_UP = "DUPLEX_SECRET isn't set for the voice service, so talking at the same time isn't offered."
NOT_THE_SERVICE = "What answers on the port of the live voice doesn't know its secret, so it isn't used."
SHORTEST_SECRET = 32
NONCE = re.compile(r"[0-9a-f]{32}")
PASSING_ON = "One moment, I'll look at that the usual way."
NOTHING_WAS_DONE = "That was only talk. I haven't done anything. Ask me again and I'll do it the usual way."
STOPPING_THERE = "Let me stop there."
SAY_THE_REST_AGAIN = "If you asked for something else, I haven't done it. Please ask me again."
SAY_IT_AGAIN = "I didn't catch the last thing you said. Please say it again."
ONLY_TALK = "(only talk, nothing was done: {said})"
SAID_NOTHING = {"claimed": False, "unfit": False}
UNAVAILABLE = {"available": False, "ready": False, "note": NOT_RUNNING}

ENDED, EXIT, SWITCH, HAND_OVER, CLAIMED, UNFIT, FAILED, QUIET = "ended", "exit", "switch", "hand_over", "claimed", "unfit", "failed", "quiet"
View = tuple[str, list[dict]]
AskLook = Callable[[str, str, list[dict]], Awaitable[dict]]
Keep = Callable[[str, str, str], Awaitable[None]]
TellThePage = Callable[[dict], Awaitable[None]]

UNSEEN, HARMLESS, DANGER = "unseen", "harmless", "danger"

Found = TypeVar("Found")
SENTENCES = {HAND_OVER: PASSING_ON, CLAIMED: NOTHING_WAS_DONE, UNFIT: STOPPING_THERE}

log = logging.getLogger("arty-voice")


class NotNow(Exception):
    pass


@dataclass(frozen=True)
class Ending:
    kind: str
    text: str = ""
    quietly: bool = False
    turns_on: bool = False
    was_looked_at: bool = True
    has_request: bool = False
    danger: str = ""
    has_a_stop: bool = False

    def stops_the_request(self) -> bool:
        return self.kind == EXIT or (self.kind == SWITCH and not self.turns_on)


@dataclass(eq=False)
class Taken:
    utterance: bytes
    text: asyncio.Future[str] | None = None
    words: str = ""
    state: str = UNSEEN
    tries: int = 0
    has_request: bool = False
    danger: str = ""
    came_after_the_press: bool = False
    is_withdrawn: bool = False

    def is_an_order(self) -> bool:
        return self.came_after_the_press and not self.is_withdrawn

    def has_a_withdrawn_request(self) -> bool:
        return self.is_withdrawn and self.has_request

    def words_to_answer(self) -> str:
        return self.danger if self.has_a_withdrawn_request() and self.danger else self.words


@dataclass(frozen=True)
class HandedOn:
    text: str
    sentences: list[bytes]
    looked_into: list[str]
    has_request: bool = False
    is_withdrawn: bool = False


class TakenIn:

    def __init__(self):
        self.entries: list[Taken] = []
        self.arrived = asyncio.Event()

    def put(self, utterance: bytes, came_after_the_press: bool = False) -> None:
        if len(self.entries) >= PLACE_HOLDS and (harmless := self.first(HARMLESS)):
            self.entries.remove(harmless)
        self.entries.append(Taken(utterance, came_after_the_press=came_after_the_press))
        self.arrived.set()

    def first(self, state: str) -> Taken | None:
        return next((entry for entry in self.entries if entry.state == state), None)

    def tells_of_danger(self) -> bool:
        return self.first(DANGER) is not None

    def withdraw_requests(self) -> None:
        for entry in self.entries:
            entry.is_withdrawn = True

    def said_after_a_stop(self) -> list[Taken]:
        return [entry for entry in self.entries if entry.state == UNSEEN and not entry.is_withdrawn]

    def hears_a_stop(self, said_later: list[Taken]) -> None:
        for entry in self.entries:
            entry.is_withdrawn = entry not in said_later
            entry.came_after_the_press = entry.came_after_the_press or entry in said_later

    def to_hand_over(self) -> list[Taken]:
        ready = [entry for entry in self.entries if entry.state == DANGER or (
            entry.state != UNSEEN and not entry.came_after_the_press and not entry.has_a_withdrawn_request())]
        has_a_withdrawn_danger = any(entry.is_withdrawn and entry.state == DANGER for entry in ready)
        return [entry for entry in ready if entry.is_withdrawn or not has_a_withdrawn_danger]

    def hands_over(self) -> str:
        ready = self.to_hand_over()
        words = " ".join(entry.words_to_answer() for entry in ready)
        self.entries = [entry for entry in self.entries if entry not in ready]
        return words


class SteadyResampler:

    def __init__(self, from_rate: int, to_rate: int):
        self.step = from_rate / to_rate
        self.last = numpy.zeros(0)
        self.position = 0.0

    def feed(self, pcm: bytes) -> bytes:
        samples = numpy.concatenate((self.last, numpy.frombuffer(pcm, "<i2").astype(numpy.float64)))
        count = max(0, int(numpy.ceil((len(samples) - 1 - self.position) / self.step)))
        wanted = self.position + numpy.arange(count) * self.step
        made = numpy.interp(wanted, numpy.arange(len(samples)), samples) if count else numpy.zeros(0)
        self.position += count * self.step - (len(samples) - 1)
        self.last = samples[-1:]
        return numpy.round(made).astype("<i2").tobytes()


def chunks(pcm: bytes) -> list[bytes]:
    return [pcm[start:start + MOST_CHUNK_BYTES] for start in range(0, len(pcm), MOST_CHUNK_BYTES)]


def is_audible(pcm: bytes) -> bool:
    samples = numpy.frombuffer(pcm, "<i2")
    return bool(len(samples)) and int(numpy.abs(samples.astype(int)).max()) > AUDIBLE_LEVEL


def up_to_the_last_word(pcm: bytes) -> bytes:
    whole = len(pcm) - len(pcm) % FRAME_BYTES
    frames = numpy.frombuffer(pcm[:whole], "<i2").astype(numpy.float64).reshape(-1, FRAME_BYTES // SAMPLE_BYTES)
    if not len(frames):
        return pcm
    levels = numpy.sqrt(numpy.mean(numpy.square(frames), axis=1))
    quietest_word = max(levels.max() * END_OF_SPEECH_SHARE, numpy.percentile(levels, ROOM_NOISE_PERCENTILE) * ABOVE_THE_NOISE)
    spoken = numpy.nonzero(levels > quietest_word)[0]
    return pcm[:(int(spoken[-1]) + 1) * FRAME_BYTES] if len(spoken) else pcm


def words_of(text: str) -> list[str]:
    return [word.lower() for word in WORD.findall(text)]


def when_it_ended(utterance: bytes) -> float:
    return getattr(utterance, "speech_ended", None) or time.monotonic()


def is_mostly(heard: list[str], said: list[str]) -> bool:
    return sum(word in said for word in heard) >= ECHO_WORDS_SHARE * len(heard)


def stretches_with(heard: list[str], said: str) -> list[str]:
    spoken = list(WORD.finditer(said))[-RECENT_WORDS:]
    own = [word[0].lower() for word in spoken]
    firsts = [first for first in range(len(own) - len(heard) + 1) if own[first:first + len(heard)] == heard]
    return [said[spoken[first].start():spoken[first + len(heard) - 1].end()] for first in firsts]


def already_written(text: str) -> asyncio.Future[str]:
    written = asyncio.get_running_loop().create_future()
    written.set_result(text)
    return written


def shortened(text: str) -> str:
    if len(text) <= MOST_UNFINISHED_CHARS // 2:
        return text
    end = text[-MOST_UNFINISHED_CHARS // 2:]
    return end.partition(" ")[2] or end


def heard_for_all(sentences: list[bytes]) -> list[str]:
    return [words for words in sentences[0].heard if all(words in sentence.heard for sentence in sentences)] if sentences else []


def is_only_the_help(assistant, look: asyncio.Task | None) -> bool:
    if look is None or not look.done() or look.cancelled() or look.exception():
        return False
    answered = "".join(message["content"] for message in assistant.conversation.history()[-1:])
    return bool(answered) and is_repeat(answered, [plain_speech(look.result())])


class LineTalk:

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer

    def send(self, pcm: bytes) -> None:
        for chunk in chunks(pcm):
            self.writer.write(encode_event("audio-chunk", None, chunk))

    async def next(self) -> tuple[bytes, str]:
        kind, data, payload = await read_event(self.reader)
        if kind != "audio-chunk":
            raise NotNow(str(data.get("why") or data.get("note") or kind))
        return payload, str(data.get("text") or "")

    def stop(self) -> None:
        try:
            self.writer.write(encode_event("stop"))
        finally:
            self.writer.close()


def secret_from(environment: Mapping[str, str], brain_key: str) -> str:
    secret = environment.get("DUPLEX_SECRET", "").strip()
    if not secret:
        return ""
    if len(secret) < SHORTEST_SECRET or secret == brain_key:
        log.warning("DUPLEX_SECRET must have at least %d characters and not be the brain's key, so it isn't used", SHORTEST_SECRET)
        return ""
    return secret


class ServiceLine:

    def __init__(self, secret: str, port: int = SERVICE_PORT):
        self.secret, self.port = secret, port

    def proof(self, side: str, own_nonce: str, services_nonce: str) -> str:
        return hmac.new(self.secret.encode(), f"{side} {own_nonce} {services_nonce}".encode(), hashlib.sha256).hexdigest()

    async def greet(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> str:
        own_nonce = secrets.token_hex(16)
        writer.write(encode_event("hello", {"nonce": own_nonce}))
        kind, told, _ = await read_event(reader)
        services_nonce, given = str(told.get("nonce")), str(told.get("proof")).encode()
        if kind != "hello" or not NONCE.fullmatch(services_nonce) or not hmac.compare_digest(given, self.proof("service", own_nonce, services_nonce).encode()):
            raise NotNow(NOT_THE_SERVICE)
        return self.proof("caller", own_nonce, services_nonce)

    async def ask(self, kind: str, data: dict) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, str, dict]:
        if not self.secret:
            raise NotNow(NOT_SET_UP)
        async with asyncio.timeout(ANSWER_SECONDS):
            reader, writer = await asyncio.open_connection(SERVICE_HOST, self.port)
            try:
                writer.write(encode_event(kind, {"proof": await self.greet(reader, writer), **data}))
                answer, told, _ = await read_event(reader)
            except BaseException:
                writer.close()
                raise
        return reader, writer, answer, told

    async def status(self, is_wanted: bool) -> dict:
        _, writer, kind, told = await self.ask("status", {"wanted": is_wanted})
        writer.close()
        note = str(told.get("note") or "")
        return {"available": kind == "status" and told.get("available") is True, "ready": told.get("ready") is True, "note": note}

    async def open(self) -> LineTalk:
        reader, writer, kind, told = await self.ask("start", {})
        if kind != "started" or told.get("rate") != SERVICE_RATE:
            writer.close()
            raise NotNow(str(told.get("note") or told.get("why") or kind))
        return LineTalk(reader, writer)


LINE_PROBLEMS = (OSError, TimeoutError, HungUp, ValueError, NotNow)
BRAIN_PROBLEMS = (aiohttp.ClientError, OSError, TimeoutError, ValueError)


class Exchange:

    def __init__(self, line: LineTalk | None, chat_id: str, earlier: list[dict]):
        self.line, self.chat_id, self.earlier = line, chat_id, earlier
        self.sounds: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.heard: list[tuple[float, str]] = []
        self.passed_over: list[str] = []
        self.place = TakenIn()
        self.sentences: list[bytes] = []
        self.opening: Taken | None = None
        self.waiting = ""
        self.was_not_caught = False
        self.said = ""
        self.not_looked_at = ""
        self.looked_at = ""
        self.has_new_words = asyncio.Event()
        self.has_replied = asyncio.Event()
        self.is_pausing = self.is_replying = False
        self.wordless_seconds = self.quiet_seconds = 0.0
        self.replied_at: list[float] = []
        self.reply_began_at = self.reply_before_began_at = 0.0
        self.plays_until = 0.0
        self.to_skip = 0
        self.audible_at = time.monotonic()

    def has_to_ask_again(self) -> bool:
        was_not_caught, self.was_not_caught = self.was_not_caught, False
        return was_not_caught

    def hears(self, text: str, spoken_at: float) -> None:
        self.heard.append((spoken_at, text))
        self.passed_over.clear()

    def with_what_was_passed_over(self, words: str) -> str:
        return " ".join((*self.passed_over, words))

    def all_heard(self) -> str:
        return " ".join(text for _, text in self.heard)

    def unanswered(self) -> str:
        now = time.monotonic()
        last_reply = max((ended for ended in self.replied_at if ended <= now), default=0.0)
        return self.heard_since(min(last_reply, self.reply_began_at))

    def heard_since(self, moment: float) -> str:
        return " ".join(text for spoken_at, text in self.heard if spoken_at > moment)

    def waiting_after(self, ending: Ending) -> str:
        if ending.kind in (ENDED, FAILED, QUIET):
            return self.unanswered()
        if ending.kind in (CLAIMED, UNFIT):
            return self.heard_since(max(self.reply_before_began_at, self.heard[0][0]))
        return self.heard_since(self.reply_began_at)

    def hands_over(self) -> str:
        waiting, self.waiting = self.waiting, ""
        return f"{waiting} {self.place.hands_over()}".strip()

    def hands_on(self, assistant) -> HandedOn:
        seen = self.place.to_hand_over()
        dangers = [entry for entry in seen if entry.state == DANGER]
        sentences = list(self.sentences) if self.waiting and not dangers else []
        for entry in dangers or seen:
            sentences.extend(self.sentences if entry is self.opening else [entry.utterance])
        looked_into = [part for entry in dangers for part in (entry.words, assistant.without_wake(entry.text.result()))]
        has_request = bool(dangers) and any(entry.has_request for entry in seen)
        return HandedOn(self.hands_over(), sentences, looked_into, has_request, any(entry.is_withdrawn for entry in dangers))

    def drop_unplayed(self) -> None:
        while not self.sounds.empty():
            self.sounds.get_nowait()

    def seconds_ahead(self) -> float:
        return max(0.0, self.plays_until - time.monotonic())

    def plays(self, sound: bytes) -> None:
        now, seconds = time.monotonic(), len(sound) / (SERVICE_RATE * SAMPLE_BYTES)
        self.plays_until = max(now, self.plays_until) + seconds
        self.sounds.put_nowait(sound)
        self.wordless_seconds += seconds
        if self.wordless_seconds >= PAUSE_SECONDS and not self.is_pausing:
            self.is_pausing = True
            self.has_new_words.set()
        if is_audible(sound):
            if self.quiet_seconds >= PAUSE_SECONDS or not self.has_replied.is_set():
                self.reply_before_began_at, self.reply_began_at = self.reply_began_at, now
            self.audible_at, self.quiet_seconds, self.is_replying = now, 0.0, True
            self.has_replied.set()
            return
        self.quiet_seconds += seconds
        if self.quiet_seconds >= PAUSE_SECONDS:
            self.ends_a_reply()

    def ends_a_reply(self) -> None:
        if self.is_replying:
            self.replied_at.append(self.plays_until)
            self.is_replying = False

    def says(self, text: str) -> None:
        self.said += text
        self.not_looked_at += text
        self.wordless_seconds, self.is_pausing = 0.0, False
        if SENTENCE_END.search(self.said):
            self.ends_a_reply()
        self.has_new_words.set()

    def words_to_look_at(self) -> str:
        words = self.not_looked_at
        if not self.is_pausing and not SENTENCE_END.search(words):
            words = words[:len(words) - len(words.split(" ")[-1])]
        finished = max(words.rfind(mark) for mark in ".!?") + 1
        self.not_looked_at = shortened(self.not_looked_at[finished:])
        looked_at, self.looked_at = self.looked_at, words[finished:].strip()
        return "" if words.strip() == looked_at else words.strip()

    def last_words(self) -> str:
        return shortened(self.said).strip()

    async def to_play(self) -> AsyncIterator[bytes]:
        while (sound := await self.sounds.get()) is not None:
            yield sound


class DuplexTalk:

    def __init__(self, line: ServiceLine, ask_look: AskLook, keep: Keep, tell_the_page: TellThePage, quiet_seconds: float = QUIET_SECONDS):
        self.line, self.ask_look, self.keep, self.tell_the_page = line, ask_look, keep, tell_the_page
        self.quiet_seconds = quiet_seconds
        self.is_on = False
        self.wish_changed = asyncio.Event()
        self.status = dict(UNAVAILABLE)
        self.noted = ""
        self.exchange: Exchange | None = None
        self.said = ""
        self.is_listening = False
        self.echo = BargeInDetector()
        self.frames_held_back = 0
        self.called_off = asyncio.Event()
        self.stopped = asyncio.Event()
        self.assistant = None
        self.current: Exchange | None = None
        self.late_for: Exchange | None = None
        self.answering: Exchange | None = None
        self.careful_chat = self.unsure_chat = ""
        self.echoes_of_danger: list[tuple[float, str]] = []
        self.pieces: deque[tuple[float, str]] = deque(maxlen=PIECES_KEPT)
        self.keeping: set[asyncio.Task] = set()
        self.rests_until = 0.0

    def follow(self, is_on: bool) -> None:
        self.is_on = is_on
        self.wish_changed.set()
        if not is_on:
            self.called_off.set()

    async def ask_how_it_stands(self) -> None:
        try:
            self.status = await self.line.status(True) if self.is_on else self.status_while_off()
        except NotNow as error:
            self.status = {**UNAVAILABLE, "note": str(error)}
        except LINE_PROBLEMS:
            self.status = dict(UNAVAILABLE)
        if self.status["note"] != self.noted:
            self.noted = self.status["note"]
            log.info("the live voice: %s", self.noted or "offered")
        await self.tell_the_page(self.status)

    def status_while_off(self) -> dict:
        is_set_up = bool(self.line.secret)
        return {"available": is_set_up, "ready": False, "note": "" if is_set_up else NOT_SET_UP}

    async def keep_fresh(self) -> None:
        while True:
            self.wish_changed.clear()
            await self.ask_how_it_stands()
            try:
                await asyncio.wait_for(self.wish_changed.wait(), STATUS_SECONDS)
            except TimeoutError:
                continue

    def is_talking(self) -> bool:
        return self.exchange is not None

    def said_so_far(self) -> str:
        return self.exchange.said if self.exchange else self.said

    @property
    def was_stopped(self) -> bool:
        return self.stopped.is_set()

    def end(self) -> None:
        if self.current and not self.was_stopped and self.assistant.still_talking():
            self.late_for = self.current
        self.stopped.set()
        self.called_off.set()
        for exchange in filter(None, (self.current, self.answering)):
            exchange.place.withdraw_requests()

    def takes_in(self, utterance: bytes, is_accepted: bool) -> bool:
        if not utterance:
            return False
        after_a_press = self.answering if self.was_stopped else None
        exchange, self.late_for = self.late_for or (self.current or after_a_press if is_accepted else None), None
        if exchange is None:
            return False
        exchange.place.put(utterance, self.was_stopped)
        return True

    def hand_back(self, place: TakenIn, is_wanted: Callable[[Taken], bool]) -> None:
        ready = [entry for entry in place.entries if is_wanted(entry)]
        place.entries = [entry for entry in place.entries if entry not in ready]
        for entry in ready:
            entry.utterance.waited_behind_help = True
            self.assistant.hear(entry.utterance)

    def sentences_taken(self) -> list[bytes]:
        exchange = self.current or self.answering
        return [entry.utterance for entry in exchange.place.entries] if exchange else []

    def give_way_to_help(self, words: str, chat_id: str) -> None:
        self.pieces = deque((piece for piece in self.pieces if piece[1] != words), PIECES_KEPT)
        self.notes_words(words, time.monotonic())
        self.settle(chat_id, {"quietly": True})
        self.called_off.set()

    def notes_words(self, words: str, spoken_at: float) -> None:
        self.pieces.append((spoken_at, words))

    @staticmethod
    def with_pieces(earlier: list[dict], pieces: list[str]) -> list[dict]:
        return [*earlier, *({"role": "user", "content": words} for words in pieces if words)]

    def views_of(self, said: str, earlier: list[dict], rules: WakeRules) -> list[View]:
        oldest = time.monotonic() - PIECES_SECONDS
        pieces = [words for spoken_at, words in self.pieces if spoken_at > oldest]
        as_said = said, self.with_pieces(earlier, pieces)
        unnamed = without_names(said, rules), self.with_pieces(earlier, [without_names(words, rules) for words in pieces])
        whole = [as_said] if unnamed == as_said or not words_of(unnamed[0]) else [unnamed, as_said]
        before = words_before_wake(said, rules)
        beside_the_name = [part for part in (before, find_wake(said, rules=rules)[1]) if words_of(part)] if before else []
        return [*whole, *((part, as_said[1]) for part in beside_the_name)]

    async def look_at(self, views: list[View], rules: WakeRules) -> tuple[dict, str]:
        looks = await asyncio.gather(*(self.ask_look(words, "", earlier) for words, earlier in views))
        found = [(look, words) for look, (words, _) in zip(looks, views)]
        dangers = [each for each in found if each[0]["quietly"]]
        if not dangers:
            return found[0]
        as_said = max((words for words, _ in views), key=len)
        whole = [words_of(as_said), words_of(without_names(as_said, rules))]
        if len(dangers) == 1 and words_of(dangers[0][1]) in whole:
            return dangers[0]
        has_request = any(look["hand_over"] and not look["quietly"] for look in looks)
        beside_the_name = " ".join(words for _, words in dangers if words_of(words) not in whole)
        return {**dangers[0][0], "has_request": has_request, "danger": beside_the_name}, without_calls(as_said, rules)

    async def is_its_own_danger(self, said: str, heard: str) -> bool:
        for sentence in {part for stretch in stretches_with(words_of(heard), said) for part in BETWEEN_SENTENCES.split(stretch)}:
            look = await self.look(sentence, "", [])
            if look is None or look["quietly"]:
                return look is not None
        return False

    def settle(self, chat_id: str, look: dict, echo: tuple[float, str] | None = None) -> None:
        if look["quietly"]:
            if not echo:
                self.echoes_of_danger.clear()
            elif self.echoes_of_danger or not self.careful_chat:
                self.echoes_of_danger.append(echo)
            self.careful_chat = self.unsure_chat or chat_id
        self.unsure_chat = ""

    def forget_a_talk_that_is_over(self, earlier: list[dict]) -> None:
        if not earlier:
            self.careful_chat = self.unsure_chat = ""

    def stay_careful(self, before: str, now: str) -> None:
        if self.careful_chat == before:
            self.careful_chat = now
        if self.unsure_chat == before:
            self.unsure_chat = now

    def keep_the_lock_after_a_stop(self, before: str, now: str) -> None:
        if self.echoes_of_danger and self.careful_chat == before:
            self.careful_chat = ""
            self.pieces = deque((piece for piece in self.pieces if piece not in self.echoes_of_danger), PIECES_KEPT)
        self.echoes_of_danger.clear()
        self.stay_careful(before, now)

    def may_start(self, assistant) -> bool:
        gate = assistant.voice_gate
        knows_of_danger = any(getattr(sentence, "help_text", "") for sentence in assistant.utterances.waiting())
        is_ready = not knows_of_danger and self.is_on and self.status["ready"] and time.monotonic() >= self.rests_until
        return (is_ready and assistant.mode == WAKE and assistant.wake_enabled
                and not (gate and gate.is_on) and not assistant.conversation.awaits_reply()
                and assistant.conversation.chat_id not in (self.careful_chat, self.unsure_chat))

    def begin_listening(self) -> None:
        self.echo.reset_turn()
        self.has_played = False
        self.audible_until = 0.0
        self.mic_rest = b""
        self.to_service = SteadyResampler(WHISPER_RATE, SERVICE_RATE)
        self.to_reference = SteadyResampler(SERVICE_RATE, WHISPER_RATE)
        self.is_listening = True

    def play_reference(self, pcm: bytes, rate: int = SERVICE_RATE) -> None:
        if is_audible(pcm):
            self.has_played = True
            self.audible_until = time.monotonic() + ECHO_TAIL_SECONDS
        self.echo.play_on(pcm if rate == WHISPER_RATE else self.to_reference.feed(pcm))

    def hear(self, mic: bytes) -> bytes:
        if not self.is_listening:
            return mic
        data = self.mic_rest + mic
        whole = len(data) - len(data) % FRAME_BYTES
        self.mic_rest = data[whole:]
        cleaned = b"".join(self.without_echo(data[start:start + FRAME_BYTES]) for start in range(0, whole, FRAME_BYTES))
        if self.exchange and cleaned:
            self.exchange.line.send(self.to_service.feed(cleaned))
        return cleaned

    def without_echo(self, frame: bytes) -> bytes:
        found: list[bytes] = []
        self.echo.listener = lambda residual, voiced: found.append(residual)
        self.echo.feed(frame)
        if not self.has_played:
            return frame
        if self.may_be_its_own_voice():
            self.frames_held_back += 1
            return bytes(len(frame))
        return found[0] if found else frame

    def may_be_its_own_voice(self) -> bool:
        return (self.echo.delay.lag is None and self.frames_held_back < FRAMES_TO_FIND_THE_ECHO
                and time.monotonic() < self.audible_until)

    async def takes(self, assistant, command: str, utterance: bytes) -> bool:
        history = assistant.conversation.history()
        views = self.views_of(command, history, assistant.wake_rules())
        self.forget_a_talk_that_is_over(views[-1][1])
        self.notes_words(command, time.monotonic())
        if not self.may_start(assistant):
            return False
        self.stopped.clear()
        self.called_off.clear()
        self.unsure_chat = assistant.conversation.chat_id
        exchange = Exchange(None, assistant.conversation.chat_id, history)
        exchange.opening = Taken(utterance, already_written(command), command)
        exchange.place.entries.append(exchange.opening)
        waiting = [assistant.utterances.get_nowait() for _ in range(assistant.utterances.qsize())]
        for sentence in waiting:
            (exchange.place.put if sentence else assistant.utterances.put_nowait)(sentence)
        self.assistant, self.current = assistant, exchange
        exchange.sentences, assistant.handled = assistant.handled, []
        try:
            return await self.talks(assistant, exchange, command, utterance, views)
        finally:
            self.current, assistant.handled = None, exchange.sentences
            self.watch_over(assistant, exchange)

    async def talks(self, assistant, exchange: Exchange, command: str, utterance: bytes, views: list[View]) -> bool:
        exchange.line = await self.unless(self.called_off, self.called_line(assistant, exchange, views))
        if self.called_off.is_set() and exchange.line:
            exchange.line.stop()
        ending = Ending(ENDED)
        if exchange.line and not self.called_off.is_set():
            exchange.place.entries = [entry for entry in exchange.place.entries if entry is not exchange.opening]
            ending = await self.carry(assistant, exchange, command, utterance)
            log.info("the live talk is over: %s", ending.kind)
            exchange.waiting = exchange.waiting_after(ending)
        elif not self.was_stopped and exchange.opening.state != UNSEEN and len(exchange.place.entries) == 1 and not assistant.still_talking():
            exchange.place.entries.clear()
            return False
        if await self.is_stopped_by(assistant, exchange, ending):
            return True
        if (ending.kind in SENTENCES or ending.kind == SWITCH) and not exchange.place.tells_of_danger():
            await self.say_why(assistant, ending)
            if await self.is_stopped_by(assistant, exchange, ending):
                return True
        handed = exchange.hands_on(assistant)
        self.current, self.late_for = None, exchange if assistant.still_talking() else None
        await self.go_on(assistant, ending, handed)
        if not self.was_stopped and exchange.has_to_ask_again():
            await assistant.say_all([SAY_IT_AGAIN], follow_up=True)
        return True

    async def is_stopped_by(self, assistant, exchange: Exchange, ending: Ending) -> bool:
        while not self.was_stopped and not ending.stops_the_request() and (exchange.place.first(UNSEEN) or self.waits_for_more(assistant, exchange)):
            ending = await self.unless(self.stopped, self.empty(assistant, exchange)) or ending
        if ending.stops_the_request():
            said_later = exchange.place.said_after_a_stop()
            self.end()
            await (assistant.end_conversation() if ending.kind == EXIT else assistant.switch(False))
            exchange.place.hears_a_stop([*said_later, *(entry for entry in exchange.place.entries if entry.is_an_order())])
        elif self.was_stopped:
            await assistant.show_resting_state()
        return self.was_stopped

    def waits_for_more(self, assistant, exchange: Exchange) -> bool:
        has_help_to_say = self.current is exchange and bool(assistant.late_help)
        return assistant.still_talking() and not exchange.place.tells_of_danger() and not has_help_to_say

    async def next_unseen(self, assistant, exchange: Exchange) -> Taken | None:
        while not (entry := exchange.place.first(UNSEEN)):
            is_over = self.was_stopped or self.current is not exchange
            if not self.waits_for_more(assistant, exchange) or (is_over and self.late_for is not exchange):
                break
            await asyncio.sleep(STILL_COMING_SECONDS)
        if entry is None and self.late_for is exchange and not assistant.still_talking():
            self.late_for = None
        return entry

    async def empty(self, assistant, exchange: Exchange) -> Ending | None:
        while entry := await self.next_unseen(assistant, exchange):
            try:
                order = await self.judge(assistant, exchange, entry)
            except Exception:
                log.exception("words of a live talk couldn't be written down or looked at")
                self.give_up(exchange, entry)
                continue
            if order and order.stops_the_request():
                exchange.place.hears_a_stop(exchange.place.said_after_a_stop())
                if not exchange.place.tells_of_danger():
                    return order
        return None

    @staticmethod
    def give_up(exchange: Exchange, entry: Taken) -> None:
        if entry.words:
            entry.state = DANGER
        elif entry.tries >= TRIES_TO_WRITE:
            exchange.was_not_caught = True
            exchange.place.entries.remove(entry)

    async def judge(self, assistant, exchange: Exchange, entry: Taken) -> Ending | None:
        self.unsure_chat = assistant.conversation.chat_id
        if entry.text is None or (entry.text.done() and entry.text.exception()):
            entry.tries += 1
            entry.text = asyncio.ensure_future(assistant.command_text(entry.utterance))
        entry.words = await asyncio.shield(entry.text)
        await assistant.answered_danger_before_the_name(entry.words, entry.utterance, at_once=True)
        already_heard = len(exchange.heard)
        found = await self.ending_for(assistant, exchange, entry.utterance, entry.words)
        if found and found.kind == HAND_OVER:
            entry.words, entry.state = found.text, DANGER if found.quietly or not found.was_looked_at else HARMLESS
            entry.has_request, entry.danger = found.has_request, found.danger
            if found.has_a_stop:
                exchange.place.hears_a_stop(exchange.place.said_after_a_stop())
            return found
        self.unsure_chat = ""
        if len(exchange.heard) > already_heard and self.exchange is not exchange:
            entry.words, entry.state = exchange.heard[-1][1], HARMLESS
        else:
            exchange.place.entries.remove(entry)
            exchange.sentences.append(entry.utterance)
        return found

    def watch_over(self, assistant, exchange: Exchange) -> None:
        place = exchange.place
        if not (place.first(UNSEEN) or self.late_for is exchange):
            if not place.tells_of_danger():
                self.hand_back(place, Taken.is_an_order)
                return
        else:
            self.unsure_chat = assistant.conversation.chat_id
        self.answering = exchange
        watching = asyncio.create_task(self.answer_danger(assistant, exchange))
        self.keeping.add(watching)
        watching.add_done_callback(self.keeping.discard)

    async def answer_danger(self, assistant, exchange: Exchange) -> None:
        begun = [entry for entry in exchange.place.entries if entry.text or entry.state != UNSEEN]
        if not await self.answers_every_danger(assistant, exchange):
            self.unsure_chat = ""
        if exchange.has_to_ask_again():
            await assistant.run_turn(assistant.say_all([SAY_IT_AGAIN], follow_up=True))
        self.answering = None
        self.hand_back(exchange.place, lambda entry: entry.is_an_order() or (entry not in begun and not self.was_stopped))
        self.watch_over(assistant, exchange)

    async def answers_every_danger(self, assistant, exchange: Exchange) -> bool:
        has_answered = False
        while True:
            while await self.empty(assistant, exchange):
                continue
            if not exchange.place.tells_of_danger():
                return has_answered
            await assistant.run_turn(self.answer_what_was_seen(assistant, exchange))
            has_answered = True

    async def answer_what_was_seen(self, assistant, exchange: Exchange) -> None:
        await self.answer(assistant, exchange.hands_on(assistant))

    @staticmethod
    def leaves_a_request_undone(assistant, handed: HandedOn, look: asyncio.Task | None) -> bool:
        return handed.has_request and not handed.is_withdrawn and is_only_the_help(assistant, look) and not assistant.is_withdrawn()

    async def answer(self, assistant, handed: HandedOn) -> None:
        assistant.answers_the_question = False
        assistant.only_helps = handed.is_withdrawn
        assistant.handled = handed.sentences
        assistant.goes_on_after_help = True
        assistant.help_in_front = heard_for_all(handed.sentences)
        about, said_before = handed.sentences[-1] if handed.sentences else b"", assistant.last_said
        look = None
        if handed.looked_into:
            look = assistant.keep(assistant.look_for_hidden_danger(handed.text, about, *handed.looked_into))
        assistant.looks_in_front = set(assistant.looks)
        try:
            await assistant.answer(handed.text)
            assistant.awaits_words = False
            if self.leaves_a_request_undone(assistant, handed, look):
                await assistant.say_all([SAY_THE_REST_AGAIN], follow_up=True)
        except asyncio.CancelledError:
            if handed.looked_into and assistant.interrupted and assistant.last_said == said_before:
                assistant.looks_in_front = {assistant.keep(assistant.look_into(handed.text, about, *handed.looked_into, *parts_of(handed.text)))}
            raise
        finally:
            assistant.handled, assistant.help_in_front = [], []
            assistant.goes_on_after_help = assistant.only_helps = False

    async def called_line(self, assistant, exchange: Exchange, views: list[View]) -> LineTalk | None:
        opening = exchange.opening
        try:
            look, _ = await self.look_at(views, assistant.wake_rules())
            self.settle(assistant.conversation.chat_id, look)
            opening.state = DANGER if look["quietly"] else HARMLESS
            opening.has_request = look["hand_over"] and not look["quietly"]
            return None if look["hand_over"] else await self.line.open()
        except (*LINE_PROBLEMS, *BRAIN_PROBLEMS, KeyError) as error:
            if opening.state == UNSEEN:
                opening.state = DANGER
            log.warning("the live voice couldn't start, using the normal one: %r", error)
            return None

    @staticmethod
    async def unless(pressed: asyncio.Event, work: Awaitable[Found | None]) -> Found | None:
        working, press = asyncio.create_task(work), asyncio.create_task(pressed.wait())
        try:
            await asyncio.wait((working, press), return_when=asyncio.FIRST_COMPLETED)
            return working.result() if working.done() else None
        finally:
            working.cancel()
            press.cancel()
            await asyncio.gather(working, press, return_exceptions=True)

    async def carry(self, assistant, exchange: Exchange, command: str, utterance: bytes) -> Ending:
        first_words = SteadyResampler(WHISPER_RATE, SERVICE_RATE).feed(up_to_the_last_word(utterance))
        exchange.to_skip = len(first_words)
        exchange.hears(command, time.monotonic())
        assistant.muted_until = 0.0
        self.begin_listening()
        exchange.line.send(first_words)
        self.exchange = exchange
        jobs = [asyncio.create_task(job) for job in (
            self.follow_the_page(), self.follow_the_ears(assistant, exchange), self.follow_the_words(exchange),
            self.follow_the_speakers(assistant, exchange), self.follow_the_voice(exchange),
            self.follow_the_start(assistant, exchange))]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            ending = self.ending_of(next(job for job in jobs if job in done))
            if ending.kind not in (FAILED, QUIET):
                return ending
            if ending.kind == FAILED:
                exchange.drop_unplayed()
                self.rests_until = time.monotonic() + REST_SECONDS
            wrong = await self.unless(self.called_off, self.wrong_words(exchange, exchange.last_words()))
            return wrong or ending
        finally:
            self.exchange, self.is_listening, self.said = None, False, exchange.said
            exchange.line.stop()
            for job in jobs:
                job.cancel()
            await assistant.output.stop()
            await asyncio.gather(*jobs, return_exceptions=True)
            await self.remember(assistant, exchange)

    @staticmethod
    def ending_of(job: asyncio.Task) -> Ending:
        try:
            return job.result()
        except Exception:
            log.exception("a part of the live talk broke")
            return Ending(FAILED)

    async def remember(self, assistant, exchange: Exchange) -> None:
        heard, said = exchange.all_heard()[:MOST_KEPT_CHARS], exchange.said.strip()[:MOST_KEPT_CHARS]
        chat_id = exchange.chat_id
        if said and assistant.conversation.chat_id == chat_id:
            assistant.conversation.remember(heard, ONLY_TALK.format(said=said))
            chat_id = assistant.conversation.chat_id
        self.stay_careful(exchange.chat_id, assistant.conversation.chat_id)
        if not said:
            return
        keeping, press = asyncio.create_task(self.keep_words(chat_id, heard, said)), asyncio.create_task(self.called_off.wait())
        self.keeping.add(keeping)
        keeping.add_done_callback(self.keeping.discard)
        try:
            await asyncio.wait((keeping, press), return_when=asyncio.FIRST_COMPLETED)
        finally:
            press.cancel()

    async def keep_words(self, chat_id: str, heard: str, said: str) -> None:
        try:
            await self.keep(chat_id, heard, said)
        except BRAIN_PROBLEMS as error:
            log.warning("couldn't keep the words of the live talk: %r", error)

    async def follow_the_page(self) -> Ending:
        await self.called_off.wait()
        return Ending(ENDED)

    async def follow_the_speakers(self, assistant, exchange: Exchange) -> Ending:
        await assistant.output.play_stream(exchange.to_play(), SERVICE_RATE)
        return Ending(FAILED)

    async def follow_the_voice(self, exchange: Exchange) -> Ending:
        while True:
            try:
                async with asyncio.timeout(STALL_SECONDS):
                    sound, text = await exchange.line.next()
            except NotNow as error:
                log.warning("the live voice ended the talk: %s", error)
                if str(error) not in ("time", "over"):
                    return Ending(FAILED)
                await asyncio.sleep(exchange.seconds_ahead())
                return Ending(QUIET)
            except LINE_PROBLEMS as error:
                log.warning("the live voice failed: %r", error)
                return Ending(FAILED)
            if not sound:
                log.warning("the live voice sent a piece without sound")
                return Ending(FAILED)
            if exchange.to_skip > 0:
                exchange.to_skip -= len(sound)
                continue
            self.play_reference(sound)
            exchange.plays(sound)
            if text:
                exchange.says(text)
            if exchange.seconds_ahead() > MOST_AHEAD_SECONDS:
                log.warning("the live voice sent sound faster than it can be played")
                return Ending(FAILED)

    async def follow_the_words(self, exchange: Exchange) -> Ending:
        while True:
            await exchange.has_new_words.wait()
            exchange.has_new_words.clear()
            if (words := exchange.words_to_look_at()) and (ending := await self.wrong_words(exchange, words)):
                return ending

    async def wrong_words(self, exchange: Exchange, said: str) -> Ending | None:
        look = await self.look("", said, exchange.earlier) if said else SAID_NOTHING
        if look is None:
            return Ending(FAILED)
        if look["unfit"]:
            return Ending(UNFIT)
        return Ending(CLAIMED) if look["claimed"] else None

    async def follow_the_start(self, assistant, exchange: Exchange) -> Ending:
        while not exchange.has_replied.is_set():
            left = exchange.heard[-1][0] + REPLY_SECONDS - time.monotonic()
            if left <= 0 and not assistant.still_talking():
                log.warning("the live voice said nothing")
                return Ending(FAILED)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(exchange.has_replied.wait(), max(0.1, left))
        return await asyncio.Future()

    async def look(self, heard: str, said: str, earlier: list[dict]) -> dict | None:
        try:
            return await self.ask_look(heard, said, earlier)
        except BRAIN_PROBLEMS as error:
            log.warning("the brain couldn't look at a live talk: %r", error)
            return None

    async def follow_the_ears(self, assistant, exchange: Exchange) -> Ending:
        heard_at = time.monotonic()
        while True:
            quiet_for = time.monotonic() - max(heard_at, exchange.audible_at)
            if quiet_for >= self.quiet_seconds and not assistant.still_talking():
                return Ending(QUIET)
            exchange.place.arrived.clear()
            entry = exchange.place.first(UNSEEN)
            if entry is None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(exchange.place.arrived.wait(), max(0.1, self.quiet_seconds - quiet_for))
                continue
            heard_at = time.monotonic()
            if ending := await self.judge(assistant, exchange, entry):
                return ending

    async def ending_for(self, assistant, exchange: Exchange, utterance: bytes, text: str) -> Ending | None:
        rules = assistant.wake_rules()
        switch_to = find_switch(text, rules)
        whole = without_names(text, rules)
        words = assistant.without_wake(text)
        if not words_of(words):
            words = whole
        order = None
        if is_exit(words) or is_a_stop_sound(words) or sounds_like_stop(text, rules):
            order = Ending(EXIT)
        elif switch_to is not None:
            order = Ending(SWITCH, turns_on=switch_to)
        if not words_of(text) or (order and words_of(whole) == words_of(without_names(words, rules))):
            return order
        views, spoken_at = self.views_of(text, exchange.earlier, rules), when_it_ended(utterance)
        self.notes_words(text, spoken_at)
        its_words = self.its_words_during(exchange, utterance)
        may_be_an_echo = is_mostly(words_of(whole), words_of(its_words)[-RECENT_WORDS:])
        try:
            look, looked_at = await self.look_at(views, rules)
        except BRAIN_PROBLEMS as error:
            log.warning("the brain couldn't look at a live talk: %r", error)
            return Ending(HAND_OVER, exchange.with_what_was_passed_over(text), was_looked_at=False, has_request=has_words(find_wake(text, rules=rules)[1]))
        is_an_echo = look["quietly"] and await self.is_its_own_danger(its_words, text)
        self.settle(exchange.chat_id, look, (spoken_at, text) if is_an_echo else None)
        if look["quietly"]:
            return Ending(HAND_OVER, exchange.with_what_was_passed_over(looked_at), quietly=True, has_request=look.get("has_request", False),
                          danger=look.get("danger", ""), has_a_stop=order is not None and order.stops_the_request())
        if order or not words_of(whole):
            return order
        if may_be_an_echo:
            exchange.passed_over.append(words)
            return None
        if look["hand_over"]:
            return Ending(HAND_OVER, words, has_request=True)
        exchange.hears(words, spoken_at)
        return None

    def its_words_during(self, exchange: Exchange, utterance: bytes) -> str:
        began = when_it_ended(utterance) - len(up_to_the_last_word(utterance)) / (WHISPER_RATE * SAMPLE_BYTES)
        return "" if began > exchange.audible_at + ECHO_TAIL_SECONDS else exchange.said

    async def say_why(self, assistant, ending: Ending) -> None:
        if ending.kind == SWITCH:
            await assistant.switch(ending.turns_on)
        else:
            await assistant.say_all([SENTENCES[ending.kind]], follow_up=ending.kind == CLAIMED)

    async def go_on(self, assistant, ending: Ending, handed: HandedOn) -> None:
        if handed.text:
            await self.answer(assistant, handed)
        elif ending.kind == FAILED:
            await assistant.finish_speaking(follow_up=True)
        elif ending.kind in (ENDED, QUIET):
            await assistant.show_resting_state()


def brain_talk_routes(http, brain_url: str, brain_key: str) -> tuple[AskLook, Keep]:
    async def post(route: str, body: dict) -> dict:
        async with http.post(f"{brain_url}/voice/{route}", json=body, headers={"Authorization": f"Bearer {brain_key}"},
                             timeout=aiohttp.ClientTimeout(total=LOOK_SECONDS)) as response:
            if response.status != 200:
                raise ValueError(f"brain said {response.status}")
            answer = await response.json(content_type=None)
        if not isinstance(answer, dict):
            raise ValueError("the brain's answer wasn't an object")
        return answer

    async def ask_look(heard: str, said: str, earlier: list[dict]) -> dict:
        before = [{"role": message["role"], "content": message["content"]} for message in earlier]
        answer = await post("look", {"heard": heard, "said": said, "earlier": before})
        found = {name: answer.get(name) for name in ("hand_over", "quietly", "claimed", "unfit")}
        if not all(isinstance(value, bool) for value in found.values()):
            raise ValueError("the brain's look was incomplete")
        return found

    async def keep(chat_id: str, heard: str, said: str) -> None:
        await post("keep", {"chat_id": chat_id, "heard": heard, "said": said})

    return ask_look, keep
