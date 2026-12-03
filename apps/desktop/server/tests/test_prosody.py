import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from process.tts_func import prosody
from process.tts_func.prosody import NEUTRAL, sentence_prosody, split_sentences

LONG_SENTENCE = " ".join(["word"] * 30) + "."


def test_a_plain_statement_is_left_alone():
    assert sentence_prosody("The kettle is on.") == NEUTRAL


def test_a_question_rises_slightly():
    assert 0 < sentence_prosody("Is the kettle on?").pitch <= prosody.MAX_PITCH_SEMITONES


def test_a_quoted_question_still_rises():
    assert sentence_prosody('He asked "is it on?"').pitch > 0


def test_an_exclamation_is_faster_and_brighter():
    result = sentence_prosody("The kettle is on!")
    assert result.speed > 1.0
    assert result.pitch > 0


def test_a_long_sentence_is_slower():
    assert sentence_prosody(LONG_SENTENCE).speed < 1.0


def test_a_list_is_slower():
    assert sentence_prosody("You have milk, eggs, bread and butter to buy.").speed < 1.0


def test_numbered_list_opening_is_slower():
    assert sentence_prosody("First: open the lid.").speed < 1.0


def test_bad_news_is_lower_and_slower():
    result = sentence_prosody("Sorry, that one is not available.")
    assert result.pitch < 0
    assert result.speed < 1.0


def test_glad_news_is_a_touch_brighter():
    assert sentence_prosody("That is great.").pitch > 0


@pytest.mark.parametrize("text", [
    "Wow!!! Sorry, great, first, second, third, fourth, " + " ".join(["word"] * 40) + "!",
    "Really?",
    LONG_SENTENCE,
])
def test_changes_stay_subtle(text):
    result = sentence_prosody(text)
    assert abs(result.speed - 1.0) <= prosody.MAX_SPEED_CHANGE + 1e-9
    assert abs(result.pitch) <= prosody.MAX_PITCH_SEMITONES + 1e-9


def test_text_splits_into_sentences():
    assert split_sentences("Hello there. Is it on? Yes! Fine") == ["Hello there.", "Is it on?", "Yes!", "Fine"]


def test_decimals_do_not_split():
    assert split_sentences("It is 3.5 degrees.") == ["It is 3.5 degrees."]


def test_empty_text_has_no_sentences():
    assert split_sentences("  ") == []


@pytest.mark.parametrize("text,expected", [
    (". Done, the timer is set", [". Done, the timer is set"]),
    ("...", ["..."]),
    ("?! Really. Yes.", ["?! Really.", "Yes."]),
    ("Use e.g. this one. Next.", ["Use e.g. this one.", "Next."]),
    ("That is, i.e. the same. Fine.", ["That is, i.e. the same.", "Fine."]),
    ("The U.K. team won. Good.", ["The U.K. team won.", "Good."]),
    ("Dr. Who is here. Hi.", ["Dr. Who is here.", "Hi."]),
    ("It costs 1.5 pounds. Fine.", ["It costs 1.5 pounds.", "Fine."]),
    ("(See above.) Next.", ["(See above.)", "Next."]),
    ('He said "go." Then left.', ['He said "go."', "Then left."]),
])
def test_sentences_split_only_where_a_sentence_really_ends(text, expected):
    assert split_sentences(text) == expected


def test_at_first_is_not_a_list():
    assert sentence_prosody("At first, I thought so.") == NEUTRAL


def test_a_price_is_not_a_list():
    assert sentence_prosody("It costs 1.5 pounds.") == NEUTRAL


def test_first_at_the_start_still_opens_a_list():
    assert sentence_prosody("First, open the lid.").speed < 1.0
