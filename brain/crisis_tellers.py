import re
from typing import Callable

from crisis_vocabulary import RELATION

OWNER, SOMEBODY_ELSE, NOBODY = "owner", "somebody else", "nobody"

TOLD = frozenset(
    "said told texted wrote written messaged replied answered shouted whispered yelled screamed cried sobbed muttered mumbled admitted confessed explained mentioned typed posted sent "
    "blurted announced repeated added asked emailed rang phoned begged warned insisted croaked stammered thought wailed put left tweeted".split())
TELLS = frozenset("says tells writes texts replies answers shouts whispers yells screams cries mutters admits explains thinks asks sings insists adds".split())
TELLING = frozenset(
    "saying telling texting writing messaging replying answering shouting whispering yelling screaming crying sobbing muttering mumbling admitting confessing explaining typing posting "
    "sending repeating adding asking emailing begging warning thinking insisting wailing singing".split())
TELL = frozenset("say tell write reply answer shout whisper yell scream admit confess explain mention repeat type".split())
TELL_OR_A_NOUN = frozenset("text message post email".split())
BEFORE_A_VERB = frozenset("i ill id to will would can could should must might just did didnt".split())
SPOKEN_AFTER_ITS_VERB = frozenset("said says whispered whispers shouted shouts muttered mutters replied replies screamed yelled".split())
DONE_TO_SOMEBODY = frozenset("told asked texted messaged sent emailed warned".split())
PASSIVE = frozenset("was were been being am im got get".split())

OWNERS = frozenset("i im ive id ill we weve myself".split())
THIRD_PERSONS = frozenset("he she they hes shes theyre theyve hed shed theyd hell shell theyll who whos".split())
OBJECTS = frozenset("him her them me us".split())
JOINS = frozenset(
    ", : ( ) and but then so or to because cos after before while by without of about for up down out off back home there here upstairs downstairs when until".split())
PARTS_THE_CLAUSE = frozenset(", and but then so".split())
UNDER_ANOTHER_CLAUSE = frozenset("when until till once after before while as because cos since if that how what where why who whos".split())
PASSED_OVER = frozenset(
    "just also always then once never even still now already only finally again later often sometimes soon almost nearly straight keep keeps kept start started stop stopped cant couldnt "
    "have has had having did didnt do dont will would wouldnt can could should must might may is are was were am been being be going gonna gotta wanna want wanted need needed try tried "
    "managed today tonight yesterday tomorrow morning afternoon evening night last this eventually sort kind all both literally very really quite please honestly drunk alone tired scared upset sad awake help hi hey".split())
PLACES_AND_WAYS = frozenset("in on at through with from between over under after before during".split())
DETERMINERS = frozenset("my the a an his her their our this that some".split())
REACHED_OUT = frozenset("rang ring called phoned texted messaged emailed facetimed told".split())
PERCEIVES = frozenset("heard hear hearing saw see seeing read reading watched watching listened listening found caught made let remember imagine imagined love like hate know".split())
WORKS = frozenset("song film movie book novel play poem lyric lyrics track album quote line title phrase episode story essay game show scene".split())
CHANGES = frozenset("was were is are has had keeps kept rang came went ran got began said told wrote says tells sat stood fell woke broke felt called".split())
NOT_A_SUBJECT = OWNERS | OBJECTS | JOINS | PASSED_OVER | CHANGES | TOLD | TELLS | TELLING | TELL | PLACES_AND_WAYS | UNDER_ANOTHER_CLAUSE | THIRD_PERSONS | {"it", "there", "you"}
ASKED_TO_SEND = frozenset("message text email send call ring ask".split())
MOST_WORDS_IN_A_NAME = 4

WORD_OR_MARK = re.compile(r"[a-z0-9&]+|[,:()]")
EARLIER_QUOTE = re.compile(r'"[^"]*"')
SOMEBODY_IN_A_STORY = frozenset("character hero heroine villain narrator singer king queen actor actress".split())
A_PERSON = re.compile(RELATION + r"|doctor|nurse|teacher|gp|man|woman|girl|boy|guy|lady|" + "|".join(sorted(SOMEBODY_IN_A_STORY)))
MY_MESSAGE = r"\bmy (?:\w+ )?(?:words|text|message|reply|answer|note|letter|e ?mail|voicemail|post|status|diary|journal)"
READS = r"(?:was|were|is|said|says|read|reads|saying)"
MY_MIND = r"\b(?:my (?:head|brain|mind|heart|thoughts)|part of me|voices? in my (?:head|mind))"
MY_OWN_MESSAGE = re.compile(
    MY_MESSAGE + r"(?: (?:to|for) (?:\w+ ){1,3}?| )?(?:just |only )?" + READS + r"[ :,]*$|" + MY_MIND + r" (?:\w+ ){0,2}?(?:" + READS + r"|say|tells?|telling|told)(?: me)?[ :,]*$|"
    r"\bi (?:\w+ )?(?:sent|wrote|left|texted|posted|typed) [^\"]{1,60}? (?:that|which) (?:said|says|read|reads)[ :,]*$")
MY_OWN_MESSAGE_AFTER = re.compile(r"^[ ,]*(?:(?:those|these|that) )?(?:was|were|is) " + MY_MESSAGE)
A_MESSAGE = r"(?:text|message|letter|note|e ?mail|voicemail|card|post)"
A_MESSAGE_RECEIVED = re.compile(
    r"\b(?:(?:got|get|received|opened|read|saw|found) (?:(?!(?:to|and)\b)\w+ ){1,3}?" + A_MESSAGE + r"|" + A_MESSAGE + r" from (?!me\b)\w+)\b(?:(?! (?:i|and) )[^\",])*$")


class Tracing[Judged]:
    def __init__(self, is_on: bool = False, same_either_way: dict[tuple[str, ...], Judged] | None = None, counts_reported_words: bool = True, counts_quotes_alone: bool = True):
        self.is_on, self.was_asked_for, self.counts_reported_words, self.counts_quotes_alone = is_on, False, counts_reported_words, counts_quotes_alone
        self.same_either_way = {} if same_either_way is None else same_either_way

    def is_wanted_here(self) -> bool:
        self.was_asked_for = True
        return self.is_on

    def judged_once(self, words: tuple[str, ...], judge: Callable[[], Judged]) -> Judged:
        if words in self.same_either_way:
            return self.same_either_way[words]
        was_asked_before, self.was_asked_for = self.was_asked_for, False
        judged = judge()
        if not self.was_asked_for:
            self.same_either_way[words] = judged
        self.was_asked_for = self.was_asked_for or was_asked_before
        return judged


def is_past_or_present(word: str) -> bool:
    return word in TOLD or word in TELLS


def tells_at(words: list[str], at: int) -> bool:
    word, previous = words[at], words[at - 1] if at else ""
    if word == "like":
        return previous in PASSIVE or previous in {"hes", "shes", "theyre", "is"}
    if word in TELL_OR_A_NOUN:
        return previous in BEFORE_A_VERB
    return is_past_or_present(word) or word in TELLING or word in TELL


def is_passed_over(word: str) -> bool:
    return word in PASSED_OVER or (word.endswith("ly") and word not in {"family"}) or word in TELLING


def name_before(words: list[str], end: int) -> list[str]:
    start = end
    while start and end - start < MOST_WORDS_IN_A_NAME and words[start - 1] not in NOT_A_SUBJECT:
        start -= 1
    return words[start:end]


def is_somebody_acting(words: list[str], at: int, is_owner_named: bool) -> bool:
    if words[at] not in CHANGES and words[at] not in TELLS and not words[at].endswith("ed"):
        return False
    name = name_before(words, at)
    if not name:
        return False
    is_a_person = A_PERSON.fullmatch(name[-1]) is not None
    return is_a_person or not (is_owner_named or name[0] == "my")


def subject_of_the_sentence(words: list[str]) -> str:
    subject, is_owner_named = NOBODY, False
    for at, word in enumerate(words):
        if word in OWNERS:
            subject, is_owner_named = OWNER, True
        elif word in THIRD_PERSONS or is_somebody_acting(words, at, is_owner_named):
            start = at if word in THIRD_PERSONS else at - len(name_before(words, at))
            is_only_mentioned = is_owner_named and (word == "who" or (start > 0 and words[start - 1] in UNDER_ANOTHER_CLAUSE))
            subject = subject if is_only_mentioned else SOMEBODY_ELSE
    return subject


def is_heard_or_seen(words: list[str]) -> bool:
    perceived = [at for at, word in enumerate(words) if word in PERCEIVES]
    return bool(perceived) and (PARTS_THE_CLAUSE | OWNERS).isdisjoint(words[perceived[-1]:])


def without_the_place(words: list[str]) -> list[str]:
    start = len(words) - 1
    if start > 0 and words[start - 1] in DETERMINERS:
        start -= 1
    return words[:start - 1] if start > 0 and words[start - 1] in PLACES_AND_WAYS else words


def was_just_reached(words: list[str]) -> bool:
    start = len(words) - 1
    if start and words[start - 1] in DETERMINERS:
        start -= 1
    return start > 1 and words[start - 1] in REACHED_OUT and words[start - 2] in OWNERS | PASSED_OVER | PARTS_THE_CLAUSE


def is_one_of_two_acts(words: list[str]) -> bool:
    return len(words) > 1 and words[-1] == "and" and words[-2].endswith("ing")


def up_to_the_teller(words: list[str], verb: str) -> list[str]:
    left = words
    while left:
        if is_passed_over(left[-1]) or (verb in TELLING and is_one_of_two_acts(left)):
            left = left[:-1]
        elif (shorter := without_the_place(left)) is not left:
            left = shorter
        else:
            break
    return left


def is_named_as_the_teller(words: list[str]) -> bool:
    name = name_before(words, len(words))
    if not name or name[0] in ASKED_TO_SEND:
        return False
    word_before = words[-len(name) - 1] if len(name) < len(words) else ","
    if word_before == "to":
        return False
    if name[-1] in WORKS or A_PERSON.fullmatch(name[-1]):
        return True
    is_at_the_start = name[0] == "that" or word_before in JOINS | UNDER_ANOTHER_CLAUSE
    return is_at_the_start and not name[-1].endswith(("ed", "ing"))


def who_carries_on(words: list[str], verb: str) -> str:
    subject = subject_of_the_sentence(words)
    if subject == SOMEBODY_ELSE:
        return SOMEBODY_ELSE if words[-1] == "and" or verb in TELLING else OWNER
    return NOBODY if subject == NOBODY and verb in TELL | TELLS else OWNER


def who_tells(words: list[str], verb: str) -> str:
    leading = up_to_the_teller(words, verb)
    if verb in DONE_TO_SOMEBODY and not PASSIVE.isdisjoint(words[len(leading):]):
        return NOBODY
    nearest = leading[-1] if leading else ","
    if nearest in OWNERS:
        return OWNER
    if nearest in THIRD_PERSONS:
        return SOMEBODY_ELSE
    if nearest == "you":
        return NOBODY
    if nearest == "me" and (verb in TELL or is_heard_or_seen(leading)):
        return OWNER
    if nearest not in JOINS and not (nearest in OBJECTS and is_past_or_present(verb)) and not was_just_reached(leading):
        if verb in TELL or (verb in TELLING and is_heard_or_seen(leading)) or (verb not in TELLING and nearest in {"that", "which", "it"}):
            return SOMEBODY_ELSE
        if verb in TELLING and subject_of_the_sentence(leading) == OWNER:
            return OWNER
        if is_named_as_the_teller(leading):
            return SOMEBODY_ELSE
    return who_carries_on(leading or [","], verb)


def teller_before(before: str) -> str:
    is_inside_a_quote = before.count('"') % 2 == 1
    outside = EARLIER_QUOTE.sub(" , ", before.rpartition('"')[0] if is_inside_a_quote else before)
    if MY_OWN_MESSAGE.search(outside):
        return OWNER
    words = WORD_OR_MARK.findall(outside)
    last = next((at for at in reversed(range(len(words))) if tells_at(words, at)), None)
    if last is None:
        return NOBODY
    if words[last] in TELLING and A_MESSAGE_RECEIVED.search(outside):
        return SOMEBODY_ELSE
    return who_tells(words[:last], words[last])


def is_about_a_work(words: list[str]) -> bool:
    parted = [at for at, word in enumerate(words) if word in PARTS_THE_CLAUSE]
    return not WORKS.isdisjoint(words[parted[-1]:] if parted else words)


def is_cried_by_somebody_in_a_story(words: list[str]) -> bool:
    return len(words) > 2 and words[0] == "cried" and words[1] in DETERMINERS and words[2] in SOMEBODY_IN_A_STORY


def is_said_at_once_by_another(words: list[str], verb_at: int) -> bool:
    if is_cried_by_somebody_in_a_story(words):
        return True
    verb, leading, following = words[verb_at], words[:verb_at], words[verb_at + 1:verb_at + 2]
    if verb not in SPOKEN_AFTER_ITS_VERB | {"told", "texted", "messaged"} or len(leading) > MOST_WORDS_IN_A_NAME:
        return False
    if leading:
        return who_tells(leading, verb) == SOMEBODY_ELSE
    return verb in SPOKEN_AFTER_ITS_VERB and following not in ([], ["to"], ["i"], [","])


def teller_after(after: str) -> str:
    following = EARLIER_QUOTE.sub(" , ", after.partition('"')[2])
    if MY_OWN_MESSAGE_AFTER.search(following):
        return OWNER
    words = WORD_OR_MARK.findall(following.lstrip(" ,"))
    told_at = [at for at in range(len(words)) if tells_at(words, at)]
    if told_at and is_said_at_once_by_another(words, told_at[0]):
        return SOMEBODY_ELSE
    is_the_owner = any(who_tells(words[:at], words[at]) == OWNER for at in told_at if not is_about_a_work(words[:at]))
    return OWNER if is_the_owner else NOBODY
