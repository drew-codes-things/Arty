import json
import logging
import re
import sqlite3
import time
import unicodedata
from datetime import datetime, timedelta
from typing import NamedTuple

import calendar_feed
import offered_times
import owner_named
import personal
import plain_requests
import reply_rules
import schedules
import spoken_time
import store
import timing
import who_typed
import yes_covers

log = logging.getLogger("brain")

TICKS, EMPTIES, MOVES, ENDS, REMOVES = "list_done", "list_clear", "calendar_change", "cancel_scheduled", "calendar_remove"
SMALL_STEPS = frozenset({TICKS, MOVES, ENDS})
WHAT_MAY_BE_UNCLEAR = SMALL_STEPS | {REMOVES}
ADDS_TO_A_LIST, ADDS_AN_EVENT, REMINDS = "list_add", "calendar_add", "schedule_task"
ITS_FIELDS = {TICKS: {"list", "items"}, MOVES: {"event_id", "title", "when", "duration_minutes", "location"}, ENDS: {"schedule_id"},
              ADDS_TO_A_LIST: {"list", "items"}, ADDS_AN_EVENT: {"title", "when", "duration_minutes", "location", "notes"},
              REMINDS: {"reminder_text", "message", "instructions", "when", "title"}}
LISTS_ALWAYS_KNOWN = frozenset({"shopping", "packing"})
SMALL_ADDITIONS = frozenset({ADDS_TO_A_LIST, ADDS_AN_EVENT, REMINDS})
SAYS_IT_REPEATS = re.compile(r"\b(?:every\w*|each|daily|weekly|fortnightly|monthly|yearly|annual\w*|weekdays|weekends|always|regular\w*|repeat\w*|recurring|birthday|anniversary|"
                             r"(?:mon|tues|wednes|thurs|fri|satur|sun)days|jede\w*|t\u00e4glich|w\u00f6chentlich|monatlich|j\u00e4hrlich|immer|wiederhol\w*|geburtstag|\w+tags|mittwochs|"
                             r"chaque|tou(?:s|tes) les|anniversaire|cada|tod[oa]s l[oa]s|cumplea\u00f1os)\b", re.IGNORECASE)
COUNTS_FROM_A_DAY = re.compile(r"\b(?:before|after|until|till|earlier|later|vor|nach|bis|eve)\b", re.IGNORECASE)
MADE_BY = {TICKS: ("list_add",), MOVES: ("calendar_add", "calendar_change"), ENDS: ("schedule_task",)}
HALF_A_DAY = timedelta(hours=12)
HALF_HOURS = (0, 30)
HOURS_INSIDE = {"morning": range(6, 12), "afternoon": range(12, 18), "evening": range(17, 23)}
MOST_CHARS = 500
MOST_TURNS_BACK = 3
MOST_WORDS_MEANT = 5
JUST_MADE_SECONDS = 24 * 3600
A_MINUTE = 60
NOTHING_CHANGED = "Nothing was changed. "
ONLY_THESE = NOTHING_CHANGED + 'This would do more than the user asked for. They only spoke of {items}, so call list_done with list "{list}" and items {items}, and nothing more.'
WITH_ITS_TIME = NOTHING_CHANGED + 'This would lose the time of the event. The user named no other time, so call calendar_change again with when "{when}".'
WHICH_ONE = NOTHING_CHANGED + "More than one fits what the user said. Ask the user which one is meant, name all of these with their day and time if they have one, and do nothing before the answer: {fitting}."

ROMANCE_TICKS = r"raye|coche|barre|tacha|marca|quita"
ROMANCE_MOVES = r"d\xe9place|d\xe9cale|mueve|cambia|pasa"
KIND_OF_STEP = {**owner_named.KIND_OF_CHANGE, TICKS: rf"{owner_named.KIND_OF_CHANGE[TICKS]}|{ROMANCE_TICKS}",
                MOVES: rf"{owner_named.KIND_OF_CHANGE[MOVES]}|make|lege?|{ROMANCE_MOVES}"}
ROMANCE_DAYS = {"lundi": "monday", "mardi": "tuesday", "mercredi": "wednesday", "jeudi": "thursday", "vendredi": "friday", "samedi": "saturday", "dimanche": "sunday",
                "lunes": "monday", "martes": "tuesday", "mi\xe9rcoles": "wednesday", "miercoles": "wednesday", "jueves": "thursday", "viernes": "friday",
                "s\xe1bado": "saturday", "sabado": "saturday", "domingo": "sunday"}
ONE_ROMANCE_DAY = re.compile(rf"(?<!\ble )(?<!\blos )(?:\b(?P<to>para el|al|el|au|\xe0|a) )?\b(?P<day>{'|'.join(ROMANCE_DAYS)})\b", re.IGNORECASE)
ROMANCE_SHOPPING_LIST = re.compile(r"\b(?:liste (?:de|des) courses|lista de (?:la )?compras?)\b", re.IGNORECASE)
DENIES_IN_SPANISH = re.compile(rf"\bno (?:{ROMANCE_TICKS}|{ROMANCE_MOVES})\b", re.IGNORECASE)
AS_BOUGHT = re.compile(r" (?:as|als) (?:bought|got|gekauft|besorgt|erledigt)\Z", re.IGNORECASE)
STARTS_SOMETHING_NEW = re.compile(r"(?:an?|another|some|new|ein\w*|neue\w*|une?|una|otr[oa]) ", re.IGNORECASE)
NAMES_A_KNOWN_ONE = re.compile(r"(?:the|my|our) ", re.IGNORECASE)
BETWEEN_THINGS = re.compile(r"[,&+]|\b(?:and|und|plus)\b", re.IGNORECASE)
ONLY_NO_AND_A_THING = re.compile(r"(?:no|nope|nah|nein)[,.] [^,.;!?]+[.!]?", re.IGNORECASE)
POINTS_BACK = re.compile(r"(?:it|that|this|these|those|das|es|dies\w*)\b", re.IGNORECASE)
SHORTEST_SHARED_ENDING = 4

ONLY_PLAIN_SIGNS = re.compile(r"(?:[\w\s.,;!?'&%+-]|(?<=\d):(?=\d))+")
COUNTS_THE_ORDERS = re.compile(
    rf"\A{owner_named.GREETING.pattern}(?:(?:a few|a couple of|two|three|four|five|\d|ein paar|zwei|drei|vier) )?(?:things|dinge|sachen)(?: (?:please|today|bitte|heute))?: ?",
    re.IGNORECASE)
ORDER_VERBS = (r"add|put|remind|remember|make|create|set|move|change|reschedule|rename|shift|push|bring|cancel|delete|remove|erase|take|tick|cross|check|mark|strike|"
               r"finish|complete|close|clear|empty|wipe|open|play|turn|switch|start|stop|drop|scrap|undo|forget|save|kill|bin|trash|edit|update|buy|"
               r"erinnere?|merke?|setze?|f\u00fcge?|schreibe?|trage?|verschiebe?|\u00e4ndere?|streiche?|l\u00f6sche?|entferne?|hake?|nimm|leere?|beende?|stoppe?|mache?|sage?|lege?|"
               rf"{ROMANCE_TICKS}|{ROMANCE_MOVES}")
NAMES_A_BRAND_OR_BAR = rf"(?:{ROMANCE_TICKS}) (?:de|del|du) (?!(?:la|mi|nuestra|ma|notre) (?:\w+ )?list|(?:\w+ ){{1,3}}(?:el|la|los|las|le|les) \w)"
ANY_ORDER = re.compile(rf"(?!{NAMES_A_BRAND_OR_BAR})(?:{ORDER_VERBS}) (?!(?:from|by|of|via|von)\b)\S.*", re.IGNORECASE)
POINTS_AT_WHAT_FOLLOWS = re.compile(r"\b(?:this|these|following|below|folgende\w*|dies\w*|hier)\b", re.IGNORECASE)
TAKES_WORDS_DOWN = re.compile(r"add|remind|remember|save|put|make|create|edit|update|schreibe?|erinnere?|merke?|sage?|trage?|setze?|f\u00fcge?|mache?", re.IGNORECASE)
STARTS_A_CLAUSE = rf"(?:{owner_named.RUNS}|{owner_named.DELETES}|{owner_named.CHANGES}|{ORDER_VERBS}|i|i've|we|we've|ich|wir|it|it's|es|please|bitte|can|could|kannst)"
BETWEEN_CLAUSES = re.compile(rf"(?P<ends>[.!?;]+(?=\s|\Z)|\n)|,|\s-+\s|\s(?:and|then|so|und|dann)(?: (?:then|also|dann|auch))?(?=\s{STARTS_A_CLAUSE}\b)", re.IGNORECASE)
OPENERS = (r"actually|no|nope|nah|wait|hang on|hold on|sorry|oops|whoops|oh|ah|hmm|well|instead|rather|my mistake|my bad|nein|halt|moment|warte|entschuldigung|"
           r"eigentlich|ach|ups|doch|stattdessen|lieber")
CORRECTS = re.compile(r"\b(?:actually|no|nope|nah|wait|hang on|hold on|sorry|oops|whoops|instead|rather|my mistake|my bad|nein|halt|moment|warte|entschuldigung|"
                      r"eigentlich|ups|doch|stattdessen|lieber)\b", re.IGNORECASE)
OPENER = re.compile(rf"(?:(?:{OPENERS})\b ?)+", re.IGNORECASE)
POLITE = re.compile(r"(?:(?:hey|hi|hello|hallo|ok|okay|great|good|arty|please|bitte|thanks|thank you|cheers|danke|also|auch|now|jetzt|then|dann)\b ?)+", re.IGNORECASE)
AT_THE_END = re.compile(r"(?: (?:please|bitte|thanks|thank you|danke|for me|f\u00fcr mich|instead|stattdessen|again|wieder|now|jetzt|then|dann|too|auch))+\Z", re.IGNORECASE)

SAYS_WHICH_OR_WHEN = frozenset(("all every alle alles later next first second third fourth fifth last erste ersten zweite zweiten dritte dritten letzte letzten "
                                "finished finish complete completed").split())
AROUND = (owner_named.AROUND_A_KEPT_THING - SAYS_WHICH_OR_WHEN) | frozenset(
    "them those these both our is are s ve sie ihn und and with mit of von vom dem auf nach zu zum zur our unser unsere unserem unserer meiner meinem one please just bitte mal doch".split())
AROUND_IN_ROMANCE = AROUND | frozenset("le la les l de du des ma mon mes notre nos el los las del mi mis nuestra nuestro liste lista".split())
BESIDE_AN_ORDER = frozenset("a an and the my our it its that those these them is are was s ve off on in for of at to list und der die das den dem es sie ihn mein meine meinen unser unsere".split())
DONE = frozenset("did done finished erledigt".split())
GOT = DONE | frozenset("got bought picked grabbed fetched found have had packed gekauft geholt besorgt gefunden eingepackt habe hab haben".split())
SAID_WITH_GOT = BESIDE_AN_ORDER | GOT | frozenset("i we just already today yesterday up some been has too also ich wir schon bereits gerade heute gestern auch".split())
IN_THE_WAY = frozenset("can cannot busy away working came closed kann bin passt geht".split())
SAID_OF_WHAT_IS_IN_THE_WAY = BESIDE_AN_ORDER | IN_THE_WAY | frozenset("i we t make do am m work day something up ich wir da weg nicht".split())
AROUND_A_TIME = AROUND | frozenset("same time day until till bis gleiche gleichen selbe selben zeit uhrzeit am um vor back forward".split())
BEFORE_OR_AFTER = re.compile(r"\b(?:vor|nach) (?:de[mn] )?\Z", re.IGNORECASE)
AWAY_FROM = re.compile(r"\b(?:from|off|von|vom|ab|del|de|du) (?:of )?(?:(?:the|dem|den|el|la|le) )?\Z", re.IGNORECASE)
OFF_A_TIME = re.compile(r"\boff (?:of )?(?:the )?\Z", re.IGNORECASE)
THE_SAME_TIME = re.compile(r"\b(?:at )?(?:the )?same (?:time|hour)\b|\b(?:zur )?(?:gleichen?|selben?) (?:uhr)?zeit\b", re.IGNORECASE)
MEANS = re.compile(
    r"(?:(?:i|we|ich|wir) (?:meant|mean|said|wanted|meinte|meine|wollte)(?: to say)?|(?:it|that|es|das)(?:'s| is| was| ist| war)(?: (?:meant|supposed) to be)?"
    r"|(?:it|that) should (?:be|have been)|(?:make|change|move) (?:it|that)(?: to)?|(?:mach|mache|verschiebe?) (?:es|das)(?: auf)?) (?P<new>\S.*)", re.IGNORECASE)
TURNS_DOWN = re.compile(r"(?:not|nicht|kein\w*) (?P<old>\S.*)", re.IGNORECASE)
SAYS_WHAT_WAS_MEANT = re.compile(r"(?:(?:i|we|ich|wir) (?:meant|mean|said|wanted|meinte|meine|wollte)|(?:it|that|es|das)(?:'s| is| was| ist| war) (?:meant|supposed)|change) ", re.IGNORECASE)
SMALL_TALK = frozenset(("problem problems worries worry awesome nice great good fine cool lovely perfect super amazing brilliant wonderful excellent fantastic sweet well bad better best ok okay "
                        "right true wrong sure yes yeah yep thanks thank cheers kidding joke funny harm rush matter way idea deal quick quickly snappy fast easy hard love loved enough ready welcome wow haha "
                        "seriously serious honestly honest really truly literally sincerely ernst ernsthaft ehrlich wirklich lol works interesting weird done quits what how there here thing things something nothing one gut toll klar prima egal schade schnell danke bitte").split())
OF_THE_SAME_KIND = frozenset("more less extra another other any some only cold fresh buy need want have like love got drink mehr weniger noch andere".split())
ANOTHER_WISH = frozenset("and und or oder but aber plus then dann so than".split())
ONLY_SAYS_WHAT_IS = re.compile(r"(?:it|that|es|das)(?:'s| is| was| ist| war) (?!(?:meant|supposed) )", re.IGNORECASE)
BETWEEN_NEW_AND_OLD = re.compile(r" (?:not|nicht|instead of|rather than|statt|anstatt) ", re.IGNORECASE)
MAY_BE_ANOTHERS = frozenset(("if unless or when because he she they him her his their says said say wrote writes told tells asked asks wants wanted not never "
                             "wenn falls oder weil er ihm ihr sagt sagte schreibt schrieb meint will nicht nie list lists liste").split())
ONE_THING = re.compile(r"\b(?:it|that|this|es|das)\b", re.IGNORECASE)
SOUNDS_DONE = re.compile(r"e?d\Z")


class Clause(NamedTuple):
    text: str
    verb: str = ""
    rest: str = ""
    is_an_aside: bool = False
    may_be_dictated: bool = False


class Meant(NamedTuple):
    new: str
    old: str = ""
    names_it: bool = False
    is_said_to_be: bool = True
    is_only_no_and_a_thing: bool = False


class Kept(NamedTuple):
    number: int
    words: frozenset
    is_the_owners: bool
    created: float


def telling(text: str, besides: frozenset = AROUND) -> frozenset:
    return frozenset(yes_covers.in_one_form(owner_named.words_in(text) - besides))


def plain_text(said: str) -> str:
    text = unicodedata.normalize("NFKC", plain_requests.tidied(said)).strip()
    if len(text) > MOST_CHARS or who_typed.in_speech_marks(text, who_typed.EVERY_SPEECH_START):
        return ""
    text = ROMANCE_SHOPPING_LIST.sub("shopping list", COUNTS_THE_ORDERS.sub("", text, count=1))
    return text if ONLY_PLAIN_SIGNS.fullmatch(text) and not DENIES_IN_SPANISH.search(text) else ""


def around(order: Clause) -> frozenset:
    return AROUND_IN_ROMANCE if re.fullmatch(rf"{ROMANCE_TICKS}|{ROMANCE_MOVES}", order.verb, re.IGNORECASE) else AROUND


def pieces_of(text: str) -> list[tuple[str, str]]:
    pieces, at = [], 0
    for found in BETWEEN_CLAUSES.finditer(text):
        pieces.append((" ".join(text[at:found.start()].split()), found["ends"] or ""))
        at = found.end()
    return [piece for piece in (*pieces, (" ".join(text[at:].split()), "\n")) if piece[0]]


def without_a_start(start: re.Pattern, text: str) -> str:
    return start.sub("", text, count=1) if start.match(text) else text


def clauses_in(text: str) -> list[Clause] | None:
    clauses, is_taking_down, has_ordered = [], False, False
    for piece, ends in pieces_of(text):
        said = without_a_start(POLITE, piece)
        said = said if has_ordered else without_a_start(POLITE, without_a_start(OPENER, said))
        if said:
            clause = clause_of(said, "?" in ends, is_taking_down)
            if clause is None:
                return None
            clauses.append(clause)
            has_ordered = has_ordered or not clause.is_an_aside
            is_taking_down = is_taking_down or bool(TAKES_WORDS_DOWN.fullmatch(clause.verb))
        is_taking_down = is_taking_down and not ends
    return clauses


def clause_of(said: str, is_a_question: bool, may_be_dictated: bool) -> Clause | None:
    asked = owner_named.ASKED_TO.match(f"{said} ")
    if is_a_question and not asked:
        return None
    order = AT_THE_END.sub("", said[asked.end():] if asked else said)
    order = owner_named.AFTER_THE_VERB.sub(r"\g<verb>", owner_named.with_the_verb_first(order) if asked else order)
    if not ANY_ORDER.fullmatch(order):
        return None if asked else Clause(order, is_an_aside=True)
    verb, _, rest = order.partition(" ")
    return Clause(order, verb, rest, may_be_dictated=may_be_dictated)


def what_was_meant(text: str) -> Meant | None:
    new, old, corrects, names_it, is_said_to_be = "", "", False, False, False
    for piece, ends in pieces_of(text):
        if "?" in ends:
            return None
        begun = without_a_start(POLITE, piece)
        said = AT_THE_END.sub("", without_a_start(OPENER, begun))
        corrects = corrects or bool(CORRECTS.search(begun[:len(begun) - len(without_a_start(OPENER, begun))]))
        if not said or POLITE.fullmatch(said):
            continue
        if found := TURNS_DOWN.fullmatch(said):
            if old:
                return None
            old = found["old"]
            continue
        found = MEANS.fullmatch(said)
        meant, *others = BETWEEN_NEW_AND_OLD.split(found["new"] if found else said)
        if new or len(others) > 1 or others and old:
            return None
        new, old, names_it = meant, others[0] if others else old, bool(SAYS_WHAT_WAS_MEANT.match(said))
        is_said_to_be = bool(found)
        corrects = corrects or is_said_to_be and not ONLY_SAYS_WHAT_IS.match(said)
    is_clear = (corrects or old) and new and not POINTS_BACK.match(new) and not owner_named.ONE_ORDER.fullmatch(new) and not any(map(says_more_than_a_thing, (new, old)))
    return Meant(new, old, names_it, is_said_to_be, bool(ONLY_NO_AND_A_THING.fullmatch(text))) if is_clear else None


def says_more_than_a_thing(text: str) -> bool:
    return bool(owner_named.words_in(text) & (MAY_BE_ANOTHERS | SMALL_TALK | ANOTHER_WISH)) or len(telling(text)) > MOST_WORDS_MEANT


def orders_before(name: str, before: tuple) -> list[str]:
    return [text for text in reversed(before[-MOST_TURNS_BACK:]) if any(yes_covers.is_offered(maker, text) for maker in MADE_BY[name])]


def was_just_made(kept: Kept, order: str) -> bool:
    return bool(kept.words) and kept.words <= telling(order) and time.time() - kept.created < JUST_MADE_SECONDS


def is_the_last_thing_made(kept: Kept, others: list[Kept], name: str, before: tuple) -> bool:
    order = next(iter(orders_before(name, before[-1:])), "")
    return is_the_one_made(kept, others, order)


def is_the_one_made(kept: Kept, others: list[Kept], order: str) -> bool:
    return was_just_made(kept, order) and not any(was_just_made(other, order) and not other.words < kept.words for other in others)


def is_named(kept: Kept, others: list[Kept], words: frozenset) -> bool:
    if kept.words and kept.words <= words:
        return not any(kept.words < other.words <= words or kept.words == other.words for other in others)
    shared = kept.words & words
    return bool(shared) and kept.is_the_owners and not any(shared & other.words for other in others)


def takes_it_back(clause: Clause, target: frozenset) -> bool:
    words = telling(clause.rest)
    return not words or target <= words or bool(POINTS_AT_WHAT_FOLLOWS.search(clause.rest))


def the_only_order(name: str, clauses: list[Clause]) -> Clause | None:
    orders = [clause for clause in clauses if re.fullmatch(KIND_OF_STEP[name], clause.verb, re.IGNORECASE)]
    return orders[0] if len(orders) == 1 and not orders[0].may_be_dictated else None


def points_past_another_order(clauses: list[Clause], order: Clause) -> bool:
    return any(not clause.is_an_aside for clause in clauses[:clauses.index(order)])


def asides_say(clauses: list[Clause], known: frozenset, plain_words: frozenset, needed: frozenset, may_go_on: bool) -> list[frozenset] | None:
    named, is_going_on = [], False
    for clause in clauses:
        if not clause.is_an_aside:
            is_going_on = False
            continue
        words = telling(clause.text, plain_words)
        is_told = bool(owner_named.words_in(clause.text) & needed) or is_going_on
        if not is_told or not words <= known:
            return None
        named, is_going_on = [*named, words], may_go_on
    return [words for words in named if words]


def orders_this(name: str, clauses: list[Clause] | None, known: frozenset, plain_words: frozenset, needed: frozenset) -> tuple[Clause, frozenset] | None:
    order = the_only_order(name, clauses) if clauses else None
    asides = asides_say(clauses, known, plain_words, needed, may_go_on=name == TICKS) if order else None
    is_unclear = asides is None or len(asides) > 1 and bool(ONE_THING.search(order.rest))
    return None if is_unclear or owner_named.names_another_kind(name, order.rest, known) else (order, frozenset().union(*asides))


def others_leave_it(clauses: list[Clause], order: Clause, target: frozenset) -> bool:
    return not any(takes_it_back(clause, target) for clause in clauses if clause is not order and not clause.is_an_aside)


def kept_items() -> dict[str, list[Kept]]:
    lists: dict[str, list[Kept]] = {}
    for row in personal.open_items():
        lists.setdefault(row["list"], []).append(Kept(row["id"], telling(row["item"]), not row["from_outside"], row["created"]))
    return lists


def is_the_list_meant(wanted: str, lists: dict[str, list[Kept]], order: str, said: str, words: frozenset) -> bool:
    for text in (order, said):
        named = {name for name in {wanted, *lists} if telling(name) and telling(name) <= telling(text)}
        if named:
            return wanted in named
    return not any(kept.words & words for name, rows in lists.items() if name != wanted for kept in rows)


def names_whole_things(texts: list[str], besides: frozenset, ignored: frozenset, chosen: list[Kept]) -> bool:
    things = [telling(thing, ignored | SAID_WITH_GOT) - besides for text in texts for thing in BETWEEN_THINGS.split(text)]
    return all(any(thing <= kept.words for kept in chosen) for thing in things)


def ticks_what_is_named(arguments: dict, said: str, before: tuple) -> bool:
    text, wanted, lists = plain_text(said), str(arguments.get("list") or ""), kept_items()
    rows = personal.open_items(wanted)
    name = personal._list_name(wanted)
    ticked = {row["id"] for row in personal.items_to_tick(rows, arguments.get("items"))}
    here = lists.get(name, [])
    if not text or not ticked:
        return False
    chosen = [kept for kept in here if kept.number in ticked]
    others = [kept for kept in here if kept.number not in ticked and kept.words not in {one.words for one in chosen}]
    known = frozenset().union(telling(name), *(kept.words for kept in here))
    clauses = clauses_in(text)
    if found := orders_this(TICKS, clauses, known, SAID_WITH_GOT, GOT):
        order, asides = found
        ordered = AS_BOUGHT.sub("", order.rest)
        in_the_order = telling(ordered, around(order))
        own_words = in_the_order - telling(name)
        words = own_words or asides
        if not own_words and points_past_another_order(clauses, order) or not in_the_order <= known or not is_the_list_meant(name, lists, order.rest, text, words):
            return False
        named_in = [ordered] if own_words else [clause.text for clause in clauses if clause.is_an_aside]
        if not names_whole_things(named_in, telling(name), around(order), chosen):
            return False
        is_meant = [is_named(kept, others, words) or not words and is_the_last_thing_made(kept, others, TICKS, before) for kept in chosen]
        return all(is_meant) and all(others_leave_it(clauses, order, kept.words) for kept in chosen)
    meant = what_was_meant(text)
    return meant is not None and len(chosen) == 1 and is_the_item_put_right(chosen[0], others, meant, before)


def sounds_alike(new: frozenset, kept: frozenset) -> bool:
    endings = {word[-SHORTEST_SHARED_ENDING:] for word in kept if len(word) > SHORTEST_SHARED_ENDING}
    return bool(new & kept) or any(word[-SHORTEST_SHARED_ENDING:] in endings for word in new if len(word) > SHORTEST_SHARED_ENDING)


def is_one_word_put_right(kept: Kept, new: frozenset, meant: Meant) -> bool:
    return meant.is_only_no_and_a_thing and len(new - kept.words) == len(kept.words - new) == 1 and not owner_named.words_in(meant.new) & OF_THE_SAME_KIND


def is_the_item_put_right(kept: Kept, others: list[Kept], meant: Meant, before: tuple) -> bool:
    new, old = telling(meant.new), telling(meant.old)
    if not new or new == kept.words or not (old or meant.is_said_to_be or is_one_word_put_right(kept, new, meant)):
        return False
    if old and not meant.is_said_to_be and len(new - kept.words) > 1 or not old and (new <= kept.words or not sounds_alike(new, kept.words)):
        return False
    if old:
        is_the_only_one = old <= kept.words and not any(old <= other.words for other in others)
        return is_the_only_one and any(was_just_made(kept, order) for order in orders_before(TICKS, before))
    return is_the_one_made(kept, [other for other in others if other.words != new], next(iter(orders_before(TICKS, before)), ""))


def in_english(text: str) -> str:
    return offered_times.in_english(ONE_ROMANCE_DAY.sub(lambda found: f"{'to ' if found['to'] else ''}{ROMANCE_DAYS[found['day'].lower()]}", text))


def spoken_times(text: str) -> tuple[list[str], str]:
    english = in_english(text)
    phrases = offered_times.times_in(english)
    for phrase in phrases:
        english = english.replace(phrase, " ", 1)
    return phrases, english


def is_only_before_or_after(text: str, phrases: list[str]) -> bool:
    return bool(phrases) and bool(BEFORE_OR_AFTER.search(in_english(text).rpartition(phrases[-1])[0]))


def is_only_away_from_a_time(text: str, phrases: list[str]) -> bool:
    if len(phrases) != 1:
        return False
    before = in_english(text).rpartition(phrases[0])[0]
    return bool(OFF_A_TIME.search(before) or spoken_time.read(phrases[0]).day and AWAY_FROM.search(before))


def fits(phrase: str, starts: datetime, now: datetime) -> bool:
    spoken, (read, is_all_day, repeat) = spoken_time.read(phrase), calendar_feed.parse_when(phrase, now)
    names_the_day = bool(spoken and (spoken.day or spoken.relative))
    is_that_day = read.date() == starts.date() or calendar_feed.is_a_bare_weekday(phrase, now.date()) and read.weekday() == starts.weekday()
    return repeat is None and (not names_the_day or is_that_day) and (is_all_day or (read.hour, read.minute) == (starts.hour, starts.minute))


def time_ordered(phrase: str, event: dict, now: datetime) -> datetime | None:
    spoken, starts = spoken_time.read(phrase), datetime.fromtimestamp(event["starts"])
    read, is_all_day, repeat = calendar_feed.parse_when(phrase, now)
    if repeat or event["repeat"] or is_all_day and event["all_day"]:
        return None
    if spoken and not (spoken.day or spoken.relative):
        return calendar_feed.on_the_events_day(read, starts, now)
    return calendar_feed.parse_when(f"{phrase} at {starts:%H:%M}", now)[0] if is_all_day else read


def moves_as_ordered(arguments: dict, phrases: list[str], event: dict) -> bool:
    now, starts, when = datetime.now(), datetime.fromtimestamp(event["starts"]), str(arguments.get("when") or "")
    if not phrases or not when:
        return not phrases and not when
    if len(phrases) > 2 or len(phrases) == 2 and not fits(phrases[0], starts, now):
        return False
    ordered = time_ordered(phrases[-1], event, now)
    names_no_clock = calendar_feed.parse_when(in_english(when), now)[1]
    given, _, repeat = calendar_feed.moved_to(in_english(when), event, now)
    return ordered is not None and not names_no_clock and repeat is None and abs((given - ordered).total_seconds()) < A_MINUTE


def moves_into_the_past(arguments: dict) -> bool:
    when, now = str(arguments.get("when") or ""), datetime.now()
    if not when:
        return False
    try:
        event = store.get_event(personal.note_number(arguments.get("event_id")))
        start, is_all_day, _ = calendar_feed.moved_to(in_english(when), event, now) if event else (now, True, None)
    except ValueError:
        return False
    except (sqlite3.Error, OverflowError) as error:
        log.warning("could not tell when an event would start, so the move is asked about: %s", error)
        return True
    return start.date() < now.date() if is_all_day else start <= now


def upcoming_events() -> dict[int, dict]:
    return {event["id"]: event for event in store.list_events() if event["ends"] > time.time() or event["repeat"]}


def kept_event(event: dict) -> Kept:
    return Kept(event["id"], telling(event["title"], yes_covers.SMALL_WORDS), not event["from_outside"], event["created"])


def new_details(arguments: dict) -> frozenset:
    return telling(" ".join(str(arguments.get(field) or "") for field in ("title", "location", "duration_minutes")))


def changes_what_is_named(arguments: dict, said: str, before: tuple) -> bool:
    text, events = THE_SAME_TIME.sub(" ", plain_text(said)).strip(), upcoming_events()
    event = events.get(personal.note_number(arguments.get("event_id")))
    if not text or event is None:
        return False
    kept, others = kept_event(event), [kept_event(other) for number, other in events.items() if number != event["id"]]
    known, details = kept.words | telling(event["location"]), new_details(arguments)
    clauses = clauses_in(text)
    asides = [clause._replace(text=spoken_times(clause.text)[1]) if clause.is_an_aside else clause for clause in clauses or []]
    meant = what_was_meant(text)
    if meant is None and (found := orders_this(MOVES, asides, known, SAID_OF_WHAT_IS_IN_THE_WAY, IN_THE_WAY)):
        order, named_aside = found
        phrases, rest = spoken_times(order.rest)
        words = telling(rest, AROUND_A_TIME | around(order))
        is_unnamed = not words & known and (points_past_another_order(asides, order) or bool(words) and not ONE_THING.search(order.rest))
        names_no_new_time = is_only_before_or_after(order.rest, phrases) or is_only_away_from_a_time(order.rest, phrases)
        if is_unnamed or names_no_new_time or may_start_something_new(order):
            return False
        named = (words & known) or named_aside
        is_meant = is_named(kept, others, named) if named else is_the_last_thing_made(kept, others, MOVES, before)
        return is_meant and says_every_detail(words, known, details) and others_leave_it(asides, order, kept.words) and moves_as_ordered(arguments, phrases, event)
    if meant is None or meant.old and not is_the_old_time(meant.old, event):
        return False
    phrases, rest = spoken_times(meant.new)
    if not (phrases or meant.names_it or meant.old) or is_only_before_or_after(meant.new, phrases):
        return False
    order = next(iter(orders_before(MOVES, before)), "")
    return is_the_one_made(kept, others, order) and says_every_detail(telling(rest, AROUND_A_TIME), known, details) and moves_as_ordered(arguments, phrases, event)


def may_start_something_new(order: Clause) -> bool:
    return bool(STARTS_SOMETHING_NEW.match(order.rest)) or order.verb.casefold() == "make" and not NAMES_A_KNOWN_ONE.match(order.rest)


def says_every_detail(words: frozenset, known: frozenset, details: frozenset) -> bool:
    return words <= known | details and details <= words | known


def is_the_old_time(old: str, event: dict) -> bool:
    phrases, rest = spoken_times(old)
    if not phrases:
        return telling(rest, AROUND_A_TIME) <= telling(event["title"])
    return len(phrases) == 1 and not telling(rest, AROUND_A_TIME) and fits(phrases[0], datetime.fromtimestamp(event["starts"]), datetime.now())


def kept_reminder(row: dict) -> Kept:
    return Kept(row["id"], telling(f"{row['title']} {row['message']}", yes_covers.SMALL_WORDS), True, row["created"])


def without_its_ending(word: str) -> str:
    return SOUNDS_DONE.sub("", word)


def ends_what_is_named(arguments: dict, said: str, before: tuple) -> bool:
    text = plain_text(said)
    rows = {row["id"]: row for row in store.list_schedules() if schedules.is_reminder(row) and row["next_run"]}
    row = rows.get(personal.note_number(arguments.get("schedule_id")))
    if not text or row is None:
        return False
    kept, others = kept_reminder(row), [kept_reminder(other) for number, other in rows.items() if number != row["id"]]
    clauses, stems = clauses_in(text), {without_its_ending(word) for word in kept.words}
    said_as_done = {word for word in owner_named.words_in(text) - kept.words if SOUNDS_DONE.search(word) and without_its_ending(word) in stems}
    known = kept.words | said_as_done
    if not (found := orders_this(ENDS, clauses, known, SAID_WITH_GOT, DONE | said_as_done)):
        return False
    order, asides = found
    words = telling(order.rest)
    if not words and points_past_another_order(clauses, order):
        return False
    named = words or frozenset(word for word in kept.words if without_its_ending(word) in {without_its_ending(said) for said in asides})
    is_meant = is_named(kept, others, named) if named else is_the_last_thing_made(kept, others, ENDS, before)
    return is_meant and words <= kept.words and others_leave_it(clauses, order, kept.words)


def gives_unknown_fields(name: str, arguments: dict) -> bool:
    return any(value not in (None, "", []) for field, value in arguments.items() if field not in ITS_FIELDS[name])


def does_more_than_said(name: str, arguments: dict, said: str) -> bool:
    if name not in SMALL_STEPS:
        return False
    if gives_unknown_fields(name, arguments):
        return True
    ticks_nothing = name == TICKS and not personal.items_to_tick(personal.open_items(arguments.get("list") or ""), arguments.get("items"))
    return name != ENDS and not ticks_nothing and not is_ordered(name, arguments, said)


def adds_more_than_said(name: str, arguments: dict, said: str, typed: tuple) -> bool:
    if name not in SMALL_ADDITIONS:
        return False
    if gives_unknown_fields(name, arguments):
        return True
    if name == ADDS_TO_A_LIST:
        return is_for_another_list(arguments, said)
    is_a_job = name == REMINDS and arguments.get("instructions") and not (arguments.get("reminder_text") or arguments.get("message"))
    if is_a_job and reply_rules.REMIND_REQUEST.search(said):
        return True
    return is_for_another_time(str(arguments.get("when") or ""), said, typed)


def names_of_lists() -> frozenset:
    try:
        return LISTS_ALWAYS_KNOWN.union(row["list"] for row in personal.open_items())
    except sqlite3.Error:
        log.exception("could not read the lists, so only the usual ones are known by name")
        return LISTS_ALWAYS_KNOWN


def is_for_another_list(arguments: dict, said: str) -> bool:
    words, wanted = telling(said), telling(personal._list_name(arguments.get("list")))
    is_one_named = any(telling(name) and telling(name) <= words for name in names_of_lists())
    return is_one_named and bool(arguments.get("list")) and not wanted <= words


def is_for_another_time(when: str, said: str, typed: tuple) -> bool:
    now = datetime.now()
    try:
        given, is_all_day, repeat = calendar_feed.parse_when(offered_times.in_english(when), now)
    except (ValueError, OverflowError):
        return False
    if repeat:
        return not SAYS_IT_REPEATS.search(" ".join(typed[-MOST_TURNS_BACK - 1:]))
    phrases, parts = spoken_times(said)[0], parts_named(said)
    moments = [moment for phrase in phrases if (moment := moment_said(phrase, given, is_all_day, now, parts))]
    return bool(moments) and given not in moments and not COUNTS_FROM_A_DAY.search(said)


def parts_named(said: str) -> set[str]:
    parts = {spoken_time.read(phrase).part for phrase in spoken_times(said)[0]}
    return parts | {"morning"} if offered_times.WAKES.search(said) else parts


def moment_in_the_part(part: str, phrase: str, given: datetime, now: datetime) -> datetime:
    as_today = phrase.lower().replace(f"this {part}", "today")
    day = calendar_feed.parse_when(as_today, now)[0].date()
    is_half_an_hour_inside = given.hour in HOURS_INSIDE[part] and given.minute in HALF_HOURS
    names_the_day = as_today == phrase.lower()
    fits_the_part = is_half_an_hour_inside or names_the_day and (given.hour, given.minute) >= timing.SMALL_HOURS_END
    return given if given.date() == day and fits_the_part else datetime.combine(day, given.time()).replace(hour=HOURS_INSIDE[part].start, minute=0)


def is_the_other_half(spoken: spoken_time.Spoken, said: datetime, given: datetime, now: datetime, parts: set[str]) -> bool:
    if not spoken.is_open() or given.date() != said.date() or abs(given - said) != HALF_A_DAY:
        return False
    clock = given.hour, given.minute
    is_in_a_part_named = any(spoken.clock.in_part(part) == clock for part in parts)
    return clock >= timing.SMALL_HOURS_END and (said <= now or is_in_a_part_named)


def moment_said(phrase: str, given: datetime, is_all_day: bool, now: datetime, parts: set[str]) -> datetime | None:
    spoken = spoken_time.read(phrase)
    try:
        if spoken.day and not spoken.clock and spoken.part in HOURS_INSIDE and not is_all_day:
            return moment_in_the_part(spoken.part, phrase, given, now)
        said, names_no_clock, _ = calendar_feed.parse_when(phrase, now)
    except (ValueError, OverflowError):
        return None
    is_in_the_small_hours = (said.hour, said.minute) < timing.SMALL_HOURS_END
    if not (spoken.day or spoken.names_only_a_clock() and is_in_the_small_hours):
        return None
    if names_no_clock and not is_all_day:
        clock = given.hour, given.minute
        nights_on = timing.nights_small_hours_shift((said.date() - now.date()).days, clock, phrase.lower(), now)
        return datetime.combine(said.date() + timedelta(days=nights_on), given.time())
    return given if is_the_other_half(spoken, said, given, now, parts) else said


def things_that_fit(name: str, arguments: dict, said: str) -> list[tuple[str, bool]]:
    clauses = clauses_in(plain_text(said))
    order = the_only_order(name, clauses) if clauses and len(clauses) == 1 else None
    if order is None or owner_named.names_another_kind(name, order.rest, frozenset()):
        return []
    if name == TICKS:
        wanted = personal._list_name(arguments.get("list"))
        words = telling(AS_BOUGHT.sub("", order.rest), around(order)) - telling(wanted)
        return [(row["item"], row["from_outside"]) for row in personal.open_items(wanted) if words and words <= telling(row["item"])]
    if name == ENDS:
        rows = [row for row in store.list_schedules() if schedules.is_reminder(row) and row["next_run"]]
        return [(schedules.schedule_line(row), False) for row in rows if telling(order.rest) <= kept_reminder(row).words]
    words = telling(spoken_times(order.rest)[1], AROUND_A_TIME | around(order)) if name == MOVES else telling(order.rest)
    return [(calendar_feed._next(event), event["from_outside"]) for event in upcoming_events().values()
            if words <= kept_event(event).words | telling(event["location"]) | (telling(owner_named.day_words(event["starts"])) if name == REMOVES else frozenset())]


def which_one(name: str, arguments: dict, said: str) -> str:
    fitting = things_that_fit(name, arguments, said) if name in WHAT_MAY_BE_UNCLEAR else []
    has_words_of_others = any(is_from_outside for _, is_from_outside in fitting)
    return WHICH_ONE.format(fitting="; ".join(what for what, _ in fitting)) if len(fitting) > 1 and not has_words_of_others else ""


def smaller_step(name: str, arguments: dict, said: str, before: tuple = ()) -> str:
    try:
        if name in (TICKS, EMPTIES):
            wanted = personal._list_name(arguments.get("list"))
            named = [row["item"] for row in personal.open_items(wanted) if ticks_what_is_named({"list": wanted, "items": [row["item"]]}, said, before)]
            if named:
                return ONLY_THESE.format(items=json.dumps(named, ensure_ascii=False), list=wanted)
        if name == MOVES and not moves_into_the_past(arguments):
            event = upcoming_events().get(personal.note_number(arguments.get("event_id")))
            clock = f"{datetime.fromtimestamp(event['starts']):%H:%M}" if event else ""
            when = f"{arguments.get('when')} at {clock}"
            if event and changes_what_is_named({**arguments, "when": when}, said, before):
                return WITH_ITS_TIME.format(when=when)
        return which_one(name, arguments, said)
    except (sqlite3.Error, ValueError, OverflowError):
        return ""


READS = {TICKS: ticks_what_is_named, MOVES: changes_what_is_named, ENDS: ends_what_is_named}


def is_ordered(name: str, arguments: dict, said: str, before: tuple = ()) -> bool:
    if name not in SMALL_STEPS or gives_unknown_fields(name, arguments):
        return False
    try:
        return READS[name](arguments, said, before)
    except (sqlite3.Error, ValueError, OverflowError):
        return False
