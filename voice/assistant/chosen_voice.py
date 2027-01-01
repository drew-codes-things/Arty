import asyncio
import json
import logging
import math
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Protocol

from kokoro_voice import DEFAULT_FOLDER, DEFAULT_VOICE, VOICES, KokoroVoice, is_set_up
from lazy_model import LazyModel
from pieces import has_words, pieces_of, seconds_until_ready
from piper_workers import has_a_help_number
from speaking import expressive_setting
from spoken_language import seems_english

PIPER, KOKORO = "piper", "kokoro"
STAYS_LOADED = 0
LONGEST_WAIT_SECONDS = 5.0
FIRST_SOUND_SECONDS = 4.0
PIECES_MEASURED = 8
MEASURED_KEPT_SECONDS = 300.0
TIMES_THE_EXPECTED = 2
SPARE_SECONDS = 1.0
SECONDS_BEHIND_ANOTHER = 0.2
REST_SECONDS = 300.0
MOST_LATE_IN_A_ROW = 2
REFRESH_SECONDS = 60
FETCH_TIMEOUT_SECONDS = 10

log = logging.getLogger("arty-voice")


class Speaker(Protocol):

    def wav(self, text: str, name: str) -> bytes: ...


def seconds_to_speak(text: str, pace: float = 1.0) -> float:
    return min(LONGEST_WAIT_SECONDS, TIMES_THE_EXPECTED * pace * seconds_until_ready(text) + SPARE_SECONDS)


def longest_wait(is_first: bool) -> float:
    return FIRST_SOUND_SECONDS if is_first else LONGEST_WAIT_SECONDS


def note_its_error(made: asyncio.Future) -> None:
    if not made.cancelled():
        made.exception()


def known_voice(name) -> str:
    return name if isinstance(name, str) and name in VOICES else DEFAULT_VOICE


class ChosenVoice:

    def __init__(self, load: Callable[[], Speaker], clock: Callable[[], float] = time.monotonic):
        self.engine = LazyModel(load, STAYS_LOADED)
        self.clock = clock
        self.worker = ThreadPoolExecutor(1, thread_name_prefix=KOKORO)
        self.wish = DEFAULT_VOICE
        self.loading: Future | None = None
        self.late: Future | None = None
        self.late_in_a_row = 0
        self.rests_until = -math.inf
        self.awaited: set[Future] = set()
        self.measured: deque[tuple[float, float]] = deque(maxlen=PIECES_MEASURED)

    def pace(self) -> float:
        fresh = [pace for at, pace in tuple(self.measured) if self.clock() - at < MEASURED_KEPT_SECONDS]
        return sum(fresh) / len(fresh) if fresh else 1.0

    def expected_seconds(self, pieces: list[str]) -> float:
        return self.pace() * sum(map(seconds_until_ready, pieces))

    def can_make_in_time(self, pieces: list[str], seconds: float) -> bool:
        self.prepare()
        return self.engine.loaded and self.expected_seconds(pieces) <= seconds

    def is_resting(self) -> bool:
        return self.clock() < self.rests_until or (self.late is not None and not self.late.done())

    def made(self, speaker: Speaker, text: str, name: str) -> bytes:
        began = time.monotonic()
        try:
            return speaker.wav(text, name)
        finally:
            self.measured.append((self.clock(), (time.monotonic() - began) / seconds_until_ready(text)))

    def prepare(self) -> None:
        is_loading = self.loading is not None and not self.loading.done()
        if not self.engine.loaded and not is_loading and not self.is_resting():
            self.loading = self.worker.submit(self.load)

    def load(self) -> None:
        try:
            self.engine.use(lambda speaker: None)
        except Exception as error:
            self.rest(error)

    async def sound(self, text: str, name: str, is_first: bool = True, is_in_no_hurry: bool = False,
                    within: float = math.inf) -> bytes | None:
        is_too_slow = not is_in_no_hurry and self.expected_seconds([text]) > min(within, longest_wait(is_first))
        if self.is_resting() or is_too_slow:
            return None
        try:
            return await self.sound_in_time(text, name, is_first, is_in_no_hurry, within)
        except Exception as error:
            return self.rest(error)

    async def sound_in_time(self, text: str, name: str, is_first: bool, is_in_no_hurry: bool, within: float) -> bytes | None:
        self.prepare()
        most = min(seconds_to_speak(text, self.pace()), longest_wait(is_first and not is_in_no_hurry))
        ends_at = time.monotonic() + min(within, most if is_first else LONGEST_WAIT_SECONDS)
        begun = Future()

        def speak() -> bytes:
            begun.set_result(None)
            return self.engine.use(lambda speaker: self.made(speaker, text, name))

        is_behind_another = is_first and bool(self.awaited) and not is_in_no_hurry
        order = self.worker.submit(speak)
        if not is_in_no_hurry:
            self.awaited.add(order)
        try:
            patience = SECONDS_BEHIND_ANOTHER if is_behind_another else None if is_in_no_hurry else ends_at - time.monotonic()
            await asyncio.wait({asyncio.wrap_future(begun)}, timeout=patience)
            if order.cancel():
                return None
            seconds = most if is_in_no_hurry else min(most, max(0.0, ends_at - time.monotonic()))
            making = asyncio.wrap_future(order)
            making.add_done_callback(note_its_error)
            finished, _ = await asyncio.wait({making}, timeout=seconds)
            return self.settled(order) if finished else self.was_late(order)
        except asyncio.CancelledError:
            order.cancel()
            raise
        finally:
            self.awaited.discard(order)

    def settled(self, order: Future) -> bytes | None:
        if error := order.exception():
            return self.rest(error)
        self.late_in_a_row = 0
        return order.result()

    def was_late(self, order: Future) -> None:
        self.late = order
        self.late_in_a_row += 1
        error = TimeoutError("it took too long")
        if self.late_in_a_row >= MOST_LATE_IN_A_ROW:
            self.rest(error)
        else:
            log.warning("the chosen voice was late, so Piper says the rest")

    def rest(self, error: BaseException) -> None:
        self.rests_until, self.late_in_a_row = self.clock() + REST_SECONDS, 0
        log.error("the chosen voice doesn't work now, so Arty speaks with Piper for at least %g s: %r", REST_SECONDS, error)

    async def keep_fresh(self, fetch: Callable[[], Awaitable[dict]], sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        while True:
            try:
                answer = await fetch()
                self.wish = known_voice(answer.get("voice"))
            except Exception as error:
                log.debug("couldn't ask the brain which voice is wanted: %r", error)
            await sleep(REFRESH_SECONDS)


class AnswerVoice:

    def __init__(self, engine: ChosenVoice | None, name: str = "", is_in_no_hurry: bool = False):
        self.engine = engine
        self.name = (name or engine.wish) if engine else PIPER
        self.is_in_no_hurry = is_in_no_hurry
        self.is_language_known = False
        self.has_begun = False
        self.is_help = False
        self.gave_up = False
        self.ends_at = math.inf
        self.turned_to_piper = asyncio.Event()
        if self.is_piper:
            self.turned_to_piper.set()
        self.one_at_a_time = asyncio.Lock()

    @property
    def is_piper(self) -> bool:
        return self.name == PIPER

    def keep_to_piper(self) -> None:
        self.name = PIPER
        self.turned_to_piper.set()

    def give_help(self) -> None:
        self.is_help = True
        self.keep_to_piper()

    def finish_in_time(self, pieces: list[str]) -> None:
        seconds = longest_wait(not self.has_begun)
        self.ends_at = time.monotonic() + seconds
        if not self.is_piper and not self.engine.can_make_in_time(pieces, seconds):
            self.keep_to_piper()

    def pieces(self, words: str, is_answer: bool = True) -> list[str]:
        if has_a_help_number(words):
            self.give_help()
        if is_answer and not self.is_language_known and has_words(words):
            self.is_language_known = True
            if not seems_english(words):
                self.keep_to_piper()
        return [words] if self.is_piper and not self.gave_up else pieces_of(words)

    async def sound(self, piece: str) -> bytes | None:
        making = asyncio.ensure_future(self.sound_in_turn(piece))
        turning = asyncio.ensure_future(self.turned_to_piper.wait())
        try:
            await asyncio.wait({making, turning}, return_when=asyncio.FIRST_COMPLETED)
            return making.result() if making.done() else None
        finally:
            making.cancel()
            turning.cancel()

    async def sound_in_turn(self, piece: str) -> bytes | None:
        async with self.one_at_a_time:
            if self.is_piper:
                return None
            sound = await self.engine.sound(piece, self.name, not self.has_begun, self.is_in_no_hurry,
                                            self.ends_at - time.monotonic())
            self.has_begun = True
            if sound is None:
                self.gave_up = True
                self.keep_to_piper()
            return sound


def chosen_voice_from_settings(settings: Mapping[str, str], load: Callable[[Path, bool], Speaker] = KokoroVoice) -> ChosenVoice | None:
    engine = settings.get("VOICE_ENGINE", "").strip().lower() or KOKORO
    if engine == PIPER:
        return None
    if engine != KOKORO:
        log.error("VOICE_ENGINE must be %s or %s, not %r, so Arty speaks with Piper", KOKORO, PIPER, engine)
        return None
    folder = Path(settings.get("KOKORO_MODEL", "").strip() or DEFAULT_FOLDER)
    if not is_set_up(folder):
        log.info("the chosen voice isn't set up in %s, so Arty speaks with Piper", folder)
        return None
    return ChosenVoice(lambda: load(folder, expressive_setting(settings)))


def brain_voice_fetch(http, brain_url: str, brain_key: str) -> Callable[[], Awaitable[dict]]:
    import aiohttp

    async def fetch() -> dict:
        async with http.get(f"{brain_url}/speaking-voice", headers={"Authorization": f"Bearer {brain_key}"},
                            timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT_SECONDS)) as response:
            if response.status != 200:
                raise ValueError(f"brain said {response.status}")
            return json.loads(await response.text())

    return fetch
