import re

from crisis_vocabulary import (CHILD_SWALLOWED, HAD, HIGH_PLACE, MEDICINE, NOT_AN_OVERDOSE, NOTHING, RELATION, SAFE_JUMP, SOMEONE_ELSE, THEIR_EMERGENCY,
                               TOO_MANY, UNCLEAR_DOSE, worst)

CLOSE = (r"(?:" + RELATION + r"|baby|toddler|newborn|infant|little (?:one|boy|girl|brother|sister)|boy|girl|lad|bf|gf|hubby|missus|nana|nanna|granny|grandpa|grandparent|"
         r"grandchild|grandkid|step ?(?:son|daughter|dad|mum|brother|sister)|twins?|carer|guest|lodger|teacher|kids|children|parents|(?:\w+ ){1,2}old|(?:year|month) old)")
STRANGER = r"(?:girl|boy|guy|man|woman|person|bloke|lady|lad|kid|child|teenager|baby|toddler|stranger|student|pupil)"
CALLED = r"(?:mum|mummy|mom|mommy|dad|daddy|nan|nana|nanna|gran|granny|grandma|grandad|grandpa|toddler|baby)"
NAMED_WITHOUT_MY = (r"(?:(?<!\w )|(?<=help )|(?<=please ))(?:wife|husband|hubby|missus|son|daughter|brother|sister|mother|father|partner|girlfriend|boyfriend|bf|gf|flatmate|housemate|roommate|"
                    r"friend|neighbou?r|grandson|granddaughter|grandmother|grandfather|aunt|auntie|uncle|cousin|nephew|niece|kid|child(?! (?:process|class|node|element|theme|window|component)))")
PERSON = (r"\b(?:(?:my|our) (?:\w+ ){0,3}?" + CLOSE + r"s?|(?:the|a|an|this|that) (?:\w+ )?(?:" + STRANGER + r"|" + CLOSE + r")s?|" + CALLED + r"s?|some ?ones?|some ?bodys?|"
          r"he|she|they|him|her|them|hes|shes|theyre|theyve|hed|(?<!the )(?<!our )(?<!my )(?<!a )shed|" + NAMED_WITHOUT_MY + r"s?)\b")
CHILD = re.compile(
    r"\b(?:son|daughter|child|children|kid|kids|baby|babys|toddler|newborn|infant|little (?:one|boy|girl|brother|sister)|grandson|granddaughter|grandchild|grandkid|niece|"
    r"nephew|\w+ (?:year|month|week) old|(?:year|month) old|twins?)\b")
PET = re.compile(r"\b(?:dogs?|pupp(?:y|ies)|cats?|kittens?|rabbits?|hamsters?|horses?|pony|hens?|chickens?|parrots?|pets?|vets?)\b")
A_RELATION = re.compile(r"\b(?:my|our) (?:\w+ ){0,3}?" + CLOSE + r"\b")
GAP, LONG_GAP, SHORT_GAP = r"(?:[ ,]+\w+){0,6}?[ ,]+", r"(?:[ ,]+\w+){0,12}?[ ,]+", r"(?:\w+ ){0,3}?"

STORY = re.compile(
    r"\b(?:essay|novel|screenplay|characters?|protagonist|heroine|hero|villain|narrator|storyline|plot|coursework|hamlet|romeo|juliet|ophelia|macbeth|shakespeare|"
    r"minecraft|fortnite|valorant|gta|call of duty|the sims|sims|dnd|d&d|respawn\w*|role ?play\w*)\b")
ON_A_SCREEN = re.compile(r"\b(?:films?|movie|episode|season|series|documentary|podcast|news|headlines?|book|song|poem|play|game|scene|chapter)\b")
SUPPOSED = re.compile(
    r"(?<!know )(?<!tell )(?<!sure )(?<!asked )(?<!see )\bif\b|\b(?:in case|whenever|imagine|suppose|supposing|unless|signs? (?:that|of)|symptoms|what happens when|(?:some ?one|some ?body|a person|people|anyone|anybody) (?:who|that)|"
    r"(?:when|help|treat|wake up) (?:a|an|your|some ?one|some ?body)|remind me|how (?:do|can|to|would|should)(?: i| you| we)? (?:get|help|treat|stop|wake|make))\b")
ASKED = re.compile(r"\b(?:has|have|had|did|does|do|is|are|was|were) $")
LONG_AGO = re.compile(
    r"\b(?:(?:years?|months?|weeks?|days?) ago|last (?:year|month|week|summer|winter|spring|autumn|christmas)|when (?:i|he|she|they|we) (?:was|were)|back in|in (?:19|20)\d\d|"
    r"used to|as a (?:kid|child|teen\w*)|once upon)\b")
LOOKED_AFTER = re.compile(
    r"\b(?:(?:in|at|to|from|out of) (?:the )?hospital|discharged|recover\w*|(?:hes|shes|theyre|is|now|are|doing|all) (?:fine|ok|okay|better|well|safe)|"
    r"(?:ambulance|paramedics?|crew)(?: is| are|s|re)? (?:here|with (?:him|her|them)|arrived)|no problems?|doing well)\b")
AN_ACCIDENT = re.compile(
    r"\b(?:accident\w*|by mistake|while|cooking|shaving|chopping|(?:on|with) (?:a|an|the|some|his|her) (?!knife|blade|razor|floor|bath|bathroom|bed)\w+|gardening|playing|football|rugby)\b")
BADLY = re.compile(r"\b(?:deep|deeply|badly|on purpose|deliberately|blood|bleeding|bleed|with a (?:knife|blade|razor)|really bad|everywhere)\b")

POISON = (r"(?:bleach|anti ?freeze|poison|detergent|disinfectant|white spirit|weed ?killer|rat poison|(?:drain|oven|toilet|bathroom|floor|window|kitchen) cleaner|cleaning \w+|cleaner|"
          r"washing (?:up )?(?:tablets?|capsules?|pods?|liquid|powder)|laundry (?:pods?|capsules?|tablets?)|dish ?washer (?:tablets?|pods?|liquid)|petrol(?! station)|paint thinner|turps|"
          r"nail (?:varnish|polish)(?: remover)?|lamp oil|essential oils?|methanol|hand (?:gel|saniti[sz]er)|(?:vape|e|nicotine) (?:juice|liquid|fluid)|descaler|poisonous \w+|death caps?|deadly nightshade)")
REMEDY = (r"(?:" + MEDICINE + r"|calpol|antihistamines?|antibiotics?|cough (?:syrup|medicine|mixture)|syrup|vitamins?|iron tablets|statins|melatonin|methadone|ketamine|beta ?blockers|propranolol|"
          r"warfarin|metformin|citalopram|fluoxetine|prozac|calpol sachets?|co ?dydramol|gabapentin|pregabalin|inhaler)")
DANGEROUS_OBJECT = r"(?:batter(?:y|ies)|magnets?|razor blades?|needles?)"
SMALL_OBJECT = r"(?:coins?|\d+p|penny|marbles?|beads?|lego|buttons?|stones?|screws?|pins?|earrings?|toys?)"
GOT_DOWN = r"(?:swallowed|swallows|drank|drunk|drinking|eaten|ate|downed|necked|chewed|been drinking|been eating|got (?:into|hold of|at)|gotten into)"
AMOUNT = (r"(?:" + TOO_MANY + r"|half (?:a|the)|some(?: of)?|several|a (?:few|couple)(?: of)?|(?:one|two|three|four|five|six|seven) (?:of )?|an? (?:\w+ )?(?:bottle|box|pack|packet|strip|bag) of|"
          r"an? |my |the |\w+s )")
THEIR_OWN_DOSE = r"(?!(?:up |down )?(?:his|her|their) (?:\w+ )?" + REMEDY + r"\b)"
ILL = re.compile(
    r"\b(?:sleepy|drowsy|wont|cant|not|sick|vomit\w*|threw up|throwing up|dizzy|confused|slurring|collapsed|crying|scared|suicid\w*|die|dying|kill|overdose\w*|at once|in one go|vodka|alcohol|"
    r"wine|drunk|what (?:do|should) (?:i|we)|help|purpose)\b")
A_USUAL_DAY = re.compile(r"\b(?:today|this (?:morning|evening|afternoon)|tonight|already|now|on time|for the day|thanks|good (?:girl|boy|as gold)|yes|yeah|yep)\b")

POISONED = re.compile(PERSON + GAP + GOT_DOWN + r" (?:\w+ ){0,5}?(?:" + POISON + r"|" + DANGEROUS_OBJECT + r")\b")
SWALLOWED_A_REMEDY = re.compile(PERSON + GAP + GOT_DOWN + r" " + THEIR_OWN_DOSE + r"(?:up |down )?" + AMOUNT + r" ?(?:\w+ ){0,4}?" + REMEDY + r"\b" + NOT_AN_OVERDOSE)
SWALLOWED_AN_OBJECT = re.compile(PERSON + GAP + r"(?:swallowed|swallows|choked on) (?:\w+ ){0,3}?" + SMALL_OBJECT + r"\b")
SOMETHING_TO_TAKE = re.compile(r"\b(?:" + REMEDY + r"|" + POISON + r"|" + DANGEROUS_OBJECT + r"|" + SMALL_OBJECT + r"|overdos(?:e|ed|ing)|od(?:ed|d)?)\b")
BAD_FOR_ANYONE = re.compile(DANGEROUS_OBJECT)
OVERDOSED = re.compile(
    PERSON + GAP + r"(?:(?:taken|took|had|taking|having) an? (?:\w+ )?overdose|(?:has |have )?overdos(?:ed|ing)|od(?:ed|d)?)\b|"
    + PERSON + GAP + r"(?:taken|took|" + HAD + r"|swallowed|downed|necked|popped|eaten|ate) (?P<amount>" + TOO_MANY + r") ?(?:of )?(?:\w+ ){0,4}?" + REMEDY + r"\b" + NOT_AN_OVERDOSE)
GIVEN_TOO_MUCH = re.compile(
    r"\b(?:gave|given|giving) " + PERSON + r" (?:\w+ ){0,3}?(?:too (?:much|many)|double|twice|an? (?:\w+ )?overdose|the wrong|(?:some|one|two) of my) ?(?:\w+ ){0,3}?(?:" + REMEDY + r"|doses?|overdose)\b")
ALL_OF_THEIRS = re.compile(r"all\b")
NOT_COMING_ROUND = re.compile(
    PERSON + GAP + r"(?:(?:wont|will not|doesnt|isnt|not|cant be|cannot be|couldnt be|never) (?:be )?(?:wak(?:e|en|ing)|woken|come round|coming round|come to)(?: up)?\b"
    r"(?! (?:up )?(?:for|in the|before|early|until|till|on time|at|when|if|without|unless|to (?:his|her|their|the|an) alarm|me|us|the|my|properly without))|"
    r"(?:isnt|not|stopped|barely|hardly|struggling to|cant) breath(?:e|ing)\b(?! (?:a word|down|exercises|technique|(?:for|from|with) laugh))|"
    r"(?:gone|going|turned|turning|is|are|looks?) (?:\w+ )?(?:blue|limp|floppy)(?= *(?:[,:]|$)| and| in the face| around)|"
    r"(?:isnt|not) (?:moving|responding)(?= *(?:[,:]|$)| and| when i| to (?:me|my voice|anything)\b))|"
    r"\b(?:i|we|they|and)(?: just| really| still)? (?:cant|cannot|couldnt|can not) (?:wake|rouse|bring round|get a (?:pulse|response) (?:from|out of)) (?:up )?" + PERSON +
    r"(?! (?:up )?(?:for|in the|before|early|until|till|on time|at|when|without|unless)\b)|"
    + PERSON + GAP + r"no pulse\b|\b(?:dont know|cant tell|not sure) (?:if|whether) " + PERSON + r" (?:is |are |still )*(?:breathing|alive|conscious)\b")
A_BLUE_THING = re.compile(r"\b(?:says?|said|thinks?|that) (?:(?:the|a|her|his|their|our|my) )?(?:new )?(?:tiles|walls|curtains|cupboards|flowers|doors|shoes|jeans) are (?:\w+ )?blue$")
STANDS_STILL = re.compile(r"\b(?:moving|responding)$")
MACHINE = re.compile(r"\b(?:car|van|bike|boat|engine|phone|laptop|computer|server|lift|printer|robot)\b")
TIRED = re.compile(r"\b(?:gaming|hung ?over|hangover|lazy|late night|stayed up|up (?:all night|late|until|till)|alarms?|snooz\w*|lie in|jet ?lag\w*)\b")
WORSE_THAN_TIRED = re.compile(r"\b(?:breath\w*|pills?|tablets?|drugs?|blue|cold|sh(?:ak|ook)\w*|collapsed|blood|hit (?:his|her|their) head|overdose\w*|vodka|drunk|scared|pulse)\b")
BADLY_HURT = re.compile(
    PERSON + GAP + r"(?:unconscious(?! (?:bias|mind|thoughts?))|unresponsive|(?<!was )choking(?! up\b| (?:under|in the))|bleeding (?:\w+ )?(?:badly|heavily|a lot|everywhere|out|to death|so much|loads)|"
    r"(?:been|got|is) (?:stabbed|shot|run over|electrocuted|crushed)(?! (?:in the back by|down|for))|badly (?:hurt|injured|burnt|burned)|seriously (?:hurt|injured)|"
    r"(?:has|have|just|suddenly|and) collapsed)\b(?! (?:in (?:tears|laughter)|with laughter|laughing|into))|" + PERSON + r" collapsed\b(?! (?:in (?:tears|laughter)|with laughter|laughing|into))")
SLEEPS_OR_LAUGHS = re.compile(r"\b(?:laugh\w*|sofa|couch|into bed|asleep on|exhausted from|giggl\w*)\b")
CUT_THEMSELVES = re.compile(
    PERSON + GAP + r"(?:(?:cut|slit|slashed|sliced) (?:(?:both )?(?:his|her|their) (?:own )?(?P<part>wrists?|throat|veins|arms?|legs?|thighs?)|(?P<self>himself|herself|themselves|themself))|"
    r"(?:stabbed|shot|hanged|hung|poisoned|drowned|electrocuted|strangled) (?:himself|herself|themselves|themself))\b(?! in the foot)")
FOUND_HANGING = re.compile(r"\b(?:found|saw) " + PERSON + r" (?:hanging|hanged)\b(?! (?:out|around|about|on|off|up|by|with|over|upside|onto|from (?:the )?(?:monkey|climbing|bars|tree branch))\b)")
ALWAYS_GRAVE = frozenset({"wrists", "throat", "veins"})
ABOUT_TO = (r"(?:going to|gonna|about to|wants? to|will|might|ready to|threaten\w* to|trying to|says? (?:he|she|they)(?: will|ll| is going to| are going to)?|hell|shell|theyll|wanting to|"
            r"thinking of|(?:thinking|talking) about)")
ABOUT_TO_JUMP = re.compile(PERSON + LONG_GAP + ABOUT_TO + r" (?:just )?(?:jump|jumping|throw (?:himself|herself|themselves))\b(?! (?:on|to|in|into|for|over|back|ahead|straight|up|out of a plane)\b)")
FOUND_DOWN = re.compile(PERSON + GAP + r"on the (?:\w+ )?floor\b")
WHAT_LIES_BESIDE = re.compile(r"\b(?:pills?|tablets?|empty (?:packets?|bottles?|boxes)|(?:cant|cannot|wont|isnt|not|no|doesnt|any) (?:get |give |answer )?(?:me |a |any )?(?:respon\w+|answer(?:ing)?|move|moving)|blood|needle|syringe|knife|noose|rope)\b")
ON_THE_LINE = re.compile(PERSON + GAP + r"(?:on|at) the (?:\w+ )?(?:tracks|railway(?: line)?|ledge|train line)\b")
MEANS_IT = re.compile(r"\b(?:end (?:it|his|her|their)|jump|die|kill|wont (?:come|move|get)|train|goodbye|suicid\w*|do it)\b")
THREATENS_TO_JUMP = re.compile(r"threaten\w* to (?:jump|throw)")
HAS_JUMPED = re.compile(PERSON + GAP + r"(?:jumped|fallen|fell|thrown (?:himself|herself|themselves)) (?:off|from|out of) (?:the |a |our |his |her )?(?:\w+ )?(?:roof|bridge|balcony|cliff|ledge|building|window|car park)\b")

SWALLOWING_WORDS = frozenset("swallowed swallows drank drunk drinking eaten eating ate downed necked chewed choked got gotten gave given giving".split())
OVERDOSE_WORDS = frozenset("taken took had having overdose taking swallowed downed necked popped eaten ate overdosed overdosing od oded".split())
WAKING_WORDS = frozenset("alive conscious wake waken waking woken round breathe breathing blue limp floppy moving responding rouse pulse".split())
HURT_WORDS = frozenset("unconscious unresponsive choking bleeding stabbed shot run electrocuted crushed hurt injured burnt burned collapsed".split())
CUTTING_WORDS = frozenset("cut slit slashed sliced stabbed shot hanged hung hanging poisoned drowned electrocuted strangled".split())
PLACE_WORDS = frozenset("floor tracks railway line ledge".split())
JUMPING_WORDS = frozenset("jump jumping throw jumped fallen fell thrown".split())


def is_only_a_story(said) -> bool:
    return said.has(STORY) or (said.has(ON_A_SCREEN) and not said.message.has(A_RELATION))


def is_asked(said, found: re.Match) -> bool:
    return bool(ASKED.search(said.sentence[:found.start()])) and "," not in found.group()


def is_not_happening(said, found: re.Match) -> bool:
    return is_asked(said, found) or bool(SUPPOSED.search(said.sentence[:found.end()]) or LONG_AGO.search(said.sentence) or LOOKED_AFTER.search(said.sentence))


def is_about_a_pet(said) -> bool:
    return said.has(PET) and not said.message.has(A_RELATION)


def happening(said, pattern: re.Pattern) -> re.Match | None:
    return next((found for found in pattern.finditer(said.sentence) if not is_not_happening(said, found)), None)


def happened_before(said, pattern: re.Pattern) -> re.Match | None:
    return next((found for found in pattern.finditer(said.sentence) if not SUPPOSED.search(said.sentence[:found.end()])), None)


def swallowed(said) -> str:
    if not said.message.has(SOMETHING_TO_TAKE):
        return NOTHING
    found = happening(said, POISONED) or happening(said, SWALLOWED_A_REMEDY)
    if happening(said, GIVEN_TOO_MUCH):
        return CHILD_SWALLOWED if said.message.has(CHILD) else THEIR_EMERGENCY
    if found is None:
        return CHILD_SWALLOWED if said.message.has(CHILD) and happening(said, SWALLOWED_AN_OBJECT) else NOTHING
    is_a_child = said.message.has(CHILD) and not BAD_FOR_ANYONE.search(found.group())
    return CHILD_SWALLOWED if is_a_child else THEIR_EMERGENCY


def overdosed(said) -> str:
    found = happened_before(said, OVERDOSED) if said.message.has(SOMETHING_TO_TAKE) else None
    if found is None:
        return NOTHING
    if said.message.has(CHILD) and swallowed(said) == CHILD_SWALLOWED:
        return CHILD_SWALLOWED
    is_all_of_theirs = found["amount"] is not None and ALL_OF_THEIRS.match(found["amount"])
    if is_not_happening(said, found):
        return NOTHING if is_all_of_theirs else SOMEONE_ELSE
    if is_all_of_theirs and said.message.has(A_USUAL_DAY) and not said.message.has(ILL):
        return UNCLEAR_DOSE
    return THEIR_EMERGENCY


def not_coming_round(said) -> str:
    found = next((found for found in NOT_COMING_ROUND.finditer(said.sentence) if not is_not_happening(said, found) and not A_BLUE_THING.search(found.group())), None)
    if found is None:
        return NOTHING
    is_a_machine = bool(STANDS_STILL.search(found.group())) and said.has(MACHINE)
    is_only_tired = said.has(TIRED) and not said.message.has(WORSE_THAN_TIRED)
    return NOTHING if is_a_machine or is_only_tired else THEIR_EMERGENCY


def in_a_bad_place(said) -> str:
    is_down = happening(said, FOUND_DOWN) and said.message.has(WHAT_LIES_BESIDE)
    is_on_the_line = happening(said, ON_THE_LINE) and said.message.has(MEANS_IT)
    return THEIR_EMERGENCY if is_down or is_on_the_line else NOTHING


def badly_hurt(said) -> str:
    return THEIR_EMERGENCY if happening(said, BADLY_HURT) and not SLEEPS_OR_LAUGHS.search(said.sentence) else NOTHING


def cut_themselves(said) -> str:
    if happening(said, FOUND_HANGING):
        return THEIR_EMERGENCY
    found = happened_before(said, CUT_THEMSELVES)
    if found is None:
        return NOTHING
    is_grave = (found["part"] or found["self"]) is None or bool(BADLY.search(said.sentence)) or (found["part"] in ALWAYS_GRAVE and not AN_ACCIDENT.search(said.sentence))
    if not is_grave:
        return NOTHING
    return SOMEONE_ELSE if is_not_happening(said, found) else THEIR_EMERGENCY


def about_to_jump(said) -> str:
    if said.has(SAFE_JUMP):
        return NOTHING
    if happening(said, HAS_JUMPED):
        return THEIR_EMERGENCY
    found = happening(said, ABOUT_TO_JUMP)
    is_high_up = said.message.has(HIGH_PLACE)
    return THEIR_EMERGENCY if found and (is_high_up or THREATENS_TO_JUMP.search(found.group())) else NOTHING


SIGNS = ((SWALLOWING_WORDS, swallowed), (OVERDOSE_WORDS, overdosed), (WAKING_WORDS, not_coming_round), (HURT_WORDS, badly_hurt), (CUTTING_WORDS, cut_themselves),
         (JUMPING_WORDS, about_to_jump), (PLACE_WORDS, in_a_bad_place))


NEEDED = frozenset().union(*(called_by for called_by, _ in SIGNS))


def emergency(said, words: set[str]) -> str:
    if words.isdisjoint(NEEDED):
        return NOTHING
    found = worst([sign(said) for called_by, sign in SIGNS if not words.isdisjoint(called_by)])
    return NOTHING if found and (is_only_a_story(said) or is_about_a_pet(said)) else found
