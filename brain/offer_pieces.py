import re

import owner_named
import spoken_time

RUNS_A_LINE = re.compile(r"(?:run|execute|starte|type) (?!(?:the|my|your|an?|die|der|den|das|dein\w*) )", re.IGNORECASE)
PROGRAM_AND_ORDER = re.compile(r"\s*(?:sudo )?(?:(?:systemctl|service|npm|pnpm|yarn|docker|podman|git|apt(?:-get)?|dnf|brew|pip3?|flatpak|snap|cargo|kubectl)(?: (?:run|compose|exec|rollout|-\S+))* [a-z][\w:-]*(?!\S)|\S+)", re.IGNORECASE)
BETWEEN_COMMANDS = re.compile(r"\s*(?:&&|\|\|?|[;,])\s*|\s(?:and|und|then|dann|plus)\s(?:run )?", re.IGNORECASE)
HAS_TWO_PLACES = re.compile(r"(?:mv|cp|move|rename|copy|verschiebe?|kopiere?|benenne)\b", re.IGNORECASE)
WORDS_WITH_A_SLASH = re.compile(r"(?<!\S)[\w-]+(?:/[\w-]+)+(?!\S)")
IN_QUOTES = re.compile(r"[\"\u201c\u201e]([^\"\u201c\u201d]+)[\"\u201c\u201d]|(?<!\w)'([^']+)'(?!\w)")
BEFORE_A_PATH = re.compile(r"\s(?=[~/]|[\w-]+\.\w)")
JOINS_SEVERAL = re.compile(r"[,;&+|()\n]|\s/\s|(?<![\w./~-])(?:and|und|plus|then|dann|as well as|sowie)(?![\w./~-])", re.IGNORECASE)
BETWEEN_SEVERAL = re.compile(rf"{JOINS_SEVERAL.pattern}|:\s|\s[-\u2013\u2014]\s|(?<![\w./~-])(?:both|all|beide\w*|alle)(?![\w./~-])", re.IGNORECASE)
A_COMPANION = r"(?:(?:my |your |meine[rm]? |deine[rm]? )?(?:mum|mom|dad|grandma|grandpa|mama|papa|oma|opa)\b|(?-i:[A-Z\u00c4\u00d6\u00dc])\w+)"
IN_COMPANY = re.compile(rf"\b(?:with|mit) {A_COMPANION}(?:, {A_COMPANION})*,? (?:and|und) {A_COMPANION}", re.IGNORECASE)
GOES_WITH_A_VERB = frozenset("up ein hinzu dazu daran dran drauf rein weg neu aus".split())
PUTS_IN = frozenset("ein hinzu dazu drauf rein".split())
KINDS = tuple((re.compile(offered, re.IGNORECASE), frozenset(words.split())) for offered, words in (
    (r"", "item thing sache sachen eintrag eintr\u00e4ge"), (r"[~/]|\w\.\w|\b(?:file|folder|datei|ordner)", "file folder datei dateien ordner"), (r"\bnot(?:e|iz)", "note notiz notizen"),
    (r"\b(?:remind|wake|erinner|weck)", "reminder erinnerung erinnerungen"), (r"calend[ae]r|\d ?(?:[ap]m|uhr)\b|event|appointment|termin", "event appointment termin termine")))
ONE_OF_A_KIND = frozenset("item thing sache eintrag file folder datei note notiz reminder erinnerung event appointment termin".split())
RUNS_LINES = frozenset("command script befehl befehle".split())
SAME_ORDER = tuple(frozenset(words.split()) for words in (
    "add put set create schedule save write setz setze trag trage schreib schreibe pack packe f\u00fcg f\u00fcge speicher speichere notier notiere erstell erstelle",
    "remind wake set create schedule add stell stelle setz setze erinner erinnere weck wecke",
    "delete remove erase trash bin rm weg l\u00f6sch l\u00f6sche entfern entferne", "run execute start launch starte f\u00fchr f\u00fchre", "move mv verschieb verschiebe"))
ANOTHER_ORDER = re.compile(rf"(?:{owner_named.ONE_ORDER.pattern}|(?:e-?mail|mail|message|text|call|remind|tell|maile?|erinnere?) \S.*)", re.IGNORECASE)
ENDS_A_REMINDER = re.compile(r"(?:delete|remove|erase|l\u00f6sche?|run|add) ", re.IGNORECASE)
ANY_KIND, ANY_ORDER = frozenset().union(*(kinds for _, kinds in KINDS)), frozenset().union(*SAME_ORDER)
STARTS_A_REMINDER = re.compile(r"(?:remind|wake|dich|erinner|weck)|(?:set|create|add|stell\w*) (?:the |an? |eine?n? )?(?:reminder|timer|alarm|erinnerung|wecker)", re.IGNORECASE)
SAYS_OF_WHAT = re.compile(r"\b(?:to|about|daran|an)\b", re.IGNORECASE)
ANOTHER_REMINDER = re.compile(r"(?:,|\band|\bund) (?:to|at|on|about|um|am)\b", re.IGNORECASE)
A_FILE_ENDING, STARTS_A_PATH = re.compile(r"\.\w+(?!\S)"), re.compile(r"(?<!\S)[~/]")
DAYS_AND_MONTHS = frozenset((*spoken_time.WEEKDAY.split("|"), *spoken_time.SHORT_WEEKDAYS, *spoken_time.MONTHS.split("|"), "am", "um", "at"))
COUNTS = {word: count for count, words in enumerate(("two zwei 2", "three drei 3", "four vier 4", "five f\u00fcnf 5", "six sechs 6"), 2) for word in words.split()}
COUNTED = re.compile(
    r"(?<!\bat )(?<!\bum )(?<!\bfor )(?<!\bf\u00fcr )\b(?:(?P<count>[^\W\d]+)(?= (?:of|von|davon)\b| ?(?:please|bitte)?\W*\Z)|(?:all|alle|the|die) (?P<all>\w+)(?= (?:of|von|davon)\b|(?: \w+)?\W*\Z)|(?P<of>\d)(?= (?:of|von|davon)\b))",
    re.IGNORECASE)
AT_A_PLACE = r"(?:first|second|third|fourth|fifth|last|latter|former|other|erste\w*|zweite\w*|dritte\w*|letzte\w*|andere\w*)"
PICKS_BY_PLACE = re.compile(
    rf"\b(?:(?:the|die|der|das|den) {AT_A_PLACE}(?= (?:one|of|please|bitte|und|and|{'|'.join(COUNTS)})\b|\W*\Z)|{AT_A_PLACE} (?:one|{'|'.join(COUNTS)})\b|(?:the|that|this|other) one\b|one(?= of\b| ?(?:please)?\W*\Z)|(?:half|some|most|either) of (?:the|them|these|those)\b|"
    r"eine?[ns]? (?:davon|von))",
    re.IGNORECASE)
NAMES_ONE_KIND = re.compile(r"\b(?:the|that|this|das|die|den|diese\w*) (?P<kind>\w+)", re.IGNORECASE)


def counted(said: str) -> int | None:
    found = (COUNTS.get(next(filter(None, count.groups())).casefold()) for count in COUNTED.finditer(said))
    return next(filter(None, found), None)


def is_a_command(offer: str) -> bool:
    return RUNS_A_LINE.match(offer) is not None


def commands_in(offer: str) -> list[str]:
    return BETWEEN_COMMANDS.split(RUNS_A_LINE.sub("", offer, count=1)) if is_a_command(offer) else []


def pieces_of(offer: str) -> list[str]:
    what = IN_COMPANY.sub(lambda found: JOINS_SEVERAL.sub(" ", found.group()), IN_QUOTES.sub(lambda found: re.sub(r"\W+", ".", found[1] or found[2]), offer.partition(" ")[2]))
    if is_a_command(offer):
        if len(commands := BETWEEN_COMMANDS.split(what)) > 1:
            return commands
        things = [word for word in what[PROGRAM_AND_ORDER.match(what).end():].split() if not word.startswith("-")]
        return [what] if len(things) == 2 and HAS_TWO_PLACES.match(what) else things
    if len(owner_named.written_paths(what)) > 1 and not (HAS_TWO_PLACES.match(offer) and not JOINS_SEVERAL.search(what)):
        what = BEFORE_A_PATH.sub(", ", what)
    return BETWEEN_SEVERAL.split(WORDS_WITH_A_SLASH.sub(lambda words: words.group().replace("/", ", "), what))


def holds_several_things(offer: str) -> bool:
    return len(pieces_of(offer)) > 1


def words_that_order(offer: str) -> str:
    commands = commands_in(offer)
    program = PROGRAM_AND_ORDER.match(commands[0]).group() if len(commands) == 1 else ""
    return f"{offer.partition(' ')[0]} {program} {'remind' if STARTS_A_REMINDER.match(offer) else ''}"


def holds_two_orders(offer: str) -> bool:
    first, *rest = map(str.strip, BETWEEN_SEVERAL.split(offer))
    another = ENDS_A_REMINDER if STARTS_A_REMINDER.match(first) and SAYS_OF_WHAT.search(first) else ANOTHER_ORDER
    return any(piece.split()[0].casefold() != first.partition(" ")[0].casefold() for piece in rest if another.match(piece))


def kinds_offered(offer: str) -> frozenset[str]:
    return frozenset().union(RUNS_LINES if is_a_command(offer) else (), *(kinds for offered, kinds in KINDS if offered.search(offer)))


def looks_like_one(offer: str) -> bool:
    if not holds_several_things(offer) or STARTS_A_REMINDER.match(offer) and not holds_two_orders(offer) and not ANOTHER_REMINDER.search(offer):
        return True
    return not JOINS_SEVERAL.search(offer) and all(len(mark.findall(offer)) < 2 for mark in (A_FILE_ENDING, STARTS_A_PATH))
