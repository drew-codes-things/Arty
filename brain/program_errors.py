import os
import re

A_FILE = "the file"
APOSTROPHE = r"(?<=\w)'(?=\w)"
STATE = r"(?:not|no|an?|too|already|missing|damaged|corrupt\w*|empty|truncated|encrypted|broken|invalid|unreadable|unsupported|outside|neither)"
REASON = (rf"(?<!\s)\s+(?:(?:is|was|are|were|has|have) {STATE}|(?:is|was|are|were|has|have|does|do|did|could|ca|wo)n't|(?:does|do|did|can|could|must|will) not|cannot|"
          rf"must be|failed|already exists|not (?:an?|found|supported|valid)|no such)\b")
IN_A_FOLDER = rf"(?:(?!{REASON})[^\\/'\"`:\n]|{APOSTROPHE})"
A_FOLDER = rf"{IN_A_FOLDER}+(?<!\s)[\\/]"
A_NAME_UP_TO_ITS_END = rf"{IN_A_FOLDER}+(?<!\s)(?=['\"`:])"
A_NAME_WITHOUT_SPACES = rf"(?:[^\\/\s'\"`:]|{APOSTROPHE})*"
PATH = re.compile(rf"(?:\b[A-Za-z]:|~)?(?<![\w.])[\\/]{{1,2}}(?:{A_FOLDER})+(?:{A_NAME_UP_TO_ITS_END}|{A_NAME_WITHOUT_SPACES})", re.IGNORECASE)
PLACE_IN_ITS_CODE = re.compile(r" @ \S+$")
FIRST_FRAME = "[0]"


def last_line(told: str, command: list[str], most: int) -> str:
    line = (told.strip().splitlines() or ["unknown error"])[-1]
    given = {argument.removesuffix(FIRST_FRAME) for argument in command}
    for path in sorted(filter(os.path.isabs, given), key=len, reverse=True):
        line = line.replace(path, A_FILE)
    return PLACE_IN_ITS_CODE.sub("", PATH.sub(A_FILE, line))[:most]
