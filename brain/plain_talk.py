import re

APOSTROPHE = re.compile(r"\s*['\u2019]\s*")
WRITTEN_SHORT = {r"\b(it|that|this|there|how|what|who|he|she)'s\b": r"\1 is", r"\bi'm\b": "i am", r"\b(we|you|they)'re\b": r"\1 are", r"\b(i|we|you|they)'ve\b": r"\1 have",
                 r"\b(i|we|you|it|they|that)'ll\b": r"\1 will", r"\b(i|we|you|they)'d\b": r"\1 would", r"\b(\w+)'s (?=(?:been|on|off|up|down|gone|\w+ed|\w+ing)\b)": r"\1 is "}
PART_ENDS = re.compile(r"[.!?;:,\n]+|\b(?:and|but|so|then)\b")
GREETING = re.compile(r"^(?:(?:hey|hi|hello|ok|okay|well|oh|ah|please|arty|artie|yes|yeah|good (?:morning|afternoon|evening|night))\b\s*)+")
CLOSING = re.compile(r"(?:\s+(?:arty|artie|please|too|though|as well))+$")


def one_of(words: str) -> str:
    return "(?:" + "|".join(word.strip().replace(" ", r"\s") for word in words.split(",")) + ")"


DEGREE = f"(?:{one_of('so, very, really, quite, rather, pretty, such')} )*"
PRAISE = one_of("nice, lovely, good, great, beautiful, wonderful")
CALM = one_of("quiet, sunny, rainy, windy, cloudy, snowy, long, short, busy, early, funny, sweet, small, little, big, new")
KIND = f"(?:{PRAISE}|{CALM})"
TASTY = one_of("nice, lovely, good, great, wonderful, delicious, tasty")
COLOUR = one_of("green, red, orange, yellow, golden")
GLAD = one_of("fine, well, good, great, happy, glad, ok, okay, excited, very well, all right, alright")
WHOSE = one_of("a, an, the, my, our, some, this, that, these, those, your, another")
TIME = one_of("day, morning, afternoon, evening, night, weekend, week, holiday, trip, party, picnic, walk, birthday, christmas, time")
FOOD = one_of("breakfast, lunch, dinner, tea, coffee, soup, cake, bread, chocolate")
TALE = one_of("book, books, film, films, music, song, songs, story, joke, game")
GROWING = one_of("garden, flowers, tree, trees, leaves, birds, sky, stars, moon, snow, sunshine, weather")
SMALL_ANIMAL = one_of("bird, birds, fox, hedgehog, rabbit, owl, horse")
IN_A_STORY = f"(?:{one_of('sea, river, lake, forest, garden, boat, train, dragon, princess, bear, cat, dog, moon, star, village')}|{SMALL_ANIMAL})"
SEASON = one_of("autumn, winter, spring, summer")
LIKED = f"(?:{TIME}|{FOOD}|{TALE}|{GROWING}|{SMALL_ANIMAL}|{SEASON}|{one_of('rain, sea, beach, park, cats, dogs, trains, boats')})"
FAMILY = one_of("sister, brother, mum, mom, dad, mother, father, daughter, son, wife, husband, partner, friend, friends, family, parents, children, kids, grandma, grandad, cousin")
WHEN = f"(?: {one_of('today, tonight, tomorrow, now, again, this morning, this afternoon, this evening, at the weekend, in spring, in summer, in autumn, in winter')})*"
BEFORE = f"(?: {one_of('today, yesterday, again, already, last night, last week, last weekend, this morning, this afternoon, this evening, at the weekend, at work, at home')})*"
ON_ANOTHER_DAY = f"(?: {one_of('yesterday, today, last week, last weekend, at the weekend, this morning, this afternoon')})?"
FORMS = [re.compile(form) for form in (
    one_of("yes, yeah, yep, ok, okay, sure, right, exactly, true, really, wow, nice, lovely, great, good, fine, cool, maybe, perhaps, mm+, hm+, ah+, oh+, aw+, (?:ha)+, thanks, thank you, "
           "thank you very much, go ahead, go on, of course, i see, me too, same here, why, why is that, how come, i agree, i think so, you are right"),
    one_of("how are you, how are you doing, how are you feeling, how do you feel, how is it going, how is life, how is your day, how was your day, you") + WHEN,
    f"do you (?:like|love|enjoy) (?:the )?{LIKED}|do you (?:ever )?dream|are you {DEGREE}(?:{GLAD}|there|bored)",
    f"what do you (?:think|like)|what is your favourite {one_of('colour, season, food, animal, song, book, story, film')}",
    f"tell me (?:a|another) (?:{DEGREE}{KIND} )?(?:story|joke)(?: about (?:{WHOSE} )?(?:{KIND} )?{IN_A_STORY})?|tell me about yourself",
    f"how {PRAISE}|what (?:an? )?{DEGREE}{KIND} (?:{TIME}|{TALE})(?: {one_of('it is, that is, this is, it was, that was')})?{WHEN}|what (?:an? )?{DEGREE}{PRAISE} {LIKED}",
    f"(?:it|that|this) (?:is|was) {DEGREE}(?:{PRAISE}|funny|sweet|interesting|true)|that (?:sounds|looks) {DEGREE}{PRAISE}|it (?:is|was) {DEGREE}{one_of('sunny, rainy, windy, cloudy, snowy')}{WHEN}",
    f"(?:it|that|this) (?:is|was) (?:an? )?{DEGREE}{KIND} (?:{TIME}|{TALE}){WHEN}",
    f"(?:the|my|our|this) (?:{TIME}|{TALE}) (?:is|was) {DEGREE}{KIND}",
    f"(?:the|my|our|this) {FOOD} (?:is|was|tastes|tasted|smells|smelled) {DEGREE}{TASTY}",
    f"(?:the|our) {GROWING} (?:is|are|was|were|looks|look|looked) {DEGREE}{PRAISE}{WHEN}(?: in the (?:snow|sun|rain))?",
    f"it was {DEGREE}{one_of('cold, warm, hot, chilly, mild')}|it is {DEGREE}{one_of('cold, warm, hot, chilly, mild')} (?:outside|today)",
    "it (?:is|was|has been|is been) (?:raining|snowing)(?: here)?(?: (?:outside|again|today|all day|all morning|since the morning))*",
    f"(?:i|we|my {FAMILY}) (?:just |also |really )?(?:had|enjoyed) (?:{WHOSE} )?(?:{DEGREE}{KIND} )?(?:{TIME}|{FOOD}){BEFORE}",
    f"(?:i|we) (?:just |also |really )?(?:made|cooked|baked) (?:{WHOSE} )?(?:{DEGREE}{TASTY} )?{FOOD}{BEFORE}",
    f"(?:i|we) (?:just |also |really )?(?:watched|read|enjoyed|liked|loved|listened to) (?:{WHOSE} )?(?:{DEGREE}{KIND} )?{TALE}{BEFORE}",
    f"(?:i|we) (?:just |also )?(?:saw|heard) (?:{WHOSE} )?(?:{KIND} )?{SMALL_ANIMAL}(?: in the (?:garden|park))?{BEFORE}",
    f"(?:i|we) (?:just |also )?went to the (?:sea|beach|park){ON_ANOTHER_DAY}",
    f"(?:i|we) (?:just |also )?went for (?:a|our) (?:{DEGREE}{KIND} )?walk(?: {one_of('along the river, by the sea, on the beach, in the park')})?{ON_ANOTHER_DAY}",
    f"(?:i|we) (?:really |also |just )?(?:like|love|enjoy) (?:{WHOSE} )?{LIKED}(?: in {SEASON})?",
    f"i love how (?:quiet the (?:house|garden) is|the (?:light|sky) turns {COLOUR}|the (?:trees|leaves) (?:turn|are) {COLOUR}){WHEN}",
    f"(?:my|our) {FAMILY} (?:is|are) (?:coming )?(?:to visit|to visit us|visiting|visiting us|over|here){WHEN}",
    f"(?:i|we) (?:am|are|feel|am feeling|are feeling) {DEGREE}{GLAD}{WHEN}",
    "i am (?:just )?sitting (?:here|in the (?:garden|park|sun))(?: with (?:a|my) (?:cup of )?(?:tea|coffee|book))?",
)]


def written_out(text: str) -> str:
    plain = " ".join(APOSTROPHE.sub("'", text.casefold()).split())
    for short, whole in WRITTEN_SHORT.items():
        plain = re.sub(short, whole, plain)
    return plain


def parts_of(text: str) -> list[str]:
    parts = (GREETING.sub("", part.strip()) for part in PART_ENDS.split(written_out(text)))
    return [CLOSING.sub("", part.strip()) for part in parts if part.strip()]


def is_plain(text: str) -> bool:
    return any(character.isalpha() for character in text) and all(any(form.fullmatch(part) for form in FORMS) for part in parts_of(text))
