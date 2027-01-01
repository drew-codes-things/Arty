import array
import contextlib
import contextvars
import dataclasses
import functools
import io
import json
import logging
import math
import secrets
import shutil
import threading
import time
import wave
import zlib
from pathlib import Path

import content_screen
import media
import person_memory
import notify
import reply_rules
import safety
import speaking_voice
import store
import turn_limits
import turn_records
import voice_choice
import voice_script
import voice_sound

log = logging.getLogger("brain.voice_notes")

TOOL = "voice_note"
STORY, BREATHING, MEMO, OTHER = "story", "breathing", "memo", "other"
KINDS = (STORY, BREATHING, MEMO, OTHER)
TITLES = {STORY: "Bedtime story", BREATHING: "Guided breathing", MEMO: "Voice memo", OTHER: "Voice note"}
USUAL_BACKGROUND = {STORY: voice_sound.RAIN, BREATHING: voice_sound.WAVES, MEMO: voice_sound.NONE, OTHER: voice_sound.NONE}
PRIVATE_TITLE = TITLES[OTHER]
MAX_TITLE_CHARS = 60
MAX_SCRIPT_CHARS = 30_000
MAX_SECONDS = 30 * 60
MAX_FILE_BYTES = media.MAX_UPLOAD_BYTES
MAX_AT_ONCE = 3
SPOKEN_CHARS_PER_SECOND = 15
LEAD_SECONDS = 1.5
TAIL_SECONDS = 2.5
WAIT_SECONDS = 40.0
SPEAK_SECONDS = 120.0
IDLE_SECONDS = 30.0
PROGRESS_SECONDS = 1.0
REMEMBERED_CUE_CHARS = 40
ENCODE_TIMEOUT_SECONDS = 10 * 60
ENCODE_BITRATE = "64k"
FOLDER_START = ".voice-"
INSTRUCTIONS_START = "Voice note recording "

NOT_SAVED_START = "Couldn't record it: "
NOT_SET_UP = (f"{NOT_SAVED_START}{speaking_voice.NOT_SET_UP}, so there is no voice note. Say so plainly, "
              "and offer to write it out instead.")
NOT_ANSWERING = f"{NOT_SAVED_START}{speaking_voice.NOT_ANSWERING}. Say so plainly and offer to try again later."
WRONG_LANGUAGE = f"{NOT_SAVED_START}{speaking_voice.OTHER_LANGUAGE}."
NEEDS_TEXT = (f"{NOT_SAVED_START}give the words to speak in text. Write the whole story or memo yourself, then call "
              "voice_note again. A line like [pause 3s] makes a silence.")
TOO_LONG_SCRIPT = (f"{NOT_SAVED_START}a voice note can hold at most {MAX_SCRIPT_CHARS} characters and "
                   f"{MAX_SECONDS // 60} minutes. Shorten it, or make it in parts.")
TOO_MANY = f"{NOT_SAVED_START}{MAX_AT_ONCE} voice notes are already being made. Try again when one has finished."
STILL_RECORDING = ("Still recording as task #{task}. It is not ready yet: the download link will arrive in Updates "
                   "when it is. It can be cancelled like any other task.")
READY = ("Recorded ({length}). Give the user this download link exactly as written (it works for 24 hours): {link}")
STOPPED = f"{NOT_SAVED_START}it was stopped before it was finished, so nothing was saved."
SPEECH_FAILED = "Arty's speaking voice stopped answering part way, so nothing was saved."
BROKEN = "something went wrong while recording, so nothing was saved."
SCRIPT_GONE = "the words to record are no longer here, so nothing was saved."


class NotWanted(Exception):
    pass


class CannotRecord(Exception):
    pass


class AnotherVoice(Exception):
    pass


@dataclasses.dataclass(eq=False)
class Waiter:
    done: threading.Event = dataclasses.field(default_factory=threading.Event)
    outcome: str = ""


@dataclasses.dataclass(frozen=True)
class Asking:
    messages: list = dataclasses.field(default_factory=list)
    client_system: str = ""
    client: str = ""
    turn_key: str = ""

    def voice(self) -> str:
        if not speaking_voice.choices_offered():
            return speaking_voice.PLAIN
        return voice_choice.DEFAULT if person_memory.is_shared_place(self.messages) else voice_choice.of_this_turn()

    def screened(self) -> tuple[str, str | None]:
        talked = [message for message in self.messages if message.get("role") in ("user", "assistant")]
        texts = [reply_rules.without_app_notes(str(message.get("content") or "")) for message in talked]
        said = next((str(message.get("content") or "") for message in reversed(talked) if message["role"] == "user"), None)
        context = content_screen.earlier_text([self.client_system, *texts])
        return context, None if said is None else reply_rules.user_words(said, self.client)


_waiters: dict[int, Waiter] = {}
_turn_keys: dict[int, str] = {}
_waiters_lock = threading.Lock()
_wake = threading.Event()
_asking: contextvars.ContextVar = contextvars.ContextVar("voice_notes_asking", default=Asking())


@contextlib.contextmanager
def asked_in(messages: list, client_system: str = "", client: str = "", turn_key: str = ""):
    token = _asking.set(Asking(messages, client_system, client, turn_key))
    try:
        yield
    finally:
        _asking.reset(token)


def folder_of(ref: str) -> Path:
    return media.FILES_DIR / f"{FOLDER_START}{ref}"


def ref_of(task: dict) -> str:
    return task["instructions"].removeprefix(INSTRUCTIONS_START)


def number(value) -> float | None:
    try:
        found = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return found if math.isfinite(found) else None


def kind_of(arguments: dict) -> str:
    asked = str(arguments.get("kind") or "").strip().lower()
    if asked in KINDS:
        return asked
    return BREATHING if arguments.get("pattern") else OTHER


def background_of(arguments: dict, kind: str) -> str:
    asked = str(arguments.get("background") or "").strip().lower()
    return asked if asked in voice_sound.BACKGROUNDS else USUAL_BACKGROUND[kind]


def segments_of(kind: str, arguments: dict) -> list:
    if kind != BREATHING:
        return voice_script.parsed(str(arguments.get("text") or ""))
    pattern = voice_script.breathing_pattern(str(arguments.get("pattern") or ""))
    rounds = number(arguments.get("rounds"))
    return voice_script.breathing(pattern, voice_script.breathing_rounds(
        pattern, number(arguments.get("minutes")), None if rounds is None else int(rounds)))


def words_of(segments: list) -> str:
    return " ".join(segment.text for segment in segments if isinstance(segment, voice_script.Speech))


def expected_seconds(segments: list) -> float:
    return sum(segment.seconds if isinstance(segment, voice_script.Silence)
               else max(segment.lasts_seconds, len(segment.text) / SPOKEN_CHARS_PER_SECOND) for segment in segments)


def size_problem(segments: list) -> str | None:
    return TOO_LONG_SCRIPT if expected_seconds(segments) > MAX_SECONDS else None


def content_problem(title: str, words: str, config: dict) -> str | None:
    if declined := safety.check_each([title, words], config.get("crisis_help")):
        return NOT_SAVED_START + declined[1]
    declined = content_screen.declined_final_reply(f"{title}\n{words}", *_asking.get().screened())
    return declined and NOT_SAVED_START + declined


def voice_problem(words: str) -> str | None:
    address = speaking_voice.configured_address()
    if address is None:
        return NOT_SET_UP
    try:
        languages = speaking_voice.known_voices.of(speaking_voice.VoiceLink(address)).languages
    except speaking_voice.VoiceError as error:
        log.warning("the speaking voice failed: %s", error)
        return NOT_ANSWERING
    return None if speaking_voice.voice_speaks(words, languages) else WRONG_LANGUAGE


def voice_note(arguments: dict, config: dict) -> str:
    kind = kind_of(arguments)
    if len(str(arguments.get("text") or "")) > MAX_SCRIPT_CHARS:
        return TOO_LONG_SCRIPT
    segments = segments_of(kind, arguments)
    words = words_of(segments)
    if not words:
        return NEEDS_TEXT
    title = " ".join(str(arguments.get("title") or "").split())[:MAX_TITLE_CHARS] or TITLES[kind]
    if problem := size_problem(segments) or content_problem(title, words, config) or voice_problem(words):
        return problem
    background = background_of(arguments, kind)
    return delivered(functools.partial(queued, title, segments, background))


def queued(title: str, segments: list, background: str) -> dict:
    private = turn_limits.is_private()
    title = PRIVATE_TITLE if private else title
    ref = secrets.token_hex(8)
    folder = folder_of(ref)
    folder.mkdir(mode=media.PRIVATE_FOLDER_MODE, parents=True)
    spec = {"title": title, "background": background, "voice": _asking.get().voice(), "segments": [dataclasses.asdict(segment) for segment in segments]}
    (folder / "spec.json").write_text(json.dumps(spec))
    source = store.PRIVATE_VOICE_NOTE if private else store.VOICE_NOTE
    return store.create_task(title, f"{INSTRUCTIONS_START}{ref}", source)


def delivered(make_task) -> str:
    turn_key = _asking.get().turn_key
    waiter = Waiter()
    with _waiters_lock:
        if store.count_voice_notes_in_hand() >= MAX_AT_ONCE:
            return TOO_MANY
        task = make_task()
        _waiters[task["id"]] = waiter
        if turn_key:
            _turn_keys[task["id"]] = turn_key
    if turn_key and turn_records.records.was_stopped(turn_key):
        stop_those_asked_in(turn_key)
    _wake.set()
    try:
        waiter.done.wait(WAIT_SECONDS)
    finally:
        with _waiters_lock:
            _waiters.pop(task["id"], None)
    return waiter.outcome or STILL_RECORDING.format(task=task["id"])


def stop_those_asked_in(turn_key: str) -> None:
    with _waiters_lock:
        asked_here = [task_id for task_id, key in _turn_keys.items() if key == turn_key]
    for task_id in asked_here:
        task = store.get_task(task_id)
        if task and store.cancel_task(task_id, None):
            withdraw(task)


def forget_the_turn_of(task_id: int) -> None:
    with _waiters_lock:
        _turn_keys.pop(task_id, None)


def withdraw(task: dict) -> None:
    if task.get("source") not in store.VOICE_NOTE_SOURCES:
        return
    folder = folder_of(ref_of(task))
    (folder / "spec.json").unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        folder.rmdir()
    forget_the_turn_of(task["id"])
    handed_to_the_waiter(task["id"], STOPPED)


def handed_to_the_waiter(task_id: int, outcome: str) -> bool:
    with _waiters_lock:
        waiter = _waiters.pop(task_id, None)
        if waiter is None:
            return False
        waiter.outcome = outcome
        waiter.done.set()
        return True


def spec_segments(spec: dict) -> list:
    return [voice_script.Silence(**segment) if "seconds" in segment else voice_script.Speech(**segment)
            for segment in spec["segments"]]


def spoken(address: tuple, text: str, voice: str) -> tuple[array.array, int]:
    try:
        data = speaking_voice.VoiceLink(address, SPEAK_SECONDS).wav(text, voice, in_no_hurry=True)
    except speaking_voice.VoiceError as error:
        log.warning("the speaking voice failed during a voice note: %s", error)
        raise CannotRecord(SPEECH_FAILED) from None
    if data.voice != voice:
        raise AnotherVoice()
    with wave.open(io.BytesIO(data)) as reader:
        rate, channels = reader.getframerate(), reader.getnchannels()
        samples = array.array("h", reader.readframes(reader.getnframes()))
    if channels == 2:
        samples = array.array("h", ((left + right) // 2 for left, right in zip(samples[::2], samples[1::2])))
    return samples, rate


class Take:
    def __init__(self, out, address: tuple, check_wanted, voice: str):
        self.out = out
        self.voice = voice
        self.address = address
        self.check_wanted = check_wanted
        self.rate = 0
        self.frames = 0
        self.loudness = 0.0
        self.owed_seconds = 0.0
        self.cues: dict[str, array.array] = {}

    def add(self, segment) -> None:
        self.check_wanted()
        if isinstance(segment, voice_script.Silence):
            self.silence(segment.seconds)
            return
        samples = self.samples_of(segment.text)
        self.write(samples.tobytes(), len(samples))
        if segment.lasts_seconds:
            self.silence(max(0.0, segment.lasts_seconds - len(samples) / self.rate))

    def samples_of(self, text: str) -> array.array:
        if text in self.cues:
            return self.cues[text]
        samples, rate = spoken(self.address, text, self.voice)
        if self.rate and rate != self.rate:
            raise CannotRecord(SPEECH_FAILED)
        if not self.rate:
            self.rate = rate
            self.loudness = voice_sound.loudness(samples)
            owed, self.owed_seconds = self.owed_seconds, 0.0
            self.silence(owed)
        if len(text) <= REMEMBERED_CUE_CHARS:
            self.cues[text] = samples
        return samples

    def silence(self, seconds: float) -> None:
        if not self.rate:
            self.owed_seconds += seconds
            return
        frames = round(seconds * self.rate)
        while frames > 0:
            block = min(frames, self.rate)
            self.write(bytes(block * 2), block)
            frames -= block

    def write(self, data: bytes, frames: int) -> None:
        self.frames += frames
        if self.frames > min(MAX_SECONDS * self.rate, MAX_FILE_BYTES // 2 - 1024):
            raise CannotRecord(f"it would be longer than {MAX_SECONDS // 60} minutes, so nothing was saved.")
        self.out.write(data)


def encoded(wav_path: Path) -> Path:
    if shutil.which("ffmpeg") is None:
        return wav_path
    mp3_path = wav_path.with_suffix(".mp3")
    try:
        media._run(["ffmpeg", *media.FFMPEG_LOCAL_ONLY, "-v", "error", "-i", str(wav_path), "-codec:a", "libmp3lame",
                    "-b:a", ENCODE_BITRATE, "-y", str(mp3_path)], ENCODE_TIMEOUT_SECONDS, "Saving the voice note")
    except media.MediaError as error:
        log.warning("keeping the voice note as WAV: %s", error)
        return wav_path
    return mp3_path


def taken(path: Path, address: tuple, segments: list, check_wanted, progress, voice: str) -> Take:
    with open(path, "wb") as out:
        take = Take(out, address, check_wanted, voice)
        for index, segment in enumerate(segments):
            take.add(segment)
            progress(index + 1, len(segments))
    return take


def in_one_voice(path: Path, address: tuple, segments: list, check_wanted, progress, voice: str) -> Take:
    try:
        return taken(path, address, segments, check_wanted, progress, voice)
    except AnotherVoice:
        return taken(path, address, segments, check_wanted, progress, speaking_voice.PLAIN)


def record(folder: Path, check_wanted, progress) -> tuple[dict, float]:
    try:
        spec = json.loads((folder / "spec.json").read_text())
    except (OSError, ValueError):
        raise CannotRecord(SCRIPT_GONE) from None
    address = speaking_voice.configured_address()
    if address is None:
        raise CannotRecord(f"{speaking_voice.NOT_SET_UP}, so nothing was saved.")
    segments, background = spec_segments(spec), spec["background"]
    if background != voice_sound.NONE:
        segments = [voice_script.Silence(LEAD_SECONDS), *segments, voice_script.Silence(TAIL_SECONDS)]
    voice_path = folder / "voice.pcm"
    take = in_one_voice(voice_path, address, segments, check_wanted, progress, spec.get("voice", speaking_voice.PLAIN))
    loop = None
    if background != voice_sound.NONE:
        seed = zlib.crc32(words_of(segments).encode())
        loop = voice_sound.bed_loop(background, take.rate, seed, take.loudness)
    wav_path = folder / "note.wav"
    voice_sound.write_wav(voice_path, wav_path, take.rate, loop, check_wanted)
    made = encoded(wav_path)
    check_wanted()
    return media.save_path(made, f"{media.safe_name(spec['title'])}{made.suffix}", "voice note"), take.frames / take.rate


def checker_for(task_id: int):
    def check_wanted() -> None:
        if (store.get_task(task_id) or {}).get("status") != "running":
            raise NotWanted()

    return check_wanted


def progress_for(task_id: int):
    last = [0.0]

    def progress(done: int, total: int) -> None:
        if time.monotonic() - last[0] >= PROGRESS_SECONDS:
            last[0] = time.monotonic()
            store.note_task_progress(task_id, f"Recording: {done * 100 // total}%")

    return progress


def carry_out(task: dict, announce) -> None:
    folder = folder_of(ref_of(task))
    title = task["title"]
    try:
        meta, seconds = record(folder, checker_for(task["id"]), progress_for(task["id"]))
    except NotWanted:
        handed_to_the_waiter(task["id"], STOPPED)
    except CannotRecord as error:
        fail(task, str(error), announce)
    except Exception:
        log.exception("voice note task %s failed", task["id"])
        fail(task, BROKEN, announce)
    else:
        link = media.link(meta)
        if not store.finish_running_task(task["id"], "done", link):
            shutil.rmtree(media.FILES_DIR / meta["id"], ignore_errors=True)
            handed_to_the_waiter(task["id"], STOPPED)
        elif not handed_to_the_waiter(task["id"], READY.format(length=media.describe_length(seconds), link=link)):
            announce(f"Arty: {title}", f"Your voice note is ready: {link}", category=notify.TASKS)
    finally:
        forget_the_turn_of(task["id"])
        shutil.rmtree(folder, ignore_errors=True)


def fail(task: dict, reason: str, announce) -> None:
    if not store.finish_running_task(task["id"], "failed", f"failed: {reason}"):
        return
    if not handed_to_the_waiter(task["id"], NOT_SAVED_START + reason):
        announce(f"Arty: {task['title']} was not recorded", reason, category=notify.TASKS)


def drop_unwanted_scripts() -> None:
    if not media.FILES_DIR.is_dir():
        return
    wanted = store.voice_note_instructions_in_hand()
    for folder in media.FILES_DIR.glob(f"{FOLDER_START}*"):
        if f"{INSTRUCTIONS_START}{folder.name.removeprefix(FOLDER_START)}" not in wanted and is_settled(folder):
            shutil.rmtree(folder, ignore_errors=True)


def is_settled(folder: Path) -> bool:
    try:
        return time.time() - folder.stat().st_mtime >= IDLE_SECONDS
    except OSError:
        return False


def fail_what_was_left_running(announce) -> None:
    for task in store.running_voice_notes():
        log.warning("voice note task %s was left running", task["id"])
        fail(task, BROKEN, announce)
        forget_the_turn_of(task["id"])


def worker_step(announce) -> bool:
    fail_what_was_left_running(announce)
    task = store.claim_next_voice_note()
    if task is None:
        return False
    carry_out(task, announce)
    return True


def worker(announce) -> None:
    while True:
        try:
            if worker_step(announce):
                continue
            drop_unwanted_scripts()
        except Exception:
            log.exception("the voice note worker hit an error; carrying on")
        _wake.wait(IDLE_SECONDS)
        _wake.clear()


def tool_definition() -> dict:
    properties = {
        "kind": {"type": "string", "enum": list(KINDS)},
        "title": {"type": "string", "description": "a short name"},
        "text": {"type": "string", "description": "story, memo or other: every word to speak, written by you or copied from "
                 "the user. A line [pause 4s] makes a silence. Leave out for breathing"},
        "background": {"type": "string", "enum": list(voice_sound.BACKGROUNDS),
                       "description": "quiet sound under the voice; leave out for the usual one"},
        "minutes": {"type": "number", "description": "breathing only: how long (default 2)"},
        "pattern": {"type": "string", "description": "breathing only: seconds in-hold-out, like 4-7-8, or box (default 4-2-6)"},
        "rounds": {"type": "integer", "description": "breathing only: number of breaths, instead of minutes"},
    }
    description = ("Record an audio file in your own speaking voice and give the user its download link: a bedtime story, "
                   "guided breathing, a voice memo or anything to listen to. For breathing give only kind and minutes.")
    return {"type": "function", "function": {"name": TOOL, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": ["kind"]}}}


TOOLS = {TOOL: (voice_note, tool_definition())}
