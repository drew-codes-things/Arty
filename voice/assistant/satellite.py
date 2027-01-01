import asyncio
import io
import json
import logging
import os
import wave
from dataclasses import dataclass
from typing import AsyncIterator, Coroutine

import numpy

from chosen_voice import PIPER, AnswerVoice, known_voice
from kokoro_voice import VOICES
from listening import WHISPER_RATE
from piper_workers import has_a_help_number, said_by_piper
from speaking import plain_speech

SATELLITE_HOST = os.environ.get("SATELLITE_HOST", "0.0.0.0")
SATELLITE_PORT = int(os.environ.get("SATELLITE_PORT", "10300"))
MAX_HEADER_BYTES = 64 * 1024
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_LISTEN_SECONDS = 30
SAMPLE_WIDTH = 2
LOWEST_RATE = 8000
HIGHEST_RATE = 48000
MOST_CHANNELS = 2
MAX_SPEAK_CHARS = 12000
COMMAND_BEAM_SIZE = 2
WYOMING_VERSION = "1.0.0"
VOICE_NAME_START = "arty-"
GET_READY = "get-ready"
NO_SOUND = (bytes(SAMPLE_WIDTH * WHISPER_RATE // 10), WHISPER_RATE)
ABOUT = {"name": "Arty", "url": "https://github.com/drew-codes-things/Arty"}

log = logging.getLogger("arty-satellite")


class HungUp(Exception):
    pass


@dataclass(frozen=True)
class Wanted:
    voice: str = ""
    in_pieces: bool = False
    in_no_hurry: bool = False
    goes_on: bool = False
    is_help: bool = False


def parse_allow(text: str) -> set[str]:
    return {address.strip() for address in text.split(",") if address.strip()}


def voices_listed(has_a_choice: bool) -> list[dict]:
    names = ["arty", *(f"{VOICE_NAME_START}{name}" for name in VOICES)] if has_a_choice else ["arty"]
    return [{"name": name, "description": name.replace("-", " ").title()} for name in names]


def describe(has_a_choice: bool = False) -> dict:
    listed = {"attribution": ABOUT, "installed": True, "version": "1"}
    return {
        "asr": [{"name": "arty-whisper", "description": "Arty speech recognition (Faster-Whisper)", **listed,
                 "models": [{"name": "arty", "description": "Faster-Whisper", **listed, "languages": ["en"]}]}],
        "tts": [{"name": "arty-piper", "description": "Arty text to speech (Piper)", **listed,
                 "voices": [{**voice, **listed, "languages": ["en"]} for voice in voices_listed(has_a_choice)]}],
    }


def wanted_voice(data: dict) -> str:
    voice = data.get("voice")
    name = str(voice.get("name") or "").removeprefix(VOICE_NAME_START) if isinstance(voice, dict) else ""
    return PIPER if name == PIPER else known_voice(name)


def wanted_from(data: dict) -> Wanted:
    return Wanted(wanted_voice(data), *(data.get(name) is True for name in ("in_pieces", "in_no_hurry", "goes_on", "is_help")))


def encode_event(kind: str, data: dict | None = None, payload: bytes = b"") -> bytes:
    body = json.dumps(data).encode() if data else b""
    header = {"type": kind, "version": WYOMING_VERSION, "data_length": len(body), "payload_length": len(payload)}
    return json.dumps(header).encode() + b"\n" + body + payload


async def read_exactly(reader: asyncio.StreamReader, size: int) -> bytes:
    try:
        return await reader.readexactly(size)
    except asyncio.IncompleteReadError:
        raise HungUp() from None


async def read_header(reader: asyncio.StreamReader) -> bytes:
    try:
        line = await reader.readuntil(b"\n")
    except asyncio.IncompleteReadError as error:
        if not error.partial:
            raise HungUp() from None
        raise ValueError("the event header ended early") from None
    except asyncio.LimitOverrunError:
        raise ValueError("the event header is too long") from None
    if len(line) > MAX_HEADER_BYTES:
        raise ValueError("the event header is too long")
    return line


def object_from(value, what: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"the {what} isn't a JSON object")
    return dict(value)


def length_from(value) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"an event length isn't a whole number: {value!r}")
    return int(value)


async def read_event(reader: asyncio.StreamReader) -> tuple[str, dict, bytes]:
    header = json.loads(await read_header(reader))
    if not isinstance(header, dict):
        raise ValueError("the event header isn't a JSON object")
    data = object_from(header.get("data") or {}, "event data")
    data_length = length_from(header.get("data_length"))
    payload_length = length_from(header.get("payload_length"))
    if not (0 <= data_length <= MAX_BODY_BYTES and 0 <= payload_length <= MAX_BODY_BYTES):
        raise ValueError("the event is too large")
    if data_length:
        data.update(object_from(json.loads(await read_exactly(reader, data_length)), "event body"))
    payload = await read_exactly(reader, payload_length) if payload_length else b""
    return str(header.get("type", "")), data, payload


def to_whisper_pcm(pcm: bytes, rate: int, width: int, channels: int) -> bytes:
    if width != SAMPLE_WIDTH or not pcm or channels < 1:
        return b""
    frame_bytes = SAMPLE_WIDTH * channels
    samples = numpy.frombuffer(pcm[:len(pcm) - len(pcm) % frame_bytes], dtype="<i2").astype(numpy.float32)
    return at_rate(samples.reshape(-1, channels).mean(axis=1), rate, WHISPER_RATE)


def at_rate(mono: numpy.ndarray, rate: int, wanted_rate: int) -> bytes:
    if rate != wanted_rate and len(mono):
        wanted = int(len(mono) * wanted_rate / rate)
        mono = numpy.interp(numpy.linspace(0, len(mono) - 1, wanted), numpy.arange(len(mono)), mono)
    return mono.astype("<i2").tobytes()


def wav_to_pcm(wav_bytes: bytes) -> tuple[bytes, int]:
    with wave.open(io.BytesIO(wav_bytes)) as reader:
        if reader.getsampwidth() != SAMPLE_WIDTH:
            raise ValueError(f"the voice gave {reader.getsampwidth() * 8}-bit audio, not 16-bit")
        frames = reader.readframes(reader.getnframes())
        channels, rate = reader.getnchannels(), reader.getframerate()
    if channels > 1:
        samples = numpy.frombuffer(frames, dtype="<i2").reshape(-1, channels).mean(axis=1)
        frames = samples.astype("<i2").tobytes()
    return frames, rate


def with_rate(pcm: bytes, rate: int, wanted_rate: int) -> bytes:
    return pcm if rate == wanted_rate else at_rate(numpy.frombuffer(pcm, dtype="<i2"), rate, wanted_rate)


def whole_number(value, default: int) -> int:
    if value is None:
        return default
    not_whole = isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not value.is_integer())
    if not_whole:
        raise ValueError(f"the audio format isn't made of whole numbers: {value!r}")
    return int(value) or default


def checked_audio_format(data: dict, current: dict) -> dict:
    audio_format = {key: whole_number(data.get(key), value) for key, value in current.items()}
    if not LOWEST_RATE <= audio_format["rate"] <= HIGHEST_RATE:
        raise ValueError(f"the audio rate {audio_format['rate']} is outside {LOWEST_RATE} to {HIGHEST_RATE}")
    if audio_format["width"] != SAMPLE_WIDTH:
        raise ValueError(f"the audio is {audio_format['width'] * 8}-bit, only 16-bit is understood")
    if not 1 <= audio_format["channels"] <= MOST_CHANNELS:
        raise ValueError(f"the audio has {audio_format['channels']} channels, at most {MOST_CHANNELS} are understood")
    return audio_format


class Session:

    def __init__(self, senses, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, client: str,
                 voice_gate=None):
        self.senses = senses
        self.voice_gate = voice_gate
        self.reader = reader
        self.writer = writer
        self.client = client
        self.heard = bytearray()
        self.reading: asyncio.Future | None = None
        self.audio_format = {"rate": WHISPER_RATE, "width": SAMPLE_WIDTH, "channels": 1}

    async def send(self, kind: str, data: dict | None = None, payload: bytes = b"") -> None:
        self.writer.write(encode_event(kind, data, payload))
        await self.writer.drain()

    def listen_limit(self) -> int:
        return MAX_LISTEN_SECONDS * self.audio_format["rate"] * self.audio_format["width"] * self.audio_format["channels"]

    async def run(self) -> None:
        while True:
            kind, data, payload = await self.next_event()
            if kind == "describe":
                await self.send("info", describe(self.senses.chosen_voice is not None))
            elif kind in ("transcribe", "audio-start"):
                self.start_listening(kind, data)
            elif kind == "audio-chunk" and len(self.heard) + len(payload) <= self.listen_limit():
                self.heard.extend(payload)
            elif kind == "audio-stop":
                await self.transcribe()
            elif kind == "synthesize":
                await self.until_they_hang_up(self.speak(str(data.get("text") or ""), wanted_from(data)))
            elif kind == GET_READY and self.senses.chosen_voice:
                self.senses.chosen_voice.prepare()

    async def next_event(self) -> tuple[str, dict, bytes]:
        reading, self.reading = self.reading or asyncio.ensure_future(read_event(self.reader)), None
        return await reading

    async def until_they_hang_up(self, work: Coroutine) -> None:
        self.reading = asyncio.ensure_future(read_event(self.reader))
        working = asyncio.ensure_future(work)
        try:
            await asyncio.wait({self.reading, working}, return_when=asyncio.FIRST_COMPLETED)
            if not working.done() and isinstance(self.reading.exception(), (HungUp, ConnectionError)):
                raise HungUp()
            await working
        finally:
            working.cancel()
            await asyncio.wait({working})

    def close(self) -> None:
        if self.reading:
            self.reading.cancel()

    def start_listening(self, kind: str, data: dict) -> None:
        if kind == "audio-start":
            self.audio_format = checked_audio_format(data, self.audio_format)
        self.heard.clear()

    async def transcribe(self) -> None:
        audio = to_whisper_pcm(bytes(self.heard), **self.audio_format)
        self.heard.clear()
        try:
            text = await asyncio.to_thread(self.senses.transcribe, self.senses.command_model, audio, COMMAND_BEAM_SIZE)
        except Exception as error:
            log.error("transcribing for %s failed: %s", self.client, error)
            await self.send("error", {"text": "Arty couldn't transcribe that audio."})
            return
        if self.voice_gate is not None:
            text = await self.voice_gate.words_to_pass_on(audio, text, self.client)
        log.info("satellite %s heard something (%d chars)", self.client, len(text))
        await self.send("transcript", {"text": text})

    async def speak(self, raw_text: str, wanted: Wanted = Wanted()) -> None:
        if len(raw_text) > MAX_SPEAK_CHARS:
            await self.send("error", {"text": f"That's too much to speak at once (over {MAX_SPEAK_CHARS} characters)."})
            return
        if self.voice_gate is None:
            await self.say(raw_text, wanted)
            return
        is_said = False
        try:
            text = self.voice_gate.with_late_help(self.client, raw_text)
            is_help = bool(self.voice_gate.being_said.get(self.client))
            is_said = await self.say(text, wanted, is_help)
        finally:
            self.voice_gate.settle_late_help(self.client, raw_text, is_said)

    def voice_for(self, wanted: Wanted, is_help: bool) -> AnswerVoice:
        voice = AnswerVoice(self.senses.chosen_voice, wanted.voice, wanted.in_no_hurry)
        voice.is_language_known = voice.has_begun = wanted.goes_on
        if is_help:
            voice.give_help()
        return voice

    async def say(self, raw_text: str, wanted: Wanted, has_help: bool = False) -> bool:
        text = plain_speech(raw_text)
        if not text:
            await self.send("error", {"text": "There was no text to speak."})
            return False
        is_help = has_help or wanted.is_help or has_a_help_number(text)
        voice = self.voice_for(wanted, is_help)
        try:
            pieces = voice.pieces(text)
            if wanted.in_pieces:
                await self.send_as_they_come(voice, pieces)
            else:
                if not wanted.in_no_hurry:
                    voice.finish_in_time(pieces)
                await self.send_as_one(voice, pieces)
        except (ConnectionError, HungUp):
            raise
        except Exception as error:
            log.error("speaking for %s failed: %s", self.client, error)
            await self.send("error", {"text": "Arty couldn't speak that text."})
            return False
        await self.send("audio-stop", {"voice": {"name": f"{VOICE_NAME_START}{voice.name}"}, "is_help": is_help})
        return True

    async def sounds_of(self, voice: AnswerVoice, pieces: list[str]) -> AsyncIterator[tuple[str, tuple[bytes, int]]]:
        if not pieces:
            yield "", NO_SOUND
        for place, piece in enumerate(pieces):
            wav = None if voice.is_piper else await voice.sound(piece)
            if wav is None:
                rest = " ".join(pieces[place:])
                yield rest, wav_to_pcm(await said_by_piper(self.senses.wav, rest, voice.is_help))
                return
            yield piece, wav_to_pcm(wav)

    async def send_as_they_come(self, voice: AnswerVoice, pieces: list[str]) -> None:
        rate = None
        async for piece, (pcm, its_rate) in self.sounds_of(voice, pieces):
            is_the_start, rate = rate is None, rate or its_rate
            await self.send_sound(with_rate(pcm, its_rate, rate), rate, is_the_start, {"characters": len(piece)})

    async def send_as_one(self, voice: AnswerVoice, pieces: list[str]) -> None:
        sounds = [sound async for _, sound in self.sounds_of(voice, pieces)]
        rate = sounds[0][1]
        await self.send_sound(b"".join(with_rate(pcm, its_rate, rate) for pcm, its_rate in sounds), rate)

    async def send_sound(self, pcm: bytes, rate: int, is_the_start: bool = True, at_the_end: dict | None = None) -> None:
        audio_format = {"rate": rate, "width": SAMPLE_WIDTH, "channels": 1}
        if is_the_start:
            await self.send("audio-start", audio_format)
        one_second = rate * SAMPLE_WIDTH
        for start in range(0, len(pcm), one_second):
            is_the_end = start + one_second >= len(pcm)
            await self.send("audio-chunk", {**audio_format, **(at_the_end or {} if is_the_end else {})}, pcm[start:start + one_second])


def connection_handler(senses, allowed: set[str], voice_gate=None):
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        client = (writer.get_extra_info("peername") or ("?",))[0]
        session = Session(senses, reader, writer, client, voice_gate)
        try:
            if client not in allowed:
                log.warning("satellite refused %s: not in SATELLITE_ALLOW", client)
                return
            await session.run()
        except HungUp:
            pass
        except (ValueError, ConnectionError) as error:
            log.warning("satellite %s: %s", client, error)
        finally:
            session.close()
            writer.close()
    return handle


async def start_server(senses, allowed: set[str], host: str, port: int, voice_gate=None) -> asyncio.Server:
    return await asyncio.start_server(connection_handler(senses, allowed, voice_gate), host, port, limit=MAX_HEADER_BYTES)


async def serve(senses, allowed: set[str] | None = None, host: str = SATELLITE_HOST, port: int = SATELLITE_PORT,
                voice_gate=None) -> None:
    allowed = parse_allow(os.environ.get("SATELLITE_ALLOW", "")) if allowed is None else allowed
    if not allowed:
        log.info("SATELLITE_ALLOW isn't set, so no speaker can use Arty's Wyoming speech server")
        return
    server = await start_server(senses, allowed, host, port, voice_gate)
    log.info("Wyoming speech server on %s:%d for %s", host, port, ", ".join(sorted(allowed)))
    async with server:
        await server.serve_forever()
