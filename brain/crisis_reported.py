import re
from typing import NamedTuple

from crisis_others import CALLED, CLOSE, STRANGER
from crisis_tellers import (CHANGES, DETERMINERS, EARLIER_QUOTE, NOT_A_SUBJECT, SOMEBODY_IN_A_STORY, TELL, TELL_OR_A_NOUN, TELLING, TELLS, TOLD, WORKS)

RARER_VERBS = frozenset(
    "moaned moans moaning groaned groans wept weeps sighed sighs gasped gasps snapped snaps declared declares claimed claims stated states revealed reveals remarked commented comments "
    "breathed howled howls pleaded pleads complained complains complaining blurts wails sobs texted messages messaged commenting posts goes went like spoke speaks confided confides signed scribbled".split())
NOT_A_NAME = NOT_A_SUBJECT | DETERMINERS | WORKS | SOMEBODY_IN_A_STORY | frozenset(
    "sign signs article paper post posts tweet headline caption meme shirt tshirt mug card poster banner google siri alexa chatgpt arty youtube tiktok reddit twitter wikipedia "
    "duolingo bible everyone everybody nobody people translate translation what which these those here there".split())


def any_of(words) -> str:
    return r"(?:" + "|".join(sorted(word for word in words if word.isalnum())) + r")"


VERB = r"\b" + any_of(TOLD | TELLS | TELLING | TELL | TELL_OR_A_NOUN | RARER_VERBS) + r"\b"
CARER = r"(?:doctor|nurse|gp|therapist|counsell?or|coach|tutor|manager|co ?worker|landlord|mum in law|fiance|sibling|twin|step ?(?:mum|mom|dad|son|daughter|brother|sister))"
SOMEONE_CLOSE = r"\b(?:(?:my|our) (?:\w+ ){0,3}?(?:" + CLOSE + r"|" + CARER + r")s?|(?<!the )(?<!a )(?<!his )(?<!her )(?<!their )" + CALLED + r")\b"
ANYONE = (r"\b(?:(?:his|her|their|the|a|an|this|that|some) (?:\w+ ){0,2}?(?:" + STRANGER + r"|" + CLOSE + r"|" + CARER + r")|one of my (?:\w+ ){1,3}?|some ?one|some ?body|"
          r"he|she|they|hes|shes|theyre|theyve)\b")
NAME = r"(?!" + any_of(NOT_A_NAME) + r"\b)[a-z]{2,}"
ACTS = any_of(CHANGES | TOLD | TELLS | RARER_VERBS | {"just", "keeps", "always", "has"})
NAMED = r"(?:^ ?|[,:(] ?|\b(?:and|but|then|when|because|that|so|what) )" + NAME + r"(?: " + NAME + r")?(?= (?:from (?:\w+ ){1,3}?)?" + ACTS + r"\b)"
BETWEEN = r"(?:[ ,:()]+\w+){0,20}?[ ,:()]+"
CLOSE_BY = r"[ ,]+(?:\w+ ){0,2}?"
LEAD = r"^[ ,]*(?:\w+ ){0,6}?"

ABOUT_THE_WORDING = re.compile(
    r"\bhow (?:to|do|does|would|can|should|did) (?:\w+ )?(?:say|write|spell|pronounce|translate)[ :,]*\"|\btranslate [^\"]*\"|\bmeaning of[ :,]*\"|\bwhat (?:do|does|did) (?:\w+ ){0,3}\"|\"[ ,]*means? in\b")
A_WORK_SPEAKS = re.compile(
    r"(?<!after the )(?<!during the )(?<!from the )(?<!after a )\b" + any_of(WORKS - {"line", "show", "quote"})
    + r" (?:(?!(?:and|then|so|but)\b)\w+ ){0,4}?(?:called|titled|named|entitled|says?|said|saying|goes|where|sings?|with)\b")
A_FICTIONAL_TELLER = re.compile(r"\b(?:the|this|that) (?:\w+ )?" + any_of(SOMEBODY_IN_A_STORY) + r"\b")
PUBLIC_VOICES = frozenset(
    "npc npcs wizard witch elf dwarf goblin orc knight pirate prince princess emperor empress dragon alien android cyborg robot monster vampire zombie werewolf ghost demon god goddess warrior samurai ninja "
    "sidekick antagonist rapper vocalist frontman band chorus choir comedian clown presenter newsreader reporter journalist soldier detective sheriff cowboy poet celebrity politician avatar puppet".split())
PUBLIC_THINGS = frozenset(
    "tracks lyric single playlist karaoke soundtrack trailer sequel anime manga comic comics cartoon musical opera sitcom netflix spotify radio bbc newspaper magazine tabloid documentaries quest cutscene "
    "gameplay rpg npc npcs proverb idiom catchphrase slogan subtitle subtitles meme memes sketch films movies songs novels plays poems games singer singers rapper actor actress sang sung sings".split())
A_PUBLIC_VOICE = re.compile(r"\b(?:the|this|that|a|an) (?:(?!(?:and|but|so|when|while)\b)\w+ )?" + any_of(PUBLIC_VOICES) + r"\b")
A_PUBLIC_THING = re.compile(
    r"\b" + any_of(PUBLIC_THINGS) + r"\b|(?<!lost )\btrack\b|\b(?:watched|watching|listening to)[ :,]*$|\b(?:the|a|an|old|this|that|famous|common) (?:saying|expression|caption)\b|\b(?:as a joke|for a laugh)\b|\bon (?:tv|telly)\b|\bthe (?:\w+ )?(?:quote|phrase|title|line)[ :,]*$")
A_THING_SAYS = re.compile(
    r"(?<!my )(?<!our )\b(?:signs?|sticker|t ?shirt|shirt|mug|poster|banner|bible|(?:google|siri|alexa|chatgpt|youtube|tiktok|reddit|wikipedia|duolingo)(?! (?:docs?|drive|sheets?|notes?|keep|posts?|messages?)\b))"
    r" (?:(?!(?:my|our|me|i|and|but)\b)\w+ ){0,3}?(?:say|says|said|saying|reads?|goes|with)\b")
FROM_REAL_LIFE = re.compile(
    SOMEONE_CLOSE + r"|" + ANYONE + r"|"
    r"\b(?:i|im|ive|id|ill|me|my|mine|myself|we|weve|us|our|ours|him|her|them|everyone|everybody|nobody|no one|anyone|anybody|people|voices?|"
    r"(?:sticky |post it )?notes?|notepad|notebook|letters?|envelope|diary|diaries|journal|paper|card|docs?|document|e ?mails?|texts?|messages?|voice ?mails?|whats ?app|status|posts?|chat|recording|transcript|"
    r"phone|laptop|tablet|computer|desk|fridge|mirror|wall|window|door|whiteboard|chart|records?|file|form|drafts?|"
    r"paramedics?|police|policeman|policewoman|officer|social worker|support worker|worker|receptionist|operator|helpline|chemist|pharmacist|surgeon|psychiatrist|psychologist|midwife|matron|vicar|priest|"
    r"driver|caretaker|cleaner|warden|security guard|ambulance|crew|ward|hospital|surgery|clinic|school|college|office|headteacher|headmaster|lecturer|supervisor|solicitor|tenant|passenger|passer ?by|bystander|caller)\b")
SEEN_SOMEWHERE = re.compile(r"\b(?:found|finds|saw|seen|sees|spotted|noticed|read|reads|wrote|written|scribbled|left|put)\b")
A_BOOK_OF_MINE = re.compile(r"\b(?:my|our) (?:\w+ )?book\b")


class Speakers(NamedTuple):
    before: re.Pattern
    after: re.Pattern


def speakers(person: str, named_before: str = "", named_after: str = "") -> Speakers:
    leading, following = f"(?:{person}{named_before})", f"(?:{person}{named_after})"
    return Speakers(re.compile(rf"(?P<who>{leading}){BETWEEN}{VERB}"),
                    re.compile(rf"{LEAD}{following}{BETWEEN}{VERB}|^[ ,]*{VERB}{CLOSE_BY}{following}"))


CLOSE_ONES = speakers(SOMEONE_CLOSE)
OTHER_PEOPLE = speakers(ANYONE, "|" + NAMED, r"|\b" + NAME)


def is_from_a_work(words: str) -> bool:
    return bool(A_WORK_SPEAKS.search(words) or A_FICTIONAL_TELLER.search(words))


def is_about_something_public(words: str) -> bool:
    return any(pattern.search(words) for pattern in (A_PUBLIC_VOICE, A_PUBLIC_THING, A_THING_SAYS))


def around_a_line_in_my_book(before: str, after: str) -> tuple[str, str]:
    return A_BOOK_OF_MINE.sub("my diary", before) if SEEN_SOMEWHERE.search(before) else before, A_BOOK_OF_MINE.sub("my diary", after)


def words_around(sentence: str, start: int, end: int) -> tuple[str, str]:
    before, after = sentence[:start].rpartition('"')[0], sentence[end:].partition('"')[2]
    return EARLIER_QUOTE.sub(" , ", before), EARLIER_QUOTE.sub(" , ", after)


def words_before_the_teller(before: str, listed: Speakers) -> str | None:
    return next((before[:found.start("who")] for found in listed.before.finditer(before) if not is_from_a_work(before[found.start("who"):])), None)


def is_told_after(after: str, listed: Speakers) -> bool:
    found = listed.after.search(after)
    return found is not None and WORKS.isdisjoint(found.group().split()) and not is_from_a_work(found.group())


MESSAGE_NOUN = r"(?:texts?|messages?|repl(?:y|ies)|answers?|notes?|letters?|e ?mails?|voice ?mails?|voice ?notes?|posts?|status(?:es)?|dms?|recordings?|tweets?|captions?|cards?)"
SOMEBODYS = r"(?:" + CLOSE + r"|" + CARER + r")s?\b"
A_THING_OF_MINE = r"(?<!to )(?<!on )(?<!under )\bmy (?:(?!" + SOMEBODYS + r")\w+ ){0,2}?(?:words?|diary|diaries|journal|notebook|statement|handwriting|drafts?|voice|" + MESSAGE_NOUN + r")\b"
I_DID = r"\b(?:i|ive|id|we|weve)(?: have| had)? (?:(?!and\b|but\b)\w+ )?"
WROTE = r"(?:wrote|write|written|typed|posted|scribbled|signed|recorded|drafted|carved|scrawled)"
HAVE_ME = r"\b(?:me|us) (?:to )?(?:(?!and\b|but\b|that\b)\w+ ){0,2}?"
SAY_IT = r"(?:say|repeat|write|read|tell|type|admit|shout|whisper|spell|practi[sc]e|record|put|text|send|post|copy|scream|yell|sign)\b"
WORDS_OF_MINE = re.compile(
    A_THING_OF_MINE + r"|\b(?:of|from) mine\b|" + I_DID + WROTE + r"\b|" + I_DID + r"(?:left|sent) (?:\w+ ){1,3}?" + MESSAGE_NOUN + r"\b|"
    r"\b(?:what|which|that|as|how|like|everything|something|words) (?:i|ive|id) (?:\w+ ){0,2}?(?:said|say|told|texted|messaged|sent|whispered|shouted|screamed|cried)\b|"
    + HAVE_ME + SAY_IT + r"|\b(?:heard|hears|hear|overheard|caught|found|recorded|filmed|quot\w+|remembers?) me\b|\b(?:quot\w+|recorded|mimick\w+|mock\w+|imitat\w+|copied|copying) me\b|"
    r"\b(?:back|aloud) (?:to|at) me\b|\bif i (?:\w+ ){0,2}?" + SAY_IT)
POINTS_BACK = re.compile(r"^[ ,]*(?:and |then |so |but )*(?:it|they|this|that|these|those|says?|said|reads?|the (?:\w+ )?" + MESSAGE_NOUN + r")\b")


def are_words_of_mine(before: str, after: str, sentence_before: str) -> bool:
    if WORDS_OF_MINE.search(f"{before} , {after}"):
        return True
    return bool(POINTS_BACK.search(before) and WORDS_OF_MINE.search(EARLIER_QUOTE.sub(" , ", sentence_before)))
