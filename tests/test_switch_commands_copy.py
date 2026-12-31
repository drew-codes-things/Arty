from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_desktop_app_knows_the_commands_by_the_brains_own_rules():
    assert (ROOT / "apps/desktop/server/process/switch_commands.py").read_bytes() == (ROOT / "brain/switch_commands.py").read_bytes()
