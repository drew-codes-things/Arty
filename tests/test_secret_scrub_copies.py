from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAIN_COPY = ROOT / "brain" / "secret_scrub.py"
HUB_COPY = ROOT / "hub" / "secret_scrub.py"
HUB = ROOT / "hub" / "tool_hub.py"


def test_the_hub_carries_the_brains_own_scrubber():
    assert HUB_COPY.read_bytes() == BRAIN_COPY.read_bytes()


def test_the_hub_scrubs_its_log_and_its_error_answers():
    source = HUB.read_text()
    assert "secret_scrub.guard_logging()" in source
    assert "payload = secret_scrub.scrubbed_value(payload)" in source
