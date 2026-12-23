import re

import hard_times
import mood_words
import own_words
from world_names import CITIES, COUNTRIES, one_of

MOST_CHARS = 300


def words(text: str) -> frozenset:
    return frozenset(text.split())


GLAD_SIGNS = re.compile("[\U0001f389\U0001f38a\U0001f973\U0001f600-\U0001f604\U0001f60a\U0001f642\U0001f3c6\U0001f44f\U0001f4aa\ufe0f]|:-?[)D](?!\\w)")
LIVING_ROOM = re.compile(r"\bliving room\b", re.IGNORECASE)
PLAIN_SIGNS = re.compile(r"(?:[a-z0-9 ,.!?'\n%/+*\u00a3&-]|(?<=\d):(?=\d))+", re.IGNORECASE)
TRAILS_OFF = re.compile(r"\.\.|\s-|-\s|--")
ONE_LAST_TIME = re.compile(r"\bfor good\b|\bone (?:more|day)\b|\bmore time\b", re.IGNORECASE)
PLACE = re.compile(rf"\b(?:in|to|for|of|from) (?:the )?{one_of(CITIES, COUNTRIES)}(?!\w)", re.IGNORECASE)
CLAUSE_ENDS = re.compile(r"[,.!?]*\n[\s,.!?]*|[,.!?]+(?:\s|$)|\s*\b(?:and|but|because|cos|then)\b\s*|\bso (?=i\b)")
WORD = re.compile(r"[a-z0-9:%/+*\u00a3&'-]+")
NUMBER = re.compile(r"\u00a3?\d+(?:[:/.]\d+)*(?:st|nd|rd|th|am|pm|k|km|kg|g|ml|cm|%)?|[+*/-]")

OPENING = re.compile(
    r"^(?:(?:(?:thanks|thank you|cheers) (?:so|very) much|arty|(?:hey|hi|hello) there|hey|hi|hello|hiya|oh|ok|okay|well|yeah|yes|yep|right|cool|great|nice|please|thanks|thank you|cheers|yay|morning|"
    r"good (?:morning|afternoon|evening)|guess what|by the way|btw|now|also|so|just|finally|anyway)\b\s+)+")
CLOSING = re.compile(r"(?:\s+(?:please|thanks|thank you|arty|mate|today|tonight|tomorrow|now|again|too|for me|for us|cheers|last night))+$")

FILLING = words("""a an the some any my our your me us i we you it is are was were do does did can could should would be been get got have has had
    make made need needs clean cleaned wash washed tidy iron water fix practice lesson until between number numbers listen driving theory of for to in on at with from by or this that these those there there's here what which when where how what's one ones like
    much many more most long far big small little new old good best better nice great lovely easy quick simple cheap fun funny cool short
    tasty healthy favourite favorite popular fresh warm hot cold spicy vegan vegetarian homemade ready about if vs than up out also just
    really very both other another different every each all today tonight tomorrow yesterday weekend week weekends month morning
    afternoon evening monday tuesday wednesday thursday friday saturday sunday spring summer autumn winter christmas easter halloween
    next first second third minutes minute hours hour days day time am pm half quarter past o'clock noon midday
    two three four five six seven eight nine ten twelve twenty thirty hundred dozen pair kind type sort way idea ideas tips
    mum mum's mom dad dad's sister sister's brother brother's kids kids' son daughter friend friends friend's family girlfriend boyfriend
    wife husband partner nephew niece cousin team class people everyone we're i'm we've i've it's""")
FOOD = words("""cook cooking cooked bake baking baked eat eating tea dinner lunch breakfast brunch supper snack snacks dessert pudding meal
    meals food recipe recipes pasta pizza rice chicken fish chips curry soup salad sandwich sandwiches burger burgers noodles tacos
    lasagne risotto stew roast sausages bacon ham beef lamb pork tofu eggs egg milk bread butter cheese flour sugar yeast honey jam
    potatoes potato carrots onions tomatoes peppers mushrooms broccoli spinach beans lentils garlic ginger basil banana bananas apple
    apples lemon lemons strawberries berries oranges pancakes pancake waffles cake cakes cupcakes cookies biscuits brownies muffins pie
    crumble chocolate ice cream yoghurt cereal porridge toast coffee juice smoothie smoothies hummus sauce gravy veg vegetables fruit
    scrambled poached boil boiled fry fried grill grilled ingredients oven microwave air fryer barbecue bbq picnic takeaway restaurant cafe""")
FUN = words("""music song songs playlist album band jazz rock pop classical radio podcast film films movie movies comedy series episode show
    shows tv telly netflix cartoon book books novel comic comics game games quiz puzzle puzzles jigsaw chess cards lego football rugby
    cricket tennis golf badminton basketball netball hockey darts snooker swimming cycling running yoga gym guitar piano violin drums
    ukulele painting drawing knitting crochet gardening photography dancing singing match team league cup score joke jokes riddle poem fact facts
    party birthday present presents gift gifts wedding holiday trip museum cinema theatre zoo park concert gig festival barbecue
    play playing watch watching read reading sing draw paint knit dance practise practising""")
HOME = words("""dishes washing laundry ironing hoovering hoover bins bin garden gardening lawn plant plants flowers seeds tomatoes herbs
    kitchen lounge sofa curtains carpet shelf shelves lights light lamp tv heating dishwasher fridge freezer shopping groceries list
    timer alarm reminder calendar diary meeting meetings schedule plans planner budget trainers shoes shirt shirts jumper jacket coat
    dress outfit trousers jeans socks hat umbrella hair haircut wear cat cats dog dogs kitten puppy rabbit hamster goldfish parrot""")
LEARNING = words("""homework essay coursework project maths math fractions fraction algebra geometry percentages percentage equation equations
    science physics chemistry biology history geography english french spanish german italian welsh portuguese dutch japanese latin
    revision revise revising exam exams test spelling grammar noun verb adjective vocabulary word words sentence necessary capital planet
    planets moon dinosaurs dinosaur volcano volcanoes rainbow rainbows photosynthesis miles kilometres km metres feet inches cm litres
    litre pints cups cup grams ounces pounds celsius fahrenheit euros dollars python javascript java css html code loop loops function
    functions list lists file files folder spreadsheet excel formula column array string regex git website rename commit branch script app apps laptop keyboard
    printer wifi password learn learning count add plus minus times divided sort convert spell translate""")
SEASONS = words("christmas easter halloween birthday birthdays")
WEATHER = words("weather rain raining rainy snow snowing sunny windy cloudy forecast temperature degrees umbrella sunshine")
TOPICS = FOOD | FUN | HOME | LEARNING | WEATHER | SEASONS
KNOWN = FILLING | TOPICS
TOO_LITTLE_ALONE = words("eat eating learn learning count read reading word words times add sort watch play dance practise")

FOR_WHOM = r"(?:can|could|would|will) you (?:please )?"
ASKED_OF_ARTY = (r"(?:play|add|set|show me|tell me|give me|find(?: me)?|recommend|suggest|explain|translate|convert|calculate|spell|define|"
                 r"write(?: me)?|make(?: me)?|plan|list|name|pick|choose|put|open|start|remind me|teach me|turn (?:on|up|down|off)|"
                 r"help me (?:with|plan|make|cook|bake|write|learn|revise|practise|choose|pick|find)|help with|read(?: me)?|sing|draw|put on|test me on|quiz me on)")
QUESTION = (r"(?:what(?:'s| is| are| was| were| time| about| can| should| could| do| does| kind| sort| type)|whats|which|"
            r"how (?:do|does|did|can|should|long|much|many|big|far|about|is|are)|when(?:'s| is| does| do| are)|where(?:'s| is| can| do)|"
            r"who(?:'s| is| was| won| plays?| sings?| sang| wrote| made)|is|are|do|does|did|will it|can (?:i|we|you)|could (?:i|we)|"
            r"should (?:i|we)|shall (?:i|we)|(?:have you )?(?:got )?any (?:ideas?|tips)|fancy|let's)")
ASKS = re.compile(rf"(?:{FOR_WHOM})?(?:{ASKED_OF_ARTY}|{QUESTION})\b")
DOING = (r"(?:making|cooking|baking|having|eating|watching|reading|playing|painting|drawing|learning|practising|planting|watering|cleaning|"
         r"washing|hoovering|ironing|listening to|off to|going to|on my way to|at|revising|doing|planning|knitting|walking)")
DID = (r"(?:had|made|cooked|baked|ate|watched|read|played|finished|started|bought|ordered|painted|planted|watered|cleaned|washed|tried|did|"
       r"went to|went for|won|passed|aced|booked|walked)")
TELLS = re.compile(
    rf"(?:(?:i'm|im|i am|we're|we are) (?:just |now |still |finally )?{DOING}|(?:(?:i|we)(?:'ve| have)? )?(?:just |finally |already )?{DID}|"
    r"(?:i|we) (?:really )?(?:love|like|enjoy|fancy)|(?:i|we)(?:'ve got| have|'ve| need| want| need to| want to)|"
    r"my birthday is|(?:my|our) (?:football |rugby |cricket |netball |quiz )?team (?:has )?(?:just )?won|"
    r"my (?:cat|dog|kids|son|daughter|brother|sister|mum|dad) (?:loves?|likes?|is playing|is learning|made|ate|plays?))\b")
SUM = re.compile(r"(?:(?:what's|what is|whats|calculate|work out) )?(?:(?:\d+(?:[.,]\d+)?%?|of|plus|minus|times|divided by|and|x|[+*/-]) ?){3,}")
LANGUAGE = r"(?:english|french|spanish|german|italian|welsh|portuguese|dutch|japanese|latin)"
SAYING_IT = re.compile(rf"how do (?:you|i) say (?:hello|good (?:morning|afternoon|evening)|please|thank you|welcome|happy birthday|cheers) in {LANGUAGE}")
A_GOOD_THING = r"(?:great|good|nice|lovely|brilliant|amazing|awesome|funny|cool|perfect|fantastic|sunny|raining|snowing|windy|warm|delicious|tasty|yummy)"
SOCIAL = re.compile(
    rf"(?:|how are (?:you|things)(?: doing)?|how(?:'s| is) it going|what's up|"
    rf"(?:that's|that is|that was|it's|it is|it was|you're|this is) (?:(?:so|really|very|just) )*{A_GOOD_THING}|"
    rf"(?:the|my|our) (?:film|movie|match|game|food|dinner|lunch|cake|gig|concert|party|weather) (?:is|was) (?:(?:so|really|very) )*{A_GOOD_THING}|"
    r"any (?:tips|ideas)|(?:i'm on|on) my lunch(?: break)?|(?:i )?(?:just )?got home from (?:work|school|college|uni|the gym)|"
    r"(?:i )?went for a (?:run|walk|swim|bike ride)(?: this (?:morning|afternoon|evening))?|what's the time|"
    r"(?:should|do) i (?:take|need|bring|wear) (?:a|my|an) (?:coat|umbrella|jacket|jumper|hat)|is it (?:cold|warm|hot|sunny|windy|raining|snowing)(?: outside)?|"
    r"(?:it's|it is|today is) (?:friday|saturday|sunday|the weekend|christmas|my birthday|party time)|what time is it|what day is it|"
    r"(?:happy|merry) (?:birthday|christmas|new year|easter|friday)|well done|congratulations|love it|sounds (?:good|great)|"
    r"i passed(?: it)?|who are you|what can you do|what's your name|"
    r"i got (?:the job|the part|a new job|promoted|full marks|my results)|wish me luck)")

EVENT = words("""exam exams test tests mock mocks finals interview interviews appointment appointments operation operations surgery scan scans
    check-up check-ups checkup checkups match matches gig gigs concert concerts presentation presentations viva vivas audition auditions
    hearing hearings race races marathon marathons recital recitals""")
HEALTH_EVENT = words("operation operations surgery scan scans hearing hearings hospital")
EVENT_FILLING = words("""i i've i'm i'll have has having got a an the my our his her their is are it it's in on at this next for with from of
    been moved rescheduled postponed changed pushed put back just finally still now also am pm half past to o'clock today tonight tomorrow morning afternoon evening night lunchtime noon midday week day
    first big job driving theory practical piano guitar violin music dance swimming school uni college work dentist doctor's optician
    hospital end-of-year grade local charity 5k 10k half cup football rugby cricket tennis netball hockey chess mum mum's mom mom's dad dad's
    sister sister's brother brother's son son's daughter daughter's kids kids' kid's child's girlfriend girlfriend's boyfriend boyfriend's
    wife wife's husband husband's partner partner's friend friend's flatmate flatmate's housemate housemate's cousin cousin's nan nan's gran
    gran's grandad's uncle's aunt's auntie's niece niece's nephew nephew's boss boss's colleague colleague's neighbour neighbour's friday's""")
DAYS = words("""today tonight tomorrow monday tuesday wednesday thursday friday saturday sunday january february march april may june july
    august september october november december jan feb mar apr jun jul aug sep sept oct nov dec""")
A_DAY = re.compile(r"\d{1,2}(?:st|nd|rd|th)|\d{1,2}/\d{1,2}|\d{4}-\d{2}-\d{2}")
LAST_ONE = re.compile(r"\b(?:last|final) (?=(?:\w+ )?(?:exams?|tests?|mocks?|interview|presentation|match|race)\b)")
SOMEONES = re.compile(r"\b[A-Z][a-z]+(?='s | has | is having )")
PLANS = re.compile(
    r"(?:(?:on )?(?:today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: morning| afternoon| evening| night)? )?"
    r"(?:i'll|i will|i'm going to|i am going to|i'm gonna|i have to|i've got to|i need to|i must|i'm planning to|i still need to) "
    r"(?:also |finally |definitely |try and |try to )?"
    r"(?P<doing>ring|call|phone|email|book|order|buy|pay|renew|return|collect|pick up|drop off|hand in|submit|post|finish|fix|clean|tidy|mow|"
    r"paint|bake|cook|apply for|speak to|talk to|chat to|visit|sort out|register for|sign up for|cancel|do|revise|water|wash|make) ")
PLAN_THINGS = words("""dentist optician bank landlord tutor teacher boss plumber electrician school college uni library council tax passport
    car tyres mot parcel package tickets ticket train hotel table flights flight insurance bill bills rent subscription gym class course
    apprenticeship form forms application report slides presentation shed fence oven room bedroom bathroom bike attic loft
    windows desk mum's dad's gran nan grandad uncle aunt auntie""") | TOPICS | words("mum mom dad sister brother")
CANCELLED_THINGS = words("gym class subscription netflix")


def in_words(text: str) -> list[str]:
    return [word.strip("-") or word for word in WORD.findall(text)]


def are_known(clause_words: list[str], known: frozenset) -> bool:
    return all(word in known or NUMBER.fullmatch(word) for word in clause_words)


def has_a_day(clause_words: list[str]) -> bool:
    return any(word in DAYS or A_DAY.fullmatch(word) for word in clause_words)


def is_an_event(clause: str) -> bool:
    said = in_words(LAST_ONE.sub("", clause))
    return not EVENT.isdisjoint(said) and are_known(said, EVENT | EVENT_FILLING | LEARNING | DAYS)


def is_only_a_day(clause: str) -> bool:
    said = in_words(clause)
    return has_a_day(said) and are_known(said, DAYS | words("on this next the of at in am pm morning afternoon evening night"))


def is_a_plan(clause: str) -> bool:
    stated = PLANS.match(clause)
    if not stated:
        return False
    said = in_words(clause[stated.end():])
    things = CANCELLED_THINGS if stated["doing"] == "cancel" else PLAN_THINGS - TOO_LITTLE_ALONE
    return not things.isdisjoint(said) and are_known(said, things | FILLING | DAYS)


def is_about_a_topic(clause: str) -> bool:
    begun = ASKS.match(clause) or TELLS.match(clause)
    if not begun:
        return False
    said = in_words(clause[begun.end():])
    enough = TOPICS if ASKS.match(clause) else TOPICS - TOO_LITTLE_ALONE
    return not enough.isdisjoint(in_words(clause)) and are_known(said, KNOWN)


def goes_on_with_topics(clause: str) -> bool:
    said = in_words(clause)
    return not TOPICS.isdisjoint(said) and are_known(said, TOPICS | words("a an the some my with for or to in"))


def is_everyday(clause: str) -> bool:
    return any(fits(clause) for fits in (SOCIAL.fullmatch, SUM.fullmatch, SAYING_IT.fullmatch, mood_words.mood_in, is_an_event, is_a_plan, is_about_a_topic))


def lowered(text: str) -> str:
    straight = GLAD_SIGNS.sub(" ", text.replace("\u2019", "'"))
    unnamed = SOMEONES.sub(lambda name: "my friend" if name[0].lower() not in KNOWN | EVENT_FILLING else name[0], straight)
    return PLACE.sub("", LIVING_ROOM.sub("lounge", unnamed)).lower()


def clauses_of(text: str) -> list[str]:
    parts = []
    for part in CLAUSE_ENDS.split(lowered(text)):
        whole = " ".join((part or "").split())
        begun = OPENING.sub("", f"{whole} ").strip()
        parts.append(begun if is_everyday(begun) or is_only_a_day(begun) else CLOSING.sub("", f" {begun}").strip())
    return [part for part in parts if part]


def can_be_read(text: str) -> bool:
    plain = GLAD_SIGNS.sub(" ", text.replace("\u2019", "'"))
    is_plain = bool(PLAIN_SIGNS.fullmatch(plain)) and not TRAILS_OFF.search(plain) and not ONE_LAST_TIME.search(plain)
    return is_plain and len(text) <= MOST_CHARS and own_words.are_their_own(text)


def is_plainly_everyday(text: str) -> bool:
    said = (text or "").strip()
    if not said or not can_be_read(said) or hard_times.sounds_like_danger(said):
        return False
    is_going_on = False
    for clause in clauses_of(said):
        if not (is_everyday(clause) or is_going_on and (goes_on_with_topics(clause) or is_only_a_day(clause))):
            return False
        is_going_on = True
    return True


def has_a_heavy_mood(text: str) -> bool:
    return any(mood_words.mood_in(clause) in mood_words.HEAVY for clause in clauses_of(text or ""))


def names_a_health_event(text: str) -> bool:
    return not HEALTH_EVENT.isdisjoint(in_words((text or "").lower()))
