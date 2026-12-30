import asyncio
import json
import logging
import math
import os
import threading
import time
import uuid
from collections import deque
from typing import Awaitable, Callable, Protocol

import aiohttp
from faster_whisper import WhisperModel

from barge_in import BargeInDetector, barge_in_from_settings
from headset_commands import parse_volume
from hearing import HearingPrimer, brain_fetch, hearing_setting
from listening import FRAME_MS, WHISPER_RATE, Downsampler, LiveEar, Utterance, UtteranceCollector
from lazy_model import LazyModel
from live_text import LiveTextFailed
from overlap import (GO_ON, OVERLAPPED_YES, POLITE_WORDS, STOP, UNDECIDED, YES_WORDS, Overlap, is_a_yes, is_only_listening_noise,
                     limit_frames_from, words_of)
from speaking import (NOT_FOR_ME, SentenceBuffer, SpokenPosition, SpokenTurn, Voice, expressive_setting, might_be_ignored,
                      plain_speech, wav_seconds)
from talk_modes import MODES, MUTED, PUSH_TO_TALK, WAKE, is_exit
from thinking_cue import ThinkingCue, acknowledgement_wav, cue_seconds_from
from thought_pause import ThoughtPause, thought_pause_from_settings
from turn_end import load_listening
from turn_models import to_float
from voice_gate import SETTLED, STAYS_OUT, VoiceGate, brain_help_fetch
from voice_guard import voice_guard_from_settings
from voice_id import voice_model_from_settings
from voice_metrics import END_OF_SPEECH_TO_FIRST_WORD, INTERRUPTION_TO_SILENCE, VoiceTimings, timings_from_settings
from wake_spotter import WakeSpotter, wake_spotter_from_settings
from wake import (DEFAULT_RULES, WakeRules, find_switch, find_wake, has_words, is_a_stop_sound, is_filler, names_in,
                  sounds_like_stop)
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
ONLY_STOPS_SECONDS = 5
LISTEN_AFTER_BARGE_SECONDS = 10
PLAYBACK_START_SECONDS = 0.15
STOP_TIMEOUT_SECONDS = 3
TALK_RELEASE_GRACE_SECONDS = 2.0
UNFINISHED_MARKS = " ,.-\u2026"
HISTORY_SECONDS = 5 * 60
HISTORY_MESSAGES = 8
BRAIN_SILENCE_SECONDS = 120
CLIENT_NAME = "voice"
REQUEST_ID_HEADER = "X-Arty-Request-Id"
QUICK_FIRST_FIELD = "arty_quick_first"
BUSY_VOICE_FIELD = "arty_busy_voice"
BUSY_LINE = "busy_line"
BUSY_LINE_CHARS = 300
FIRST_AUDIO = "first_audio"
NO_SPEECH_LIMIT = 0.6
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
NO_WORDS = frozenset({"no", "nope", "nah", "thanks", "thank", "you"})

log = logging.getLogger("arty-voice")


class Output(Protocol):

    async def play(self, wav: bytes) -> None: ...

    async def stop(self) -> None: ...

    async def state(self, name: str, text: str = "", seconds: float = 0) -> None: ...

    async def wake_changed(self, enabled: bool) -> None: ...


def load_whisper(name: str) -> WhisperModel:
    try:
        return WhisperModel(source_of(name, WHISPER_FOLDER), device="cpu", compute_type="int8", local_files_only=True)
    except (FileNotFoundError, RuntimeError) as error:
        if isinstance(error, RuntimeError) and "model.bin" not in str(error):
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
        self.voice_lock = threading.Lock()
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
        with self.voice_lock:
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


BRAIN_UNREACHABLE = Filler("Sorry, I can't reach my brain right now.")
NOTHING_MORE_TO_DO = Filler("")


def busy_line_in(event: dict) -> BusyLine | None:
    arty = event.get("arty")
    busy = arty.get(BUSY_LINE) if isinstance(arty, dict) else None
    words = busy.get("text") if isinstance(busy, dict) else None
    return BusyLine(words.strip()[:BUSY_LINE_CHARS]) if isinstance(words, str) and words.strip() else None


def release(utterance: bytes) -> None:
    if is_live(utterance):
        utterance.live.cancel()


def speech_ended_of(utterance: bytes) -> float | None:
    return getattr(utterance, "speech_ended", None)


def is_overlapped(utterance: bytes) -> bool:
    return getattr(utterance, "overlapped", False)


def joined_thought(start: str, rest: str) -> str:
    return f"{start.rstrip(UNFINISHED_MARKS)} {rest.strip()}".strip()


class Assistant:

    def __init__(self, senses: Senses, output: Output, http: aiohttp.ClientSession, bare_wake: bool = False,
                 act: Callable[[str], Awaitable[bool]] | None = None, wake_spotter: WakeSpotter | None = None,
                 barge: BargeInDetector | None = None, wake_list: WakeList | None = None,
                 thought: ThoughtPause | None = None, timings: VoiceTimings | None = None,
                 live: LiveEar | None = None, voice_gate: VoiceGate | None = None):
        self.senses = senses
        self.voice_gate = voice_gate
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
        self.utterances: asyncio.Queue[bytes] = asyncio.Queue(maxsize=4)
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
        self.request_overlapped = False
        self.answers_the_question = True
        self.may_stop_listening = False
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
        if not self.accepts():
            release(utterance)
            return
        if self.utterances.full():
            release(self.utterances.get_nowait())
        self.utterances.put_nowait(utterance)

    async def follow_wake_setting(self, enabled: bool) -> None:
        if enabled == self.wake_enabled:
            return
        self.wake_enabled = enabled
        self.listening_until = 0.0
        log.info("wake words %s", "on" if enabled else "off")
        await self.show_resting_state()

    async def set_mode(self, mode: str) -> bool:
        if mode not in MODES:
            log.warning("ignored an unknown listening mode %r", mode)
            return False
        self.mode = mode
        self.heard_overlapped_yes = False
        self.talk_held = False
        self.talk_until = 0.0
        self.listening_until = 0.0
        log.info("listening mode: %s", mode)
        if not self.speaking:
            await self.show_resting_state()
        return True

    async def press_talk(self) -> None:
        if self.mode == MUTED:
            return
        self.talk_held = True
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
        if self.speaking:
            await self.interrupt(by_voice=False, listen_after=False)
        await self.close_open_question()
        self.conversation.forget()
        log.info("the conversation was ended")
        await self.show_resting_state()

    async def handle_utterances(self) -> None:
        while True:
            utterance = await self.next_request()
            if utterance is None:
                await self.run_turn(self.ask_for_a_clear_yes())
                continue
            if self.muted():
                release(utterance)
                continue
            await self.run_turn(self.handle_utterance(utterance))

    async def next_request(self) -> bytes | None:
        while self.heard_overlapped_yes:
            try:
                return await asyncio.wait_for(self.utterances.get(), CLEAR_YES_SECONDS)
            except asyncio.TimeoutError:
                if not self.still_talking():
                    return None
        return await self.utterances.get()

    async def run_turn(self, turn: Awaitable[None]) -> None:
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
        if still_wanted and self.wake_enabled and self.has_just_asked():
            await self.say_all([WAS_THAT_A_YES], follow_up=True)

    def has_just_asked(self) -> bool:
        if not self.last_said or not self.conversation.awaits_reply():
            return False
        return plain_speech(self.conversation.history()[-1]["content"]).endswith(self.last_said)

    def awaits_a_yes(self) -> bool:
        return self.has_just_asked() or (self.last_said == WAS_THAT_A_YES and self.conversation.awaits_reply())

    async def settled_as_a_listening_noise(self, command: str) -> bool:
        words = words_of(command)
        says_yes = is_a_yes(words) and self.has_just_asked()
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
        began = self.clock()
        self.listen_after_stop = listen_after
        self.interrupted = True
        self.stop_speaking(is_cut_off=True)
        self.muted_until = 0.0
        self.heard_at_stop = self.turn.position(began, PLAYBACK_START_SECONDS) if self.turn else SpokenPosition.of("")
        log.info("barge-in: stopping to listen after %d words", self.heard_at_stop.words)
        stopper = asyncio.create_task(self.silence_speakers(began))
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

    def began_near_speech(self, utterance: bytes) -> bool:
        ended = speech_ended_of(utterance) or self.clock()
        return ended - len(utterance) / WHISPER_BYTES_PER_SECOND - self.spoke_until < ONLY_STOPS_SECONDS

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
        self.is_near_speech = self.began_near_speech(utterance)
        self.answers_the_question = self.awaits_a_yes() and not self.request_overlapped
        self.may_stop_listening = self.awaits_leave_to_stop_listening() and not self.request_overlapped
        try:
            await self.handle_turn(utterance)
        finally:
            self.speech_ended_at = None
            release(utterance)

    async def handle_turn(self, utterance: bytes) -> None:
        if self.voice_gate and await self.voice_gate.settles(self, utterance):
            return
        if await self.handled_by_spotter(utterance):
            return
        rules = self.wake_rules()
        opening = await self.opening_of(utterance, rules)
        if await self.stopped_or_switched(opening, rules):
            return
        if not self.wake_enabled:
            return
        command = await self.command_from(utterance, opening)
        if command is None:
            return
        await self.carry_out(command, utterance)

    async def stopped_or_switched(self, text: str, rules: WakeRules) -> bool:
        if self.wake_enabled and self.is_near_speech and sounds_like_stop(text, rules):
            await self.end_conversation()
            return True
        switch_to = find_switch(text, rules)
        if switch_to is None:
            return False
        if self.wake_enabled and sounds_like_stop(text, rules):
            await self.say_all([SHALL_I_STOP_LISTENING], follow_up=True)
            return True
        await self.switch(switch_to)
        return True

    def awaits_leave_to_stop_listening(self) -> bool:
        return self.last_said == SHALL_I_STOP_LISTENING and time.time() < self.listening_until

    async def settled_whether_to_stop_listening(self, command: str) -> bool:
        words = words_of(command)
        if not self.may_stop_listening or not words:
            return False
        without_yes = " ".join(word for word in words if word not in YES_WORDS | POLITE_WORDS)
        if is_a_yes(words) or without_yes in CLEARLY_OFF:
            await self.switch(False)
            return True
        if not NO_WORDS.issuperset(words):
            return False
        self.listening_until = 0.0
        await self.show_resting_state()
        return True

    def only_stops(self, command: str) -> bool:
        return self.is_near_speech and is_a_stop_sound(command) and not self.conversation.awaits_reply()

    async def opening_of(self, utterance: bytes, rules: WakeRules) -> str:
        return await asyncio.to_thread(self.senses.transcribe, self.senses.wake_model,
                                       utterance[:WAKE_CHECK_BYTES], 1, rules.primer, False)

    async def handled_by_spotter(self, utterance: bytes) -> bool:
        if self.wake_spotter is None or not is_live(utterance):
            return False
        if not await asyncio.to_thread(self.wake_spotter.heard, utterance[:WAKE_CHECK_BYTES]):
            return False
        text = await self.command_text(utterance)
        rules = self.wake_rules()
        if await self.stopped_or_switched(text, rules):
            return True
        woke, rest = find_wake(text, self.bare_wake, rules)
        if not woke or not self.wake_enabled:
            return False
        log.info("heard the wake word (spotter)")
        await self.carry_out(rest, utterance)
        return True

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
            more = await self.next_utterance(ended + wait - self.clock())
            if more is None:
                log.info("waited for the rest of an unfinished thought; answering what was said")
                return command
            try:
                belongs = await self.voice_gate.continues(self, more) if self.voice_gate else ""
                if belongs == SETTLED:
                    return NOTHING_MORE_TO_DO
                if belongs == STAYS_OUT:
                    continue
                rest = self.without_wake(await self.command_text(more))
            finally:
                release(more)
            if is_exit(rest):
                log.info("the rest of an unfinished thought was an exit word; dropping the whole request")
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
        if is_live(utterance):
            try:
                text = await asyncio.to_thread(utterance.live.finish)
            except LiveTextFailed as error:
                log.warning("the live transcript failed, using whisper: %s", error)
            else:
                if text:
                    return text
        return await self.whisper_text(utterance)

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
        await self.output.wake_changed(enabled)
        await self.say_all([reply])

    async def command_from(self, utterance: bytes, opening: str) -> str | None:
        rules = self.wake_rules()
        if time.time() < self.listening_until or self.mode == PUSH_TO_TALK:
            text = await self.command_text(utterance)
            woke, rest = find_wake(text, self.bare_wake, rules)
            command = rest if woke else text
            if not woke and is_filler(command) and not is_exit(command):
                log.info("ignored overheard filler")
                return None
            return command if has_words(text) else None
        if not find_wake(opening, self.bare_wake, rules)[0]:
            return None
        log.info("heard the wake word")
        text = await self.command_text(utterance)
        woke, rest = find_wake(text, self.bare_wake, rules)
        if not woke and is_live(utterance):
            woke, rest = find_wake(await self.whisper_text(utterance), self.bare_wake, rules)
        if not woke:
            log.info("wake word not confirmed; ignoring")
            return None
        return rest

    async def answer(self, question: str) -> None:
        log.info("asked: %s", question)
        self.listening_until = 0.0
        spoken: asyncio.Queue[str | None] = asyncio.Queue()
        self.turn = SpokenTurn()
        self.turn_id = uuid.uuid4().hex
        self.request_id = uuid.uuid4().hex
        self.first_sound_pending = True
        self.answer_has_begun = False
        speaker = asyncio.create_task(self.speak_queue(spoken))
        answer, ignored = "", False
        self.speaking = True
        try:
            try:
                answer, ignored = await self.stream_reply(question, spoken)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                log.error("brain request failed: %s", error)
                spoken.put_nowait(BRAIN_UNREACHABLE)
            spoken.put_nowait(None)
            await speaker
            if answer and not ignored:
                self.conversation.remember(question, answer)
                self.last_answered_turn = self.turn_id
                log.info("answered (%d characters)", len(answer))
        except asyncio.CancelledError:
            speaker.cancel()
            if self.interrupted:
                self.keep_what_was_heard(question)
            raise
        finally:
            self.first_sound_pending = False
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
                self.answer_has_begun = bool(answer.strip())
                if might_be_ignored(answer):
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
        for chunk in sentences.add(answer[fed:]) + sentences.flush():
            spoken.put_nowait(chunk)
        return answer, False

    def new_cue(self) -> ThinkingCue | None:
        if self.cue_seconds is None:
            return None
        cue = ThinkingCue(self.cue_seconds, self.play_cue, lambda: self.output.stop())
        cue.start()
        return cue

    async def play_cue(self) -> None:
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
                "messages": [{"role": "system", "content": style}, *history, self.conversation.ask(question)]}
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
                if busy := busy_line_in(event):
                    yield busy
                choices = event.get("choices") or [{}]
                delta = (choices[0].get("delta") or {}).get("content")
                if delta:
                    yield delta

    async def speak_queue(self, spoken: asyncio.Queue) -> None:
        ready: asyncio.Queue[str | None] = asyncio.Queue()
        feeder = asyncio.create_task(self.prepare_ahead(spoken, ready))
        try:
            while (text := await ready.get()) is not None:
                try:
                    await self.say(text)
                except Exception:
                    log.exception("couldn't speak a sentence; carrying on with the rest")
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

    def start_synthesis(self, text: str) -> None:
        words = plain_speech(text)
        if words:
            self.prepared.append((words, asyncio.create_task(asyncio.to_thread(self.senses.wav, words))))

    def drop_prepared(self) -> None:
        while self.prepared:
            self.prepared.popleft()[1].cancel()

    async def synthesis_of(self, words: str) -> bytes:
        for index, (prepared_words, task) in enumerate(self.prepared):
            if prepared_words == words:
                del self.prepared[index]
                return await task
        return await asyncio.to_thread(self.senses.wav, words)

    async def say_all(self, texts: list[str], follow_up: bool = False) -> None:
        self.speaking = True
        self.turn, self.turn_id = SpokenTurn(), ""
        try:
            for text in texts:
                await self.say(text)
        finally:
            self.turn = None
            if not self.interrupted:
                await self.finish_speaking(follow_up)

    async def say(self, text: str) -> None:
        words = plain_speech(text)
        if not words:
            return
        wav = await self.synthesis_of(words)
        is_busy_line = isinstance(text, BusyLine)
        if is_busy_line and (self.answer_has_begun or self.interrupted):
            return
        self.last_said = words
        self.heard_overlapped_yes = False
        await self.output.state("speaking", words)
        seconds, now = wav_seconds(wav, words), self.clock()
        self.spoke_until = max(now, self.spoke_until) + seconds
        if self.turn and not is_busy_line:
            self.turn.begin(words, seconds, now)
        if self.barge:
            self.barge.play(wav)
        self.note_first_word()
        if not isinstance(text, Filler):
            self.report_first_sound()
        await self.output.play(wav)
        if self.turn:
            self.turn.end()

    def note_first_word(self) -> None:
        if self.speech_ended_at is None:
            return
        self.timings.record(END_OF_SPEECH_TO_FIRST_WORD, self.clock() + PLAYBACK_START_SECONDS - self.speech_ended_at)
        self.speech_ended_at = None


class HubOutput:

    def __init__(self, http: aiohttp.ClientSession):
        self.http = http
        self.headers = {"Authorization": f"Bearer {HUB_TOKEN}"}

    async def play(self, wav: bytes) -> None:
        try:
            async with self.http.post(f"{HUB_URL}/speak", data=wav,
                                      headers={**self.headers, "Content-Type": "audio/wav"}) as response:
                result = await response.json(content_type=None)
                if response.status != 200 or not result.get("ok"):
                    log.warning("hub couldn't play everywhere: %s", result)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            log.error("couldn't send speech to the hub: %r", error)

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
                    collector.reset()
                    self.drop_overlap()
                    continue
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
        if not self.assistant.speaking and not self.assistant.has_just_asked():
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
                                  wake_rules=lambda: wake_list.rules)
        server_room = Assistant(senses, output, http, wake_spotter=senses.wake_spotter, barge=senses.barge_in,
                                wake_list=wake_list, thought=senses.thought_pause, timings=senses.timings,
                                live=senses.listening.live,
                                voice_gate=VoiceGate(senses.voice_guard, ask_for_help, output.voice_check_changed))
        server_room.act = lambda command: room_command(server_room, output, command)
        await asyncio.gather(keep_running("the server mic", HubLink(server_room).keep_listening),
                             keep_running("the room assistant", server_room.handle_utterances),
                             keep_running("the hearing words", senses.hearing.keep_fresh),
                             keep_running("the wake words", wake_list.keep_fresh),
                             keep_running("the headset server", lambda: headset.serve(senses, http, wake_list, ask_for_help)),
                             keep_running("the speech server", lambda: satellite.serve(senses, voice_gate=speakers_gate)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    import arty_voice
    asyncio.run(arty_voice.main())
