import re

GOOD, TIRED, STRESSED, WORRIED, LOW = MOODS = ("good", "tired", "stressed", "worried", "low")
HEAVY = frozenset({TIRED, STRESSED, WORRIED, LOW})
HOW_MUCH = (r"(?:(?:so|really|very|pretty|a bit|a little|quite|super|completely|totally|just|too|absolutely|kind of|kinda|dead|proper|"
            r"bloody|feeling|still|all|honestly|well|such|utterly|actually)\s+)*")
GENTLY = r"(?:(?:so|really|very|pretty|a bit|a little|quite|just|kind of|kinda|proper|bloody|feeling|honestly|actually)\s+)*"
OPENERS = (r"^\W*(?:(?:so|well|god|honestly|ugh|oh|hey|hi|hello|arty|morning|evening|good morning|good evening|yeah|yep|no|tbh|actually|"
           r"right|ok|okay|and|but|man|mate|phew|because|cos|also|though|anyway|today|tonight)\b\W*)*")
I_AM = r"(?:i['\u2019]?m|i am|i feel|i['\u2019]?m feeling|i am feeling|feeling)\s+"
I_FEEL = r"(?:i feel|i['\u2019]?m feeling|i am feeling|feeling)\s+"
WHEN = (r"(?:\s+(?:today|tonight|now|right now|at the moment|this (?:morning|afternoon|evening|week)|again|already|"
        r"after (?:work|that|today|all that|the gym|school|uni|college|that shift)|from work|thanks|thank you|mate|arty|to be honest|tbh))*")
SENTENCE_END = r"\W*$"
TIRED_WORDS = (r"(?:tired|exhausted|knackered|shattered|worn out|drained|sleepy|wiped out|wiped|done in|run down|pooped|cream crackered|"
               r"ready for bed)")
STRESSED_WORDS = r"(?:stressed(?: out)?|overwhelmed|burnt out|burned out|frazzled|swamped|under (?:a lot of|so much) pressure)"
WORRIED_WORDS = r"(?:worried|nervous|anxious|on edge)"
LOW_WORDS = r"(?:sad|fed up|gutted|upset|grumpy|in a (?:bad|foul) mood|homesick)"
LOW_FEELINGS = r"(?:down|flat|rubbish|rough|crap|not great)"
GOOD_WORDS = (r"(?:great|happy|brilliant|fantastic|amazing|buzzing|over the moon|chuffed|in a (?:good|great) mood|really good|so good|"
              r"on top of the world|thrilled|delighted)")
GOOD_FEELINGS = r"(?:good|better|cheerful|positive|relaxed|rested|refreshed)"
THING_AHEAD = (r"(?:exams?|tests?|driving test|theory test|mocks?|finals|interview|presentation|audition|viva|match|game|race|gig|concert|recital|"
               r"work|uni|school|college|homework|coursework|revision|essay|project|deadlines?|trip|flight|holiday|party|wedding|tomorrow|today)")
ABOUT = (rf"(?:\s+(?:about|with|by|over)\s+(?:(?:my|the|this|our|all|all my|all this)\s+)?(?:(?:big|first|job|final|maths|english|science|history|"
         rf"music|school|uni|college|work)\s+)?{THING_AHEAD})?")
A_DAY = (rf"(?:(?:i['\u2019]?ve had|i had|had|it['\u2019]?s been|it has been|it was|today was|today['\u2019]?s been|today has been|been|what|"
         rf"having|i['\u2019]?m having)\s+)(?:an?\s+)?{HOW_MUCH}(?:an?\s+)?")
TODAY_WAS = r"today(?:['\u2019]s been| was| has been)\s+"
DAY = r"\s+(?:day|one|week)"
GOOD_DAY = r"(?:good|great|lovely|brilliant|amazing|fantastic|nice|wonderful|cracking|best)"
LOW_DAY = r"(?:rough|awful|horrible|bad|tough|rubbish|terrible|hard|shit|crap|rotten|miserable)"
SHAPES = tuple((mood, re.compile(f"{OPENERS}(?:{shape}){WHEN}{SENTENCE_END}", re.IGNORECASE)) for mood, shape in (
    (TIRED, rf"{I_AM}{HOW_MUCH}{TIRED_WORDS}|{HOW_MUCH}(?:knackered|shattered|exhausted|tired)|{A_DAY}(?:long|tiring|exhausting){DAY}|{TODAY_WAS}{HOW_MUCH}(?:long|tiring|exhausting)"),
    (STRESSED, rf"{I_AM}{HOW_MUCH}{STRESSED_WORDS}{ABOUT}|{HOW_MUCH}stressed(?: out)?|{A_DAY}(?:stressful|hectic|manic){DAY}|{TODAY_WAS}{HOW_MUCH}(?:stressful|hectic|manic)"),
    (WORRIED, rf"{I_AM}{HOW_MUCH}{WORRIED_WORDS}{ABOUT}"),
    (LOW, rf"{I_AM}{GENTLY}{LOW_WORDS}|{I_FEEL}{GENTLY}{LOW_FEELINGS}|{A_DAY}{LOW_DAY}{DAY}|{TODAY_WAS}{GENTLY}{LOW_DAY}|"
          rf"{LOW_DAY} day today"),
    (GOOD, rf"{I_AM}{HOW_MUCH}{GOOD_WORDS}|{I_FEEL}{HOW_MUCH}{GOOD_FEELINGS}|{A_DAY}{GOOD_DAY}{DAY}|{TODAY_WAS}{HOW_MUCH}{GOOD_DAY}|{HOW_MUCH}{GOOD_DAY} day today"),
))


def mood_in(clause: str) -> str | None:
    return next((mood for mood, shape in SHAPES if shape.match(clause)), None)
