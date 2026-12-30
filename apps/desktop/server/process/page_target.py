import re
import unicodedata
from dataclasses import dataclass

A_CURRENCY = "Sc"
ITEM = re.compile(r"[1-9][0-9]{0,3}")
UNCLEAR = "that target can't be read exactly: give an item's number as plain digits, such as 7, or the words on it"


class UnclearTarget(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    text: str
    is_item: bool


def can_be_misread(words: str) -> bool:
    kinds = {unicodedata.category(character) for character in words}
    is_a_name = any(kind.startswith("L") or kind == A_CURRENCY for kind in kinds)
    return not words or any(kind.startswith("C") or kind.startswith("N") and not is_a_name for kind in kinds)


def read(target) -> Target:
    if not isinstance(target, str):
        raise UnclearTarget(UNCLEAR)
    if ITEM.fullmatch(target):
        return Target(target, True)
    words = " ".join(target.split())
    if can_be_misread(words):
        raise UnclearTarget(UNCLEAR)
    return Target(words, False)
