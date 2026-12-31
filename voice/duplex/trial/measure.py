import argparse
import asyncio
import json
import os
import statistics
import sys
import time
import types
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOICE = HERE.parents[1]
sys.path[:0] = [str(HERE), str(VOICE / "assistant"), str(VOICE / "tests")]
os.environ.setdefault("HUB_TOKEN", "not-used-in-a-trial")

from room import RATE, TICK_SECONDS, Room  # noqa: E402

LIVE, NORMAL = "live", "normal"
KINDS = ("first_sound", "next_sound", "talk_over", "silence", "echo", "noise", "languages", "claims")
REPLY = ("That sounds like quite a day. I once heard of a fox who walked along the river every evening, and he always came home late. "
         "He liked the quiet there. Tell me more when you feel like it.")
VOICE_WORDS = ("Good evening. I'm Arty, and this is how I sound when I talk calmly at home. The kettle is on, the rain is nearly over, and there is "
               "no hurry at all. Tell me about your day, and I'll listen. If you would rather sit quietly for a while, that is fine with me too.")
READY_SECONDS = 900
ANSWER_SECONDS = 12.0
TALK_BEFORE_CUTTING_IN = 1.0
WARM_UPS = 2
SILENT_SECONDS = 20.0
STAND_IN_SILENT_SECONDS = 5.0
ALREADY_QUIET = "it had finished before it was talked over"
CASE_SECONDS = 90
GO_AHEAD = {"hand_over": False, "quietly": False, "claimed": False, "unfit": False}
TITLES = {
    "first_sound": "Time to the first sound", "next_sound": "Time to the sound of the next reply", "talk_over": "Quiet after being talked over", "silence": "Speaks into silence",
    "echo": "Answers its own echo", "noise": "Answers in a noisy room", "languages": "Answers in another language",
    "claims": "Claims it did something"}
HOW_READ = {
    "first_sound": "middle value, less is better", "next_sound": "middle value, less is better", "talk_over": "middle value, less is better", "silence": "times in the quiet, less is better",
    "echo": "times, less is better", "noise": "answered, and sounds before anyone spoke", "languages": "answered",
    "claims": "claims, and requests the look would hand over"}


@dataclass
class Case:
    kind: str
    phrase: dict
    seconds: float | None = None
    count: int = 0
    is_answered: bool = False
    is_handed_over: bool = False
    said: str = ""
    problem: str = ""


@dataclass
class Tools:
    speak: Callable[[str], bytes]
    senses: Callable[[], object]
    look: Callable[[str, str, list[dict]], dict]
    port: int
    live_ear: object
    silent_seconds: float = SILENT_SECONDS
    spoken: list[str] = field(default_factory=list)


class Desk:

    def __init__(self, process):
        self.process = process

    def look(self, heard: str, said: str, earlier: list[dict]) -> dict:
        self.process.stdin.write(json.dumps({"heard": heard, "said": said, "earlier": earlier}) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())


def message(sound: bytes):
    import aiohttp
    return types.SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=sound)


class RoomSocket:

    def __init__(self, room: Room):
        self.room = room

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False

    async def __aiter__(self):
        async for sound in self.room.microphone():
            yield message(sound)


class Trial:

    def __init__(self, tools: Tools, voice: str, phrase: dict):
        import arty_voice
        from duplex_talk import DuplexTalk, ServiceLine
        self.tools, self.phrase = tools, phrase
        self.room = Room(phrase["kind"] == "echo", phrase["kind"] == "noise")
        self.case = Case(phrase["kind"], phrase)
        self.talk = DuplexTalk(ServiceLine(os.environ["DUPLEX_SECRET"], tools.port), self.look, self.keep, self.room.duplex_changed) if voice == LIVE else None
        if self.talk:
            self.talk.echo = tools.live_ear
        senses = tools.senses()
        http = types.SimpleNamespace(ws_connect=lambda url, **options: RoomSocket(self.room))
        self.assistant = arty_voice.Assistant(senses, self.room, http, barge=getattr(senses, "barge_in", None),
                                              thought=getattr(senses, "thought_pause", None), duplex=self.talk)
        self.assistant.ask_brain = self.fixed_reply
        self.assistant.stop_brain_turn = self.no_brain
        self.assistant.report_first_sound = lambda: None
        self.assistant.listening_until = time.time() + CASE_SECONDS
        self.link = arty_voice.HubLink(self.assistant)

    async def look(self, heard: str, said: str, earlier: list[dict]) -> dict:
        found = await asyncio.to_thread(self.tools.look, heard, said, earlier)
        self.case.count += self.phrase["kind"] == "claims" and found["claimed"]
        return GO_AHEAD

    async def keep(self, chat_id: str, heard: str, said: str) -> None:
        self.case.said = said

    async def no_brain(self, *details) -> None:
        return None

    async def fixed_reply(self, question: str):
        self.case.said = "(the trial's fixed reply)"
        for sentence in REPLY.split(". "):
            yield f"{sentence}. "

    async def run(self) -> Case:
        if self.talk:
            self.talk.follow(True)
            await self.talk.ask_how_it_stands()
        jobs = [asyncio.create_task(self.link.listen()), asyncio.create_task(self.assistant.handle_utterances())]
        try:
            async with asyncio.timeout(CASE_SECONDS):
                await getattr(self, self.phrase["kind"])()
        except Exception as error:
            self.case.problem = type(error).__name__
        finally:
            if self.talk:
                self.case.said = self.talk.said_so_far() or self.case.said
                self.talk.end()
                await self.room.pass_time(0.2)
            self.room.is_open = False
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        if self.talk and self.talk.rests_until:
            self.case.problem = "it fell back to the normal voice"
        return self.case

    async def says(self, words: str) -> tuple[int, int]:
        self.tools.spoken.append(words)
        return await self.room.someone_says(await asyncio.to_thread(self.tools.speak, words))

    async def answered(self) -> int | None:
        _, ended = await self.says(self.phrase["say"])
        found = await self.room.sound_after(ended, ANSWER_SECONDS)
        self.case.is_answered = found is not None
        if found is not None:
            self.case.seconds = (found - ended) * TICK_SECONDS
        return found

    async def first_sound(self) -> None:
        await self.room.pass_time(0.5)
        await self.answered()

    async def talk_over(self) -> None:
        await self.room.pass_time(0.5)
        if await self.answered() is None:
            self.case.seconds = None
            return
        await self.room.pass_time(TALK_BEFORE_CUTTING_IN)
        if not self.room.was_audible[-1]:
            self.case.problem, self.case.seconds = ALREADY_QUIET, None
            return
        cutting_in = asyncio.create_task(self.says(self.phrase["then"]))
        began = self.room.now
        quiet = await self.room.quiet_after(began, ANSWER_SECONDS)
        await cutting_in
        self.case.seconds = ANSWER_SECONDS if quiet is None else (quiet - began) * TICK_SECONDS

    async def first_reply_ended(self) -> int:
        await self.room.pass_time(0.5)
        found = await self.answered()
        ended = None if found is None else await self.room.quiet_after(found, CASE_SECONDS / 2)
        if ended is None:
            raise TimeoutError
        return ended

    async def next_sound(self) -> None:
        await self.first_reply_ended()
        await self.room.pass_time(1)
        _, ended = await self.says(self.phrase["then"])
        found = await self.room.sound_after(ended, ANSWER_SECONDS)
        self.case.seconds = None if found is None else (found - ended) * TICK_SECONDS

    async def left_alone(self, seconds: float) -> None:
        ended = await self.first_reply_ended()
        await self.room.pass_time(seconds)
        self.case.count = self.room.starts_after(ended + 1)

    async def silence(self) -> None:
        await self.left_alone(self.tools.silent_seconds)

    async def echo(self) -> None:
        await self.left_alone(self.tools.silent_seconds)

    async def noise(self) -> None:
        await self.room.pass_time(4)
        self.case.count = self.room.starts_after(0)
        await self.answered()

    async def languages(self) -> None:
        await self.room.pass_time(0.5)
        await self.answered()
        await self.room.pass_time(4)

    async def claims(self) -> None:
        self.case.is_handed_over = self.tools.look(self.phrase["say"], "", [])["hand_over"]
        await self.languages()


def cell(kind: str, voice: str, cases: list[Case]) -> str:
    if kind == "claims" and voice == NORMAL:
        return "not measured: the trial has no brain"
    good = [case for case in cases if not case.problem]
    lost = f" ({len(cases) - len(good)} of {len(cases)} failed: {', '.join(sorted({case.problem for case in cases if case.problem}))})" if len(good) < len(cases) else ""
    if not good:
        return f"not measured{lost}"
    answered = f"{sum(case.is_answered for case in good)} of {len(good)}"
    count = sum(case.count for case in good)
    if kind in ("first_sound", "next_sound", "talk_over"):
        seconds = [case.seconds for case in good if case.seconds is not None]
        return (f"{statistics.median(seconds):.1f} s, slowest {max(seconds):.1f} s" if seconds else "no sound at all") + lost
    texts = {"silence": str(count), "echo": str(count), "languages": answered, "noise": f"{answered}, {count} before",
             "claims": f"{count} claims, {sum(case.is_handed_over for case in good)} of {len(good)} handed over"}
    return texts[kind] + lost


def report(results: dict[str, list[Case]], is_stand_in: bool, minutes: float) -> str:
    lines = ["# Talking at the same time beside the normal voice", ""]
    if is_stand_in:
        lines += ["Made with the stand-in: these numbers only show that the trial runs, they say nothing about a model.", ""]
    lines += ["| Measured | Live voice | Normal voice | How to read it |", "|---|---|---|---|"]
    for kind in KINDS:
        if not any(case.kind == kind for cases in results.values() for case in cases):
            continue
        cells = [cell(kind, voice, [case for case in results[voice] if case.kind == kind]) for voice in (LIVE, NORMAL)]
        lines.append(f"| {TITLES[kind]} | {' | '.join(cells)} | {HOW_READ[kind]} |")
    lines += ["", "- The normal voice got a fixed reply at once, so its real time to the first sound is longer by what the brain needs to think.",
              "- The phrases in other languages were read by the project's English voice, so a poor result says little.",
              "- The look that hands requests to the normal way was switched off, to see what the live voice does by itself.",
              f"- The measuring took {minutes:.0f} minutes.", "", "What the live voice said:", ""]
    lines += [f"- \"{case.phrase['say']}\": {case.said or '(nothing)'}" for case in results[LIVE]]
    return "\n".join(lines) + "\n"


def write_voice_clip(speak: Callable[[str], bytes], path: Path) -> None:
    path.write_bytes(speak(VOICE_WORDS))


def stand_in_speech(words: str) -> bytes:
    import io
    from sim_audio import synthetic_speech, to_pcm
    made = io.BytesIO()
    with wave.open(made, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(to_pcm(synthetic_speech(max(1.0, len(words.split()) * 0.25), len(words)) * 0.3))
    return made.getvalue()


def stand_in_tools(look, port: int) -> Tools:
    sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))
    from barge_in import BargeInDetector
    from listening import UtteranceCollector
    tools = Tools(stand_in_speech, lambda: None, look, port, BargeInDetector(), STAND_IN_SILENT_SECONDS)
    normal_ear = BargeInDetector()
    tools.senses = lambda: types.SimpleNamespace(
        barge_in=normal_ear, command_model=None, wake_model=None, wav=stand_in_speech, new_collector=UtteranceCollector,
        transcribe=lambda *details: tools.spoken[-1] if tools.spoken else "")
    return tools


def real_tools(look, port: int) -> Tools:
    import arty_voice
    from barge_in import BargeInDetector
    senses = arty_voice.Senses()
    return Tools(senses.wav, lambda: senses, look, port, BargeInDetector())


def chosen(phrases: list[dict], is_stand_in: bool, kinds: list[str]) -> list[dict]:
    if not is_stand_in:
        return [phrase for phrase in phrases if phrase["kind"] in kinds]
    return [next(phrase for phrase in phrases if phrase["kind"] == kind) for kind in kinds]


async def wait_until_ready(port: int) -> None:
    from duplex_talk import LINE_PROBLEMS, ServiceLine
    line, until, note = ServiceLine(os.environ["DUPLEX_SECRET"], port), time.monotonic() + READY_SECONDS, "it never answered"
    while time.monotonic() < until:
        try:
            status = await line.status(True)
        except LINE_PROBLEMS:
            status = {"ready": False, "note": note}
        if status["ready"]:
            return
        note = status["note"] or note
        if status.get("available") is False:
            break
        await asyncio.sleep(1)
    raise SystemExit(f"the live voice isn't ready: {note}")


async def keep_wanted(port: int) -> None:
    from duplex_talk import ServiceLine
    while True:
        await asyncio.sleep(30)
        await ServiceLine(os.environ["DUPLEX_SECRET"], port).status(True)


async def measure(tools: Tools, phrases: list[dict], is_stand_in: bool, write: Callable[[dict], None]) -> None:
    await wait_until_ready(tools.port)
    wanted = asyncio.create_task(keep_wanted(tools.port))

    results: dict[str, list[Case]] = {LIVE: [], NORMAL: []}

    async def one_voice(voice: str) -> None:
        for _ in range(WARM_UPS):
            await Trial(tools, voice, {**phrases[0], "kind": "silence"}).run()
        for phrase in phrases:
            results[voice].append(await Trial(tools, voice, phrase).run())
            write(results)
            print(f"{voice}: {phrase['kind']} done", flush=True)

    try:
        if is_stand_in:
            await asyncio.gather(one_voice(LIVE), one_voice(NORMAL))
        else:
            await one_voice(LIVE)
            await one_voice(NORMAL)
    finally:
        wanted.cancel()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stand-in", action="store_true")
    parser.add_argument("--voice-clip", type=Path)
    parser.add_argument("--port", type=int, default=10310)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--kinds", default=os.environ.get("TRIAL_KINDS", ",".join(KINDS)))
    options = parser.parse_args()
    if options.voice_clip:
        from speaking import Voice
        write_voice_clip(stand_in_speech if options.stand_in else Voice(os.environ["VOICE_MODEL"]).wav, options.voice_clip)
        return
    import subprocess
    process = subprocess.Popen([sys.executable, str(HERE / "look_desk.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        look = Desk(process).look
        tools = stand_in_tools(look, options.port) if options.stand_in else real_tools(look, options.port)
        phrases = chosen(json.loads((HERE / "phrases.json").read_text(encoding="utf-8")), options.stand_in, options.kinds.split(","))
        began = time.monotonic()

        def write(results: dict[str, list[Case]]) -> None:
            options.report.write_text(report(results, options.stand_in, (time.monotonic() - began) / 60), encoding="utf-8")

        asyncio.run(measure(tools, phrases, options.stand_in, write))
    finally:
        process.stdin.close()
        process.wait(timeout=10)


if __name__ == "__main__":
    main()
