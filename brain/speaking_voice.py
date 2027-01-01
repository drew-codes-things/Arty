import collections
import functools
import io
import json
import logging
import os
import re
import socket
import threading
import time
import unicodedata
import wave
from typing import NamedTuple

import answer_voice
import help_lines
import voice_choice
from api_support import ApiError

SEGMENTS = ["v1", "speech"]
ADDRESS_ENV = "ARTY_SPEECH_ADDRESS"
MAX_SENTENCE_CHARS = 500
MAX_AUDIO_BYTES = 4 * 1024 * 1024
MAX_HEADER_BYTES = 64 * 1024
MAX_EVENT_DATA_BYTES = 64 * 1024
MAX_EVENTS = 4096
SENTENCES_PER_MINUTE = 90
MINUTE_SECONDS = 60.0
CALL_SECONDS = 12.0
FIRST_SOUND_SECONDS = 5.0
LATER_SOUND_SECONDS = 7.0
SHORT_CHARS = 80
HANG_UP_CHECK_SECONDS = 0.25
LOOK_SECONDS = 2.0
CHARS_A_SECOND_BY_PIPER = 50
LANGUAGES_KEPT_SECONDS = 10.0
WYOMING_VERSION = "1.0.0"
AUDIO_CHUNK = "audio-chunk"
VOICE_NAME_START = "arty-"
PLAIN = "piper"
GET_READY = "get-ready"
VOICE_HEADER = "X-Arty-Voice"
SAMPLE_WIDTH = 2
LOWEST_RATE = 8000
HIGHEST_RATE = 48000
MOST_CHANNELS = 2
CONTENT_TYPE = "audio/wav"
AUDIO_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
NOT_SET_UP = "no speaking voice is set up on this Arty"
NOT_ANSWERING = "Arty's speaking voice is not answering just now"
TOO_MANY = f"Arty's voice can speak at most {SENTENCES_PER_MINUTE} sentences a minute, so try again shortly"
OTHER_LANGUAGE = "Arty's voice does not speak this language"
NEEDS_TEXT = "text must be a sentence to speak"
TOO_LONG = f"one sentence to speak can be at most {MAX_SENTENCE_CHARS} characters"
MOSTLY = 0.5
MIN_WORD_SCORE = 2
SCRIPTS_REMEMBERED = 4096
MAYBE_NOT_LATIN = re.compile(r"[^\x00-\u024f]|[\u00aa\u00b5\u00ba]")
WORD = re.compile(r"[^\W\d_]+")
SCRIPT_LANGUAGES = {
    "CYRILLIC": frozenset({"ru", "uk", "bg", "sr", "mk", "be", "kk"}),
    "GREEK": frozenset({"el"}),
    "ARABIC": frozenset({"ar", "fa", "ur"}),
    "HEBREW": frozenset({"he"}),
    "CJK": frozenset({"zh", "ja"}),
    "HIRAGANA": frozenset({"ja"}),
    "KATAKANA": frozenset({"ja"}),
    "HANGUL": frozenset({"ko"}),
    "DEVANAGARI": frozenset({"hi", "mr", "ne"}),
    "BENGALI": frozenset({"bn"}),
    "TAMIL": frozenset({"ta"}),
    "THAI": frozenset({"th"}),
    "GEORGIAN": frozenset({"ka"}),
    "ARMENIAN": frozenset({"hy"}),
}
UNKNOWN_SCRIPT = frozenset({"und"})
LATIN = "LATIN"
LATIN_WORDS = {
    "en": frozenset("the and is are you it to of that this with for what have not be my your we can will in on was were he "
                    "she they me but or from our us them their there here these those".split()),
    "fr": frozenset("je tu nous vous est sont les des une que qui pas avec dans mais très cette elle ils oui merci bonjour "
                    "suis êtes".split()),
    "es": frozenset("el los las una que por para con pero muy está están soy eres sí gracias hola del también porque "
                    "cuando yo".split()),
    "de": frozenset("ich du wir ihr der das den dem ein eine einen nicht und ist sind mit auf für aber auch sehr danke "
                    "bitte wie".split()),
    "it": frozenset("il lo gli che non per con sono è sei ciao grazie molto anche perché della degli".split()),
    "pt": frozenset("um uma que não por para com mas muito são você obrigado olá também dos das em".split()),
    "nl": frozenset("ik jij wij het een niet en maar ook zijn met voor dat deze dit hoe dank bedankt hallo".split()),
}


LANGUAGES_OF_WORD = {word: [language for language, listed in LATIN_WORDS.items() if word in listed] for word in frozenset().union(*LATIN_WORDS.values())}


log = logging.getLogger("brain")


class VoiceError(Exception):
    pass


class Described(NamedTuple):
    languages: list[str]
    choices: list[str]


class Spoken(bytes):
    voice = PLAIN
    has_a_choice = False


def is_route(segments: list[str]) -> bool:
    return segments == SEGMENTS


def configured_address() -> tuple[str, int] | None:
    raw = os.environ.get(ADDRESS_ENV, "").strip()
    host, _, port = raw.rpartition(":")
    if not host or not port.isdigit():
        return None
    return host.strip("[]"), int(port)


@functools.lru_cache(maxsize=SCRIPTS_REMEMBERED)
def script_of(character: str) -> str:
    return unicodedata.name(character, "").split(" ", 1)[0]


def script_languages(text: str) -> frozenset | None:
    if not MAYBE_NOT_LATIN.search(text):
        return None
    letters = [character for character in text if character.isalpha()]
    if not letters:
        return None
    scripts = collections.Counter(script_of(character) for character in letters)
    script, count = scripts.most_common(1)[0]
    if script == LATIN or count < MOSTLY * len(letters):
        return None
    return SCRIPT_LANGUAGES.get(script, UNKNOWN_SCRIPT)


def word_languages(text: str) -> frozenset:
    words = [word.casefold() for word in WORD.findall(text)]
    scores = collections.Counter(language for word in words for language in LANGUAGES_OF_WORD.get(word, ()))
    best = max(scores.values(), default=0)
    if best == 0:
        return frozenset()
    leaders = frozenset(language for language, score in scores.items() if score == best)
    if "en" in leaders:
        return leaders
    if best < MIN_WORD_SCORE or switches_to_english(words, leaders):
        return frozenset()
    return leaders


def switches_to_english(words: list[str], leaders: frozenset) -> bool:
    foreign = frozenset().union(*(LATIN_WORDS[language] for language in leaders))
    last_foreign = max(index for index, word in enumerate(words) if word in foreign)
    return any(word in LATIN_WORDS["en"] for word in words[last_foreign + 1:])


def guessed_languages(text: str) -> frozenset:
    by_script = script_languages(text)
    return by_script if by_script is not None else word_languages(text)


def primary_language(code: str) -> str:
    return re.split(r"[-_]", code.strip().casefold(), maxsplit=1)[0]


def voice_speaks(text: str, languages) -> bool:
    spoken = frozenset(primary_language(code) for code in languages if isinstance(code, str) and code.strip())
    guessed = guessed_languages(text)
    if not spoken or not guessed:
        return True
    return bool(guessed & spoken)


def encode_event(kind: str, data: dict | None = None) -> bytes:
    body = json.dumps(data).encode() if data else b""
    header = {"type": kind, "version": WYOMING_VERSION, "data_length": len(body), "payload_length": 0}
    return json.dumps(header).encode() + b"\n" + body


def whole_length(value) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise VoiceError(f"the voice sent a length that is not a whole number: {value!r}")
    return value


class EventReader:
    def __init__(self, stream):
        self.stream = stream

    def exactly(self, size: int) -> bytes:
        data = self.stream.read(size)
        if len(data) != size:
            raise VoiceError("the voice hung up part way through an event")
        return data

    def next(self, payload_room: int) -> tuple[str, dict, bytes]:
        line = self.stream.readline(MAX_HEADER_BYTES + 1)
        if not line:
            raise VoiceError("the voice hung up before it finished")
        if len(line) > MAX_HEADER_BYTES or not line.endswith(b"\n"):
            raise VoiceError("the voice sent an event header that is too long")
        header = json.loads(line)
        if not isinstance(header, dict):
            raise VoiceError("the voice sent an event header that is not a JSON object")
        data = header.get("data") if isinstance(header.get("data"), dict) else {}
        data_length = whole_length(header.get("data_length"))
        payload_length = whole_length(header.get("payload_length"))
        if data_length > MAX_EVENT_DATA_BYTES:
            raise VoiceError("the voice sent event data that is too large")
        kind = str(header.get("type", ""))
        if payload_length > (payload_room if kind == AUDIO_CHUNK else 0):
            raise VoiceError("the voice sent more audio than one sentence may have")
        if data_length:
            extra = json.loads(self.exactly(data_length))
            if isinstance(extra, dict):
                data = {**data, **extra}
        payload = self.exactly(payload_length) if payload_length else b""
        return kind, data, payload


def checked_format(data: dict) -> tuple[int, int, int]:
    rate, width, channels = data.get("rate"), data.get("width"), data.get("channels")
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in (rate, width, channels)):
        raise VoiceError("the voice did not say what audio it sends")
    if not LOWEST_RATE <= rate <= HIGHEST_RATE or width != SAMPLE_WIDTH or not 1 <= channels <= MOST_CHANNELS:
        raise VoiceError(f"the voice sent audio this route does not pass on: {rate} Hz, {width * 8}-bit, {channels} channels")
    return rate, width, channels


def as_wav(pcm: bytes, rate: int, width: int, channels: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(pcm)
    return buffer.getvalue()


def hang_up(connection) -> None:
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        return


def hang_up_when_gone(connection: socket.socket, is_over: threading.Event, is_gone) -> None:
    while not is_over.wait(HANG_UP_CHECK_SECONDS):
        if is_gone():
            return hang_up(connection)


class VoiceLink:
    def __init__(self, address: tuple[str, int], seconds: float | None = None, connect=socket.create_connection,
                 clock=time.monotonic):
        self.address = address
        self.seconds = CALL_SECONDS if seconds is None else seconds
        self.connect = connect
        self.clock = clock
        self.deadline = clock() + self.seconds
        self.is_gone = None

    def exchange(self, request: bytes, handle):
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise VoiceError(f"the voice took longer than {self.seconds:g} seconds")
        try:
            with self.connect(self.address, timeout=remaining) as connection:
                watchdog = threading.Timer(remaining, hang_up, (connection,))
                watchdog.daemon = True
                watchdog.start()
                is_over = threading.Event()
                if self.is_gone:
                    threading.Thread(target=hang_up_when_gone, args=(connection, is_over, self.is_gone), daemon=True).start()
                try:
                    connection.sendall(request)
                    with connection.makefile("rb") as stream:
                        return handle(EventReader(stream))
                finally:
                    watchdog.cancel()
                    is_over.set()
        except (OSError, ValueError, VoiceError) as error:
            if self.clock() >= self.deadline:
                raise VoiceError(f"the voice took longer than {self.seconds:g} seconds") from None
            raise VoiceError(str(error) or type(error).__name__) from None

    def described(self) -> Described:
        return self.exchange(encode_event("describe"), read_description)

    def wav(self, text: str, voice: str = "", **more) -> Spoken:
        named = {"voice": {"name": f"{VOICE_NAME_START}{voice}"}} if voice else {}
        return self.exchange(encode_event("synthesize", {"text": text, **named, **more}), read_spoken_audio)

    def get_ready(self) -> None:
        self.exchange(encode_event(GET_READY), lambda reader: None)


def read_description(reader: EventReader) -> Described:
    for _ in range(MAX_EVENTS):
        kind, data, _ = reader.next(0)
        if kind == "info":
            return Described(info_languages(data), info_choices(data))
    raise VoiceError("the voice never described itself")


def listed(container, key: str) -> list:
    value = container.get(key) if isinstance(container, dict) else None
    return value if isinstance(value, list) else []


def info_voices(info: dict) -> list:
    return [voice for program in listed(info, "tts") for voice in listed(program, "voices")]


def info_languages(info: dict) -> list[str]:
    return [code for voice in info_voices(info) for code in listed(voice, "languages") if isinstance(code, str)]


def info_choices(info: dict) -> list[str]:
    names = {str(voice.get("name")) for voice in info_voices(info) if isinstance(voice, dict)}
    return [voice for voice in voice_choice.VOICES if f"{VOICE_NAME_START}{voice}" in names]


def voice_that_spoke(data: dict) -> str:
    voice = data.get("voice")
    name = str(voice.get("name") or "") if isinstance(voice, dict) else ""
    return name.removeprefix(VOICE_NAME_START) or PLAIN


def read_spoken_audio(reader: EventReader) -> Spoken:
    audio_format, pcm = None, bytearray()
    for _ in range(MAX_EVENTS):
        kind, data, payload = reader.next(MAX_AUDIO_BYTES - len(pcm))
        if kind == "error":
            raise VoiceError(str(data.get("text") or "the voice could not speak that"))
        if kind == "audio-start":
            audio_format = checked_format(data)
        elif kind == AUDIO_CHUNK:
            audio_format = audio_format or checked_format(data)
            pcm.extend(payload)
        elif kind == "audio-stop":
            if audio_format is None or not pcm:
                raise VoiceError("the voice sent no audio")
            spoken = Spoken(as_wav(bytes(pcm), *audio_format))
            spoken.voice = voice_that_spoke(data)
            return spoken
    raise VoiceError("the voice never finished the sentence")


class SentencePacing:
    def __init__(self, most: int = SENTENCES_PER_MINUTE, seconds: float = MINUTE_SECONDS, clock=time.monotonic):
        self.most = most
        self.seconds = seconds
        self.clock = clock
        self.times: collections.deque = collections.deque()
        self.lock = threading.Lock()

    def take(self) -> bool:
        with self.lock:
            now = self.clock()
            while self.times and now - self.times[0] >= self.seconds:
                self.times.popleft()
            if len(self.times) >= self.most:
                return False
            self.times.append(now)
            return True


class KnownVoices:
    def __init__(self, kept_seconds: float = LANGUAGES_KEPT_SECONDS, clock=time.monotonic):
        self.kept_seconds = kept_seconds
        self.clock = clock
        self.lock = threading.Lock()
        self.cached: tuple[tuple[str, int], float, Described] | None = None

    def last_heard_of(self, address: tuple[str, int]) -> Described | None:
        cached = self.cached
        return cached[2] if cached and cached[0] == address else None

    def of(self, link: VoiceLink) -> Described:
        with self.lock:
            cached = self.cached
            if cached and cached[0] == link.address and self.clock() - cached[1] < self.kept_seconds:
                return cached[2]
        described = link.described()
        with self.lock:
            self.cached = (link.address, self.clock(), described)
        return described


pacing = SentencePacing()
known_voices = KnownVoices()


def sentence_from(request) -> str:
    text = request.get("text") if isinstance(request, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ApiError(400, NEEDS_TEXT)
    text = text.strip()
    if len(text) > MAX_SENTENCE_CHARS:
        raise ApiError(400, TOO_LONG)
    return text


def choices_offered() -> list[str]:
    if (address := configured_address()) is None:
        return []
    try:
        return known_voices.of(VoiceLink(address, LOOK_SECONDS)).choices
    except VoiceError as error:
        log.info("couldn't ask the speaking voice for its choices: %s", error)
        return []


def get_ready() -> None:
    if (address := configured_address()) is not None:
        threading.Thread(target=get_the_engine_ready, args=(address,), name=GET_READY, daemon=True).start()


def get_the_engine_ready(address: tuple[str, int]) -> None:
    try:
        link = VoiceLink(address, LOOK_SECONDS)
        if known_voices.of(link).choices:
            link.get_ready()
    except VoiceError as error:
        log.info("couldn't get the speaking voice ready: %s", error)


def seconds_to_say(text: str, goes_on: bool = False) -> float:
    more = max(0, len(text) - SHORT_CHARS) / CHARS_A_SECOND_BY_PIPER
    return (LATER_SOUND_SECONDS if goes_on else FIRST_SOUND_SECONDS) + more


def in_one_voice(address: tuple[str, int], make_link, words: str, voice: str, answer: answer_voice.Answer) -> Spoken:
    with answer.one_at_a_time:
        link = make_link(address, seconds_to_say(words, answer.has_begun))
        spoken = link.wav(words, PLAIN if answer.is_plain else voice, goes_on=answer.has_begun)
        answer.settle(spoken.voice == PLAIN)
        spoken.has_a_choice = True
        return spoken


def help_at_once(address: tuple[str, int], make_link, words: str, answer: answer_voice.Answer) -> Spoken:
    answer.settle(is_plain=True)
    spoken = make_link(address, seconds_to_say(words)).wav(words, PLAIN, is_help=True)
    spoken.has_a_choice = True
    return spoken


def speak(request, make_link=VoiceLink, worded=str, caller: str = "", voice_wanted=lambda: voice_choice.DEFAULT,
          is_gone=None) -> Spoken:
    def link_for(address, seconds):
        link = make_link(address, seconds)
        link.is_gone = is_gone
        return link

    text = sentence_from(request)
    address = configured_address()
    if address is None:
        raise ApiError(501, NOT_SET_UP)
    last_heard = known_voices.last_heard_of(address)
    is_help = help_lines.lines.has(text) and (last_heard is None or voice_speaks(text, last_heard.languages))
    if not is_help and not pacing.take():
        raise ApiError(429, TOO_MANY)
    try:
        if is_help:
            return help_at_once(address, link_for, worded(text), answer_voice.answers.of(caller, request.get("answer")))
        described = known_voices.of(link_for(address, LOOK_SECONDS))
        if not voice_speaks(text, described.languages):
            raise ApiError(422, OTHER_LANGUAGE)
        if not described.choices:
            return link_for(address, seconds_to_say(text)).wav(worded(text))
        return in_one_voice(address, link_for, worded(text), voice_wanted(), answer_voice.answers.of(caller, request.get("answer")))
    except VoiceError as error:
        raise ApiError(502, NOT_ANSWERING) from error
