import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import pytest

from pieces import LONGEST_FIRST_CHARS, LONGEST_UNCUT_CHARS, lasts_until_the_rest_is_ready, opening_pieces, pieces_of, seconds_until_ready

WHOLE = None
OPENINGS = [
    ("The front door is locked, so you can go to sleep now.", "The front door is locked,"),
    ("It is raining now. You may want to take the big umbrella with you.", "It is raining now. You may want to take the big umbrella with you."),
    ("Your meeting with Dr. Patel is over, so the afternoon is all yours.", "Your meeting with Dr. Patel is over,"),
    ("It costs \u00a312,500 in total, but the first payment is due next year.", "It costs \u00a312,500 in total, but the first payment is due next year."),
    ("Hello there.", WHOLE),
    ("Okay, the timer is set for ten minutes.", WHOLE),
    ("The whole bill comes to forty pounds and twenty pence at the moment.", WHOLE),
    ("Your next appointment is on Monday, 5 May at the usual place in town.", WHOLE),
    ("There is a message for you from Mr. and Mrs. Smith about the garden fence.", WHOLE),
    ("There is one new message from J. Smith about the results of last week.", WHOLE),
    ("The parcel is going to 48 Example Street, Sampletown by the end of the week.", WHOLE),
    ("Your alarm is set for 7 a.m. on every working day of the coming month.", WHOLE),
    ("The word on the old sign was \"stop, look and listen to the trains\" in red.", WHOLE),
    ("The three numbers you asked me for are 12, 15 and 18 at the moment.", WHOLE),
]
LONG = ("Tomorrow will be mostly dry with some sunny spells, a light breeze from the west, and a high of about twelve degrees in the afternoon. "
        "Take a coat for the evening, as it gets cold quickly once the sun has gone behind the hills. That is all.")
WITHOUT_A_NATURAL_PLACE = "The very old library behind the town hall keeps every single newspaper that was ever printed in this part of the country"


@pytest.mark.parametrize("text,first", OPENINGS)
def test_an_opening_ends_at_a_natural_place_or_stays_whole(text, first):
    assert opening_pieces(text) == ([text] if first in (WHOLE, text) else [first, text[len(first) + 1:]])


@pytest.mark.parametrize("text", [LONG, WITHOUT_A_NATURAL_PLACE, *(text for text, _ in OPENINGS), " ".join(text for text, _ in OPENINGS)])
def test_no_word_is_lost_and_every_piece_can_be_made_in_time(text):
    pieces = pieces_of(text)
    assert " ".join(pieces) == text
    assert max(map(len, pieces)) <= LONGEST_UNCUT_CHARS
    assert max(map(seconds_until_ready, pieces)) < 5


def test_sentences_are_pieces_of_their_own():
    assert pieces_of("It is raining now. You may want an umbrella.") == ["It is raining now.", "You may want an umbrella."]


def test_a_long_sentence_is_cut_at_its_commas():
    assert pieces_of(LONG)[:3] == ["Tomorrow will be mostly dry with some sunny spells,", "a light breeze from the west,",
                                   "and a high of about twelve degrees in the afternoon."]


def test_talking_starts_within_about_three_seconds_on_the_slow_server():
    assert seconds_until_ready(pieces_of(LONG)[0]) < 3


def test_the_wait_follows_what_was_measured_on_the_server():
    assert lasts_until_the_rest_is_ready("x" * 30, "x" * 30)
    assert not lasts_until_the_rest_is_ready("x" * 15, "x" * 30)


@pytest.mark.parametrize("short_form,name", [("Gen.", "Miller"), ("Lt.", "Brown"), ("Mt.", "Hood"), ("vol.", "Two"), ("Fig.", "Three")])
def test_a_short_form_is_no_end_of_a_sentence(short_form, name):
    text = f"The page is about {short_form} {name} in the hall."
    assert pieces_of(text) == [text]


NUMBERS = ", ".join(str(number) for number in range(1, 60))
NAMES = " ".join(["Anna Brown", "Peter Green", "Mary White"] * 12)


@pytest.mark.parametrize("text", ["x" * 300, "7" * 90, NUMBERS, NAMES, f"The numbers are {NUMBERS}.", "0" * 20 + " " + "word " * 40])
def test_what_has_no_place_to_cut_is_cut_all_the_same(text):
    pieces = pieces_of(text)
    assert "".join(pieces).replace(" ", "") == text.replace(" ", "")
    assert max(map(seconds_until_ready, pieces)) < 5 and seconds_until_ready(pieces[0]) < 4


def test_what_has_no_sound_is_left_out():
    assert pieces_of("...") == pieces_of("") == []
    assert pieces_of("... It is off now. ... ! And so is the lamp.") == ["It is off now.", "And so is the lamp."]


def test_the_first_piece_is_short_even_without_a_natural_place():
    assert len(pieces_of(WITHOUT_A_NATURAL_PLACE)[0]) <= LONGEST_FIRST_CHARS
    assert seconds_until_ready("x" * LONGEST_FIRST_CHARS) < 3.5


def test_a_digit_counts_as_the_word_it_is_spoken_as():
    assert seconds_until_ready("7777") == pytest.approx(seconds_until_ready("x" * 20))
