import re
from dataclasses import dataclass

import ordinary_talk
import small_talk

LAUGHING, BOUNCE = "laughing", "bounce"
VERBS = {LAUGHING: r"(?:laugh|giggle|chuckle|cackle)", BOUNCE: "bounce"}
DOING_IT = {LAUGHING: r"(?:laugh|giggl|chuckl|cackl)ing", BOUNCE: "bouncing"}
NOUNS = {LAUGHING: r"(?:laugh|giggle|chuckle|cackle)s?|laughter", BOUNCE: "bounces?"}

FILLERS = re.compile(r"(?:(?:arty|hey|hi|hello|oh|ok|okay|now|just|so|also|quickly|well|right|alright|anyway|yes|yeah|please|maybe|perhaps|first|next|go on|go ahead|come on|you know what|guess what)(?: |$))*")
SOFTENED = r"(?:(?:please|just|maybe|quickly|even|also|actually|really|kindly|possibly|perhaps|now|first|still|then|both|ever) )*"
WISHING = r"(?:i|we)(?:'d| would)? (?:(?:really|just|so) )*(?:want|need|like|love)"
YOU_MAY = r"(?:can|could|will|would|won't|can't|couldn't|wouldn't) you"
ASKS_YOU = re.compile(rf"(?:would you mind|{YOU_MAY}|{WISHING}(?: for)? you to|are you able to|(?:do you think|any chance|i wonder if) you (?:can|could|would|will)) {SOFTENED}")
ASKS_TO_SEE = re.compile(rf"(?:(?:let (?:me|us)|let's|(?:can|could|may) (?:i|we)|{WISHING} to) {SOFTENED}(?:see|hear|watch)|show (?:me|us)) ")
ASKS_FOR_ONE = re.compile(rf"(?:(?:can|could|may) (?:i|we) {SOFTENED}(?:have|get)|how about|what about|(?:i|we)(?:'d| would)? (?:(?:really|just) )*(?:want|like|love)(?=.* from you\b)) ")
ORDERS_ONE = re.compile(r"(?:(?:give|giving)(?: (?:me|us|everyone|everybody))?|let's have|do|doing|have|having|let out|fake|try|take) ")
ORDERS_YOU = re.compile(r"(?:make|let) yourself |let's (?!see|hear|have)")
HOW_IT_IS = re.compile(r"(?:what|how) (?=your .* (?:is|sounds|looks)\b)")
SEEN = re.compile(r"(?:how |that )?you(?:'re| are| can)? ")
IS_SAID_TO_YOU = re.compile(r"(?:let|let's|show|give)\b")
GOES_AND = re.compile(r"\b(go on|go ahead|come on|come|go|try) and\b")
JOINERS = re.compile(r"\s*([,;:\u2013\u2014]+|\s-+\s|\b(?:and|then|while|whilst|or|but|plus|as(?= you\b)|so(?= (?:that |please |can |could |will |would |i |we |you |he |she |they )))\b)\s*")
CARRY_ON = frozenset(("and", "then", "or", "plus", "while", "whilst", "as"))
AT_ONCE = frozenset(("while", "whilst", "as"))
SENTENCES = re.compile(r"[^.!?\n]+[.!?\n]*")
RUNS_ON = re.compile(r"(?<![.!?\n\u2026])[.!?\n\u2026][.!?\s\u2026]*(?=(?:and|then|but|or|while)\b|please\W*$)|\.{2,}|\u2026", re.I)
QUOTED = re.compile(r"[\"\u201c\u201d\u00ab`][^\"\u201c\u201d\u00bb`]*(?:[\"\u201c\u201d\u00bb`]|$)|(?<!\w)['\u2018][^'\u2018\u2019]*['\u2019](?!\w)")

A_NAME = "someone"
SUBJECTS = frozenset("i he she they we who whoever".split())
PERSONS = frozenset("""someone somebody anyone anybody everyone everybody nobody people person kids kid children child boys girls boy girl man woman men women
    guys friends friend mum mom dad mother father parents brother brothers sister sisters son daughter nan gran grandad grandma grandpa uncle aunt cousin
    wife husband partner girlfriend boyfriend boss teacher teachers doctor doctors neighbour neighbours class crowd family others strangers bullies""".split())
OTHERS = PERSONS | frozenset("he she they we who".split())
OBJECTS = frozenset("me us him her them".split())
BEFORE_AN_OBJECT = frozenset("to for at with like about of from by on in as without behind near than".split())
ARTICLES = frozenset("a an the my your our his her their some another this that these those one every all".split())
CLOSERS = frozenset("please too again now today arty and up out so then once twice".split())
IS_OR_DOES = frozenset("is was hurts makes made does did has had will would can could feels".split())
LINKS = frozenset("if when until till what whenever".split())
BREAKS = frozenset("why how where whether because since which whose unless although not never don't no without quoted".split())
CAUSES = frozenset("make let have help get see watch hear force want need".split())
TELLS = frozenset("tell ask order teach beg remind".split())
ABOUT_WORDS = frozenset("translate spell define explain pronounce conjugate compare describe rhyme".split())
SAYS = frozenset("say write type use".split())
ORDERS = frozenset("""act be blink blow bow bend breathe cheer clap close come count cover cross cry curtsy dab dance do draw drink eat fall fly frown get give go
    grin growl hold hop howl hug hum imitate jump keep kick kneel lean lie lift listen look make march meow mime moo move nod open play point pose pretend pull
    punch push put raise read recite relax roar roll run salute say scratch scream shake shout show shrug sigh sing sit sleep smile smirk sneeze sniff snore speak
    spin stand start stay stick stomp stop stretch strike sway swing take talk tap tell think throw tilt touch try turn twirl twist wait wake walk wave whisper
    whistle wiggle wink wipe write yawn yell""".split())
NO_NAMES = (SUBJECTS | OBJECTS | BEFORE_AN_OBJECT | ARTICLES | CLOSERS | LINKS | BREAKS | CAUSES | CARRY_ON | frozenset("""but can could would you i'd i'm let's
    me please laugh laughing laughter giggle giggling chuckle bounce bouncing""".split()))
SAID = frozenset("said says asked asks told tells shouted shouts yelled yells screamed begged begs ordered demanded whispered replied wrote".split())
TAKES_A_TITLE = frozenset("sing play read recite perform".split())
STOPS = frozenset("stop quit avoid".split())
REPORT = r"(?:say|said|says|ask|asked|asks|tell|told|tells|shout|shouted|shouts|yell|yelled|yells|scream|screamed|beg|begged|begs|order|ordered|demand|demanded|whispered|replied|wrote|goes)"
ENDS_IN_A_REPORT = re.compile(rf"\b{REPORT}(?: (?!you\b)(?:to )?(?:\w+ )?\w+)?$")
IS_A_REPORT = re.compile(rf"\W*(?:\w+ ){{1,3}}{REPORT}(?: \w+){{0,2}}\W*", re.I)
REASONS = re.compile(r"(?:that )?(?:i|we) can (?:see|hear)\b.*|(?:i|we)(?:'d| would| could)? (?:(?:really|just|so) )*(?:want|need|like|love|miss|use) (?:it|that|this|a \w+|some \w+|to (?:hear|see) (?:it|you|that)|your \w+)|"
                     r"(?:i'm|i am|i feel|we're) (?:(?:so|really|very|feeling|a bit|a little) )*(?:sad|bored|down|low|lonely|happy|tired|stressed)|"
                     r"it(?:'ll| will| would|'d) (?:cheer|help|make)\b.*|it's (?:my|our) birthday")
CAN_BE_LAUGHED_AT = r"(?:\w+ )?(?:jokes?|story|stories|pun|puns|riddle|impression|drawing|memes?|video|picture|cat|dog|hat|outfit|costume)"
UNKIND = re.compile(rf"\b(?:at|about) (?:me|us|him|her|them)\b|\b(?:at|about) (?:my|our|his|their) (?!{CAN_BE_LAUGHED_AT}\b)|\bin my face\b|\ball (?:you|u) (?:want|like)\b|^it up\b|"
                    r"\bat (?:the )?(?:" + "|".join(sorted(PERSONS)) + r")\b")

TRYING = r"(?:(?:go on|go ahead|come on|go|come|try to|try|pretend to|do|please|just|also|even|really|actually|quickly|again|be able to|start to|begin to) )*"
KEEPING = r"(?:(?:start|keep|keep on|begin|burst out|carry on|try|mind) )"
ONE = r"(?:(?:a|an|your|the|some|another|one|that|this|one more|a few|a couple of|a bit of|a burst of) )"
KINDS = r"(?:(?!(?:" + "|".join(sorted(PERSONS | SUBJECTS)) + r"|of|about|to|for|and|with|without|like)\b)[\w'-]+ ){0,4}"
ENDS = r"(?= |$)"
AS_A_VERB, AS_DOING, KEPT_DOING, AS_A_NOUN = (
    {name: re.compile(pattern.format(word=words[name])) for name in VERBS} for words, pattern in (
        (VERBS, TRYING + "(?:{word})" + ENDS), (DOING_IT, "(?:{word})" + ENDS), (DOING_IT, TRYING + KEEPING + "(?:{word})" + ENDS),
        (NOUNS, ONE + KINDS.replace("{0,4}", "{{0,4}}") + "(?:{word})" + ENDS)))
WITH_ONE = {name: re.compile(rf"\bwith (?:{ONE}{KINDS})?(?:{noun}){ENDS}") for name, noun in NOUNS.items()}
ENDS_WITH_ONE = re.compile(rf"\bwith {ONE}[\w' ]+$")
OTHER_THINGS = frozenset("track tracks emoji emojis line lines rate house castle pass test back club therapy".split())
THROWN = ARTICLES - {"your"} | {"ideas", "off", "it"}
FOR_THE_PERSON = re.compile(r"\bfor (?:me|us)\b")
WITH_THE_PERSON = re.compile(r"\b(?:for|with) (?:me|us)\b|\barty\b")


@dataclass
class Listener:
    found: set
    is_at_the_start: bool = True
    is_for_arty: bool = False
    was_told_not_to: bool = False
    is_reported: bool = False
    is_about_others: bool = False
    is_a_plea: bool = False
    may_name_one: bool = False
    may_be_doing: bool = False

    def turns_away(self) -> None:
        self.is_for_arty = self.may_name_one = self.may_be_doing = False


def cheer_asked_for(said: str) -> set[str]:
    if len(said) > small_talk.MOST_CHARS:
        return set()
    plain = QUOTED.sub(" quoted ", said).replace("\u2019", "'").replace("&", " and ")
    sentences = SENTENCES.findall(RUNS_ON.sub(", ", ordinary_talk.without_signs(plain, instead=", ")))
    is_reported_next = [bool(IS_A_REPORT.fullmatch(after)) for after in sentences[1:]] + [False]
    return {name for sentence, is_reported in zip(sentences, is_reported_next) if not is_reported for name in cheer_asked_for_in(sentence)}


def is_nothing_but_a_cheer(clause: str) -> bool:
    words = FILLERS.sub("", in_plain_words(clause), count=1)
    return any(pattern[name].match(words) for pattern in (AS_A_VERB, AS_DOING, AS_A_NOUN) for name in VERBS)


def in_plain_words(text: str) -> str:
    return " ".join("you" if word == "u" else word for word in re.sub(r"[^\w' ]", " ", text.lower()).split())


def with_names_hidden(sentence: str) -> str:
    words = sentence.split()
    capitals = [at for at, word in enumerate(words) if at and word[:1].isupper() and word.split("'")[0].strip(",;:.!?").lower() not in NO_NAMES | ORDERS | {"arty"}]
    if len(capitals) * 2 > len(words):
        return sentence
    return " ".join(re.sub(r"^\w[\w-]*", A_NAME, word) if at in capitals else word for at, word in enumerate(words))


def cheer_asked_for_in(sentence: str) -> set[str]:
    pieces = JOINERS.split(GOES_AND.sub(r"\1", with_names_hidden(sentence).lower()))
    listener = Listener(set(), is_a_plea="please" in sentence.lower() or bool(FOR_THE_PERSON.search(sentence.lower())))
    for joiner, piece in zip(["", *pieces[1::2]], pieces[::2]):
        hear(listener, joiner.strip(), in_plain_words(piece))
    return listener.found if listener.is_a_plea or "?" not in sentence else set()


def hear(listener: Listener, joiner: str, piece: str) -> None:
    clause = FILLERS.sub("", piece, count=1)
    if not clause or listener.is_at_the_start and small_talk.SOCIAL.fullmatch(clause):
        return
    was_at_the_start, listener.is_at_the_start = listener.is_at_the_start and not (listener.was_told_not_to and joiner in CARRY_ON), False
    rest = read_the_opening(listener, joiner, clause, was_at_the_start, is_polite="please" in piece.split()[:3] or joiner == "," and not listener.is_about_others and bool(WITH_THE_PERSON.search(piece)) and is_an_order(clause, False))
    if not listener.is_for_arty:
        follow_somebody_else(listener, clause)
        return
    if ordinary_talk.DISTRESS.search(rest) or not add_what_is_asked(listener, joiner, rest):
        listener.turns_away()
        follow_somebody_else(listener, clause)


def follow_somebody_else(listener: Listener, clause: str) -> None:
    listener.is_about_others = listener.is_about_others or not OTHERS.isdisjoint(re.split(r"[ ']", clause))
    listener.is_reported = listener.is_reported or bool(ENDS_IN_A_REPORT.search(clause))
    if listener.found and not REASONS.fullmatch(clause) and (brings_a_subject(clause.split()) or listener.is_reported):
        listener.found.clear()
    listener.is_at_the_start = listener.was_told_not_to = clause.split()[0] in ("don't", "never") and not listener.is_reported


def read_the_opening(listener: Listener, joiner: str, clause: str, was_at_the_start: bool, is_polite: bool) -> str:
    rest, is_asked = clause, False
    may_be_told = was_at_the_start or listener.is_for_arty or is_polite or joiner not in CARRY_ON and bool(IS_SAID_TO_YOU.match(clause))
    for opening, needs_leave in ((ASKS_YOU, False), (ORDERS_YOU, True), (ASKS_TO_SEE, bool(IS_SAID_TO_YOU.match(clause))), (ASKS_FOR_ONE, False), (ORDERS_ONE, True)):
        if (found := opening.match(rest)) and (may_be_told or is_asked or not needs_leave):
            rest, is_asked = rest[found.end():], True
            listener.may_name_one = opening in (ASKS_TO_SEE, ASKS_FOR_ONE, ORDERS_ONE)
            listener.may_be_doing = listener.may_name_one or "mind" in found[0].split()
            rest = HOW_IT_IS.sub("", rest, count=1) if opening is ASKS_TO_SEE and HOW_IT_IS.match(rest) else rest
            if opening is not ORDERS_ONE and listener.may_name_one and (seen := SEEN.match(rest)):
                rest, listener.may_name_one = rest[seen.end():], False
    is_a_first_order = was_at_the_start and is_an_order(rest, listener.is_a_plea) or is_polite and not is_asked
    listener.is_a_plea = listener.is_a_plea or is_asked
    listener.is_for_arty = not listener.is_reported and (is_asked or is_a_first_order or listener.is_for_arty)
    return rest


def is_an_order(clause: str, is_a_plea: bool) -> bool:
    return clause.split()[0] in ORDERS or any(AS_A_VERB[name].match(clause) or is_a_plea and AS_A_NOUN[name].match(clause) for name in VERBS)


def add_what_is_asked(listener: Listener, joiner: str, rest: str) -> bool:
    if joiner:
        rest = SEEN.sub("", rest, count=1) if SEEN.match(rest) else rest
    words = rest.split()
    may_be_doing = listener.may_be_doing or joiner in AT_ONCE or joiner == ","
    for name in VERBS:
        as_a_noun = AS_A_NOUN[name].match(rest) if listener.may_name_one or listener.is_a_plea and not joiner else None
        found = AS_A_VERB[name].match(rest) or KEPT_DOING[name].match(rest) or may_be_doing and AS_DOING[name].match(rest) or as_a_noun
        if found:
            after = rest[found.end():].split()
            is_asked = not UNKIND.search(" ".join(after)) and not brings_a_subject(after) and not is_another_thing(name, after, bool(as_a_noun))
            if is_asked:
                listener.found.add(name)
            return is_asked
    if REASONS.fullmatch(rest):
        return True
    if not words or words[0] in SAID or is_told_of(words) or brings_a_subject(words) or words[0] in ARTICLES and not listener.may_name_one:
        return False
    listener.found.update(name for name, pattern in WITH_ONE.items() if pattern.search(rest))
    listener.may_name_one = (listener.may_name_one or bool(ENDS_WITH_ONE.search(rest))) and not {"of", "about"} & set(words)
    listener.may_be_doing = listener.may_be_doing or words[0].endswith("ing")
    return True


def is_another_thing(name: str, after: list[str], is_a_noun: bool) -> bool:
    return bool(after) and (is_a_noun and after[0] in OTHER_THINGS or name == BOUNCE and after[0] in THROWN)


def is_told_of(words: list[str]) -> bool:
    is_a_word = words[0] in SAYS and len(words) > 1 and (words[1] in ORDERS or any(re.fullmatch(VERBS[name], words[1]) for name in VERBS))
    return is_a_word or words[0] in ABOUT_WORDS or words[0] in STOPS and len(words) > 1 and words[-1] in ("dancing", "singing", "smiling", "moving") or len(words) == 1 and words[0] in STOPS


def brings_a_subject(words: list[str]) -> bool:
    return any(is_a_subject(words, at) for at in range(len(words)))


def is_a_subject(words: list[str], at: int) -> bool:
    word, _, shortened = words[at].partition("'")
    follows = words[at + 1] if at + 1 < len(words) else ""
    if word in SUBJECTS or words[at] in BREAKS:
        return True
    if word == "it":
        return bool(shortened) or at == 0 or follows in IS_OR_DOES
    if word in LINKS:
        return follows.partition("'")[0] != "you"
    does_something = bool(follows) and follows not in BEFORE_AN_OBJECT | ARTICLES | CLOSERS
    if word == A_NAME and words[0] in TAKES_A_TITLE:
        return False
    if word in PERSONS:
        return does_something and not is_an_object(words, at)
    if word in OBJECTS and at and words[at - 1] in CAUSES:
        return does_something
    return word in TELLS and any(one == "to" and after not in ARTICLES | PERSONS | OBJECTS for one, after in zip(words[at:], words[at + 1:]))


def is_an_object(words: list[str], at: int) -> bool:
    return any(word in BEFORE_AN_OBJECT for word in words[max(0, at - 3):at])
