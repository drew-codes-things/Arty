from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COPIES = (ROOT / "arty-pc" / "page_target.py", ROOT / "apps" / "desktop" / "server" / "process" / "page_target.py")


def test_both_browsers_read_a_target_with_the_brains_own_reader():
    for copy in COPIES:
        assert copy.read_bytes() == (ROOT / "brain" / "page_target.py").read_bytes(), copy
