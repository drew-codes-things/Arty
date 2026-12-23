import json
import logging
import math
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import crisis
import memory_versions
import own_writing
import person_memory
import policy
import style
import tryout_places
import turn_limits
import voice_check
import writing_differences
import writing_habits
from archive import message_text
from chat_switch import CLOSING, OPENING
from own_writing import OwnWords
from writing_habits import COMMAS, CONTRACTIONS, FEWEST_WORDS_TO_LEARN, SENTENCE_LENGTH

log = logging.getLogger("brain.writing_voice")

TOOL = "writing_voice"
FILE_SETTING = "WRITING_VOICE_FILE"
LIVE_FILE = "/srv/ai/brain/state/writing-voice.json"
SENT_MAILS_READ = 60
MOST_NEVER_WORDS = 40
MOST_PHRASE_CHARS = 30
LONGEST_SENTENCE = 60
RARELY, OFTEN, OFTEN_COMMAS = 0.1, 3.0, 8.0
COUNT_FIELDS = ("small_words", "watched", "openings", "closings")
VOICE = r"(?:my|the)\s+(?:own\s+)?writing\s+voice(?:\s+(?:profile|check))?"
HOW_I_WRITE = rf"(?:{VOICE}|how\s+i\s+write|my\s+(?:own\s+)?(?:writing\s+)?style)"
LEARN_VERBS = r"(?:learn|study|update|add\s+to)"
LEARN_FROM_MAIL = re.compile(rf"{OPENING}{LEARN_VERBS}\s+{HOW_I_WRITE}\s+(?:from|with|using)\s+(?:the\s+)?(?:my\s+)?(?:own\s+)?"
                             rf"(?:sent\s+(?:e-?mails?|mails?|messages|folder)|(?:e-?mails?|mails?)\s+i(?:['\u2019]ve|\s+have)?\s+sent){CLOSING}",
                             re.IGNORECASE)
GIVEN = r"(?:this|these|those|that|the\s+(?:attached|following|texts?|files?|mails?|emails?|letters?))"
LEARN_FROM_THIS = re.compile(rf"{OPENING}{LEARN_VERBS}\s+(?:{VOICE}\s+(?:from|with|using)\s+(?=(?:{GIVEN}|my|what)\b)|"
                             rf"{HOW_I_WRITE}\s+(?:from|with|using)\s+(?={GIVEN}\b))(?P<source>[^:\n]*)(?::|\n|\Z)(?P<text>.*)",
                             re.IGNORECASE | re.DOTALL)
KIND_OF_TEXT = (r"(?:texts?|files?|e-?mails?|mails?|letters?|messages?|posts?|notes?|essays?|stor(?:y|ies)|documents?|articles?|writings?|words|"
                r"pages?|paragraphs?|pieces?(?:\s+of\s+writing)?|samples?|examples?|chats?|attachments?)")
WHICH_TEXTS = r"(?:own|old|older|recent|new|latest|last|few|attached|following|pasted|sent|\d+|two|three|four|five)"
WRITTEN_BY_ME = (r"(?:(?:that|which)\s+)?i(?:['\u2019]ve|\s+have)?\s+(?:(?:just|myself|once|recently|usually|always)\s+)?"
                 r"(?:wrote|written|write|typed|type|sent|send|posted|post|drafted)\b.*")
OWN_SOURCE = re.compile(rf"(?:(?:this|these|those|that|the|my|what)\b\s*)?(?:(?:{WHICH_TEXTS}|{KIND_OF_TEXT})\b\s*)*"
                        rf"(?:{WRITTEN_BY_ME}|of\s+mine|here|below|(?:to|for|about)(?:\s+(?!(?:me|from|by)\b)[\w'\u2019,-]+)+)?\W*"
                        r"|my(?:\s+(?!(?:from|by)\b)[\w-]+){1,3}\W*", re.IGNORECASE)
LEARN_WITH_TEXT = re.compile(rf"{OPENING}(?:learn|study)\s+{VOICE}\s*:(?P<text>.*)", re.IGNORECASE | re.DOTALL)
LEARN_PLAINLY = re.compile(rf"{OPENING}(?:learn|study)\s+{VOICE}(?P<text>){CLOSING}", re.IGNORECASE)
SHOW = re.compile(rf"{OPENING}(?:(?:show|describe|explain|see|tell\s+me\s+about)\s+(?:me\s+)?{VOICE}|what(?:['\u2019]s|\s+is|\s+does)\s+{VOICE}"
                  rf"(?:\s+(?:like|say))?|what\s+do\s+you\s+know\s+about\s+(?:{VOICE}|how\s+i\s+write))\s*\??{CLOSING}", re.IGNORECASE)
REMOVE = r"(?:delete|remove|forget|erase|wipe|clear|unlearn|get\s+rid\s+of|throw\s+away)"
WHAT_ARTY_KNOWS = (r"(?:(?:all|everything|anything|whatever|what)\s+)?(?:(?:that\s+)?you(?:['\u2019]ve|\s+have)?\s+(?:learned|learnt|know|remember|kept|"
                   r"noted|saved|worked\s+out|picked\s+up|got|have)\s+)?(?:(?:about|of|on|from)\s+)?")
THE_WAY_I_WRITE = r"(?:(?:how|the\s+way)\s+i\s+write|my\s+(?:own\s+)?writing\s+(?:style|habits))"
FORGETTING = (r"(?:forget(?:ting)?|delet(?:e|ing)|remov(?:e|ing)|eras(?:e|ing)|wip(?:e|ing)(?:\s+out)?|clear(?:ing)?(?:\s+out)?|reset(?:ting)?|"
              r"unlearn(?:ing)?|(?:get|getting)\s+rid\s+of|throw(?:ing)?\s+away)")
LONGEST_REQUEST = 200
MOST_ASIDE_WORDS = 2
CLAUSE_BREAK = re.compile("[,;.!?\u2026\n]+")
COURTESY = r"(?:please|pls|kindly|just|ok|okay|so|now|and|also|then|yes|yeah|yep|sure|right|alright|actually|hey|hi|hello|arty|thanks|cheers)"
REQUEST_FRAME = (r"(?:(?:can|could|would|will)\s+you(?:\s+mind)?|i(?:['\u2019]d|\s+would)?\s+(?:want|like|need)\s+(?:you\s+)?to|"
                 r"go\s+ahead\s+and)")
AFTERWARDS = rf"(?:\s+(?:{COURTESY}|[a-z]+ly|for\s+me|for\s+good|thank\s+you|right\s+away))*"
FORGET = re.compile(rf"(?:(?:{COURTESY}|{REQUEST_FRAME})\s+)*{FORGETTING}\s+{WHAT_ARTY_KNOWS}(?:{VOICE}|(?P<the_way_i_write>{THE_WAY_I_WRITE})){AFTERWARDS}",
                    re.IGNORECASE)
MAY_MEAN_DELETE = re.compile(rf"{OPENING}(?:i\s+)?(?:{REMOVE}\s+{WHAT_ARTY_KNOWS}my\s+(?:own\s+)?writing|"
                             rf"(?:{REMOVE}|stop|quit|never|no\s+longer|(?:don['\u2019]?t|do\s+not)\s+(?!{REMOVE}))\b[^\n.?!:,]{{0,80}}\b"
                             rf"(?:{VOICE}|{THE_WAY_I_WRITE}|(?:write|writing|sound|sounding)\s+like\s+(?:me|i\s+do)))"
                             rf"(?:\s+(?:any\s*more|at\s+all|completely|entirely|altogether|ever))*{CLOSING}", re.IGNORECASE)
TURN_ON = re.compile(rf"{OPENING}(?:(?:turn|switch)\s+on\s+{VOICE}|(?:turn|switch)\s+{VOICE}\s+on|start\s+using\s+{VOICE}){CLOSING}",
                     re.IGNORECASE)
TURN_OFF = re.compile(rf"{OPENING}(?:(?:turn|switch)\s+off\s+{VOICE}|(?:turn|switch)\s+{VOICE}\s+off|(?:stop|don['\u2019]?t)\s+(?:using|use)\s+{VOICE})"
                      rf"{CLOSING}", re.IGNORECASE)
CORRECT = re.compile(rf"{OPENING}(?:correct|change|fix|adjust)\s+{VOICE}\s*[:,-]?\s+(?:so\s+that\s+)?(?P<rest>[^\n]+)",
                     re.IGNORECASE)
ASKS = (r"(?:does|do|would|did|is)\s+(?:this|that|it|these)(?:\s+[a-z]+){0,2}?\s+(?:(?:really|actually|even)\s+)?"
        r"(?:sounds?\s+(?:anything\s+)?like\s+(?:me|how\s+i\s+write|something\s+i\s+(?:wrote|would\s+(?:write|say)))|how\s+i\s+write|in\s+my\s+voice)\b[^?:\n]*")
ASK_FIRST = re.compile(rf"{OPENING}{ASKS}(?:[?:\n]+(?P<text>.*))?", re.IGNORECASE | re.DOTALL)
NEVER_WORD = re.compile(r"i\s+(?:never|don['\u2019]?t|do\s+not)(?:\s+ever)?\s+(?:use|write|say)\s+(?:the\s+word\s+)?(?P<word>.+)", re.IGNORECASE)
DO_USE_WORD = re.compile(r"i\s+(?:do|sometimes|often)\s+(?:use|write|say)\s+(?:the\s+word\s+)?(?P<word>.+)", re.IGNORECASE)
RARE = re.compile(r"\b(?:hardly\s+ever|rarely|seldom|almost\s+never|few|fewer|not\s+many)\b", re.IGNORECASE)
NEVER = re.compile(r"\b(?:never|don['\u2019]?t|do\s+not|no)\b", re.IGNORECASE)
LENGTH = re.compile(r"\bsentences?\b.*?\b(?P<words>\d{1,2})\s+words?\b", re.IGNORECASE)
OPENS_WITH = re.compile(r"i\s+(?:usually\s+|always\s+)?(?:start|open|begin)\s+(?:my\s+\w+\s+)?with\s+(?P<phrase>.+)", re.IGNORECASE)
CLOSES_WITH = re.compile(r"i\s+(?:usually\s+|always\s+)?(?:sign\s+off|end|finish|close)\s+(?:my\s+\w+\s+)?with\s+(?P<phrase>.+)", re.IGNORECASE)
CONTRACTION_WORDS = re.compile(r"\b(?:contractions?|shorten(?:ed)?\s+words?|short\s+forms)\b", re.IGNORECASE)
SHORT_REQUESTS = (LEARN_FROM_MAIL, LEARN_PLAINLY, SHOW, TURN_ON, TURN_OFF, MAY_MEAN_DELETE)
REQUESTS_WITH_TEXT = (LEARN_FROM_THIS, LEARN_WITH_TEXT, CORRECT)
HABIT_WORDS = {habit: re.compile(rf"\b{words}\b", re.IGNORECASE) for habit, words in {
    writing_habits.EXCLAMATION_MARKS: "exclamation (?:marks?|points?)", writing_habits.QUESTION_MARKS: "question marks?",
    COMMAS: "commas?", writing_habits.DASHES: "dash(?:es)?", writing_habits.COLONS: "(?:semi-?)?colons?",
    writing_habits.TRAILING_DOTS: "(?:trailing dots?|ellips[ei]s)", writing_habits.BRACKETS: "(?:brackets?|parenthes[ei]s)",
    writing_habits.EMOJI: "emojis?"}.items()}

A_REMINDER_TOO = ("There's a reminder in that message as well, so I've done neither yet. If you want the reminder, send it in a message of its "
                  "own. If it belongs to your writing, take that line out and ask me again.")
KEPT_WITH_A_REMINDER = "(asked about my writing voice in a message with a reminder in it)"
NOT_HERE = ("Your writing voice only works in an ordinary chat of your own: a private chat, a test, a shared chat or someone "
            "else's words never add to it or show it. Nothing was kept.")
NONE_YET = "I don't have your writing voice yet. "
HOW_TO_GIVE = (f"Say \"learn my writing voice from this:\" and paste at least {FEWEST_WORDS_TO_LEARN} words you wrote yourself, attach files "
               "with your own writing to that message, or say \"learn my writing voice from my sent emails\". I keep figures and "
               "short word lists only, never your sentences.")
TOO_FEW = (f"That has {{count}} words of your own writing, and I need at least {FEWEST_WORDS_TO_LEARN} to say anything fair about how you write. "
           "Nothing was kept. Give me more in one go, pasted or as files.")
NOT_ENGLISH = "I can only work out a writing voice from English text so far. Nothing was kept."
LEFT_OUT = " I left out parts that looked like other people's words (quoted replies, forwarded mail or signatures)."
LEARNED = ("Done: I've worked out how you write from {count} of your own words. I keep figures and short word lists, no sentences.{left_out}"
           "\n\n{profile}\n\nI'll check what I write in your name against it. Say \"correct my writing voice: I never write furthermore\", "
           "\"turn off my writing voice\" or \"delete my writing voice\" any time.")
SHOWN = "This is your writing voice, worked out from {count} of your own words:\n\n{profile}\n\n{state}"
IS_ON = "It's on: I check what I write in your name against it."
IS_OFF = "It's switched off, so I don't use it. Say \"turn on my writing voice\" to use it again."
TURNED_ON = "Your writing voice is on: I'll check what I write in your name against it."
TURNED_OFF = "Your writing voice is off. I still have it; say \"delete my writing voice\" to remove it."
DELETED = ("Deleted: your writing voice is off, and every figure and word list of it is gone. (Backups made earlier keep their copy until "
           "they are replaced.)")
MARKS_STILL_HERE = ("The marks that tell emails I wrote for you from your own couldn't be removed just now, so they are still here. Say "
                    "\"delete my writing voice\" again in a minute or two.")
DELETE_QUESTION = ("Delete what I learned about how you write? That turns your writing voice off and removes its figures and word lists, "
                   "and the older notes from \"learn how I write\". This can't be undone. (yes or no)")
VOICE_DELETE_QUESTION = ("Delete what I learned about how you write? That turns your writing voice off and removes its figures and word "
                         "lists. This can't be undone. (yes or no)")
DELETED_MEANWHILE = "You deleted your writing voice while I was still reading, so nothing was kept."
WHOSE_WORDS = ("I only learn from what you wrote yourself, and that sounds like someone else's writing. Nothing was kept. If you did write it, say "
               "\"learn my writing voice from this:\" and paste it, or attach it as a file.")
OLDER_NOTES_QUESTION = ("The older notes from \"learn how I write\" are separate and still here: a short description of how you write and a few "
                        "of your messages and posts as examples. Shall I delete those too? (yes or no)")
NO_OLDER_NOTES = ("The older notes from \"learn how I write\" are separate, and there are none. I won't make any by myself; say \"learn how I "
                  "write\" if you want them.")
OLDER_NOTES_DELETED = ("Deleted: the older notes from \"learn how I write\" are gone too. I won't make new ones by myself; say \"learn how I "
                       "write\" if you want them again. (Backups made earlier keep their copy until they are replaced.)")
OLDER_NOTES_BUSY = ("I'm making the older notes from \"learn how I write\" anew right now, so they are still here. Say \"delete my writing voice\" "
                    "again in a minute or two.")
OLDER_NOTES_STILL_HERE = ("The older notes from \"learn how I write\" couldn't be deleted just now, so they are still here. Say \"delete my writing "
                          "voice\" again in a minute or two.")
NOT_LEARNED = "This text was not learned: your writing voice is the same as before."
NOTHING_TO_DELETE = "There's no writing voice to delete."
CORRECTED = "Changed. Your writing voice now says:\n\n{profile}"
WHAT_TO_CORRECT = ("Tell me one thing at a time, such as \"correct my writing voice: I never write furthermore\", \"... I hardly ever use "
                   "exclamation marks\", \"... I use a lot of commas\", \"... my sentences are about 12 words\", \"... I start with Hi\" or "
                   "\"... I sign off with Cheers\". Nothing was changed.")
MAIL_QUESTION = (f"I can read your last {SENT_MAILS_READ} sent emails to work out how you write. I'd use only what you wrote yourself, never "
                 "emails I wrote for you, quoted replies or forwarded parts, and keep only figures and short word lists. Shall I read them? (yes or no)")
MAIL_NOT_SET_UP = ("I can't read your sent emails: that needs the optional mailbox settings (bin/set-mail). Paste some of your writing "
                   "or attach files instead.")
MAIL_FAILED = "I couldn't read your sent emails just now ({reason}). Nothing was kept."
UNREADABLE = "I couldn't read {names} as text, so nothing from there was used. "
NO_TEXT = "Give me the text too: paste it after \"does this sound like me?\"."
TOO_SHORT = f"That's too short to compare fairly: I need at least {writing_habits.FEWEST_WORDS_TO_COMPARE} words of English."
DIFFERS = "Compared with how you usually write:\n\n{differences}\n\nThis only compares habits, so it says nothing about who wrote it."
FAR = "Not much. "
CLOSE = "Yes, it's close to how you usually write. "
NOTHING_STANDS_OUT = "None of the habits I look at stands out. This only compares habits, so it says nothing about who wrote it."
KEPT_REPLY = "(answered about your writing voice; the details aren't kept in the chat history)"
_lock = threading.RLock()


@dataclass
class Deletions:
    count: int = 0


_deletions = Deletions()


class CantReadMail(Exception):
    pass


class Reply(NamedTuple):
    text: str
    kept_request: str


def voice_file() -> Path:
    return tryout_places.place(Path(os.environ.get(FILE_SETTING) or LIVE_FILE))


def is_profile(found) -> bool:
    if not isinstance(found, dict) or not isinstance(found.get("words"), int) or not isinstance(found.get("never"), list):
        return False
    counts = [found.get(name) for name in COUNT_FIELDS]
    habits, chosen = found.get("habits"), found.get("set")
    return (isinstance(habits, dict) and all(habit in writing_habits.HABITS and isinstance(values, list) and len(values) == 3
                                             for habit, values in habits.items())
            and isinstance(chosen, dict) and all(isinstance(value, (int, float)) for value in chosen.values())
            and all(isinstance(count, dict) and all(isinstance(value, int) for value in count.values()) for count in counts))


def load() -> dict | None:
    if turn_limits.test_mark():
        return None
    try:
        found = json.loads(voice_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if is_profile(found) else None


def save(profile: dict) -> None:
    memory_versions.write_privately(voice_file(), json.dumps({**profile, "updated": time.time()}, ensure_ascii=False))
    log.info("the writing voice was changed")


def delete() -> bool:
    path = voice_file()
    with _lock:
        _deletions.count += 1
        was_there = path.exists()
        for left in [path, *path.parent.glob(f".{path.name}.*.tmp")]:
            left.unlink(missing_ok=True)
    log.info("the writing voice was deleted")
    return was_there


def is_allowed_here(config: dict) -> bool:
    return not (turn_limits.is_private() or turn_limits.test_mark() or person_memory.is_shared(config)
                or person_memory.passes_on_words(config))


def for_drafts(config: dict, typed: list[str], messages: list) -> voice_check.Checker | None:
    if not is_allowed_here(config) or voice_check.says_how_it_should_sound(typed):
        return None
    profile = load()
    if profile is None or not profile.get("on", True) or crisis.keep_it_gentle(messages) or crisis.keep_it_gentle(config=config):
        return None
    return voice_check.Checker(profile, str(config.get("model") or ""), config.get("keep_alive"),
                               seen=(*typed, *voice_check.shown_in_the_chat(messages)))


def text_asked_about(said: str) -> str | None:
    if asked := ASK_FIRST.fullmatch(said):
        return (asked["text"] or "").strip()
    text, _, question = said.rpartition("\n")
    return text.strip() if text and ASK_FIRST.fullmatch(question.strip()) else None


def is_short(pattern: re.Pattern, said: str) -> re.Match | None:
    return pattern.fullmatch(said) if len(said) <= LONGEST_REQUEST else None


def learns_plainly(said: str) -> re.Match | None:
    return LEARN_WITH_TEXT.fullmatch(said) or is_short(LEARN_PLAINLY, said)


def forget_request(said: str) -> re.Match | None:
    if len(said) > LONGEST_REQUEST:
        return None
    clauses = [clause.strip() for clause in CLAUSE_BREAK.split(said) if clause.strip()]
    requests = [found for found in map(FORGET.fullmatch, clauses) if found]
    asides_only = all(FORGET.fullmatch(clause) or len(clause.split()) <= MOST_ASIDE_WORDS for clause in clauses)
    return requests[0] if requests and asides_only else None


def is_request(said: str) -> bool:
    said = (said or "").strip()
    return any(is_short(pattern, said) for pattern in SHORT_REQUESTS) or any(pattern.fullmatch(said) for pattern in REQUESTS_WITH_TEXT) \
        or forget_request(said) is not None or text_asked_about(said) is not None


def described(profile: dict) -> str:
    return "\n".join(f"- {line}" for line in writing_differences.in_words(profile))


def merged(texts: list[str], name: str) -> OwnWords:
    given = [own_writing.own_words(text[:writing_habits.MOST_CHARS_READ], name) for text in texts]
    return OwnWords([letter for one in given for letter in one.letters], any(one.left_something_out for one in given))


def learned_from(texts: list[str], name: str, deletions_before: int) -> str:
    given = merged(texts, name)
    with _lock:
        if _deletions.count != deletions_before:
            return DELETED_MEANWHILE
        earlier = load()
        count = given.words() + (earlier["words"] if earlier else 0)
        if count < FEWEST_WORDS_TO_LEARN or not given.words():
            return TOO_FEW.format(count=given.words()) + (LEFT_OUT if given.left_something_out else "")
        if not writing_habits.is_english_reading(writing_habits.read(given)):
            return NOT_ENGLISH
        profile = writing_habits.added(earlier, given)
        save(profile)
    state = "" if profile.get("on", True) else f"\n\n{IS_OFF}"
    return LEARNED.format(count=profile["words"], left_out=LEFT_OUT if given.left_something_out else "", profile=described(profile)) + state


def learned_from_mail(name: str, read_sent_mail) -> str:
    deletions_before = _deletions.count
    try:
        texts = read_sent_mail()
    except CantReadMail as error:
        return str(error)
    return learned_from(texts, name, deletions_before)


def learned_from_this(found: re.Match, name: str, read_files) -> str:
    deletions_before, pasted = _deletions.count, found["text"] or ""
    if not OWN_SOURCE.fullmatch(found.groupdict().get("source") or ""):
        return WHOSE_WORDS
    texts, unreadable = read_files()
    texts = [*texts, *([pasted] if pasted.strip() else [])]
    note = UNREADABLE.format(names=", ".join(unreadable)) if unreadable else ""
    return note + (learned_from(texts, name, deletions_before) if texts else HOW_TO_GIVE)


def shown() -> str:
    profile = load()
    if profile is None:
        return NONE_YET + HOW_TO_GIVE
    return SHOWN.format(count=profile["words"], profile=described(profile), state=IS_ON if profile.get("on", True) else IS_OFF)


def switched(is_on: bool) -> str:
    with _lock:
        profile = load()
        if profile is None:
            return NONE_YET + HOW_TO_GIVE
        save({**profile, "on": is_on})
    return TURNED_ON if is_on else TURNED_OFF


def bare_phrase(text: str) -> str:
    return " ".join(text.strip(" \t.,!?:;\"'\u201c\u201d\u2018\u2019").lower().split())


def with_phrase(profile: dict, field: str, phrases: tuple, said: str) -> dict | None:
    phrase = bare_phrase(said)
    return {**profile, field: {phrase: 1}} if phrase in phrases else None


def with_word(profile: dict, said: str, is_never: bool) -> dict | None:
    word = bare_phrase(said)
    if len(word) > MOST_PHRASE_CHARS or not writing_differences.is_one_word(word):
        return None
    others = [earlier for earlier in profile["never"] if earlier != word]
    if is_never:
        return {**profile, "never": [*others, word][-MOST_NEVER_WORDS:]}
    watched = {**profile["watched"], word: 1} if word in writing_habits.WATCHED_WORDS else profile["watched"]
    return {**profile, "never": others, "watched": watched}


def with_habit(profile: dict, said: str) -> dict | None:
    is_rare = RARE.search(said) is not None
    is_never = NEVER.search(said) is not None and not is_rare
    if length := LENGTH.search(said):
        words = int(length["words"])
        return {**profile, "set": {**profile["set"], SENTENCE_LENGTH: math.log(words)}} if 0 < words <= LONGEST_SENTENCE else None
    if CONTRACTION_WORDS.search(said):
        return {**profile, "set": {**profile["set"], CONTRACTIONS: 0.0 if is_never or is_rare else 1.0}}
    habit = next((habit for habit, words in HABIT_WORDS.items() if words.search(said)), None)
    if habit is None:
        return None
    level = 0.0 if is_never else RARELY if is_rare else OFTEN_COMMAS if habit == COMMAS else OFTEN
    return {**profile, "set": {**profile["set"], habit: level}}


def with_correction(profile: dict, said: str) -> dict | None:
    said = said.strip()
    if opens := OPENS_WITH.match(said):
        return with_phrase(profile, "openings", own_writing.GREETINGS, opens["phrase"])
    if closes := CLOSES_WITH.match(said):
        return with_phrase(profile, "closings", own_writing.SIGN_OFFS, closes["phrase"])
    if (changed := with_habit(profile, said)) is not None:
        return changed
    if never := NEVER_WORD.match(said):
        return with_word(profile, never["word"], True)
    uses = DO_USE_WORD.match(said)
    return with_word(profile, uses["word"], False) if uses else None


def corrected(said: str) -> str:
    with _lock:
        profile = load()
        if profile is None:
            return NONE_YET + HOW_TO_GIVE
        changed = with_correction(profile, said)
        if changed is None:
            return WHAT_TO_CORRECT
        save(changed)
    return CORRECTED.format(profile=described(changed))


def sounds_like_them(text: str) -> str:
    profile = load()
    if profile is None:
        return NONE_YET + HOW_TO_GIVE
    if not profile.get("on", True):
        return IS_OFF
    if not text.strip():
        return NO_TEXT
    compared = voice_check.compared(profile, text)
    if compared is None:
        return TOO_SHORT
    opening = FAR if compared.is_far_off() else CLOSE
    if not compared.differences:
        return opening + NOTHING_STANDS_OUT
    return opening + DIFFERS.format(differences="\n".join(f"- {found.words}" for found in compared.differences))


def is_a_yes_to_reading_mail(said: str, messages: list) -> bool:
    return reply_just_before(messages).strip() == MAIL_QUESTION and policy.is_plain_approval(said)


def is_a_yes_to_deleting_older_notes(said: str, messages: list) -> bool:
    return reply_just_before(messages).strip().endswith(OLDER_NOTES_QUESTION) and policy.is_plain_approval(said)


def is_a_yes_to(question: str, said: str, messages: list) -> bool:
    return reply_just_before(messages).strip() == question and policy.is_plain_approval(said)


def is_a_yes_to_deleting(said: str, messages: list) -> bool:
    return is_a_yes_to(DELETE_QUESTION, said, messages)


def is_a_yes_to_deleting_the_voice(said: str, messages: list) -> bool:
    return is_a_yes_to(VOICE_DELETE_QUESTION, said, messages)


def reply_just_before(messages: list) -> str:
    before = messages[-2] if len(messages) >= 2 else {}
    return message_text(before) if before.get("role") == "assistant" else ""


def last_reply(messages: list) -> str:
    return next((message_text(message) for message in reversed(messages[:-1]) if message.get("role") == "assistant"), "")


def older_notes_deleted() -> str:
    had_notes = style.has_notes()
    try:
        is_deleted = style.delete_notes()
    except OSError as error:
        log.warning("the older notes couldn't be deleted: %s", type(error).__name__)
        return OLDER_NOTES_STILL_HERE
    if not is_deleted:
        return OLDER_NOTES_BUSY
    return OLDER_NOTES_DELETED if had_notes else NO_OLDER_NOTES


def marks_deleted(forget_marks) -> str:
    try:
        forget_marks()
    except OSError as error:
        log.warning("the marks of texts written for the user couldn't be removed: %s", type(error).__name__)
        return MARKS_STILL_HERE
    return ""


def deleted(forget_marks, with_older_notes: bool) -> str:
    was_there = delete()
    notes = older_notes_deleted() if with_older_notes or not style.has_notes() else OLDER_NOTES_QUESTION
    if not was_there and notes == NO_OLDER_NOTES:
        notes = ""
    return "\n\n".join(part for part in (DELETED if was_there else NOTHING_TO_DELETE, marks_deleted(forget_marks), notes) if part)


def is_anything_kept() -> bool:
    return load() is not None or style.has_notes()


def not_learned_note(said: str) -> str:
    said = (said or "").strip()
    return f"\n\n{NOT_LEARNED}" if LEARN_FROM_THIS.fullmatch(said) or learns_plainly(said) else ""


def answer(said: str, messages: list, name: str, read_files, read_sent_mail, forget_marks) -> tuple[str, str] | None:
    if is_a_yes_to_reading_mail(said, messages):
        return learned_from_mail(name, read_sent_mail), said
    if is_a_yes_to_deleting_older_notes(said, messages):
        return "\n\n".join(part for part in (older_notes_deleted(), marks_deleted(forget_marks)) if part), said
    if is_a_yes_to_deleting(said, messages) or is_a_yes_to_deleting_the_voice(said, messages):
        return deleted(forget_marks, with_older_notes=is_a_yes_to_deleting(said, messages)), said
    if is_short(LEARN_FROM_MAIL, said):
        return MAIL_QUESTION, said
    if learn := LEARN_FROM_THIS.fullmatch(said) or learns_plainly(said):
        return learned_from_this(learn, name, read_files), "learn my writing voice from what I gave you"
    if is_short(SHOW, said):
        return shown(), said
    if delete_request := forget_request(said):
        return (DELETE_QUESTION if delete_request["the_way_i_write"] is not None else VOICE_DELETE_QUESTION), said
    if is_short(TURN_ON, said) or is_short(TURN_OFF, said):
        return switched(is_short(TURN_ON, said) is not None), said
    if correction := CORRECT.fullmatch(said):
        return corrected(correction["rest"]), "correct my writing voice"
    if (text := text_asked_about(said)) is not None:
        text = text or "\n\n".join(read_files()[0]) or voice_check.draft_in(last_reply(messages))
        return sounds_like_them(text), "does this sound like me?"
    return (DELETE_QUESTION, said) if is_short(MAY_MEAN_DELETE, said) and is_anything_kept() else None


def reply_to(said: str, messages: list, config: dict, read_files, read_sent_mail, forget_marks) -> Reply | None:
    said = (said or "").strip()
    questions = (is_a_yes_to_reading_mail, is_a_yes_to_deleting_older_notes, is_a_yes_to_deleting, is_a_yes_to_deleting_the_voice)
    is_a_yes = any(is_agreed(said, messages) for is_agreed in questions)
    if not is_a_yes and not is_request(said):
        return None
    if not is_allowed_here(config):
        return Reply(NOT_HERE, "(asked about my writing voice)")
    try:
        found = answer(said, messages, str(config.get("user_name") or ""), read_files, read_sent_mail, forget_marks)
    except OSError as error:
        log.warning("the writing voice couldn't be read or written: %s", type(error).__name__)
        return Reply("I couldn't change or read your writing voice just now: its file can't be reached. Nothing was changed.", said)
    return Reply(*found) if found else None
