import importlib.util
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import numpy
import pytest

import voice_guard
import voice_id
import voice_model
import voice_overlap
from listening import FRAME_BYTES
from speaker_match import DIFFERENT, NOT_SURE, SAME, Heard, Levels, VoicePrint, knows_its_own, sentences_agree
from voice_guard import PrintFile, Saved, VoiceGuard
from voice_model import VoiceModel
from voice_overlap import TaughtVoiceOverlap

LEVELS = Levels(same=0.8, different=0.4)
OWNER = b"\x10\x20" * (FRAME_BYTES // 2)
GUEST = b"\x10\x10" * (FRAME_BYTES // 2)
MURMUR = b"\x10\x18" * (FRAME_BYTES // 2)
QUIET = bytes(FRAME_BYTES)
LONG = 90
PAUSE = 20
WHEN = 1_800_000_000
MODELS = Path(__file__).resolve().parents[1] / "models" / "hey-arty"
MEASURE = Path(__file__).resolve().parents[1] / "voice-id" / "measure.py"


class Loud:

    def is_speech(self, frame):
        return any(frame)


def by_loudness(samples):
    level = float(numpy.max(samples))
    towards_guest = min(1.0, max(0.0, (0.2505 - level) / 0.125))
    return numpy.array([[numpy.cos(towards_guest * numpy.pi / 2), numpy.sin(towards_guest * numpy.pi / 2)]] * 3)


def stand_in(name="stand-in", embed=by_loudness, levels=LEVELS):
    return VoiceModel(name, embed, levels, speech=Loud())


def read_out(voice):
    return QUIET * PAUSE + voice * LONG + QUIET * PAUSE


def guard_in(folder, model=None):
    return VoiceGuard(model or stand_in(), PrintFile(folder / "private" / "voice-print.json"), clock=lambda: WHEN)


def taught_guard(folder, is_on=True):
    guard = guard_in(folder)
    assert guard.learn([guard.model.listen(read_out(OWNER))] * 5) == ""
    assert not is_on or guard.switch(True) == ""
    return guard


def test_the_voice_check_is_off_until_it_is_switched_on(tmp_path):
    guard = guard_in(tmp_path)
    assert (guard.is_on, guard.switch(True), guard.is_on) == (False, voice_guard.NOT_TAUGHT, False)
    taught = taught_guard(tmp_path, is_on=False)
    assert not taught.is_on and not guard_in(tmp_path).is_on
    taught.switch(True)
    assert guard_in(tmp_path).is_on


def test_only_the_taught_voice_is_the_same(tmp_path):
    guard = taught_guard(tmp_path)
    assert guard.verdict(OWNER * LONG) == SAME
    assert guard.verdict(GUEST * LONG) == DIFFERENT
    assert guard.verdict(MURMUR * LONG) == NOT_SURE


def test_short_words_and_silence_are_not_sure(tmp_path):
    guard = taught_guard(tmp_path)
    assert guard.verdict(OWNER * 20) == guard.verdict(GUEST * 20) == guard.verdict(QUIET * LONG) == guard.verdict(b"") == NOT_SURE


def test_someone_who_joins_in_at_the_end_is_not_the_taught_voice(tmp_path):
    assert taught_guard(tmp_path).verdict(OWNER * 134 + GUEST * 67) == NOT_SURE


def test_the_print_is_private_and_holds_no_sound_and_no_words(tmp_path):
    guard = taught_guard(tmp_path)
    saved = json.loads(guard.file.path.read_text(encoding="utf-8"))
    assert set(saved) == {"on", "model", "vector", "knows_its_own", "when"}
    assert len(saved["vector"]) == 2
    assert os.name == "nt" or guard.file.path.stat().st_mode & 0o777 == 0o600
    assert "vector" not in guard.status() and saved["when"] == guard.status()["taught"] == WHEN


def test_forgetting_removes_the_file_and_the_switch_and_it_can_be_taught_again(tmp_path):
    guard = taught_guard(tmp_path)
    guard.forget()
    assert not guard.file.path.exists() and list(guard.file.path.parent.iterdir()) == []
    assert not guard.is_on and guard.switch(True) == voice_guard.NOT_TAUGHT
    assert guard.learn([guard.model.listen(read_out(GUEST))] * 5) == ""
    assert guard.switch(True) == "" and guard.verdict(GUEST * LONG) == SAME


def test_hearing_voices_never_changes_the_print(tmp_path):
    guard = taught_guard(tmp_path)
    before = guard.file.path.read_bytes()
    for voice in (GUEST, MURMUR, OWNER) * 5:
        guard.verdict(voice * LONG)
    assert guard.file.path.read_bytes() == before


@pytest.mark.parametrize("damage", ["", "[]", "{}", '{"on": "no"}', '{"on": true, "knows_its_own": true, "model": "stand-in", "vector": [], "when": 1}',
                                    '{"on": true, "knows_its_own": true, "model": "stand-in", "vector": [NaN], "when": 1}',
                                    '{"on": true, "knows_its_own": true, "model": "stand-in", "vector": [0, 0], "when": 1}',
                                    '{"on": true, "knows_its_own": true, "model": "stand-in", "vector": [1, 0], "when": Infinity}',
                                    '{"on": true, "knows_its_own": true, "model": "stand-in", "vector": [1, 0], "when": 1e300}',
                                    '{"on": true, "knows_its_own": true, "model": "stand-in", "vector": [1, 0], "when": -1}', "[" * 100_000,
                                    '{"on": "no", "knows_its_own": true, "model": "stand-in", "vector": [1, 0], "when": 1}'])
def test_a_damaged_file_follows_nobody_until_the_voice_is_taught_again(tmp_path, damage):
    path = taught_guard(tmp_path).file.path
    path.write_text(damage, encoding="utf-8")
    guard = guard_in(tmp_path)
    assert guard.status() == {"available": True, "taught": 0, "on": True, "kept": True, "note": voice_guard.UNREADABLE}
    assert guard.switch(True) == guard.switch(False) == voice_guard.UNREADABLE and guard.is_on
    assert guard.verdict(OWNER * LONG) == NOT_SURE
    assert [guard.words_when_not_sure("usual") for _ in range(2)] == [voice_guard.LEARN_AGAIN, ""]
    assert guard.learn([guard.model.listen(read_out(OWNER))] * 5) == ""
    assert guard.status() == {"available": True, "taught": WHEN, "on": True, "kept": True, "note": ""}
    assert guard_in(tmp_path).is_on and guard.words_when_not_sure("usual") == "usual"


def test_a_file_that_may_not_be_read_follows_nobody(tmp_path, monkeypatch):
    path = taught_guard(tmp_path).file.path

    def refused(self, encoding=None):
        raise PermissionError(str(self))

    monkeypatch.setattr(type(path), "read_text", refused)
    guard = guard_in(tmp_path)
    assert guard.is_on and guard.verdict(OWNER * LONG) == NOT_SURE


def test_a_poor_lesson_over_a_damaged_file_does_not_switch_the_check_off(tmp_path, monkeypatch):
    path = taught_guard(tmp_path).file.path
    path.write_text("{}", encoding="utf-8")
    guard = guard_in(tmp_path)
    monkeypatch.setattr(voice_guard, "knows_its_own", lambda *details: False)
    assert guard.learn([guard.model.listen(read_out(OWNER))] * 5) == voice_guard.CANNOT_TELL
    assert guard.is_on and path.read_text(encoding="utf-8") == "{}"


def test_what_a_crash_left_of_the_print_is_removed_at_the_next_start_and_when_it_is_forgotten(tmp_path):
    guard = taught_guard(tmp_path)
    staged = []

    def crash(source, target):
        staged.append(Path(source))
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(voice_guard.os, "replace", crash)
        patched.setattr(Path, "unlink", lambda self, missing_ok=False: None)
        with pytest.raises(KeyboardInterrupt):
            guard.switch(False)
    assert staged[0].exists()
    assert guard_in(tmp_path).is_on and list(guard.file.path.parent.iterdir()) == [guard.file.path]
    staged[0].write_text("left", encoding="utf-8")
    guard.forget()
    assert list(guard.file.path.parent.iterdir()) == []


def test_a_damaged_file_can_be_forgotten_even_when_the_sound_model_is_refused(tmp_path):
    path = taught_guard(tmp_path).file.path
    path.write_text("{}", encoding="utf-8")
    refused = stand_in()
    refused.problem = voice_model.NOT_MEASURED
    guard = guard_in(tmp_path, refused)
    assert (guard.status()["available"], guard.status()["kept"]) == (False, True)
    guard.forget()
    assert not path.exists() and guard.status()["kept"] is False


def test_a_print_that_cannot_be_put_in_place_leaves_nothing_behind(tmp_path, monkeypatch):
    guard, modes = taught_guard(tmp_path), []
    before = guard.file.path.read_bytes()
    monkeypatch.setattr(voice_guard.os, "chmod", lambda path, mode: modes.append(mode))

    def full(staged, path):
        raise OSError("disk full")

    monkeypatch.setattr(voice_guard.os, "replace", full)
    with pytest.raises(OSError):
        guard.switch(False)
    assert modes == [0o600] and guard.is_on
    assert list(guard.file.path.parent.iterdir()) == [guard.file.path] and guard.file.path.read_bytes() == before


def test_a_lesson_with_too_little_speech_is_not_learned(tmp_path):
    guard = guard_in(tmp_path)
    assert guard.model.listen(QUIET * LONG) == Heard((), 0.0)
    short = [guard.model.listen(QUIET * PAUSE + OWNER * 20 + QUIET * PAUSE)] * 5
    assert guard.learn(short) == voice_guard.CANNOT_TELL and not guard.file.path.exists()


def overlap_with(judge_voice, words=None):
    return TaughtVoiceOverlap(judge_voice, b"", "", words)


def test_a_voice_over_her_is_known_before_it_ends_and_judged_after_five_seconds_at_most():
    known, unknown = overlap_with(lambda audio: SAME), overlap_with(lambda audio: DIFFERENT)
    for _ in range(voice_overlap.FIRST_LOOK_FRAMES):
        known.hear(OWNER, True)
        unknown.hear(GUEST, True)
    assert (known.verdict, known.is_someone_else) == (voice_overlap.STOP, False)
    assert (unknown.verdict, unknown.is_someone_else) == (voice_overlap.UNDECIDED, False)
    for _ in range(voice_overlap.LAST_LOOK_FRAMES - voice_overlap.FIRST_LOOK_FRAMES):
        unknown.hear(GUEST, True)
    assert (unknown.verdict, unknown.is_someone_else) == (voice_overlap.GO_ON, True)


def test_the_taught_voice_is_never_someone_else_when_it_ends():
    overlap = overlap_with(lambda audio: SAME)
    for _ in range(voice_overlap.QUIET_FRAMES):
        overlap.hear(QUIET, False)
    assert overlap.is_finished and not overlap.is_someone_else


def in_noise(voice, db, seed):
    signal = numpy.frombuffer(read_out(voice), dtype="<i2").astype(float)
    loudness = numpy.sqrt(numpy.mean(numpy.square(numpy.frombuffer(voice, dtype="<i2").astype(float))))
    noise = numpy.random.default_rng(seed).normal(0, loudness * 10 ** (-db / 20), len(signal))
    return numpy.clip(signal + noise, -32768, 32767).astype("<i2").tobytes()


def always_the_same(samples):
    return numpy.array([[1.0, 0.0]] * 3)


@pytest.mark.parametrize("db, is_learned", [(0, False), (5, False), (10, False), (20, True), (30, True)])
def test_a_lesson_with_noise_behind_the_voice_is_refused(tmp_path, db, is_learned):
    guard = guard_in(tmp_path, stand_in(embed=always_the_same))
    lesson = [guard.model.listen(in_noise(OWNER, db, seed)) for seed in range(5)]
    assert guard.learn(lesson) == ("" if is_learned else voice_guard.TOO_NOISY)
    assert guard.file.path.exists() is is_learned and (guard.switch(True) == "") is is_learned


def test_one_noisy_sentence_is_enough_to_refuse_and_the_known_voice_stays(tmp_path):
    guard = taught_guard(tmp_path)
    before = guard.file.path.read_bytes()
    clear = guard.model.listen(read_out(OWNER))
    assert guard.learn([clear] * 4 + [Heard(clear.pieces, clear.speech_seconds)]) == voice_guard.TOO_NOISY
    assert guard.file.path.read_bytes() == before and guard.verdict(OWNER * LONG) == SAME


def test_a_lesson_with_a_sentence_unlike_the_others_is_refused(tmp_path):
    guard = guard_in(tmp_path)
    like, unlike = Heard(((1.0, 0.0),), 3.0, 30.0), Heard(((0.5, 0.866),), 3.0, 30.0)
    assert guard.learn([like] * 4 + [unlike]) == voice_guard.NOT_ALIKE
    assert not guard.file.path.exists() and guard.switch(True) == voice_guard.NOT_TAUGHT


def test_four_sentences_are_too_few_however_alike_they_are():
    like = Heard(((1.0, 0.0),), 3.0, 30.0)
    for is_enough in (knows_its_own, lambda samples, levels, model: sentences_agree(samples, levels)):
        assert is_enough([like] * 5, LEVELS, "stand-in") and not is_enough([like] * 4, LEVELS, "stand-in")


def carded(folder, sha256=None, sound_model=b"made-up sound model"):
    (folder / "mine.onnx").write_bytes(sound_model)
    card = {"name": "mine", "file": "mine.onnx", "same": 0.8, "different": 0.4, **({"sha256": sha256} if sha256 else {})}
    (folder / voice_model.MODEL_CARD).write_text(json.dumps(card), encoding="utf-8")
    model = voice_id.voice_model_from_settings({"VOICE_ID_MODEL": str(folder)}, lambda path: always_the_same)
    model.speech = Loud()
    return model


def test_a_sound_model_counts_only_with_the_file_its_limits_were_measured_with(tmp_path):
    fingerprint = carded(tmp_path).fingerprint
    assert carded(tmp_path, fingerprint).fingerprint == fingerprint
    guard = guard_in(tmp_path, carded(tmp_path, fingerprint))
    lesson = [guard.model.listen(read_out(OWNER))] * 5
    assert (guard.learn(lesson), guard.switch(True), guard.verdict(OWNER * LONG)) == ("", "", SAME)
    for unmeasured in (carded(tmp_path), carded(tmp_path, "0" * 64), carded(tmp_path, fingerprint, b"another sound model")):
        other = guard_in(tmp_path, unmeasured)
        assert other.verdict(OWNER * LONG) == NOT_SURE and other.status()["note"] == voice_model.NOT_MEASURED
        assert other.learn(lesson) == other.switch(True) == voice_model.NOT_MEASURED and not other.status()["available"]
    changed = carded(tmp_path, sound_model=b"another sound model").fingerprint
    assert guard_in(tmp_path, carded(tmp_path, changed, b"another sound model")).verdict(OWNER * LONG) == NOT_SURE


def test_a_voice_that_was_saved_with_an_unmeasured_model_is_not_followed(tmp_path):
    guard = guard_in(tmp_path)
    guard.file.save(Saved(True, VoicePrint("mine", (1.0, 0.0)), True, WHEN))
    assert guard_in(tmp_path, carded(tmp_path)).verdict(OWNER * LONG) == NOT_SURE
    assert guard_in(tmp_path, stand_in("mine")).verdict(OWNER * LONG) == SAME


def test_the_installed_model_is_refused_by_rule_however_well_a_lesson_goes(tmp_path):
    model = voice_id.spotter_voice_model(MODELS, lambda samples: numpy.ones((1, 4, 1, 96)))
    model.speech = Loud()
    lesson = [model.listen(read_out(OWNER))] * 5
    assert knows_its_own(lesson, model.levels, model.name)
    guard = guard_in(tmp_path, model)
    assert guard.learn(lesson) == guard.switch(True) == voice_guard.CANNOT_TELL
    assert not guard.is_on and not guard.file.path.exists()


def test_a_model_that_fails_or_is_gone_trusts_nobody(tmp_path):
    taught_guard(tmp_path)

    def broken(samples):
        raise RuntimeError("no model")

    assert guard_in(tmp_path, stand_in(embed=broken)).verdict(OWNER * LONG) == NOT_SURE
    gone = VoiceGuard(None, PrintFile(tmp_path / "private" / "voice-print.json"))
    assert gone.is_on and gone.verdict(OWNER * LONG) == NOT_SURE
    assert gone.switch(False) == "" and not gone.is_on


def test_a_print_of_another_sound_model_has_to_be_taught_again(tmp_path):
    taught_guard(tmp_path)
    guard = guard_in(tmp_path, stand_in("newer"))
    assert guard.verdict(OWNER * LONG) == NOT_SURE
    assert guard.switch(True) == voice_guard.OTHER_MODEL


def test_a_model_that_cannot_tell_the_owner_cannot_be_switched_on(tmp_path):
    guard = guard_in(tmp_path, stand_in(levels=Levels(same=0.9, different=-0.5)))
    mixed = [guard.model.listen(read_out(voice)) for voice in (OWNER, MURMUR, GUEST, OWNER, GUEST)]
    assert guard.learn(mixed) == voice_guard.CANNOT_TELL
    assert guard.switch(True) == voice_guard.CANNOT_TELL and not guard.is_on


def test_a_poor_second_lesson_keeps_the_voice_that_is_in_use(tmp_path):
    guard = taught_guard(tmp_path)
    mixed = [guard.model.listen(read_out(voice)) for voice in (OWNER, GUEST, GUEST, OWNER, MURMUR)]
    assert guard.learn(mixed) == voice_guard.KEPT_THE_OLD
    assert guard.is_on and guard.verdict(OWNER * LONG) == SAME


def test_the_installed_model_says_it_cannot_tell_voices_rather_than_guess():
    levels = voice_id.spotter_voice_model(MODELS, by_loudness).levels
    highest_score_of_another_voice, lowest_score_of_the_owner = 0.84, -0.026
    assert levels.same > highest_score_of_another_voice and levels.different < lowest_score_of_the_owner


def test_the_vectors_are_scaled_with_the_numbers_of_the_installed_model():
    model = voice_id.spotter_voice_model(MODELS, lambda samples: numpy.zeros((1, 4, 1, 96), dtype=numpy.float32))
    vector = model.vector(numpy.zeros(16000, dtype=numpy.float32))
    assert len(vector) == 96 and any(vector)


def test_a_model_of_your_own_comes_with_its_own_levels(tmp_path):
    (tmp_path / voice_model.MODEL_CARD).write_text(json.dumps({"name": "mine", "file": "../mine.onnx", "same": 0.7, "different": 0.3}))
    loaded = []

    def load(path):
        loaded.append(path)
        return by_loudness

    model = voice_id.voice_model_from_settings({"VOICE_ID_MODEL": str(tmp_path)}, load)
    assert (model.name, model.levels, loaded) == ("mine", Levels(0.7, 0.3), [tmp_path / "mine.onnx"])


def test_a_missing_model_means_no_voice_check(tmp_path):
    assert voice_id.voice_model_from_settings({"VOICE_ID_MODEL": str(tmp_path)}) is None
    assert voice_id.voice_model_from_settings({"WAKE_SPOTTER_MODEL": str(tmp_path)}, lambda path: by_loudness) is None


def measure_of_the_voices():
    spec = importlib.util.spec_from_file_location("measure_of_the_voices", MEASURE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_suggested_levels_never_call_another_voice_the_owner():
    measure = measure_of_the_voices()
    overlapping = measure.suggested_levels([0.5, 0.9], [0.1, 0.7], 2.0)
    apart = measure.suggested_levels([0.8, 0.9], [0.1, 0.3], 2.0)
    assert (overlapping.same, overlapping.different) == (0.72, 0.48)
    assert (apart.same, apart.different) == (0.78, 0.32)


def closeness_of(measure, own, others):
    heard = [("ann", Heard(((score, (1 - score ** 2) ** 0.5),), 2.0)) for score in own]
    heard += [("ben", Heard(((score, (1 - score ** 2) ** 0.5),), 2.0)) for score in others]
    return measure.closeness_to_each({"ann": VoicePrint("stand-in", (1.0, 0.0))}, heard, LEVELS)


def test_the_levels_for_one_in_so_many_tries_let_no_more_through():
    measure = measure_of_the_voices()
    others = [0.1] * 197 + [0.5, 0.6, 0.7]
    case = closeness_of(measure, [0.9] * 199 + [0.3], others)
    strict, loose = measure.levels_for([case], 200, 2.0), measure.levels_for([case], 100, 2.0)
    assert (strict.same, loose.same) == (0.605, 0.505)
    assert case.share(SAME, strict, False) == 0.005 and case.share(DIFFERENT, strict, True) <= 0.005


def test_the_worst_case_sets_the_levels():
    measure = measure_of_the_voices()
    easy, hard = closeness_of(measure, [0.9], [0.1]), closeness_of(measure, [0.6], [0.4])
    levels = measure.levels_for([easy, hard], 200, 2.0)
    assert 0.4 < levels.same <= 0.405 and levels.different < 0.6


@pytest.mark.parametrize("levels", [LEVELS, Levels(0.6, 0.5), Levels(0.95, 0.1), Levels(0.8, 0.4, 3.0)])
def test_the_table_counts_the_answers_the_voice_check_gives(levels):
    measure, numbers = measure_of_the_voices(), numpy.random.default_rng(0)
    taught = VoicePrint("stand-in", (1.0, 0.0, 0.0))
    heard = [Heard(tuple(map(tuple, numbers.normal((1, 0, 0), 0.6, (1 + index % 3, 3)))), 2.0 + index % 2) for index in range(60)]
    case = measure.closeness_to_each({"ann": taught}, [("ann", each) for each in heard], levels)
    answers = [measure.decide(taught, each, levels, "stand-in") for each in heard]
    for answer in (SAME, NOT_SURE, DIFFERENT):
        assert case.share(answer, levels, True) == pytest.approx(answers.count(answer) / len(heard))


def test_the_first_seconds_of_speech_are_cut_and_noise_is_as_loud_as_asked():
    measure = measure_of_the_voices()
    cut = measure.first_speech(QUIET * 10 + OWNER * 200, 2, Loud())
    assert stand_in().listen(cut).speech_seconds == pytest.approx(2.0, abs=0.1)
    assert measure.first_speech(OWNER * 20, 2, Loud()) is None
    clean = numpy.frombuffer(OWNER * LONG, dtype="<i2").astype(float)
    noise = numpy.frombuffer(measure.in_noise(OWNER * LONG, 15, numpy.random.default_rng(0)), dtype="<i2") - clean
    assert 10 * numpy.log10(numpy.square(clean).mean() / numpy.square(noise).mean()) == pytest.approx(15, abs=0.2)


def test_the_suggested_levels_are_the_strictest_of_many_halves_of_the_people():
    measure, count = measure_of_the_voices(), 6
    closeness = numpy.full((count, count), 0.1) + 0.8 * numpy.eye(count)
    closeness[0, 1] = 0.6
    case = measure.Closeness(numpy.eye(count, dtype=bool), numpy.ones((count, count), dtype=bool), closeness, closeness, closeness)
    apart = [levels.same for half in ([0, 2, 3], [0, 1, 2]) for levels in [measure.levels_for([case.among(numpy.array(half))], 200, 2.0)]]
    assert apart == [0.105, 0.605]
    assert measure.levels_that_hold_for_others({"made up": case}, count, 200, 2.0).same == 0.605
