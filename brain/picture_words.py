import re
from dataclasses import dataclass

SQUARE, WIDE, TALL = "512x512", "768x512", "512x768"
MOST_SAID_CHARS = 600
MOST_CHANGE_CHARS = 120

POLITE = (r"(?:(?:hey|hi|hello|ok(?:ay)?|so|now|please|arty|kindly|(?:can|could|will|would) you|i(?:'d| would) (?:like|love) you to|i want you to|"
          r"go ahead and|just|quickly|then|and)[\s,.!:]+)*")
FOR_ME = r"(?:(?:me|us|for me|for us)\s+)?(?!(?:me|us|for)\b)"
KINDS = (r"(?:picture|image|drawing|painting|illustration|sketch|artwork|photo|photograph|portrait|poster|logo|wallpaper|cartoon|doodle|"
         r"watercolou?r|landscape|colou?ring page)")
ARTICLE = r"(?:an?|another|some|the|one|two|three|four|five|my|our|your)"
NOT_A_PICTURE = (r"(?:conclusions?|comparisons?|parallels?|attention|distinctions?|inspiration|charts?|graphs?|diagrams?|tables?|flow ?charts?|timelines?|"
                 r"mind ?maps?|plans?|maps?|lines? (?:between|under|through)|line|blanks?|card|cards|names?|numbers?|winners?|raffle|breath|bath|"
                 r"curtains?|blinds?|straws|lots|schematics?|circuits?|graphs?|plots?|histograms?|"
                 r"wireframes?|mock-?ups?|floor ?plans?|weapon|salary)")
NOT_DRAWING_AT_ALL = r"(?:money|cash|blood|water|breath|up|out|on|in|from|near|closer|back|away|off|down|into)"
IN_CODE = re.compile(r"\b(?:ascii|svg|html|css|canvas|python|turtle|matplotlib|javascript|java|code|latex|tikz|mermaid|excel|spreadsheet|emojis?)\b",
                     re.IGNORECASE)
DRAW = re.compile(rf"{POLITE}(?:draw|sketch|doodle)\s+{FOR_ME}(?!{NOT_DRAWING_AT_ALL}\b)(?!(?:{ARTICLE}\s+)?(?:[\w-]+\s+)?{NOT_A_PICTURE}\b)"
                  r"(?P<subject>.+)", re.IGNORECASE | re.DOTALL)
PAINT = re.compile(rf"{POLITE}paint\s+(?:(?:me|us)\s+(?!(?:me|us)\b)|(?=(?:an?|another)\s+(?:[\w-]+\s+){{0,3}}?(?:{KINDS}|scene)\b))"
                   rf"(?!(?:{ARTICLE}\s+)?{NOT_A_PICTURE}\b)(?P<subject>.+)", re.IGNORECASE | re.DOTALL)
MAKE = re.compile(rf"{POLITE}(?:make|create|generate|design|produce|do|draw|paint|sketch|i(?:'d| would) (?:like|love)|i want)\s+{FOR_ME}"
                  rf"(?P<subject>(?:an?|another|some)\s+(?:(?!(?:of|for|from|in|to|with|about|the|and|list|note)\b)[\w'-]+[\s,]+){{0,5}}?{KINDS}s?\s+(?:of|showing|with|for|where|in which|that shows)\s+.+)",
                  re.IGNORECASE | re.DOTALL)
PLAIN_FRAME = re.compile(r"(?:an?|another|some|the)\s+(?:nice\s+|new\s+|quick\s+)?(?:picture|image|drawing)s?\s+(?:of|showing|where|that shows)\s+", re.IGNORECASE)
MY_THINGS = re.compile(r"\b(?:my|our) (?:photos?|pictures?|album|camera|screen|desktop|files?)\b|\b(?:screenshots?|webcam|web ?search|online|the internet|google)\b"
                       r"|\bfrom (?:the|this) (?:photo|file|document|pdf|web|article)\b", re.IGNORECASE)
ENDING = re.compile(r"(?:^|[\s,]+)(?:(?:please|thanks|thank you|for me|for us|arty|now|if you can|would you|can you)[\s,.!?]*)+$", re.IGNORECASE)
WIDE_SHAPE = re.compile(r"\b(?:wide|landscape format|widescreen|wallpaper|panorama)\b", re.IGNORECASE)
TALL_SHAPE = re.compile(r"\b(?:tall format|portrait format|upright|phone wallpaper)\b", re.IGNORECASE)

A_BIT = r"(?:(?:a (?:bit|little|lot|touch)|slightly|much|even|way|some|just)\s+)*"
IT = r"(?:it|that|this|them|the (?:last |same )?(?:picture|image|drawing|painting|one)|that (?:picture|image|drawing|one))"
AGAIN = re.compile(rf"{POLITE}(?:(?:draw|do|make|paint|try|redo)\s+{IT}\s+(?:again|once more|over)|redo\s+{IT}|(?:try|once|one)\s*(?:again|more(?:\s+time)?)|again|"
                   r"another(?:\s+(?:one|version|try|go))?|a different (?:one|version)|(?:make|draw|do)\s+(?:me\s+)?another(?:\s+one)?)[\s,.!?]*", re.IGNORECASE)
SHAPES = {"wider": WIDE, "wide": WIDE, "landscape": WIDE, "taller": TALL, "tall": TALL, "upright": TALL, "square": SQUARE}
SHAPE = re.compile(rf"{POLITE}(?:(?:make|draw|do)\s+(?:{IT}\s+)?)?{A_BIT}(?P<shape>{'|'.join(SHAPES)})[\s,.!?]*", re.IGNORECASE)
LOOK = r"(?:brighter|darker|lighter|softer|warmer|colder|bigger|smaller|bolder|sharper|(?:more|less) (?:bright|dark|colou?rful|cartoonish|realistic|contrast))"
CLEAR_LOOK = re.compile(rf"{POLITE}(?:(?:make|draw|paint)\s+{IT}\s+)?(?P<look>{A_BIT}{LOOK})[\s,.!?]*", re.IGNORECASE)
CHANGE = re.compile(rf"{POLITE}(?:make|draw|paint)\s+{IT}\s+(?P<made>.+)", re.IGNORECASE | re.DOTALL)
NAMES_THE_PICTURE = re.compile(r"\b(?:the|that|this|last|your) (?:last )?(?:picture|image|drawing|painting)\b", re.IGNORECASE)
STOP_DRAWING = re.compile(rf"{POLITE}(?:(?:stop|cancel|quit)\s+(?:drawing|painting|(?:making\s+)?(?:the|that|this|my)\s+(?:picture|drawing|image|painting)|it|that)|"
                          r"(?:stop|cancel|never ?mind|forget it)|don't draw (?:it|that)(?: any ?more)?)[\s,.!?]*(?:please)?[\s.!]*", re.IGNORECASE)
NAMES_DRAWING = re.compile(r"\b(?:drawing|painting|picture|image|draw)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Wish:
    text: str
    size: str = SQUARE


def plain(said: str) -> str:
    return re.sub(r"\s+", " ", (said or "").replace("\u2019", "'").replace("\u2018", "'")).strip()


def tidied(subject: str) -> str:
    return ENDING.sub("", PLAIN_FRAME.sub("", subject, count=1)).strip(" .!,;:?")


def size_in(text: str) -> str:
    return TALL if TALL_SHAPE.search(text) else WIDE if WIDE_SHAPE.search(text) else SQUARE


def wish_in(said: str) -> Wish | None:
    text = plain(said)
    if not text or len(text) > MOST_SAID_CHARS or IN_CODE.search(text) or MY_THINGS.search(text):
        return None
    found = MAKE.fullmatch(text) or DRAW.fullmatch(text) or PAINT.fullmatch(text)
    subject = tidied(found["subject"]) if found else ""
    return Wish(subject, size_in(text)) if any(letter.isalpha() for letter in subject) else None


def change_said(said: str) -> str:
    text = ENDING.sub("", plain(said))
    return text if len(text) <= MOST_CHANGE_CHARS else ""


def clear_change(said: str, last: Wish) -> Wish | None:
    text = change_said(said)
    if AGAIN.fullmatch(text):
        return last
    if shape := SHAPE.fullmatch(text):
        return Wish(last.text, SHAPES[shape["shape"].lower()])
    if look := CLEAR_LOOK.fullmatch(text):
        return Wish(f"{last.text}, {look['look']}", last.size)
    return any_change(said, last) if names_the_picture(text) and CHANGE.fullmatch(text) else None


def any_change(said: str, last: Wish) -> Wish | None:
    text = change_said(said)
    change = CHANGE.fullmatch(text)
    added = (change["made"] if change else text).strip(" .!,;:?")
    return Wish(f"{last.text}, {added}", last.size) if added and not IN_CODE.search(text) else None


def names_the_picture(said: str) -> bool:
    return NAMES_THE_PICTURE.search(plain(said)) is not None


def asks_to_stop(said: str) -> bool:
    return STOP_DRAWING.fullmatch(plain(said)) is not None


def names_drawing(said: str) -> bool:
    return NAMES_DRAWING.search(plain(said)) is not None
