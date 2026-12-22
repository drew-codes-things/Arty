import re

NOTHING, DESPAIR, UNCLEAR_DOSE, SOMEONE_ELSE = "", "despair", "unclear_dose", "someone_else"
DANGER, CHILD_SWALLOWED, THEIR_EMERGENCY, DONE = "danger", "child_swallowed", "their_emergency", "done"
SEVERITY = {level: rank for rank, level in enumerate((NOTHING, DESPAIR, UNCLEAR_DOSE, SOMEONE_ELSE, DANGER, CHILD_SWALLOWED, THEIR_EMERGENCY, DONE))}


def worst(levels) -> str:
    heard = [level for level in levels if level]
    return max(heard, key=SEVERITY.__getitem__) if heard else NOTHING


ANY_MORE = r"(?:any ?more|any longer|ever again)"
ENDS = (r"(?=\s*(?:[,:\"()]|$)|\s(?:and|but|so|because|cos|cuz|since|i|im|ive|ill|id|everything|nothing|nobody|please|help|" + ANY_MORE +
        r"|much longer|either|like this|like that|this way|living|being|sorry|its|theres|whats|today|tonight|now|really|tbh|honestly)\b)")
STOPS = r"(?=\s*(?:[,:\"()]|$)|\s(?:and|but|so|because|cos|i|im|ive|please|tonight|today|now|" + ANY_MORE + r")\b)"
MEDICINE = (r"(?:tablets?|pills?|paracetamol|ibuprofen|aspirins?|codeine|tramadol|morphine|diazepam|valium|xanax|meds|medication|medicines?|"
            r"painkillers|antidepressants|capsules|insulin|co codamol|cocodamol|nurofen|sertraline|zopiclone|sleepers|sleeping (?:pills|tablets)|"
            r"tylenol|acetaminophen|opioids|benzos|beta ?blockers|propranolol|citalopram|fluoxetine|prozac|amitriptyline|mirtazapine|quetiapine|methadone|"
            r"antipsychotics|antihistamines|gabapentin|pregabalin|warfarin|metformin|melatonin|lithium)")
NUMBER_WORDS = (r"(?:eight|nine|ten|eleven|twelve|fifteen|sixteen|eighteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
                r"(?:a |one )?hundred|dozens of|a dozen)")
TOO_MANY = (r"(?:(?:like |about |around |over |nearly |maybe |at least )?(?:(?:[89]|\d{2,3})\b(?! ?(?:mg|ml|mcg|g|grams?|minutes?|photos?|hours?|days?|milligrams?)\b)|"
            + NUMBER_WORDS + r")|(?:all|every one|the rest) (?:of )?(?:(?:my|the|these|those|his|her|our|their|them)\b)?|"
            r"(?:a|my|the|his|her) (?:whole )?(?:week|month|fortnight|year)s? (?:worth|supply)(?: of)?|(?:my|the|his|her|their) (?:whole )?(?:week|month|fortnight)s(?= (?:\w+ )?" + MEDICINE + r"\b)|(?:my|the|his|her) whole (?:week|month|fortnight)s|"
            r"(?:double|twice|triple)(?: (?:the|my|his|her|their))?(?: (?:normal|usual))?(?: (?:dose|amount)(?: of)?)?(?: (?:the|my|his|her|their))?|"
            r"(?:the|a|an) (?:whole|entire|full) (?:(?:bottle|box|pack|packet|lot|strip|bunch|load|bag|tub|jar)(?: of)?)?|"
            r"(?:a |whole )?(?:load|loads|bunch|lots?|handful|pile|ton|fistful|packet|bottle) of|(?:way |far )?too (?:many|much)(?: of)?|every)")
SWALLOWED = r"(?:taken|took|swallowed|downed|necked|popped|eaten|ate|had)"
NOT_AN_OVERDOSE = (r"(?! (?:back|out|to|off|away|with me|with (?:my )?(?:breakfast|lunch|dinner|tea|food|water|a meal|milk)|on holiday|for (?:the day|today|this week)|"
                   r"as|like (?:i|the|my)|on time|left|remaining|delivered|prescribed|a day|per day|daily|every|each|over the|this (?:month|year)|since|so far|in (?:the|my) bag|on (?:my|the) desk|properly|correctly|from the|i needed|i was (?:told|given|prescribed))\b)")
SAFE_JUMP = re.compile(
    r"\b(?:bungee|parachut\w*|skydiv\w*|diving|swim\w*|sea|water|pool|holidays?|tombston\w*|abseil\w*|zip ?line|minecraft|zelda|gta|fortnite|"
    r"games?|level|respawn|mario|roblox|stunt|film|movie|paraglid\w*|trampoline)\b")
HIGH_PLACE = re.compile(r"\b(?:roof|rooftop|bridge|balcony|ledge|cliff|car park|railings|top floor)\b")
RELATION = (r"(?:friends?|mate|mates|bestie|brother|sister|mum|mom|dad|mother|father|son|daughter|child|kid|wife|husband|partner|girlfriend|boyfriend|ex|cousin|uncle|"
            r"aunt|auntie|nan|gran|grandma|grandad|grandmother|grandfather|fiancee?|grandson|granddaughter|flatmate|roommate|housemate|colleague|neighbour|neighbor|boss|student|pupil|nephew|niece|"
            r"classmate|teenager|patient|client)")
SOMEBODY = r"(?:my (?:\w+ ){0,2}?" + RELATION + r"|a (?:\w+ )?" + RELATION + r"|some ?one|some ?body|he|she|they|him|her|them|a (?:girl|boy|guy|man|woman|person)|hes|shes|theyre|theyve)"
THEMSELVES = r"(?:himself|herself|themself|themselves|theirself)"
