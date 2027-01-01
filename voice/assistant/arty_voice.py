import asyncio
import contextlib
import json
import logging
import math
import os
import time
import uuid
from collections import deque
from dataclasses import replace
from typing import AsyncIterator, Awaitable, Callable, Protocol

import aiohttp
from faster_whisper import WhisperModel

from barge_in import BargeInDetector, barge_in_from_settings
from chosen_voice import AnswerVoice, ChosenVoice, brain_voice_fetch, chosen_voice_from_settings
from duplex_talk import SERVICE_PORT, DuplexTalk, ServiceLine, brain_talk_routes, secret_from
from headset_commands import parse_volume
from hearing import HearingPrimer, brain_fetch, hearing_setting
from listening import FRAME_MS, WHISPER_RATE, Downsampler, LiveEar, Utterance, UtteranceCollector
from lazy_model import LazyModel
from live_text import LiveTextFailed
from overlap import (GO_ON, LISTENING_WORDS, OVERLAPPED_YES, POLITE_WORDS, STOP, UNDECIDED, YES_WORDS, Overlap, is_only_listening_noise, may_be_a_yes,
                     limit_frames_from, words_of)
from piper_workers import said_by_piper
from prosody import split_sentences
from speaking import (NOT_FOR_ME, SentenceBuffer, SpokenPosition, SpokenTurn, Voice, expressive_setting, might_be_ignored,
                      plain_speech, wav_seconds)
from talk_modes import MODES, MUTED, PUSH_TO_TALK, WAKE, is_exit
from thinking_cue import ThinkingCue, acknowledgement_wav, cue_seconds_from
from thought_pause import ThoughtPause, thought_pause_from_settings
from turn_end import load_listening
from turn_models import to_float
from voice_gate import (HELP_TALK_SECONDS, SETTLED, STAYS_OUT, LateHelp, VoiceGate, brain_help_fetch, help_goes_first, is_cut_help,
                        is_found_in_time, is_repeat, newest_of_each_kind, no_note)
from voice_guard import voice_guard_from_settings
from voice_id import voice_model_from_settings
from voice_metrics import END_OF_SPEECH_TO_FIRST_WORD, INTERRUPTION_TO_SILENCE, VoiceTimings, timings_from_settings
from wake_spotter import WakeSpotter, wake_spotter_from_settings
from wake import (DEFAULT_RULES, WakeRules, find_switch, find_wake, has_words, is_a_stop_sound, is_filler, names_in,
                  parts_of, sounds_like_stop, words_before_wake)
from wake_list import WakeList, brain_wake_fetch, cache_path_from
from voice_overlap import TaughtVoiceOverlap
from whisper_files import folder_from, how_to_get, source_of

HUB_URL = os.environ.get("HUB_URL", "http://127.0.0.1:8780").rstrip("/")
BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:8081/v1").rstrip("/")
HUB_TOKEN = os.environ["HUB_TOKEN"]
BRAIN_KEY = os.environ["ARTY_API_KEY"]
VOICE_MODEL = os.environ.get("VOICE_MODEL", "/opt/ai-arty/models/en_GB-alan-medium.onnx")
WAKE_MODEL = os.environ.get("WAKE_MODEL", "tiny.en")
COMMAND_MODEL = os.environ.get("COMMAND_MODEL", "small.en")
WHISPER_FOLDER = folder_from(os.environ)
COMMAND_IDLE_UNLOAD_SECONDS = float(os.environ.get("COMMAND_IDLE_UNLOAD_SECONDS", "300"))
NEVER_UNLOAD = 0
WAKE_CHECK_SECONDS = 3
WHISPER_BYTES_PER_SECOND = WHISPER_RATE * 2
WAKE_CHECK_BYTES = WAKE_CHECK_SECONDS * WHISPER_BYTES_PER_SECOND
LISTEN_AFTER_WAKE_SECONDS = 8
FOLLOW_UP_SECONDS = 6
ECHO_GUARD_SECONDS = 0.6
HELP_TRIED_AGAIN_SECONDS = 5
ONLY_STOPS_SECONDS = 5
LISTEN_AFTER_BARGE_SECONDS = 10
PLAYBACK_START_SECONDS = 0.15
STOP_TIMEOUT_SECONDS = 3
TALK_RELEASE_GRACE_SECONDS = 2.0
UNFINISHED_MARKS = " ,.-\u2026"
MOST_WAITING = 8
NO_NAME, HARMLESS, NOT_REACHED, DANGER = "no_name", "harmless", "not_reached", "danger"
HISTORY_SECONDS = 5 * 60
HISTORY_MESSAGES = 8
BRAIN_SILENCE_SECONDS = 120
CLIENT_NAME = "voice"
REQUEST_ID_HEADER = "X-Arty-Request-Id"
QUICK_FIRST_FIELD = "arty_quick_first"
BUSY_VOICE_FIELD = "arty_busy_voice"
PLAIN_VOICE_FIELD = "arty_plain_voice"
ANSWERS_ONLY = {"tool_choice": "none"}
BUSY_LINE = "busy_line"
PLAIN_VOICE = "plain_voice"
BUSY_LINE_CHARS = 300
FIRST_AUDIO = "first_audio"
NO_SPEECH_LIMIT = 0.6
PARTS_OF_A_MODEL = ("model.bin", "vocabulary")
RETRY_SECONDS = (1, 2, 5, 10, 30)
CLEAR_YES_SECONDS = 1.5
STILL_TALKING_CHECK_SECONDS = 0.1
HEALTHY_RUN_SECONDS = 300
SPOKEN_STYLE = ("You are speaking out loud through speakers at home (voice mode). Answer in at most two or "
                "three short spoken sentences of plain words: no markdown, lists, tables, links, code or emoji. If the "
                "full answer is long, give the gist and offer to put the details in a chat. The microphone also "
                "overhears people talking to each other: if this message isn't meant for you (a fragment, an "
                f"exclamation, or part of someone else's conversation), reply with exactly {NOT_FOR_ME} and nothing else.")
TURNED_ON = "I'm on. Say Hey {name} when you need me."
ALREADY_ON = "I'm here."
WAS_THAT_A_YES = "Sorry, was that a yes?"
TURNED_OFF = "Okay, going quiet. Say {name} on when you need me."

SHALL_I_STOP_LISTENING = "Shall I stop listening?"
CLEARLY_OFF = frozenset({"turn off", "switch off", "stop listening"})
DO_IT = "do it"
LEAVES_IT_ON = frozenset({"no", "nope", "nah", "thanks", "thank", "you"}) | LISTENING_WORDS | POLITE_WORDS

log = logging.getLogger("arty-voice")


class Output(Protocol):

    async def play(self, wav: bytes) -> bool: ...

    async def stop(self) -> None: ...

    async def state(self, name: str, text: str = "", seconds: float = 0) -> None: ...

    async def wake_changed(self, enabled: bool) -> None: ...


def load_whisper(name: str) -> WhisperModel:
    try:
        return WhisperModel(source_of(name, WHISPER_FOLDER), device="cpu", compute_type="int8", local_files_only=True)
    except (FileNotFoundError, RuntimeError) as error:
        if isinstance(error, RuntimeError) and not any(part in str(error) for part in PARTS_OF_A_MODEL):
            raise
        raise FileNotFoundError(f"whisper {name} is missing or not whole in {WHISPER_FOLDER} and in the download cache: "
                                f"{how_to_get(name, WHISPER_FOLDER)}") from error


class Senses:

    def __init__(self):
        self.wake_model = LazyModel(lambda: load_whisper(WAKE_MODEL), NEVER_UNLOAD)
        self.wake_model.use(lambda model: None)
        self.command_model = LazyModel(lambda: load_whisper(COMMAND_MODEL), COMMAND_IDLE_UNLOAD_SECONDS)
        self.command_model.use(lambda model: None)
        if COMMAND_IDLE_UNLOAD_SECONDS > 0:
            self.command_model.unload_if_idle(force=True)
        self.voice = Voice(VOICE_MODEL, expressive_setting(os.environ))
        self.chosen_voice = chosen_voice_from_settings(os.environ)
        self.listening = load_listening(os.environ)
        self.wake_spotter = wake_spotter_from_settings(os.environ)
        self.barge_in = barge_in_from_settings(os.environ)
        self.thought_pause = thought_pause_from_settings(os.environ)
        self.timings = timings_from_settings(os.environ)
        self.hearing = HearingPrimer()
        self.voice_guard = voice_guard_from_settings(os.environ, voice_model_from_settings(os.environ))

    def new_collector(self) -> UtteranceCollector:
        return self.listening.new_collector()

    def transcribe(self, model: LazyModel, audio: bytes, beam_size: int, primer: str | None = None,
                   with_names: bool = True) -> str:
        def run(whisper: WhisperModel) -> str:
            segments, _ = whisper.transcribe(to_float(audio), language="en", beam_size=beam_size,
                                             condition_on_previous_text=False, without_timestamps=True,
                                             initial_prompt=self.hearing.prompt(primer) if with_names else primer)
            return " ".join(s.text.strip() for s in segments if s.no_speech_prob < NO_SPEECH_LIMIT).strip()

        return model.use(run)

    def wav(self, text: str) -> bytes:
        return self.voice.wav(text)


def said_at(role: str, content: str, sent: float) -> dict:
    return {"role": role, "content": content, "time": int(sent)}


def new_chat_id() -> str:
    return f"{CLIENT_NAME}-{uuid.uuid4().hex}"


class Conversation:

    def __init__(self):
        self.messages: list[dict] = []
        self.last_turn = 0.0
        self.asked: tuple[str, float] = ("", 0.0)
        self.chat_id = new_chat_id()

    def history(self) -> list[dict]:
        if time.time() - self.last_turn > HISTORY_SECONDS:
            if self.messages:
                self.chat_id = new_chat_id()
            self.messages = []
        return list(self.messages)

    def ask(self, question: str) -> dict:
        self.asked = (question, time.time())
        return said_at("user", question, self.asked[1])

    def remember(self, question: str, answer: str) -> None:
        now = time.time()
        asked = self.asked[1] if self.asked[0] == question else now
        self.messages = (self.history() + [said_at("user", question, asked),
                                           said_at("assistant", answer, now)])[-HISTORY_MESSAGES:]
        self.last_turn = now

    def awaits_reply(self) -> bool:
        history = self.history()
        return bool(history) and history[-1]["role"] == "assistant" and history[-1]["content"].rstrip().endswith("?")

    def history_with_the_question_cut_off(self) -> list[dict]:
        history = self.history()
        if not self.awaits_reply():
            return history
        question = history[-1]
        return [*history[:-1], {**question, "content": f"{question['content'].rstrip()}..."}]

    def forget(self) -> None:
        self.messages = []
        self.last_turn = 0.0
        self.asked = ("", 0.0)
        self.chat_id = new_chat_id()


def is_live(utterance: bytes) -> bool:
    return isinstance(utterance, Utterance) and utterance.live is not None


class Filler(str):
    pass


class BusyLine(Filler):
    pass


class HelpInFront(Filler):
    pass


BRAIN_UNREACHABLE = Filler("Sorry, I can't reach my brain right now.")
NOTHING_MORE_TO_DO = Filler("")
NUDGE = Utterance(b"")
HELP_WAITS = Filler("")


def busy_line_in(event: dict) -> BusyLine | None:
    arty = event.get("arty")
    busy = arty.get(BUSY_LINE) if isinstance(arty, dict) else None
    words = busy.get("text") if isinstance(busy, dict) else None
    return BusyLine(words.strip()[:BUSY_LINE_CHARS]) if isinstance(words, str) and words.strip() else None


def needs_the_plain_voice(event: dict) -> bool:
    arty = event.get("arty")
    return isinstance(arty, dict) and arty.get(PLAIN_VOICE) is True


def release(utterance: bytes) -> None:
    if is_live(utterance):
        utterance.live.cancel()


def speech_ended_of(utterance: bytes) -> float | None:
    return getattr(utterance, "speech_ended", None)


def speech_began_of(utterance: bytes) -> float | None:
    return getattr(utterance, "speech_began", None)


def is_overlapped(utterance: bytes) -> bool:
    return getattr(utterance, "overlapped", False)


def is_a_clear_yes(words: list[str], names: list[str]) -> bool:
    said = " ".join(words).replace(DO_IT, "").split()
    return not YES_WORDS.isdisjoint(said) and YES_WORDS.union(["please"], *map(words_of, names)).issuperset(said)


def joined_thought(start: str, rest: str) -> str:
    return f"{start.rstrip(UNFINISHED_MARKS)} {rest.strip()}".strip()


class SpokenSentences(asyncio.Queue):

    def full(self) -> bool:
        return False

    def is_crowded(self) -> bool:
        return self.qsize() > self.maxsize

    def waiting(self) -> list[bytes]:
        return list(self._queue)

    def take_back(self, sentence: bytes) -> None:
        self._queue.appendleft(sentence)

    def let_go(self, sentence: bytes) -> None:
        for index, waiting in enumerate(self._queue):
            if waiting is sentence:
                del self._queue[index]
                release(sentence)
                return

    def next_to_sort(self) -> Utterance | None:
        unsorted = [sentence for sentence in self._queue if sentence and sentence.finding is None]
        unread = [sentence for sentence in unsorted if sentence.words is None]
        return next(iter(unread or unsorted), None) if self.is_crowded() else None

    def gives_way(self, *findings: str) -> bool:
        for finding in findings:
            for sentence in self._queue:
                if sentence and sentence.finding == finding:
                    self.let_go(sentence)
                    return True
        return False

    def make_room(self) -> None:
        has_unread = any(sentence and sentence.finding is None and sentence.words is None for sentence in self._queue)
        while self.is_crowded() and self.gives_way(*((NO_NAME,) if has_unread else (NO_NAME, HARMLESS))):
            continue


class Assistant:

    def __init__(self, senses: Senses, output: Output, http: aiohttp.ClientSession, bare_wake: bool = False,
                 act: Callable[[str], Awaitable[bool]] | None = None, wake_spotter: WakeSpotter | None = None,
                 barge: BargeInDetector | None = None, wake_list: WakeList | None = None,
                 thought: ThoughtPause | None = None, timings: VoiceTimings | None = None,
                 live: LiveEar | None = None, voice_gate: VoiceGate | None = None, duplex: DuplexTalk | None = None,
                 chosen_voice: ChosenVoice | None = None):
        self.senses = senses
        self.chosen_voice = chosen_voice
        self.answer_voice = AnswerVoice(chosen_voice)
        self.pieces_ahead: deque[tuple[str, asyncio.Task]] = deque()
        self.help_came = asyncio.Event()
        self.voice_gate = voice_gate
        self.duplex = duplex
        self.thought = thought or ThoughtPause()
        self.timings = timings or VoiceTimings()
        self.clock = time.monotonic
        self.mode = WAKE
        self.talk_held = False
        self.talk_until = 0.0
        self.heard_at_stop = SpokenPosition.of("")
        self.listen_after_stop = True
        self.speech_ended_at: float | None = None
        self.wake_list = wake_list
        self.barge = barge
        self.turn_task: asyncio.Task | None = None
        self.turn: SpokenTurn | None = None
        self.turn_id = ""
        self.last_answered_turn = ""
        self.request_id = ""
        self.first_sound_pending = False
        self.answer_has_begun = False
        self.reports: set[asyncio.Task] = set()
        self.interrupted = False
        self.prepared: deque[tuple[str, asyncio.Task]] = deque()
        self.wake_spotter = wake_spotter
        self.output = output
        self.http = http
        self.bare_wake = bare_wake
        self.act = act
        self.conversation = Conversation()
        self.one_turn = asyncio.Lock()
        self.utterances = SpokenSentences(maxsize=4)
        self.left_over: deque[Utterance] = deque()
        self.sorting: asyncio.Task | None = None
        self.looks: set[asyncio.Task] = set()
        self.late_help: list[LateHelp] = []
        self.cut_help: list[LateHelp] = []
        self.giving_help = self.help_has_sounded = False
        self.trying_again: asyncio.Task | None = None
        self.answer_so_far = ""
        self.ready: asyncio.Queue[str | None] | None = None
        self.handled: list[Utterance] = []
        self.taken: Utterance | None = None
        self.goes_on_after_help = self.only_helps = False
        self.help_in_front: list[str] = []
        self.looks_in_front: set[asyncio.Task] = set()
        self.stopping: asyncio.Task | None = None
        self.muted_until = 0.0
        self.speaking = False
        self.spoke_until = -math.inf
        self.is_near_speech = False
        self.listening_until = 0.0
        self.wake_enabled = True
        self.cue_seconds = cue_seconds_from(os.environ)
        self.live = live
        self.overlap_limit_frames = limit_frames_from(os.environ)
        self.last_said = ""
        self.heard_overlapped_yes = False
        self.was_cut_off = False
        self.awaits_words = False
        self.request_overlapped = False
        self.answers_the_question = True
        self.may_stop_listening = False
        self.answer_came_early = False
        self.asked_once_more = False
        self.still_talking: Callable[[], bool] = lambda: False

    def muted(self) -> bool:
        return self.mode == MUTED or self.speaking or time.time() < self.muted_until

    def talk_is_open(self) -> bool:
        return self.talk_held or self.clock() < self.talk_until

    def accepts(self) -> bool:
        if self.mode == MUTED:
            return False
        return self.mode != PUSH_TO_TALK or self.talk_is_open()

    def wake_rules(self) -> WakeRules:
        return self.wake_list.rules if self.wake_list else DEFAULT_RULES

    def hear(self, utterance: bytes) -> None:
        if not isinstance(utterance, Utterance):
            utterance = Utterance(utterance)
        if self.duplex and self.duplex.takes_in(utterance, self.accepts()):
            return
        if not self.accepts():
            release(utterance)
            return
        has_to_wait = bool(utterance) and not self.utterances.empty()
        if has_to_wait and self.looks_for_danger() and self.is_full() and not self.utterances.gives_way(NO_NAME, HARMLESS, NOT_REACHED):
            self.turn_away(utterance)
            return
        self.utterances.put_nowait(utterance)
        if not self.utterances.is_crowded():
            return
        if self.looks_for_danger():
            self.sort_beside()
        else:
            release(self.utterances.get_nowait())

    def looks_for_danger(self) -> bool:
        return self.voice_gate is not None and self.wake_enabled and self.mode != MUTED

    def is_full(self) -> bool:
        return self.utterances.qsize() + len(self.left_over) >= MOST_WAITING

    def turn_away(self, utterance: bytes) -> None:
        log.warning("too many sentences wait to be looked at for danger; the newest one goes")
        release(utterance)

    def set_aside(self, utterance: bytes) -> None:
        if not utterance or not self.looks_for_danger():
            if isinstance(utterance, Utterance):
                self.give_found_help(utterance)
            release(utterance)
        elif self.is_full():
            self.turn_away(utterance)
        else:
            self.left_over.append(utterance)
            self.sort_beside()

    def sort_beside(self) -> None:
        if self.sorting is None or self.sorting.done():
            self.sorting = asyncio.create_task(self.sort_waiting())

    async def sort_waiting(self) -> None:
        while True:
            if self.left_over:
                await self.settle_left_over(self.left_over[0])
            elif sentence := self.utterances.next_to_sort():
                await self.sort(sentence)
                self.utterances.make_room()
            else:
                return

    async def settle_left_over(self, sentence: Utterance) -> None:
        while sentence.finding is None:
            await self.sort(sentence)
        self.left_over.popleft()
        release(sentence)
        self.give_found_help(sentence)

    def give_found_help(self, sentence: Utterance) -> None:
        if sentence.help_text:
            note = self.voice_gate.note_help if self.checks_voices() else self.conversation.remember
            self.keep(self.give_every_help(sentence.help_text, sentence.words, self.conversation.history(), note, sentence))

    async def sort(self, sentence: Utterance) -> None:
        try:
            if sentence.words is None:
                has_name = find_wake(await self.command_text(sentence), self.bare_wake, self.wake_rules())[0]
                sentence.finding = None if has_name else NO_NAME
            else:
                await self.look_at(sentence)
        except Exception:
            log.exception("couldn't look for danger in a waiting sentence")
            sentence.finding = NOT_REACHED

    async def look_at(self, sentence: Utterance) -> None:
        talk, rules = self.conversation.history(), self.wake_rules()
        before = words_before_wake(sentence.words, rules)
        order = find_wake(sentence.words, self.bare_wake, rules)[1]
        found = [await self.first_look(sentence, before, talk) if before else ""]
        sentence.help_text = found[0] or ""
        look_after_name = self.voice_gate.short_look if sentence.help_text else self.voice_gate.first_look
        sentence.help_after_name = await look_after_name(talk, order)
        found.append(sentence.help_after_name)
        sentence.help_text = sentence.help_text or found[1] or ""
        sentence.finding = DANGER if sentence.help_text else NOT_REACHED if None in found else HARMLESS

    def first_look(self, utterance: bytes, before: str, talk: list[dict]) -> asyncio.Task:
        if look := getattr(utterance, "look", None):
            return look
        look = self.keep(self.voice_gate.first_look(talk, before))
        if isinstance(utterance, Utterance):
            utterance.look = look
        return look

    def keep(self, job: Awaitable) -> asyncio.Task:
        task = asyncio.create_task(job)
        self.looks.add(task)
        task.add_done_callback(self.looks.discard)
        return task

    def drop_waiting(self) -> None:
        if self.sorting:
            self.sorting.cancel()
        while self.left_over:
            sentence = self.left_over.popleft()
            self.give_found_help(sentence)
            release(sentence)
        for sentence in self.utterances.waiting():
            if sentence:
                self.give_found_help(sentence)
                self.utterances.let_go(sentence)
        self.nudge()

    def close(self) -> None:
        self.drop_waiting()
        self.late_help.clear()
        for look in self.looks:
            look.cancel()

    async def help_after(self, look: asyncio.Task, text: str, talk: list[dict], note: Callable[[str, str], None],
                         utterance: bytes) -> None:
        if found := await look:
            await self.give_every_help(found, text, talk, note, utterance)

    async def give_every_help(self, found: str, text: str, talk: list[dict], note: Callable[[str, str], None],
                              utterance: bytes) -> None:
        order = find_wake(text, self.bare_wake, self.wake_rules())[1]
        replies, is_order_known = await self.voice_gate.every_help(talk, text, order, found, utterance)
        for reply in replies[:-1]:
            self.add_help(text, reply, note, utterance)
        if replies:
            await self.give_late_help(text, replies[-1], note, utterance, is_order_known)

    async def look_into(self, words: str, utterance: bytes, *parts: str) -> None:
        if self.voice_gate is None:
            return
        talk = self.conversation.history()
        looks = [self.voice_gate.first_look(talk, part) for part in dict.fromkeys((words, *parts))]
        for reply in dict.fromkeys(await asyncio.gather(*looks, return_exceptions=True)):
            if isinstance(reply, BaseException):
                log.error("one look for danger broke; the others go on: %r", reply)
            elif reply:
                await self.give_late_help(words, reply, self.conversation.remember, utterance)

    async def look_for_hidden_danger(self, words: str, utterance: bytes, *parts: str) -> str:
        reply = await self.voice_gate.first_look(self.conversation.history(), words) if self.voice_gate else ""
        if self.voice_gate and not reply:
            await self.look_into(words, utterance, *parts)
        return reply or ""

    def add_help(self, text: str, reply: str, note: Callable[[str, str], None], utterance: bytes) -> None:
        if self.duplex:
            self.duplex.give_way_to_help(text, self.conversation.chat_id)
        sentence = utterance if isinstance(utterance, Utterance) else Utterance(b"")
        self.late_help.append(LateHelp(reply, sentence, self.clock(), text, note))
        self.help_came.set()

    async def give_help(self, text: str, replies: list[str], note: Callable[[str, str], None], utterance: bytes) -> None:
        for reply in replies:
            self.add_help(text, reply, note, utterance)
        await self.say_late_help()

    async def give_late_help(self, text: str, reply: str, note: Callable[[str, str], None], utterance: bytes = b"",
                             is_order_known: bool = False) -> None:
        self.add_help(text, reply, note, utterance)
        self.nudge()
        if is_order_known and self.answers_only(utterance):
            await self.interrupt(by_voice=False)
        elif self.ready is not None:
            self.ready.put_nowait(HELP_WAITS)

    def answers_only(self, utterance: bytes) -> bool:
        is_its_turn = len(self.handled) == 1 and self.handled[0] is utterance and not self.goes_on_after_help
        return is_its_turn and not self.giving_help and not any(self.is_being_said(late.reply) for late in self.late_help)

    def is_being_said(self, reply: str) -> bool:
        return is_repeat(reply, [plain_speech(self.answer_so_far)])

    def nudge(self) -> None:
        if self.late_help and self.utterances.empty():
            self.utterances.put_nowait(NUDGE)

    async def say_late_help(self) -> None:
        if self.giving_help:
            return
        self.help_came.clear()
        if not self.late_help:
            return
        self.giving_help = True
        try:
            if self.stopping:
                await asyncio.wait({self.stopping})
            while late := self.next_help():
                waiting = self.duplex.sentences_taken() if self.duplex else []
                if not await self.plays_help(late):
                    self.late_help = newest_of_each_kind(self.late_help)
                    self.try_help_again_later()
                    return
                self.note_given_help(late, waiting)
        finally:
            self.giving_help = False

    def note_given_help(self, late: LateHelp, waiting: list[bytes]) -> None:
        is_for_this_answer = self.goes_on_after_help and any(sentence is late.utterance for sentence in self.handled)
        if is_for_this_answer:
            self.help_in_front.append(plain_speech(late.reply))
        for sentence in (late.utterance, *waiting, *(self.handled if is_for_this_answer else ())):
            sentence.heard.append(plain_speech(late.reply))

    def without_help_in_front(self, text: str) -> str:
        sentences = split_sentences(plain_speech(text))
        rest = [sentence for sentence in sentences if not is_repeat(sentence, self.help_in_front)]
        return text if len(rest) == len(sentences) else " ".join(rest)

    def next_help(self) -> LateHelp | None:
        self.late_help = [late for late in self.late_help if not is_repeat(late.reply, late.utterance.heard)
                          and not is_cut_help(late.reply, late.utterance) and self.clock() - late.found_at <= HELP_TALK_SECONDS]
        return next((late for late in self.late_help if not self.is_being_said(late.reply)), None)

    async def plays_help(self, late: LateHelp) -> bool:
        log.info("giving the help reply now")
        late.note(late.text, late.reply)
        late.note = no_note
        words_before, self.last_said = self.last_said, ""
        try:
            if self.ready is None and self.turn is None:
                return await self.say_all([late.reply], follow_up=True)
            return await self.say(HelpInFront(late.reply))
        except Exception:
            log.exception("the help reply made no sound; it stays and is tried again")
            return False
        finally:
            self.last_said = self.last_said or words_before

    def settle_found_help(self) -> None:
        given = [plain_speech(late.reply) for late in self.late_help]
        if self.is_cut_in_the_help():
            for late in self.late_help:
                given.extend(late.utterance.heard)
                late.utterance.heard.append(plain_speech(late.reply))
            self.cut_help.extend(self.late_help)
            self.late_help.clear()
        self.late_help = newest_of_each_kind(self.late_help)
        self.note_the_cut_answer()
        if self.speaking or self.talks_live():
            self.awaits_words = True
            taken = self.duplex.sentences_taken() if self.duplex else []
            for sentence in (*self.left_over, *filter(None, self.utterances.waiting()), *taken):
                its_own = [plain_speech(late.reply) for late in self.late_help if late.utterance is sentence]
                sentence.heard.extend(reply for reply in given if reply not in its_own)

    def note_the_cut_answer(self) -> None:
        begun = self.turn.last_begun() if self.turn else ""
        answer = plain_speech(self.answer_so_far)
        if begun and begun in answer:
            for sentence in self.handled:
                sentence.cut_answer, sentence.cut_at = answer, answer.find(begun) + len(begun)

    def is_cut_in_the_help(self) -> bool:
        return self.help_has_sounded if self.giving_help else self.is_answering_with_the_help()

    def is_answering_with_the_help(self) -> bool:
        begun = self.turn.last_begun() if self.speaking and self.turn else ""
        return bool(begun) and any(self.is_being_said(late.reply) and begun in plain_speech(late.reply) for late in self.late_help)

    def waits_for_the_retry(self) -> bool:
        return self.trying_again is not None and not self.trying_again.done() and not self.awaits_words

    def waits_for_words(self) -> bool:
        is_listening = time.time() < self.listening_until or self.talk_held or self.still_talking()
        return bool(self.late_help) and self.awaits_words and is_listening

    async def stops_the_retry(self, utterance: bytes | None) -> bool:
        if not utterance or not self.waits_for_the_retry():
            return False
        try:
            words = await self.command_text(utterance)
        except Exception:
            log.exception("couldn't read what was said before the help is tried again")
            return False
        command = self.without_wake(words)
        return is_exit(command) or is_a_stop_sound(command) or sounds_like_stop(words, self.wake_rules())

    def withdraw_requests(self) -> None:
        for sentence in (self.taken, *(self.handled if self.turn_task else ()), *self.utterances.waiting()):
            if sentence and isinstance(sentence, Utterance):
                sentence.is_withdrawn = True

    def is_withdrawn(self) -> bool:
        return any(sentence.is_withdrawn for sentence in self.handled)

    async def drops_a_withdrawn_request(self, command: str, utterance: bytes) -> bool:
        if not self.is_withdrawn():
            return False
        self.keep(self.look_into(command, utterance, *parts_of(command)))
        await self.show_resting_state()
        return True

    def try_help_again_later(self) -> None:
        if self.trying_again is None or self.trying_again.done():
            self.trying_again = self.keep(self.nudge_later())

    async def nudge_later(self) -> None:
        await asyncio.sleep(HELP_TRIED_AGAIN_SECONDS)
        self.nudge()

    async def follow_wake_setting(self, enabled: bool) -> None:
        if enabled == self.wake_enabled:
            return
        self.wake_enabled = enabled
        self.listening_until = 0.0
        self.end_live_talk()
        if not enabled:
            self.drop_waiting()
        log.info("wake words %s", "on" if enabled else "off")
        await self.show_resting_state()

    def talks_live(self) -> bool:
        return self.duplex is not None and self.duplex.current is not None

    def end_live_talk(self) -> None:
        if self.duplex:
            self.duplex.end()

    async def set_mode(self, mode: str) -> bool:
        if mode not in MODES:
            log.warning("ignored an unknown listening mode %r", mode)
            return False
        is_muted_now = mode == MUTED and self.mode != MUTED
        self.mode = mode
        self.end_live_talk()
        self.heard_overlapped_yes = False
        self.talk_held = False
        self.talk_until = 0.0
        self.listening_until = 0.0
        if mode == MUTED:
            self.drop_waiting()
        log.info("listening mode: %s", mode)
        if is_muted_now:
            self.withdraw_requests()
            await self.end_a_silent_answer()
        if not self.speaking:
            await self.show_resting_state()
        return True

    def is_silent_before_an_answer(self) -> bool:
        return self.speaking and self.turn is not None and not self.turn.last_begun()

    async def end_a_silent_answer(self) -> None:
        if not self.is_silent_before_an_answer():
            return
        if self.giving_help:
            await self.stop_brain_turn(self.turn_id, self.conversation.chat_id)
        else:
            await self.interrupt(by_voice=False, listen_after=False)

    async def press_talk(self) -> None:
        if self.mode == MUTED:
            return
        self.talk_held = True
        if self.speaking or self.talks_live():
            self.settle_found_help()
        if self.talks_live():
            self.listening_until = time.time() + LISTEN_AFTER_BARGE_SECONDS
        self.end_live_talk()
        if self.speaking:
            await self.interrupt(by_voice=False)
        await self.output.state("listening", seconds=0)

    async def release_talk(self) -> None:
        if not self.talk_held:
            return
        self.talk_held = False
        self.talk_until = self.clock() + TALK_RELEASE_GRACE_SECONDS

    def let_go_of_talk(self) -> None:
        self.talk_held = False
        self.talk_until = 0.0

    async def end_conversation(self) -> None:
        self.listening_until = 0.0
        is_spoken = asyncio.current_task() is self.turn_task
        if not is_spoken:
            self.withdraw_requests()
        self.settle_found_help()
        self.end_live_talk()
        if self.speaking:
            await self.interrupt(by_voice=False, listen_after=False)
        await self.close_open_question()
        ended_chat = self.conversation.chat_id
        self.conversation.forget()
        if self.duplex:
            self.duplex.keep_the_lock_after_a_stop(ended_chat, self.conversation.chat_id)
        log.info("the conversation was ended")
        await self.show_resting_state()

    async def handle_utterances(self) -> None:
        while True:
            utterance = self.taken = await self.next_request()
            if utterance is NUDGE and self.waits_for_words():
                self.keep(self.nudge_later())
                continue
            is_heard_too_early = self.muted() and not getattr(utterance, "waited_behind_help", False)
            stops_the_retry = bool(self.late_help) and await self.stops_the_retry(utterance)
            self.awaits_words = False
            if self.late_help and not stops_the_retry:
                if not is_heard_too_early:
                    self.spare_the_waiting()
                await self.run_turn(self.say_late_help())
            if utterance is NUDGE:
                continue
            if utterance is None:
                await self.run_turn(self.ask_for_a_clear_yes())
                continue
            if is_heard_too_early or self.mode == MUTED or getattr(utterance, "is_withdrawn", False):
                self.set_aside(utterance)
                continue
            await self.run_turn(self.handle_utterance(utterance))

    def spare_the_waiting(self) -> None:
        for sentence in self.utterances.waiting():
            if sentence and isinstance(sentence, Utterance):
                sentence.waited_behind_help = True

    async def next_request(self) -> bytes | None:
        while self.heard_overlapped_yes:
            try:
                return await asyncio.wait_for(self.utterances.get(), CLEAR_YES_SECONDS)
            except asyncio.TimeoutError:
                if not self.still_talking():
                    return None
        return await self.utterances.get()

    async def run_turn(self, turn: Awaitable[None]) -> None:
        async with self.one_turn:
            await self.run_only_turn(turn)

    async def run_only_turn(self, turn: Awaitable[None]) -> None:
        self.interrupted = False
        self.turn_task = asyncio.create_task(turn)
        try:
            await self.turn_task
        except asyncio.CancelledError:
            self.heard_overlapped_yes = False
            if not self.interrupted or asyncio.current_task().cancelling():
                raise
            await self.finish_interrupted()
        except Exception:
            self.heard_overlapped_yes = False
            log.exception("that turn failed; still listening")
            await self.recover_after_failed_turn()
        finally:
            self.turn_task = None

    def note_overlapped_yes(self, sentence: str) -> None:
        self.heard_overlapped_yes = sentence == self.last_said

    async def ask_for_a_clear_yes(self) -> None:
        still_wanted, self.heard_overlapped_yes = self.heard_overlapped_yes, False
        if still_wanted and self.awaits_leave_to_stop_listening():
            await self.ask_once_more_whether_to_stop_listening()
        elif still_wanted and self.wake_enabled and self.has_just_asked():
            await self.say_all([WAS_THAT_A_YES], follow_up=True)

    def has_just_asked(self) -> bool:
        if not self.last_said or not self.conversation.awaits_reply():
            return False
        return plain_speech(self.conversation.history()[-1]["content"]).endswith(self.last_said)

    def awaits_an_answer(self) -> bool:
        return self.has_just_asked() or self.awaits_leave_to_stop_listening()

    def awaits_a_yes(self) -> bool:
        return self.has_just_asked() or (self.last_said == WAS_THAT_A_YES and self.conversation.awaits_reply())

    async def settled_as_a_listening_noise(self, command: str) -> bool:
        words = words_of(command)
        says_yes = may_be_a_yes(words) and self.has_just_asked()
        if self.was_cut_off or not (says_yes or is_only_listening_noise(words)):
            return False
        self.heard_overlapped_yes = says_yes
        await self.ask_for_a_clear_yes()
        return True

    def judges_overlaps(self) -> bool:
        return self.overlap_limit_frames is not None and self.live is not None and self.mode == WAKE

    def checks_voices(self) -> bool:
        return self.voice_gate is not None and self.voice_gate.is_on

    def overlap_for(self, audio: bytes) -> Overlap | TaughtVoiceOverlap:
        words = Overlap(self.live.start(), audio, self.last_said, self.overlap_limit_frames) if self.judges_overlaps() else None
        if self.checks_voices():
            return TaughtVoiceOverlap(self.voice_gate.guard.verdict, audio, self.last_said, words)
        return words

    async def interrupt(self, by_voice: bool = True, listen_after: bool = True) -> bool:
        task = self.turn_task
        if task is None or task.done() or not self.speaking or self.interrupted:
            return False
        if by_voice and self.mode != WAKE:
            return False
        if by_voice:
            self.settle_found_help()
        began = self.clock()
        self.listen_after_stop = listen_after
        self.interrupted = True
        self.stop_speaking(is_cut_off=True)
        self.muted_until = 0.0
        self.heard_at_stop = self.turn.position(began, PLAYBACK_START_SECONDS) if self.turn else SpokenPosition.of("")
        log.info("barge-in: stopping to listen after %d words", self.heard_at_stop.words)
        stopper = self.stopping = asyncio.create_task(self.silence_speakers(began))
        showing = asyncio.create_task(self.output.state("interrupted", self.heard_at_stop.text))
        withdrawing = asyncio.create_task(self.stop_brain_turn(self.turn_id, self.conversation.chat_id,
                                                               self.heard_at_stop.text))
        task.cancel()
        for job, what in ((stopper, "tell the speakers to stop"), (showing, "show that it stopped")):
            try:
                await job
            except Exception as error:
                log.warning("couldn't %s: %r", what, error)
        await withdrawing
        return True

    def stop_speaking(self, is_cut_off: bool = False) -> None:
        now = self.clock()
        self.speaking = False
        self.spoke_until = now if is_cut_off else max(now, self.spoke_until)

    def seconds_after_speech(self, utterance: bytes) -> float:
        began = speech_began_of(utterance)
        if began is None:
            began = (speech_ended_of(utterance) or self.clock()) - len(utterance) / WHISPER_BYTES_PER_SECOND
        return began - self.spoke_until

    async def close_open_question(self) -> None:
        asking_turn, self.last_answered_turn = self.last_answered_turn, ""
        if not self.conversation.awaits_reply():
            return
        log.info("its last reply asked something; withdrawing it so nothing waits for an answer")
        await self.stop_brain_turn(asking_turn, self.conversation.chat_id)

    async def silence_speakers(self, began: float) -> None:
        await self.output.stop()
        self.timings.record(INTERRUPTION_TO_SILENCE, self.clock() - began)

    async def stop_brain_turn(self, turn_id: str, chat_id: str, heard: str | None = None) -> None:
        if not turn_id or self.http is None:
            return
        body = {"chat_id": chat_id} if heard is None else {"chat_id": chat_id, "heard": heard}
        try:
            async with self.http.post(f"{BRAIN_URL}/chat/turns/{turn_id}/stop", json=body,
                                      headers={"Authorization": f"Bearer {BRAIN_KEY}"},
                                      timeout=aiohttp.ClientTimeout(total=STOP_TIMEOUT_SECONDS)) as response:
                if response.status not in (200, 404):
                    log.warning("the brain couldn't stop the turn: %s", response.status)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.warning("couldn't tell the brain the turn was interrupted: %r", error)

    def report_first_sound(self) -> None:
        if not self.first_sound_pending or not self.turn_id or self.http is None:
            return
        self.first_sound_pending = False
        log.info("first sound of request %s", self.request_id)
        report = asyncio.create_task(self.mark_brain_turn(self.turn_id, self.request_id, self.conversation.chat_id))
        self.reports.add(report)
        report.add_done_callback(self.reports.discard)

    async def mark_brain_turn(self, turn_id: str, request_id: str, chat_id: str) -> None:
        try:
            async with self.http.post(f"{BRAIN_URL}/chat/turns/{turn_id}/trace", json={"mark": FIRST_AUDIO, "chat_id": chat_id},
                                      headers={"Authorization": f"Bearer {BRAIN_KEY}", REQUEST_ID_HEADER: request_id},
                                      timeout=aiohttp.ClientTimeout(total=STOP_TIMEOUT_SECONDS)) as response:
                if response.status not in (200, 404):
                    log.warning("the brain didn't take the first sound time: %s", response.status)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.warning("couldn't tell the brain when the first sound played: %r", error)

    async def finish_interrupted(self) -> None:
        self.listening_until = time.time() + LISTEN_AFTER_BARGE_SECONDS if self.listen_after_stop else 0.0
        self.interrupted = False
        self.was_cut_off = True
        if self.barge:
            self.barge.reset_turn()
        self.nudge()
        await self.show_resting_state()

    def keep_what_was_heard(self, question: str) -> None:
        heard = self.heard_at_stop.text
        if heard:
            self.conversation.remember(question, f"{heard}...")
            log.info("kept what was heard before the interruption (%d characters)", len(heard))

    async def recover_after_failed_turn(self) -> None:
        self.stop_speaking()
        try:
            await self.show_resting_state()
        except Exception as error:
            log.warning("couldn't show the resting state after a failed turn: %r", error)

    async def handle_utterance(self, utterance: bytes) -> None:
        self.speech_ended_at = speech_ended_of(utterance)
        self.request_overlapped = is_overlapped(utterance)
        seconds_after_speech = self.seconds_after_speech(utterance)
        self.is_near_speech = seconds_after_speech < ONLY_STOPS_SECONDS
        self.answer_came_early = seconds_after_speech < 0
        self.answers_the_question = self.awaits_a_yes() and not self.request_overlapped
        self.may_stop_listening = self.awaits_leave_to_stop_listening()
        self.handled = [utterance] if isinstance(utterance, Utterance) else []
        try:
            await self.handle_turn(utterance)
        finally:
            self.handled = []
            self.speech_ended_at = None
            release(utterance)

    async def handle_turn(self, utterance: bytes) -> None:
        if self.voice_gate and await self.voice_gate.settles(self, utterance):
            return
        if await self.handled_by_spotter(utterance):
            return
        rules = self.wake_rules()
        opening = await self.opening_of(utterance, rules)
        if await self.stopped_or_switched(await self.whole_sentence(utterance, opening, rules), rules, utterance):
            return
        if not self.wake_enabled:
            return
        command = await self.command_from(utterance, opening)
        if command is None:
            return
        await self.carry_out(command, utterance)

    async def stopped_or_switched(self, text: str, rules: WakeRules, utterance: bytes = b"") -> bool:
        if self.wake_enabled and self.is_near_speech and sounds_like_stop(text, rules):
            if not await self.answered_danger_before_the_name(text, utterance):
                await self.end_conversation()
            return True
        switch_to = find_switch(text, rules)
        if switch_to is None:
            return False
        if self.wake_enabled and sounds_like_stop(text, rules):
            await self.ask_whether_to_stop_listening()
            return True
        await self.switch(switch_to)
        return True

    async def ask_whether_to_stop_listening(self, once_more: bool = False) -> None:
        self.asked_once_more = once_more
        await self.say_all([SHALL_I_STOP_LISTENING], follow_up=True)

    async def ask_once_more_whether_to_stop_listening(self) -> None:
        if self.asked_once_more:
            await self.leave_the_listening_on()
        else:
            await self.ask_whether_to_stop_listening(once_more=True)

    async def leave_the_listening_on(self) -> None:
        self.listening_until = 0.0
        await self.show_resting_state()

    def awaits_leave_to_stop_listening(self) -> bool:
        return self.wake_enabled and self.last_said == SHALL_I_STOP_LISTENING and time.time() < self.listening_until

    async def settled_whether_to_stop_listening(self, command: str) -> bool:
        words = words_of(command)
        if not self.may_stop_listening or not words:
            return False
        without_yes = " ".join(word for word in words if word not in YES_WORDS | POLITE_WORDS)
        if is_a_clear_yes(words, names_in(self.wake_rules().words)) or without_yes in CLEARLY_OFF:
            await (self.ask_once_more_whether_to_stop_listening() if self.answer_came_early else self.switch(False))
            return True
        if not LEAVES_IT_ON.issuperset(words):
            return False
        await self.leave_the_listening_on()
        return True

    def only_stops(self, command: str) -> bool:
        return self.is_near_speech and is_a_stop_sound(command) and not self.conversation.awaits_reply()

    async def opening_of(self, utterance: bytes, rules: WakeRules) -> str:
        return await self.wake_text(utterance[:WAKE_CHECK_BYTES], rules)

    async def whole_sentence(self, utterance: bytes, opening: str, rules: WakeRules) -> str:
        opening_decides = len(utterance) <= WAKE_CHECK_BYTES
        if opening_decides or not (sounds_like_stop(opening, rules) or find_switch(opening, rules) is not None):
            return opening
        return await self.wake_text(utterance, rules) or opening

    async def wake_text(self, audio: bytes, rules: WakeRules) -> str:
        return await asyncio.to_thread(self.senses.transcribe, self.senses.wake_model, audio, 1, rules.primer, False)

    async def handled_by_spotter(self, utterance: bytes) -> bool:
        if self.wake_spotter is None or not is_live(utterance):
            return False
        if not await asyncio.to_thread(self.wake_spotter.heard, utterance[:WAKE_CHECK_BYTES]):
            return False
        text = await self.command_text(utterance)
        rules = self.wake_rules()
        if await self.stopped_or_switched(text, rules, utterance):
            return True
        woke, rest = find_wake(text, self.bare_wake, rules)
        if not woke or not self.wake_enabled:
            return False
        log.info("heard the wake word (spotter)")
        if not await self.answered_danger_before_the_name(text, utterance):
            await self.carry_out(rest, utterance)
        return True

    async def answered_danger_before_the_name(self, text: str, utterance: bytes = b"", at_once: bool = False,
                                              is_someone_else: bool = False) -> bool:
        gate, rules = self.voice_gate, self.wake_rules()
        before = words_before_wake(text, rules) if gate else ""
        if not before:
            return False
        talk, note = ((gate.talk_about_help(), gate.note_help) if is_someone_else
                      else (self.conversation.history(), self.conversation.remember))
        look = self.first_look(utterance, before, talk)
        if at_once or not await is_found_in_time(look, find_wake(text, self.bare_wake, rules)[1], rules):
            self.keep(self.help_after(look, text, talk, note, utterance))
            return False
        if look.cancelled() or not look.result():
            return False
        log.info("heard danger before the name; giving the help reply")
        order = find_wake(text, self.bare_wake, rules)[1]
        replies, _ = await gate.every_help(talk, text, order, look.result(), utterance)
        await self.give_help(text, replies, note, utterance)
        return True

    async def words_with_a_late_name(self, utterance: bytes) -> str:
        if not self.wake_enabled or not is_live(utterance) or len(utterance) <= WAKE_CHECK_BYTES:
            return ""
        return await self.live_words(utterance)

    async def carry_out(self, command: str, utterance: bytes = b"") -> None:
        if await self.settled_whether_to_stop_listening(command):
            return
        if is_exit(command) or self.only_stops(command):
            await self.end_conversation()
            return
        if self.request_overlapped and await self.settled_as_a_listening_noise(command):
            return
        command = await self.finish_thought(command, utterance)
        if command is NOTHING_MORE_TO_DO:
            return
        if command is None:
            await self.end_conversation()
            return
        if await self.drops_a_withdrawn_request(command, utterance):
            return
        if not has_words(command):
            self.listening_until = time.time() + LISTEN_AFTER_WAKE_SECONDS
            if self.still_talking() or not self.utterances.empty():
                await self.show_resting_state()
            else:
                await self.say_all(["Yes?"])
            return
        await self.output.state("thinking", command)
        if await self.acted_on(command):
            return
        if self.duplex and await self.duplex.takes(self, command, utterance):
            return
        await self.answer(command)

    async def acted_on(self, command: str) -> bool:
        said_before = self.last_said
        if self.act is None or not await self.act(command):
            return False
        if self.last_said == said_before:
            self.last_said = ""
        return True

    async def finish_thought(self, command: str, utterance: bytes) -> str | None:
        wait = await asyncio.to_thread(self.thought.wait_for, command, utterance)
        ended = speech_ended_of(utterance) or self.clock()
        while wait > 0:
            began = self.clock()
            await self.say_late_help()
            ended += self.clock() - began
            more = await self.next_utterance(ended + wait - self.clock())
            if more is None:
                log.info("waited for the rest of an unfinished thought; answering what was said")
                return command
            if self.is_withdrawn():
                self.utterances.take_back(more)
                return command
            try:
                belongs = await self.voice_gate.continues(self, more) if self.voice_gate else ""
                if belongs == SETTLED:
                    self.keep(self.look_into(command, utterance))
                    return NOTHING_MORE_TO_DO
                if belongs == STAYS_OUT:
                    continue
                said = await self.command_text(more)
                if await self.answered_danger_before_the_name(said, more):
                    self.keep(self.look_into(command, utterance))
                    return NOTHING_MORE_TO_DO
                rest = self.without_wake(said)
                self.handled.append(more)
            finally:
                release(more)
            if is_exit(rest):
                log.info("the rest of an unfinished thought was an exit word; dropping the whole request")
                self.keep(self.look_into(command, utterance))
                return None
            command = joined_thought(command, rest)
            ended = speech_ended_of(more) or self.clock()
            self.speech_ended_at = ended
            wait = await asyncio.to_thread(self.thought.wait_for, command, more)
        return command

    def without_wake(self, text: str) -> str:
        woke, rest = find_wake(text, self.bare_wake, self.wake_rules())
        return rest if woke else text

    async def next_utterance(self, seconds: float) -> bytes | None:
        if not self.utterances.empty():
            return self.utterances.get_nowait()
        if seconds <= 0:
            return await self.utterance_being_said()
        await self.output.state("listening", seconds=seconds)
        try:
            return await asyncio.wait_for(self.utterances.get(), seconds)
        except asyncio.TimeoutError:
            return await self.utterance_being_said()

    async def utterance_being_said(self) -> bytes | None:
        if not self.thought.words:
            return None
        while self.still_talking():
            try:
                return await asyncio.wait_for(self.utterances.get(), STILL_TALKING_CHECK_SECONDS)
            except asyncio.TimeoutError:
                continue
        return None if self.utterances.empty() else self.utterances.get_nowait()

    async def command_text(self, utterance: bytes) -> str:
        words = getattr(utterance, "words", None)
        if words is None:
            words = await self.live_words(utterance) or await self.whisper_text(utterance)
            if isinstance(utterance, Utterance):
                utterance.words = words
        return words

    async def live_words(self, utterance: bytes) -> str:
        if not is_live(utterance):
            return ""
        try:
            return await asyncio.to_thread(utterance.live.finish)
        except LiveTextFailed as error:
            log.warning("the live transcript failed: %s", error)
            return ""

    async def whisper_text(self, utterance: bytes) -> str:
        return await asyncio.to_thread(self.senses.transcribe, self.senses.command_model, utterance, 2, "")

    def with_its_name(self, words: str) -> str:
        return words.format(name=names_in(self.wake_rules().words)[0])

    async def switch(self, enabled: bool) -> None:
        if not enabled and not self.wake_enabled:
            return
        reply = ALREADY_ON if enabled and self.wake_enabled else self.with_its_name(TURNED_ON if enabled else TURNED_OFF)
        self.wake_enabled = enabled
        self.listening_until = 0.0
        if not enabled:
            self.drop_waiting()
        await self.output.wake_changed(enabled)
        await self.say_all([reply])

    async def command_from(self, utterance: bytes, opening: str) -> str | None:
        rules = self.wake_rules()
        if time.time() < self.listening_until or self.mode == PUSH_TO_TALK:
            text = await self.command_text(utterance)
            if await self.answered_danger_before_the_name(text, utterance):
                return None
            woke, rest = find_wake(text, self.bare_wake, rules)
            command = rest if woke else text
            if not woke and is_filler(command) and not is_exit(command):
                log.info("ignored overheard filler")
                return None
            return command if has_words(text) else None
        if not find_wake(opening, self.bare_wake, rules)[0]:
            await self.answered_danger_before_the_name(await self.words_with_a_late_name(utterance), utterance, at_once=True)
            return None
        log.info("heard the wake word")
        text = await self.command_text(utterance)
        woke, rest = find_wake(text, self.bare_wake, rules)
        if not woke and is_live(utterance):
            text = await self.whisper_text(utterance)
            woke, rest = find_wake(text, self.bare_wake, rules)
        if not woke:
            log.info("wake word not confirmed; ignoring")
            return None
        return None if await self.answered_danger_before_the_name(text, utterance) else rest

    async def answer(self, question: str) -> None:
        await self.say_late_help()
        if self.handled and not self.only_helps and await self.drops_a_withdrawn_request(question, self.handled[-1]):
            return
        log.info("asked: %s", question)
        self.listening_until = 0.0
        spoken: asyncio.Queue[str | None] = asyncio.Queue()
        self.turn = SpokenTurn()
        self.turn_id = uuid.uuid4().hex
        self.request_id = uuid.uuid4().hex
        self.first_sound_pending = True
        self.answer_has_begun = False
        self.ready = asyncio.Queue()
        self.begin_in_the_wanted_voice()
        speaker = asyncio.create_task(self.speak_queue(spoken, self.ready))
        answer, ignored = "", False
        self.speaking = True
        try:
            try:
                answer, ignored = await self.stream_reply(question, spoken)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                log.error("brain request failed: %s", error)
                spoken.put_nowait(BRAIN_UNREACHABLE)
            spoken.put_nowait(None)
            if not await speaker and self.handled:
                parts = [self.without_wake(sentence.words or "") for sentence in self.handled]
                self.keep(self.look_into(question, self.handled[-1], *parts))
            if answer and not ignored:
                self.conversation.remember(question, answer)
                self.last_answered_turn = self.turn_id
                log.info("answered (%d characters)", len(answer))
        except asyncio.CancelledError:
            speaker.cancel()
            if self.interrupted:
                self.keep_what_was_heard(question)
            if self.is_withdrawn() and not self.turn.last_begun():
                self.keep(self.look_into(question, self.handled[-1], *parts_of(question)))
            raise
        finally:
            self.first_sound_pending = False
            self.answer_so_far, self.ready = "", None
            self.turn, self.turn_id = None, ""
            if not self.interrupted:
                await self.finish_speaking(follow_up=not ignored)

    async def stream_reply(self, question: str, spoken: asyncio.Queue) -> tuple[str, bool]:
        sentences = SentenceBuffer()
        answer = ""
        fed = 0
        cue = self.new_cue()
        try:
            async for delta in self.ask_brain(question):
                if isinstance(delta, BusyLine):
                    if not self.answer_has_begun:
                        if cue:
                            await cue.answer_began()
                        spoken.put_nowait(delta)
                    continue
                answer += delta
                self.answer_so_far = answer
                self.answer_has_begun = bool(answer.strip())
                if might_be_ignored(answer) or self.may_repeat_help(answer):
                    continue
                if cue:
                    await cue.answer_began()
                for chunk in sentences.add(answer[fed:]):
                    spoken.put_nowait(chunk)
                fed = len(answer)
        finally:
            self.answer_has_begun = True
            if cue:
                cue.abandon()
        if answer.strip() == NOT_FOR_ME:
            log.info("not meant for me; staying quiet")
            return answer, True
        if not fed and self.repeats_help(answer):
            log.info("the help reply was heard for this already")
            return answer, False
        for chunk in sentences.add(answer[fed:]) + sentences.flush():
            spoken.put_nowait(chunk)
        return answer, False

    def may_repeat_help(self, answer: str) -> bool:
        words = plain_speech(answer)
        return any(heard.startswith(words) for sentence in self.handled for heard in sentence.heard)

    def repeats_help(self, answer: str) -> bool:
        return bool(self.handled) and all(plain_speech(answer) in sentence.heard for sentence in self.handled)

    def new_cue(self) -> ThinkingCue | None:
        if self.cue_seconds is None:
            return None
        cue = ThinkingCue(self.cue_seconds, self.play_cue, self.stop_cue)
        cue.start()
        return cue

    async def stop_cue(self) -> None:
        if not self.giving_help:
            self.stopping = asyncio.create_task(self.output.stop())
            await self.stopping

    async def play_cue(self) -> None:
        if self.giving_help:
            return
        wav = acknowledgement_wav()
        if self.barge:
            self.barge.play(wav)
        await self.output.play(wav)

    async def finish_speaking(self, follow_up: bool) -> None:
        self.stop_speaking()
        self.was_cut_off = False
        self.muted_until = time.time() + ECHO_GUARD_SECONDS
        if follow_up:
            self.listening_until = time.time() + ECHO_GUARD_SECONDS + FOLLOW_UP_SECONDS
        await self.show_resting_state()

    async def show_resting_state(self) -> None:
        window = self.listening_until - time.time()
        if self.mode == MUTED:
            await self.output.state("muted")
        elif self.wake_enabled and window > 0:
            await self.output.state("listening", seconds=window)
        else:
            await self.output.state("idle" if self.wake_enabled else "off")

    async def ask_brain(self, question: str):
        history = (self.conversation.history() if self.answers_the_question
                   else self.conversation.history_with_the_question_cut_off())
        style = self.voice_gate.style(SPOKEN_STYLE) if self.voice_gate else SPOKEN_STYLE
        body = {"model": "Arty", "stream": True, "client": CLIENT_NAME, "turn_id": self.turn_id,
                "chat_id": self.conversation.chat_id, QUICK_FIRST_FIELD: True, BUSY_VOICE_FIELD: True,
                **({PLAIN_VOICE_FIELD: True} if self.chosen_voice else {}),
                "messages": [{"role": "system", "content": style}, *history, self.conversation.ask(question)],
                **(ANSWERS_ONLY if self.only_helps else {})}
        headers = {"Authorization": f"Bearer {BRAIN_KEY}", REQUEST_ID_HEADER: self.request_id}
        timeout = aiohttp.ClientTimeout(total=None, sock_read=BRAIN_SILENCE_SECONDS)
        async with self.http.post(f"{BRAIN_URL}/chat/completions", json=body, headers=headers,
                                  timeout=timeout) as response:
            if response.status != 200:
                raise ValueError(f"brain said {response.status}: {(await response.text())[:200]}")
            async for raw_line in response.content:
                line = raw_line.decode(errors="replace").strip()
                if not line.startswith("data:") or line == "data: [DONE]":
                    continue
                event = json.loads(line[5:])
                if needs_the_plain_voice(event):
                    self.say_the_rest_in_the_plain_voice()
                if busy := busy_line_in(event):
                    yield busy
                choices = event.get("choices") or [{}]
                delta = (choices[0].get("delta") or {}).get("content")
                if delta:
                    yield delta

    async def speak_queue(self, spoken: asyncio.Queue, ready: asyncio.Queue) -> bool:
        has_played_all = True
        feeder = asyncio.create_task(self.prepare_ahead(spoken, ready))
        try:
            while (text := await ready.get()) is not None:
                looks, self.looks_in_front = self.looks_in_front, set()
                await help_goes_first(looks, lambda: bool(self.late_help))
                await self.say_late_help()
                if self.is_withdrawn() and self.is_silent_before_an_answer():
                    self.keep(self.interrupt(by_voice=False, listen_after=False))
                    continue
                if text is HELP_WAITS or (self.help_in_front and not (text := self.without_help_in_front(text))):
                    continue
                try:
                    has_played = await self.say(text)
                except Exception:
                    log.exception("couldn't speak a sentence; carrying on with the rest")
                    has_played = False
                has_played_all = has_played_all and has_played
                for sentence in self.handled if has_played else ():
                    sentence.heard.append(plain_speech(text))
            return has_played_all
        finally:
            feeder.cancel()
            self.drop_prepared()

    async def prepare_ahead(self, spoken: asyncio.Queue, ready: asyncio.Queue) -> None:
        while True:
            text = await spoken.get()
            if text is not None:
                self.start_synthesis(text)
            ready.put_nowait(text)
            if text is None:
                return

    def begin_in_the_wanted_voice(self) -> None:
        self.answer_voice, self.help_came = AnswerVoice(self.chosen_voice), asyncio.Event()
        if self.late_help:
            self.help_came.set()
        if self.chosen_voice:
            self.chosen_voice.prepare()

    def say_the_rest_in_the_plain_voice(self) -> None:
        self.answer_voice.give_help()

    def start_synthesis(self, text: str) -> None:
        words = plain_speech(text)
        if not words:
            return
        pieces = self.answer_voice.pieces(words, is_answer=not isinstance(text, Filler))
        if self.answer_voice.is_piper:
            self.prepared.append((words, asyncio.create_task(self.sound_of_piper(words))))
        else:
            self.pieces_ahead.extend((piece, asyncio.create_task(self.answer_voice.sound(piece))) for piece in pieces)

    def drop_prepared(self) -> None:
        self.drop_pieces_ahead()
        while self.prepared:
            self.prepared.popleft()[1].cancel()

    def drop_pieces_ahead(self) -> None:
        while self.pieces_ahead:
            self.pieces_ahead.popleft()[1].cancel()

    async def synthesis_of(self, words: str) -> bytes:
        for index, (prepared_words, task) in enumerate(self.prepared):
            if prepared_words == words:
                del self.prepared[index]
                return await task
        return await self.sound_of_piper(words)

    async def sound_of_piper(self, words: str) -> bytes:
        return await said_by_piper(self.senses.wav, words, self.giving_help or self.answer_voice.is_help)

    async def sound_in_the_chosen_voice(self, piece: str) -> bytes | None:
        making = next((making for prepared_piece, making in self.pieces_ahead if prepared_piece == piece), None)
        while making and self.pieces_ahead and (ahead := self.pieces_ahead.popleft()[1]) is not making:
            ahead.cancel()
        return await self.after_help(making or asyncio.create_task(self.answer_voice.sound(piece)))

    async def after_help(self, making: asyncio.Task) -> bytes | None:
        try:
            await self.give_help_that_comes_before(making)
            return await making
        finally:
            making.cancel()

    async def give_help_that_comes_before(self, making: asyncio.Task) -> None:
        while not self.giving_help and (self.help_came.is_set() or not making.done()):
            coming = asyncio.create_task(self.help_came.wait())
            try:
                await asyncio.wait({making, coming}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                coming.cancel()
            if self.help_came.is_set():
                await self.say_late_help()

    async def sounds_of(self, text: str, words: str) -> AsyncIterator[tuple[str, bytes]]:
        if isinstance(text, HelpInFront) or self.giving_help:
            yield words, await self.synthesis_of(words)
            return
        pieces = self.answer_voice.pieces(words, is_answer=not isinstance(text, Filler))
        for place, piece in enumerate(pieces):
            wav = None if self.answer_voice.is_piper and not self.pieces_ahead else await self.sound_in_the_chosen_voice(piece)
            if wav is None:
                self.drop_pieces_ahead()
                rest = " ".join(pieces[place:])
                yield rest, await self.after_help(asyncio.create_task(self.synthesis_of(rest)))
                return
            yield piece, wav

    async def say_all(self, texts: list[str], follow_up: bool = False) -> bool:
        await self.say_late_help()
        self.speaking = True
        self.turn, self.turn_id = SpokenTurn(), ""
        self.begin_in_the_wanted_voice()
        try:
            return all([await self.say(text) for text in texts])
        finally:
            self.drop_pieces_ahead()
            self.turn = None
            if not self.interrupted:
                await self.finish_speaking(follow_up)

    async def say(self, text: str) -> bool:
        words = plain_speech(text)
        if not words:
            return True
        has_played = True
        async with contextlib.aclosing(self.sounds_of(text, words)) as sounds:
            async for spoken, wav in sounds:
                if isinstance(text, BusyLine) and (self.answer_has_begun or self.interrupted):
                    return True
                has_played = await self.say_sound(text, words, spoken, wav) and has_played
        return has_played

    async def say_sound(self, text: str, words: str, spoken: str, wav: bytes) -> bool:
        self.last_said = words
        self.heard_overlapped_yes = False
        await self.output.state("speaking", words)
        seconds, now = wav_seconds(wav, spoken), self.clock()
        self.spoke_until = max(now, self.spoke_until) + seconds
        if self.turn and not isinstance(text, (BusyLine, HelpInFront)):
            self.turn.begin(spoken, seconds, now)
        if self.barge:
            self.barge.play(wav)
        self.note_first_word()
        if not isinstance(text, Filler):
            self.report_first_sound()
        has_played = await self.plays(wav)
        if self.turn:
            self.turn.end()
        return has_played

    async def plays(self, wav: bytes) -> bool:
        self.cut_help, self.help_has_sounded = [], self.giving_help
        playing = asyncio.create_task(self.output.play(wav))
        try:
            return await asyncio.shield(playing) is not False
        except asyncio.CancelledError:
            if self.cut_help:
                self.keep(self.bring_back_unheard(self.cut_help, playing))
            else:
                playing.cancel()
                await asyncio.wait({playing})
            raise
        finally:
            self.help_has_sounded = False

    async def bring_back_unheard(self, cut_help: list[LateHelp], playing: asyncio.Task) -> None:
        try:
            has_played = await playing is not False
        except Exception as error:
            log.warning("the sound of the help that was cut broke: %r", error)
            has_played = False
        if has_played:
            return
        unheard = [replace(late, utterance=Utterance(b"")) for late in cut_help]
        self.late_help = newest_of_each_kind([*self.late_help, *unheard])
        self.try_help_again_later()

    def note_first_word(self) -> None:
        if self.speech_ended_at is None:
            return
        self.timings.record(END_OF_SPEECH_TO_FIRST_WORD, self.clock() + PLAYBACK_START_SECONDS - self.speech_ended_at)
        self.speech_ended_at = None


class HubOutput:

    def __init__(self, http: aiohttp.ClientSession):
        self.http = http
        self.headers = {"Authorization": f"Bearer {HUB_TOKEN}"}

    async def play(self, wav: bytes) -> bool:
        try:
            async with self.http.post(f"{HUB_URL}/speak", data=wav,
                                      headers={**self.headers, "Content-Type": "audio/wav"}) as response:
                result = await response.json(content_type=None)
                if response.status != 200 or not result.get("ok"):
                    log.warning("hub couldn't play everywhere: %s", result)
                return response.status == 200 and bool(result.get("ok") or result.get("devices"))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            log.error("couldn't send speech to the hub: %r", error)
            return False

    async def stop(self) -> None:
        try:
            async with self.http.post(f"{HUB_URL}/assistant/stop", headers=self.headers,
                                      timeout=aiohttp.ClientTimeout(total=STOP_TIMEOUT_SECONDS)) as response:
                if response.status != 200:
                    log.warning("hub couldn't stop the speakers: %s %s", response.status, (await response.text())[:200])
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.error("couldn't tell the hub to stop the speakers: %r", error)

    async def state(self, name: str, text: str = "", seconds: float = 0) -> None:
        return None

    async def volume(self, request: dict) -> dict:
        async with self.http.post(f"{HUB_URL}/assistant/volume", json=request, headers=self.headers) as response:
            if response.status != 200:
                raise ValueError(f"hub said {response.status}: {(await response.text())[:200]}")
            return await response.json(content_type=None)

    async def voice_check_changed(self, status: dict) -> None:
        try:
            async with self.http.post(f"{HUB_URL}/assistant/voice-check", json=status, headers=self.headers,
                                      timeout=aiohttp.ClientTimeout(total=STOP_TIMEOUT_SECONDS)) as response:
                if response.status != 200:
                    log.warning("hub didn't take the state of the voice check: %s", response.status)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.warning("couldn't tell the hub about the voice check: %r", error)

    async def play_stream(self, sounds: AsyncIterator[bytes], rate: int) -> bool:
        try:
            async with self.http.post(f"{HUB_URL}/speak/stream", data=sounds, params={"rate": str(rate)}, headers=self.headers,
                                      timeout=aiohttp.ClientTimeout(total=None)) as response:
                if response.status != 200:
                    log.warning("hub didn't take the live voice: %s %s", response.status, (await response.text())[:200])
                return response.status == 200
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.warning("couldn't send the live voice to the hub: %r", error)
            return False

    async def duplex_changed(self, status: dict) -> None:
        try:
            async with self.http.post(f"{HUB_URL}/assistant/live-voice", json=status, headers=self.headers,
                                      timeout=aiohttp.ClientTimeout(total=STOP_TIMEOUT_SECONDS)) as response:
                if response.status != 200:
                    log.debug("hub didn't take the state of the live voice: %s", response.status)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.debug("couldn't tell the hub about the live voice: %r", error)

    async def wake_changed(self, enabled: bool) -> None:
        try:
            async with self.http.post(f"{HUB_URL}/assistant/wake", json={"enabled": enabled},
                                      headers=self.headers) as response:
                if response.status != 200:
                    log.warning("hub didn't save the wake switch: %s %s", response.status, (await response.text())[:200])
        except aiohttp.ClientError as error:
            log.error("couldn't tell the hub about the wake switch: %s", error)


class HubLink:

    def __init__(self, assistant: Assistant):
        self.assistant = assistant
        self.overlap: Overlap | None = None

    async def listen(self) -> None:
        downsampler, collector = Downsampler(), self.assistant.senses.new_collector()
        self.assistant.still_talking = collector.is_collecting
        headers = {"Authorization": f"Bearer {HUB_TOKEN}"}
        try:
            await self.follow_mic_stream(downsampler, collector, headers)
        finally:
            self.drop_overlap()
            self.assistant.still_talking = lambda: False
            self.assistant.let_go_of_talk()
        log.warning("the hub closed the mic stream")

    async def follow_mic_stream(self, downsampler: Downsampler, collector: UtteranceCollector, headers: dict) -> None:
        async with self.assistant.http.ws_connect(f"{HUB_URL}/ws/mic", headers=headers, heartbeat=20) as ws:
            log.info("listening to the server mic")
            if self.assistant.voice_gate:
                await self.assistant.voice_gate.show()
            async for message in ws:
                if message.type == aiohttp.WSMsgType.ERROR:
                    raise ConnectionError(f"mic stream failed: {ws.exception()}")
                if message.type == aiohttp.WSMsgType.TEXT:
                    await self.follow_hub_settings(message.data)
                    continue
                if message.type != aiohttp.WSMsgType.BINARY:
                    continue
                mic = downsampler.feed(message.data)
                if self.assistant.mode == MUTED:
                    if said_before := collector.cut_off():
                        self.assistant.hear(said_before)
                    self.drop_overlap()
                    continue
                if self.assistant.duplex:
                    mic = self.assistant.duplex.hear(mic)
                if self.assistant.muted():
                    collector.pass_over(mic)
                    await self.listen_for_barge_in(mic, collector)
                    continue
                if self.overlap:
                    await self.settle_overlap(collector)
                for utterance in collector.feed(mic):
                    self.assistant.hear(utterance)

    async def listen_for_barge_in(self, mic: bytes, collector: UtteranceCollector) -> None:
        barge = self.assistant.barge
        if barge is None:
            return
        if self.overlap:
            if self.assistant.speaking:
                barge.feed(mic)
            else:
                self.overlap.audio += mic
            await self.settle_overlap(collector)
            return
        if not self.assistant.speaking and not self.assistant.awaits_an_answer():
            return
        barge.keeps_playing = self.assistant.judges_overlaps() or self.assistant.checks_voices()
        found = barge.feed(mic)
        if found is None:
            return
        if not self.assistant.speaking:
            self.take_overlapped(found.audio, collector)
            return
        if barge.keeps_playing:
            self.overlap = self.assistant.overlap_for(found.audio)
            barge.listener = self.overlap.hear
            return
        await self.stop_and_take(found.audio, collector)

    async def stop_and_take(self, audio: bytes, collector: UtteranceCollector) -> None:
        barge = self.assistant.barge
        if not await self.assistant.interrupt():
            return
        log.info("barge-in: its echo was found %d ms after the sound left", barge.echo_delay_ms)
        collector.wait_longer_before_judging(barge.pause_frames)
        self.take_overlapped(audio, collector)

    def take_overlapped(self, audio: bytes, collector: UtteranceCollector) -> None:
        grace_seconds = max(0.0, self.assistant.muted_until - time.time())
        self.assistant.muted_until = 0.0
        for utterance in collector.take_overlapped(audio, round(grace_seconds * 1000 / FRAME_MS)):
            self.assistant.hear(utterance)

    async def settle_overlap(self, collector: UtteranceCollector) -> None:
        overlap, speaking = self.overlap, self.assistant.speaking
        checks_voice = isinstance(overlap, TaughtVoiceOverlap)
        if not (checks_voice or self.assistant.judges_overlaps()):
            self.drop_overlap()
            return
        verdict = overlap.verdict
        lost_track = verdict == UNDECIDED and self.assistant.barge.listener is None
        if lost_track or (not speaking and verdict != GO_ON):
            verdict = GO_ON if checks_voice and speaking else STOP
        if verdict == UNDECIDED:
            return
        self.drop_overlap()
        log.info("talked over: %s after %d ms", verdict, overlap.frames * FRAME_MS)
        if verdict == GO_ON:
            if checks_voice and overlap.is_someone_else:
                self.assistant.voice_gate.listen_beside(self.assistant, bytes(overlap.audio))
            return
        if verdict == OVERLAPPED_YES:
            self.assistant.note_overlapped_yes(overlap.sentence)
        elif speaking:
            await self.stop_and_take(bytes(overlap.audio), collector)
        else:
            self.take_overlapped(bytes(overlap.audio), collector)

    def drop_overlap(self) -> None:
        if self.overlap is None:
            return
        self.overlap.close()
        self.overlap = None
        if self.assistant.barge:
            self.assistant.barge.listener = None

    async def follow_hub_settings(self, data: str) -> None:
        try:
            settings = json.loads(data)
        except ValueError:
            log.warning("ignored a message from the hub that wasn't JSON")
            return
        if not isinstance(settings, dict):
            return
        enabled = settings.get("wake_enabled")
        if isinstance(enabled, bool):
            await self.assistant.follow_wake_setting(enabled)
        mode = settings.get("listen_mode")
        if isinstance(mode, str):
            await self.assistant.set_mode(mode)
        talk = settings.get("talk")
        if talk is True:
            await self.assistant.press_talk()
        elif talk is False:
            await self.assistant.release_talk()
        if settings.get("end") is True:
            await self.assistant.end_conversation()
        talks_live = settings.get("live_voice")
        if isinstance(talks_live, bool) and self.assistant.duplex:
            self.assistant.duplex.follow(talks_live)
        wish = settings.get("voice_check")
        if isinstance(wish, str) and self.assistant.voice_gate:
            await self.assistant.voice_gate.follow(self.assistant, wish)

    async def keep_listening(self) -> None:
        attempt = 0
        while True:
            try:
                await self.listen()
            except aiohttp.WSServerHandshakeError as error:
                if error.status == 401:
                    raise SystemExit("the hub refused Arty's device key - mint a new assistant key on my-voice")
                log.warning("mic: hub said %s", error.status)
            except (aiohttp.ClientError, ConnectionError, asyncio.TimeoutError) as error:
                log.warning("mic: %s", error)
            else:
                attempt = 0
            delay = RETRY_SECONDS[min(attempt, len(RETRY_SECONDS) - 1)]
            attempt += 1
            await asyncio.sleep(delay)


def volume_reply(state: dict) -> str:
    return "Muted." if state.get("muted") else f"Volume {state.get('level', 0)} percent."


async def room_command(assistant: Assistant, output: HubOutput, command: str) -> bool:
    request = parse_volume(command)
    if request is None:
        return False
    if request.get("change") == "mute":
        await assistant.say_all(["Muting."])
    try:
        state = await output.volume(request)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
        log.error("volume change failed: %s", error)
        await assistant.say_all(["Sorry, I couldn't change the volume."])
        return True
    log.info("speaker volume now %s", state)
    if assistant.barge:
        assistant.barge.forget_room()
    if request.get("change") != "mute":
        await assistant.say_all([volume_reply(state)])
    return True


async def keep_running(name: str, run: Callable[[], Awaitable[None]]) -> None:
    attempt = 0
    while True:
        started = time.monotonic()
        try:
            await run()
            return
        except Exception:
            log.exception("%s stopped unexpectedly; restarting it", name)
        if time.monotonic() - started >= HEALTHY_RUN_SECONDS:
            attempt = 0
        delay = RETRY_SECONDS[min(attempt, len(RETRY_SECONDS) - 1)]
        attempt += 1
        await asyncio.sleep(delay)


async def main() -> None:
    import headset
    import satellite
    senses = Senses()
    async with aiohttp.ClientSession() as http:
        if hearing_setting(os.environ):
            senses.hearing = HearingPrimer(brain_fetch(http, BRAIN_URL, BRAIN_KEY))
        wake_list = WakeList(brain_wake_fetch(http, BRAIN_URL, BRAIN_KEY), cache_path_from(os.environ))
        output = HubOutput(http)
        ask_for_help = brain_help_fetch(http, BRAIN_URL, BRAIN_KEY)
        speakers_gate = VoiceGate(senses.voice_guard, brain_help_fetch(http, BRAIN_URL, BRAIN_KEY, for_a_speaker=True),
                                  wake_rules=lambda: wake_list.rules, ask_for_help_text=ask_for_help)
        duplex = DuplexTalk(ServiceLine(secret_from(os.environ, BRAIN_KEY), int(os.environ.get("DUPLEX_PORT", SERVICE_PORT))),
                            *brain_talk_routes(http, BRAIN_URL, BRAIN_KEY), output.duplex_changed)
        server_room = Assistant(senses, output, http, wake_spotter=senses.wake_spotter, barge=senses.barge_in,
                                wake_list=wake_list, thought=senses.thought_pause, timings=senses.timings,
                                live=senses.listening.live, duplex=duplex, chosen_voice=senses.chosen_voice,
                                voice_gate=VoiceGate(senses.voice_guard, ask_for_help, output.voice_check_changed))
        server_room.act = lambda command: room_command(server_room, output, command)
        chosen_voice = senses.chosen_voice
        following_the_choice = [keep_running("the chosen voice", lambda: chosen_voice.keep_fresh(brain_voice_fetch(http, BRAIN_URL, BRAIN_KEY)))]
        await asyncio.gather(*(following_the_choice if chosen_voice else ()),
                             keep_running("the server mic", HubLink(server_room).keep_listening),
                             keep_running("the room assistant", server_room.handle_utterances),
                             keep_running("the hearing words", senses.hearing.keep_fresh),
                             keep_running("the wake words", wake_list.keep_fresh),
                             keep_running("the live voice", duplex.keep_fresh),
                             keep_running("the headset server", lambda: headset.serve(senses, http, wake_list, ask_for_help)),
                             keep_running("the speech server", lambda: satellite.serve(senses, voice_gate=speakers_gate)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    import arty_voice
    asyncio.run(arty_voice.main())
