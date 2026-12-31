import asyncio
import hmac
import logging
import os
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import engine as engines
import events
import vram

HOST = "127.0.0.1"
DEFAULT_PORT = 10310
MEMORY_NEEDED_MB = 13000
MEMORY_READING_SECONDS = 5
HEAR_OUT_SECONDS = 1.0
DEFAULT_MODEL_FOLDER = "/opt/ai-arty/models/duplex"
SHORTEST_SECRET = 32
WRONG_KEY = "That caller doesn't know the secret of this service."
BUSY = "Someone is already talking with it."
STILL_LOADING = "It is still getting ready."
SWITCHED_OFF = "It isn't switched on."
NO_CARD = "This machine has no NVIDIA graphics card, so talking at the same time isn't offered."
CARD_UNREADABLE = "Arty couldn't read how much memory the graphics card has free, so talking at the same time isn't offered."
NO_ROOM = "Talking at the same time needs {needed} MB of free graphics card memory, and {free} MB are free."
COULD_NOT_LOAD = "The model for talking at the same time couldn't be loaded; the service's log says why."

log = logging.getLogger("arty-duplex")


@dataclass(frozen=True)
class Settings:
    key: str
    port: int = DEFAULT_PORT
    needed_mb: int = MEMORY_NEEDED_MB
    most_callers: int = 4
    hello_seconds: float = 5.0
    talk_seconds: float = 600.0
    quiet_seconds: float = 10.0
    backlog_seconds: float = 35.0
    send_seconds: float = 2.0
    wish_seconds: float = 60.0
    tidy_seconds: float = 15.0


class Inbox:

    def __init__(self, reader: asyncio.StreamReader, most_bytes: int):
        self.reader, self.most_bytes = reader, most_bytes
        self.sound = bytearray()
        self.why = ""
        self.changed = asyncio.Event()

    def end(self, why: str) -> None:
        self.why = self.why or why
        self.sound.clear()
        self.changed.set()

    async def follow(self) -> None:
        try:
            while not self.why:
                self.take(*await events.read(self.reader))
        except events.HungUp:
            self.end("left")
        except events.NotAnEvent as error:
            log.warning("ended a talk after a bad event: %s", error)
            self.end("bad request")

    def take(self, kind: str, data: dict, payload: bytes) -> None:
        if kind == "stop":
            self.end("stopped")
            return
        if kind != "audio-chunk" or len(payload) % engines.SAMPLE_BYTES:
            raise events.NotAnEvent("only whole samples of sound and stop are understood in a talk")
        self.sound += payload
        if len(self.sound) > self.most_bytes:
            self.end("too much sound")
        self.changed.set()

    async def frame(self, size: int, seconds: float) -> bytes:
        try:
            async with asyncio.timeout(seconds):
                while len(self.sound) < size and not self.why:
                    self.changed.clear()
                    await self.changed.wait()
        except TimeoutError:
            self.end("no sound")
        if self.why:
            return b""
        heard = bytes(self.sound[:size])
        del self.sound[:size]
        return heard


class Service:

    def __init__(self, settings: Settings, make_engine: Callable[[], engines.Engine], free_mb: Callable[[], int]):
        self.settings, self.make_engine = settings, make_engine
        self.memory = vram.CachedReading(free_mb, MEMORY_READING_SECONDS)
        self.engine: engines.Engine | None = None
        self.loading: asyncio.Task | None = None
        self.tidying: asyncio.Task | None = None
        self.server: asyncio.Server | None = None
        self.callers: set[asyncio.Task] = set()
        self.problem = ""
        self.is_wanted = False
        self.wished_at = 0.0
        self.talks = 0

    async def open(self) -> asyncio.Server:
        self.server = await asyncio.start_server(self.meet, HOST, self.settings.port, limit=events.MAX_HEADER_BYTES)
        self.tidying = asyncio.create_task(self.tidy())
        return self.server

    async def close(self, server: asyncio.Server) -> None:
        server.close()
        tasks = [task for task in (self.tidying, self.loading, *self.callers) if task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def room_problem(self) -> str:
        if not self.settings.needed_mb:
            return ""
        try:
            free = self.memory.current()
        except vram.NoNvidiaSmi:
            return NO_CARD
        except vram.VramUnknown as error:
            log.warning("no memory reading: %s", error)
            return CARD_UNREADABLE
        return "" if free >= self.settings.needed_mb else NO_ROOM.format(needed=self.settings.needed_mb, free=free)

    def is_loading(self) -> bool:
        return self.loading is not None and not self.loading.done()

    def status(self) -> dict:
        has_its_room = self.engine is not None or self.is_loading()
        note = self.problem or ("" if has_its_room else self.room_problem())
        return {"available": not note, "ready": self.engine is not None, "note": note}

    async def follow_wish(self, is_wanted: bool) -> None:
        self.is_wanted, self.wished_at = is_wanted, time.monotonic()
        if not is_wanted:
            self.problem = ""
            await self.let_go_if_unwanted()
            return
        if self.engine or self.is_loading() or self.problem or await asyncio.to_thread(self.room_problem):
            return
        if self.engine is None and not self.is_loading():
            self.loading = asyncio.create_task(self.load())

    async def load(self) -> None:
        try:
            self.engine = await asyncio.to_thread(self.make_engine)
        except Exception:
            log.exception("the model couldn't be loaded")
            self.problem = COULD_NOT_LOAD
        await self.let_go_if_unwanted()

    async def let_go_if_unwanted(self) -> None:
        if self.is_wanted or self.engine is None or self.talks:
            return
        let_go, self.engine = self.engine, None
        await asyncio.to_thread(let_go.close)

    async def tidy(self) -> None:
        while True:
            await asyncio.sleep(self.settings.tidy_seconds)
            if self.is_wanted and time.monotonic() - self.wished_at > self.settings.wish_seconds:
                log.info("nobody asked for the model for a while; letting it go")
                await self.follow_wish(False)

    async def meet(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(self.callers) >= self.settings.most_callers:
            writer.close()
            return
        task = asyncio.current_task()
        self.callers.add(task)
        try:
            await self.serve(reader, writer)
        except (events.HungUp, events.NotAnEvent, OSError) as error:
            log.info("a caller is gone: %s", type(error).__name__)
        finally:
            self.callers.discard(task)
            writer.close()

    async def send(self, writer: asyncio.StreamWriter, kind: str, data: dict, payload: bytes = b"") -> None:
        writer.write(events.encode(kind, data, payload))
        async with asyncio.timeout(self.settings.send_seconds):
            await writer.drain()

    async def greet(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> str:
        async with asyncio.timeout(self.settings.hello_seconds):
            kind, data, _ = await events.read(reader)
        callers_nonce, services_nonce = data.get("nonce"), secrets.token_hex(16)
        if kind != "hello" or not events.is_a_nonce(callers_nonce):
            return ""
        proof = events.proof(self.settings.key, "service", callers_nonce, services_nonce)
        await self.send(writer, "hello", {"nonce": services_nonce, "proof": proof})
        return events.proof(self.settings.key, "caller", callers_nonce, services_nonce)

    @staticmethod
    def is_proof(given, wanted: str) -> bool:
        return isinstance(given, str) and hmac.compare_digest(given.encode("utf-8", "replace"), wanted.encode())

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        wanted = await self.greet(reader, writer)
        if not wanted:
            await self.send(writer, "refused", {"note": WRONG_KEY})
            return
        while True:
            async with asyncio.timeout(self.settings.hello_seconds):
                kind, data, _ = await events.read(reader)
            if not self.is_proof(data.get("proof"), wanted):
                await self.send(writer, "refused", {"note": WRONG_KEY})
                return
            if kind == "start":
                await self.start(reader, writer)
                return
            if kind != "status":
                raise events.NotAnEvent("only status and start are understood here")
            if isinstance(data.get("wanted"), bool):
                await self.follow_wish(data["wanted"])
            await self.send(writer, "status", await asyncio.to_thread(self.status))

    async def why_not_now(self) -> str:
        if self.engine:
            return BUSY if self.talks else ""
        status = await asyncio.to_thread(self.status)
        return status["note"] or (STILL_LOADING if self.is_loading() else SWITCHED_OFF)

    async def start(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if why := await self.why_not_now():
            await self.send(writer, "refused", {"note": why})
            return
        self.talks += 1
        inbox = Inbox(reader, round(self.settings.backlog_seconds * engines.RATE) * engines.SAMPLE_BYTES)
        listener = None
        try:
            talk = await asyncio.to_thread(self.engine.talk)
            await self.send(writer, "started", {"rate": engines.RATE, "frame_samples": self.engine.frame_samples})
            listener = asyncio.create_task(inbox.follow())
            await self.carry(talk, inbox, writer)
        except OSError:
            inbox.end("left")
        except Exception:
            log.exception("a talk failed")
            inbox.end("failed")
        finally:
            if listener:
                listener.cancel()
            self.talks -= 1
            await self.let_go_if_unwanted()
        log.info("a talk ended: %s", inbox.why)
        await self.send(writer, "ended", {"why": inbox.why})
        await self.hear_out(reader, writer)

    async def hear_out(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write_eof()
        async with asyncio.timeout(HEAR_OUT_SECONDS):
            while await reader.read(events.MAX_PAYLOAD_BYTES):
                pass

    async def carry(self, talk: engines.Talk, inbox: Inbox, writer: asyncio.StreamWriter) -> None:
        ends_at = time.monotonic() + self.settings.talk_seconds
        size = self.engine.frame_samples * engines.SAMPLE_BYTES
        while heard := await inbox.frame(size, self.settings.quiet_seconds):
            said = await asyncio.to_thread(talk.step, heard)
            if inbox.why:
                return
            await self.send(writer, "audio-chunk", {"text": said.text} if said.text else {}, said.sound)
            if said.is_over or time.monotonic() > ends_at:
                inbox.end("over" if said.is_over else "time")


def settings_from(environment: Mapping[str, str]) -> Settings:
    key = environment.get("DUPLEX_SECRET", "").strip()
    if len(key) < SHORTEST_SECRET:
        raise SystemExit(f"set DUPLEX_SECRET to a secret of its own with at least {SHORTEST_SECRET} characters, the same as for the voice service")
    is_stand_in = environment.get("DUPLEX_ENGINE") == "stand-in"
    needed = 0 if is_stand_in else int(environment.get("DUPLEX_MEMORY_MB", MEMORY_NEEDED_MB))
    return Settings(key, int(environment.get("DUPLEX_PORT", DEFAULT_PORT)), needed)


def card_in(environment: Mapping[str, str]) -> int:
    return int(environment.get("DUPLEX_CARD", "0"))


def engine_from(environment: Mapping[str, str]) -> Callable[[], engines.Engine]:
    wanted = environment.get("DUPLEX_ENGINE", "model")
    if wanted == "stand-in":
        return engines.StandIn
    if wanted != "model":
        raise SystemExit("DUPLEX_ENGINE must be model or stand-in")

    def load() -> engines.Engine:
        from speech_model import SpeechModel
        os.environ["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
        clip = environment.get("DUPLEX_VOICE_CLIP", "")
        return SpeechModel(Path(environment.get("DUPLEX_MODEL_FOLDER", DEFAULT_MODEL_FOLDER)), Path(clip) if clip else None,
                           Settings.talk_seconds, f"cuda:{card_in(environment)}")

    return load


async def main(environment: Mapping[str, str]) -> None:
    service = Service(settings_from(environment), engine_from(environment), partial(vram.free_vram_mb, card_in(environment)))
    server = await service.open()
    log.info("listening on %s:%d", *server.sockets[0].getsockname())
    try:
        await server.serve_forever()
    finally:
        await service.close(server)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main(os.environ))
    except KeyboardInterrupt:
        pass
