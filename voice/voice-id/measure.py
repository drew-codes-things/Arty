import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assistant"))

from satellite import to_whisper_pcm, wav_to_pcm
from speaker_match import DIFFERENT, MIN_SAMPLES, NOT_SURE, SAME, Heard, Levels, VoicePrint, closeness, decide, is_long_enough, middle_of, unit
from voice_id import voice_model_from_settings
from voice_model import FRAME_BYTES, FRAME_MS, SpeechDetector, VoiceModel

MARGIN = 0.02
TEACHING_SECONDS = 4
LENGTHS = (2, 3, 5)
NOISE_DB = 15
SPARE_FRAMES = 2
STEPS = 200
HALVES = 40
FEWEST_PEOPLE_TO_HALVE = 4
USAGE = ("usage: measure.py FOLDER [ONE_IN], with at least two people and files named PERSON_NUMBER.wav, the first five to teach the voice; "
         "with ONE_IN the levels are the strictest of 40 random halves of the people in which another person passes at most once in that many "
         "tries, at 2, 3 and 5 seconds, clean and in noise")


@dataclass(frozen=True)
class Closeness:
    is_owner: numpy.ndarray
    is_long: numpy.ndarray
    whole: numpy.ndarray
    lowest: numpy.ndarray
    highest: numpy.ndarray

    def share(self, answer: str, levels: Levels, is_owner: bool) -> float:
        is_same = self.is_long & (self.whole >= levels.same) & (self.lowest > levels.different)
        is_different = self.is_long & (self.whole <= levels.different) & (self.highest <= levels.different)
        found = {SAME: is_same, DIFFERENT: is_different, NOT_SURE: ~is_same & ~is_different}[answer]
        return float(found[self.is_owner == is_owner].mean())

    def among(self, people: numpy.ndarray) -> "Closeness":
        spoke = self.is_owner[:, people].any(axis=1)
        return Closeness(*(values[spoke][:, people] for values in (self.is_owner, self.is_long, self.whole, self.lowest, self.highest)))


def heard_by_person(folder: Path, model: VoiceModel) -> dict[str, list[Heard]]:
    people: dict[str, list[Heard]] = {}
    for path in sorted(folder.glob("*_*.wav")):
        pcm, rate = wav_to_pcm(path.read_bytes())
        heard = model.listen(to_whisper_pcm(pcm, rate, 2, 1))
        people.setdefault(path.stem.rpartition("_")[0], []).append(heard)
    return people


def compared(people: dict[str, list[Heard]], model: VoiceModel) -> list[tuple[bool, VoicePrint, Heard]]:
    found = []
    for owner, sentences in people.items():
        taught = VoicePrint(model.name, middle_of([piece for heard in sentences[:MIN_SAMPLES] for piece in heard.pieces]))
        found += [(speaker == owner, taught, heard) for speaker, said in people.items() for heard in said[MIN_SAMPLES:]
                  if is_long_enough(heard, model.levels)]
    return found


def scores(tries: list[tuple[bool, VoicePrint, Heard]], is_owner: bool) -> list[float]:
    return [closeness(taught.vector, middle_of(heard.pieces)) for own, taught, heard in tries if own == is_owner]


def suggested_levels(own: list[float], others: list[float], speech_seconds: float) -> Levels:
    different, same = sorted((min(own) - MARGIN, max(others) + MARGIN))
    return Levels(round(min(1.0, same), 3), round(max(-1.0, different), 3), speech_seconds)


def shares(tries: list[tuple[bool, VoicePrint, Heard]], levels: Levels, model: str, is_owner: bool) -> str:
    answers = [decide(taught, heard, levels, model) for own, taught, heard in tries if own == is_owner]
    return ", ".join(f"{answer} {answers.count(answer) / len(answers):.0%}" for answer in (SAME, NOT_SURE, DIFFERENT))


def report(folder: Path, model: VoiceModel) -> list[str]:
    tries = compared(heard_by_person(folder, model), model)
    own, others = scores(tries, True), scores(tries, False)
    if not own or not others:
        raise SystemExit(USAGE)
    levels = suggested_levels(own, others, model.levels.speech_seconds)
    return [f"the owner scored {min(own):.2f} to {max(own):.2f} in {len(own)} tries",
            f"other people scored {min(others):.2f} to {max(others):.2f} in {len(others)} tries",
            f"suggested levels: same {levels.same}, different {levels.different}",
            f"measured with this file: sha256 {model.fingerprint or 'unknown'}",
            f"with those levels, the owner: {shares(tries, levels, model.name, True)}",
            f"with those levels, other people: {shares(tries, levels, model.name, False)}"]


def first_speech(audio: bytes, seconds: float, speech: SpeechDetector) -> bytes | None:
    missing = round(seconds * 1000 / FRAME_MS) + SPARE_FRAMES
    for at in range(0, len(audio) - FRAME_BYTES + 1, FRAME_BYTES):
        missing -= speech.is_speech(audio[at:at + FRAME_BYTES])
        if not missing:
            return audio[:at + FRAME_BYTES]
    return None


def in_noise(audio: bytes, db: float, random: numpy.random.Generator) -> bytes:
    samples = numpy.frombuffer(audio, dtype="<i2").astype(numpy.float64)
    loudness = numpy.sqrt(numpy.mean(numpy.square(samples))) * 10 ** (-db / 20)
    return numpy.clip(samples + random.normal(0, loudness, len(samples)), -32768, 32767).astype("<i2").tobytes()


def sound_by_person(folder: Path) -> dict[str, list[bytes]]:
    people: dict[str, list[bytes]] = {}
    for path in sorted(folder.glob("*_*.wav")):
        people.setdefault(path.stem.rpartition("_")[0], []).append(to_whisper_pcm(*wav_to_pcm(path.read_bytes()), 2, 1))
    return people


def taught_voices(people: dict[str, list[bytes]], model: VoiceModel) -> dict[str, VoicePrint]:
    lessons = {person: [model.listen(first_speech(said, TEACHING_SECONDS, model.speech) or said) for said in sounds[:MIN_SAMPLES]]
               for person, sounds in people.items()}
    return {person: VoicePrint(model.name, middle_of([piece for heard in lesson for piece in heard.pieces])) for person, lesson in lessons.items()}


def closeness_to_each(taught: dict[str, VoicePrint], heard: list[tuple[str, Heard]], levels: Levels) -> Closeness:
    voices = numpy.array([unit(voice.vector) for voice in taught.values()])
    heard = [(person, each) for person, each in heard if each.pieces]
    pieces = [voices @ numpy.array([unit(piece) for piece in each.pieces]).T for _, each in heard]
    return Closeness(numpy.array([[person == owner for owner in taught] for person, _ in heard]),
                     numpy.array([[is_long_enough(each, levels)] * len(taught) for _, each in heard]),
                     numpy.array([voices @ numpy.array(middle_of(each.pieces)) for _, each in heard]),
                     numpy.array([scores.min(axis=1) for scores in pieces]), numpy.array([scores.max(axis=1) for scores in pieces]))


def closeness_in_each_case(people: dict[str, list[bytes]], model: VoiceModel) -> dict[str, Closeness]:
    taught, cases = taught_voices(people, model), {}
    for seconds in LENGTHS:
        random = numpy.random.default_rng(seconds)
        clean = [(person, short) for person, sounds in people.items() for said in sounds[MIN_SAMPLES:]
                 if (short := first_speech(said, seconds, model.speech))]
        if not clean:
            raise SystemExit(USAGE)
        noisy = [(person, in_noise(short, NOISE_DB, random)) for person, short in clean]
        for name, sounds in ((f"{seconds} s, clean", clean), (f"{seconds} s, noise at {NOISE_DB} dB", noisy)):
            cases[name] = closeness_to_each(taught, [(person, model.listen(sound)) for person, sound in sounds], model.levels)
    return cases


def levels_for(cases: Iterable[Closeness], one_in: int, speech_seconds: float) -> Levels:
    cases = list(cases)

    def is_rare(answer: str, is_owner: bool, same: float, different: float) -> bool:
        return all(case.share(answer, Levels(same, different, speech_seconds), is_owner) <= 1 / one_in for case in cases)

    steps = [step / STEPS for step in range(1, STEPS)]
    same = next(step for step in steps if is_rare(SAME, False, step, 0.0))
    different = next((step for step in reversed(steps) if step < same and is_rare(DIFFERENT, True, same, step)), 0.0)
    return Levels(same, different, speech_seconds)


def levels_that_hold_for_others(cases: dict[str, Closeness], count: int, one_in: int, speech_seconds: float) -> Levels:
    if count < FEWEST_PEOPLE_TO_HALVE:
        return levels_for(cases.values(), one_in, speech_seconds)
    random = numpy.random.default_rng(0)
    halves = [random.permutation(count)[:count // 2] for _ in range(HALVES)]
    found = [levels_for([case.among(half) for case in cases.values()], one_in, speech_seconds) for half in halves]
    return Levels(max(levels.same for levels in found), min(levels.different for levels in found), speech_seconds)


def table(folder: Path, model: VoiceModel, one_in: int) -> list[str]:
    people = sound_by_person(folder)
    if len(people) < 2:
        raise SystemExit(USAGE)
    return lines_of_the_table(closeness_in_each_case(people, model), len(people), model, one_in)


def lines_of_the_table(cases: dict[str, Closeness], count: int, model: VoiceModel, one_in: int) -> list[str]:
    levels = levels_that_hold_for_others(cases, count, one_in, model.levels.speech_seconds)
    lines = [f"{count} people, answers with the suggested levels"]
    for name, case in cases.items():
        own, others = (", ".join(f"{answer} {case.share(answer, levels, is_owner):.2%}" for answer in (SAME, NOT_SURE, DIFFERENT))
                       for is_owner in (True, False))
        lines.append(f"{name}: the owner in {case.is_owner.sum()} tries: {own}; other people in {(~case.is_owner).sum()} tries: {others}")
    return [*lines, f"suggested levels: same {levels.same}, different {levels.different}",
            f"measured with this file: sha256 {model.fingerprint or 'unknown'}"]


def main() -> None:
    model = voice_model_from_settings(os.environ)
    if model is None or not (len(sys.argv) == 2 or len(sys.argv) == 3 and sys.argv[2].isdigit() and int(sys.argv[2])):
        raise SystemExit(USAGE)
    folder = Path(sys.argv[1])
    print("\n".join(report(folder, model) if len(sys.argv) == 2 else table(folder, model, int(sys.argv[2]))))


if __name__ == "__main__":
    main()
