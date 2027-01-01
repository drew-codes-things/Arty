import re
from datetime import datetime
from typing import Callable, NamedTuple

import file_loss
import message_source
import offer_pieces
import offered_times
import owner_named
import plain_requests
import policy
import private_saves
import short_yes
import timing
import who_typed

from archive import message_text
from reply_rules import OFFER_SENTENCE

OFFER = re.compile(
    r"(?:(?:so|ok|okay|also|then|now|well|alright|sure|gut|dann)\b,? )*"
    r"(?:(?:shall|should|can|may) i|(?:do you )?want me to|would you like me to|(?:is it )?(?:ok|okay) (?:if i|for me to)|(?:soll|darf|kann) ich|(?:m\u00f6chtest|willst) du,? dass ich)"
    r" (?:just |bitte |go ahead and )?(?P<what>.+?)(?: (?:for you|f\u00fcr dich|now|jetzt|then|dann|too|as well|auch))*\?", re.IGNORECASE)
MORE_THAN_ONE_WAY = re.compile(r"\b(?:or|oder|except|but|unless|instead|au\u00dfer|aber|statt)\b", re.IGNORECASE)
BETWEEN_THINGS = re.compile(r", (?:and |und )?| and | und ")
A_THING = re.compile(r"(?:the|my|your|die|der|den|das|dein\w*)\b|[~/]|[\w-]+\.\w", re.IGNORECASE)
POINTS_BACK = re.compile(
    r"\b(?:it|them|daran)\b|\bthat(?= (?:to|in|into|on|onto|as|for|down|at|off|by|every|today|tonight|tomorrow)\b|\Z)"
    r"|\b(?:es|das|sie|ihn)(?= (?:auf|in|im|als|f\u00fcr|zu|an|am|um|heute|morgen)\b| \w+en\Z|\Z)", re.IGNORECASE)
SOMEONE_WROTE_IN_GERMAN = re.compile(r"\b(?:schreibt|schrieb|sagt|sagte|fragt|fragte|meint|meinte|antwortet)\b[^\n:]{0,60}: ?$", re.IGNORECASE | re.MULTILINE)
AFTER_A_COLON = re.compile(r":\s*\n\s*\Z")
IN_BACKTICKS = re.compile(r"`([^`\n]+)`")
YOURS = frozenset("your yours you dein deine deinen deiner dich dir f\u00fcr called named".split())

WRITES_A_FILE = re.compile(r"(?!.*\b(?:copy|copies|backup|kopie|sicherung)\b)(?:write|save|create|make|put|edit|change|update|fix|add|append|schreibe?|speichere?|erstelle?|\u00e4ndere?)\b", re.IGNORECASE)
REMINDS = "schedule_task"
HOLDS_ONE_THING = frozenset((REMINDS, "calendar_add"))
GERMAN_ADDS = {
    "list_add": r"setz|schreib|pack|f\u00fcg", REMINDS: r"erinner|timer|wecker|dich\b.*weck|weck\w* dich", "note_save": r"notier|notiz|speicher", "calendar_add": r"trag|kalender|termin",
    "deadline_add": r"frist|abgabe", "tasks_add": r"aufgabe", "start_background_task": r"hintergrund"}
ROMANCE_ADDS = re.compile(r"(?:r?ajoute[rz]?|mets|note|a[\u00f1n][a\u00e1]d\w*|agr[e\u00e9]ga\w*|pon(?:l[aeo]s?|me)?|ap[u\u00fa]nta\w*|an[o\u00f3]ta\w*)\b", re.IGNORECASE)
MAY_BE_ADDED_IN_ROMANCE = frozenset({"list_add", "note_save", "calendar_add", "deadline_add", "tasks_add"})
ADDS_SOMETHING = frozenset({"list_add", "note_save", "keep_add", "calendar_add", "deadline_add", "tasks_add", "card_add", "read_later_add", "schedule_task",
                            "start_background_task", "memory__create_entities", "memory__add_observations", "memory__create_relations"})
SAYS_WHICH_TIME = frozenset("every next first second third fourth last all alle".split())
SMALL_WORDS = owner_named.AROUND_A_KEPT_THING - SAYS_WHICH_TIME | YOURS | frozenset("a an of is are be i me and with it's time reminder um am im zu front top again these those".split())
SAYS_NOTHING_NEW = frozenset("a an the to is are be of and at on in for my your you me der die das den dem ein eine einen ist und um am im".split())
TALK = SAYS_NOTHING_NEW | frozenset((
    "we re i m ve am have has had got get gets need needs want wants must should buy bought ran run running low short almost nearly some any more there our "
    "please do does did can could how about finished handed gone what due read us "
    "and und wir ich brauche brauchen noch muss m\u00fcssen habe haben hab ist sind kaufen gekauft bitte beim unser unsere").split())
MAY_SAY = {
    REMINDS: frozenset("time s up over ready done timer reminder alarm wake waking get call zeit fertig wecker weckruf wecke wecken aufwecken aufwachen aufstehen erinnerung".split()),
    "start_background_task": frozenset("look into find out research check user".split())}
MAY_LEAVE_OUT = SAYS_NOTHING_NEW | frozenset("too also down them auch sie ihn zum zur ans daran erinnern stellen notieren setze schreibe".split())
A_JOB_MAY_LEAVE_OUT = frozenset("background hintergrund let know tell when what s".split())
IN_ENGLISH = {
    "einkauf": "shopping", "liste": "list", "kalender": "calendar", "abend": "evening", "heute": "today", "morgen": "tomorrow", **dict.fromkeys(("alle", "jede", "jeden", "jeder", "jedes"), "every"), **dict.fromkeys(("n\u00e4chste", "n\u00e4chsten", "n\u00e4chster", "n\u00e4chstes"), "next"), "minuten": "minute", "stunde": "hour", "stunden": "hour", "montag": "monday", "dienstag": "tuesday",
    "mittwoch": "wednesday", "donnerstag": "thursday", "freitag": "friday", "samstag": "saturday", "sonntag": "sunday"}
CLOCK = re.compile(r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d\d))?(?: ?(?P<half>[ap])\.?m\b\.?| ?(?P<uhr>uhr)\b)?", re.IGNORECASE)
BARE_HOUR = re.compile(r"\b(?:at|um) (?P<hour>\d{1,2})\b", re.IGNORECASE)
HALF_A_DAY = 12
GREETS = re.compile(r"\b(?:good morning|guten (?:morgen|tomorrow))\b|\A(?:don['\u2019]t forget|remember|denk (?:bitte )?daran|vergiss nicht)\b", re.IGNORECASE)
RELATES_TWO, WHEN = "memory__create_relations", "when"
A_SPAN = re.compile(r"\b(?:to|until|till|bis)\b|\d\s*[-\u2013]\s*\d", re.IGNORECASE)
BETWEEN_ITEMS = re.compile(r"[,;\n]+")
MAY_POINT_BACK = ADDS_SOMETHING | {"calendar_change", "deadline_done", "list_done", "pause_job", "resume_job", "move_task_first"}
A_JOB_MAY = re.compile(
    r"(?:please )?(?:compare|research|find(?: out)?|look(?: (?:for|into|up|at|through))?|search(?: for)?|read(?! out)(?: through)?|summari[sz]e|check(?! in\b|.*\b(?:out|off)\b)|count|plan|"
    r"(?:write|make|draft|prepare) (?:me )?an? (?:short )?(?:summary|overview|comparison|list|plan)|vergleiche?|recherchiere?|suche?|finde?|lies|pr\u00fcfe?)\b"
    r"|.* (?:vergleichen|recherchieren|suchen|heraussuchen|herausfinden|lesen|pr\u00fcfen|zusammenfassen)\Z", re.IGNORECASE)
ONE_MORE_THING = re.compile(r"(?:the|my|your|their|its|an?) \w+|\w+s", re.IGNORECASE)
BETWEEN_STEPS = re.compile(r"[,.;:!?\n&+/()\u2013]+|\s-+\s|\b(?:and|then|or|but|while|before|after|by|so|until|if|when|plus|und|dann|oder|bevor|nachdem|indem|damit)\b", re.IGNORECASE)
A_PURPOSE = re.compile(r"(?<!\bhow)(?<!\bwhere)(?<!\bwhat) (?:to|zu) (?!(?:the|my|your|an?|\d+)\b)(?-i:[a-z])|\b(?:quickly|immediately|automatically)\b", re.IGNORECASE)
KEEPS_AS_IT_IS = re.compile(r"(?:write|save|store|create|schreibe?|speichere?|erstelle?)\b", re.IGNORECASE)
NEEDS_NO_DETAILS = frozenset({"wake_pc"})
IS_A_QUESTION = re.compile(r"[?\uff1f\u061f]")
IN_DOUBT = re.compile(r"\b(?:if|unless|only|maybe|perhaps|except|but|or|not|never|no|wenn|falls|sofern|solange|sobald|as long as|provided|nur|vielleicht|au\u00dfer|aber|oder|nicht|nie|niemals|nein|keine?n?|"
                      r"si|sauf|salvo|seulement|solo|s\u00f3lo|peut-\u00eatre|quiz\u00e1s?|tal vez|mais|pero|ne|pas|jamais|nunca)\b|n't\b", re.IGNORECASE)
AT_SOME_LATER_TIME = re.compile(r"\b(?:later|sp\u00e4ter|nachher|plus tard|m[a\u00e1]s tarde|luego|despu[e\u00e9]s|another time|not yet)\b", re.IGNORECASE)
ON_ANOTHER_DAY = re.compile(r"\b(?:tomorrow|tonight|next \w+|morgen|demain|ma\u00f1ana)\b", re.IGNORECASE)
WHERE_TO = re.compile(r"\b(?:to|on|onto|in|into) (?P<where>.+)", re.IGNORECASE)
POINTS_AT_THE_OFFER = frozenset("it them that this these those the a to on in my your me es sie das ihn die der den".split())
PROMISES_ON_A_YES = re.compile(r"\b(?:say|says?|reply|answer|type|give me)\b[^.?!\n]{0,20}\b(?:yes|ok|okay|word|go-ahead|ja|oui|s\u00ed)\b", re.IGNORECASE)
JUST_YES_OR_NO = "{question} Please just say yes or no."
WHICH_ONE = "I asked about more than one thing: \"{question}\" So I haven't done anything. Which one do you mean?"
CAN_BE_UNDONE = ADDS_SOMETHING - {"start_background_task"}
AN_ARTICLE = re.compile(r"(?<![\w~/.-])an? (?!(?:and|und|please|bitte)\b)(?=\w{2})", re.IGNORECASE)
ACTS_ON_A_YES = re.compile(r"\b(?:do|go) \w+", re.IGNORECASE)
A_PLACE = re.compile(r"\b(?:to|in|on|onto|into|from|off|auf|im|ins|zu|zur|von|aus) (?:(?:the|my|your|die|der|den|dem|mein\w*|dein\w*) )?(?P<where>(?:(?!and |und )[\w-]+ ){0,3}?(?:calendar|list|notes|reminders|tasks|kalender|\w*liste|notizen|erinnerungen|aufgaben))\b", re.IGNORECASE)
STANDS_AT_A_PLACE = re.compile(r"(?<!\S)(?:to|into|in|inside|under|from|on|onto|at|nach|zu|aus|von|auf|unter) (?:(?:the|my|your|dem|den|der|die|das|folder|directory|ordner) )*\S+", re.IGNORECASE)
ENDS_IN_A_PLACE = re.compile(r"((?:mv|cp|rsync|move|copy) .*\S)\s+[^-\s]\S*((?:\s+-\S+)*)\s*\Z", re.IGNORECASE)
STARTS_WITH_A_MODE = re.compile(r"(chmod(?: -\w+)*?(?= [0-7]{3,4} | [ugoa]*[+=]| [ugoa]+-)|(?:chown|chgrp)(?: -\w+)*) \S+")
POINTS_SOMEWHERE = re.compile(r"\b(?:to|in|on|onto|into|from|about|auf|zu|von)\b", re.IGNORECASE)
MEANS_EVERY_THING = frozenset("both all everything every alles beide beides".split())
MEANS_TWO_THINGS = frozenset("both beide beides".split())
POINTS_AT_IT = MEANS_EVERY_THING | frozenset("damit it that this them those these es das sie me mich".split())
TELLS_NOTHING_APART = frozenset("the to on in my your you and und der die den of please bitte pls now jetzt mal doch do for f\u00fcr mir me mich".split())
IN_A_CLOCK = re.compile(r"(?<=\d):(?=\d\d(?!\d))")
ONLY_THIS = re.compile(r"\b(?:just|only|nur)\b", re.IGNORECASE)


class Answered(NamedTuple):
    reply: str = ""
    said_before: str = ""
    offered_at: datetime | None = None
    now: datetime | None = None
    has_read_others_words: bool = False
    is_half_a_yes: bool = False
    place: str = ""


class Reminder(NamedTuple):
    offer: str = ""
    pointed_at: str = ""
    when: str = ""
    wakes: bool = False


def is_typed(messages: list[dict]) -> bool:
    return any(map(short_yes.is_a_yes, who_typed.in_each(messages)[-1:]))


def names_in(piece: str) -> list[str]:
    return [word for word in in_order(AN_ARTICLE.sub("", piece)) if word not in TELLS_NOTHING_APART]


def things_in(offer: str) -> list[list[str]]:
    return list(filter(None, map(names_in, offer_pieces.pieces_of(offer))))


def picks_one_of_several(said: str, offer: str) -> bool:
    words = {*in_order(ACTS_ON_A_YES.sub(" ", said))[1:]}
    return offer_pieces.holds_several_things(offer) and any(map(words.intersection, things_in(offer))) and not all(map(words.intersection, things_in(offer)))


def orders_named(offer: str) -> set[str]:
    own = {*in_order(offer_pieces.words_that_order(offer))}
    return set() if offer_pieces.holds_two_orders(offer) else own.union(*(same for same in offer_pieces.SAME_ORDER if own & same))


def without_the_place(text: str, offer: str) -> tuple[str, str]:
    said, offered = A_PLACE.search(text), list(A_PLACE.finditer(offer.rstrip()))
    if not said or offered and not (offered[0].end() == len(offer.rstrip()) and {*names_in(said["where"])} <= {*names_in(offered[0]["where"]), "list"}
                                    and not any(map(POINTS_SOMEWHERE.search, offer_pieces.BETWEEN_SEVERAL.split(offer[:offered[0].start()])[:-1]))):
        return text, ""
    return f"{text[:said.start()]} {text[said.end():]}", "" if offered else said["where"]


def lists_every_thing(wish: str, offer: str, verbs: set[str]) -> bool:
    things, named = things_in(offer), [words for piece in offer_pieces.BETWEEN_SEVERAL.split(wish) if (words := {*names_in(piece)}) - verbs]
    shared = set.intersection(*map(set, things)) if things else set()
    beside = shared.union(verbs, ("buy", "get"), *map(in_order, offered_times.times_in(offer)))
    leading = [next((word for word in thing if word not in beside), thing[0]) for thing in things]
    if len(named) != len(things) or len(things) < 2:
        return False
    for lead, thing in zip(leading, things):
        if (said := next((words for words in named if lead in words and words - verbs <= {*thing}), None)) is None:
            return False
        named.remove(said)
    return True


def files_or_one(piece: str) -> int:
    return max(1, len(owner_named.written_paths(STANDS_AT_A_PLACE.sub("", piece))))


def holds_more_than_two(offer: str) -> bool:
    if offer_pieces.is_a_command(offer):
        lines = offer_pieces.commands_in(offer)
        if len(lines) == 1:
            offer = "run " + STARTS_WITH_A_MODE.sub(r"\1", ENDS_IN_A_PLACE.sub(r"\1\2", lines[0]))
        return sum(map(bool, map(str.strip, offer_pieces.pieces_of(offer)))) > 2
    what = offer.partition(" ")[2]
    if len(owner_named.written_paths(what)) < 2:
        return len(things_in(offer)) > 2
    return sum(files_or_one(piece) for piece in offer_pieces.BETWEEN_SEVERAL.split(what) if names_in(piece)) > 2


def in_one_form_for(words: frozenset, offer: str) -> set[str]:
    return in_one_form(words - MEANS_TWO_THINGS if holds_more_than_two(offer) else words)


def words_for_all_of_them(said: str, offer: str) -> set[str]:
    things = things_in(offer)
    numbers = {word for word, count in offer_pieces.COUNTS.items() if count == len(things)}
    return numbers if offer_pieces.counted(said) == len(things) and not any(numbers & {*thing} & {*in_order(said)} for thing in things) else set()


def says_only_all_of_them(said: str, offer: str) -> bool:
    words, counted = {*in_order(said)}, words_for_all_of_them(said, offer)
    return bool(offer_pieces.holds_several_things(offer) and words & (in_one_form_for(MEANS_EVERY_THING, offer) | counted)
                and words <= in_one_form_for(POINTS_AT_IT, offer) | TELLS_NOTHING_APART | counted)


def says_both_of_more_than_two(said: str, offer: str) -> bool:
    words = {*in_order(said)} - orders_named(offer)
    return holds_more_than_two(offer) and bool(words & in_one_form(MEANS_TWO_THINGS)) and words <= in_one_form(POINTS_AT_IT) | TELLS_NOTHING_APART


def points_at_the_whole(wish: str, offer: str, orders: set[str]) -> bool:
    counted = words_for_all_of_them(wish, offer)
    words, every, pointing = {*in_order(wish)}, in_one_form_for(MEANS_EVERY_THING, offer) | counted, in_one_form_for(POINTS_AT_IT, offer) | counted
    if words & (pointing | TELLS_NOTHING_APART) & {*in_order(" ".join(re.sub(r".*/|\.\w+\Z", "", path) for path in owner_named.written_paths(offer)))}:
        return False
    left = words - pointing - (TELLS_NOTHING_APART - {"on"} if "off" in in_order(offer) else TELLS_NOTHING_APART)
    kinds, things = left & offer_pieces.kinds_offered(offer), things_in(offer)
    is_one = offer_pieces.looks_like_one(offer) or len(offer_pieces.commands_in(offer)) == 1 and kinds <= offer_pieces.RUNS_LINES
    if kinds and not (is_one or words & every and all(len({kind in thing for thing in things}) == 1 for kind in kinds)):
        return False
    verbs = left - kinds - (offer_pieces.GOES_WITH_A_VERB if left & orders & offer_pieces.ANY_ORDER else set())
    return not verbs or bool(words & pointing or kinds) and len(verbs) == 1 and verbs <= orders


def reads_as_a_yes_to(said: str, offer: str) -> tuple[bool, str]:
    whole = short_yes.wish_after(short_yes.LED_BY_A_YES, short_yes.plain_words(IN_A_CLOCK.sub(".", said)))
    if not whole or not offer or len(said) > short_yes.MOST_YES_CHARS:
        return bool(offer) and says_only_all_of_them(short_yes.POLITE_AT_THE_END.sub("", short_yes.plain_words(said), count=1), offer), ""
    orders, (wish, place) = orders_named(offer), without_the_place(*(offered_times.without_the_only_time(text, offer) for text in (whole, offer)))
    wish = " ".join(owner_named.VERB_AT_THE_END.get(word.casefold(), word) for word in wish.split())
    if points_at_the_whole(wish, offer, orders):
        return True, place
    if offer_pieces.holds_several_things(offer):
        return lists_every_thing(wish, offer, orders) or in_order(whole) == in_order(offer)[offer_pieces.is_a_command(offer):], place
    beside_a_verb = offer_pieces.PUTS_IN if orders & {*in_order(wish)} & offer_pieces.SAME_ORDER[0] else set()
    return not leaves_out_a_part(said, offer) and {*in_order(wish)} <= {*in_order(offer)} | orders | POINTS_AT_THE_OFFER | beside_a_verb, place


def leaves_out_a_part(said: str, offer: str) -> bool:
    bare = A_PLACE.sub(" ", offered_times.without_the_only_time(offer, offer))
    told = {*names_in(" ".join(offer_pieces.pieces_of(offer_pieces.A_FILE_ENDING.sub(" ", bare))))} - orders_named(offer) - offer_pieces.ANY_KIND - MAY_SAY[REMINDS]
    return bool(ONLY_THIS.search(said) and told.intersection(in_order(said)) and told.difference(in_order(said)))


def says_the_offer_again(said: str, offer: str) -> bool:
    return reads_as_a_yes_to(said, offer)[0]


def are_only_days_apart(offer: str) -> bool:
    first, *others = things_in(A_PLACE.sub(" ", offer)) or [[]]
    return bool(others and offer_pieces.DAYS_AND_MONTHS.intersection(first)) and all(word in offer_pieces.DAYS_AND_MONTHS or word[0].isdigit() for thing in others for word in thing)


def words_that_tell_apart(offer: str) -> set[str]:
    things = [{*thing} | ({"on"} if "off" in in_order(offer) and "on" in in_order(piece) else set())
              for piece in offer_pieces.pieces_of(offer) if (thing := names_in(piece))]
    if offer_pieces.holds_two_orders(offer):
        things[0].add(in_order(offer)[0])
    shared, small = set.intersection(*things) if things else set(), in_one_form((TALK | {"about"}) - {"on"})
    return set().union(*(thing - shared - small or thing - shared for thing in things))


def names_a_part(said: str, offer: str) -> bool:
    words, count = names_in(said), offer_pieces.counted(said)
    if offer_pieces.PICKS_BY_PLACE.search(said) or count and not words_for_all_of_them(said, offer) or leaves_out_a_part(said, offer):
        return True
    kinds = {found["kind"].casefold() for found in offer_pieces.NAMES_ONE_KIND.finditer(said)} & offer_pieces.kinds_offered(offer)
    if kinds & offer_pieces.ONE_OF_A_KIND:
        return True
    if are_only_days_apart(offer):
        offered = {word for thing in things_in(offer) for word in thing}
        return bool({found.lstrip("0") for found in re.findall(r"\d+", said)} & {word.lstrip("0") for word in offered if word.isdigit()})
    return bool(words_that_tell_apart(offer).intersection(words))


def gives_the_reminder_a_time(said: str, reply: str) -> bool:
    reminder = reminder_in(reply)
    answer = offered_times.answered_with_a_time(said, reminder.when) if reminder else None
    return bool(answer and answer.when)


def is_about_a_part(name: str, arguments: dict, said: str, reply: str) -> bool:
    offer = offer_in(reply)
    if not offer or not (offer_pieces.holds_several_things(offer) or leaves_out_a_part(said, offer)) or not is_about(name, arguments, offer):
        return False
    return bool(short_yes.LED_BY_A_YES.match(said)) or not is_ordered_anew(name, arguments, said, reply)


def which_one(name: str, arguments: dict, said: str, reply: str) -> str:
    offer = offer_in(reply)
    asks = is_about_a_part(name, arguments, said, reply) and names_a_part(said, offer)
    return WHICH_ONE.format(question=question_offered(reply)) if asks else ""


def request_continued(typed: list[str], messages: list[dict]) -> str:
    asked_at = [at for at, message in enumerate(messages) if message.get("role") == "user"]
    if len(typed) < 2 or not short_yes.is_a_yes_to_anything(typed[-1]) or short_yes.is_a_yes(typed[-2]) or messages[-1].get(short_yes.ANSWERS_ANOTHER) is True \
            or not is_typed(messages):
        return ""
    between = [message for message in messages[asked_at[-2] + 1:asked_at[-1]] if message.get("role") == "assistant"]
    was_told_nothing = bool(between) and all(message.get("tool_calls") and not message_text(message).strip() for message in between)
    return typed[-2] if was_told_nothing and not who_typed.split(messages[asked_at[-2]]).quotes else ""


def typed_before_the_offer(messages: list[dict]) -> str:
    asked = [message for message in messages if message.get("role") == "user"][:-1]
    said = who_typed.in_each(asked)[-1] if asked and not who_typed.split(asked[-1]).quotes else ""
    return "" if short_yes.is_a_yes(said) else said


def reply_before(chat: list[dict]) -> str:
    return message_text(chat[-2]) if [message["role"] for message in chat[-2:]] == ["assistant", "user"] else ""


def answered_with_a_yes(typed: list[str], messages: list[dict]) -> Answered | None:
    chat = [message for message in messages if message.get("role") in ("user", "assistant")]
    offer = offer_in(reply_before(chat))
    covers, place = reads_as_a_yes_to(who_typed.in_each(messages)[-1], offer) if typed and offer else (False, "")
    if covers and chat[-1].get(short_yes.ANSWERS_ANOTHER) is not True:
        return Answered(reply_before(chat), typed_before_the_offer(messages), place=place)
    if not typed or not short_yes.is_a_yes_to_anything(typed[-1]):
        return None
    if len(chat) < 2 or chat[-1].get(short_yes.ANSWERS_ANOTHER) is True or chat[-1]["role"] != "user" or chat[-2]["role"] != "assistant" \
            or not is_typed(messages) or offer and picks_one_of_several(typed[-1], offer):
        return Answered()
    return Answered(message_text(chat[-2]), typed_before_the_offer(messages), is_half_a_yes=short_yes.is_half_a_yes(typed[-1]))


def words_of_the_turn(messages: list[dict], may_change: bool, recorded_in: Callable[[dict], str]) -> dict:
    own, last = who_typed.in_each(messages, recorded_in), next((message for message in reversed(messages) if message.get("role") == "user"), None)
    continued = request_continued(own, messages)
    alone = continued or (own[-1] if own else "")
    is_beside_a_quote = may_change and last is not None and (bool(who_typed.split(last).quotes) or who_typed.recording_holds_a_quote(last, recorded_in))
    said_yes_to = answered_with_a_yes(own, messages) if may_change and not continued else None
    asks_alone = may_change and alone and not (is_beside_a_quote or said_yes_to or policy.is_plain_approval(alone))
    return {"own": own, who_typed.HOLDS_A_QUOTE: is_beside_a_quote,
            who_typed.ASKS_NOTHING: is_beside_a_quote and not (who_typed.asks_for_something(alone) or policy.is_plain_approval(alone)),
            who_typed.ASKED_ALONE: alone if asks_alone else None, who_typed.SAID_YES_TO: said_yes_to}


def is_someone_elses(reply: str, at: int) -> bool:
    spans = [span for spans_in in (who_typed.code_blocks, who_typed.rest_after_someone_wrote, who_typed.in_speech_marks)
             for span in spans_in(reply)]
    return any(start <= at < end for start, end in spans) or bool(SOMEONE_WROTE_IN_GERMAN.search(reply, 0, at) or AFTER_A_COLON.search(reply, 0, at))


def offer_in(reply: str) -> str:
    text = plain_requests.tidied(reply)
    questions = [sentence for sentence in plain_requests.SENTENCE.finditer(text) if "?" in sentence.group()]
    found = OFFER.fullmatch(IN_BACKTICKS.sub(r"\1", questions[0].group().strip())) if len(questions) == 1 else None
    if not found or is_someone_elses(text, questions[0].start()) or MORE_THAN_ONE_WAY.search(found["what"]) or owner_named.TURNED_DOWN.search(found["what"]):
        return ""
    return owner_named.with_the_verb_first(found["what"])


def every_offer_in(reply: str) -> list[tuple[str, str]]:
    text = plain_requests.tidied(reply)
    asked = [(sentence.group().strip(), OFFER.fullmatch(IN_BACKTICKS.sub(r"\1", sentence.group().strip())))
             for sentence in plain_requests.SENTENCE.finditer(text) if not is_someone_elses(text, sentence.start())]
    return [(question, owner_named.with_the_verb_first(found["what"])) for question, found in asked if found]


def question_offered(reply: str) -> str:
    return next((question for question, offer in every_offer_in(reply) if offer == offer_in(reply)), "")


def leaves_something_open(reply: str) -> bool:
    return bool(IS_A_QUESTION.search(reply) or OFFER_SENTENCE.search(reply) or PROMISES_ON_A_YES.search(reply))


def places_of_a_yes_to(name: str, arguments: dict, messages: list[dict], looks: file_loss.Looks | None = None) -> list[int]:
    answers = [at for at, message in enumerate(messages) if message.get("role") == "user"]
    agreed = {at: answered_with_a_yes(who_typed.in_each(messages[:at + 1]), messages[:at + 1]) for at in answers}
    return [at for at, answered in agreed.items() if answered and is_named(name, arguments, answered, looks)]


def is_about(name: str, arguments: dict, offer: str) -> bool:
    kinds = private_saves.RUNS_WHEN_ASKED.get(name, ())
    if is_offered(name, offer) or "keep" in kinds:
        return is_offered(name, offer)
    named = values_in(arguments) if kinds else f"{name.replace('_', ' ')} {values_in(arguments)}"
    return bool(telling_words(offer) & telling_words(named))


def is_ordered_anew(name: str, arguments: dict, said: str, reply: str = "") -> bool:
    is_instead = bool(short_yes.LED_BY_A_NO.match(said))
    wish = short_yes.wish_after(short_yes.LED_BY_A_NO if is_instead else short_yes.LED_BY_A_YES, said) or said
    if IN_DOUBT.search(wish) or is_put_off(arguments, wish) or is_instead and holds_what_was_turned_down(arguments, wish, reply):
        return False
    order, named = owner_named.whole_order(wish), telling_words(values_in(arguments))
    if order is None:
        return is_offered(name, wish) or name in MAY_BE_ADDED_IN_ROMANCE and bool(ROMANCE_ADDS.match(wish))
    where = WHERE_TO.search(order.what)
    if where and telling_words(where["where"]) - named:
        return False
    is_for_this = not order.deletes and not owner_named.ENDS_SOMETHING.fullmatch(order.verb)
    return is_offered(name, wish) or is_for_this and bool(telling_words(order.what) & named)


def is_put_off(arguments: dict, wish: str) -> bool:
    return bool(AT_SOME_LATER_TIME.search(wish) or WHEN not in arguments and ON_ANOTHER_DAY.search(wish))


def holds_what_was_turned_down(arguments: dict, wish: str, reply: str) -> bool:
    things = telling_words(values_in({key: value for key, value in arguments.items() if key != "list"}))
    offered = set().union(*(telling_words(offer) for _, offer in every_offer_in(reply)))
    return bool(things & offered - telling_words(wish)) or things <= offered


def offer_answered(name: str, arguments: dict, reply: str) -> str:
    return next((question for question, offer in every_offer_in(reply) if is_about(name, arguments, offer)), "")


def orders_in(offer: str) -> list[str]:
    orders, verb = [offer], ""
    for piece in filter(None, BETWEEN_THINGS.split(offer)):
        if verb and A_THING.match(piece):
            orders.append(f"{verb} {piece}")
        else:
            verb = piece.partition(" ")[0]
            orders.append(piece)
    return orders


def on_the_clock(found: re.Match) -> str:
    hour, half = int(found["hour"]), (found["half"] or "").lower()
    if not (half or found["minute"] or found["uhr"]):
        return found.group()
    if half:
        hour = hour % HALF_A_DAY + (HALF_A_DAY if half == "p" else 0)
    return f"{hour}h{found['minute'] or '00'} "


def bare_hour_on_the_clock(found: re.Match) -> str:
    hour = int(found["hour"])
    return f"{hour + HALF_A_DAY if 1 <= hour <= timing.LAST_AFTERNOON_HOUR else hour}h00"


def with_plain_times(text: str) -> str:
    for spoken, amount in timing.SPOKEN_AMOUNTS:
        text = re.sub(spoken, amount, text, flags=re.IGNORECASE)
    return CLOCK.sub(on_the_clock, text)


def in_one_form(words: set[str]) -> set[str]:
    named = {IN_ENGLISH.get(word, word) for word in owner_named.plain_names(words)}
    return {word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in named}


def telling_words(text: str, besides: frozenset = frozenset()) -> set[str]:
    return in_one_form(owner_named.words_in(BARE_HOUR.sub(bare_hour_on_the_clock, with_plain_times(text))) - SMALL_WORDS - besides)


def values_in(arguments: dict) -> str:
    return " ".join(str(part.value) for part in message_source.arguments_fields(arguments))


def in_order(text: str) -> list[str]:
    return [word for found in re.findall(r"\w+", with_plain_times(text).casefold()) for word in in_one_form({found})]


def stands_in(words: list[str], source: list[str], may_be_passed: set[str]) -> bool:
    for start in range(len(source)):
        left = list(words)
        for word in source[start:]:
            if left and word == left[0]:
                left.pop(0)
            elif not left or word not in may_be_passed:
                break
        if not left:
            return True
    return not words


def texts_in(name: str, arguments: dict) -> list[str]:
    if name == RELATES_TWO:
        links = [link for link in arguments.get("relations") or [] if isinstance(link, dict)]
        return [" ".join(str(link.get(part) or "") for part in ("from", "relationType", "to")) for link in links]
    parts = [(part.key, str(part.value)) for part in message_source.arguments_fields(arguments) if part.key != WHEN]
    return [text for key, value in parts for text in (BETWEEN_ITEMS.split(value) if key == "items" else [value])]


def all_stand_in(name: str, arguments: dict, sources: list[str], besides: frozenset = frozenset()) -> bool:
    asked = in_one_form(owner_named.words_in(BARE_HOUR.sub(bare_hour_on_the_clock, with_plain_times(" ".join(sources)))))
    when = str(arguments.get(WHEN) or "")
    if not in_one_form(owner_named.words_in(BARE_HOUR.sub(bare_hour_on_the_clock, with_plain_times(when))) - besides) <= asked:
        return False
    if A_SPAN.search(when) and not any(stands_in(in_order(when), in_order(source), set()) for source in sources):
        return False
    left_out = in_one_form(besides)
    may_be_passed = left_out | in_one_form(SMALL_WORDS | A_JOB_MAY_LEAVE_OUT) | set(in_order(when))
    given = [[word for word in in_order(text) if word not in left_out] for text in texts_in(name, arguments)]
    return all(any(stands_in(words, in_order(source), may_be_passed) for source in sources) for words in given)


def pointed_back_to(name: str, order: str, said_before: str) -> str:
    may_point_back = name in MAY_POINT_BACK and POINTS_BACK.search(order) and not re.match(rf"(?:{owner_named.REMOVING})\b", order, re.IGNORECASE)
    return said_before if may_point_back and telling_words(said_before, TALK) else ""


def names_the_command(command: str, folder: str, order: str) -> bool:
    found = owner_named.ONE_ORDER.fullmatch(order)
    if not found or folder not in owner_named.STARTS_IN:
        return False
    if found["runs"] and command == found["what"] and all(map(file_loss.only_reads, owner_named.parts_of(command))):
        return True
    strict = owner_named.Order(found["what"], bool(found["runs"]), bool(found["deletes"]), is_vague=True)
    return owner_named.is_ordered_command(command, folder, strict)


def in_full(path: str) -> str:
    return path if path.startswith(("/", "~")) else f"~/projects/{path}"


def files_named(order: str) -> set[str]:
    return owner_named.from_the_top([in_full(path) for path in owner_named.written_paths(order)])


def opens_a_named_file(command: str, folder: str, order: str) -> bool:
    files = command.split()[1:]
    is_an_order_to_open = owner_named.OPENING.fullmatch(order.partition(" ")[0]) and owner_named.only_opens(command) and folder in owner_named.STARTS_IN
    return bool(is_an_order_to_open and files) and owner_named.from_the_top([in_full(file) for file in files]) <= files_named(order)


def without_a_frame(text: str) -> str:
    plain = " ".join(text.split()).removesuffix(".")
    return plain[:1].lower() + plain[1:]


def names_the_content(content: str, order: str, said_before: str, is_beside_the_old: bool = False) -> bool:
    wanted, beside_the_files = " ".join(content.split()), order.partition(" ")[2]
    if not telling_words(wanted):
        return False
    for path in owner_named.written_paths(order):
        beside_the_files = beside_the_files.replace(path, " / ")
    points_back = bool((is_beside_the_old or KEEPS_AS_IT_IS.match(order)) and POINTS_BACK.search(order))
    is_what_was_said = points_back and without_a_frame(content) == without_a_frame(said_before)
    return is_what_was_said or bool(re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", beside_the_files))


def names_the_file(name: str, arguments: dict, order: str, said_before: str, looks: file_loss.Looks | None = None) -> bool:
    paths = [str(arguments[field]) for field in owner_named.FILE_FIELDS if arguments.get(field)]
    others = [str(value) for field, value in arguments.items() if field not in {*owner_named.FILE_FIELDS, *file_loss.TEXT_FIELDS}]
    if not WRITES_A_FILE.match(order) or not paths or others or any(".." in path for path in paths):
        return False
    if not owner_named.from_the_top([in_full(path) for path in paths]) <= files_named(order) or not (added := file_loss.added_by(name, arguments, looks)):
        return False
    return not file_loss.TEXT_FIELDS & arguments.keys() or names_the_content(added.text, order, said_before, added.is_beside_the_old)


def names_what_is_kept(name: str, arguments: dict, order: str, said_before: str) -> bool:
    verb = re.match(rf"(?:{owner_named.KIND_OF_CHANGE[name]})\b", order, re.IGNORECASE)
    if not verb:
        return False
    pointed_at = pointed_back_to(name, order, said_before)
    wanted, may_name = telling_words(order[verb.end():]) | telling_words(pointed_at, TALK), [order, pointed_at]
    if name not in owner_named.KEPT_WITH_A_NUMBER:
        return bool(wanted) and wanted == telling_words(values_in(arguments)) and all_stand_in(name, arguments, may_name)
    field = owner_named.KEPT_WITH_A_NUMBER[name][0]
    new = {key: value for key, value in arguments.items() if key != field}
    thing = wanted - telling_words(values_in(new))
    return bool(thing) and thing <= in_one_form(owner_named.words_kept(name, arguments)) and all_stand_in(name, new, may_name)


def as_the_owner_would_ask(offer: str) -> str:
    return re.sub(r"\b(remind|wake|nudge|ping|get) you\b", r"\1 me", re.sub(r"\byour\b", "my", offer, flags=re.IGNORECASE), flags=re.IGNORECASE)


def is_offered(name: str, offer: str) -> bool:
    german = GERMAN_ADDS.get(name)
    return bool(private_saves.asking_words(name, as_the_owner_would_ask(offer)) or german and re.search(rf"\b(?:{german})", offer, re.IGNORECASE))


def reminder_in(reply: str, said_before: str = "") -> Reminder | None:
    offer = offer_in(reply)
    if not offer or not is_offered(REMINDS, offer):
        return None
    pointed_at = offered_times.in_english(pointed_back_to(REMINDS, offer, said_before))
    times = offered_times.times_in(pointed_at)
    when = offered_times.time_offered(as_the_owner_would_ask(offered_times.in_english(offer)))
    wakes = bool(offered_times.WAKES.search(offer))
    return Reminder(offer, pointed_at, offered_times.merged(times[0], when, wakes) if len(times) == 1 else when, wakes)


def says_which_day(when: str) -> frozenset:
    return SAYS_WHICH_TIME & owner_named.words_in(offered_times.in_english(when))


def with_the_time_offered(arguments: dict, answered: Answered) -> dict | None:
    if answered.has_read_others_words:
        return None
    now, reminder = answered.now or datetime.now(), reminder_in(answered.reply, answered.said_before)
    given = {field: GREETS.sub(" ", offered_times.in_english(value)) if isinstance(value, str) else value for field, value in arguments.items()}
    offered = offered_times.moment(reminder.when, answered.offered_at or now, reminder.wakes) if reminder else None
    if offered is None:
        return given
    when = str(arguments.get("when") or "")
    if offered.cron is None and says_which_day(when) != says_which_day(reminder.when):
        return None
    readings = [offered_times.moment(when, at, reminder.wakes) for at in (answered.offered_at or now, now)]
    is_that_time = any(read and (read.cron, read.first) == (offered.cron, offered.first) for read in readings)
    may_name_the_day_otherwise = answered.now is not None or offered_times.names_a_day(when) == offered_times.names_a_day(reminder.when)
    return {**given, "when": reminder.when} if is_that_time and may_name_the_day_otherwise else None


def things_held(arguments: dict, offer: str) -> set[int]:
    given = telling_words(values_in(arguments))
    wanted = [telling_words(piece, MAY_LEAVE_OUT | MAY_SAY[REMINDS]) for piece in offer_pieces.pieces_of(offer)]
    return {at for at, words in enumerate(wanted) if words and words <= given}


def adds_what_is_named(name: str, arguments: dict, offer: str, pointed_at: str) -> bool:
    for_the_owner = as_the_owner_would_ask(offer)
    may_say = MAY_SAY.get(name, frozenset())
    if not is_offered(name, offer) or not all_stand_in(name, arguments, [offer, for_the_owner, pointed_at], SAYS_NOTHING_NEW | may_say):
        return False
    may_leave_out = MAY_LEAVE_OUT | may_say | (A_JOB_MAY_LEAVE_OUT if name == owner_named.STARTS_A_BACKGROUND_JOB else frozenset())
    given, pointed_to = telling_words(values_in(arguments)), telling_words(pointed_at, TALK)
    each_wanted = [telling_words(piece, may_leave_out) | pointed_to for piece in (offer.partition(" ")[2], *(offer_pieces.pieces_of(offer) if name in HOLDS_ONE_THING else ()))]
    return name in NEEDS_NO_DETAILS or any(wanted and wanted <= given for wanted in each_wanted)


def is_work_for_a_job(instructions: str) -> bool:
    steps = [step.strip() for step in BETWEEN_STEPS.split(instructions) if step.strip()]
    if not steps or A_PURPOSE.search(instructions):
        return False
    return all(A_JOB_MAY.match(step) or at and ONE_MORE_THING.fullmatch(step) for at, step in enumerate(steps))


def names_what_is_added(name: str, arguments: dict, offer: str, answered: Answered) -> bool:
    if (instructions := str(arguments.get("instructions") or "")) and not is_work_for_a_job(instructions):
        return False
    pointed_at = pointed_back_to(name, offer, answered.said_before)
    if name == REMINDS:
        if (arguments := with_the_time_offered(arguments, answered)) is None or not is_offered(name, offer):
            return False
        offer, pointed_at = offered_times.in_english(offer), offered_times.in_english(pointed_at)
    return adds_what_is_named(name, arguments, offer, "") or bool(pointed_at) and adds_what_is_named(name, arguments, offer, pointed_at)


def is_named(name: str, arguments: dict, answered: Answered, looks: file_loss.Looks | None = None) -> bool:
    if answered.is_half_a_yes and name not in CAN_BE_UNDONE or not (offer := offer_in(answered.reply)):
        return False
    if {*names_in(answered.place)}.difference(in_order(f"{name.replace('_', ' ')} {values_in(arguments)} {'reminder erinnerungen' if name == REMINDS else ''}")):
        return False
    said = answered.said_before
    if name in ADDS_SOMETHING or name in NEEDS_NO_DETAILS:
        return names_what_is_added(name, arguments, offer, answered)
    orders, folder = orders_in(offer), str(arguments.get("cwd") or "").rstrip("/")
    if name in owner_named.RUNS_A_COMMAND or name in (owner_named.OPENS_A_PROGRAM, owner_named.TYPES_TEXT):
        command = str(arguments.get("command") or arguments.get("text") or "")
        opens = name == owner_named.OPENS_A_PROGRAM
        return any(names_the_command(command, folder, order) or opens and opens_a_named_file(command, folder, order) for order in orders)
    if name in owner_named.WORKS_ON_A_FILE:
        return any(names_the_file(name, arguments, order, said, looks) for order in orders)
    return name in owner_named.KIND_OF_CHANGE and any(names_what_is_kept(name, arguments, order, said) for order in orders)
