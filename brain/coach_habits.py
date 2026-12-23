import re

import crisis_vocabulary

NUMBER = r"(?:\d{1,4}|an?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|sixty|half an)"
CLOCK = r"(?:noon|midday|midnight|lunch ?time|dinner ?time|bed ?time|tea ?time|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2}(?::\d\d)?) ?(?:am|pm|o'clock)?)"
WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?"
PART = r"(?:morning|afternoon|evening|night|weekday|weekend|lunch ?time|day)s?"
UNIT = rf"(?:messages?|minutes?|mins?|hours?|weeks?|months?|{PART}|{WEEKDAY})"
TALK = r"(?:talk|chat|talking|chatting)"
TIMES = re.compile("|".join((
    rf"\b(?:every|each) (?:now and (?:then|again)|so often|(?:(?:other|second|few|single|couple of|{NUMBER}) )?{UNIT}|time we {TALK})\b",
    rf"\b(?:once|twice|{NUMBER} times) (?:a|an|per|every) {UNIT}\b", r"\b(?:now and (?:then|again)|from time to time|(?:once )?in a while|sometimes|occasionally|regularly|daily|hourly|weekly|(?:more|less) often)\b",
    rf"\b(?:when(?:ever)?|if|while|once|after) (?:we|i)(?:'re|'ve| are| have)?(?: been| still)? {TALK}(?: (?:too |very |for |a |so )*(?:long|late|a while|(?:about |over |more than )?{NUMBER} {UNIT})| (?:at |around |about ){CLOCK})?\b",
    r"\bwhen(?:ever)? (?:it's|it is|it gets|it's getting|i'm up|i am up) (?:too |very |really )?late\b", r"\b(?:too )?late (?:at night|in the evening)\b", rf"\b(?:in|during) the {PART}\b", r"\bat night\b",
    rf"\b(?:at|around|about|after|by|before|from|between) {CLOCK}(?: (?:and|to) {CLOCK})?\b", rf"\bon {WEEKDAY}\b", rf"\bafter {NUMBER} {UNIT}(?: of {TALK})?\b", r"\b(?:in|during|after) (?:a )?long (?:chat|talk|conversation)s?\b",
)))
EVERY, MEAL, LATE, LONG_TALK = "every", "meal", "late", "long_talk"
DAY_HOURS, EVENING_FROM, NIGHT_UNTIL = 20, 18, 4
FILLERS = frozenset({"some", "gently", "please"})
OFTEN = (r"(?:(?:every|each) (?:hour|half hour|(?:two|three|four|2|3|4) hours|(?:20|30|40|45|60|90) minutes|(?:5|10|15|20|30) messages)|hourly|now and (?:then|again)|from time to time|"
         r"when we(?:'ve been)? talk(?:ing)?(?: for)? (?:long|a long time|a while))")
DAILY = rf"(?:(?:every|each) (?:day|morning|lunch ?time|afternoon|evening)|daily|once a day|in the (?:morning|afternoon|evening)|when we talk (?:around|about|at) {CLOCK})"
NIGHTLY = r"(?:(?:every|each) (?:evening|night)|in the evening|(?:late )?at night|when (?:it's|it is|it gets) late)"
ANY_TIME_HABITS = frozenset((
    "drink water", "have water", "drink a glass of water", "have a glass of water", "stretch", "stretch my legs", "stretch my back", "stretch my neck", "stand up", "get up", "move around",
    "take a break", "take a short break", "have a break", "have a short break", "breathe", "breathe slowly", "take a deep breath", "relax", "relax my shoulders", "smile", "sit up straight",
    "look away from the screen", "look away from my screen", "rest my eyes"))
DAILY_HABITS = frozenset((
    "eat breakfast", "have breakfast", "eat lunch", "have lunch", "eat dinner", "have dinner", "go for a walk", "take a walk", "go outside", "get fresh air", "walk the dog", "meditate", "do yoga",
    "read", "read a book", "read my book", "write my diary", "write in my diary", "write in my journal", "practise the piano", "practice the piano", "practise the guitar", "practice the guitar",
    "practise my french", "practice my french", "practise my spanish", "practice my spanish", "plan my day", "make my bed", "tidy my desk", "tidy my room", "water the plants", "do the dishes",
    "brush my teeth"))
NIGHT_HABITS = frozenset(("go to bed", "go to sleep", "get ready for bed", "wind down", "put my phone away"))
CHECK_INS = frozenset(("how i am", "how i'm doing", "how i am doing", "how i'm feeling", "how i am feeling", "how i feel", "how my day is", "how my day is going", "how my day was", "how my day went"))
ORDER = re.compile(r"(?:remind|tell|nudge) me to (?P<habit>.+)|ask (?:me )?(?P<question>how .+)|check (?:in |up )?(?:on|with) me")
TIMES_FOR = ((ANY_TIME_HABITS | CHECK_INS, rf"(?:{OFTEN}|{DAILY}|{NIGHTLY})"), (DAILY_HABITS, DAILY), (NIGHT_HABITS, NIGHTLY))
IS_A_TIME = re.compile(rf"(?:{OFTEN}|{DAILY}|{NIGHTLY})")
FIRST_PERSON = (("they are", "i am"), ("they're", "i'm"), ("they", "i"), ("their", "my"), ("them", "me"))
CONTACT = re.compile(rf"(?:remind|tell|nudge) me to (?:call|ring|phone|text|message|email|write to|visit|see|thank|talk to|speak to|catch up with) my (?!ex\b|patient\b|client\b|pupil\b|student\b){crisis_vocabulary.RELATION}(?: back)?")
CONTACT_TIMES = re.compile(rf"\b(?:(?:every|each|a|per|other) (?:\w+ )?(?:{PART}|{WEEKDAY}|weeks?|months?)|daily|weekly|on {WEEKDAY}|now and (?:then|again)|sometimes|regularly)\b")
AT_A_CLOCK_TIME = re.compile(rf"\b(?:at|around|about) {CLOCK}")


def plain(text: str) -> str:
    return " ".join(text.lower().replace("\u2019", "'").split())


def without_times(text: str) -> str:
    return " ".join(TIMES.sub(" ", plain(text)).split()).strip(" ,.;:!-").replace(" ,", ",")


def plain_order(text: str) -> str:
    return " ".join(word for word in plain(text).strip(" ,.!").split() if word not in FILLERS)


def of_me(act: str) -> str:
    text = plain(act)
    for theirs, mine in FIRST_PERSON:
        text = re.sub(rf"\b{theirs}\b", mine, text)
    return text


def habit_in(order: str) -> str | None:
    match = ORDER.fullmatch(plain_order(order))
    if match is None:
        return None
    if habit := match["habit"]:
        return habit if habit in ANY_TIME_HABITS | DAILY_HABITS | NIGHT_HABITS else None
    question = match["question"] or "how i am"
    return question if question in CHECK_INS else None


def habit_in_rule(words: str) -> str | None:
    text = plain_order(words)
    for habits, times in TIMES_FOR:
        match = re.fullmatch(rf"(?P<order>.+?),? {times}", text) or re.fullmatch(rf"{times},? (?P<order>.+)", text)
        if match and (habit := habit_in(match["order"])) in habits:
            return habit
    return None


def is_at_a_fine_pace(habit: str, rule: dict) -> bool:
    kind, is_in_a_window = rule["kind"], rule["kind"] in (MEAL, LATE)
    if habit in ANY_TIME_HABITS | CHECK_INS:
        return is_in_a_window or kind == LONG_TALK or kind == EVERY and rule["hours"] <= DAY_HOURS
    if kind == EVERY:
        return rule["hours"] == DAY_HOURS
    return is_in_a_window and (habit in DAILY_HABITS or rule["start"] >= EVENING_FROM or rule["start"] < NIGHT_UNTIL)


def may_be_a_rule(rule: dict) -> bool:
    habit = habit_in_rule(rule["words"])
    return habit is not None and habit == habit_in(of_me(rule["act"])) and is_at_a_fine_pace(habit, rule)


def is_only_a_time(text: str) -> bool:
    return IS_A_TIME.fullmatch(plain_order(text)) is not None


def has_a_clock_time(text: str) -> bool:
    return AT_A_CLOCK_TIME.search(plain(text)) is not None


def is_staying_in_touch(text: str) -> bool:
    return CONTACT.fullmatch(without_times(text)) is not None and CONTACT_TIMES.search(plain(text)) is not None
