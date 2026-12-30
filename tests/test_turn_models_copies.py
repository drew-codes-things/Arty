from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROOM_COPY = ROOT / "voice" / "assistant" / "turn_models.py"
DESKTOP_COPY = ROOT / "apps" / "desktop" / "server" / "process" / "asr_func" / "turn_models.py"


def test_the_room_and_the_desktop_notice_the_end_of_a_turn_with_the_same_code():
    assert DESKTOP_COPY.read_bytes() == ROOM_COPY.read_bytes()
