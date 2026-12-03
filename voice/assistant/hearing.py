import asyncio
import logging
import time
from typing import Awaitable, Callable

log = logging.getLogger("arty-voice")

PRIMER_MAX_CHARS = 600
MAX_WORDS = 60
REFRESH_SECONDS = 15 * 60
RETRY_BACKOFF_SECONDS = (60, 300, 900)
NOT_FOUND = 404
FETCH_TIMEOUT_SECONDS = 10
OFF_VALUES = ("off", "0", "false", "no")

class RouteMissing(Exception):
    pass


Fetch = Callable[[], Awaitable[list[str]]]


def hearing_setting(environment) -> bool:
    return environment.get("HEARING_WORDS", "on").strip().lower() not in OFF_VALUES


def clean_words(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen, words = set(), []
    for item in raw:
        word = " ".join(str(item).split())
        if word and word.lower() not in seen:
            seen.add(word.lower())
            words.append(word)
    return words[:MAX_WORDS]


def compose_primer(words: list[str], fixed: str | None, max_chars: int = PRIMER_MAX_CHARS) -> str | None:
    tail = fixed or ""
    room = max_chars - len(tail) - 2
    chosen, used = [], 0
    for word in clean_words(words):
        if used + len(word) + 2 > room:
            break
        chosen.append(word)
        used += len(word) + 2
    parts = [". ".join(chosen) + "." if chosen else "", tail]
    return " ".join(part for part in parts if part) or None


class HearingPrimer:

    def __init__(self, fetch: Fetch | None = None, clock: Callable[[], float] = time.monotonic,
                 refresh_seconds: float = REFRESH_SECONDS):
        self.fetch = fetch
        self.clock = clock
        self.refresh_seconds = refresh_seconds
        self.words: list[str] = []
        self.refreshed_at: float | None = None
        self.failures = 0
        self.failing = False
        self.route_missing = False

    def prompt(self, fixed: str | None = None) -> str | None:
        return compose_primer(self.words, fixed)

    def due(self) -> bool:
        return self.refreshed_at is None or self.clock() - self.refreshed_at >= self.refresh_seconds

    async def refresh(self) -> bool:
        if self.fetch is None:
            return False
        try:
            self.words = clean_words(await self.fetch())
        except RouteMissing:
            self.note_failure("the brain has no hearing words route yet", missing=True)
            return False
        except Exception as error:
            self.note_failure(f"couldn't refresh the hearing words: {type(error).__name__}")
            return False
        self.refreshed_at = self.clock()
        self.failures, self.route_missing = 0, False
        if self.failing:
            log.info("hearing words are back")
        self.failing = False
        log.info("hearing words refreshed (%d names)", len(self.words))
        return True

    def note_failure(self, message: str, missing: bool = False) -> None:
        self.failures += 1
        self.route_missing = missing
        if not self.failing:
            log.warning(message)
        self.failing = True

    def wait_seconds(self) -> float:
        if self.failures == 0 or self.route_missing:
            return self.refresh_seconds
        backoff = RETRY_BACKOFF_SECONDS[min(self.failures, len(RETRY_BACKOFF_SECONDS)) - 1]
        return min(backoff, self.refresh_seconds)

    async def keep_fresh(self, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        while self.fetch is not None:
            await self.refresh()
            await sleep(self.wait_seconds())


def brain_fetch(http, brain_url: str, brain_key: str) -> Fetch:
    import aiohttp

    async def fetch() -> list[str]:
        timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT_SECONDS)
        async with http.get(f"{brain_url}/hearing-words", headers={"Authorization": f"Bearer {brain_key}"},
                            timeout=timeout) as response:
            if response.status == NOT_FOUND:
                raise RouteMissing()
            if response.status != 200:
                raise ValueError(f"brain said {response.status}")
            return (await response.json(content_type=None)).get("words") or []

    return fetch
