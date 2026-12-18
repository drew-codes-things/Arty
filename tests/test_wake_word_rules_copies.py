from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAIN_COPY = ROOT / "brain" / "wake_word_rules.py"
COPIES = (ROOT / "voice" / "assistant" / "wake_word_rules.py", ROOT / "apps" / "desktop" / "server" / "process" / "wake_word_rules.py")


def test_the_voice_assistant_and_the_desktop_judge_wake_words_by_the_brains_own_rules():
    for copy in COPIES:
        assert copy.read_bytes() == BRAIN_COPY.read_bytes(), copy
