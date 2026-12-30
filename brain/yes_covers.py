import re
from typing import NamedTuple

import file_loss
import message_source
import owner_named
import plain_requests
import private_saves
import short_yes
import timing
import who_typed

from archive import message_text

OFFER = re.compile(
    r"(?:(?:so|ok|okay|also|then|now|well|alright|sure|gut|dann)\b,? )*"
    r"(?:(?:shall|should|can|may) i|(?:do you )?want me to|would you like me to|(?:is it )?(?:ok|okay) (?:if i|for me to)|(?:soll|darf|kann) ich|(?:m\u00f6chtest|willst) du,? dass ich)"
    r" (?:just |bitte |go ahead and )?(?P<what>.+?)(?: (?:for you|f\u00fcr dich|now|jetzt|too|as well|auch))*\?", re.IGNORECASE)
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
GERMAN_ADDS = {
    "list_add": r"setz|schreib|pack|f\u00fcg", "schedule_task": r"erinner|timer|wecker", "note_save": r"notier|notiz|speicher", "calendar_add": r"trag|kalender|termin",
    "deadline_add": r"frist|abgabe", "tasks_add": r"aufgabe", "start_background_task": r"hintergrund"}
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
    "schedule_task": frozenset("time s up over ready done timer reminder alarm wake zeit fertig wecker erinnerung".split()),
    "start_background_task": frozenset("look into find out research check user".split())}
MAY_LEAVE_OUT = SAYS_NOTHING_NEW | frozenset("too also down them auch sie ihn zum zur ans daran erinnern stellen notieren setze schreibe".split())
A_JOB_MAY_LEAVE_OUT = frozenset("background hintergrund let know tell when what s".split())
IN_ENGLISH = {
    "einkauf": "shopping", "abend": "evening", "heute": "today", "morgen": "tomorrow", **dict.fromkeys(("alle", "jede", "jeden", "jeder", "jedes"), "every"), **dict.fromkeys(("n\u00e4chste", "n\u00e4chsten", "n\u00e4chster", "n\u00e4chstes"), "next"), "minuten": "minute", "stunde": "hour", "stunden": "hour", "montag": "monday", "dienstag": "tuesday",
    "mittwoch": "wednesday", "donnerstag": "thursday", "freitag": "friday", "samstag": "saturday", "sonntag": "sunday"}
CLOCK = re.compile(r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d\d))?(?: ?(?P<half>[ap])\.?m\b\.?| ?(?P<uhr>uhr)\b)?", re.IGNORECASE)
BARE_HOUR = re.compile(r"\b(?:at|um) (?P<hour>\d{1,2})\b", re.IGNORECASE)
HALF_A_DAY = 12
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


class Answered(NamedTuple):
    reply: str = ""
    said_before: str = ""


def is_typed(messages: list[dict]) -> bool:
    return any(map(short_yes.is_a_yes, who_typed.in_each(messages)[-1:]))


def request_continued(typed: list[str], messages: list[dict]) -> str:
    asked_at = [at for at, message in enumerate(messages) if message.get("role") == "user"]
    if len(typed) < 2 or not short_yes.is_a_yes(typed[-1]) or short_yes.is_a_yes(typed[-2]) or messages[-1].get(short_yes.ANSWERS_ANOTHER) is True \
            or not is_typed(messages):
        return ""
    between = [message for message in messages[asked_at[-2] + 1:asked_at[-1]] if message.get("role") == "assistant"]
    was_told_nothing = bool(between) and all(message.get("tool_calls") and not message_text(message).strip() for message in between)
    return typed[-2] if was_told_nothing and not who_typed.split(messages[asked_at[-2]]).quotes else ""


def typed_before_the_offer(messages: list[dict]) -> str:
    asked = [message for message in messages if message.get("role") == "user"][:-1]
    said = who_typed.in_each(asked)[-1] if asked and not who_typed.split(asked[-1]).quotes else ""
    return "" if short_yes.is_a_yes(said) else said


def answered_with_a_yes(typed: list[str], messages: list[dict]) -> Answered | None:
    if not typed or not short_yes.is_a_yes(typed[-1]):
        return None
    chat = [message for message in messages if message.get("role") in ("user", "assistant")]
    if len(chat) < 2 or chat[-1].get(short_yes.ANSWERS_ANOTHER) is True or chat[-1]["role"] != "user" or chat[-2]["role"] != "assistant" \
            or not is_typed(messages):
        return Answered()
    return Answered(message_text(chat[-2]), typed_before_the_offer(messages))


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


def adds_what_is_named(name: str, arguments: dict, offer: str, pointed_at: str) -> bool:
    for_the_owner = re.sub(r"\b(remind|wake|nudge|ping) you\b", r"\1 me", re.sub(r"\byour\b", "my", offer, flags=re.IGNORECASE), flags=re.IGNORECASE)
    german = GERMAN_ADDS.get(name)
    is_the_kind = private_saves.asking_words(name, for_the_owner) or german and re.search(rf"\b(?:{german})", offer, re.IGNORECASE)
    may_say = MAY_SAY.get(name, frozenset())
    if not is_the_kind or not all_stand_in(name, arguments, [offer, for_the_owner, pointed_at], SAYS_NOTHING_NEW | may_say):
        return False
    may_leave_out = MAY_LEAVE_OUT | may_say | (A_JOB_MAY_LEAVE_OUT if name == owner_named.STARTS_A_BACKGROUND_JOB else frozenset())
    wanted = telling_words(offer.partition(" ")[2], may_leave_out) | telling_words(pointed_at, TALK)
    return name in NEEDS_NO_DETAILS or bool(wanted) and wanted <= telling_words(values_in(arguments))


def is_work_for_a_job(instructions: str) -> bool:
    steps = [step.strip() for step in BETWEEN_STEPS.split(instructions) if step.strip()]
    if not steps or A_PURPOSE.search(instructions):
        return False
    return all(A_JOB_MAY.match(step) or at and ONE_MORE_THING.fullmatch(step) for at, step in enumerate(steps))


def names_what_is_added(name: str, arguments: dict, offer: str, said_before: str) -> bool:
    if (instructions := str(arguments.get("instructions") or "")) and not is_work_for_a_job(instructions):
        return False
    pointed_at = pointed_back_to(name, offer, said_before)
    return adds_what_is_named(name, arguments, offer, "") or bool(pointed_at) and adds_what_is_named(name, arguments, offer, pointed_at)


def is_named(name: str, arguments: dict, answered: Answered, looks: file_loss.Looks | None = None) -> bool:
    if not (offer := offer_in(answered.reply)):
        return False
    said = answered.said_before
    if name in ADDS_SOMETHING or name in NEEDS_NO_DETAILS:
        return names_what_is_added(name, arguments, offer, said)
    orders, folder = orders_in(offer), str(arguments.get("cwd") or "").rstrip("/")
    if name in owner_named.RUNS_A_COMMAND or name in (owner_named.OPENS_A_PROGRAM, owner_named.TYPES_TEXT):
        command = str(arguments.get("command") or arguments.get("text") or "")
        opens = name == owner_named.OPENS_A_PROGRAM
        return any(names_the_command(command, folder, order) or opens and opens_a_named_file(command, folder, order) for order in orders)
    if name in owner_named.WORKS_ON_A_FILE:
        return any(names_the_file(name, arguments, order, said, looks) for order in orders)
    return name in owner_named.KIND_OF_CHANGE and any(names_what_is_kept(name, arguments, order, said) for order in orders)
