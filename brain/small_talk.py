import re

import date_gap
import policy
from reply_rules import OFFER_SENTENCE

MOST_CHARS = 500
CLAUSE_ENDS = re.compile(r"[,.;:!?\n]+|\b(?:and|then|but)\b", re.I)
ADDRESSES = re.compile(r"^(?:(?:arty|hey|oh|ah|well|please|just|can you|could you|will you|would you)\b\s*)+", re.I)
LOW_FEELINGS = (r"sad|angry|annoyed|worried|tired|sleepy|bored|lonely|scared|nervous|upset|sick|ill|poorly|confused|awful|terrible|"
                r"annoying|rude")
FEELINGS = (rf"(?:{LOW_FEELINGS}|happy|glad|surprised|shocked|curious|proud|shy|calm|excited|hungry|cute|silly|funny|sweet|kind|lovely|nice|"
            r"great|good|awesome|amazing|brilliant|adorable|beautiful|pretty|clever|smart|cool|ok|okay|fine|well|alright|serious|"
            r"thoughtful|hilarious|weird)")
HOW_MUCH = r"(?:(?:so|very|really|too|a bit|a little|quite|just|all|more|not)\s+)*"
TAIL = (r"(?:\s+(?:arty|please|again|too|today|now|there|mate|everyone|for me|for us|at me|at us|to me|to us|once|twice|"
        r"a lot|so much|very much|really|though))*")
ASSENT = r"(?:ok|okay|yes|yep|yeah|yup|no|nope|sure|alright|fine|right)"
SOCIAL_WORDS = (
    r"(?:hi|hiya|hello|howdy|good (?:morning|afternoon|evening|night|girl|boy|job)|morning|afternoon|evening|goodnight|"
    r"bye|goodbye|see you(?: (?:later|soon|tomorrow))?|thanks|thank you|cheers|sorry|congrats|congratulations|welcome|well done|"
    r"happy (?:birthday|new year|christmas|easter)|merry christmas|wow|cool|nice|great|lovely|brilliant|awesome|amazing|(?:ha)+|"
    r"lol|aw+|how are (?:you|things)(?: doing)?|how do you feel|how(?:['\u2019]s| is) (?:it going|life)|what(?:['\u2019]s| is) up)")
SOCIAL = re.compile(rf"(?:{ASSENT}|{SOCIAL_WORDS})(?:\s+(?:{ASSENT}|{SOCIAL_WORDS}|arty))*{TAIL}", re.I)
ACCEPTS = re.compile(r"\b(?:yes|yep|yeah|yup|sure)\b", re.I)
ONLY_ASSENT = re.compile(rf"{ASSENT}\b", re.I)
SAYS_A_FEELING = re.compile(
    rf"(?:(?:you|it|that|this|i|we)(?:['\u2019](?:re|s|m)| are| is| was| am| were| look| feel| felt)\s+{HOW_MUCH}{FEELINGS}|"
    rf"are you {HOW_MUCH}{FEELINGS}|can you (?:hear|see) me|do you (?:like|love|hate|miss) [\w'\u2019]+|"
    r"(?:i|we)(?: really| just)? (?:love|like|hate|miss|passed|failed|won) (?:my |the |a |an )?[\w'\u2019]+|"
    r"my \w+ (?:died|passed away|passed|won)|(?:you|that) made me (?:laugh|smile|cry))" + TAIL, re.I)
EXPRESSIONS = re.compile(
    rf"(?:(?:do|give (?:me|us)|show (?:me|us))\s+(?:a|an|your)\s+(?:{HOW_MUCH}{FEELINGS}\s+)?(?:big\s+|little\s+)?"
    r"(?:wave|nod|smile|bounce|face|look|laugh)|"
    r"(?:wave|nod|bounce|smile|laugh|grin|frown|blush|cheer up)(?: your (?:head|hand))?|(?:shake|tilt) your head|look (?:at (?:me|us)|"
    rf"{HOW_MUCH}{FEELINGS})|(?:be|act) {HOW_MUCH}{FEELINGS})" + TAIL +
    r"(?:\s+if you (?:can )?(?:hear me|see me|understand|agree|are there|like me|love me))?" + TAIL, re.I)
CLOTHES = re.compile(
    r"(?:change into|get (?:changed|dressed)|wear|dress (?:up|in)|(?:change|swap) your (?:outfit|clothes|dress|look)|"
    r"(?:put on|try on|switch to|show me)\b.*\b(?:outfit|clothes|dress|suit|shirt|jacket|coat|hat|skirt|jeans|costume|uniform|"
    r"pyjamas|pajamas|something \w+))\b", re.I)
MAY_BE_LEFT_OPEN = re.compile(r"\?|\bI(?:['\u2019](?:ll|d)| will| can| could| would| might| need)\b|\bif you\b|"
                              r"\bsay (?:yes|so|the word)\b", re.I)


def clauses(text: str) -> list[str]:
    parts = (ADDRESSES.sub("", part.strip()).strip() for part in CLAUSE_ENDS.split(text))
    return [part for part in parts if part]


def names_a_tool_group(text: str, groups: dict) -> bool:
    return any(policy.mentions(keyword, text.lower()) for group in groups.values() for keyword in group.get("keywords", []))


def leaves_something_open(reply: str) -> bool:
    return bool(MAY_BE_LEFT_OPEN.search(reply) or OFFER_SENTENCE.search(reply) or date_gap.CLARIFIES.search(reply)
                or date_gap.is_an_offer(reply))


def is_a_wish_to_see_something(clause: str, groups: dict, has_an_outfit: bool) -> bool:
    return bool(EXPRESSIONS.fullmatch(clause)) \
        or has_an_outfit and bool(CLOTHES.match(clause)) and not names_a_tool_group(clause, groups)


def is_only_small_talk(text: str, groups: dict, has_an_outfit: bool = False, before: str = "") -> bool:
    if len(text) > MOST_CHARS:
        return False
    said = clauses(text)
    others = [clause for clause in said if not is_a_wish_to_see_something(clause, groups, has_an_outfit)]
    if not others:
        return bool(said)
    if any(ACCEPTS.search(clause) for clause in others) or leaves_something_open(before):
        return False
    if not before.strip() and any(ONLY_ASSENT.match(clause) for clause in others):
        return False
    return all(SOCIAL.fullmatch(clause) or SAYS_A_FEELING.fullmatch(clause) for clause in others)
