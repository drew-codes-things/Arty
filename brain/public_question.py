import re
from typing import NamedTuple

from steering import with_plain_quotes
from world_names import (ACRONYMS, ALSO_FIRST_NAMES, CHARACTERS, CITIES, COMPANIES, COMPETITIONS, COUNTRIES, CURRENCIES, DISASTERS, DISCOVERERS,
                         FEES, HISTORY, ILLNESSES, INVENTIONS, LANDMARKS, LANGUAGES, ORGANISATIONS, PEOPLES, PLANETS, PRODUCTS, REGIONS, SOFTWARE,
                         SUBSTANCES, WORKS, one_of)

ORDINARY = (r"(?!(?:i|i'm|i've|me|my|you|your|we|us|our|he|him|his|she|her|it|its|they|them|their|this|that|is|are|was|were|be|been|has|have|"
            r"had|got|gets|does|did|will|can|not|no|and|but|or|so|because|in|on|at|with|under|from|to|for|by|as|if|who|what|when|where|how|"
            r"why|which|owes?|says?|said|knows|keeps|left|leaving|failed|lost)\b)")
TOKEN = ORDINARY + r"(?-i:[A-Z])[\w-]*(?:'(?!s\b)\w*)?"
LINK = r"(?:(?:of|the|de|la|du|von|van|da) ){0,2}"
NEXT = rf"(?: {LINK}(?:{TOKEN}|\d{{1,4}}))"
NAME = rf"{TOKEN}{NEXT}{{0,2}}"
NOT_A_THING = (r"(?!(?:i|me|my|mine|you|your|we|us|our|he|him|his|she|her|it|its|they|them|their|this|that|these|those|there|the|an?|"
               r"and|or|is|are|was|were|has|have|had|owes?|who|whom|what)\b)")
THING = rf"{NOT_A_THING}[a-z][a-z-]+"
YEAR = r"[12]\d{3}"
NOUN = rf"{NOT_A_THING}(?-i:[a-z][a-z-]+)"
WHAT = r"what(?:'?s| is| was| are| were)"
WHO = r"who(?:'?s| is| was| are| were)"
COUNTRY = rf"(?:the )?{one_of(COUNTRIES)}"
TEAM = one_of(COUNTRIES, without=ALSO_FIRST_NAMES)
PLACE = rf"(?:the )?{one_of(COUNTRIES, REGIONS, CITIES)}"
LANDMARK = rf"(?:the )?{one_of(LANDMARKS)}"
COMPETITION = rf"(?:the )?(?:(?:first|last|{YEAR}) )?{one_of(COMPETITIONS)}"
WORK = rf"(?:the )?{one_of(WORKS)}"
CHARACTER = one_of(CHARACTERS)
COMPANY = rf"(?:the )?{one_of(COMPANIES, ORGANISATIONS)}"
PRODUCT = rf"(?:the |an? )?{one_of(PRODUCTS, FEES)}"
SOFTWARE_NAME = one_of(SOFTWARE)
RELEASED = rf"(?:the )?{one_of(WORKS, PRODUCTS, SOFTWARE)}"
PAST_EVENT = rf"(?:the )?{one_of(HISTORY)}"
MOST = r"(?:tall|bigg|small|larg|long|short|high|deep|fast|slow|old|hott|cold|heavi|rich)est"
SIZE = r"(?:tall|high|long|big|large|heavy|wide|deep|far|hot|cold|fast)"
WORLD = r"(?:sun|moon|universe|earth|solar system|milky way)"
MADE = r"(?:wrote|invented|discovered|founded|directed|painted|composed|sang|designed|built)"
HAPPENED = r"(?:end|start|begin|fall|sink|happen|finish)"
WAS_MADE = r"(?:founded|built|released|published|discovered|invented|written|opened|signed|completed|fought)"
BY = rf"(?: by {one_of(DISCOVERERS)})?"
THINGS_THAT_HAPPEN = ((PAST_EVENT, HAPPENED), (COMPETITION, HAPPENED), (LANDMARK, "(?:open|come down|fall)"), (RELEASED, "come out"))
THINGS_THAT_WERE_DONE = ((PAST_EVENT, "(?:signed|fought|built|founded)"), (LANDMARK, "(?:built|opened|completed|discovered)"),
                         (RELEASED, "(?:released|published|written|invented)"), (COMPANY, "founded"))
SHOW = r"(?:series|season|film|movie|album)"
BODY_PART = r"(?:knees|teeth|bones|hearts|brains|ears|eyes|lungs|feathers|tails|legs|tongues|blood|wings|stomachs|spines|thumbs)"
RULED = r"(?:capital|population|currency|flag|king|queen|president|prime minister|monarch|emperor|area|size|(?:official )?language|national anthem)"
MEASURED = r"(?:height|length|depth|size|area)"

SHAPES = [re.compile(shape, re.I) for shape in (
    rf"how {SIZE}(?:'s| is| was| are) (?P<about>(?:the )?{one_of(LANDMARKS, PLANETS)})",
    rf"how (?:big|large|long|wide)(?:'s| is| was) (?P<about>(?:the )?{one_of(COUNTRIES, REGIONS, without=ALSO_FIRST_NAMES)})",
    rf"how (?:old|{SIZE})(?:'s| is| was) (?P<about>the {WORLD})",
    rf"how (?:old|{SIZE}) (?P<about>the {WORLD}) is",
    rf"how (?:old|{SIZE})(?:'s| is| are) (?P<about>an? {NOUN}(?: {NOUN})?)",
    rf"how far(?: is it|'s it)? from {PLACE} to {PLACE}",
    rf"how many people live in (?P<about>{PLACE})",
    rf"how many medals did {TEAM} win in (?:{YEAR}|{COMPETITION})",
    rf"how many {NOUN} (?:are )?(?:there )?in an? {NOUN}(?: of {one_of(SUBSTANCES)})?",
    rf"how much (?:does|do|did) (?P<about>{PRODUCT}) cost",
    rf"how much is an? {NOUN} in {PLACE}",
    rf"how much (?:ram|memory|storage) (?:does|do) (?P<about>{PRODUCT}) (?:have|come with)",
    rf"how long (?:did|was) (?P<about>(?:the )?{one_of(HISTORY)})(?: last)?",
    rf"(?:{WHAT}|{WHO}|what colou?r(?:'s| is)) (?:the )?(?:current )?{RULED} of (?P<about>{COUNTRY})",
    rf"{WHAT} (?:the )?(?:population|area|size) of (?P<about>{PLACE})",
    rf"{WHAT} (?:the )?{MEASURED} of (?P<about>{LANDMARK})",
    rf"{WHO} (?:the )?(?:current )?(?:founder|ceo) of (?P<about>{COMPANY})",
    rf"{WHO} (?:the )?(?:author|director) of (?P<about>{WORK})",
    rf"{WHAT} (?:the )?release date of (?P<about>{WORK}|{PRODUCT})",
    rf"{WHAT} (?:the )?latest version of (?P<about>{SOFTWARE_NAME})",
    rf"{WHAT} (?:the )?(?:specs?|specifications?) of (?P<about>{PRODUCT})",
    rf"(?:{WHAT} )?(?:the )?(?:price|cost) of (?P<about>{PRODUCT})",
    rf"{WHAT} the (?:boiling|melting|freezing) point of {one_of(SUBSTANCES)}",
    rf"{WHAT} (?:the )?(?:symptoms|side effects) of {one_of(ILLNESSES)}",
    rf"{WHAT} the (?:wingspan|average weight|average height|lifespan) of an? {NOUN}(?: {NOUN})?",
    rf"{WHAT} the (?:chemical symbol|chemical formula|atomic number|atomic mass) (?:for|of) {one_of(SUBSTANCES)}",
    rf"{WHAT} the exchange rate (?:for|of) (?:the )?{one_of(CURRENCIES)}",
    rf"{WHAT} the (?:postcode|address|opening hours) (?:for|of) (?P<about>{LANDMARK})",
    rf"{WHAT} (?:the )?minimum wage in (?P<about>{COUNTRY})",
    rf"{WHAT} (?:the )?speed limit on {one_of(PEOPLES)} (?:residential )?(?:roads|motorways|streets)",
    rf"{WHAT} (?:a |the )?(?:normal|average) resting heart rate",
    rf"{WHAT} the {MOST} {NOUN}(?: {NOUN})? in (?:the world|{PLACE}|{one_of(LANGUAGES)})",
    rf"{WHAT} (?P<about>an? {NOUN})",
    rf"{WHAT} last night's lottery (?:numbers|results)",
    rf"what (?:does|do) (?P<about>{one_of(ACRONYMS)}) (?:mean|stand for)",
    rf"what happened (?:at|in) (?P<about>{one_of(DISASTERS)})",
    *(rf"(?:when|what year) did (?P<about>{subject}) {happened}" for subject, happened in THINGS_THAT_HAPPEN),
    *(rf"(?:when|what year) (?:was|were) (?P<about>{subject}) {done}{BY}" for subject, done in THINGS_THAT_WERE_DONE),
    *(rf"when (?P<about>{subject}) (?:was|were) {done}{BY}" for subject, done in THINGS_THAT_WERE_DONE),
    rf"(?:what|which) planet (?:has the most moons|is the (?:{MOST}|hottest|coldest|closest|nearest|furthest)|is closest to the sun)",
    rf"which {NOUN} is the {MOST} in (?:the world|{PLACE})",
    rf"which (?:company|organi[sz]ation) (?:makes|runs|owns) (?P<about>{PRODUCT}|{COMPANY})(?: in {COUNTRY})?",
    rf"who (?:wrote|directed|painted|composed|sang) (?P<about>{WORK})",
    rf"who (?:founded|started) (?P<about>{COMPANY})",
    rf"who (?:built|designed) (?P<about>{LANDMARK})",
    rf"who (?:first )?(?:invented|discovered) (?P<about>(?:the )?{one_of(INVENTIONS, LANDMARKS)})",
    rf"who won (?P<about>{COMPETITION})",
    rf"who (?:plays|played|voiced|voices) (?P<about>{CHARACTER})(?: in {WORK})?",
    r"who was the first (?:man|woman|person) (?:in space|on the moon)",
    rf"who was on the throne in {YEAR}",
    rf"when did (?P<about>{TEAM}) become independent",
    rf"when (?:does|will) (?P<about>{COMPETITION}) (?:start|begin|end|finish)",
    rf"when (?:did|does) the new (?P<about>{WORK}) {SHOW} (?:start|come out|end)",
    r"when(?:'s| is| was) the (?:next|last) (?:general election|bank holiday|leap year)(?: due)?",
    rf"(?:has|have) (?P<about>{WORK}|{PRODUCT}) come out",
    rf"did {TEAM} win {COMPETITION}(?: in {YEAR})?",
    rf"is (?P<about>{one_of(PLANETS, COUNTRIES, CITIES, without=ALSO_FIRST_NAMES)}) an? (?:planet|country|continent|city|star|moon|island)",
    rf"(?:tell me |know )?(?:something )?about (?P<about>{LANDMARK})",
    r"name the (?:first|last) (?:two|three|four|five|ten) (?:US|UK) (?:presidents|prime ministers)",
    rf"do (?-i:[a-z]+s) have {BODY_PART}",
)]

IT = r"(?:he|she|it|they|that|those|there)"
FOLLOW_UPS = [re.compile(shape, re.I) for shape in (
    rf"(?P<before>how (?:old|{SIZE})(?: is| was| are| were)?) {IT}(?P<after>)",
    rf"(?P<before>(?:when|where|what year)(?:'s| is| was| did| does| were)?) {IT}"
    rf"(?P<after>(?: (?:born|die|died|live|grow up|{HAPPENED}|{WAS_MADE}))?)",
    rf"(?P<before>who (?:{MADE}|won|owns|runs)) {IT}(?P<after>)",
    rf"(?P<before>{WHO} the (?:king|queen|president|prime minister)) {IT}(?P<after>)",
    r"(?P<before>)(?P<after>in (?:feet|metres|miles|kilometres|inches|pounds|dollars|euros))",
)]
ANOTHER = re.compile(rf"(?:(?:what|how) about |and (?:in |for )?)(?P<about>{PLACE}|{LANDMARK}|{PAST_EVENT}|{COMPETITION}|{RELEASED}|{COMPANY}|{CHARACTER}|{one_of(PLANETS)})", re.I)
CHALLENGE = re.compile(r"(?:are you (?:sure|certain)|you sure|really|is that (?:right|true|correct)|says who|"
                       r"(?:can|could) you (?:double[- ]?)?check(?: that| it)?|check that|where did you (?:get|read) that|"
                       r"what'?s your source)(?: (?:about that|though|please))*", re.I)

CLAUSE_END = re.compile(r"[?!;\n()\[\]{}|/\\]+|\.(?=\s|$|\.)|[,:](?=\s|$)|\s+[-\u2013]+\s+|\u2026|\u2014|"
                        r",?\s+(?=(?:and|but|because|so|cos|since|while|plus|also|then|or)\s)", re.I)
OPENING = re.compile(
    r"^\W*(?:(?:and|so|but|then|also|ok(?:ay)?|right|well|oh|u+m+|e+r+|hey|hi|hello|arty|cheers|thanks|thank you|ta|great|nice|cool|please|"
    r"(?:(?:can|could|would) you |do you )?(?:(?:please )?tell me|know|look up|find out)|any idea|i wonder)(?:\s+|$))+", re.I)
CLOSING = re.compile(r"(?:\s+(?:please|now|today|currently|these days|right now|exactly|yet|again|then|though|thanks|ta|arty))+$", re.I)
QUOTE_MARKS = re.compile(r"[\"\u201c\u201d\u201e\u00ab\u00bb]|(?<!\w)'[^'\n]+'(?!\w)|^\s*>", re.M)
SPEAKER = re.compile(r"^\W*(?:\d{1,2}:\d{2}\W+)?(?!(?:arty|hey|hi|ok|who|what|when|where|which|how|is|did|does|do)\b)"
                     r"[\w.'-]+(?: [\w.'-]+){0,2}(?: \[[\w ]+\])?:(?:\s|$)", re.I | re.M)
REPORTED = re.compile(r"(?<!who )(?<!first )\b(?:said|says|asked|asks|wrote|writes|texted|messaged|e-?mailed|replied|goes like)\b|"
                      r"\b(?:fwd?|kind regards|best wishes|sincerely)\b", re.I)
MOST_LINES = 2
JOINED = r"(?:(?:is|was|did|does|of|in|on|for|from|to|by|a|an|the|\d+) )*"
FRAGMENT = re.compile(rf"{JOINED}(?:{NAME}|{THING}|\d+)(?: {JOINED}(?:{NAME}|{THING}|\d+)){{0,3}}", re.I)


class Asked(NamedTuple):
    words: str
    about: str = ""


def is_from_someone_else(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) > MOST_LINES or QUOTE_MARKS.search(text) or QUOTE_MARKS.search(with_plain_quotes(text)):
        return True
    return bool(SPEAKER.search(text) or REPORTED.search(text))


def bare(clause: str) -> str:
    return CLOSING.sub("", OPENING.sub("", " ".join(clause.split()))).strip(" .,'")


def clauses_in(text: str) -> list[str]:
    return [clause.strip() for clause in CLAUSE_END.split(with_plain_quotes(text)) if clause and bare(clause)]


def asked_in(clause: str) -> Asked | None:
    asked = bare(clause)
    found = next((match for shape in SHAPES if (match := shape.fullmatch(asked))), None)
    return Asked(asked, found.groupdict().get("about") or "") if found else None


def is_interrupted(clauses: list[str]) -> bool:
    first = next((index for index, clause in enumerate(clauses) if asked_in(clause)), len(clauses))
    return any(FRAGMENT.fullmatch(bare(clause)) and not asked_in(clause) for clause in clauses[first + 1:])


def asks_again(clause: str) -> bool:
    return bool(CHALLENGE.fullmatch(clause.strip(" .,")) or CHALLENGE.fullmatch(bare(clause)))


def another_subject(clause: str) -> str:
    found = ANOTHER.fullmatch(clause.strip(" .,")) or ANOTHER.fullmatch(bare(clause))
    return found.group("about") if found else ""


def pointing_back(clause: str) -> str:
    found = next((match for shape in FOLLOW_UPS if (match := shape.fullmatch(bare(clause)))), None)
    return " ".join(f"{found.group('before')} {found.group('after')}".split()) if found else ""
