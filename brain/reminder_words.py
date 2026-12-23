import heapq
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import NamedTuple

import spoken_time

WHAT_TIME = "What time should I remind you?"
WHICH_DAY = "Which day should I remind you?"

ASK = re.compile(r"\bremind(?: (?:me|us))?(?= )|\b(?:set|make|add|create|put in) (?:me )?(?:a|an) reminder(?= )", re.IGNORECASE)
DAY_OR_MONTH = "Mon|Tue|Wed|Thu|Fri|Sat|Sun|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
HALF_ENDS_A_SENTENCE = re.compile(rf"\b([AaPp])\.[Mm]\.(?= (?!{DAY_OR_MONTH})[A-Z])")
HALF_OF_DAY = re.compile(r"\b([ap])\.m\b\.?", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"[!?;\n]|(?<!\bDr)(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bSt)(?<!\bvs)\.(?=\s|$)")
CLAUSE_BREAK = re.compile(r"[,;:]|\b(?:and|then|but|so)\b", re.IGNORECASE)
LAST_WORD = re.compile(r"(?:^|(?<=[ \n,.;:!?]))[^ \n,.;:!?]+[,:]?\Z")
MOST_LEAD_WORDS = 12
LEAD_CHARS = 200
MOST_REMINDERS = 12
STARTS_A_CLAUSE = re.compile(r"(?:^|[.!?;:,\n]|\b(?:and|so|then|also|but|plus|please|arty|hey|hi|ok|okay))\Z", re.IGNORECASE)
FILLERS = {"hey", "hi", "hello", "ok", "okay", "oh", "arty", "please", "pls", "plz", "just", "now", "actually", "kindly", "quickly",
           "alright", "right", "well", "maybe"}
JOINERS = {"and", "so", "then", "also", "but", "plus"}
ASKERS = re.compile(r"(?:^|(?<=[ \n,.;:!?]))(?:(?:can|could|would|will) (?:you|u)|(?:i |i'd )?(?:want|need|like|love) you to|"
                    r"i(?:'d| would) (?:rather|like it if|love it if) you|(?:i |i'd )?(?:want|need|like) to|let's|can (?:i|we)|"
                    r"don't forget to)\Z", re.IGNORECASE)
CLAUSE_IS_OPEN = re.compile(r"[^ \n,.;:!?\u2013-]\Z")
COURTESY = r"please|pls|plz|thanks|thank you|cheers|ta|mate"
ENDS_POLITELY = re.compile(rf"(?<![\s,])[\s,]*(?<!\bmy )(?<!\ba )(?<!\bhis )(?<!\bher )(?<!\bour )(?<!\bthe )(?<!\byour )"
                           rf"\b(?:{COURTESY})\W*$", re.IGNORECASE)
ONLY_POLITE = re.compile(rf"\W*(?:(?:{COURTESY}|hey|hi|hello|arty|good (?:morning|afternoon|evening)|ok|okay)\b\W*){{0,6}}", re.IGNORECASE)
INTO_WHAT = re.compile(r",? ?(?:to|about|for|that) (?=\S)", re.IGNORECASE)
HEDGE = spoken_time.HEDGE
ANOTHER_TIME = re.compile(rf"[ ,(]*(?:(?:or|to|till|until|{HEDGE})\b[ ,]*){{1,3}}|,? ?[-\u2013/] ?|,? ?(?:and )?(?=\d|half\b)", re.IGNORECASE)
OFFERED_BEFORE = re.compile(rf"(?:^|(?<=[ ,(]))(?:or|{HEDGE})(?:[ ,]+(?:{HEDGE}))*[ ,]*\Z", re.IGNORECASE)
ONE_HOUR_OR_ANOTHER = re.compile(r"\bat (?:[1-9]|1[0-2])/(?:[1-9]|1[0-2])(?![\d/])", re.IGNORECASE)
OPENS_IN_DOUBT = re.compile(rf"(?:(?:{HEDGE}) )+", re.IGNORECASE)
IN_DOUBT = re.compile(rf"[ ,(]*(?:{HEDGE}|i think|i guess|(?:i'm |im )?not sure|or (?:later|earlier|something))\b(?=\W*\Z|[ ,)]*(?:to|about|that)\b)",
                      re.IGNORECASE)
MORE_OF_THE_TIME = re.compile(rf" (?:(?:after|before|past) )?{spoken_time.MORE_NUMBERS}{spoken_time.NOT_A_COUNT}", re.IGNORECASE)
NOT_THE_REMINDERS_TIME = re.compile(
    r"\b(?:the|a|an|my|our|his|her|their|your|this|that|its|these|those|all|both|from|until|till|since|before|after|between|for|of|"
    r"than|every|each|next|last|or|to|not)$", re.IGNORECASE)
ABOUT = re.compile(r"\babout\b", re.IGNORECASE)
IN_THE_PAST = re.compile(
    r"\b(?:yesterday|last (?:night|week|month|year|time)|ago|earlier|"
    r"(?:i|we|you|they|he|she) (?:said|discussed|talked|agreed|decided|had|did|met|went|saw|watched|told))\b", re.IGNORECASE)
ASKS_A_QUESTION = re.compile(r"(?:what|who|where|when|why|how|which|whether|if)\b", re.IGNORECASE)
CORRECTS_ITSELF = re.compile(r"\b(?:actually|no,? wait|i mean|or rather|scratch that|make (?:it|that)|instead(?! of))\b", re.IGNORECASE)
DOUBT = rf"or(?! rather)|{HEDGE}|(?:i'm |im )?not sure|i think"
MAKES_A_CHANGE = r"(?:(?:can|could|would) (?:you|we) )?(?:make|change|move|push) (?:it|that|(?:the|my) (?:time|reminder))(?: (?:to|for|until|till))?"
WEAK_CUE = r"no|nope|wait|sorry|oops|whoops|hang on|hold on|i said|my mistake"
CORRECTION = re.compile(
    rf"[ ,-]{{0,3}}(?<!\bto )(?<!\bsay )\b(?:(?:(?P<oh>oh),?|but|and) )?(?P<words>(?:(?:actually|i mean|i meant|or rather|scratch that|{WEAK_CUE}|"
    rf"{MAKES_A_CHANGE}|{DOUBT})\b[ ,.;!-]{{0,3}}){{1,4}}(?P<asks_again>remind me )?)", re.IGNORECASE)
NEEDS_A_PAUSE_BEFORE = re.compile(rf"(?:{WEAK_CUE})\W*|(?:{DOUBT})\b.*", re.IGNORECASE | re.DOTALL)
SAYS_DOUBT = re.compile(rf"\b(?:{DOUBT})\b", re.IGNORECASE)
OPENS_WITH_A_TIME = re.compile(rf"(?:(?:{HEDGE}|not|or|at|by|for|in|on|about|around|before|after|between|like|say|more|nearer|"
                               r"closer|to|some ?time)\b[ ,]*)*", re.IGNORECASE)
SAYS_A_CHANGE = re.compile(rf"\b{MAKES_A_CHANGE}\W*\Z", re.IGNORECASE)
PAUSE = re.compile(r"(?:^|[,.;!?\n-]) ?\Z")
SENTENCE_ENDS = re.compile(r"\W*(?:\Z|[.!?;\n])")
ENDS_A_CORRECTION = re.compile(r"(?: instead| please| then| thanks| sorry)*(?=\W*\Z|[ ,]*[.,!?;\n]|,? (?:and|to|about|then|also)\b)", re.IGNORECASE)
CANCELS = re.compile(
    r"[ ,-]{0,3}(?<!\bto )(?<!\bsay )\b(?:(?:oh|but|and|ok|okay|please|just|actually|no|wait|sorry|oops)\b[ ,.!]{0,3}){0,4}"
    r"(?P<words>(?:scratch|cancel|delete|drop|scrap) (?:that|it)(?: (?:one|reminder))?|never ?mind(?: (?:that|it))?|forget it|don't bother)"
    r"(?: (?:please|then|now|thanks|after all))*(?=\W*\Z|[ ,]*[.!?;\n]|[ ,]+remind me\b)", re.IGNORECASE)
DISMISSES = re.compile(r"never|forget|don't", re.IGNORECASE)
ENDS_WITH_INSTEAD = re.compile(r" instead(?: please)?\Z", re.IGNORECASE)
TAKES_BACK = re.compile(r"not ", re.IGNORECASE)
FROM_THE_OLD_TIME = re.compile(r"from (?:(?! to ).){1,30} to ", re.IGNORECASE)
IN_PLACE_OF = re.compile(r",? (?:not|instead of|rather than) ", re.IGNORECASE)
BEFORE_THE_NEW_TIME = re.compile(r"[ ,-]*(?:(?:but|to|make it|it's|it is|i said|i mean|i meant)\b[ ,]*){0,2}", re.IGNORECASE)
NO_EXACT_TIME = re.compile(r"(?:(?:a|an|bit|little|lot|while|much|half|few|\d+|hours?|minutes?|mins?) ){0,4}(?:later|earlier|sooner)\b", re.IGNORECASE)
COUNTED = re.compile(r"in |every (?:\d|hour\b)|hourly", re.IGNORECASE)
COUNTS_THE_CLOCK = re.compile(r"minute|second")
ONE_WEEKDAY = re.compile(rf"(?:every )?({spoken_time.WEEKDAY})", re.IGNORECASE)
DAY_OF_A_MONTH = re.compile(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)", re.IGNORECASE)
WRITTEN_DAY_AND_MONTH = re.compile(rf"\b\d{{1,2}}(?=(?:st|nd|rd|th)?(?: of)? (?:{spoken_time.MONTHS})|/\d)|(?<=-)\d\d\Z|"
                                   rf"(?<=[a-z] )\d{{1,2}}(?=(?:st|nd|rd|th)?\b(?!:))", re.IGNORECASE)
A_COUNT = re.compile(rf"\b(?:an?|{spoken_time.ANY_NUMBER})\b", re.IGNORECASE)
A_LONE_NUMBER = re.compile(r"\d[\d:.]*")
MOST_CORRECTION_CHARS = 80
KEPT_PLACE = r"(?:lists?|calendar|diary|notes?)"
STARTS_ANOTHER_ASK = (
    r"(?:(?:can|could|would|will) (?:you|u)|what(?:'?s| is| are| was| time| day)|who(?:'?s| is| was| won)|when(?:'?s| is| do| does)|"
    r"where(?:'?s| is| can| do)|why|how (?:much|many|do|does|is|long|far|old|to|can)|is (?:it|there)|are there|do i|"
    r"tell me|show me|give me|send me|read me|find me|get me|let me know|remind me|wake me|look up|search|google|work out|"
    r"calculate|translate|summari[sz]e|"
    r"(?:set|make|create) (?:me )?(?:a|an|my|the) (?:\w+ )?(?:timer|alarm|reminder|note|list|event|deadline)|"
    r"(?:add|put|stick|pop|write|note|save|book)\b[^.!?;\n]{0,120}? "
    rf"(?:to|on|onto|in|into) (?:my|the|our) (?:[\w'-]+ ){{0,3}}?{KEPT_PLACE}|"
    r"note (?:that|down)|save (?:a|that)|remember that|"
    r"(?:cancel|delete|remove|clear|change|move) (?:my|the|that|all)\b[^.!?;\n]{0,60}? "
    rf"(?:reminders?|alarms?|events?|appointments?|meetings?|{KEPT_PLACE})|"
    r"turn (?:on|off|up|down)|play|open|restart|draft|"
    r"check (?:my|the) (?:e-?mails?|mail|inbox|weather|calendar|diary|servers?|forecast))\b")
JOINING = r"(?:and|then|also|plus|oh|but|please) "
ANOTHER_ASK = re.compile(rf"(?:[,;:] ?(?:{JOINING}){{0,4}}| (?:{JOINING}){{1,4}})(?={STARTS_ANOTHER_ASK})", re.IGNORECASE)
JOINED = re.compile(r",? (?:and|then|also|plus)(?: (?:then|also|again))? $", re.IGNORECASE)
REQUEST_START = re.compile(
    rf"\W*(?:(?:please|also|then|and|oh|just) ){{0,3}}(?:{STARTS_ANOTHER_ASK}|(?:add|answer|ask|book|buy|call|cancel|change|check|clear|"
    r"convert|count|create|delete|do|does|did|don't|draft|email|explain|find|forget|get|give|help|is|are|list|make|message|move|"
    r"note|open|order|play|pop|print|put|read|remember|rename|reply|research|ring|run|save|say|schedule|send|set|share|show|"
    r"start|stick|stop|switch|tell|text|tick|turn|update|what|when|where|which|who|write)\b)", re.IGNORECASE)
STATEMENT_START = re.compile(
    r"\W*(?:i|i'm|im|i've|i'll|we|we're|we've|we'll|my|our|the|there|there's|it|it's|he|he's|she|she's|they|they're|his|her|"
    r"their|this|that|that's|a|an|not|no|too|mum|dad|today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b",
    re.IGNORECASE)
WANTS_SOMETHING = re.compile(r"\bi(?:'d| would) (?:like|love)\b|\bi (?:wonder|want|need (?:you|the|a|an|some|to know))\b", re.IGNORECASE)
POINTS_BACK = re.compile(r"\b(?:it|them|him|her|this|these|those)\b|\b(?:that|one)$", re.IGNORECASE)
MOST_CONTEXT_CHARS = 200
NEXT_TIME_CHARS = 20


@dataclass(frozen=True)
class ReminderAsk:
    what: str = ""
    when: str = ""
    question: str = ""
    rest: str = ""
    has_more: bool = False
    is_cancelled: bool = False

    def parts(self) -> tuple[str, str] | None:
        return (self.what, self.when) if self.what and self.when else None


NOTHING = ReminderAsk()


class Correction(NamedTuple):
    start: int
    end: int
    when: str
    cancels: bool = False
    dismisses: bool = False


def _tidied(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.replace("\u2019", "'").splitlines()]
    return HALF_OF_DAY.sub(r"\1m", HALF_ENDS_A_SENTENCE.sub(r"\1m.", "\n".join(line for line in lines if line)))


def _first_ask(text: str) -> tuple[str, re.Match] | None:
    for asked in ASK.finditer(text):
        if (before := _before_the_ask(text, asked.start())) is not None:
            return before, asked
    return None


def _before_the_ask(text: str, place: int) -> str | None:
    floor = max(0, place - LEAD_CHARS)
    end, is_joined, is_asked = place, False, False
    for _ in range(MOST_LEAD_WORDS):
        while end > floor and text[end - 1] in " ,":
            end -= 1
        window = text[floor:end]
        if not is_asked and (asker := ASKERS.search(window)):
            end, is_asked = floor + asker.start(), True
            continue
        word = LAST_WORD.search(window)
        said = word[0].rstrip(",:").lower() if word else ""
        if said not in FILLERS and said not in JOINERS:
            break
        is_joined = is_joined or said in JOINERS
        end = floor + word.start()
    before = text[floor:end].rstrip(" ")
    is_a_new_clause = not before or is_joined or not CLAUSE_IS_OPEN.search(before) or text[end:end + 1] == ","
    is_after_a_time = is_a_new_clause or _time_before(text[floor:end]) or _doubted_times_at_the_end(text[floor:end])
    return text[:end].rstrip(" ") if is_after_a_time else None


def _time_before(before: str) -> spoken_time.Found | None:
    offset = max(0, len(before) - LEAD_CHARS)
    clause = before[offset:].rstrip(" ,")
    runs = spoken_time.runs(clause)
    found = spoken_time.longest_to_the_end(runs[-1]) if runs and runs[-1][-1].end() == len(clause) else None
    if found is None or not STARTS_A_CLAUSE.search(clause[:found.start].rstrip()) or (offset and not found.start):
        return None
    return spoken_time.Found(offset + found.start, offset + found.end, found.spoken)


def _doubted_times_at_the_end(before: str) -> str:
    clause = before[-LEAD_CHARS:].rstrip(" ,")
    runs = spoken_time.runs(clause)
    offered = OFFERED_BEFORE.search(clause[:runs[-1][0].start()]) if runs and runs[-1][-1].end() == len(clause) else None
    if offered is None:
        return ""
    has_a_first_time = len(runs) > 1 and runs[-2][-1].end() == len(clause[:offered.start()].rstrip(" ,("))
    return clause[runs[-2][0].start() if has_a_first_time else offered.start():]


def _split_sentence(text: str) -> tuple[str, str]:
    stop = SENTENCE_BREAK.search(text)
    return (text[:stop.start()], text[stop.start():].lstrip(".!?; \n")) if stop else (text, "")


def _cut_other_asks(sentence: str) -> tuple[str, str]:
    other = ANOTHER_ASK.search(sentence)
    cut = other.start() if other else len(sentence)
    for run in spoken_time.runs(sentence[:cut]):
        joined = JOINED.search(sentence, max(0, run[0].start() - 16), run[0].start())
        found = spoken_time.longest_from_the_start(run) if joined else None
        if found and INTO_WHAT.match(sentence, found.end):
            return sentence[:joined.start()], "remind me " + sentence[found.start:]
    return sentence[:cut], sentence[cut:].lstrip(" ,;:")


def _is_background(text: str) -> bool:
    for sentence in SENTENCE_BREAK.split(text):
        if ONLY_POLITE.fullmatch(sentence):
            continue
        if not STATEMENT_START.match(sentence) or WANTS_SOMETHING.search(sentence):
            return False
        if any(REQUEST_START.match(clause.strip()) for clause in CLAUSE_BREAK.split(sentence)):
            return False
    return "?" not in text


def _names_another_days_time(background: str) -> bool:
    times = [spoken_time.longest_from_the_start(run) for run in spoken_time.runs(background)]
    return any(time.spoken.clock and time.spoken.day not in ("", "today", "tonight") for time in times if time)


def names_no_day(when: str) -> bool:
    spoken = spoken_time.read(when)
    return spoken is not None and not (spoken.day or spoken.repeat or spoken.relative)


def _is_about_the_past(sentence: str) -> bool:
    about = ABOUT.search(sentence)
    return about is not None and IN_THE_PAST.search(sentence, about.end()) is not None


def _names_a_clock(text: str) -> bool:
    return any(atom.lastgroup in spoken_time.CLOCK_KINDS for run in spoken_time.runs(text) for atom in run)


def _goes_on_with_a_time(time: spoken_time.Found, text: str) -> bool:
    if time.spoken.clock and not time.spoken.clock.is_marked and MORE_OF_THE_TIME.match(text) or IN_DOUBT.match(text):
        return True
    another = ANOTHER_TIME.match(text)
    if another is None:
        return False
    rest = text[another.end():]
    return spoken_time.has_an_unread_time("at " + rest[:NEXT_TIME_CHARS]) or bool(another[0].strip(" ,")) and _starts_with_a_time(rest)


def _starts_with_a_time(text: str) -> bool:
    runs = spoken_time.runs(text[:2 * NEXT_TIME_CHARS])
    return bool(runs) and runs[0][0].start() == 0 and spoken_time.longest_from_the_start(runs[0]) is not None


def _offers_another_time(body: str) -> bool:
    for run in spoken_time.runs(body):
        before = body[max(0, run[0].start() - 2 * NEXT_TIME_CHARS):run[0].start()]
        offered = OFFERED_BEFORE.search(before)
        if offered is None:
            continue
        chosen_from = spoken_time.runs(before[:offered.start()])
        is_a_choice_in_the_task = bool(chosen_from) and chosen_from[-1][-1].end() == len(before[:offered.start()].rstrip(" ,("))
        is_the_last_word = run[-1].end() == len(body.rstrip(" ,)"))
        if not is_a_choice_in_the_task and (is_the_last_word or spoken_time.longest_from_the_start(run)):
            return True
    return False


def _question_about(time: spoken_time.Spoken | None) -> str:
    return WHICH_DAY if time and (time.day or time.repeat) and not time.clock and not time.part else WHAT_TIME


def _time_within(body: str, is_open_ended: bool) -> tuple[list[spoken_time.Found], str]:
    found, question, last_place = [], "", len(body.rstrip(" ,"))
    for run in spoken_time.runs(body):
        if len(run) > 2 * spoken_time.MOST_ATOMS:
            continue
        while run and (run[0].lastgroup == "link" and run[0][0].lower() in ("for", "about")
                       or run[0].lastgroup in spoken_time.LEANING_KINDS
                       and not any(atom.lastgroup == "part" or "night" in atom[0].lower() for atom in run)):
            run = [] if run[0].lastgroup == "link" and run[0][0].lower() == "for" else run[1:]
        if not run or NOT_THE_REMINDERS_TIME.search(body[max(0, run[0].start() - 12):run[0].start()].rstrip()):
            continue
        time = spoken_time.longest_from_the_start(run)
        if time is None:
            continue
        if _goes_on_with_a_time(time, body[time.end:time.end + 2 * NEXT_TIME_CHARS]):
            question = question or _question_about(time.spoken)
        names_a_time = time.spoken.clock or re.search(r"minute|second", time.spoken.relative)
        if time.end >= last_place or (names_a_time and is_open_ended):
            found.append(time)
    return found, question


def _without(body: str, time: spoken_time.Found) -> str:
    return " ".join((body[:time.start].rstrip(" ,") + " " + body[time.end:].strip(" ,")).split())


def _is_a_lone_number(body: str, time: spoken_time.Found) -> bool:
    has_only_a_clock = time.spoken.clock and not time.spoken.day and not time.spoken.part
    return bool(has_only_a_clock) and " " not in _without(body, time) and spoken_time.CLOCK_FIRST.match(body, time.start) is not None


def _joined_times(first: str, second: str) -> str | None:
    joined = f"{first} {second}"
    return joined if spoken_time.read(joined) else None


def _said(what: str, background: str, later: str) -> str:
    what = what.strip(" ,.!?")
    if not what:
        return ""
    if background and POINTS_BACK.search(what) and len(background) <= MOST_CONTEXT_CHARS:
        what = f"{what} ({background.strip(' ,.!;')})"
    said = f"{what[:1].upper()}{what[1:]}."
    return f"{said} {later.rstrip('.!')}." if later else said


def _what_and_when(tail: str, early: str) -> tuple[str, str, str]:
    if (doubt := OPENS_IN_DOUBT.match(tail)) and _starts_with_a_time("at " + tail[doubt.end():].removeprefix("at ")) or ONE_HOUR_OR_ANOTHER.match(tail):
        return "", "", WHAT_TIME
    runs = spoken_time.runs(tail)
    first = spoken_time.longest_from_the_start(runs[0]) if runs and not tail[:runs[0][0].start()].strip(" ,") else None
    into = INTO_WHAT.match(tail, first.end) if first else INTO_WHAT.match(tail)
    if first and not into:
        next_atom = next((atom for atom in runs[0] if atom.start() >= first.end and atom.lastgroup != "link"), None)
        has_a_second_time = next_atom is not None and next_atom.lastgroup in ("part", *spoken_time.CLOCK_KINDS)
        return "", "", _question_about(first.spoken) if has_a_second_time or _goes_on_with_a_time(first, tail[first.end:]) else ""
    if not into:
        starts_with_a_time = spoken_time.NOT_CLEAR.match(tail)
        return "", "", WHAT_TIME if starts_with_a_time else ""
    body = tail[into.end():]
    if first and first.spoken.clock and any(run[0].start() == into.end() and run[0].lastgroup in spoken_time.CLOCK_KINDS for run in runs):
        return "", "", WHAT_TIME
    leading = tail[first.start:first.end] if first else ""
    when = _joined_times(early, leading) if early and leading else early or leading
    if when is None or _offers_another_time(body):
        return body, "", WHAT_TIME
    times, unread = _time_within(body, is_open_ended=not when)
    if not when and ONE_HOUR_OR_ANOTHER.search(body):
        return body, "", WHAT_TIME
    if not when:
        if unread or len(times) > 1:
            return body, "", unread or WHAT_TIME
        if times and _is_a_lone_number(body, times[0]):
            return body, "", WHAT_TIME
        if times:
            return _without(body, times[0]), body[times[0].start:times[0].end], ""
        return body, "", WHAT_TIME if spoken_time.has_an_unread_time(body) else ""
    last = times[-1] if times and not body[times[-1].end:].strip(" ,") else None
    spoken = spoken_time.read(when)
    if last is None or spoken is None or spoken.relative or spoken.repeat:
        return body, when, ""
    if spoken.clock is None and last.spoken.clock:
        both = None if unread else _joined_times(when, body[last.start:last.end])
        return (_without(body, last), both, "") if both else (body, when, "")
    if spoken.clock and not spoken.day and last.spoken.day and not last.spoken.clock:
        return body, "", WHICH_DAY
    return body, when, ""


def _words_of(when: str, *kinds: str) -> str:
    return " ".join(atom[0] for run in spoken_time.runs(when) for atom in run if atom.lastgroup in kinds)


def clock_words(when: str) -> str:
    return " ".join(filter(None, (_words_of(when, "part"), f"at {_words_of(when, *spoken_time.CLOCK_KINDS)}")))


def _nearest_half(old: tuple[int, int], clock: spoken_time.Clock) -> str:
    def minutes_apart(hour: int) -> int:
        apart = abs((hour - old[0]) * 60 + clock.minute - old[1])
        return min(apart, 24 * 60 - apart)
    morning = clock.hour % spoken_time.NOON_HOUR
    return f"at {min((morning + spoken_time.NOON_HOUR, morning), key=minutes_apart):02d}:{clock.minute:02d}"


def _by_the_new_count(when: str, count: str) -> str:
    if when.lower() in ("hourly", "every hour"):
        when = "every 1 hours"
    counted_again = A_COUNT.sub(count, when, count=1)
    return counted_again if spoken_time.read(counted_again) else ""


def _by_the_new_gap(old: spoken_time.Spoken, gap: str) -> str:
    minutes = re.fullmatch(r"in (\d+) minutes", gap)
    if not COUNTED.match(old.repeat) or minutes is None:
        return ""
    hours, left = divmod(int(minutes[1]), spoken_time.MINUTES_IN_HOUR)
    return f"every {minutes[1]} minutes" if left or not hours else f"every {hours} hours"


def _with_the_new_minutes(when: str, old: spoken_time.Spoken, said: re.Match) -> str:
    if old.clock is None or said["side"].lower() != "past":
        return ""
    return _put_together(_day_kept(when, old), _words_of(when, "part"), f"at {old.at()[0]:02d}:{spoken_time.minutes_of(said['minutes']):02d}")


def _put_together(*parts: str) -> str:
    together = " ".join(filter(None, parts))
    return together if spoken_time.read(together) else ""


def _day_kept(when: str, old: spoken_time.Spoken) -> str:
    return _words_of(when, "day", "date", "repeat", *(() if COUNTS_THE_CLOCK.search(old.relative) else ("relative",)))


def _new_day(when: str, old: spoken_time.Spoken, new: str, fresh: spoken_time.Spoken) -> str | None:
    said = _words_of(new, "day", "date", "repeat")
    if old.repeat and not fresh.repeat:
        is_one_day_for_another = ONE_WEEKDAY.fullmatch(old.repeat) and ONE_WEEKDAY.fullmatch(fresh.day)
        return f"every {fresh.day}" if is_one_day_for_another else None
    written = _words_of(when, "date")
    if (day := DAY_OF_A_MONTH.fullmatch(said)) and WRITTEN_DAY_AND_MONTH.search(written):
        return WRITTEN_DAY_AND_MONTH.sub(f"{int(day[1]):02d}", written, count=1)
    return said


def _corrected_clock(old: spoken_time.Spoken, new: str, fresh: spoken_time.Spoken, part: str) -> str:
    says_no_half = not fresh.clock.is_marked and fresh.clock.hour <= spoken_time.NOON_HOUR and not fresh.part and not part
    if old.clock and old.clock.is_marked and says_no_half:
        return _nearest_half(old.at(), fresh.clock)
    return f"at {_words_of(new, *spoken_time.CLOCK_KINDS)}"


def _clock_kept(when: str, old: spoken_time.Spoken, new_part: str) -> str | None:
    if old.clock is None:
        return ""
    if old.part and new_part and not old.clock.is_marked:
        return None
    if old.part and not new_part:
        return "at {:02d}:{:02d}".format(*old.at())
    return f"at {_words_of(when, *spoken_time.CLOCK_KINDS)}"


def _corrected_time(when: str, new: str) -> str:
    old, fresh = spoken_time.read(when), spoken_time.read(new)
    if old is None:
        return new if fresh else ""
    count = re.fullmatch(spoken_time.ANY_NUMBER, new, re.IGNORECASE)
    if count and not old.clock and COUNTED.match(old.relative or old.repeat):
        return _by_the_new_count(when, count[0])
    if minutes_only := spoken_time.MINUTES_ONLY.fullmatch(new):
        return _with_the_new_minutes(when, old, minutes_only)
    if fresh is None:
        return ""
    if fresh.relative:
        return _by_the_new_gap(old, fresh.relative) if old.repeat else new
    day = _new_day(when, old, new, fresh) if fresh.day or fresh.repeat else _day_kept(when, old)
    if day is None:
        return ""
    if fresh.clock:
        part = _words_of(new, "part") or ("" if fresh.part else _words_of(when, "part"))
        return _put_together(day, part, _corrected_clock(old, new, fresh, part))
    clock = _clock_kept(when, old, fresh.part)
    if clock is None:
        return ""
    part = _words_of(new, "part") if fresh.part else old.part if not clock else ""
    return _put_together(day, part, clock)


def _time_that_opens(said: str) -> tuple[str, int, spoken_time.Spoken] | None:
    for lead in ("", "at ", "in "):
        runs = spoken_time.runs(lead + said)
        found = spoken_time.longest_from_the_start(runs[0]) if runs and runs[0][0].start() == 0 else None
        if found and found.end > len(lead):
            when = (lead if lead == "in " else "") + said[:found.end - len(lead)]
            return when, found.end - len(lead), found.spoken
    return None


def _new_time(said: str) -> tuple[str, int] | None:
    if moved := FROM_THE_OLD_TIME.match(said):
        new = _new_time(said[moved.end():])
        return (new[0], moved.end() + new[1]) if new else None
    if taken_back := TAKES_BACK.match(said):
        old = _time_that_opens(said[taken_back.end():])
        if old is None:
            return None
        place = BEFORE_THE_NEW_TIME.match(said, taken_back.end() + old[1]).end()
        new = _new_time(said[place:])
        return (new[0], place + new[1]) if new else ("", place) if SENTENCE_ENDS.match(said, place) else None
    if ONE_HOUR_OR_ANOTHER.match(said if said[:3].lower() == "at " else f"at {said}"):
        return "", len(said)
    if opening := _time_that_opens(said):
        when, end, spoken = opening
        replaced = IN_PLACE_OF.match(said, end)
        old = _time_that_opens(said[replaced.end():]) if replaced else None
        if old:
            end = replaced.end() + old[1]
        elif _goes_on_with_a_time(spoken_time.Found(0, end, spoken), said[end:]):
            return "", len(said)
        if ending := ENDS_A_CORRECTION.match(said, end):
            return when, ending.end()
    for pattern in (spoken_time.MINUTES_ONLY, NO_EXACT_TIME, A_LONE_NUMBER):
        found = pattern.match(said)
        ending = ENDS_A_CORRECTION.match(said, found.end()) if found else None
        if ending:
            return "" if pattern is NO_EXACT_TIME else found[0].rstrip(".:"), ending.end()
    return None


def _opens_with_a_time(said: str) -> bool:
    runs = spoken_time.runs(said)
    return OPENS_WITH_A_TIME.fullmatch(said, 0, runs[0][0].start() if runs else len(said)) is not None


def _correction_at(text: str, words: re.Match, end: int) -> Correction | None:
    opening = words.start("oh" if words["oh"] else "words")
    has_a_pause = PAUSE.search(text[max(0, opening - 2):opening]) is not None
    if not has_a_pause and NEEDS_A_PAUSE_BEFORE.fullmatch(words["words"]):
        return None
    said = text[words.end():min(end, words.end() + MOST_CORRECTION_CHARS)]
    new = _new_time(said)
    if new is None:
        is_unclear = has_a_pause and not words["asks_again"] and spoken_time.has_an_unread_time(said) and (
            SAYS_A_CHANGE.search(words["words"]) or _opens_with_a_time(said))
        return Correction(words.start(), end, "") if is_unclear else None
    if words["asks_again"] and not SENTENCE_ENDS.match(said, new[1]):
        return None
    return Correction(words.start(), words.end() + new[1], "" if SAYS_DOUBT.search(words["words"]) else new[0])


def _cancelled_at(text: str, words: re.Match) -> Correction | None:
    lead = words.start() + len(words[0]) - len(words[0].lstrip(" ,-"))
    has_a_pause = PAUSE.search(text[max(0, lead - 2):lead]) is not None
    dismisses = DISMISSES.match(words["words"]) is not None
    return Correction(words.start(), words.end(), "", True, dismisses) if has_a_pause else None


def _corrections_between(text: str, place: int, end: int) -> Iterator[Correction]:
    changes = filter(None, (_correction_at(text, words, end) for words in CORRECTION.finditer(text, place, end)))
    cancellations = filter(None, (_cancelled_at(text, words) for words in CANCELS.finditer(text, place, end)))
    for found in heapq.merge(changes, cancellations, key=lambda correction: correction.start):
        if found.start >= place:
            place = found.end
            yield found


def _next_sentence(text: str, end: int) -> int:
    return re.compile(r"[.!?; \n]*").match(text, end).end()


def _says_a_time_instead(text: str, place: int, end: int) -> list[Correction]:
    is_short = end - place <= MOST_CORRECTION_CHARS
    new = _new_time(text[place:end]) if is_short and ENDS_WITH_INSTEAD.search(text, place, end) else None
    return [Correction(place, end, new[0])] if new and place + new[1] == end else []


def _corrections_after(text: str, place: int) -> list[Correction]:
    corrections = []
    while place < len(text):
        stop = SENTENCE_BREAK.search(text, place)
        end = stop.start() if stop else len(text)
        for found in (*(_says_a_time_instead(text, place, end) or _corrections_between(text, place, end)), None):
            sentence = text[place:found.start if found else end]
            if not ONLY_POLITE.fullmatch(sentence) and (not _is_background(sentence) or _names_a_clock(sentence)):
                return corrections
            place = _next_sentence(text, found.end if found else end)
            if found:
                corrections.append(found._replace(end=place))
    return corrections


def _corrections(text: str) -> list[Correction]:
    asked = _first_ask(text)
    if asked is None:
        return []
    named = next((atom.start() for run in spoken_time.runs(text) for atom in run if atom.lastgroup not in ("link", "part")), len(text))
    start = asked[1].end()
    stop = SENTENCE_BREAK.search(text, start)
    end = stop.start() if stop else len(text)
    own_end = start + len(_cut_other_asks(text[start:end])[0])
    corrections = list(_corrections_between(text, max(start, min(named, own_end)), own_end))
    return corrections if own_end < end or named >= end else corrections + _corrections_after(text, _next_sentence(text, end))


def corrections_to_an_earlier_one(text: str, answers_a_question: bool = False) -> tuple[list[Correction], bool]:
    text = _tidied(text)
    corrections = _corrections_after(text, 0)
    answer = text[ONLY_POLITE.match(text).end():]
    answered = _new_time(answer) if answers_a_question and not corrections else None
    if answered:
        return [Correction(0, len(text), answered[0])], ONLY_POLITE.fullmatch(answer[answered[1]:]) is not None
    return corrections, ONLY_POLITE.fullmatch(_without_corrections(text, corrections)) is not None


def corrected(ask: ReminderAsk, corrections: list[Correction]) -> ReminderAsk:
    if not corrections:
        return ask
    if corrections[-1].cancels:
        return replace(ask, when="", question="", is_cancelled=True)
    if not ask.when:
        return ask
    when, question = ask.when, ""
    for correction in corrections:
        if correction.cancels:
            continue
        when = _corrected_time(when or ask.when, correction.when)
        question = "" if when else _question_about(spoken_time.read(correction.when))
    return replace(ask, when=when, question=question)


def read(text: str) -> ReminderAsk:
    text = _tidied(text)
    asked = _first_ask(ENDS_POLITELY.sub("", text))
    if asked is None:
        return NOTHING
    before, ask = asked
    sentence, after = _split_sentence(ask.string[ask.end():])
    sentence, rest = _cut_other_asks(sentence)
    early = _time_before(before)
    early_words = before[early.start:early.end].strip(" ,") if early else ""
    doubted = _doubted_times_at_the_end(before)
    background = before[:early.start].rstrip(" ,") if early else before.rstrip(" ,").removesuffix(doubted).rstrip(" ,") if doubted else before
    what, when, question = _what_and_when(sentence.strip(), early_words)
    if what and not when and not question and doubted:
        question = WHAT_TIME
    has_more = (bool(rest) or not _is_background(background) or not _is_background(after) or _names_a_clock(after)
                or CORRECTS_ITSELF.search(sentence) is not None or not question and bool(_corrections(text)))
    if ASKS_A_QUESTION.match(what) or _is_about_the_past(sentence):
        return ReminderAsk(has_more=has_more)
    if when and names_no_day(when) and _names_another_days_time(background):
        when, question = "", WHICH_DAY
    later = "" if has_more or ONLY_POLITE.fullmatch(after) else after
    rest = " ".join(words for words in (rest, after) if words)
    return ReminderAsk(_said(what, "" if has_more and not _is_background(background) else background, later) if what else "",
                       when, question, rest, has_more)


def _without_corrections(text: str, corrections: list[Correction]) -> str:
    kept, end = [], 0
    for correction in corrections:
        kept.append(text[end:correction.start])
        end = correction.end
    return "".join((*kept, text[end:]))


def _same_reminder(ask: ReminderAsk) -> tuple[str, str, str]:
    spoken = spoken_time.read(ask.when)
    return ask.what.casefold(), spoken.written() if spoken else ask.when, ask.question


def every_reminder(text: str) -> list[ReminderAsk]:
    found = []
    while text and len(found) < MOST_REMINDERS:
        text = _tidied(text)
        corrections = _corrections(text)
        ask = corrected(read(_without_corrections(text, corrections)), corrections)
        if ask == NOTHING or not (ask.what or ask.question):
            break
        found.append(ask)
        text = ask.rest
    return list({_same_reminder(ask): ask for ask in reversed(found)}.values())[::-1]
