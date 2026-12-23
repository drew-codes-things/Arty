import math
from typing import NamedTuple

import writing_habits
from own_writing import WORD, OwnWords
from writing_habits import (BRACKETS, COLONS, COMMAS, CONTRACTIONS, DASHES, EMOJI, EXCLAMATION_MARKS, FAR_OFF, HABITS,
                            LENGTH_SPREAD, LONG_WORDS, OPEN_ENDS, QUESTION_MARKS, SENTENCE_LENGTH, SMALL_STARTS, TRAILING_DOTS)

MOST_DIFFERENCES = 3
NOTICEABLE_STEPS = 1.6
RARE_PER_HUNDRED = 0.3
OFTEN_PER_HUNDRED = 1.0
USUAL_SHARE = 0.5
MOST_SMALL_WORDS = 8
MOST_UNUSED_WORDS = 6
MUCH_LONGER, TWICE, HALF, MUCH_SHORTER = 2.6, 1.7, 0.62, 0.38
EVEN_SPREAD = 0.6
SHORTENED, SPELLED_OUT = 0.7, 0.3
SMALL_START_SHARE = 0.4
NOUNS = {EXCLAMATION_MARKS: "exclamation marks", QUESTION_MARKS: "question marks", COMMAS: "commas", DASHES: "dashes",
         COLONS: "colons and semicolons", TRAILING_DOTS: "trailing dots", BRACKETS: "brackets", EMOJI: "emoji"}
MORE_AND_LESS = {
    LENGTH_SPREAD: (("your sentences are all much the same length, and these jump between short and long",
                     "Keep the sentences about the same length."),
                    ("you mix short and long sentences, and these are all about the same length",
                     "Mix short and long sentences.")),
    LONG_WORDS: (("it uses longer words than you do", "Use shorter, plainer words."),
                 ("you use longer words than this does", "Use some longer, more formal words.")),
    CONTRACTIONS: (("you usually spell words out (do not, it is), and this shortens them",
                    "Spell words out: write do not and it is, not don't and it's."),
                   ("you usually shorten words (don't, it's), and this spells them out",
                    "Shorten words the way people talk: don't, it's, I'm.")),
    SMALL_STARTS: (("you start sentences with a capital letter, and this often doesn't", "Start sentences with a capital letter."),
                   ("you often start sentences with a small letter, and this doesn't", "")),
    OPEN_ENDS: (("you end your lines with a full stop, and this often doesn't", "End sentences with a full stop."),
                ("you often leave the full stop off, and this doesn't", ""))}


class Difference(NamedTuple):
    habit: str
    steps: float
    words: str
    advice: str


class Comparison(NamedTuple):
    distance: float
    differences: list[Difference]
    uses_a_word_never_used: bool

    def is_far_off(self) -> bool:
        return self.distance >= FAR_OFF or self.uses_a_word_never_used


def length_words(ratio: float) -> str:
    if ratio >= TWICE:
        return "the sentences are more than twice as long as yours" if ratio >= MUCH_LONGER else \
            "the sentences are about twice as long as yours"
    if ratio <= HALF:
        return "the sentences are less than half as long as yours" if ratio <= MUCH_SHORTER else \
            "the sentences are about half as long as yours"
    return f"the sentences are {'longer' if ratio > 1 else 'shorter'} than yours usually are"


def described_difference(habit: str, own: float, here: float, steps: float) -> Difference:
    if habit == SENTENCE_LENGTH:
        return Difference(habit, steps, length_words(math.exp(here - own)),
                          f"Make the sentences {'shorter' if here > own else 'longer'}: about {round(math.exp(own))} words each.")
    if habit in MORE_AND_LESS:
        return Difference(habit, steps, *MORE_AND_LESS[habit][0 if here > own else 1])
    noun = NOUNS[habit]
    if here < own:
        return Difference(habit, steps, f"you use {noun} a good deal more than this does", f"Use more {noun}.")
    if own < RARE_PER_HUNDRED:
        return Difference(habit, steps, f"you hardly ever use {noun}, and this does", f"Use no {noun}.")
    return Difference(habit, steps, f"this has more {noun} than you usually use", f"Use fewer {noun}.")


def habit_differences(profile: dict, reading: writing_habits.Reading, left_out: frozenset) -> list[Difference]:
    found = []
    for habit in HABITS:
        steps = None if habit in left_out else writing_habits.steps_away(profile, reading, habit)
        if steps is not None and abs(steps) >= NOTICEABLE_STEPS:
            found.append(described_difference(habit, writing_habits.usual(profile, habit), reading.habits[habit], abs(steps)))
    return sorted(found, key=lambda difference: -difference.steps)


def confirmed(profile: dict, reading: writing_habits.Reading, named: list[tuple[str, bool]]) -> list[Difference]:
    found = []
    for habit, more in named:
        steps = writing_habits.steps_away(profile, reading, habit)
        if steps and (steps > 0) == more:
            found.append(described_difference(habit, writing_habits.usual(profile, habit), reading.habits[habit], abs(steps)))
    return found


def never_used(profile: dict, reading: writing_habits.Reading) -> list[Difference]:
    used = reading.vocabulary | {word for phrase in (*reading.openings, *reading.closings) for word in phrase.split()}
    return [Difference("never", math.inf, f'you told me you never use "{word}", and this does', f'Do not use the word "{word}".')
            for word in profile["never"] if word in used]


def usual_phrase(counts: dict) -> str:
    phrase = max(counts, key=counts.get, default="")
    return phrase if phrase and counts[phrase] >= USUAL_SHARE * sum(counts.values()) else ""


def phrase_differences(profile: dict, reading: writing_habits.Reading) -> list[Difference]:
    found = []
    for name, here, verb, place in (("openings", reading.openings[:1], "start", "Start"), ("closings", reading.closings[-1:], "sign off", "Sign off")):
        own = usual_phrase(profile[name])
        if own and here and here[0] != own:
            found.append(Difference(name, 0.0, f'you usually {verb} with "{own.capitalize()}", not "{here[0].capitalize()}"',
                                    f'{place} with "{own.capitalize()}".'))
    return found


def unused_words(profile: dict, reading: writing_habits.Reading) -> list[Difference]:
    return [Difference("unused", 0.0, f'"{word}" isn\'t in anything you gave me', f'Do not use the word "{word}".')
            for word in reading.watched if word not in profile["watched"]]


def compared(profile: dict, given: OwnWords, left_out: frozenset = frozenset(), named: tuple = ()) -> Comparison | None:
    reading = writing_habits.read(given)
    if reading.words < writing_habits.FEWEST_WORDS_TO_COMPARE or not writing_habits.is_english_reading(reading):
        return None
    never = never_used(profile, reading)
    noticed = habit_differences(profile, reading, left_out)
    seen = {difference.habit for difference in noticed} | left_out
    noticed += [difference for difference in confirmed(profile, reading, named) if difference.habit not in seen]
    differences = [*never, *noticed, *phrase_differences(profile, reading), *unused_words(profile, reading)]
    return Comparison(writing_habits.distance(profile, reading, left_out), differences[:MOST_DIFFERENCES], bool(never))


def habit_nouns(profile: dict, is_wanted) -> str:
    return ", ".join(noun for habit, noun in NOUNS.items()
                     if (own := writing_habits.usual(profile, habit)) is not None and is_wanted(own))


def shortening_line(share: float | None) -> str:
    if share is None:
        return ""
    if share >= SHORTENED:
        return "You usually shorten words (don't, it's)."
    return "You usually spell words out (do not, it is)." if share <= SPELLED_OUT else "You sometimes shorten words (don't, it's) and sometimes don't."


def length_line(profile: dict) -> str:
    average, spread = (writing_habits.usual(profile, habit) for habit in (SENTENCE_LENGTH, LENGTH_SPREAD))
    if average is None:
        return ""
    varies = spread is not None and math.expm1(spread) > EVEN_SPREAD * math.exp(average)
    return (f"Your sentences are about {round(math.exp(average))} words long, "
            f"{'some much shorter or longer than others' if varies else 'most of them much the same length'}.")


def phrase_line(profile: dict) -> str:
    opening, closing = usual_phrase(profile["openings"]), usual_phrase(profile["closings"])
    parts = [f'start with "{opening.capitalize()}"'] if opening else []
    parts += [f'sign off with "{closing.capitalize()}"'] if closing else []
    return f"You usually {' and '.join(parts)}." if parts else ""


def in_words(profile: dict) -> list[str]:
    small = sorted(profile["small_words"], key=profile["small_words"].get, reverse=True)[:MOST_SMALL_WORDS]
    unused = [word for word in writing_habits.WATCHED_WORDS if word not in profile["watched"]][:MOST_UNUSED_WORDS]
    often, rare = habit_nouns(profile, lambda own: own >= OFTEN_PER_HUNDRED), habit_nouns(profile, lambda own: own < RARE_PER_HUNDRED)
    lines = [length_line(profile), shortening_line(writing_habits.usual(profile, CONTRACTIONS)),
             f"You use a lot of: {often}." if often else "", f"You hardly ever use: {rare}." if rare else "",
             "You often start sentences with a small letter." if (writing_habits.usual(profile, SMALL_STARTS) or 0) >= SMALL_START_SHARE else "",
             phrase_line(profile), f"Small words you use most: {', '.join(small)}." if small else "",
             f"Words you told me you never use: {', '.join(profile['never'])}." if profile["never"] else "",
             f"Words that aren't in anything you gave me: {', '.join(unused)}." if unused else ""]
    return [line for line in lines if line]


def is_one_word(text: str) -> bool:
    return WORD.fullmatch(text) is not None
