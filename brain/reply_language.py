import re

FOREIGN_MIN_WORDS = 30
ENGLISH_SHARE = 0.12
ENGLISH_WORDS = frozenset(
    "the a an and or but of to in on at for with is are was were be been it this that you your i me my we he she they "
    "not no yes can will would should do does did have has had if then so as by from about what which who how there "
    "here just also more some any all one".split())
FENCED = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
WORD = re.compile(r"[^\W\d_]+")


def is_mostly_another_language(text: str, least_words: int = FOREIGN_MIN_WORDS) -> bool:
    words = [word.casefold() for word in WORD.findall(FENCED.sub(" ", text))]
    return len(words) >= least_words and sum(word in ENGLISH_WORDS for word in words) < ENGLISH_SHARE * len(words)
