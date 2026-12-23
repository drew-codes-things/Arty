import re

import memory_questions
import model_levels

MOST_CORRECTION_CHARS = 200
CORRECTION = re.compile(
    r"^\W*(?:(?:no|nope|nah|sorry|actually|hey|arty)\b\W*)*"
    r"(?:(?:that|this|it)(?:['\u2019]s| is| was)(?: just| still| all)? (?:wrong|incorrect|not (?:right|true|correct))|"
    r"(?:that|this|it) (?:isn['\u2019]?t|wasn['\u2019]?t) (?:right|true|correct)|"
    r"you(?:['\u2019]re| are| were) (?:wrong|mistaken)|you(?:['\u2019]ve)? got (?:that|this|it) wrong|wrong|incorrect)"
    r"(?:\s*[,.!;:-]|\s*$)", re.IGNORECASE)


def feature_corrected(said: str, reply: str) -> str | None:
    if not reply or len(said) > MOST_CORRECTION_CHARS or not CORRECTION.match(said):
        return None
    if memory_questions.is_a_settled_reply(reply):
        return model_levels.ANSWER_READING
    return model_levels.DATES_AND_NUMBERS if re.search(r"\d", said) else model_levels.FACT_CHECKS


def note(said: str, reply: str, model: str) -> None:
    if (feature := feature_corrected(said or "", reply)) is not None:
        model_levels.drop(model, feature, model_levels.CORRECTED_BY_THE_OWNER)
