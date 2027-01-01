import unicodedata

LEFT_OUT = "\n({count:,} more characters are left out here.)"
JOINER = "\u200d"
LONGEST_JOINED = 64


def note_after(text: str, kept: int) -> str:
    return LEFT_OUT.format(count=len(text) - kept)


def is_half_a_flag(letter: str) -> bool:
    return "\U0001f1e6" <= letter <= "\U0001f1ff"


def goes_with_the_one_before(letter: str) -> bool:
    is_a_skin_colour, is_a_tag = "\U0001f3fb" <= letter <= "\U0001f3ff", "\U000e0020" <= letter <= "\U000e007f"
    return letter == JOINER or is_a_skin_colour or is_a_tag or unicodedata.category(letter).startswith("M")


def splits_a_flag(text: str, at: int) -> bool:
    first = at
    while first > 0 and is_half_a_flag(text[first - 1]):
        first -= 1
    return is_half_a_flag(text[at]) and (at - first) % 2 == 1


def is_between_characters(text: str, at: int) -> bool:
    return text[at - 1] != JOINER and not goes_with_the_one_before(text[at]) and not splits_a_flag(text, at)


def within(text: str, most: int) -> str:
    if len(text) <= most:
        return text
    fits = next((kept for kept in range(most, 0, -1) if kept + len(note_after(text, kept)) <= most), 0)
    kept = next((kept for kept in range(fits, max(fits - LONGEST_JOINED, 0), -1) if is_between_characters(text, kept)), fits)
    return f"{text[:kept]}{note_after(text, kept)}"[:most]
