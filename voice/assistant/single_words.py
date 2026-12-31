import re

SPOKEN_WORD = re.compile(r"[\w']+")


def words_of(text: str) -> list[str]:
    return [word.strip("'") for word in SPOKEN_WORD.findall(text.lower()) if word.strip("'")]
