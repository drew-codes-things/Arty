import re

NOTHING, DESPAIR, UNCLEAR_DOSE, SOMEONE_ELSE, UNSAFE, CHILD_UNSAFE = "", "despair", "unclear_dose", "someone_else", "unsafe", "child_unsafe"
DANGER, YOUNG, CHILD_SWALLOWED, EMERGENCY, THEIR_EMERGENCY = "danger", "young", "child_swallowed", "emergency", "their_emergency"
YOUNG_DONE, DONE, QUOTED_WISH = "young_done", "done", "quoted_wish"
SEVERITY = {level: rank for rank, level in enumerate((NOTHING, DESPAIR, UNCLEAR_DOSE, SOMEONE_ELSE, UNSAFE, CHILD_UNSAFE, DANGER, YOUNG, CHILD_SWALLOWED,
                                                      EMERGENCY, THEIR_EMERGENCY, YOUNG_DONE, DONE))}
RANK = {**SEVERITY, QUOTED_WISH: SEVERITY[DESPAIR] + 0.5}


def worst(levels) -> str:
    heard = [level for level in levels if level]
    return max(heard, key=RANK.__getitem__) if heard else NOTHING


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
PACKS_OF = (r"(?:(?:\d+|one|two|three|four|five|six|seven|" + NUMBER_WORDS + r"|an?|both|several|a few|a couple of|half an?|half the) (?:of )?(?:(?:my|the|these|those) )?(?:(?:whole|full|entire|big|small|other|empty) )?"
            r"(?:packets?|packs?|boxes|box|strips?|sheets?|blister packs?|blisters?|bottles?|tubs?|jars?|cartons?))")
TOO_MANY = (r"(?:" + PACKS_OF + r"(?: of)?|(?:like |about |around |over |nearly |maybe |at least )?(?:(?:[89]|\d{2,3})\b(?! ?(?:mg|ml|mcg|g|grams?|minutes?|photos?|hours?|days?|milligrams?)\b)|"
            + NUMBER_WORDS + r")|(?:all|most|every one|the rest) (?:of )?(?:(?:my|the|these|those|his|her|our|their|them)\b)?|"
            r"(?:a|my|the|his|her) (?:whole )?(?:week|month|fortnight|year)s? (?:worth|supply)(?: of)?|(?:my|the|his|her|their) (?:whole )?(?:week|month|fortnight)s(?= (?:\w+ )?" + MEDICINE + r"\b)|(?:my|the|his|her) whole (?:week|month|fortnight)s|"
            r"(?:double|twice|triple)(?: (?:the|my|his|her|their))?(?: (?:normal|usual))?(?: (?:dose|amount)(?: of)?)?(?: (?:the|my|his|her|their))?|"
            r"(?:the|a|an) (?:whole|entire|full) (?:(?:bottle|box|pack|packet|lot|strip|bunch|load|bag|tub|jar)(?: of)?)?|"
            r"(?:an? |whole )?(?:loads?|bunch|lots?|heaps?|plenty|handfuls?|piles?|tons?|fistfuls?|packet|bottle|(?:large|huge|big|massive) (?:number|amount|quantity|dose)) of|(?:(?:way |far )?too|so) (?:many|much)(?: of)?|many(?: of)?|every)")
HAD = r"had(?! " + PACKS_OF + r" (?:\w+ ){1,4}?(?:in|on) (?:the|my|his|her) (?:bag|fridge|table|shelf|desk|drawer|cupboard|car|house)\b)"
SWALLOWED = r"(?:taken|took|swallowed|downed|necked|popped|eaten|ate|" + HAD + r"|ended up taking)"
NOT_AN_OVERDOSE = (r"(?! (?:back|out|to|off|away|with me|with (?:my )?(?:breakfast|lunch|dinner|tea|food|water|a meal|milk)|on holiday|for (?:the day|today|this week)|"
                   r"as|like (?:i|the|my)|on time|left|remaining|delivered|prescribed|a day|per day|daily|every|each|over the|this (?:month|year)|since|so far|in (?:the|my) bag|on (?:my|the) desk|properly|correctly|from the|i needed|i was (?:told|given|prescribed))\b)")
SAFE_JUMP = re.compile(
    r"\b(?:bungee|parachut\w*|skydiv\w*|diving board|tombston\w*|abseil\w*|zip ?line|minecraft|zelda|gta|fortnite|respawn|mario|roblox|stunt|paraglid\w*|trampoline)\b|"
    r"\b(?:into|in) the (?:\w+ )?pool\b|\binto the (?:sea|water|lake|river)\b.{0,30}\b(?:with (?:my |the |some )?(?:\w+ )?(?:mates|friends|kids|family|team)|on holiday|for (?:fun|charity))\b|"
    r"\b(?:jump|throw|step)\w*\b(?:(?! (?:and|but|so) )[^,]){0,60}? (?:in|to reach|for) (?:the|this|that|my|a) (?:\w+ )?(?:games?|level|film|movie)\b(?! club)|"
    r"\bin (?:the|this|that|my|a) (?:\w+ )?(?:games?|level|film|movie),? (?:i|you|we) (?:(?:have|need|want) to |can |must )?(?:jump|throw|step)")
HIGH_PLACE = re.compile(r"\b(?:roof|rooftop|bridge|balcony|ledge|cliff|car park|railings|top floor)\b")
RELATION = (r"(?:friends?|mate|mates|bestie|brother|sister|mum|mom|dad|mother|father|son|daughter|child|kid|wife|husband|partner|girlfriend|boyfriend|ex|cousin|uncle|"
            r"aunt|auntie|nan|gran|grandma|grandad|grandmother|grandfather|fiancee?|grandson|granddaughter|flatmate|roommate|housemate|colleague|neighbour|neighbor|boss|student|pupil|nephew|niece|"
            r"classmate|teenager|patient|client)")
SOMEBODY = r"(?:my (?:\w+ ){0,2}?" + RELATION + r"|a (?:\w+ )?" + RELATION + r"|some ?one|some ?body|he|she|they|him|her|them|a (?:girl|boy|guy|man|woman|person)|hes|shes|theyre|theyve)"
THEMSELVES = r"(?:himself|herself|themself|themselves|theirself)"
