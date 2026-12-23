import itertools
import json
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import chat_switch
import everyday_talk
import hard_times
import memory_versions
import mood_words
import own_words
import tryout_places
import turn_limits

from mood_words import HEAVY, MOODS

log = logging.getLogger("brain")

TOOL = "mood_notes"
FILE_SETTING = "MOOD_NOTES_FILE"
BACKUPS_KEPT_SETTING = "ARTY_BACKUP_KEEP"
BACKUPS_KEPT = 7
LIVE_FILE = "/srv/ai/brain/state/mood-notes.json"
KEPT_DAYS = 90
LATELY_DAYS = 30
GENTLE_DAYS = 1
MOST_CLAUSE_CHARS = 100
AS_IT_IS_NOW = -1
PAUSED = "paused"
_lock = threading.Lock()
_changes_of_mind = itertools.count(1)
_latest_change = 0

SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")
CLAUSE = re.compile(r"[,;:\u2014\u2013()]|\s-\s|\b(?:and|but|because|cos|so (?=i)|though|although)\b", re.IGNORECASE)
NOT_PLAIN = re.compile(r"\b(?:if|when|whenever|unless|say|says|said|saying|tell|tells|told|sings?|goes|asked|wrote|texted|called|means?|"
                       r"yesterday|last (?:night|week|month|year)|used to|would|might|always|never|not)\b|n['\u2019]t\b", re.IGNORECASE)

THE_NOTES = r"(?:the\s+|my\s+|any\s+)?mood\s+(?:notes?|tracking|tracker|log|history)"
TURN_ON = chat_switch.command_pattern(
    rf"(?:start\s+)?(?:track|tracking|note|noting|keep track of|keeping track of)\s+my\s+moods?(?: any ?more)?|(?:turn|switch)\s+on\s+{THE_NOTES}|"
    rf"(?:turn|switch)\s+{THE_NOTES}\s+on|(?:keep|start|start keeping)\s+{THE_NOTES}")
WATCHING = r"(?:tracking|noting|keeping track of|keeping (?:notes on)?|watching|recording|logging|writing down|saving)"
TURN_OFF = chat_switch.command_pattern(
    r"(?:(?:will you|you can|why don['\u2019]?t you|I (?:want|told|said)(?: you)?(?: to)?|just)\s+)?(?:(?:stop|quit|cancel|end|disable|pause|no more)\s+(?:it with\s+)?"
    rf"(?:{WATCHING}\s+)?(?:my\s+moods?|{THE_NOTES})|(?:turn|switch)\s+off\s+{THE_NOTES}|(?:turn|switch)\s+{THE_NOTES}\s+off|leave my moods? alone|"
    rf"I (?:don['\u2019]?t|no longer) want you (?:to track|{WATCHING}) my moods?|my moods? (?:is|are) none of your business|{THE_NOTES} off)(?: any ?more)?")
FORGET = chat_switch.command_pattern(
    rf"(?:forget|delete|erase|clear|wipe|remove|get rid of)\s+(?:all\s+)?(?:of\s+)?(?:about\s+)?(?:{THE_NOTES}|"
    r"(?:everything|all|what) (?:you(?:['\u2019]ve| have)? )?(?:know|noted|saved|kept|have) about my moods?)|(?:forget|delete)\s+my\s+moods?")
FORGET_THEM = chat_switch.command_pattern(r"(?:forget|delete|erase|clear|wipe|remove)\s+(?:them|it|the notes)(?:\s+all)?")
NOTING = r"(?:not(?:es?|ed|ing)|log\w*|diar\w+|journal\w*|tra(?:c?k)\w*|record\w*|histor\w+|monitor\w*|sav(?:e|ing)|writ(?:e|ing) down)"
NAMES_THEM = re.compile(
    rf"\bmoods?[\s-]+(?:{NOTING}|thing|stuff)\b|\b{NOTING}\b[^.!?\n]{{0,30}}\b(?:my|the) moods?\b(?! (?:light|music|swing))|\bmy moods? (?:be(?:ing)? )?{NOTING}\b|"
    rf"\b(?:stop|quit|don['\u2019]?t|do not|never|not)\s+(?:\w+\s+)?{NOTING}\s+how i(?:['\u2019]?m)? feel", re.IGNORECASE)
PROFILING = r"(?:profil|psychoanaly|analy[sz]|monitor|track|surveil|observ|scor|evaluat|assess|diagnos|spy|watch|stud(?:y|ie))\w*"
NOT_THE_NOTES = re.compile(
    r"\bmood (?:lights?|lighting|lamps?|swings?|music|boards?|rings?)\b|\bin (?:a|the|no|any|such a|that) (?:\w+ ){0,2}moods?\b|\ba (?:\w+ )?mood\b|"
    r"\b(?:his|her|their|(?!today)\w+['\u2019]s) (?:moods?|feelings)\b|\bmoods? won['\u2019]?t stop\b|"
    r"\b(?:he|she|they|him|them|someone|somebody|people|who|my (?!mood|feel|emotion)\w+)\b[^.!?\n]{0,40}\b"
    rf"{PROFILING} (?:on )?me\b|"
    r"\b(?:ruin|kill|spoil|set|affect|chang|improv|lift|boost|match|suit|dampen|sour|hurt)\w* (?:the|my|your|our|this) (?:moods?|feelings)\b", re.IGNORECASE)
FELT = re.compile(
    r"\b(?:moods?|feelings|emotions?|emotional(?:ly)?(?! (?:music|song|film|scene|support|eating))|wellbeing|state of mind|mental state|how i(?:['\u2019]?m| am)? feel(?:ing)?|"
    r"how (?:sad|low|down|happy|tired|stressed|anxious|angry|upset) i(?:['\u2019]?m| am| feel)|notes (?:on|about) (?:me|how i)|"
    rf"(?:tabs|profile) (?:on|of|about) me|{PROFILING} (?:on |of )?me|(?:be|being|get|getting) {PROFILING}|"
    rf"no (?:more )?{PROFILING}(?=\W*(?:please|thanks|thank you)?\W*$)|(?:the|your) notes(?=(?: (?:off|please|now))*\W*$))\b", re.IGNORECASE)
WATCHED = rf"(?:{NOTING}|{PROFILING}|(?:spie|snoop|check|stor|collect|keep|kept|remember|follow|list|judg|ask|writ)\w*)"
IS_WATCHED = re.compile(rf"\b(?:{WATCHED}|know|private|business)\b", re.IGNORECASE)
STOPPING = re.compile(
    rf"\b(?:stop\w*|quit\w*|cancel\w*|paus\w+|halt\w*|ceas\w+|disabl\w+|(?<!the )end(?:ing)?|no more|no longer|enough (?:of|with|about)|drop (?:it|the|my|this)|"
    r"(?:hate|dislike) (?:that |it when |how )?you|private|none of your business)\b|\b(?:leave|want|opt)\b[^.!?\n]{0,30}\b(?:alone|out)\b|"
    r"\b(?:turn|switch|shut)\w*\b[^.!?\n]{0,40}\b(?:off|down)\b|"
    rf"\b(?:don['\u2019]?t|do not|never|not)\b[^.!?\n]{{0,40}}\b{WATCHED}\b", re.IGNORECASE)
SAYS_NO = re.compile(
    r"\bno\b(?! (?:one|idea|worries|problem|doubt|wonder|need to worry))|\b(?:don['\u2019]?t|do not|never)\b(?! (?:worry|know|think|care|understand|feel|get why|like))|"
    r"(?<!is )(?<!was )(?<!day )(?<!['\u2019]s )\boff\b", re.IGNORECASE)
MAYBE_ABOUT_THEM = re.compile(
    r"\b(?:hwyliau|(?:t|d|th|nh)eimlad\w*|(?:t|d|th)eimlo|[\u00e1\u00e2a]nimos?|humor(?:es)?|estado de esp[i\u00ed]rito|humeurs?|stimmung\w*|laune\w*|gef\u00fchl\w*|"
    r"nastr[o\u00f3]j\w*|samopoczuci\w*|uczuci\w*|umor[ei]|senti(?:mientos?|mentos?|menti|ments)|emo(?:ciones|\u00e7\u00f5es|zioni|cj[aei])|\u00e9motions?|"
    r"m[ei] (?:siento|sinto|sento|sens)|ich f\u00fchle|mich f\u00fchle|si\u0119 czuj\u0119|stemming\w*|gevoel\w*|(?:me|ik) voel|laat me met rust|"
    r"hum[\u00f6\u00f8]r\w*|k\u00e4nsl\w*|f\u00f8lels\w*|mielial\w*|tuntei\w*|ruh hal\w*|duygu\w*|"
    r"(?:stop|deja|arr\u00eate|h\u00f6r|smetti|pare|przesta\u0144)\b[^.!?\n]{0,30}(?:\b(?:volg|profil|analy[sz]|anali[sz]|verfolg)\w*|rastrear\w*))\b|"
    r"[\u0370-\u1dff\u3040-\u9fff\uac00-\ud7af]{2}", re.IGNORECASE)
SPOKEN_TO = re.compile(chat_switch.OPENING, re.IGNORECASE)
WORD = re.compile(r"[\w'\u2019]+")
MOST_OTHER_WORDS = 5
ANSWERS_THE_CHOICES = re.compile(
    r"^\W*(?:please\s+)?(?:(?P<stop>stop)|(?P<delete>delete)|(?P<show>show)|(?P<on>carry on|keep going))"
    r"(?:\s+(?:it|them|me|noting|please|thanks))*\W*$", re.IGNORECASE)
THE_TRACKING = re.compile(r"\bmood track(?:ing|er)\b", re.IGNORECASE)
AND = re.compile(r"\s*[.;,]?\s*\b(?:and then|and|then)\b\s*|[.;]\s+", re.IGNORECASE)
SPACES = re.compile(r"[^\S\n]+")
PASSING = re.compile(r"[.!?;\n]+\s*|,?\s+(?:and then|and|so|then)\s+|,\s+", re.IGNORECASE)
HOW_HAVE_I_BEEN = re.compile(
    chat_switch.OPENING + r"(?:(?:tell me\s+)?how (?:have i|i['\u2019]ve|i have) been(?: feeling| doing)?\s+(?:lately|recently|these days|"
    r"(?:this|the last|the past) (?:few )?(?:weeks?|month|days))|how(?:['\u2019]s| is| has) my mood(?: been)?(?:\s+(?:lately|recently|"
    rf"this (?:week|month)))?|(?:show|tell|give)(?: me)?\s+{THE_NOTES}|what (?:are|is in|['\u2019]s in)\s+{THE_NOTES}|"
    r"what have you noted about my moods?)\W*$", re.IGNORECASE)
YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay|go on|please do|do it)(?:[\s,]+(?:please|thanks|thank you|go on|do|then|arty))*\W*$",
                 re.IGNORECASE)
OFFER = "Would you like me to note your mood when you say it plainly?"
WHAT_IS_KEPT = (f"I'd keep only the date and one plain word for {KEPT_DAYS} days, and use it only to be gentler. You can say \"stop tracking "
                "my mood\" or \"forget my mood notes\" any time.")
NOT_KEPT = f"I don't keep notes on your mood, so I can't say. {WHAT_IS_KEPT} {OFFER}"
TURNED_ON = (f"Okay. When you tell me plainly how you are, I'll note the date and one word, nothing else, and keep it for {KEPT_DAYS} days at "
             "most. Ask \"how have I been lately?\" to see it, or say \"stop tracking my mood\" or \"forget my mood notes\" any time.")
ALREADY_ON = "I'm already doing that. Say \"stop tracking my mood\" to end it."
NOT_IN_PRIVATE = "This chat is private, so I won't change that from here. Say it in an ordinary chat."
TURNED_OFF = "Done, I've stopped noting your mood."
STILL_KEPT = f"; what I noted before goes after {KEPT_DAYS} days, or say \"forget my mood notes\" to delete it now."
NOT_ON = "I'm not noting your mood, so there's nothing to stop."
FORGOTTEN = "Done, I've deleted my notes on your mood."
IN_THE_BACKUPS = "Up to {count} older nightly backups may still hold them until newer ones have replaced them all, which takes about {days}."
NOTHING_KEPT = "I have no notes on your mood, so there's nothing to delete."
NOTHING_LATELY = f"You haven't told me plainly how you were in the last {LATELY_DAYS} days, so I have nothing noted."
LATELY = "This is what you told me yourself in the last {days} days:\n{lines}\nI only note what you say plainly, so it isn't the whole picture."
CHOICES = "Say \"stop\" to end your mood notes, \"delete\" to delete them, \"show\" to see them or \"carry on\" to keep them going."
PAUSED_FOR_NOW = f"I've paused noting your mood until you tell me what you'd like, and I haven't deleted anything. {CHOICES}"
STILL_PAUSED = "I'm still not noting your mood. Say \"track my mood\" to start again."
SHOWN = "(showed what you had told me about how you were)"
GENTLE_NOTE = ("(They've had a harder time lately: be a little warmer and gentler in tone. Never mention this, ask about it or say how they "
               "seem.)")


def notes_file() -> Path:
    return tryout_places.place(Path(os.environ.get(FILE_SETTING) or LIVE_FILE))


def is_note(item) -> bool:
    if not isinstance(item, dict) or item.get("mood") not in MOODS:
        return False
    try:
        return isinstance(item.get("day"), str) and bool(date.fromisoformat(item["day"]))
    except ValueError:
        return False


def is_within(item: dict, days: int, today: date) -> bool:
    return today - timedelta(days=days) < date.fromisoformat(item["day"])


def _read() -> tuple[bool | str, list[dict]]:
    try:
        saved = json.loads(notes_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False, []
    except (OSError, ValueError, RecursionError) as error:
        log.warning("couldn't read the mood notes, so none are used: %s", type(error).__name__)
        return False, []
    if not isinstance(saved, dict) or not isinstance(saved.get("notes"), list):
        return False, []
    whole = [{"day": item["day"], "mood": item["mood"]} for item in saved["notes"] if is_note(item)]
    if len(whole) < len(saved["notes"]):
        log.warning("dropped %d damaged mood notes", len(saved["notes"]) - len(whole))
    is_on = PAUSED if saved.get("on") == PAUSED else saved.get("on") is True
    return is_on, whole


def _load(today: date) -> tuple[bool | str, list[dict]]:
    is_on, notes = _read()
    return is_on, [item for item in notes if is_within(item, KEPT_DAYS, today)]


def _save(is_on: bool | str, notes: list[dict]) -> None:
    memory_versions.write_privately(notes_file(), json.dumps({"on": is_on, "notes": notes}))


def today_of(now: datetime | None) -> date:
    return (now or datetime.now()).date()


def said_moods(text: str) -> list[str]:
    if not everyday_talk.is_plainly_everyday(text):
        return []
    found = []
    for sentence in SENTENCE.findall(own_words.plainly_said(text)):
        if "?" in sentence or NOT_PLAIN.search(sentence):
            continue
        for clause in CLAUSE.split(sentence):
            if len(clause) > MOST_CLAUSE_CHARS:
                continue
            found += [mood for mood in [mood_words.mood_in(clause)] if mood]
    return list(dict.fromkeys(found))


def _mark_a_change() -> None:
    global _latest_change
    _latest_change = next(_changes_of_mind)


def consent() -> int | None:
    with _lock:
        return _latest_change if _read()[0] is True else None


def note(text: str, now: datetime | None = None, agreed: int | None = AS_IT_IS_NOW) -> list[str]:
    if turn_limits.learns_nothing() or turn_limits.test_mark():
        return []
    today = today_of(now)
    with _lock:
        is_on, notes = _load(today)
        still_agreed = is_on is True and agreed in (_latest_change, AS_IT_IS_NOW)
        moods = said_moods(text) if still_agreed else []
        if moods:
            new = [{"day": today.isoformat(), "mood": mood} for mood in moods]
            _save(True, [item for item in notes if item not in new] + new)
    return moods


def turn_on(now: datetime | None = None) -> str:
    with _lock:
        is_on, notes = _load(today_of(now))
        if is_on is True:
            return ALREADY_ON
        _mark_a_change()
        _save(True, notes)
    log.info("mood notes switched on")
    return TURNED_ON


def turn_off(now: datetime | None = None) -> str:
    with _lock:
        is_on, notes = _load(today_of(now))
        _mark_a_change()
        if is_on:
            _save(False, notes)
    told = TURNED_OFF if is_on else NOT_ON
    return f"{told.rstrip('.')}{STILL_KEPT}" if notes else told


def backups_kept() -> int:
    setting = os.environ.get(BACKUPS_KEPT_SETTING, "")
    return int(setting) if setting.isdecimal() and int(setting) > 0 else BACKUPS_KEPT


def forgotten() -> str:
    count = backups_kept()
    return f"{FORGOTTEN} {IN_THE_BACKUPS.format(count=count, days='1 day' if count == 1 else f'{count} days')}"


def forget(now: datetime | None = None) -> str:
    with _lock:
        is_on, notes = _load(today_of(now))
        _mark_a_change()
        if notes_file().exists():
            _save(is_on, [])
    return forgotten() if notes else NOTHING_KEPT


def forget_since(moment: datetime, now: datetime | None = None) -> int:
    with _lock:
        is_on, notes = _load(today_of(now))
        _mark_a_change()
        kept = [item for item in notes if date.fromisoformat(item["day"]) < moment.date()]
        if len(kept) < len(notes):
            _save(is_on, kept)
    return len(notes) - len(kept)


def forget_recent(minutes: int, now: datetime | None = None) -> int:
    now = now or datetime.now()
    return forget_since(now - timedelta(minutes=minutes), now)


def sweep(now: datetime | None = None) -> None:
    with _lock:
        is_on, notes = _read()
        kept = [item for item in notes if is_within(item, KEPT_DAYS, today_of(now))]
        if len(kept) < len(notes):
            _save(is_on, kept)


def exported(now: datetime | None = None) -> list[dict]:
    return _load(today_of(now))[1]


def day_words(day: str) -> str:
    noted = date.fromisoformat(day)
    return f"{noted.day} {noted:%B}"


def listed_days(days: list[str]) -> str:
    worded = [day_words(day) for day in days]
    return " and ".join([", ".join(worded[:-1]), worded[-1]] if len(worded) > 1 else worded)


def lately(now: datetime | None = None) -> str:
    today = today_of(now)
    is_on, notes = _load(today)
    if not is_on and not notes:
        return NOT_KEPT
    days: dict[str, list[str]] = {}
    for item in notes:
        if is_within(item, LATELY_DAYS, today):
            days.setdefault(item["mood"], []).append(item["day"])
    if not days:
        return NOTHING_LATELY
    return LATELY.format(days=LATELY_DAYS, lines="\n".join(f"- {mood}: {listed_days(when)}" for mood, when in days.items()))


def gentle_note(now: datetime | None = None) -> str:
    today = today_of(now)
    is_on, notes = _load(today)
    is_heavy = is_on is True and bool(notes) and notes[-1]["mood"] in HEAVY and is_within(notes[-1], GENTLE_DAYS + 1, today)
    return GENTLE_NOTE if is_heavy else ""


def pause(now: datetime | None = None) -> str:
    with _lock:
        is_on, notes = _load(today_of(now))
        if not is_on:
            return CHOICES
        _mark_a_change()
        _save(PAUSED, notes)
    return PAUSED_FOR_NOW


def ending_step(command: str, follows_another: bool = False) -> list:
    if chat_switch.chosen(command, TURN_ON, TURN_OFF) == chat_switch.OFF:
        return [turn_off]
    gone = FORGET.match(command) or follows_another and FORGET_THEM.match(command)
    if gone and not gone["negated"]:
        return [turn_off, forget] if THE_TRACKING.search(command) else [forget]
    return []


def ending_steps(said: str) -> list:
    plain = (said or "").strip().rstrip("?!. ")
    if not own_words.are_their_own(plain) or not chat_switch.is_a_plain_command(plain):
        return []
    steps = [ending_step(part, follows_another=index > 0) for index, part in enumerate(AND.split(plain))]
    return ending_step(plain) if not all(steps) else list(dict.fromkeys(step for part in steps for step in part))


def parts_of(said: str) -> list[str]:
    parts = [part.strip().rstrip("?!. ") for part in PASSING.split(SPACES.sub(" ", said))]
    return [part for part in parts if part]


def is_stopped_in_passing(said: str) -> bool:
    parts = parts_of(said) if own_words.are_their_own(said) else []
    others = [part for part in parts if ending_step(part) != [turn_off]]
    return len(others) < len(parts) and not any(map(NAMES_THEM.search, others))


def stops_what_is_felt(said: str) -> bool:
    asked = NOT_THE_NOTES.sub(" ", said)
    is_refused = any(FELT.search(sentence) and SAYS_NO.search(sentence) for sentence in SENTENCE.findall(asked))
    return is_refused or bool(FELT.search(asked) and STOPPING.search(asked))


def names_them(said: str) -> bool:
    own = own_words.without_other_voices(said)
    return bool(NAMES_THEM.search(own)) and any(_read()) or stops_what_is_felt(own) and bool(_read()[0])


def may_be_about_them(said: str) -> bool:
    is_understood = ending_steps(said) or names_them(said)
    return not is_understood and bool(MAYBE_ABOUT_THEM.search(own_words.without_other_voices(said))) and _read()[0] is True


def is_about_more(said: str) -> bool:
    asked = SPOKEN_TO.sub("", said)
    if not NAMES_THEM.search(asked) and not IS_WATCHED.search(asked):
        return True
    return len(parts_of(asked)) > 1 or len(WORD.findall(NAMES_THEM.sub(" ", asked))) > MOST_OTHER_WORDS or hard_times.sounds_like_danger(said)


def is_settled_in_passing(said: str) -> bool:
    if ending_steps(said) or asks_how_it_was(said) or agrees(said, ""):
        return False
    return is_stopped_in_passing(said) or names_them(said) and is_about_more(said)


def settled_in_passing(said: str, now: datetime | None = None) -> str | None:
    if not is_stopped_in_passing(said):
        return pause(now)
    told = turn_off(now)
    return None if told.startswith(NOT_ON.rstrip(".")) else told


def answered_choice(said: str, reply_before: str) -> str | None:
    answer = ANSWERS_THE_CHOICES.match(said or "") if CHOICES in reply_before else None
    return answer.lastgroup if answer else None


def asks_how_it_was(said: str, reply_before: str = "") -> bool:
    is_asked = bool(HOW_HAVE_I_BEEN.match(said or "")) and own_words.are_their_own(said)
    return is_asked or answered_choice(said, reply_before) == "show"


def shows_or_starts_them(said: str, reply_before: str = "") -> bool:
    return asks_how_it_was(said, reply_before) or agrees(said, reply_before)


def is_a_request(said: str, reply_before: str = "") -> bool:
    is_one = ending_steps(said) or answered_choice(said, reply_before) or shows_or_starts_them(said, reply_before)
    return bool(is_one or is_stopped_in_passing(said) or names_them(said) or may_be_about_them(said))


def agrees(said: str, reply_before: str) -> bool:
    if not own_words.are_their_own(said or ""):
        return False
    accepts_the_offer = reply_before.rstrip().endswith(OFFER) and bool(YES.match(said or ""))
    return accepts_the_offer or answered_choice(said, reply_before) == "on" or chat_switch.chosen(said, TURN_ON, TURN_OFF) == chat_switch.ON


def with_the_pause_told(told: str) -> str:
    return f"{told} {STILL_PAUSED}" if _read()[0] == PAUSED else told


def reply(said: str, reply_before: str = "", now: datetime | None = None) -> str | None:
    choice = answered_choice(said, reply_before)
    if steps := ending_steps(said) or {"stop": [turn_off], "delete": [forget]}.get(choice):
        answers = [step(now) for step in steps]
        return with_the_pause_told(" ".join(answers).replace(STILL_KEPT, ".") if forget in steps else answers[0])
    if agrees(said, reply_before):
        return NOT_IN_PRIVATE if turn_limits.is_private() else turn_on(now)
    if asks_how_it_was(said, reply_before):
        return with_the_pause_told(lately(now))
    return pause(now) if names_them(said) and not is_settled_in_passing(said) else None
