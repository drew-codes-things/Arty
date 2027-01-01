import importlib
import io
import re
import threading
import wave
from dataclasses import dataclass
from types import ModuleType
from typing import Callable

from prosody import sentence_prosody, split_sentences

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
WHOLE_SENTENCE = re.compile(r"[^\d\s.!?\u2026][.!?\u2026]+['\")\]]*\s*\Z")
SPAN_MARKS = ("```", "*")
BRACKETS = ("()", "[]")
MIN_SPOKEN_CHARS = 60
FIRST_SPOKEN_CHARS = 12
LONGEST_UNFINISHED_CHARS = 140
CLAUSE_END = re.compile(r"[,;:](?=\s)")
WORDS_PER_SECOND = 2.5
CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
BARE_URL = re.compile(r"https?://\S+")
LIST_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.MULTILINE)
MARKUP = re.compile(r"[*_#`>|~]")
EMOJI = re.compile(r"[\U0001F000-\U0001FFFF☀-➿️]")
NOT_FOR_ME = "(not for me)"
OFF_VALUES = ("off", "0", "false", "no")
PCM_SAMPLE_BYTES = 2
PIPER_PACKAGE = "piper_tts"
PIPER_PACKAGE_BEFORE_1_9 = "piper"


def plain_speech(text: str) -> str:
    text = CODE_BLOCK.sub(" I've put the code in a chat instead. ", text)
    text = MARKDOWN_LINK.sub(r"\1", text)
    text = BARE_URL.sub("a link", text)
    text = LIST_MARKER.sub("", text)
    text = MARKUP.sub("", text)
    text = EMOJI.sub("", text)
    return " ".join(text.split())


def might_be_ignored(answer: str) -> bool:
    return NOT_FOR_ME.startswith(answer.strip())


def is_a_whole_sentence(text: str) -> bool:
    if any(text.count(mark) % 2 for mark in SPAN_MARKS) or any(text.count(opens) > text.count(closes) for opens, closes in BRACKETS):
        return False
    is_a_draft_to_copy = text.strip().rpartition("\n")[2].lstrip().startswith(">")
    return bool(WHOLE_SENTENCE.search(text)) and not is_a_draft_to_copy


class SentenceBuffer:

    def __init__(self):
        self.text = ""
        self.handed_out = False

    def add(self, delta: str) -> list[str]:
        self.text += delta
        parts = SENTENCE_END.split(self.text)
        complete, self.text = parts[:-1], parts[-1]
        chunks = self._group(complete)
        chunks += self._break_long_unfinished_sentence(chunks)
        chunks += self._whole_first_sentence(chunks)
        self.handed_out = self.handed_out or bool(chunks)
        return chunks

    def flush(self) -> list[str]:
        remaining, self.text = self.text.strip(), ""
        self.handed_out = self.handed_out or bool(remaining)
        return [remaining] if remaining else []

    def _enough_to_speak(self, text: str, already: list[str]) -> bool:
        first = not self.handed_out and not already
        return len(text) >= (FIRST_SPOKEN_CHARS if first else MIN_SPOKEN_CHARS)

    def _group(self, sentences: list[str]) -> list[str]:
        chunks, current = [], ""
        for sentence in sentences:
            current = f"{current} {sentence}".strip()
            if self._enough_to_speak(current, chunks):
                chunks.append(current)
                current = ""
        if current:
            self.text = f"{current} {self.text}"
        return chunks

    def _whole_first_sentence(self, already: list[str]) -> list[str]:
        sentence = self.text.strip()
        if self.handed_out or already or not self._enough_to_speak(sentence, already) or not is_a_whole_sentence(sentence):
            return []
        self.text = ""
        return [sentence]

    def _break_long_unfinished_sentence(self, already: list[str]) -> list[str]:
        if already or len(self.text) < LONGEST_UNFINISHED_CHARS:
            return []
        breaks = [m.end() for m in CLAUSE_END.finditer(self.text) if m.end() >= FIRST_SPOKEN_CHARS]
        if not breaks:
            return []
        spoken, self.text = self.text[:breaks[-1]].strip(), self.text[breaks[-1]:].lstrip()
        return [spoken]


def wav_seconds(wav: bytes, words: str) -> float:
    try:
        with wave.open(io.BytesIO(wav)) as reader:
            return reader.getnframes() / reader.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        return len(words.split()) / WORDS_PER_SECOND


def words_heard(words: str, share: float) -> str:
    spoken = words.split()
    return " ".join(spoken[:int(len(spoken) * min(1.0, max(0.0, share)))])


class SpokenTurn:

    def __init__(self):
        self.said: list[str] = []
        self.current: tuple[str, float, float] | None = None

    def begin(self, words: str, seconds: float, now: float) -> None:
        self.current = (words, now, max(seconds, 0.01))

    def end(self) -> None:
        if self.current:
            self.said.append(self.current[0])
        self.current = None

    def last_begun(self) -> str:
        return self.current[0] if self.current else "".join(self.said[-1:])

    def heard(self, now: float, latency: float = 0.0) -> str:
        partial = ""
        if self.current:
            words, began, seconds = self.current
            partial = words_heard(words, (now - began - latency) / seconds)
        return " ".join(part for part in (*self.said, partial) if part)

    def position(self, now: float, latency: float = 0.0) -> "SpokenPosition":
        return SpokenPosition.of(self.heard(now, latency))


@dataclass(frozen=True)
class SpokenPosition:
    text: str
    words: int
    characters: int

    @classmethod
    def of(cls, text: str) -> "SpokenPosition":
        return cls(text, len(text.split()), len(text))


def expressive_setting(environment) -> bool:
    return environment.get("EXPRESSIVE_VOICE", "on").strip().lower() not in OFF_VALUES


def sentence_plan(text: str, expressive: bool) -> list[tuple[str, float]]:
    if not expressive:
        return [(text, 1.0)]
    sentences = split_sentences(text) or [text]
    return [(sentence, sentence_prosody(sentence).speed) for sentence in sentences]


def piper_package() -> ModuleType:
    try:
        return importlib.import_module(PIPER_PACKAGE)
    except ModuleNotFoundError as missing:
        if missing.name != PIPER_PACKAGE:
            raise
        return importlib.import_module(PIPER_PACKAGE_BEFORE_1_9)


def one_at_a_time(work: Callable) -> Callable:
    lock = threading.Lock()

    def locked(*details, **named):
        with lock:
            return work(*details, **named)

    return locked


class Voice:

    def __init__(self, model_path: str, expressive: bool = True):
        piper = piper_package()
        self.voice = piper.PiperVoice.load(model_path)
        if make_phonemes := getattr(self.voice, "phonemize", None):
            self.voice.phonemize = one_at_a_time(make_phonemes)
        self.make_config = piper.SynthesisConfig
        self.expressive = expressive

    def wav(self, text: str) -> bytes:
        buffer = io.BytesIO()
        base_length = getattr(self.voice.config, "length_scale", 1.0) or 1.0
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(PCM_SAMPLE_BYTES)
            writer.setframerate(self.voice.config.sample_rate)
            for sentence, speed in sentence_plan(text, self.expressive):
                config = self.make_config(length_scale=base_length / speed)
                self.voice.synthesize_wav(sentence, writer, syn_config=config, set_wav_format=False)
        return buffer.getvalue()
