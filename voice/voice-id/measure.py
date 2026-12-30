import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assistant"))

from satellite import to_whisper_pcm, wav_to_pcm
from speaker_match import DIFFERENT, MIN_SAMPLES, NOT_SURE, SAME, Heard, Levels, VoicePrint, closeness, decide, is_long_enough, middle_of
from voice_id import VoiceModel, voice_model_from_settings

MARGIN = 0.02
USAGE = "usage: measure.py FOLDER, with at least two people and files named PERSON_NUMBER.wav, the first five to teach the voice"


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


def main() -> None:
    model = voice_model_from_settings(os.environ)
    if len(sys.argv) != 2 or model is None:
        raise SystemExit(USAGE)
    print("\n".join(report(Path(sys.argv[1]), model)))


if __name__ == "__main__":
    main()
