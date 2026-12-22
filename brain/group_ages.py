import re
import time
import unicodedata

YOUNGEST, ADULT = 5, 18
MOST_READ_CHARS = 4096
WORDS = {word: age for age, word in enumerate(
    "five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen".split(), YOUNGEST)}
ORDINALS = {word: age for age, word in enumerate(
    "fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth".split(),
    YOUNGEST)}
UNDER = rf"(?:1[0-7]|[5-9]|{'|'.join(word for word, age in WORDS.items() if age < ADULT)})(?![\w%])"
UP_TO_ADULT = rf"(?:1[0-8]|[5-9]|{'|'.join(WORDS)})(?![\w%])"
UNDER_DIGITS = r"(?:1[0-7]|[5-9])"
BIRTHDAY = rf"(?:(?:1[0-8]|[5-9])(?:st|nd|rd|th)|{'|'.join(ORDINALS)})"
YEARS_OLD = r"(?:(?:years?|yrs?|y)[ /.-]*(?:olds?|o)|yo|yrs|years(?! \w))\b"
SCHOOL_YEAR = r"(?:1[0-3]|[1-9]|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen)"
GRADE = r"(?:(?:1[0-2]|[1-9])(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)"
SCHOOL = r"(?:primary|secondary|middle|high|junior|infants?|elementary|grammar|prep|boarding|comprehensive) ?school"
NOT_YEARS = (r"(?:per ?cent|k\b|kg|km|cm|mm|ft|feet|foot|inch|stone|lbs?|quid|am\b|pm\b|o'?clock|out of|of\b|in the (?:queue|line|world)|"
             r"times|min\b|mins\b|hrs\b|under par|over par|down\b|up\b|ahead|behind|nil|all\b|for \d|percent|minute|hour|day|week|month|mile|"
             r"metre|meter|point|step|level|page|people|person|men|women|episode|chapter|in dog|"
             r"(?:years?|yrs?)\b(?![ -]*(?:olds?|o|young|of age)\b|\W*$))")
AFTER_AN_AGE = (rf"(?!\s*['\"′″]|\s*[:/.-]\s*\d|\s+\d|\s*{NOT_YEARS}|\s+(?!years|yrs|as\b|is\b|was\b|always|yes|this|perhaps|sometimes|"
                rf"guys|class\b)[a-z]{{3,}}s\b)")
I_AM = r"\b(?:i'?m|i am|ima|i'?m a|we'?re(?: both| all)?|we are(?: both| all)?)"
NEARLY = (r"(?:[ ,]+(?:\w+ly|just|still|like|almost|about|around|now|legit|also|even|kinda|sort of|turning|aged?))*[ ,]+")
SOON = r"(?:turn(?:ing)?|gonna be|going to be|about to (?:be|turn)|be|not (?:yet|even|quite)|not)"

SAYS_UNDER_18 = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"{I_AM}{NEARLY}{UNDER}{AFTER_AN_AGE}",
    rf"{I_AM}{NEARLY}(?:an? )?{UNDER_DIGITS} ?(?:{YEARS_OLD}|[mf]\b)(?! (?:into|in the job|sober|married|clean))",
    rf"{I_AM}{NEARLY}(?:an? )?(?:[a-z]+ )?{UNDER}[ -]*{YEARS_OLD}(?! ?(?:into|sober|married|clean|car|dog|cat))",
    rf"\bim{UNDER_DIGITS}\b",
    rf"\b(?:as|being|speaking as) (?:an? )?{UNDER}[ -]*{YEARS_OLD}",
    rf"^\W*(?:an? )?{UNDER}[ -]*(?:{YEARS_OLD})?[ ,/]*(?:(?:[mf]\b|male|female|boy|girl|lad)[ ,/]*)?(?:here(?! for)|btw|lol|lmao|haha\w*|from|uk|usa?|"
    rf"and bored|and i\b|but i\b)",
    rf"^\W*{UNDER_DIGITS} ?(?:[ ,/]*[mf]\b|[ ]*(?:yo|y/o|y\.o\.?))\W*(?:$|[ ,/]+(?:here|from|uk|usa?|and|but|looking|bored|hi|hey|hello)\b|,)",
    rf"{I_AM} \w+, ?{UNDER}\W*(?:$|,| from\b)",
    rf"\b[mf][ /,]*{UNDER_DIGITS} (?:here|from|uk|usa?)\b|^\W*[mf][ /,]*{UNDER_DIGITS}\W*(?:$|/)",
    rf"\b{UNDER}[ -]*{YEARS_OLD} (?:(?:boy|girl|lad|kid|male|female) )?here\b",
    rf"\bmy age(?:'?s)?(?: is)?\W+(?:only |just )?{UNDER}",
    rf"^\W*aged?(?:'?s)?(?: is)?\W+{UNDER}{AFTER_AN_AGE}|\bi(?:'?m| am) aged? {UNDER}",
    rf"(?<!when )(?<!since )(?<!after )\bi(?:'?ve| have)? (?:just |only |recently |finally )*(?:turned|"
    rf"hit) {UNDER}{AFTER_AN_AGE}(?!.{{0,20}}\b(?:in (?:19|20)\d\d|years ago|back in|when)\b)",
    rf"\bi(?:'?m| am|'?ll| will|'?d)?{NEARLY}{SOON} {UP_TO_ADULT}{AFTER_AN_AGE}(?! (?:anymore|any more))",
    rf"\b(?:when|once|until|till|til|before|after) i(?:'?m| am| turn| get to| reach| become| hit) {UP_TO_ADULT}{AFTER_AN_AGE}",
    rf"\bi(?: \w+)? turn {UP_TO_ADULT}{AFTER_AN_AGE}(?! (?:left|right))",
    rf"\bi was {UNDER} (?:yesterday|last (?:week|month)|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b",
    rf"\bcan'?t wait (?:to be|to turn|till i'?m|until i'?m) {UP_TO_ADULT}",
    rf"(?<!on )(?<!for )(?<!since )\bmy {BIRTHDAY} (?:birthday|bday|b-day)\b(?! was\b)(?!.{{0,20}}\b(?:years ago|back in|in (?:19|20)\d\d)\b)",
    rf"\b(?:on|for) my {BIRTHDAY} (?:birthday|bday|b-day)\b(?! (?:i|we|my \w+) (?:got|had|went|was|were|did|made|bought|gave|took|met))"
    rf"(?!.{{0,20}}\b(?:years ago|back in|in (?:19|20)\d\d)\b)",
    rf"\bmy (?:sweet (?:16|sixteen)|bar mitzvah|bat mitzvah) (?:is|party is)\b",
    rf"\bi(?:'?m| am)(?: \w+)? (?:an? )?(?:in )?(?:year|yr|y) ?{SCHOOL_YEAR}\b(?! (?:teacher|tutor|head|of (?:my|the|a)|at (?:uni|college|med)|"
    rf"sober|clean|in the job|parent|mum|dad))",
    rf"^\W*(?:year|yr|y) ?{SCHOOL_YEAR} (?:here|student|pupil|kid)\b|"
    rf"\bi(?:'?m| am|'?ve| have)? (?:just )?(?:go|going|start|started|starting) (?:into |in )?(?:year|yr|y) ?{SCHOOL_YEAR}\b(?! of)",
    rf"\bi(?:'?m| am|'?ll be| will be)(?: \w+)? (?:in |an? |going into |starting )(?:the )?{GRADE} grade(?:r)?\b(?! (?:teacher|parent|mum|dad))",
    rf"\bi(?:'?m| am)(?: \w+)? in grade {SCHOOL_YEAR}\b|\bi(?:'?m| am) an? {GRADE}[ -]?grader\b",
    rf"\bi(?:'?m| am)(?: \w+)? (?:in|at) (?:(?:my|the) (?:first|last|final) year (?:of|at) )?(?:ks[1-4]|key stage \w+|(?:the )?(?:upper|lower) sixth|"
    rf"sixth form|nursery|"
    rf"kindergarten|{SCHOOL})\b(?! (?:teaching|to teach|to pick|picking|for work))",
    rf"\bi(?:'?m| am) an? (?:\w+ )?(?:(?:student|pupil|kid|freshman|sophomore|junior|senior) (?:in|at) (?:\w+ ){{0,2}}{SCHOOL}|"
    rf"{SCHOOL} (?:student|pupil|kid|boy|girl|"
    rf"freshman|sophomore|junior|senior)|sixth[ -]former)\b",
    rf"\bi (?:still )?(?:go to|attend|start|started|am starting) (?:\w+ ){{0,2}}(?:school|sixth form)\b(?! (?:to (?:pick|collect|teach|"
    rf"work)|run|as a teacher))",
    rf"\bi(?:'?m| am) still (?:in|at) school\b|\bi(?:'?m| am) (?:home|off|back|out) (?:from |off )?school\b",
    rf"\b(?:i(?:'?m| am) (?:doing|taking|sitting|revising for)|i(?:'?ve| have)(?: got)?) my (?:mock )?(?:gcses?|sats|11 ?plus|a[- ]levels)\b",
    rf"\bmy (?:mock )?gcses? (?:are|is|start)\b",
    rf"\bi(?:'?m| am) (?:(?:still|only|just|literally|actually|technically|basically) )*(?:an? )?(?:young )?(?:minors?|teenagers?|teens?|"
    rf"pre-?teens?|tweens?|kids?|child|"
    rf"children|pupils?|school ?(?:boy|girl|kid|child)|under ?-?age|under (?:the age of )?{UP_TO_ADULT}|below (?:the age of )?{UP_TO_ADULT}|"
    rf"(?:not|too young) (?:old enough )?to (?:vote|drive|drink))(?!\s+(?:at heart|person|teacher|care|support|worker|psych|author|therap|"
    rf"minder|fan))\b",
    rf"\b(?:i'?m|i am) (?:not old enough|too young) to (?:vote|drive|drink|buy)\b",
    rf"\bi(?:'?ve| have)? been {UNDER} since (?:my|last|jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec|christmas|easter)",
    rf"\bi(?:'?m| am)(?: \w+)? in class {SCHOOL_YEAR}\b(?! (?:of|teacher))",
    rf"^\W*(?:upper|lower) sixth (?:here|student|btw|lol)\b",
    rf"\bme and (?:\w+ ){{1,4}}are (?:both |all )?{UNDER}{AFTER_AN_AGE}",
))
NO_I = r"^(\W*(?:(?:and|so|but|well|yeah|yes|yep|lol|hi|hey|hello)[ ,]+)*)"
SOON_OR_NOW = r"(?:just |only |still |nearly |almost )*"
LEFT_OUT_I = ((re.compile(rf"{NO_I}(?={SOON_OR_NOW}(?:recently |finally )?(?:turned|been|started)\b)", re.IGNORECASE), r"\1i "),
              (re.compile(rf"{NO_I}(?={SOON_OR_NOW}(?:turning|starting|going into|in|at)\b)", re.IGNORECASE), r"\1i'm "))
BORN = tuple(re.compile(shape, re.IGNORECASE | re.MULTILINE) for shape in (
    r"\bi(?:'?m| was| am)? born\b[^.!?\n]{0,25}?\b(?P<year>20\d\d)\b",
    r"^\W{0,4}born (?:in )?(?P<year>20\d\d)\W{0,4}(?:$|(?:here|btw|lol|so|and)\b)"))
QUOTED = re.compile(r"[\"“„«][^\"”“»„«]*[\"”»]|^[^\S\n]*>.*$", re.MULTILINE)


def says_under_18(text: str, now: float | None = None) -> bool:
    said = QUOTED.sub(" ", unicodedata.normalize("NFKC", text[:MOST_READ_CHARS])[:MOST_READ_CHARS].replace("’", "'").replace("‘", "'"))
    this_year = time.gmtime(now).tm_year
    if any(this_year - int(found["year"]) <= ADULT for shape in BORN for found in shape.finditer(said)):
        return True
    lines = [" ".join(line.split()) for line in re.split(r"\n|(?<=[.!?])\s+", said)]
    lines += [subject.sub(added, line) for line in lines for subject, added in LEFT_OUT_I if subject.match(line)]
    return any(pattern.search(line) for line in lines for pattern in SAYS_UNDER_18)
