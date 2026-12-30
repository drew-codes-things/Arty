import json
import threading
import time

from process.config import write_private
from process.wake_word_rules import sorted_words, usable_words as rule_checked_words

DEFAULT_WORDS = ("Arty", "Artie", "Arti", "Ardy", "Hearty", "Harty")
REFRESH_SECONDS = 60
RETRY_BACKOFF_SECONDS = (30, 120, 300)
OK = 200
NEVER_SAVED = 0
OLD_EXAMPLE_WORDS = ("arty", "artie", "arti", "hearty")
BUILT_IN = "built-in"
CACHED = "cache"
SHARED = "brain"


class WakeWordsRefused(Exception):
    def __init__(self, status, answer):
        super().__init__(f"the brain refused the wake words ({status})")
        self.status = status
        self.answer = answer


def usable_words(raw):
    if not isinstance(raw, list):
        return None
    return rule_checked_words(raw) or None


def usable_answer_words(raw):
    if not isinstance(raw, list):
        return None
    words, problems = sorted_words(raw)
    for problem in problems:
        print(f"[wake] dropped a wake word the brain sent: {problem}", flush=True)
    return words or None


def legacy_to_copy(raw):
    words = usable_words(raw)
    if words is None or [word.casefold() for word in words] == list(OLD_EXAMPLE_WORDS):
        return None
    return words


def usable_version(raw):
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return None
    return raw


def read_cache(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        print(f"[wake] ignoring the saved wake words: {type(error).__name__}", flush=True)
        return None
    if not isinstance(saved, dict):
        return None
    words, version = usable_words(saved.get("words")), usable_version(saved.get("version"))
    if words is None or version is None:
        return None
    return words, version


class SharedWakeWords:
    def __init__(self, fetch, save, cache_path, clock=time.monotonic, refresh_seconds=REFRESH_SECONDS, start=None,
                 legacy_words=None):
        self.fetch = fetch
        self.send = save
        self.cache_path = cache_path
        self.clock = clock
        self.refresh_seconds = refresh_seconds
        self.start = start or self._start_thread
        self.lock = threading.Lock()
        self.busy = False
        self.next_try = 0.0
        self.failures = 0
        self.saves_started = 0
        self.saves_in_flight = 0
        self.current, self.version, self.source = list(DEFAULT_WORDS), None, BUILT_IN
        self.legacy = None
        cached = read_cache(cache_path)
        if cached is not None:
            self.current, self.version, self.source = cached[0], cached[1], CACHED
        elif legacy_words:
            self.legacy = legacy_to_copy(legacy_words)

    @staticmethod
    def _start_thread(work):
        threading.Thread(target=work, daemon=True).start()

    def due(self):
        return self.fetch is not None and not self.busy and self.clock() >= self.next_try

    def words(self):
        with self.lock:
            starting = self.due()
            self.busy = self.busy or starting
        if starting:
            self.start(self.refresh)
        with self.lock:
            return list(self.current)

    def state(self):
        with self.lock:
            return {"words": list(self.current), "version": self.version, "source": self.source}

    def checked_state(self):
        with self.lock:
            checking = self.fetch is not None and not self.busy
            self.busy = self.busy or checking
        if checking:
            self.refresh()
        return self.state()

    def refresh(self):
        try:
            return self._refresh()
        finally:
            with self.lock:
                self.busy = False

    def _refresh(self):
        with self.lock:
            saves_before = self._save_marks()
        try:
            status, answer = self.fetch(self.version)
        except Exception as error:
            return self._note_failure(f"couldn't refresh the wake words: {type(error).__name__}")
        if status != OK or not isinstance(answer, dict):
            return self._note_failure(f"the brain answered {status} for the wake words")
        if answer.get("changed") is False and answer.get("version") == self.version:
            return self._note_success()
        if not self._apply(answer, saves_before):
            return self._note_failure("the brain sent wake words that can't be used; keeping the last good list")
        self._copy_legacy(answer)
        return self._note_success()

    def _copy_legacy(self, answer):
        legacy, self.legacy = self.legacy, None
        if legacy is None:
            return
        if answer.get("version") != NEVER_SAVED:
            print("[wake] the shared wake word list is already set, so wake.words in arty_config.yaml is no longer read",
                  flush=True)
            return
        try:
            self.save(legacy, NEVER_SAVED)
        except Exception as error:
            print(f"[wake] couldn't copy wake.words from arty_config.yaml to the shared list: {type(error).__name__}",
                  flush=True)
            return
        print(f"[wake] copied wake.words from arty_config.yaml to the shared list: {', '.join(legacy)}", flush=True)

    def _save_marks(self):
        return self.saves_started, self.saves_in_flight > 0

    def _saved_since(self, marks):
        started_before, saving_before = marks
        return saving_before or self.saves_started != started_before

    def save(self, words, version):
        with self.lock:
            self.saves_started += 1
            self.saves_in_flight += 1
        try:
            status, answer = self.send(words, version)
            if status != OK or not isinstance(answer, dict) or not self._apply(answer):
                raise WakeWordsRefused(status, answer)
        finally:
            with self.lock:
                self.saves_in_flight -= 1
        return self.state()

    def _apply(self, answer, saves_before=None):
        words, version = usable_answer_words(answer.get("words")), usable_version(answer.get("version"))
        if words is None or version is None:
            return False
        with self.lock:
            saved_meanwhile = saves_before is not None and self._saved_since(saves_before)
            if saved_meanwhile and self.version is not None and version < self.version:
                return True
            self.current, self.version, self.source = words, version, SHARED
        self._save_cache(words, version)
        return True

    def _save_cache(self, words, version):
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            write_private(self.cache_path, json.dumps({"words": words, "version": version}))
        except OSError as error:
            print(f"[wake] couldn't save the wake words: {type(error).__name__}", flush=True)

    def _note_success(self):
        with self.lock:
            if self.failures:
                print("[wake] wake words are reachable again", flush=True)
            self.failures = 0
            self.source = SHARED
            self.next_try = self.clock() + self.refresh_seconds
        return True

    def _note_failure(self, message):
        with self.lock:
            self.failures += 1
            if self.failures == 1:
                print(f"[wake] {message}", flush=True)
            self.next_try = self.clock() + RETRY_BACKOFF_SECONDS[min(self.failures, len(RETRY_BACKOFF_SECONDS)) - 1]
        return False
