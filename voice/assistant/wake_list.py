import asyncio
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Awaitable, Callable

from wake import DEFAULT_RULES, WakeRules, wake_rules
from wake_word_rules import sorted_words, usable_words

log = logging.getLogger("arty-voice")

DEFAULT_CACHE = "/var/lib/arty-voice/wake-words.json"
REFRESH_SECONDS = 60
RETRY_BACKOFF_SECONDS = (30, 120, 300)
FETCH_TIMEOUT_SECONDS = 10
FILE_MODE = 0o600

Fetch = Callable[[int | None], Awaitable[dict]]


def cache_path_from(environment) -> Path:
    return Path(environment.get("WAKE_WORDS_CACHE", DEFAULT_CACHE))


def usable_list(raw) -> list[str] | None:
    if not isinstance(raw, list):
        return None
    return usable_words(raw) or None


def usable_version(raw) -> int | None:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return None
    return raw


def read_cache(path: Path) -> tuple[list[str], int] | None:
    try:
        saved = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        log.warning("ignoring the saved wake words in %s: %s", path, error)
        return None
    if not isinstance(saved, dict):
        return None
    words, version = usable_list(saved.get("words")), usable_version(saved.get("version"))
    if words is None or version is None:
        return None
    return words, version


def write_cache(path: Path, words: list[str], version: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, staged = tempfile.mkstemp(dir=path.parent, prefix=".wake-words.")
    try:
        with os.fdopen(handle, "w") as staged_file:
            json.dump({"words": words, "version": version}, staged_file)
        os.chmod(staged, FILE_MODE)
        os.replace(staged, path)
    except BaseException:
        Path(staged).unlink(missing_ok=True)
        raise


class WakeList:

    def __init__(self, fetch: Fetch | None, cache_path: Path, clock: Callable[[], float] = time.monotonic,
                 refresh_seconds: float = REFRESH_SECONDS):
        self.fetch = fetch
        self.cache_path = cache_path
        self.clock = clock
        self.refresh_seconds = refresh_seconds
        self.rules: WakeRules = DEFAULT_RULES
        self.version: int | None = None
        self.failures = 0
        cached = read_cache(cache_path)
        if cached is not None:
            self.rules, self.version = wake_rules(cached[0]), cached[1]

    async def refresh(self) -> bool:
        if self.fetch is None:
            return False
        try:
            answer = await self.fetch(self.version)
        except Exception as error:
            return self.note_failure(f"couldn't refresh the wake words: {type(error).__name__}")
        if isinstance(answer, dict) and answer.get("changed") is False and answer.get("version") == self.version:
            return self.note_success()
        words = self.usable_answer_words(answer.get("words")) if isinstance(answer, dict) else None
        version = usable_version(answer.get("version")) if isinstance(answer, dict) else None
        if words is None or version is None:
            return self.note_failure("the brain sent wake words that can't be used; keeping the last good list")
        self.rules, self.version = wake_rules(words), version
        self.save_cache(words, version)
        log.info("wake words are now %s (version %d)", ", ".join(self.rules.words), version)
        return self.note_success()

    @staticmethod
    def usable_answer_words(raw) -> list[str] | None:
        if not isinstance(raw, list):
            return None
        words, problems = sorted_words(raw)
        for problem in problems:
            log.warning("dropped a wake word the brain sent: %s", problem)
        return words or None

    def save_cache(self, words: list[str], version: int) -> None:
        try:
            write_cache(self.cache_path, words, version)
        except OSError as error:
            log.warning("couldn't save the wake words to %s: %s", self.cache_path, error)

    def note_success(self) -> bool:
        if self.failures:
            log.info("wake words are reachable again")
        self.failures = 0
        return True

    def note_failure(self, message: str) -> bool:
        if not self.failures:
            log.warning(message)
        self.failures += 1
        return False

    def wait_seconds(self) -> float:
        if not self.failures:
            return self.refresh_seconds
        return RETRY_BACKOFF_SECONDS[min(self.failures, len(RETRY_BACKOFF_SECONDS)) - 1]

    async def keep_fresh(self, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        while self.fetch is not None:
            await self.refresh()
            await sleep(self.wait_seconds())


def brain_wake_fetch(http, brain_url: str, brain_key: str) -> Fetch:
    import aiohttp

    async def fetch(since: int | None) -> dict:
        timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT_SECONDS)
        params = {} if since is None else {"since": str(since)}
        async with http.get(f"{brain_url}/wake-words", params=params, headers={"Authorization": f"Bearer {brain_key}"},
                            timeout=timeout) as response:
            if response.status != 200:
                raise ValueError(f"brain said {response.status}")
            return await response.json(content_type=None)

    return fetch
