import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAIN = ROOT / "brain" / "speaking_voice.py"
ROOM = ROOT / "voice" / "assistant" / "spoken_language.py"
SHARED = {"MOSTLY", "MIN_WORD_SCORE", "SCRIPTS_REMEMBERED", "MAYBE_NOT_LATIN", "WORD", "LATIN", "LATIN_WORDS", "LANGUAGES_OF_WORD",
          "script_of", "word_languages", "switches_to_english"}


def shared_parts(path):
    parts = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        name = node.targets[0].id if isinstance(node, ast.Assign) else getattr(node, "name", "")
        if name in SHARED:
            parts[name] = ast.unparse(node)
    return parts


def test_the_room_and_the_brain_guess_a_language_by_the_same_words():
    room = shared_parts(ROOM)
    assert set(room) == SHARED
    assert room == shared_parts(BRAIN)
