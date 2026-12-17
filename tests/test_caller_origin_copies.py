from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAIN_COPY = ROOT / "brain" / "caller_origin.py"
VOICE_COPIES = (ROOT / "voice" / "hub" / "caller_origin.py", ROOT / "voice" / "assistant" / "caller_origin.py")
BUCKET_COPIES = (ROOT / "voice" / "hub" / "caller_bucket.py", ROOT / "voice" / "assistant" / "caller_bucket.py")


def test_the_voice_hub_and_the_headset_server_carry_the_brains_own_copy():
    for copy in VOICE_COPIES:
        assert copy.read_bytes() == BRAIN_COPY.read_bytes(), copy


def test_the_voice_hub_and_the_headset_server_count_callers_the_same_way():
    assert BUCKET_COPIES[0].read_bytes() == BUCKET_COPIES[1].read_bytes()
