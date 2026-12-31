from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_desktop_app_puts_calls_together_with_the_brains_own_reader():
    copy = ROOT / "apps" / "desktop" / "server" / "process" / "streamed_calls.py"
    assert copy.read_bytes() == (ROOT / "brain" / "streamed_calls.py").read_bytes()
