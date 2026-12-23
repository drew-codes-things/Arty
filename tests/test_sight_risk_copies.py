from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_hub_judges_a_click_by_sight_with_the_brains_own_rules():
    assert (ROOT / "hub" / "sight_risk.py").read_bytes() == (ROOT / "brain" / "sight_risk.py").read_bytes()
