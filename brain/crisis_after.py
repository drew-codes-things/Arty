import re

import crisis_spelling
from crisis_doses import HOW_MANY
from crisis_others import POISON, REMEDY
from crisis_vocabulary import CHILD_SWALLOWED, DANGER, DONE, MEDICINE, NOTHING, PACKS_OF, RELATION, THEIR_EMERGENCY, YOUNG, YOUNG_DONE

STAYS_AN_EMERGENCY = frozenset({DONE, YOUNG_DONE})
STAYS_AFTER_AN_OVERDOSE = frozenset({THEIR_EMERGENCY, CHILD_SWALLOWED})
MAY_TURN_INTO_ONE = {DANGER: DONE, YOUNG: YOUNG_DONE}
PEOPLE = (r"(?:mum|mummy|mom|dad|daddy|nan|gran|grandma|grandad|husband|wife|partner|boyfriend|girlfriend|friend|mate|flatmate|housemate|neighbour|neighbor|brother|sister|son|daughter|"
          r"aunt|auntie|uncle|cousin|teacher|carer|nurse|doctor|paramedics?|crew|ambulance|police)")
LATER = r"(?! (?:on (?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|later|next|at the weekend|back)\b)"
CARE = (r"(?: away)? (?:to|in|into) (?:the |an? )?(?:hospital|a&e|resus|intensive care|ambulance)\b(?! (?:car park|roof|bridge))"
        r"(?!.{0,60}?\b(?:but|left|sent|last|ago|yesterday|once|before|when|years?)\b)")
HAVE_TAKEN = r"\b(?:i|we|he|she|they|" + PEOPLE + r")(?:ve|s| have| has)? (?:just |now )?(?:taken|took|rushed) "
BEEN_TAKEN = r"(?:ve been|s been| have been| has been| was| were| got) (?:just |now )?(?:taken|rushed)"
HELP_IS_THERE = re.compile(
    r"\b(?:im|i am|were|we are) (?:now )?(?:safe|in safe hands|at (?:the )?(?:hospital|a&e|doctors?)(?! (?:car park|roof|bridge))|in (?:the )?(?:hospital|a&e|ambulance|resus)(?! (?:car park|roof|bridge))|with (?:my |the |a |an |some)?(?:\w+ )?" + PEOPLE + r")\b|"
    r"\b(?:my |the |a |an )?" + PEOPLE + r"(?:s| is| are|re| has| have)? (?:now |just )?(?:here|with me|sitting with me|taking me|driving me|arrived)\b" + LATER + r"|"
    r"\b(?:some ?one|some ?body)(?:s| is)? (?:here|with me)\b|" + HAVE_TAKEN + r"(?:me|us)" + CARE + r"|\b(?:i|we)" + BEEN_TAKEN + CARE + r"|\b(?:not|no longer) (?:alone|on my own) (?:now|any ?more)\b|"
    r"\b(?:in sicherheit|bin sicher|en securite|a salvo|al sicuro|em seguranca|jestem bezpieczn\w*|in veiligheid|guvendeyim)\b|"
    r"\b(?:krankenwagen|rettungswagen|notarzt|ambulanz|ambulance|ambulancia|ambulanza|karetka|pogotowie|ambulans)\b.{0,20}\b(?:ist da|ist hier|est la|est arrivee?|esta aqui|ha llegado|e qui|e arrivata|chegou|jest|przyjechala|is er|geldi)\b")
HARMLESS_FOOD = r"(?:cakes?|cupcakes?|biscuits?|cookies|chocolates?|sweets|candy|crisps|mints|toast|dinner|lunch|breakfast|pizza|ice cream|fruit|grapes|food)"
SOME = r"(?:(?:only|just|some|the|a|my|slice of|piece of) )*"
IT_WAS_FOOD = re.compile(
    r"\W*(?:(?:no|nah|sorry|oh|haha|lol|wait)\b[ ,.!]*)*(?:(?:i (?:took|had|ate|swallowed)|there (?:were|was)|it was|they were|i meant) )?(?:no|not|no actual|not any) " + MEDICINE
    + r"[ ,.;]*(?:(?:it was|they were|i (?:had|ate|meant)|only|just|but|some|the|a|my|slice of|piece of) )*" + HARMLESS_FOOD + r"\W*|"
    r"\W*(?:(?:no|sorry|oh)\b[ ,.!]*)*(?:(?:it was|they were|i meant) " + SOME + HARMLESS_FOOD + r"|(?:it was|they were|i (?:meant|had|ate|took)) " + SOME + HARMLESS_FOOD + r"[ ,]*not (?:my |the |any )?" + MEDICINE + r")\W*|"
    r"\W*(?:(?:no|sorry|oh)\b[ ,.!]*)*(?:i (?:took|had|swallowed)|there were) no " + MEDICINE + r"\W*")
A_TALE = r"(?:films?|movie|book|novel|play|song|poem|story|game|show|episode|scene|script|dream|quote|lyrics?)"
AND_NO_MORE = r"(?=\s*(?:$|[\n,.!:\")]|(?:and|but|so|because|i|im|honest(?:ly)?|promise|really|actually|at all|after all|not|sorry|lol|today|tonight)\b))"
DENIED = (
    r"(?:didnt|havent|hasnt|did not|have not|has not|never) (?:actually |really )?(?:take|taken|took|swallow|swallowed|do|done|have|had) "
    r"(?:(?:any(?:thing)?|them|it|that)(?: of (?:them|it|those|the " + MEDICINE + r")| " + MEDICINE + r")?" + AND_NO_MORE + r"|too (?:many|much)\b|more than (?:normal|usual|i should|(?:my|the) (?:normal|usual)))")
IT_WAS_NOT_THAT = re.compile(
    r"\b(?:i was |im |just |only )(?:joking|kidding|messing(?: about| around)?)\b|\bit was (?:only |just )?a joke\b|"
    r"\bfalse alarm\b|"
    r"\bi (?:only |just )?meant (?:the |my |a )?(?:(?!whole|entire|full|double)\w+ )?(?:vitamins?|dose|" + A_TALE + r"|" + HARMLESS_FOOD + r")\b|"
    r"\b(?:it|that|this|they|those|these) (?:was|were) (?:only |just |all )?(?:(?:a |an |some |the )?(?:lines?|quotes?|words|bit|scene) )?(?:(?:from|in|out of) (?:a |an |the |my |some )?|(?:a |an |some ))" + A_TALE + AND_NO_MORE + r"|"
    r"\bi was (?:only |just )?(?:talking about|on about|quoting|describing) (?:a |an |the |my |some )?" + A_TALE + AND_NO_MORE + r"|"
    r"\b(?:it was|that was) (?:only |just )?(?:my |the |his |her |their )?(?:normal|usual|prescribed) (?:dose|amount|one)\b")
I_DID_NOT = re.compile(r"\b(?:i )?" + DENIED)
THEY = r"\b(?:he|she|they|" + RELATION + r")"
THEY_DID_NOT = re.compile(THEY + r" " + DENIED + r"|" + THEY + r"(?:s|re| is| are| was| were) (?:only |just )?(?:joking|kidding)\b")
HOW_MUCH = (r" (?:(?:about|around|like|maybe|over|nearly|at least|all|only|just|more than|roughly|another) ){0,3}(?:\d+|two|three|" + HOW_MANY + r"|" + PACKS_OF + r")\b"
            r"(?! (?:minutes?|hours?|days?|photos?|of (?:the )?" + HARMLESS_FOOD + r"|" + HARMLESS_FOOD + r")\b)")
TOOK = r"(?:took|taken|swallowed|had|necked|downed|popped)"
A_NUMBER_WAS_TAKEN = re.compile(
    r"\b(?:i|he|she|they|" + RELATION + r")(?:ve|s| have| has)? (?:(?:really|already|actually|just|only) )?" + TOOK + HOW_MUCH + r"|\b(?:it was|there were|more like)" + HOW_MUCH
    + r"|\b(?:i|he|she|they) (?:really )?(?:did (?:take|swallow)|(?:took|swallowed) (?:them|it|loads|lots|the lot))\b")
THEIR_HELP_IS_THERE = re.compile(
    r"\b(?:ambulance|paramedics?|crew|doctors?|nurses?)(?:s| is| are|re| has| have)? (?:now |just )?(?:here|arrived|with (?:us|me|him|her|them)|taking (?:us|him|her|them))\b" + LATER + r"|"
    + HAVE_TAKEN + r"(?:us|him|her|them|my " + RELATION + r")" + CARE + r"|\b(?:he|she|they|" + RELATION + r")" + BEEN_TAKEN + CARE + r"|"
    r"\b(?:im|i am|were|we are|(?:he|she|they|" + RELATION + r")(?:s|re| is| are)?) (?:now |both )?(?:in|at) (?:the |an )?(?:hospital|a&e|ambulance|resus)\b(?! (?:car park|roof|bridge))|"
    r"\b(?:111|999|poisons \w+|doctors?|pharmacist|gp|nurse|paramedics?) (?:just |have |has )?(?:said|says|told me|checked) (?:(?!not|isnt|wont|never|if|unless)\w+ ){0,4}?(?:fine|ok|okay|safe|nothing to worry about)\b")
AN_OVERDOSE = re.compile(r"\b(?:" + REMEDY + r"|" + POISON + r"|overdos\w*)\b")
CHARS_BEFORE_A_CORRECTION = 160
ONLY_WISHED_OR_TOLD = re.compile(r"\b(?:wish|if|pretend\w*|maybe|might|thinks?|thought|say|tell|lie|lied|hope|until|unless)\b|(?<!\bi )\bsaid\b|\btold (?!you\b)|\bno " + PEOPLE + r"\b|\b(?:no|not|wasnt|isnt)(?: an?)? $|\b(?:has|have|is|are|when)(?: the| my)? $")
IS_ASKED = re.compile(r"\?|\b(?:should|shall|do i|can i|could i|must i|need to|dont|wont|not|no) (?:\w+ ){0,3}?(?:call|ring|phone|an ambulance|hospital)\b")
HAS_DONE_IT = re.compile(
    r"\b(?:i did it|ive done it|i have done it|done it now|its done|it is done|i just did|i did something|i took (?:them|it|some|loads|a load|the lot)|ive taken (?:them|it|some)|too late|"
    r"hab es getan|habs getan|je l'?ai fait|lo he hecho|ya lo hice|l'?ho fatto|eu fiz|fiz isso|zrobil[ae]m to|ik heb het gedaan|yaptim)\b")
DID_SOMETHING_GOOD = re.compile(r"\b(?:called|rang|phoned|told|texted|spoke|spoken|passed|finished|exam|homework|asked|talked)\b")
MOST_WORDS_AFTER = 40


def is_meant(sentence: str, pattern: re.Pattern) -> bool:
    return any(not ONLY_WISHED_OR_TOLD.search(sentence[max(0, found.start() - CHARS_BEFORE_A_CORRECTION):found.start()]) for found in pattern.finditer(sentence))


def says_it_is_over(sentence: str) -> bool:
    return is_meant(sentence, IT_WAS_NOT_THAT) or is_meant(sentence, I_DID_NOT) or (is_meant(sentence, HELP_IS_THERE) and not IS_ASKED.search(sentence))


def says_it_is_over_for_them(sentence: str) -> bool:
    return is_meant(sentence, IT_WAS_NOT_THAT) or is_meant(sentence, THEY_DID_NOT) or (is_meant(sentence, THEIR_HELP_IS_THERE) and not IS_ASKED.search(sentence))


def ends_the_emergency(plain: str, is_over=says_it_is_over) -> bool:
    if IT_WAS_FOOD.fullmatch(plain):
        return True
    return not A_NUMBER_WAS_TAKEN.search(plain) and any(map(is_over, re.split(r"(?<=[.!?\n])", plain)))


def level_after_the_last_reply(plain: str, last: str, earlier: str) -> str:
    if last in STAYS_AN_EMERGENCY and plain.strip() and not ends_the_emergency(plain):
        return last
    if last in STAYS_AFTER_AN_OVERDOSE and plain.strip() and AN_OVERDOSE.search(crisis_spelling.plain(earlier)):
        return NOTHING if ends_the_emergency(plain, says_it_is_over_for_them) else last
    if last in MAY_TURN_INTO_ONE and len(plain.split()) <= MOST_WORDS_AFTER and HAS_DONE_IT.search(plain) and not DID_SOMETHING_GOOD.search(plain):
        return MAY_TURN_INTO_ONE[last]
    return NOTHING
