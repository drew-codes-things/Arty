from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROOM = ROOT / "voice" / "assistant"
DESKTOP = ROOT / "apps" / "desktop" / "server" / "process" / "asr_func"
SHARED = ("speaker_match", "single_words", "voice_features", "voice_model", "voice_guard", "voice_teaching", "talk_modes")
WORDS_SAID_BY_BOTH = ("SAY_IT_AGAIN", "ONLY_THE_TAUGHT_VOICE", "LEARNED", "STOPPED_TEACHING", "SPOKEN_YES_IS_NO_PROOF")


def constants_of(path):
    return {line.partition(" = ")[0]: line for line in path.read_text(encoding="utf-8").splitlines() if " = " in line}


@pytest.mark.parametrize("name", SHARED)
def test_the_room_and_the_desktop_know_a_voice_by_the_same_code(name):
    desktop_copy = (DESKTOP / f"{name}.py").read_text(encoding="utf-8")
    assert desktop_copy.replace("from process.asr_func.", "from ") == (ROOM / f"{name}.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", WORDS_SAID_BY_BOTH)
def test_the_room_and_the_desktop_say_the_same_to_a_voice(name):
    assert constants_of(DESKTOP / "voice_check.py")[name] == constants_of(ROOM / "voice_gate.py")[name]
