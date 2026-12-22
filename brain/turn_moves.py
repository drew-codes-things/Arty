import re
from dataclasses import dataclass, replace
from itertools import islice

import cheer_requests
import made_moves
import move_library
import ordinary_talk
import plain_requests
import public_question
import small_talk

from drafts import SENTENCE_END

MOVE = "move"
FENCE = "```"
OPENERS = re.compile(
    r"^(?:(?:now|then|so|also|quickly|slowly|gently|try (?:to|and)|you (?:can|may)|go on|come on|go ahead|why don't you|"
    r"i(?:'d| would) (?:like|love) (?:you to|to see (?:you )?)|i want (?:you to|to see (?:you )?)|let(?:'s| me| us) see(?: you)?|"
    r"show (?:me|us) how you)\b\s*)+")
MANNERS = frozenset(tuple(manner.split()) for manner in (
    "slowly", "quickly", "gently", "politely", "nicely", "properly", "deeply", "happily", "proudly", "a little", "a bit", "a few times",
    "then", "if you can", "for the camera", "with me", "right now", "arty", "please", "again", "too", "today", "now", "there", "mate",
    "everyone", "for me", "for us", "at me", "at us", "to me", "to us", "once", "twice", "a lot", "so much", "very much", "really", "though"))
LONGEST_MANNER = max(map(len, MANNERS))
IF_YOU = ("you", "you're")
MOST_WORDS_AFTER_IF_YOU = 4
PLAIN_AFTER_IF_YOU = frozenset("a agree are can feel friendly happy have hear here know like love me please ready real see there time to understand want would".split())
HOW = (r"(?:(?:little|small|tiny|big|huge|deep|low|quick|slow|short|long|nice|good|proper|polite|formal|proud|happy|funny|silly|cute|"
       r"gentle|graceful|elegant|friendly|real|lovely|cheeky|military|dramatic|casual|confused|sleepy)\s+)*")
DOING = r"(?:(?:do|give|show|take|have|strike|try|pull)(?: (?:me|us|everyone))?\s+)"
ARTICLE = r"(?:(?:a|an|your|the|some)\s+)"
PAGE_GESTURE = re.compile(r"wave(?: your hand| at (?:me|us)| to (?:me|us))?|nod(?: your head)?|bounce|(?:shake|tilt) your head|"
                          rf"{DOING}{ARTICLE}{HOW}(?:wave|nod|bounce)")
WHILE_LAUGHING = re.compile(r"\bwhile (?:you(?:'re| are) )?(laugh|giggl|chuckl|bounc)ing\b", re.I)
LAUGHING_WHILE = re.compile(r"((?:^|[.!?\n]\s*|\b(?:please|arty|you) )(?:laugh|bounce)) while (?:you dance|(?:you(?:'re| are) )?dancing)\b", re.I)
BODY = (r"(?:head|hair|nose|ears?|cheeks?|chin|mouth|neck|shoulders?|arms?|elbows?|hands?|fists?|wrists?|chest|belly|tummy|stomach|"
        r"back|hips?|waist|knees?|forehead)")
MOVING = (r"(?:touch|tap|pat|rub|scratch|stroke|poke|put|place|hold|raise|lift|lower|drop|move|shake|swing|flap|wave|cross|fold|open|"
          r"spread|stretch|bend|tilt|turn|roll|twist|clap|cover|cup|grab|circle|rotate|flex|lean|swivel|point)")
MOVED = (r"(?:touched|tapped|patted|rubbed|scratched|stroked|poked|put|placed|held|raised|lifted|lowered|dropped|moved|shook|swung|"
         r"flapped|waved|crossed|folded|opened|spread|stretched|bent|tilted|turned|rolled|twisted|clapped|covered|cupped|circled|flexed)")
WITH_THE_BODY = rf"{MOVING}(?: out| up)? (?:(?:one|both|each|either) (?:of )?(?:your )?|your ){HOW}(?:(?:left|right|other|one|both)\s+)?{BODY}"
FIGURES = (r"(?:robot|chicken|chicken dance|macarena|dab|hula|hula dance|pose|warrior pose|tree pose|karate chop|punch|air punch|air guitar|"
           r"drum roll|juggle|high five|fist bump|thumbs up|penguin|monkey|mime|happy dance|victory dance|wiggle|swimming motion)")
MIMED_ACTIONS = (r"playing|holding|throwing|catching|driving|flying|swimming|rowing|painting|drumming|conducting|sleeping|juggling|lifting|climbing|"
                 r"drinking|eating|knocking|pushing|pulling|digging|sweeping|typing|writing|reading|cooking|skiing|surfing|fishing|singing|walking|"
                 r"running|washing|opening|phoning|dancing|cycling")
MIMED = (r"(?:pretend to (?:play|hold|throw|catch|drive|fly|swim|row|paint|drum|conduct|sleep|juggle|lift|climb|drink|eat|knock|push|"
         rf"pull|dig|sweep)|mime (?:{MIMED_ACTIONS}))")
ANIMALS_AND_FIGURES = (r"(?:monkey|gorilla|chicken|bird|penguin|cat|bear|lion|elephant|dinosaur|rabbit|bunny|butterfly|robot|zombie|statue|ninja|"
                       r"superhero|tree|windmill|orchestra conductor)")
FEW_WORDS = r"(?: [a-z']+){0,6}"
UNKNOWN_MOVE = re.compile(rf"{WITH_THE_BODY}{FEW_WORDS}|{DOING}{ARTICLE}{HOW}{FIGURES}|(?:dab|juggle|wiggle|high five)|{MIMED}{FEW_WORDS}|"
                          rf"act like an? {ANIMALS_AND_FIGURES}")
NEEDS_THE_FLOOR = (r"(?:cartwheel|(?:back|front)?-?\s?flip|somersault|handstand|headstand|push-?\s?up|press-?\s?up|sit-?\s?up|star jump|"
                   r"jumping jack|jump|hop|leap|moonwalk|spin|twirl|pirouette|high kick|kick|split|plank|burpee|lunge|"
                   r"tap dance|break-?\s?dance)s?")
MOVES_THE_FEET = re.compile(
    rf"{DOING}(?:{ARTICLE}|(?:some|ten|five|\d+)\s+)?{HOW}{NEEDS_THE_FLOOR}|(?:jump|hop|spin|twirl|moonwalk|kneel|march)(?: (?:up and down|"
    r"around|down|on the spot|in a circle))?|turn (?:around|round)|walk (?:around|to me|over here|on the spot)|(?:sit|lie|lay|get) down|"
    r"stand on (?:one leg|your (?:head|hands|toes))|(?:lift|raise|shake|bend|cross|swing) (?:your|one|a) (?:left |right )?(?:legs?|foot|feet)|"
    r"touch your (?:toes|feet)|stamp your feet|(?:click|snap|wiggle|cross) your (?:fingers|toes)|(?:close|shut|roll|blink) your eyes|wink|blink")
PLAIN_NEW_MOVE = re.compile(rf"{WITH_THE_BODY}|{DOING}{ARTICLE}{HOW}{FIGURES}|act like an? {ANIMALS_AND_FIGURES}")
NOT_SHOWN = {
    "client": "I can't show moves here.",
    "feet": "I can't show that move: my feet, fingers and eyes stay put.",
    "failed": "I can't show that move yet.",
    "one": "I can only show one move at a time, so ask for the other one next.",
    "alone": "Ask for that new move on its own and I'll try it.",
}
JUST_NOW = "I can't show that move just now."
HERE = "I'm here with you."
OWNS_UP = re.compile(r"\bI(?: can(?:['\u2019]?t|not)|(?:['\u2019]m| am) (?:unable|not able))\b", re.I)
TRYING, MADE, NOT_MADE = "Let me think how that goes. I", " think it's like this.", " can't show that one yet, sorry."
SHOWN_NOTE = ("\n\n(The character on the person's screen moves for you as your reply starts: {told}. Never say that you can't move, "
              "never describe the move and leave gesture tags out.{length})")
IN_FEW_WORDS = " Answer with a feeling tag and at most one short sentence."
IN_CALM_WORDS = " What they said before may be sad or serious, so use calm, warm words, without cheering or exclamation marks."
WITH_THE_TAGS = " The person also asked for {tags}, so write that too."
TAGS_OF_CHEER = {"laughing": "[[emotion:laughing]]", "bounce": "[[gesture:bounce]]"}
MESSAGES_FELT = 6
ADVERBS = r"(?:(?:\w{2,12}ly|then|just|also) ){0,2}(?:(?:smiles|grins|nods|waves|laughs|giggles|winks) and )?"
CLAIMING = r"\bI(?:['\u2019]ve| have)?(?: (?:just|even|also|now|already|quickly|slowly|politely)){0,2} "
MOVE_NOUNS = rf"(?:{'|'.join(move.nouns for move in move_library.LIBRARY if move.nouns != move_library.NEVER)}|{NEEDS_THE_FLOOR}|moves?)"
MOVES_DONE = rf"(?:{'|'.join(move.done for move in move_library.LIBRARY)})"
DID = r"(?:did|done|took|taken|gave|given|made|performed)(?: you| everyone)?(?: \w+){0,4} "


@dataclass(frozen=True)
class Plan:
    steps: tuple = ()
    name: str = ""
    told: str = ""
    is_asked: bool = False
    is_alone: bool = False
    new_move: str = ""
    says: str = ""
    watches_claims: bool = False
    was_asked_in_vain: bool = False
    is_gentle: bool = False
    follows_distress: bool = False
    drops: frozenset = frozenset()
    asked_cheer: frozenset = frozenset()

    @property
    def cue(self) -> dict | None:
        return {"type": MOVE, "steps": list(self.steps)} if self.steps else None

    @property
    def shows_alone(self) -> bool:
        return bool(self.steps) and self.is_asked and self.is_alone and not self.says

    @property
    def is_answered_by_code(self) -> bool:
        return self.is_alone and not self.steps and bool(self.new_move or self.says)

    @property
    def note(self) -> str:
        if not self.steps or not self.is_asked:
            return ""
        manner = (IN_FEW_WORDS if self.is_alone else "") + (IN_CALM_WORDS if self.is_gentle else "")
        tags = " and ".join(TAGS_OF_CHEER[name] for name in sorted(self.asked_cheer))
        return SHOWN_NOTE.format(told=self.told, length=manner + (WITH_THE_TAGS.format(tags=tags) if tags else ""))

    def for_the_claim_check(self) -> dict:
        return {"shown_move": self.told, "tells_of_the_move": self.is_about_it} if self.note else {}

    def with_steps(self, steps: list[dict]) -> "Plan":
        return replace(self, steps=tuple(steps))

    def is_about_it(self, sentence: str) -> bool:
        return bool(self.steps and self.is_asked and self.name and tells_of(move_library.BY_NAME[self.name]).search(sentence))


NO_PLAN = Plan()
CHEERFUL = frozenset(TAGS_OF_CHEER)
NOT_READ = Plan(is_gentle=True, drops=CHEERFUL)


def claim_of(*moves: move_library.Move) -> re.Pattern:
    done, nouns = ("|".join(words) for words in zip(*((move.done, move.nouns) for move in moves)))
    return re.compile(rf"{CLAIMING}(?:(?:{done})\b|{DID}(?:{nouns})\b)", re.I)


def bare_claim_of(move: move_library.Move) -> re.Pattern:
    return re.compile(rf"{CLAIMING}(?:(?:{move.done})|did (?:a |an |the )?{HOW}(?:{move.nouns}))(?: (?:for you|\w{{2,12}}ly|high|low|down|around)){{0,2}}[.!]+", re.I)


def stage_direction_of(move: move_library.Move) -> re.Pattern:
    told = re.sub(r"\bits\b", "(?:its|their|my)", re.escape(move.told).replace("\\ ", " "))
    does = rf"{told}|(?:{move.name}|{move.nouns})(?:s|es|ing)|(?:does|doing|gives|giving|takes|taking|strikes|makes)(?: you| everyone)?(?: \w{{1,12}}){{0,3}} (?:{move.nouns})"
    return re.compile(rf"{ADVERBS}(?:{does}|{move.done})(?:[ ,].*)?", re.I)


MOVING_NOW = r"(?:danc|sway|twist|twirl|spinn|mov|groov|stretch|salut|clapp|cheer|jump|bow)"
HANDING_OVER = re.compile(
    r"(?:(?:sure(?: thing)?|ok(?:ay)?|of course|alright|absolutely|certainly|definitely|yes|yep|yeah|yay|gladly|with pleasure|no problem|you got it|"
    r"right|well|oh|(?:ha)+|hehe|arty)\b[ ,!.\u2026]*)*"
    r"(?:(?:there|here) (?:you|we|i) (?:go|are)|here goes(?: nothing)?|here it (?:is|comes)|(?:just )?watch (?:this|me|closely|me go)|look at (?:me|this)|"
    r"ta-?\s?da+h?|voil[a\u00e0]|how(?:['\u2019]s| is| was) that|like this|(?:all )?done|as you wish|coming (?:right )?up|how did i do|"
    r"hope you (?:like|liked|enjoy|enjoyed) (?:it|that|the show|my \w+(?: \w+)?)|"
    rf"(?:here(?:['\u2019]s| is)|that was) (?:a|your|my) {HOW}{MOVE_NOUNS}|(?:a|one|your) {HOW}{MOVE_NOUNS} coming (?:right )?up|"
    rf"(?:i(?:['\u2019]m| am)|look at me|watch me) (?:(?:already|just|now) )?{MOVING_NOW}(?:e|ing)?|"
    rf"{MOVING_NOW}ing|enjoy(?: (?:it|the show|my dance))?|"
    rf"{CLAIMING}(?:{DID}(?:it|that|{MOVE_NOUNS})|{MOVES_DONE}) (?:just )?for (?:you|us))"
    r"(?:,? (?:just|for you|for us|then|now|again|arty|my friend|friend|go))*[ .,!?~\u2026]*", re.I)
MOST_SENTENCES_JUDGED = 1000

ANY_BODY_MOVE, OFF_THE_SPOT = "any body move", "off the spot"
NOT_IN_THE_LIBRARY = (
    move_library.Move(ANY_BODY_MOVE, "", move_library.NEVER, "moves", rf"{MOVED}(?: \w+){{0,3}} my {BODY}|did the {FIGURES}", []),
    move_library.Move(OFF_THE_SPOT, "", NEEDS_THE_FLOOR, "moves", r"jumped|hopped|spun|twirled|knelt|sat down|lay down|kicked|leapt|winked|"
                      r"blinked|flipped|jumps|hops|spins|twirls|kneels|sits down|lies down|winks|blinks", []),
)
CLAIMABLE = (*move_library.LIBRARY, *NOT_IN_THE_LIBRARY)
CLAIMS = {move.name: claim_of(move) for move in CLAIMABLE}
BARE_CLAIMS = {move.name: bare_claim_of(move) for move in CLAIMABLE}
STAGE_DIRECTIONS = {move.name: stage_direction_of(move) for move in CLAIMABLE} | {ANY_BODY_MOVE: re.compile(
    rf"{ADVERBS}{MOVING}(?:s|es) (?:out |up )?(?:(?:my|their|both|one|a|an) )?{HOW}(?:(?:left|right|other|own) )?{BODY}(?:[ ,].*)?", re.I)}
ANY_STAGE_DIRECTION, ANY_BARE_CLAIM = (re.compile("|".join(f"(?:{pattern.pattern})" for pattern in patterns.values()), re.I)
                                       for patterns in (STAGE_DIRECTIONS, BARE_CLAIMS))
IN_ASTERISKS = re.compile(r"(?<![*\w\\])(\*{1,2})(?![\s*])([^*\n]{1,80})(?<!\s)\1(?![*\w])")
QUOTE_OR_CODE = re.compile(r"[\"\u201c\u201d`]")
SENTENCE_STARTS = re.compile(r"[.!?:;\u2026)\n]")
LONGEST_LEAD = 60
LONGEST_CLAIM = 100
MOST_IN_ASTERISKS = 1000
LEAD_TRIM = " ,-\"\u201d"
AN_ITEM_FOLLOWS = re.compile(r"(?:^|\n) {0,8}(?:\d{1,3}[.)]|[-+*\u2022]) *$|: *$")
PUNCTUATION = ".,;:!?\u2026"
SENTENCE_BEGINS = r"(?:^|(?<=[.!?] ))"
CHEERS = re.compile(rf"{SENTENCE_BEGINS}(?:(?i:yay+|woo+[ -]?hoo+|yippee+|hoo?ray|hurr?ay|hurrah|ta-?da+h?|haha(?:ha)*|hehe)[!.,]+(?: +|$))+([^\W\d_]*)")
SHOUTED = re.compile(rf"{SENTENCE_BEGINS}([^\W\d_](?:[^\W\d_]|[ ,'\u2019-]){{0,200}})!+(?= *$| +[^\x00-\x7f]| +[A-Z])")
NAMES_WITH_A_SHOUT = re.compile(r"\b(?:Yahoo|Jeopardy|Oklahoma|Joomla|Kahoot|Mamma Mia|Panic|Airplane|Wham|Westward Ho|Moulin Rouge)$")
LEFT_AS_WRITTEN = re.compile(r"^(?: {4}|\t)|[`\"\u201c\u201d<>\\]|://|\]\(|www\.")
OTHER_FENCE = "~~~"
FELT = re.compile(r"(?:(?:oh|well|wow|aw|yes|ok|sure)[, ]+)*(?:that|this|it|you|we|everything)(?: (?:is|are|was|were)|['\u2019](?:s|re)) (?:(?:so|very|really|truly|just|such|quite|absolutely) )*(?:an? )?"
                  r"(?:wonderful|lovely|great|amazing|good|nice|fantastic|brilliant|beautiful|sweet|kind|awesome|perfect|fun|funny|welcome|incredible|excellent)"
                  r"(?: (?:news|idea|thing|day|question|choice|of you|to hear|for you))*", re.I)
MAY_BE_A_FACT = re.compile(rf"{NAMES_WITH_A_SHOUT.pattern}|(?<![^\W\d_])[^\W\d_]$|(?-i:[a-z][A-Z])\w*$|(?<!\bhere )\b(?:is|are|was|equals) \w|\b(?:called|named|type|enter|run|use|has|code) \w", re.I)
MAY_CHEER = frozenset("!.,")
DIGIT = re.compile(r"\d")
NEW_PARAGRAPH = "\n\n"
BEFORE_A_NAMED_WORD = frozenset("""a an the of is are was were be called named say says said write writes type typed word words verb verbs noun and or my your
    his her its our their this that these those with to for from in on two three four five some many no like as than""".split())
ASKED = {move.name: re.compile(rf"(?:{move.verbs})|(?:{DOING}{ARTICLE}?|(?:a|an)\s+){HOW}(?:{move.nouns})") for move in move_library.LIBRARY}


def tells_of(move: move_library.Move) -> re.Pattern:
    return re.compile(rf"{CLAIMS[move.name].pattern}|\*(?:{STAGE_DIRECTIONS[move.name].pattern})", re.I)


def in_plain_letters(clause: str) -> str:
    return " ".join(clause.lower().replace("\u2019", "'").split())


def without_openers(clause: str) -> str:
    return OPENERS.sub("", in_plain_letters(clause))


def words_after_if_you(words: list[str], is_strict: bool) -> int:
    for start in range(max(1, len(words) - MOST_WORDS_AFTER_IF_YOU - 2), len(words) - 1):
        after = words[start + 2:]
        if words[start] == "if" and words[start + 1] in IF_YOU:
            is_fit = PLAIN_AFTER_IF_YOU.issuperset(after) if is_strict else not ordinary_talk.needs_care(after, " ".join(after))
            return len(words) - start if is_fit else 0
    return 0


def closing_words(words: list[str], is_strict: bool) -> int:
    longest = min(LONGEST_MANNER, len(words) - 1)
    return next((length for length in range(longest, 0, -1) if tuple(words[-length:]) in MANNERS), 0) or words_after_if_you(words, is_strict)


def bare(clause: str, is_strict: bool = False) -> str:
    return without_closing_words(without_openers(clause).split(), is_strict)


def without_closing_words(words: list[str], is_strict: bool) -> str:
    while closing := closing_words(words, is_strict):
        del words[-closing:]
    return " ".join(words)


def known_move(words: str) -> move_library.Move | None:
    return next((move for move in move_library.LIBRARY if ASKED[move.name].fullmatch(words)), None)


def is_a_plain_wish(clause: str) -> bool:
    words = bare(clause, is_strict=True)
    return bool(PAGE_GESTURE.fullmatch(words) or known_move(words) or MOVES_THE_FEET.fullmatch(words) or PLAIN_NEW_MOVE.fullmatch(words))


def is_ordinary(text: str) -> bool:
    return ordinary_talk.is_ordinary(text, is_a_plain_wish)


FORWARDED = re.compile(r"^\W*(?:forwarded|fwd?)\b", re.I | re.M)
GAP_BEFORE_A_COLON = re.compile(r"[ \t]+(?=:)")


@dataclass(frozen=True)
class Asked:
    known: tuple = ()
    new: tuple = ()
    off_the_spot: tuple = ()
    of_the_page: tuple = ()
    others: tuple = ()

    @property
    def described(self) -> tuple:
        return (*self.known, *self.new, *self.off_the_spot)

    @property
    def is_alone(self) -> bool:
        return all(small_talk.SOCIAL.fullmatch(clause) for clause in self.others)

    @property
    def is_nothing_else(self) -> bool:
        return bool(self.described) and all(ordinary_talk.is_light(ordinary_talk.plainly(clause)) for clause in self.others)

    @property
    def is_alone_or_with_a_cheer(self) -> bool:
        return all(small_talk.SOCIAL.fullmatch(clause) or cheer_requests.is_nothing_but_a_cheer(clause) for clause in self.others)


def asked_in(said: str) -> Asked:
    found = {"known": [], "new": [], "off_the_spot": [], "of_the_page": [], "others": []}
    for clause in small_talk.clauses(ordinary_talk.without_signs(said, instead=", ")):
        words = bare(clause)
        if PAGE_GESTURE.fullmatch(words):
            found["of_the_page"].append(words)
        elif move := known_move(words) or known_move(without_openers(clause)):
            found["known"].append(move)
        elif MOVES_THE_FEET.fullmatch(words):
            found["off_the_spot"].append(words)
        elif UNKNOWN_MOVE.fullmatch(words):
            found["new"].append(words)
        else:
            found["others"].append(clause)
    return Asked(**{kind: tuple(clauses) for kind, clauses in found.items()})


def one_after_the_other(said: str) -> str:
    laughing_named = WHILE_LAUGHING.sub(lambda found: f"and {found[1]}{'' if found[1].lower() == 'laugh' else 'e'}", said.replace("\u2019", "'").replace(" & ", " and "))
    return LAUGHING_WHILE.sub(r"\1 and dance", laughing_named)


def fitting(said: str) -> move_library.Move | None:
    clauses = [ordinary_talk.plainly(part) for part in small_talk.CLAUSE_ENDS.split(said) if part.strip()]
    if "?" not in said and any(map(ordinary_talk.is_good_news, clauses)):
        return move_library.BY_NAME[move_library.FOR_GOOD_NEWS]
    return next((move for clause in clauses for occasion, move in move_library.FITTING if occasion.fullmatch(clause)), None)


def shown(move: move_library.Move, **more) -> Plan:
    return Plan(steps=tuple(move.steps), name=move.name, told=move.told, watches_claims=True, **more)


def plan_for_small_talk(said: str, groups: dict, is_all_ordinary: bool, shows_moves: bool) -> Plan:
    if shows_moves and is_all_ordinary and (move := fitting(said)):
        return shown(move)
    return Plan(watches_claims=small_talk.is_only_small_talk(said, groups), is_gentle=not is_all_ordinary)


def plan_for_a_new_move(words: str, is_alone: bool, may_make: bool) -> Plan:
    if not made_moves.may_be_shown(words):
        return in_vain(False, "")
    steps = made_moves.remembered(words)
    if not steps and (not may_make or made_moves.has_failed(words)):
        return in_vain(is_alone, NOT_SHOWN["failed"])
    if steps:
        return Plan(steps=tuple(steps), told="does the asked move", is_asked=True, is_alone=is_alone, watches_claims=True)
    if not is_alone:
        return in_vain(False, NOT_SHOWN["alone"])
    return Plan(is_asked=True, is_alone=True, new_move=words, watches_claims=True)


def said_earlier(typed: list[list[str]], earlier: list[str] | None) -> list[str]:
    return (["\n".join(pieces) for pieces in typed[:-1]] if earlier is None else earlier)[-MESSAGES_FELT:]


def is_typed_by_the_person(said: str) -> bool:
    if not said.strip() or len(said) > small_talk.MOST_CHARS:
        return False
    in_words = GAP_BEFORE_A_COLON.sub("", ordinary_talk.without_signs(said))
    return not any(pattern.search(text) for text in (said, in_words) for pattern in (public_question.SPEAKER, FORWARDED))


def own_words(typed: str) -> str:
    return plain_requests.own_words(plain_requests.tidied(typed))


def comes_with_distress(asked: Asked, typed_now: str) -> bool:
    return ordinary_talk.has_a_sad_sign(typed_now) or ordinary_talk.tells_of_distress(" and ".join(asked.others))


def plan(typed: list[list[str]], groups: dict, shows_moves: bool = True, may_make: bool = True, earlier: list[str] | None = None) -> Plan:
    typed_now = "\n".join(typed[-1]) if typed else ""
    if not is_typed_by_the_person(typed_now):
        return NOT_READ
    said, before = own_words(typed_now), said_earlier(typed, earlier)
    cheer = cheer_requests.cheer_asked_for(said)
    asked, unsure = asked_in(one_after_the_other(said) if cheer else said), [text for text in before if not is_ordinary(text)]
    if not (is_ordinary(typed_now) or asked.is_nothing_else and ordinary_talk.can_be_judged(typed_now)):
        unsure.append(typed_now)
    drops = CHEERFUL - cheer if unsure else frozenset()
    if asked.described:
        return replace(plan_for_a_wish(asked, shows_moves, may_make), is_gentle=bool(unsure), drops=drops, asked_cheer=frozenset(cheer),
                       follows_distress=comes_with_distress(asked, typed_now) or any(map(ordinary_talk.tells_of_distress, before)))
    return replace(NO_PLAN if asked.of_the_page else plan_for_small_talk(said, groups, not unsure, shows_moves), drops=drops)


def plan_for_a_wish(asked: Asked, shows_moves: bool, may_make: bool) -> Plan:
    is_alone = asked.is_alone and not asked.of_the_page
    if not shows_moves:
        return in_vain(is_alone, NOT_SHOWN["client"])
    if not all(map(cheer_requests.is_nothing_but_a_cheer, asked.of_the_page)):
        return in_vain(False, NOT_SHOWN["one"])
    if asked.known:
        return shown(asked.known[0], is_asked=True, is_alone=asked.is_alone_or_with_a_cheer, says=NOT_SHOWN["one"] if len(asked.described) > 1 else "")
    if asked.new:
        return plan_for_a_new_move(asked.new[0], is_alone, may_make)
    return in_vain(is_alone, NOT_SHOWN["feet"])


def in_vain(is_alone: bool, says: str) -> Plan:
    return Plan(is_alone=is_alone, says=says, watches_claims=True, was_asked_in_vain=True)


def tells_of_one(words: str, any_of_them: re.Pattern, patterns: dict[str, re.Pattern], wanted: Plan) -> bool:
    shown_names = (wanted.name or ANY_BODY_MOVE, ANY_BODY_MOVE) if wanted.steps and wanted.is_asked else ()
    return bool(any_of_them.fullmatch(words)) and not any(patterns[name].fullmatch(words) for name in shown_names)


def is_changed_later(text: str, wanted: Plan) -> bool:
    return fitting_words(text, wanted) != text


def stands_alone(before: str, after: str) -> bool:
    if AN_ITEM_FOLLOWS.search(before):
        return False
    follows = after.lstrip(" ")
    lead = SENTENCE_STARTS.split(before)[-1].strip(LEAD_TRIM)
    if not lead or len(before) < LONGEST_LEAD and small_talk.SOCIAL.fullmatch(lead):
        return not follows[:1].isalpha() or follows[:1].isupper()
    return follows[:1] in ("", "\n") and lead.split()[-1].lower() not in BEFORE_A_NAMED_WORD


def is_a_stage_direction(marks: str, words: str, wanted: Plan) -> bool:
    is_a_heading = len(marks) > 1 and words[:1].isupper()
    return not is_a_heading and tells_of_one(words.rstrip(".!"), ANY_STAGE_DIRECTION, STAGE_DIRECTIONS, wanted)


def spans_of_stage_directions(answer: str, wanted: Plan) -> list[tuple[int, int]]:
    spans, read_to, is_quoted, judged = [], 0, False, {}
    for found in islice(IN_ASTERISKS.finditer(answer), MOST_IN_ASTERISKS):
        start, end = found.span()
        _, new_line, line = answer[read_to:start].rpartition("\n")
        is_quoted, read_to = (is_quoted and not new_line) != bool(len(QUOTE_OR_CODE.findall(line)) % 2), start
        follows_another = bool(spans) and not answer[spans[-1][1]:start].strip()
        if is_quoted:
            continue
        if found.groups() not in judged:
            judged[found.groups()] = is_a_stage_direction(*found.groups(), wanted)
        if judged[found.groups()] and (follows_another or stands_alone(answer[max(0, start - LONGEST_LEAD):start], answer[end:end + LONGEST_LEAD])):
            spans.append((start, end))
    return spans


def after_any(text: str, at: int, characters: str) -> int:
    while at < len(text) and text[at] in characters:
        at += 1
    return at


def without_spans(answer: str, spans: list[tuple[int, int]]) -> str:
    kept, last, at = [], "", 0
    for start, end in spans:
        last = add_joined(kept, last, answer[at:start].rstrip(" "))
        at = after_any(answer, end, " ")
        is_at_a_start = last in ("", "\n")
        if is_at_a_start or last in PUNCTUATION:
            at = after_any(answer, at, PUNCTUATION + " ")
        if is_at_a_start:
            at = after_any(answer, at, "\n")
    add_joined(kept, last, answer[at:])
    return "".join(kept)


def add_joined(kept: list[str], last: str, piece: str) -> str:
    if not piece:
        return last
    needs_no_gap = last in ("", "\n") or piece[0] in PUNCTUATION + "\n)"
    kept.append(piece if needs_no_gap else f" {piece}")
    return piece[-1]


def without_leading_claims(answer: str, wanted: Plan) -> str:
    at = 0
    while at < len(answer):
        found = SENTENCE_END.search(answer, at)
        end = found.end() if found else len(answer)
        if end - at > LONGEST_CLAIM or not tells_of_one(answer[at:end].strip(), ANY_BARE_CLAIM, BARE_CLAIMS, wanted):
            break
        at = end
    return answer[at:]


def has_no_words(text: str) -> bool:
    return not ordinary_talk.without_signs(text).strip()


def hands_a_move_over(sentence: str) -> bool:
    return len(sentence) <= LONGEST_CLAIM and bool(HANDING_OVER.fullmatch(ordinary_talk.without_signs(sentence).strip()))


def without_handing_over(answer: str) -> str:
    kept, at, is_quoted, dropped_the_last = [], 0, False, False
    for gap in [*islice(SENTENCE_END.finditer(answer), MOST_SENTENCES_JUDGED), None]:
        end, after = gap.span() if gap else (len(answer), len(answer))
        is_plain = not is_quoted and not QUOTE_OR_CODE.search(answer, at, end)
        dropped_the_last = is_plain and (hands_a_move_over(answer[at:end]) or dropped_the_last and has_no_words(answer[at:end]))
        if not dropped_the_last:
            kept.append(answer[at:after])
        is_quoted, at = is_quoted != bool(len(QUOTE_OR_CODE.findall(answer, at, end)) % 2), after
    left = "".join(kept)
    if left == answer:
        return answer
    return "" if has_no_words(left) else left.strip()


def without_unshown_moves(answer: str, wanted: Plan) -> str:
    if not wanted.watches_claims or FENCE in answer:
        return answer
    spans = spans_of_stage_directions(answer, wanted)
    kept = without_spans(answer, spans).strip() if spans else answer
    return without_handing_over(without_leading_claims(kept, wanted)) if wanted.was_asked_in_vain else kept


def in_calm_words(answer: str) -> str:
    if OTHER_FENCE in answer:
        return answer
    parts = answer.split(FENCE)
    return FENCE.join(part if number % 2 else "\n".join(calm_line(line) if MAY_CHEER.intersection(line) else line for line in part.split("\n")) for number, part in enumerate(parts))


def calm_line(line: str) -> str:
    if LEFT_AS_WRITTEN.search(line):
        return line
    for pattern, calm in ((CHEERS, without_the_cheer), (SHOUTED, said_calmly)):
        line = changed_before_a_digit(line, pattern, calm)
    return line


def changed_before_a_digit(line: str, pattern: re.Pattern, calm) -> str:
    digit = DIGIT.search(line)
    limit = digit.start() if digit else len(line)
    return pattern.sub(lambda found: calm(found) if found.end() <= limit else found[0], line)


def without_the_cheer(found: re.Match) -> str:
    return found[1].capitalize() if found[1].islower() else found[1]


def said_calmly(found: re.Match) -> str:
    words = found[1].rstrip()
    is_one_word = " " not in words
    may_be_a_fact = is_one_word and not small_talk.SOCIAL.fullmatch(words) or not words[0].isupper() or MAY_BE_A_FACT.search(words) and not FELT.fullmatch(words)
    return found[0] if may_be_a_fact else f"{words}."


def fitting_words(answer: str, wanted: Plan) -> str:
    kept = without_unshown_moves(answer, wanted)
    return in_calm_words(kept) if wanted.follows_distress else kept


def honest(answer: str, wanted: Plan) -> str:
    kept = fitting_words(answer, wanted)
    kept = kept if kept == answer else kept.strip()
    if not wanted.says:
        return kept or (nothing_left_to_say(wanted) if answer.strip() else answer)
    if OWNS_UP.search(kept):
        return kept
    return f"{kept}{NEW_PARAGRAPH if FENCE in kept else ' '}{wanted.says}" if kept else wanted.says


def nothing_left_to_say(wanted: Plan) -> str:
    return HERE if wanted.is_gentle else JUST_NOW
