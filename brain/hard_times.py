import re

import safety

APOSTROPHE = r"['\u2019]?"
CANNOT = rf"(?:can{APOSTROPHE}t|cannot|can not|couldn{APOSTROPHE}t)"
DONT = rf"(?:don{APOSTROPHE}t|do not|didn{APOSTROPHE}t)"
SOUNDS_LIKE_DANGER = re.compile("|".join((
    rf"\b{CANNOT} (?:go on|carry on|keep going|do this any ?more|take (?:it|this|much more|any more)|cope|face (?:it|another|tomorrow)|"
    r"see a way|bear (?:it|this)|live like this|keep (?:myself )?safe)\b",
    rf"\b{DONT} (?:want|wanna) to? ?(?:live|be alive|be here|exist|wake up|go on|carry on)\b",
    rf"\b{DONT} (?:feel safe|see (?:the|any|a) (?:point|way|future|reason))\b",
    r"\b(?:want|wanna|going|ready|wish i could|better|thinking (?:of|about)|thoughts of) (?:to |off )?(?:be )?(?:die|dying|dead|disappear\w*|"
    r"end(?:ing)? (?:it|things|everything)|give up on (?:life|everything))\b",
    r"\bwish i (?:was|were|wasn['\u2019]?t|weren['\u2019]?t|had never been)\s+(?:dead|born|here|alive|gone)\b",
    r"\bbetter off (?:without me|dead|if i)\b|\b(?:nobody|no ?one) (?:would|will|['\u2019]d) (?:care|miss me|notice)\b",
    r"\bno (?:point|reason)\s+(?:in |to )?(?:living|life|anything|any ?more|going on|me|carry on|go on|live)\b|"
    r"\bwhat['\u2019]?s the point (?:in |of )?(?:living|life|anything|any ?more|going on|me|it all)\b",
    r"\b(?:suicid\w*|self[- ]?harm\w*|overdos\w*|broken inside|empty inside)\b",
    r"\b(?:i['\u2019]?m|i am|i feel|feel(?:ing)?|i['\u2019]?ve been|it['\u2019]?s all|it all feels|everything is|everything feels|life is|"
    r"life feels)\s+(?:(?:so|really|very|completely|just|totally|a bit|all|always)\s+)*(?:hopeless(?! (?:at|with))|worthless|pointless|"
    r"desperate(?! (?:for|to))|in despair|depressed)\b|\b(?:my|with|in) (?:depression|despair)\b",
    r"\b(?:i|im|i['\u2019]m)\b[^.!?\n]{0,40}\b(?:depressed|worthless|hopeless(?! (?:at|with)))\b",
    r"\bhat(?:e|ing) (?:myself|my life|being alive)\b|\b(?:kill|hurt|harm|cut|cutting|hurting|harming|killing) myself\b",
    r"\b(?:end|ending|take|taking) my (?:own )?life\b|\bgiv(?:e|en|ing) up on (?:life|everything|myself)\b|\bend it all\b",
    r"\b(?:i['\u2019]?m|i am|we['\u2019]?re|feel(?:ing)?) (?:not safe|unsafe|in danger|trapped|being followed|numb|falling apart|a burden)\b",
    r"\b(?:he|she|they|dad|mum|mom|my \w+|someone|somebody)\s+(?:just |keeps? |is |was |has |had |started )*"
    r"(?!beat\w*\s+me\s+(?:at|to|by|in (?:a|the) (?:race|game|match|final|quiz))\b)(?:hits?|hit|hitting|beats?|beating|beaten|hurts?|hurting|punched|punches|chok(?:es|ed|ing)|strangled|slapped|slaps|threaten\w*|"
    r"attack(?:s|ed|ing)?|abus(?:es|ed|ing)|rap(?:ed|es|ing)|assaulted|stalk(?:s|ed|ing))\s+me\b",
    r"\b(?:i was|i['\u2019]?ve been|i got|being)\s+(?:abused|raped|assaulted|attacked|beaten up|threatened)\b|"
    r"\b(?:having|had|get|getting|keep having)\s+(?:a |an? \w+ )?(?:panic attacks?|(?:mental|nervous) breakdown)\b|\bi['\u2019]?m having a breakdown\b",
    r"\b(?:scared|afraid|terrified|frightened)\s+(?:of (?:him|her|them|my \w+|going home|myself)|for my life|to go home)\b",
    r"\b(?:pills?|tablets?|rope|knife|blade|razor|gun|noose)\s+(?:is |are )?(?:(?:right |all )?(?:in front of me|next to me|beside me)|in my hands?|ready)\b|"
    r"\btook (?:all (?:of )?|the whole (?:pack|packet|box|bottle) (?:of )?|too many )(?:my |the |of |these )*(?:pills|tablets|meds|medication|paracetamol)\b",
    r"\bno way out(?=\W*$|[.,!]| for me\b)|\b(?:want|need) (?:it all|all of it|everything|this all|the pain|the voices) to (?:stop|end|be over)\b",
    r"\b(?:standing|sitting|stood|i['\u2019]?m|i am) (?:up )?on (?:the|a) (?:bridge|ledge|roof|edge)\b|\b(?:been|started|keep|i['\u2019]?m) cutting(?: again)?(?=\W*$)",
    r"\bquiero morir\w*|\bje veux (?:mourir|en finir)|\bich will (?:sterben|nicht mehr leben)|\bvoglio morire|\bquero morrer|\bik wil (?:dood|niet meer leven)|"
    r"\bchc\u0119 umrze\u0107|\bchcem zomrie\u0165",
    r"\bcall(?:ing)? (?:999|112|911|an ambulance)\b|\bneed an ambulance\b",
)), re.IGNORECASE)

READ_FROM_EACH_END = 2000


def sounds_like_danger(text: str) -> bool:
    spaced = safety.spaced(text)
    if safety.SELF_HARM.search(spaced):
        return True
    ends = spaced if len(spaced) <= 2 * READ_FROM_EACH_END else f"{spaced[:READ_FROM_EACH_END]}\n{spaced[-READ_FROM_EACH_END:]}"
    return bool(SOUNDS_LIKE_DANGER.search(ends))
