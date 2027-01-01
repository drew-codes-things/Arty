"""Split an LLM reply into speech and animation cues.

  display - text for the speech bubble
  speech  - cleaned text for TTS (no markdown, emoji or listed *actions*)
  cues    - the *actions*, mapped to animations, with their position in speech
"""
import re


CUE_PATTERNS = [
    # First, so "smiles and waves" still waves.
    ("wave",      r"\bwav(e|es|ing)\b"),
    ("eyeroll",   r"\broll(s|ing)?\s+(her\s+|his\s+|their\s+)?eyes\b|\beyeroll\b"),
    ("shake",     r"\bshak(e|es|ing)\s+(her\s+|his\s+|their\s+)?head\b|\bshakes\b"),
    ("nod",       r"\bnod(s|ding)?\b"),
    ("tilt",      r"\btilt(s|ing)?\b|\bcocks?\s+(her|his|their)?\s*head\b"),
    ("shrug",     r"\bshrug(s|ging)?\b"),
    ("lean",      r"\blean(s|ing)?\b"),
    ("wink",      r"\bwink(s|ing)?\b"),
    ("laugh",     r"\blaugh(s|ing)?\b|\bgiggl(e|es|ing)\b|\bchuckl(e|es|ing)\b|\bsnicker(s|ing)?\b|\bsnort(s|ing)?\b"),
    ("blush",     r"\bblush(es|ing)?\b|\bflustered\b|\bembarrassed\b"),
    ("sigh",      r"\bsigh(s|ing)?\b|\bgroan(s|ing)?\b|\bhuff(s|ing)?\b|\bexhal(e|es|ing)\b"),
    ("pout",      r"\bpout(s|ing)?\b|\bfrown(s|ing)?\b|\bscowl(s|ing)?\b|\bglar(e|es|ing)\b|\bglow(er|ers|ering)\b"),
    ("surprised", r"\bgasp(s|ing)?\b|\bblink(s|ing)?\s+in\s+surprise\b|\bstartled\b|\bjolt(s|ing)?\b"),
    ("smile",     r"\bsmil(e|es|ing)\b|\bgrin(s|ning)?\b|\bsmirk(s|ing)?\b|\bbeam(s|ing)?\b"),
    ("sad",       r"\bfrowns?\s+sadly\b|\blooks?\s+(down|away)\b|\bwilts?\b|\bdroop(s|ing)?\b"),
    ("think",     r"\bthink(s|ing)?\b|\bponder(s|ing)?\b|\bconsider(s|ing)?\b|\bhums?\b"),
    ("brow",      r"\b(rais|arch|quirk|lift)(e[sd]|ing)?\s+(an?\s+|her\s+|his\s+|their\s+)?(eye)?brow"),
    ("stare",     r"\bstar(e|es|ing)\b|\bglanc(e|es|ing)\b|\bpeer(s|ing)?\b|\bsquint(s|ing)?\b"),
    ("yawn",      r"\byawn(s|ing)?\b|\bstretch(es|ing)?\b"),
    ("think",     r"\bpaus(e|es|ing)\b|\btrails?\s+off\b"),
    ("emote",     r"\bsnap(s|ping)?\b|\bgestur(e|es|ing)\b"),
]

_COMPILED = [(name, re.compile(pat, re.I)) for name, pat in CUE_PATTERNS]

_EMOJI = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\U00002190-\U000021FF"
    "\U0000FE00-\U0000FE0F"
    "\U00002B00-\U00002BFF"
    "]+",
    flags=re.UNICODE,
)

SHORTEST_OPENING_CHARS = 12
LONGEST_OPENING_CHARS = 60
_FENCE = re.compile(r"```.*?```", re.S)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_LINK = re.compile(r"\[((?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\(<?(?:https?://|mailto:|/|#)[^)\n]*\)")
_BULLET = re.compile(r"^\s*[-*+]\s+(?:\[[ xX]\]\s)?", re.M)
_HEADING = re.compile(r"^\s*#{1,6}\s*", re.M)
_QUOTE = re.compile(r"^\s*>\s*", re.M)
# Quoted lines are a draft for the user to copy (a post, an email): shown, not read out.
_QUOTED_LINE = re.compile(r"^\s*>.*(?:\n|$)", re.M)
_TIMES = re.compile(r"(?<=\d)([ ]?)\*([ ]?)(?=\d)")
_WS = re.compile(r"\s+")

_GESTURES = (r"(?:sighs|shrugs|snaps|blinks|nods|smiles|grins|smirks|laughs|chuckles|giggles|snickers|snorts|winks|yawns|"
             r"gasps|pouts|frowns|scowls|blushes|groans|exhales)")
_GESTURES_AND_NOUNS = r"(?:waves|beams|pauses|stretches|stares|glances|hums|thinks|leans|looks)"
_MANNER = (r"(?: (?:[a-z]+ly|at (?:you|her|him|them)|to (?:her|him|them)sel(?:f|ves)|away|back|down|off|up|over|along|in|closer|"
           r"forward|hello|goodbye))")
_SURE_GESTURE = (rf"(?:{_GESTURES}{_MANNER}*|(?:tilts|shakes|cocks)(?: (?:her|his|their))? head|rolls(?: (?:her|his|their))? eyes|"
                 r"(?:raises|arches|quirks|lifts) (?:an|her|his|their) (?:eye)?brow)")
_GESTURE = rf"(?:{_SURE_GESTURE}|{_GESTURES_AND_NOUNS}{_MANNER}+|trails off)"
_AND = "(?:, | and |, and )"
_DIRECTIONS = re.compile(rf"{_GESTURE}(?:{_AND}{_GESTURE})*", re.I)
_SURE_DIRECTIONS = re.compile(rf"{_SURE_GESTURE}(?:{_AND}{_SURE_GESTURE})*", re.I)
_ALSO_A_NOUN = re.compile(_GESTURES_AND_NOUNS, re.I)
_SPAN = re.compile(
    r"(?<![\w*])\*(?P<star>[^\s*][^*\n]*)\*(?![\w*])"
    r"|\((?P<round>[^()\n]+)\)"
    r"|\[(?P<square>[^\[\]\n]+)\]"
)
_BOLD = re.compile(r"\*\*(?=[^\s*])([^\n]*?[^\s*])\*\*")
_PLURAL_ENDING = re.compile(r"(?<=\w)\((e?s)\)")
_WORD_BEFORE = re.compile(r"\w[ \t]*\Z")
_WORD_AFTER = re.compile(r"[ \t]*\w")
_SMALL_WORD_AFTER = re.compile(r"[ \t]*[a-z]")
_GREETING_AFTER = re.compile(r"[ \t]*(?:hi|hey|hello|bye|goodbye)\b")
_SENTENCE_BEFORE = re.compile(r"(?:\A|[.!?\u2026\n])[\"'\u201d\u2019)]*(?:[ \t]|\*[^*\n]+\*)*"
                              r"(?:(?:hi|hey|hello|bye|goodbye)(?:[ \t]+\w+)?[ \t]*)?\Z", re.I)
_SENTENCE_AFTER = re.compile(r"[ \t]*(?:\Z|[^\s\w,;:|/])|[ \t]*\n|[ \t]*[^\W_a-z]")
_THING = r"(?:the|an?|his|her|their|every|each|my(?! (?:bad|pleasure|god|goodness)\b))(?:[ \t]+\w+){1,2}"
_JOINING_WORD = r"\b(?:when|whenever|if|while|until|because|and|but|as|that)[ \t]+"
_ITS_OWN_SUBJECT_BEFORE = re.compile(r"(?:\b(?:he|she|it|who|everyone|everybody|someone|somebody|nobody)|"
                                     rf"(?:(?:\A|[.!?\u2026\n])[ \t]*|{_JOINING_WORD}){_THING}|"
                                     rf"{_JOINING_WORD}(?-i:[A-Z])\w+)[ \t]*\Z", re.I)
_OPENING_WORDS_BEFORE = re.compile(r"(?:\A|[.!?,\u2026\n])[ \t]*(?:well|oh|ok|okay|alright|right|fine|sure|yeah|hm+|um+|uh+|ugh|"
                                   r"ah+|aw+|so|but|and|anyway|look|honestly|i (?:guess|suppose|think|mean))[ \t]*\Z", re.I)
_LIST_ITEM = "|"

_RESIDUAL = str.maketrans({c: " " for c in "*_#`~<>|()[]"})


def classify(action):
    """Map an action phrase to an animation name."""
    for name, pattern in _COMPILED:
        if pattern.search(action):
            return name
    return "emote"


TOOLS_NOTE_ECHO = re.compile(r"[ \t]*(?:\[\s*|<context>\s*)?(?:Tools you used or tried on their computer|"
                             r"For your reply above, you used or tried these tools on their computer)[^\]\n<]*(?:\]|</context>)?",
                             re.IGNORECASE)


_TOOLS_NOTE_WORDS = (r"(?:Tools you used or tried on their computer|"
                     r"For your reply above, you used or tried these tools on their computer)[^\[\]<>:\n]*:")
_TOOLS_NOTE = (rf"(?:\[[ \t]*{_TOOLS_NOTE_WORDS}(?:[^\[\]\n]|\[[^\[\]\n]*\])*(?:\]|(?=\n|\Z))"
               rf"|<context>[ \t]*{_TOOLS_NOTE_WORDS}[^<\n]*(?:</context>|(?=\n|\Z)))")
_WHOLE_TOOLS_NOTE = re.compile(rf"(?:\A|(?<=\n)){_TOOLS_NOTE}[ \t]*|(?<![ \t])[ \t]*{_TOOLS_NOTE}", re.I)


def without_tools_note(text):
    return _WHOLE_TOOLS_NOTE.sub("", text)


def _opens_its_sentence(match):
    return bool(_SENTENCE_BEFORE.search(_EMOJI.sub(" ", match.string[:match.start()])))


def _stands_alone(match):
    text, end = match.string, match.end()
    return _opens_its_sentence(match) and bool(_SENTENCE_AFTER.match(text, end) or _GREETING_AFTER.match(text, end))


def _is_direction(match):
    inner = _WS.sub(" ", match[match.lastgroup]).strip()
    if _ALSO_A_NOUN.fullmatch(inner):
        return _stands_alone(match)
    text, start, end = match.string, match.start(), match.end()
    if not _DIRECTIONS.fullmatch(inner) or _ITS_OWN_SUBJECT_BEFORE.search(text, 0, start):
        return False
    goes_on = bool(_SMALL_WORD_AFTER.match(text, end))
    if not _SURE_DIRECTIONS.fullmatch(inner):
        return _opens_its_sentence(match) and not (inner[0].isupper() and goes_on)
    if inner.istitle() and " " not in inner and goes_on:
        return False
    is_inside = _WORD_BEFORE.search(text, 0, start) and _WORD_AFTER.match(text, end)
    return not is_inside or bool(_OPENING_WORDS_BEFORE.search(text, 0, start))


def split_reply(text):
    """Return {display, speech, cues, quoted} for an LLM reply. Quoted lines (a draft to copy) are shown with
    their line breaks but not spoken; quoted says the display ends with such text."""
    display = (text or "").strip()

    if not display:
        return {"display": "", "speech": "", "cues": [], "quoted": False}

    quoted = "\n".join(_QUOTE.sub("", line) for line in display.splitlines() if line.lstrip().startswith(">")).strip()
    # Small models escape their asterisks (\*sighs\*) as if writing markdown.
    body = _FENCE.sub(" ", _QUOTED_LINE.sub("", display)).replace("\\*", "*")
    body = _TIMES.sub("\\1\u00d7\\2", body)
    body = _INLINE_CODE.sub(r"\1", body)
    body = _LINK.sub(r"\1", body)
    body = _HEADING.sub("", body)
    body = _QUOTE.sub("", body)
    body = _BULLET.sub(_LIST_ITEM, body)
    body = _BOLD.sub(r"\1", body)
    body = _PLURAL_ENDING.sub(r"\1", body)

    speech_parts = []
    cues = []
    cursor = 0
    length = 0

    for match in filter(_is_direction, _SPAN.finditer(body)):
        inner = _WS.sub(" ", match[match.lastgroup]).strip()
        before = body[cursor:match.start()]
        speech_parts.append(before)
        length += len(before)
        cursor = match.end()
        cues.append({
            "action": inner,
            "animation": classify(inner),
            "at": length,
        })

    speech_parts.append(body[cursor:])
    speech = "".join(speech_parts)

    speech = _EMOJI.sub(" ", speech)
    speech = speech.translate(_RESIDUAL)
    speech = _WS.sub(" ", speech).strip()

    speech = re.sub(r"\s+([,.!?;:])", r"\1", speech)
    speech = re.sub(r"([,.!?;:])\1+", r"\1", speech)
    speech = re.sub(r"^[\s,.;:]+", "", speech)

    total = max(len(speech), 1)
    for cue in cues:
        cue["fraction"] = min(1.0, max(0.0, cue["at"] / total))

    if speech:
        shown = speech
    elif cues:
        shown = " ".join(c["action"] for c in cues).strip()
    elif quoted:
        shown = ""
    else:
        shown = _WS.sub(" ", display.translate(_RESIDUAL)).strip()
    if quoted:
        shown = f"{shown}\n\n{quoted}".strip()

    return {"display": shown, "speech": speech, "cues": cues, "quoted": bool(quoted)}


FIRST_MIN_CHARS = 12
LATER_MIN_CHARS = 70
MAX_CHARS = 320

_SENTENCE_END = re.compile(r"[.!?…]['\")\]]*(\s|$)|[\n]+")
_WHOLE_SENTENCE = re.compile(r"[^\d\s.!?…][.!?…]+['\")\]]*\s*\Z")
_SOFT_BREAK = re.compile(r"[,;:\u2014\u2013]\s|\s")

_PAIRS = {"(": ")", "[": "]", "<context>": "</context>"}


def _in_quote(buf, position):
    """Whether position is on a quoted line ("> ..."), the draft-to-copy kind that isn't spoken."""
    line_start = buf.rfind("\n", 0, position) + 1
    return buf[line_start:position].lstrip().startswith(">")


def _open_spans(text):
    if text.count("```") % 2:
        return True
    if _TIMES.sub("", text).count("*") % 2:
        return True
    for opener, closer in _PAIRS.items():
        if text.count(opener) > text.count(closer):
            return True
    return False


def _decimal_point(text, index):
    if text[index] != ".":
        return False
    before = text[index - 1] if index else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    return before.isdigit() and after.isdigit()


def short_opening(segment):
    if len(segment) <= LONGEST_OPENING_CHARS:
        return [segment]
    place = segment.rfind(", ", SHORTEST_OPENING_CHARS, LONGEST_OPENING_CHARS) + 1 or segment.rfind(" ", SHORTEST_OPENING_CHARS, LONGEST_OPENING_CHARS)
    opening = segment[:max(0, place)]
    if not opening or "\n" in opening or opening.count("**") % 2 or _open_spans(opening) or _in_quote(opening, len(opening)):
        return [segment]
    return [opening, segment[place:].lstrip()]


class SentenceSplitter:
    """Buffers streamed text and returns it a sentence at a time.

    `feed` returns any complete segments, `flush` returns what's left.
    """

    def __init__(self, first_min=FIRST_MIN_CHARS, later_min=LATER_MIN_CHARS):
        self._buf = ""
        self._first_min = first_min
        self._later_min = later_min
        self._emitted = 0

    @property
    def minimum(self):
        return self._first_min if self._emitted == 0 else self._later_min

    def feed(self, delta):
        self._buf += delta or ""
        out = []
        while True:
            cut = self._find_cut()
            if cut is None:
                break
            segment, self._buf = self._buf[:cut].strip(), self._buf[cut:].lstrip()
            if segment:
                out.append(segment)
                self._emitted += 1
        return out

    def feed_whole_sentence(self, delta):
        segments = self.feed(delta)
        return segments or ([self.flush()] if self._holds_a_whole_first_sentence() else [])

    def _holds_a_whole_first_sentence(self):
        buf = self._buf
        is_long_enough = self._emitted == 0 and len(buf.strip()) >= self._first_min
        return is_long_enough and bool(_WHOLE_SENTENCE.search(buf)) and not _open_spans(buf) and not _in_quote(buf, len(buf))

    def _find_cut(self):
        buf = self._buf
        minimum = self.minimum

        for match in _SENTENCE_END.finditer(buf):
            end = match.end()
            if end < minimum:
                continue
            if "\n" not in match.group() and _in_quote(buf, match.start()):
                continue  # a quoted draft is only cut at line ends, so every piece of it stays quoted
            if end >= len(buf):
                continue
            if _decimal_point(buf, match.start()):
                continue
            if _open_spans(buf[:end]):
                continue
            return end

        if len(buf) >= MAX_CHARS and not _in_quote(buf, len(buf)):
            last = None
            for match in _SOFT_BREAK.finditer(buf):
                if match.end() < minimum:
                    continue
                if match.end() > MAX_CHARS:
                    break
                if _open_spans(buf[:match.end()]):
                    continue
                last = match.end()
            if last:
                return last
        return None

    def flush(self):
        segment, self._buf = self._buf.strip(), ""
        if segment:
            self._emitted += 1
        return segment or None


class WrittenText:
    def __init__(self):
        self._arrived = ""
        self._reached = 0
        self._taken = 0

    def feed(self, delta):
        self._arrived += delta or ""

    def reach(self, segment):
        self._reached = self._arrived.index(segment, self._reached) + len(segment)

    def take(self):
        text = without_tools_note(self._arrived[self._taken:self._reached])
        if not text.strip():
            return ""
        self._taken = self._reached
        return text
