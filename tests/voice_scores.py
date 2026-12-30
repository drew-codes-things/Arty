import argparse
import importlib.util
import io
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import voice_rubric  # noqa: E402
from everyday_scores import INTERRUPTED, NotAResultFile, load, new_path, save  # noqa: E402
from speaking import SentenceBuffer, Voice, expressive_setting  # noqa: E402
from spoken_words import in_words  # noqa: E402
from voice_rubric import PARTS  # noqa: E402

DESCRIPTION = """Scores how a voice speaks a fixed set of sentences, by measuring the sound it makes. It plays nothing, opens no
microphone and downloads nothing: the sound goes to files in a temporary folder."""
KIND = "voices"
SENTENCES = {
    "number": "There are 3,450 steps to the top, and 37 of them are broken.",
    "date": "The next meeting is on Tuesday 12 January 2027.",
    "time": "The train leaves at 8:15 and gets in at 10:40.",
    "units": "It is 18\u00b0C outside, the walk is 5 km and the bag weighs 1.5 kg.",
    "money": "A ticket costs \u00a323.40, or \u00a39 for children.",
    "name": "Margaret and Oliver are having lunch with Dr. Patel.",
    "address": "The parcel goes to 48 Example Street, not to number 84.",
    "email": "Write to help@example.com before Friday.",
    "list": "You need milk, eggs, bread, butter and a lemon.",
    "question": "Would you like me to turn the heating down tonight?",
    "code word": "The code word is marmalade.",
    "short": "All done.",
    "bad news": "Sorry, the shop is closed today. It opens again tomorrow at nine.",
    "long": "The rain should clear by the middle of the morning, so the garden will be dry enough to work in after lunch. "
            "Bring a coat if you go out early, because the wind stays cold until the sun comes round to the back of the house. "
            "Nothing else is planned for today.",
}
FOR_YOUR_EARS = ("Is it pleasant to listen to?", "Does it sound natural, like a person?", "Is the stress on the right words?",
                 "Does it fit what is said (bad news, a question)?", "Would you still like it after an hour?")
DEFAULT_ENGINES = ("piper", "piper-steady")
STAND_IN = "stand-in"
DEFAULT_VOICE_MODEL = "/opt/ai-arty/models/en_GB-alan-medium.onnx"
DEFAULT_COMMAND_MODEL = "small.en"
COMMAND_BEAMS = 2
NO_SPEECH_LIMIT = 0.6
HEARING_SECONDS = 300.0
WARM_UP = "Ready."
WORSE_POINTS = 3.0
MOST_NAMED = 3
SHARED_ENOUGH = 0.7
CHANCE_NOTE = ("A difference is clear when it is larger than 19 of 20 that appear if the two voices or runs swap places at random, "
               "sentence by sentence.")


class Speaker(Protocol):

    def wav(self, text: str) -> bytes: ...


class NotInstalled(Exception):
    pass


@dataclass(frozen=True)
class Ears:
    name: str
    hear: Callable[[Path], str]


@dataclass(frozen=True)
class StandInVoice:
    rate: int = 8000
    letter_seconds: float = 0.065
    word_gap: float = 0.03
    comma_gap: float = 0.2
    stop_gap: float = 0.4
    lead: float = 0.05
    tail: float = 0.2
    volume: float = 0.25
    pitch: float = 130.0
    swing: float = 0.25

    def wav(self, text: str) -> bytes:
        samples = self.silence(self.lead)
        words = text.split()
        for place, word in enumerate(words):
            samples += self.word(word, place)
            is_last = place == len(words) - 1
            samples += self.silence(self.tail if is_last else self.gap_after(word))
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(self.rate)
            writer.writeframes(samples.tobytes())
        return buffer.getvalue()

    def gap_after(self, word: str) -> float:
        return {",": self.comma_gap, ".": self.stop_gap}.get(word[-1], self.word_gap)

    def silence(self, seconds: float) -> array:
        return array("h", bytes(2 * int(seconds * self.rate)))

    def word(self, word: str, place: int) -> array:
        count = int(self.letter_seconds * max(2, len("".join(voice_rubric.words_of(word)))) * self.rate)
        turn = 2 * math.pi * self.pitch * (1 + self.swing * math.sin(place)) / self.rate
        edge = self.rate // 100
        limit = voice_rubric.FULL_SCALE - 1
        return array("h", (max(-limit, min(limit, int(limit * self.volume * min(1.0, at / edge, (count - at) / edge)
                                                      * (math.sin(turn * at) + 0.5 * math.sin(2 * turn * at))))) for at in range(count)))


def service_voice(model: str = "", is_expressive: bool | None = None) -> Speaker:
    expressive = expressive_setting(os.environ) if is_expressive is None else is_expressive
    return Voice(model or os.environ.get("VOICE_MODEL", DEFAULT_VOICE_MODEL), expressive)


def candidate_voice(path: str, factory: str) -> Speaker:
    spec = importlib.util.spec_from_file_location("voice_candidate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, factory)()


def named_engine(wanted: str) -> tuple[str, Callable[[], Speaker]]:
    known = {"piper": lambda: service_voice(is_expressive=True), "piper-steady": lambda: service_voice(is_expressive=False),
             STAND_IN: StandInVoice}
    if wanted in known:
        return wanted, known[wanted]
    name, _, source = wanted.partition("=")
    path, _, factory = source.rpartition(":")
    if name and name not in known and source.endswith(".onnx"):
        return name, lambda: service_voice(source)
    if name and name not in known and path.endswith(".py") and factory:
        return name, lambda: candidate_voice(path, factory)
    raise ValueError(f"{wanted!r} is no voice: use {', '.join(known)}, NAME=MODEL.onnx or NAME=FILE.py:FUNCTION")


def named_engines(wanted: list[str]) -> dict[str, Callable[[], Speaker]]:
    named = [named_engine(one) for one in wanted]
    if len(dict(named)) < len(named):
        raise ValueError("each voice needs a name of its own")
    return dict(named)


def ready_voice(start: Callable[[], Speaker]) -> Speaker:
    try:
        voice = start()
        voice.wav(WARM_UP)
    except Exception as error:
        raise NotInstalled(f"{type(error).__name__}: {error}") from error
    return voice


def service_samples(path: Path):
    import numpy

    sys.path.append(str(HERE.parent / "voice" / "tests"))
    from sim_audio import read_phrase

    return (read_phrase(path).clip(-1, 1) * (voice_rubric.FULL_SCALE - 1)).astype(numpy.int16).tobytes()


def moonshine_ears(ear) -> Ears:
    from listening import FRAME_BYTES

    def hear(path: Path) -> str:
        audio, live = service_samples(path), ear.start()
        for start in range(0, len(audio), FRAME_BYTES):
            live.add(audio[start:start + FRAME_BYTES])
        return live.finish(HEARING_SECONDS)

    return Ears("moonshine", hear)


def whisper_ears(name: str) -> Ears:
    from faster_whisper import WhisperModel
    from turn_models import to_float
    from whisper_files import folder_from, source_of

    model = WhisperModel(source_of(name, folder_from(os.environ)), device="cpu", compute_type="int8", local_files_only=True)

    def hear(path: Path) -> str:
        segments, _ = model.transcribe(to_float(service_samples(path)), language="en", beam_size=COMMAND_BEAMS,
                                       condition_on_previous_text=False, without_timestamps=True)
        return " ".join(part.text.strip() for part in segments if part.no_speech_prob < NO_SPEECH_LIMIT).strip()

    return Ears(f"whisper {name}", hear)


def service_ears() -> Ears:
    try:
        import turn_end

        if turn_end.choice(os.environ, "COMMAND_ENGINE", turn_end.COMMAND_ENGINE_CHOICES) == "moonshine":
            ear = turn_end.moonshine_or_none(Path(os.environ.get("MOONSHINE_MODEL", turn_end.DEFAULT_MOONSHINE_MODEL)))
            if ear:
                return moonshine_ears(ear)
        return whisper_ears(os.environ.get("COMMAND_MODEL", DEFAULT_COMMAND_MODEL))
    except Exception as error:
        raise NotInstalled(f"{type(error).__name__}: {error}") from error


def spoken_chunks(said: str) -> list[str]:
    buffer = SentenceBuffer()
    chunks = [chunk for word in said.split() for chunk in buffer.add(f"{word} ")]
    return chunks + buffer.flush()


def joined(sounds: list[voice_rubric.Sound]) -> voice_rubric.Sound:
    if len({sound.rate for sound in sounds}) != 1:
        raise ValueError("the voice changed its sample rate halfway")
    return voice_rubric.Sound(array("h", b"".join(sound.samples.tobytes() for sound in sounds)), sounds[0].rate)


def speak(voice: Speaker, said: str, path: Path, clock: Callable[[], float] = time.perf_counter) -> tuple[voice_rubric.Sound, float]:
    first, *rest = spoken_chunks(said)
    began = clock()
    opening = voice.wav(first)
    making_seconds = clock() - began
    sound = joined([voice_rubric.read_sound(wav) for wav in (opening, *map(voice.wav, rest))])
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sound.rate)
        writer.writeframes(sound.samples.tobytes())
    return sound, making_seconds


def score_sentence(voice: Speaker, ears: Ears | None, text: str, path: Path, clock: Callable[[], float] = time.perf_counter) -> dict:
    said = in_words(text)
    try:
        sound, making_seconds = speak(voice, said, path, clock)
        sound.loud_level
    except Exception as error:
        return {"text": text, "heard": None, "parts": voice_rubric.failed_parts(ears is not None), "error": f"{type(error).__name__}: {error}"}
    heard, problem = None, ""
    if ears:
        try:
            heard = ears.hear(path)
        except Exception as error:
            problem = f"the recogniser failed, {type(error).__name__}: {error}"
    return {"text": text, "heard": heard, "parts": voice_rubric.score_sound(sound, said, heard, making_seconds), "error": problem}


def score_voice(name: str, voice: Speaker, ears: Ears | None, folder: Path) -> dict:
    sentences = []
    for number, (label, text) in enumerate(SENTENCES.items(), start=1):
        sentences.append({"sentence": label, **score_sentence(voice, ears, text, folder / f"{number:02d}.wav")})
    return {"voice": name, "sentences": sentences}


def points(score: float | None) -> str:
    return "not run" if score is None else f"{score:.0f}"


def table(results: list[dict]) -> str:
    ranked = [result for result in results if result["voice"] != STAND_IN]
    rows = list(zip(*(result["sentences"] for result in ranked)))
    shared = dict(zip((result["voice"] for result in ranked), zip(*map(only_shared, rows))))
    scores = [voice_rubric.part_scores(shared.get(result["voice"], result["sentences"])) for result in results]
    counts = shared_counts(rows)
    is_ranked = len(ranked) < 2 or all(count >= SHARED_ENOUGH * possible for count, possible in counts.values())
    totals = [points(voice_rubric.total(score)) if is_ranked or result["voice"] == STAND_IN else "not ranked"
              for result, score in zip(results, scores)]
    cells = [["part", "of", *(result["voice"] for result in results)], ["---"] * (len(results) + 2)]
    cells += [[part.name, str(part.weight), *(points(score[part.name]) for score in scores)] for part in PARTS]
    cells.append(["all", "100", *totals])
    lines = [f"| {' | '.join(row)} |" for row in cells]
    lines += [f"{name}: scored on the {count} of {possible} sentences where every voice has a score"
              for name, (count, possible) in counts.items() if count < possible]
    if not is_ranked:
        lines.append("No ranking: too few sentences are shared by every voice.")
    elif len(ranked) > 1:
        charged = dict(zip(shared, zip(*map(with_lost_words, rows))))
        lines += [f"{name}: {count} of {len(rows)} sentences lost, because the recogniser failed on them; they count as nothing in the ranking"
                  for name, sentences in charged.items() if (count := sum(sentence["lost"] for sentence in sentences))]
        lines.append(front_runner(charged))
    return "\n".join(lines)


def front_runner(shared: dict[str, tuple[dict, ...]]) -> str:
    first, second = sorted(shared, key=lambda name: voice_rubric.total(voice_rubric.part_scores(shared[name])), reverse=True)[:2]
    if voice_rubric.WHOLE in voice_rubric.clear_changes(shared[second], shared[first]):
        return f"{first} is ahead of {second}. {CHANCE_NOTE}"
    return f"no clear difference between {first} and {second}. {CHANCE_NOTE}"


def only_shared(row: tuple[dict, ...], skipped: frozenset[str] = frozenset()) -> tuple[dict, ...]:
    shared = {part.name for part in PARTS if part.name not in skipped and all(one["parts"][part.name]["score"] is not None for one in row)}
    return tuple({"parts": {part.name: one["parts"][part.name] if part.name in shared else {"value": None, "score": None} for part in PARTS}}
                 for one in row)


def with_lost_words(row: tuple[dict, ...]) -> tuple[dict, ...]:
    is_heard = any(one["parts"]["words"]["score"] is not None for one in row)
    charged = []
    for one, shared in zip(row, only_shared(row)):
        words = one["parts"]["words"]
        is_lost = is_heard and words["score"] is None
        charged.append({"parts": {**shared["parts"], "words": {"value": None, "score": 0.0} if is_lost else words}, "lost": is_lost})
    return tuple(charged)


def is_shared(found: list[dict]) -> bool:
    has_a_sound = len(found) == 1 or any(one["value"] is not None for one in found)
    return has_a_sound and all(one["score"] is not None for one in found)


def shared_counts(rows: list[tuple[dict, ...]]) -> dict[str, tuple[int, int]]:
    counts = {}
    for part in PARTS:
        found = [[one["parts"][part.name] for one in row] for row in rows]
        measured = [any(one["value"] is not None for one in row) for row in found]
        possible = len(rows) if part.name == "words" and any(measured) else sum(measured)
        counts[part.name] = (sum(map(is_shared, found)), possible)
    return counts


def shared_sentences(before: dict, after: dict, skipped: frozenset[str]) -> list[tuple[str, dict, dict]]:
    earlier = {sentence["sentence"]: sentence for sentence in before["sentences"]}
    return [(sentence["sentence"], *only_shared((earlier[sentence["sentence"]], sentence), skipped)) for sentence in after["sentences"]
            if earlier.get(sentence["sentence"], {}).get("text") == sentence["text"]]


def measured_text(part: voice_rubric.Part, found: list[dict]) -> str:
    value = voice_rubric.average(one["value"] for one in found)
    failed = sum(one["value"] is None and one["score"] is not None for one in found)
    if value is None:
        return "no sound"
    return f"{value:.1f}{part.unit}" + (f" ({failed} failed)" if failed else "")


def worse_line(part: voice_rubric.Part, shared: list[tuple[str, dict, dict]]) -> str:
    falls = {label: old["parts"][part.name]["score"] - new["parts"][part.name]["score"] for label, old, new in shared
             if old["parts"][part.name]["score"] is not None}
    named = [label for label in sorted(falls, key=falls.get, reverse=True) if falls[label] > 0][:MOST_NAMED]
    was, now = (measured_text(part, [one["parts"][part.name] for one in side]) for side in list(zip(*shared))[1:])
    return f"{part.worse}: {was} before, {now} now, most of all in: {', '.join(named)}."


def shared_text(before: dict, after: dict, shared: list[tuple[str, dict, dict]]) -> str:
    heard = sum(old["parts"]["words"]["score"] is not None for _, old, _ in shared)
    most = max(len(before["sentences"]), len(after["sentences"]))
    return f"on {len(shared)} of {most} sentences" + (f", words on {heard}" if 0 < heard < len(shared) else "")


def comparison(before: dict, after: dict, skipped: frozenset[str]) -> list[str]:
    shared = shared_sentences(before, after, skipped)
    if not shared:
        return ["no sentence in common, so nothing to compare"]
    sides = list(zip(*shared))[1:]
    old, new = map(voice_rubric.part_scores, sides)
    clear = voice_rubric.clear_changes(*sides)
    totals = [points(voice_rubric.total(scores)) for scores in (old, new)]
    unmeasured = [part.name for part in PARTS if old[part.name] is None]
    lines = [f"{totals[0]} -> {totals[1]} of 100, {shared_text(before, after, shared)}" + (f", without {', '.join(unmeasured)}" if unmeasured else "")
             + ("" if voice_rubric.WHOLE in clear else ", no clear difference overall")]
    worse = [worse_line(part, shared) for part in PARTS if part.name in clear and old[part.name] - new[part.name] >= WORSE_POINTS]
    return lines + (worse or [f"no part got worse by {WORSE_POINTS:.0f} points or more beyond chance"])


def compare_text(before: dict, after: dict) -> str:
    earlier = {result["voice"]: result for result in before["results"]}
    skipped = frozenset({"words"} if before["model"] != after["model"] else ())
    lines = [f"words are left out: heard by {before['model']} before and {after['model']} now"] if skipped else []
    for result in after["results"]:
        if result["voice"] in earlier:
            found = comparison(earlier[result["voice"]], result, skipped)
            lines += [f"{result['voice']}: {found[0]}", *(f"  {line}" for line in found[1:])]
    return "\n".join(lines) if any(result["voice"] in earlier for result in after["results"]) else ""


def is_part(found) -> bool:
    return isinstance(found, dict) and all(isinstance(found.get(key, ""), (int, float, type(None))) for key in ("value", "score"))


def is_sentence(found) -> bool:
    return (isinstance(found, dict) and all(isinstance(found.get(key), str) for key in ("sentence", "text"))
            and isinstance(found.get("parts"), dict) and all(is_part(found["parts"].get(part.name)) for part in PARTS))


def load_voices(path: Path) -> dict:
    report = load(path, KIND)
    if report.get("kind") != KIND:
        raise NotAResultFile(f"{path} is not a result file of the {KIND}")
    for result in report["results"]:
        if not (isinstance(result, dict) and isinstance(result.get("voice"), str) and isinstance(result.get("sentences"), list)
                and all(map(is_sentence, result["sentences"]))):
            raise NotAResultFile(f"{path} is damaged or from an older version: not every voice has its sentences and parts")
    return report


def last_run(folder: Path, names: set[str]) -> Path | None:
    for path in sorted(folder.glob(f"{KIND}-*.json"), reverse=True):
        try:
            if names & {result["voice"] for result in load_voices(path)["results"]}:
                return path
        except NotAResultFile as error:
            print(f"passed over: {error}", file=sys.stderr)
    return None


def started_voices(wanted: list[str]) -> tuple[dict[str, Speaker], dict[str, str]]:
    voices, missing = {}, {}
    for name, start in named_engines(wanted).items():
        try:
            voices[name] = ready_voice(start)
        except NotInstalled as error:
            missing[name] = str(error)
    return voices, missing


def print_errors(results: list[dict]) -> None:
    for result in results:
        for sentence in result["sentences"]:
            if sentence["error"]:
                print(f"{result['voice']}, {sentence['sentence']}: {sentence['error']}")


def command_run(options) -> int:
    if options.out and options.out.exists():
        raise ValueError(f"{options.out} exists already; name a new file")
    against = load_voices(options.against) if options.against else None
    voices, missing = started_voices(options.engine or list(DEFAULT_ENGINES))
    if not voices:
        voices = {STAND_IN: StandInVoice()}
    try:
        ears = service_ears() if set(voices) != {STAND_IN} else None
    except NotInstalled as error:
        ears, missing["speech recogniser"] = None, str(error)
    results = []
    with tempfile.TemporaryDirectory(prefix="arty-voice-") as folder:
        for number, (name, voice) in enumerate(voices.items()):
            place = Path(folder) / str(number)
            place.mkdir()
            results.append(score_voice(name, voice, None if name == STAND_IN else ears, place))
    report = {"kind": KIND, "model": ears.name if ears else "no recogniser", "not_run": missing, "results": results}
    print(table(results))
    print_errors(results)
    for name, reason in missing.items():
        print(f"NOT RUN: {name} ({reason})")
    if STAND_IN in voices:
        print(f"{STAND_IN} is made of tones. Its score only shows that the measuring works and says nothing about a real voice.")
    path = options.out or new_path(KIND, "-".join(voices))
    earlier = options.against or last_run(path.parent, set(voices))
    if earlier:
        print(f"\ncompared with {earlier}\n{compare_text(against or load_voices(earlier), report) or 'no voice in common'}\n{CHANCE_NOTE}")
    save(path, report)
    print(f"\nFor your ears, code cannot tell: {' '.join(FOR_YOUR_EARS)}\nMake pairs to listen to with: voice_scores.py pairs VOICE VOICE\nsaved {path}")
    return 1 if missing else 0


def command_compare(options) -> int:
    found = compare_text(load_voices(options.before), load_voices(options.after))
    if not found:
        print("the two files have no voice in common", file=sys.stderr)
        return 2
    print(f"{found}\n{CHANCE_NOTE}")
    return 0


def make_pairs(voices: dict[str, Speaker], folder: Path, shuffle: Callable[[list], None] = random.shuffle) -> None:
    which, lines = {}, [*FOR_YOUR_EARS, ""]
    for number, (label, text) in enumerate(SENTENCES.items(), start=1):
        order = list(voices)
        shuffle(order)
        for side, name in zip("AB", order):
            file_name = f"{number:02d}-{label.replace(' ', '-')}-{side}.wav"
            try:
                speak(voices[name], in_words(text), folder / file_name)
            except Exception as error:
                raise ValueError(f"{name} failed on {label!r}, so no pairs were made ({type(error).__name__}: {error})") from error
            which[file_name] = name
        lines.append(f"{number:02d} {text}")
    (folder / "sentences.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (folder / "which-is-which.json").write_text(json.dumps(which, indent=1) + "\n", encoding="utf-8")


def command_pairs(options) -> int:
    if options.to and options.to.exists() and (not options.to.is_dir() or any(options.to.iterdir())):
        raise ValueError(f"{options.to} is not an empty folder")
    voices, missing = started_voices(options.engines)
    if missing:
        for name, reason in missing.items():
            print(f"NOT RUN: {name} ({reason})", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="arty-voice-") as unfinished:
        make_pairs(voices, Path(unfinished))
        folder = options.to or Path(tempfile.mkdtemp(prefix="arty-voice-pairs-"))
        folder.mkdir(parents=True, exist_ok=True)
        for path in Path(unfinished).iterdir():
            shutil.move(path, folder)
    print(f"{len(SENTENCES)} pairs are in {folder}. Nothing was played. Listen to A and B of each number, then open which-is-which.json.")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=DESCRIPTION)
    commands = top.add_subparsers(dest="command", required=True)
    voices = f"piper, piper-steady, {STAND_IN}, NAME=MODEL.onnx or NAME=FILE.py:FUNCTION (that file is run as you, so use only code you trust)"
    run = commands.add_parser("run", help="score one or more voices side by side")
    run.add_argument("--engine", action="append", help=f"a voice, may be given again: {voices} (default: {' and '.join(DEFAULT_ENGINES)})")
    run.add_argument("--out", type=Path, help="a new result file")
    run.add_argument("--against", type=Path, help="compare with this result file (default: the last run beside the new file)")
    compare = commands.add_parser("compare", help="compare two result files of the voices")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    pairs = commands.add_parser("pairs", help="put pairs of files in a folder, to listen to later")
    pairs.add_argument("engines", nargs=2, metavar="VOICE", help=voices)
    pairs.add_argument("--to", type=Path, help="an empty or new folder (default: a new temporary one)")
    return top


def main(arguments=None) -> int:
    options = parser().parse_args(arguments)
    command = {"run": command_run, "compare": command_compare, "pairs": command_pairs}[options.command]
    try:
        return command(options)
    except KeyboardInterrupt:
        print("\nstopped, nothing was saved", file=sys.stderr)
        return INTERRUPTED
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
