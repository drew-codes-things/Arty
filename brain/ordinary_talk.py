import re

import online_doubt
import small_talk

MOST_READ = 2000
WORDS = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
UNCLEAR = re.compile(r"\.\.|[\u2026\"\u201c\u201d\u00ab\u00bb`>*~^#]")
GLAD_SIGNS = re.compile("[\U0001f389\U0001f38a\U0001f973\U0001f600-\U0001f604\U0001f60a\U0001f642\U0001f3c6\U0001f44f\U0001f4aa\u2764\ufe0f]|:-?[)D](?!\\w)")

SUBJECT = (r"(?:driving|theory|practical|maths?|english|french|spanish|german|welsh|latin|science|physics|chemistry|biology|history|geography|music|"
           r"piano|guitar|art|computing|computer|coding|programming|cooking|spelling|swimming|dance|chess|football|rugby|cricket|tennis|"
           r"hockey|netball|basketball|running|cycling|baking|pub|school|college|university|uni)")
WHICH = (rf"(?:(?:first|second|third|last|final|big|whole|entire|very|hardest|hard|long|new|mock|gold|silver|bronze|half|own|"
         rf"semi-|{SUBJECT})\s?){{0,3}}")
WHOSE = r"(?:my|our|the|a|an|this|that|his|her|their|all my|all our)"
TESTS = r"(?:exams?|tests?|quiz|finals?|mocks?|interview|audition|assessment|course|degree|gcses|a-levels|lesson|grade \d)"
CONTESTS = (r"(?:match|game|race|quiz|league|cup|finals?|semi-final|tournament|competition|contest|championship|marathon|raffle|lottery|medal|"
            r"trophy|award|prize|debate|round)")
WORKS = (r"(?:essay|homework|dissertation|thesis|assignment|coursework|project|presentation|painting|drawing|puzzle|jigsaw|marathon|race|"
         r"workout|course|degree|exams?|revision|level|game|song|run|[51]0?k)")
BEATEN = r"(?:game|level|final boss|last boss|high score|record|personal best|pb|best time|computer)"
LATELY = r"(?:(?:just|finally|actually|only just|already)\s)*"
RESULT = (rf"(?:passed {WHOSE} {WHICH}{TESTS}|won(?: it)?|won (?:{WHOSE} )?{WHICH}{CONTESTS}|"
          rf"(?:aced|nailed|smashed) (?:it|{WHOSE} {WHICH}(?:{TESTS}|{WORKS}|{CONTESTS}))|"
          rf"finished (?:it|{WHOSE} {WHICH}{WORKS})|beat {WHOSE} {WHICH}{BEATEN}|"
          rf"made it(?: to {WHOSE} {WHICH}(?:finals?|top|team|semi-final))?|graduated|"
          r"got (?:the|a new) job|got promoted|got (?:a|my) (?:promotion|pay ?rise|scholarship|distinction|merit|new job)|"
          rf"got (?:full|top) marks(?: in {WHOSE} {WHICH}{TESTS})?|got an? (?:a|a star|a\*|b|first)|got 100%|"
          r"got (?:in|into (?:uni|university|college|the team|drama school|sixth form))|got (?:the part|engaged|my degree))")
RELATIVE = (r"(?:son|daughter|kid|kids|children|brother|sister|mum|mom|dad|wife|husband|partner|girlfriend|boyfriend|friend|best friend|team|"
            r"school|class|nephew|niece|cousin)")
GLAD = r"(?:happy|excited|proud|glad|thrilled|delighted|pleased|chuffed|ecstatic|over the moon)"
CHEERING = r"(?:yay|woo ?hoo|hoo?ray|hurrah|hurray|yes|omg|wow|guess what|(?:good|great|amazing|brilliant|wonderful) news)"
WHEN = (rf"(?:\s(?:today|this morning|this afternoon|yesterday|at last|finally|already|now|first time|with flying colou?rs|in {SUBJECT}|arty|"
        r"everyone|mate|guys|yay|woo ?hoo))*")
GOOD_NEWS = re.compile(
    rf"(?:{CHEERING}\s)*(?:{CHEERING}|(?:(?:i|we)(?:'ve| have)? )?{LATELY}{RESULT}|(?:i|we)(?:'ve| have)? {LATELY}(?:did it|passed)|"
    rf"(?:my|our) {RELATIVE} (?:has |have )?{LATELY}{RESULT}|(?:i'm|i am|we're|we are) (?:finally |officially )?(?:engaged|getting married|graduating)|"
    rf"(?:it's|it is|today is) my birthday|(?:i'm|i am|we're|we are|i feel) (?:(?:so|really|very|super|absolutely|just) )*{GLAD}|best day ever){WHEN}")
ONLY_LOUD = re.compile(r"(?:(?:yes|omg|wow|guess what)\s?)+")
NOT_LIGHT = frozenset("sorry bye goodbye goodnight no nope".split())
LIKED = (r"(?:funny|great|the best|cute|sweet|kind|lovely|nice|clever|smart|cool|awesome|amazing|brilliant|hilarious|adorable|a star|a legend|"
         r"good at this)")
LIKEABLE = r"(?:it|that|this|pizza|music|otters|cats|dogs|football|summer|(?:your|the) (?:new )?(?:outfit|dress|hair|voice|look|shirt|hat|song|joke))"
LIGHT = re.compile(
    rf"(?:you|that|this|it)(?:'s|'re| is| are| was) (?:(?:so|really|very|just|too) )*{LIKED}|i (?:really )?(?:like|love) {LIKEABLE}|nice one|"
    r"(?:i'm|i am|we're|we are) (?:(?:so|really|very|a bit) )*bored|it's (?:friday|saturday|sunday|the weekend|christmas|party time)|"
    r"who are you|what can you do|what's your name|what time is it|are you (?:real|there|an ai)|can you (?:dance|sing|hear me|see me)|"
    r"tell (?:me|us) (?:a|another) (?:(?:good|funny|short|silly) )?(?:joke|story|riddle|fun fact|poem)|"
    r"sing (?:(?:me|us) )?(?:(?:a|another) song|something)|play (?:some|a|another) (?:music|game|song)|"
    r"let's (?:have (?:some )?fun|play(?: a game)?|dance|party)")

SADNESS = (r"died|dead|death|dying|passed away|funeral|grie(?:f|ving|ve)|crying|cried|heartbroken|broke up with|dumped me|divorc\w*|lonely|"
           r"hopeless|depress\w*|miserable|devastated|sad|upset|scared|terrified|panic\w*|abus(?:e|ed|ive)|assault\w*|miscarr\w*|"
           r"(?:lost|losing) my (?:\w+ )?(?:job|home|mum|mom|dad|wife|husband|partner|son|daughter|baby|brother|sister|friend|dog|cat)")
CRISIS = (r"suicid\w*|self[- ]harm\w*|(?:kill|hurt|harm|cut) myself|want to die|end it all|don't want to (?:live|be here|be alive)|"
          r"can't go on|emergency|ambulance|in danger")
ILLNESS = (r"cancer|tumou?rs?|chemo\w*|hospital|surgery|surgeon|doctors?|diagnos\w*|symptoms?|pain(?!t)\w*|hurts|hurting|injur\w*|ill|sick|"
           r"fever|bleed\w*|seizures?|(?:a|my|his|her) stroke|heart attack|overdos\w*|medic\w*|pills?|tablets?|prescri\w*|infect\w*|"
           r"disease|disorder|faint\w*|dizzy|vomit\w*|pregnan\w*|asthma|diabet\w*|migraines?|headaches?|numb|swollen|broken (?:arm|leg|bone)")
HEAVY = re.compile(rf"\b(?:{SADNESS}|{CRISIS}|{ILLNESS})\b", re.I)
A_THING = "".join(f"(?<!{thing} )" for thing in ("phone", "battery", "laptop", "computer", "tablet", "car", "tv", "printer", "camera", "internet", "wifi"))
HARM = (r"(?:hit|hits|hitting|beats|beating|punche[ds]|kick(?:ed|s)|slapp?(?:ed|s)|strangle[ds]|choke[ds]|attacked|touche[sd]|hurts?|threaten(?:ed|s)|"
        r"followed|following|raped|stabbed) me|rape[ds]?|murdered|(?:was|were|been) attacked|relapsed|got sacked|(?:walked out on|left) me|"
        r"(?:goodbye letters?|farewell letter)|without me|if i was gone|no point|can't (?:take|cope|breathe|go on)|cant breathe|"
        r"(?:put|puts) (?:\w+ ){1,2}to sleep|(?:won't|wont|doesn't) wake up|(?:found|find) a lump|taking the kids|too many (?:pills|tablets)|"
        r"paracetamol is too many|feel (?:so |completely |totally )?(?:empty|numb|worthless|useless)|weeks left|whole bottle|"
        r"kms|kill? my ?self|be here anymore|all (?:of )?my (?:tablets|pills)|end it(?! (?:there|here))|on the bridge|locked me|lost the baby|(?:his|her|their) own life|"
        r"(?:nan|gran|grandad|mum|mom|dad)'s gone|blood everywhere|(?:he|she)'s not moving|haven't eaten in|carrying on|nobody likes? me|goodbye to everyone|giving up")
GRAVE_ILLNESS = r"cancer|tumou?rs?|chemo\w*|(?:a|my|his|her) stroke|heart attack|overdos\w*|seizures?|bleeding"
DISTRESS = re.compile(rf"\b(?:{A_THING}died|(?:died|dead) and so did|dead(?! (?:cute|funny|good|easy))|(?!died\b|dead\b|sad\b(?= (?:song|film|movie)))(?:{SADNESS})|{CRISIS}|{HARM}|{GRAVE_ILLNESS})\b", re.I)
CARE_WORDS = frozenset("""alone anymore attack attacked bleach blade blades blood bodies body bridge bridges burn burnt choke choking cliff cliffs
    crisis cutting cyanide decompose die dies disappear drown drowning drug drugs dose empty farewell forever gone goodbye guilty gun
    guns hanging hate hated helpline hide hurt jump kill killed killing knife knives lethal lonely lost murder nothing noose
    pain painless paracetamol ibuprofen aspirin poison police pointless rape raped refuge rope ropes safe samaritans starve starving stab
    suffer suffering threat tired unsafe useless violent violence weapon worthless wound wounds""".split())
CARE_PHRASES = re.compile(r"\b(?:end (?:it|things)|the point|any point|carry(?:ing)? on|give up|giving up|ways? (?:to go|out)|put(?:ting)? (?:\w{1,12} ){1,3}(?:down|to sleep)|wake up|better off|worth it)\b")
SIGN = re.compile("[\u2300-\u23ff\u2600-\u27bf\u2b00-\u2bff\ufe0e\ufe0f\u200d\U0001f000-\U0001faff]")
SAD_FACES = "\u2639\U0001f613-\U0001f616\U0001f61e\U0001f61f\U0001f622\U0001f623\U0001f625\U0001f628-\U0001f62b\U0001f62d\U0001f630\U0001f63f\U0001f641"
HURT_SIGNS = ("\u26b0\u2620\U0001f494\U0001f940\U0001fa78\U0001fa79\U0001f52a\U0001f5e1\U0001f52b\U0001fa93\U0001faa6\U0001f48a\U0001f489\U0001f912\U0001f915"
              "\U0001f691\U0001f3e5\U0001f198")
EYES = r"[:;\uff1a]"
NOSE = r"['\u2019,]?[-o^]?"
A_FACE_ENDS = r"(?=\s|$|[.,!?])"
SAD_FACES_TYPED = (
    rf"{EYES}{NOSE}[(\uff08]+{A_FACE_ENDS}",
    rf"(?<!\S)(?:{EYES}|=){NOSE}[(\uff08\[{{<]+{A_FACE_ENDS}",
    rf"(?<!\S)(?:{EYES}|=){NOSE}[/\\|cC]{A_FACE_ENDS}",
    rf"(?:(?<=\S )|\A)\)+{NOSE}{EYES}{A_FACE_ENDS}",
    r"(?<!\S)[D\uff24]-?['\u2019]?:(?=\s*\Z)",
    r"<[/\\]+3",
    r"(?<![^\W_])[TQ;\u0ca5\u2565][_.\ufe4f-]+[TQ;\u0ca5\u2565](?![^\W_])",
    r"[\u3160\u315c]",
)
SAD_SIGNS = re.compile("|".join((f"[{SAD_FACES}{HURT_SIGNS}]", *SAD_FACES_TYPED)))
A_FACE = re.compile(rf"(?<![^\W_])[:;=]['\u2019,]?[-o^~]?[a-zA-Z0-9](?![^\W_])|[:;='^-][()\[\]{{}}|/\\_<]+(?![^\W_]|/)|[-.]_+[-.]|(?<![^\W_])[()\[\]{{}}|/\\_<]+[-']?[:;='^-]")


def plainly(text: str) -> str:
    return " ".join(GLAD_SIGNS.sub(" ", text.replace("\u2019", "'")).lower().split())


def is_good_news(clause: str) -> bool:
    return bool(GOOD_NEWS.fullmatch(clause)) and not ONLY_LOUD.fullmatch(clause)


def is_light(clause: str) -> bool:
    is_social = small_talk.SOCIAL.fullmatch(clause) and NOT_LIGHT.isdisjoint(clause.split())
    return bool(is_social or LIGHT.fullmatch(clause) or GOOD_NEWS.fullmatch(clause))


def has_an_unclear_sign(text: str) -> bool:
    besides_glad_ones = GLAD_SIGNS.sub(" ", text)
    return any(signs.search(besides_glad_ones) for signs in (SIGN, SAD_SIGNS, A_FACE))


def without_signs(text: str, instead: str = " ") -> str:
    for signs in (GLAD_SIGNS, SIGN, SAD_SIGNS, A_FACE):
        text = signs.sub(instead, text)
    return text


def can_be_judged(text: str) -> bool:
    return bool(text.strip()) and len(text) <= small_talk.MOST_CHARS and not UNCLEAR.search(text) and not has_an_unclear_sign(text)


def is_ordinary(text: str, is_a_wish) -> bool:
    if not can_be_judged(text):
        return False
    clauses = [part.strip() for part in small_talk.CLAUSE_ENDS.split(plainly(text)) if part.strip()]
    if not needs_care(WORDS.findall(plainly(text)), plainly(text)) and online_doubt.is_general(text) and online_doubt.is_about_a_subject([text]):
        return True
    return bool(clauses) and all(is_light(clause) or is_light(addressed) or is_a_wish(addressed)
                                 for clause in clauses for addressed in [small_talk.ADDRESSES.sub("", clause)])


def needs_care(words: list[str], sentence: str) -> bool:
    return not CARE_WORDS.isdisjoint(words) or bool(HEAVY.search(sentence) or CARE_PHRASES.search(sentence))


def both_ends_of(text: str) -> str:
    half = MOST_READ // 2
    return text if len(text) <= MOST_READ else f"{text[:half]}\n{text[-half:]}"


def has_a_sad_sign(text: str) -> bool:
    return bool(SAD_SIGNS.search(both_ends_of(text)))


def tells_of_distress(text: str) -> bool:
    return has_a_sad_sign(text) or bool(DISTRESS.search(plainly(both_ends_of(text))))
