from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PICTURE_COPY = ROOT / "imagegen" / "vram.py"
TALK_COPY = ROOT / "voice" / "duplex" / "vram.py"


def test_pictures_and_the_talking_voice_read_the_card_with_the_same_code():
    assert TALK_COPY.read_bytes() == PICTURE_COPY.read_bytes()
