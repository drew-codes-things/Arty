import ast
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import pytest

import speaker_match
from speaker_match import DIFFERENT, NOT_SURE, SAME, Heard, Levels, TeachingProblem, VoicePrint, decide, fits_with, knows_its_own, print_from

SHARED = json.loads((Path(__file__).parent / "voice_cases.json").read_text(encoding="utf-8"))
LEVELS = Levels(**SHARED["levels"])
TAUGHT = VoicePrint(SHARED["taught"]["model"], tuple(SHARED["taught"]["vector"]))
OWNER, GUEST = (3.0, 4.0, 0.0), (0.0, 0.0, 1.0)
MODEL = "stand-in"


def heard(*pieces, seconds=2.5):
    return Heard(pieces, seconds)


@pytest.mark.parametrize("case", SHARED["cases"], ids=[case["name"] for case in SHARED["cases"]])
def test_the_shared_cases_a_phone_can_run_too(case):
    found = Heard(tuple(tuple(piece) for piece in case["pieces"]), case["speech_seconds"])
    assert decide(TAUGHT, found, LEVELS, case["model"]) == case["answer"]


def test_without_a_taught_voice_nobody_is_known():
    assert decide(None, heard(OWNER), LEVELS, MODEL) == NOT_SURE


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_a_broken_number_is_never_the_taught_voice(bad):
    assert decide(TAUGHT, heard((3.0, bad, 0.0)), LEVELS, MODEL) == NOT_SURE
    assert decide(TAUGHT, heard(OWNER, seconds=float("nan")), LEVELS, MODEL) == NOT_SURE


@pytest.mark.parametrize("same, different, seconds", [(0.4, 0.8, 2.0), (0.5, 0.5, 2.0), (1.2, 0.4, 2.0), (0.8, -1.5, 2.0), (0.8, 0.4, 0.5),
                                                      (float("nan"), 0.4, 2.0)])
def test_levels_that_make_no_sense_are_refused(same, different, seconds):
    with pytest.raises(ValueError):
        Levels(same, different, seconds)


def test_the_print_is_the_middle_of_all_sentences():
    taught = print_from([heard((1.0, 0.0)), heard((0.0, 2.0)), heard((1.0, 0.0)), heard((0.0, 1.0)), heard((1.0, 1.0))], LEVELS, MODEL)
    assert taught.model == MODEL
    assert taught.vector == pytest.approx((0.7071, 0.7071), abs=1e-3)


@pytest.mark.parametrize("samples", [[heard(OWNER)] * 4, [heard(OWNER)] * 4 + [heard(OWNER, seconds=1.0)],
                                     [heard(OWNER)] * 4 + [heard((0.0, 0.0, 0.0))]])
def test_too_few_too_short_or_empty_sentences_make_no_print(samples):
    with pytest.raises(TeachingProblem):
        print_from(samples, LEVELS, MODEL)


def test_a_sentence_of_someone_else_does_not_fit_with_the_others():
    assert fits_with([heard(OWNER)], heard(OWNER), LEVELS)
    assert not fits_with([heard(OWNER)], heard(GUEST), LEVELS)


def test_a_model_that_cannot_tell_the_owner_says_so():
    assert knows_its_own([heard(OWNER)] * 5, LEVELS, MODEL)
    scattered = [heard((1.0, 0.0, 0.0)), heard((0.0, 1.0, 0.0)), heard((0.0, 0.0, 1.0)), heard((1.0, 0.0, 0.0)), heard((0.0, 1.0, 0.0))]
    assert not knows_its_own(scattered, LEVELS, MODEL)


def test_a_different_voice_is_told_apart():
    assert decide(TAUGHT, heard(GUEST), LEVELS, MODEL) == DIFFERENT
    assert decide(TAUGHT, heard(OWNER), LEVELS, MODEL) == SAME


def test_the_decision_needs_no_server_no_model_and_no_file():
    tree = ast.parse(Path(speaker_match.__file__).read_text(encoding="utf-8"))
    imported = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import) for name in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported == {"math", "dataclasses", "typing"}
