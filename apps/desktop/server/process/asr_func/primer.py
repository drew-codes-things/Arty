import threading
import time

PRIMER_MAX_CHARS = 600
MAX_WORDS = 60
REFRESH_SECONDS = 15 * 60
RETRY_BACKOFF_SECONDS = (60, 300, 900)


def clean_words(raw):
    if not isinstance(raw, list):
        return []
    seen, words = set(), []
    for item in raw:
        word = " ".join(str(item).split())
        if word and word.lower() not in seen:
            seen.add(word.lower())
            words.append(word)
    return words[:MAX_WORDS]


def compose_primer(words, fixed, max_chars=PRIMER_MAX_CHARS):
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
    def __init__(self, fetch=None, clock=time.monotonic, refresh_seconds=REFRESH_SECONDS, start=None):
        self.fetch = fetch
        self.clock = clock
        self.refresh_seconds = refresh_seconds
        self.start = start or self._start_thread
        self.words = []
        self.next_try = 0.0
        self.busy = False
        self.failures = 0
        self.lock = threading.Lock()

    @staticmethod
    def _start_thread(work):
        threading.Thread(target=work, daemon=True).start()

    def due(self):
        return self.fetch is not None and not self.busy and self.clock() >= self.next_try

    def prompt(self, fixed=None):
        with self.lock:
            starting = self.due()
            self.busy = self.busy or starting
            words = list(self.words)
        if starting:
            self.start(self.refresh)
        return compose_primer(words, fixed)

    def note_failure(self, error):
        self.failures += 1
        if self.failures == 1:
            print(f"[asr] couldn't refresh the hearing words: {type(error).__name__}", flush=True)
        step = RETRY_BACKOFF_SECONDS[min(self.failures, len(RETRY_BACKOFF_SECONDS)) - 1]
        return min(step, self.refresh_seconds)

    def note_success(self, count):
        if self.failures:
            print("[asr] hearing words are back", flush=True)
        self.failures = 0
        print(f"[asr] hearing words refreshed ({count} names)", flush=True)

    def refresh(self):
        try:
            words = clean_words(self.fetch())
        except Exception as error:
            words = None
            delay = self.note_failure(error)
        else:
            delay = self.refresh_seconds
            self.note_success(len(words))
        with self.lock:
            if words is not None:
                self.words = words
            self.next_try = self.clock() + delay
            self.busy = False
