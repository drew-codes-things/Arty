import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAIN_COPY = ROOT / "brain" / "click_rules.py"
COPIES = (ROOT / "arty-pc" / "click_rules.py", ROOT / "apps" / "desktop" / "server" / "process" / "click_rules.py")
sys.path.insert(0, str(BRAIN_COPY.parent))
import click_rules  # noqa: E402
import content_screen  # noqa: E402
import look_alikes  # noqa: E402


def test_both_browsers_judge_a_press_by_the_brains_own_rules():
    for copy in COPIES:
        assert copy.read_bytes() == BRAIN_COPY.read_bytes(), copy


def test_the_shipped_settings_hold_the_same_words():
    rules = json.loads((ROOT / "brain" / "brain.json").read_text())["approval"]
    assert (tuple(rules["commit_words"]), tuple(rules["money_words"])) == (click_rules.COMMIT_WORDS, click_rules.MONEY_WORDS)


def test_letters_that_look_alike_are_read_as_the_brain_reads_them():
    known = {**click_rules.LOOK_ALIKES, **click_rules.DRESSED}
    for table in (content_screen.LOOK_ALIKES, look_alikes.MORE_LOOK_ALIKES):
        assert {letter: known.get(letter) for letter in table} == table


def test_every_word_that_acts_is_found_whatever_stands_around_it():
    for word in (*click_rules.ACTING_WORDS, *click_rules.ACTING_PARTS):
        for text in (word, word.upper(), f"safely {word} it now", f"{word}!", f"\u200b{word[0]}\u200d{word[1:]}"):
            assert click_rules.tells_an_act(text), text
    for text in ("Read more", "Next page", "Show details", "Log about gardens", "Sender", "Weekend", "\u8a73\u7d30", ""):
        assert not click_rules.tells_an_act(text), text


def test_the_rules_reach_the_browser_on_the_pc():
    assert "click_rules.py" in (ROOT / "arty-pc" / "setup-browser").read_text()
    assert "arty-pc/click_rules.py" in (ROOT / "deploy.sh").read_text()
