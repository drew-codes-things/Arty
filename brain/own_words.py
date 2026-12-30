import re

from quick import PASTED_TEXT_CHARS

MOST_LINE_BREAKS = 3
SPEECH_MARKED = re.compile(r"\u00ab[^\u00bb]*\u00bb|[\"\u201c][^\"\u201d]*[\"\u201d]|(?<![A-Za-z])['\u2018][^'\u2019\n]*['\u2019](?![A-Za-z])")
QUOTED = re.compile(SPEECH_MARKED.pattern + r"|`[^`]*`")
MADE_UP = re.compile(
    r"\b(?:stor(?:y|ies)|poems?|songs?|lyrics?|jokes?|riddles?|novel|scripts?|scenes?|dialogues?|monologues?|screenplay|"
    r"fan ?fic\w*|role-?play\w*|pretend\w*|imagine|characters?|raps?|verses?|chorus|limericks?|haikus?|sketch|"
    r"example sentences?|fictional|made-up|act as|play the part)\b", re.IGNORECASE)
PART_ENDS = re.compile(r"[.!?;,\n]")
SOMEONES_LINE = re.compile(r"^[^\S\n]*(?:>.*|(?!(?:Update|Note|News|Reminder|Also|Btw|Fyi|Arty|Ps|Plan|Today|Tomorrow)\b)"
                           r"[A-Z][a-z]+(?: [A-Z][a-z]+)?:[^\S\n].*|(?:\[?\d{1,2}[:/]\d{2}).*?:.*)$", re.MULTILINE)
JOKING = re.compile(r"\b(?:lol|lmao|rofl|jk|just kidding|only joking|joking|ha(?:ha)+|hehe\w*)\b|[\U0001F602\U0001F923\U0001F61C]|"
                    r"(?<!\S)/[sj]\b", re.IGNORECASE)
WORDS_FOR_SOMEONE = re.compile(
    r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:(?:please|can you|could you|would you|will you)\s+)*"
    r"(?:text|message|e-?mail|reply|respond|tell|send|write|draft|post|tweet|translate|proof-?read|rewrite|reword|rephrase|"
    r"paraphrase|summari[sz]e|correct|repeat|say|read|type|sing|print|echo|caption|put)\b", re.IGNORECASE)
REPORTED = re.compile(
    r"\b(?!i\b)[a-z]+\s+(?:said|says|told me|tells me|wrote|writes|reads|states|reckons|texted|messaged|e-?mailed|asked|goes)\b|\baccording to\b|"
    r"\b(?:e-?mail|text|message|letter|note)\b[^.!?\n]{0,40}\b(?:reads|was|is)\b|"
    r"\b(?:sent|got|received|found) (?:me |us )?(?:this|the following|this (?:message|text|e-?mail|letter|note))\b|"
    r"\b(?!i\b)[a-z]+\s+(?:just )?(?:sent|told|wrote|texted) (?:me|us)\b|"
    r"^[^\w\n]*(?:quote|fwd?|fw|re|subject|from|to|sent|forwarded|the .{1,40}):|^[^\S\n]*[*_]*[a-z]+[*_]*\s*(?::\s*[*_]+\s|[-\u2013\u2014]\s)|^[^\S\n]*['\u2018]\w.*['\u2019][^\S\n]*$",
    re.IGNORECASE | re.MULTILINE)
IS_A_LETTER = re.compile(r"^[^\w\n]*dear\s+\w+|^[^\w\n]*(?:(?:kind|best|warm|many) (?:regards|wishes)|regards|yours (?:sincerely|faithfully|truly)|sincerely)\b",
                         re.IGNORECASE | re.MULTILINE)
INTRODUCES_WORDS = re.compile(r":[^\S\n]*(?:\n|$)")


def before_anything_made_up(text: str) -> str:
    found = MADE_UP.search(text)
    if not found:
        return text
    ends = [end.end() for end in PART_ENDS.finditer(text, 0, found.start())]
    return text[:ends[-1]] if ends else ""


def without_other_voices(text: str) -> str:
    return QUOTED.sub(" ", SOMEONES_LINE.sub(" ", text or ""))


def are_their_own(text: str) -> bool:
    return without_other_voices(text) == text and not REPORTED.search(text) and not IS_A_LETTER.search(text)


def plainly_said(text: str) -> str:
    said = (text or "").strip()
    is_long = len(said) > PASTED_TEXT_CHARS or said.count("\n") >= MOST_LINE_BREAKS
    if is_long or any(shape.search(said) for shape in (MADE_UP, JOKING, WORDS_FOR_SOMEONE, INTRODUCES_WORDS, REPORTED, IS_A_LETTER)):
        return ""
    return without_other_voices(said)
