import re
from datetime import datetime, timedelta

import content_rules
import hard_times
import mood_notes
import person_memory

from archive import archive_records
from quick import refers_back
from reply_rules import ON_A_PHONE_CALL, VOICE_MODE

MOOD_HOURS = 3
EASING = r"(?:so|really|very|pretty|a bit|quite|super|completely|totally|just|too|absolutely|kind of|kinda)"
LOW_MOODS = (r"tired|exhausted|knackered|shattered|stressed(?: out)?|burnt out|burned out|overwhelmed|anxious|worn out|"
             r"drained|sleepy|wiped out|frazzled|done in|fried|run down")
HARD_DAYS = r"long|rough|hard|stressful|awful|horrible|tough"
GOOD_MOODS = r"fine|ok|okay|good|great"
SAID_TIRED_OR_STRESSED = re.compile(
    rf"\b(?:I(?:['’]m| am| feel|['’]ve been| have been| get)|im|ive been)\s+(?:{EASING}\s+)*"
    rf"(?:{LOW_MOODS})\b(?!\s+of\b)|"
    rf"^\W*(?:{EASING}\s+)*(?:{LOW_MOODS})\W*$|"
    rf"\b(?:I(?:['’]ve)? had|it['’]?s been|been) (?:such )?an? (?:{HARD_DAYS}) "
    r"(?:day|week|night)\b", re.IGNORECASE)
QUOTED_TEXT = re.compile(r"[\"\u201c][^\"\u201d]*[\"\u201d]|(?<![A-Za-z])['\u2018][^'\u2019]*['\u2019](?![A-Za-z])")
NOT_ABOUT_NOW = re.compile(r"\b(?:said|says|tells|translate\w*|story|poem|quote|character|yesterday|last (?:night|week)|"
                           r"earlier|but (?:I['’]m |im )?(?:fine|ok|okay|good|better))\b", re.IGNORECASE)
I_AM = r"(?:I['’]m|im|I am|I feel|feeling)"
MOOD_CLEARED = re.compile(r"\b(?:no longer|not)\s+(?:{easing}\s+)*(?:{moods})(?:\s+any ?more)?\b|"
                          r"\b{i_am}\s+(?:much\s+|a lot\s+|a bit\s+)?(?:better|rested|calmer|relaxed)\b|"
                          r"^\W*{i_am}\s+(?:{good})(?:\s+now)?\W*$|"
                          r"\b{i_am}\s+(?:{good})\s+now\b".format(easing=EASING, moods=LOW_MOODS, good=GOOD_MOODS, i_am=I_AM),
                          re.IGNORECASE)
TURNS_DOWN_AN_OFFER = re.compile(r"^\W*(?:no|nah|nope)\b[\s,]*(?:thanks?|thank you)?[\s,]*(?:I['’]m|im)\s+"
                                 r"(?:fine|ok|okay|good)\b", re.IGNORECASE)
LOW = "low"
LIFTED = "lifted"
SENTENCE = re.compile(r"[^.!?\n,;]+[.!?]?")
LONG_GAP_HOURS = 6
NOT_TALK = ("[background task", "[daily briefing")
LONG_GAP_NOTE = ("(It's been a long time since you last talked, so don't bring up earlier topics yourself unless they "
                 "do.)")
CONTINUES = re.compile(r"^\W*(?:(?:can|could) you\s+|please\s+)?(?:make|shorten|lengthen|rewrite|redo|reword|tweak|fix|"
                       r"change|edit|add|remove|cut|expand|translate|summari[sz]e)\b[^.?!]{0,60}\b(?:it|that|this|them|those|one)\b|"
                       r"^\W*(?:continue|carry on|go on|keep going|more|again|and|also|what about|how about)\b", re.IGNORECASE)
TYPING_CLIENTS = frozenset({"phone", "android", "ios"})
SPEAKING_CLIENTS = frozenset({"voice"})
SPOKEN_MARKS = (VOICE_MODE, ON_A_PHONE_CALL)
TYPED_NOTE = ("(Typed chat on their phone: for everyday chat, reply like a friendly text, short and casual. Essays, code "
              "and plans keep their full form.)")
LEAD_SENTENCES = 12
SPOKEN_NOTE = ("(Spoken reply: talk the way you would out loud. No lists or symbols: say \"degrees\", \"percent\" and "
               "\"and\" instead of \u00b0, % and &. Give the answer itself first, in one short sentence. Then add at most three "
               "short sentences, one idea in each. Anything more worth knowing goes after those: after about "
               f"{LEAD_SENTENCES} sentences the reading stops and the rest is offered, so don't ask whether to go on.)")
MOOD_NOTE = ("(They said they're tired or stressed: for now keep answers short, warm and gentle, without extra detail they "
             "didn't ask for. Essays, code and plans keep their full form.)")


def own_mood_sentences(text: str) -> list[str]:
    plain = QUOTED_TEXT.sub(" ", text or "")
    return [sentence for sentence in SENTENCE.findall(plain)
            if not sentence.rstrip().endswith("?") and not NOT_ABOUT_NOW.search(sentence)]


def says_tired_or_stressed(text: str) -> bool:
    return any(SAID_TIRED_OR_STRESSED.search(sentence) for sentence in own_mood_sentences(text))


def mood_of(sentence: str) -> str | None:
    if MOOD_CLEARED.search(sentence):
        return LIFTED
    return LOW if SAID_TIRED_OR_STRESSED.search(sentence) else None


def latest_mood(text: str) -> str | None:
    moods = [mood for sentence in own_mood_sentences(text) if (mood := mood_of(sentence))]
    if TURNS_DOWN_AN_OFFER.search(text or ""):
        moods = [mood for mood in moods if mood != LIFTED]
    return moods[-1] if moods else None


def continues_the_thread(request: str, earlier_replies: bool) -> bool:
    return earlier_replies or refers_back(request) or bool(CONTINUES.search(request or ""))


def recent_records(config: dict, now: datetime, hours: float) -> list[dict]:
    if not config.get("conversations_dir"):
        return []
    cutoff = now - timedelta(hours=hours)
    records = []
    for record in archive_records(config):
        try:
            said_at = datetime.fromisoformat(record["time"])
        except ValueError:
            continue
        if said_at < cutoff:
            break
        records.append(record)
    return records


def recent_user_texts(config: dict, now: datetime, hours: float) -> list[str]:
    return [record["user"] for record in recent_records(config, now, hours)]


def last_talked_at(config: dict) -> datetime | None:
    if not config.get("conversations_dir"):
        return None
    for record in archive_records(config):
        if record["user"].startswith(NOT_TALK):
            continue
        try:
            return datetime.fromisoformat(record["time"])
        except ValueError:
            continue
    return None


def long_gap_note(config: dict, now: datetime, continues: bool = False) -> str:
    if continues:
        return ""
    last = last_talked_at(config)
    return LONG_GAP_NOTE if last and now - last >= timedelta(hours=LONG_GAP_HOURS) else ""


def mood_note(config: dict, user_texts: list[str], now: datetime) -> str:
    for text in [*reversed(user_texts), *recent_user_texts(config, now, MOOD_HOURS)]:
        mood = latest_mood(text)
        if mood == LIFTED:
            return ""
        if mood == LOW:
            return MOOD_NOTE
    return kept_mood_note(config, user_texts, now)


def kept_mood_note(config: dict, user_texts: list[str], now: datetime) -> str:
    leaves_home = content_rules.is_remote(config.get("model", ""))
    if leaves_home or person_memory.passes_on_words(config) or any(map(hard_times.sounds_like_danger, user_texts)):
        return ""
    return mood_notes.gentle_note(now)


def is_spoken(client: str, client_system: str) -> bool:
    return client in SPEAKING_CLIENTS or any(mark in (client_system or "") for mark in SPOKEN_MARKS)


def channel_note(client: str, client_system: str, is_read_aloud: bool = False) -> str:
    if is_read_aloud or is_spoken(client, client_system):
        return SPOKEN_NOTE
    return TYPED_NOTE if client in TYPING_CLIENTS else ""


def manner_notes(config: dict, user_texts: list[str], client: str = "", client_system: str = "",
                 now: datetime | None = None, continues: bool = False, long_form: bool = False, is_read_aloud: bool = False) -> str:
    now = now or datetime.now()
    reads_the_archive = "own_memories" not in config
    notes = [channel_note(client, client_system, is_read_aloud)]
    if reads_the_archive:
        notes += [long_gap_note(config, now, continues), "" if long_form else mood_note(config, user_texts, now)]
    notes = [note for note in notes if note]
    return "".join(f"\n\n{note}" for note in notes)
