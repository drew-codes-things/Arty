import re

APPEARANCE_PATTERN = (r"\bhow (?:(?:do|does|did|will|would) )?(?:i|my)\b.{0,40}?\blook\b(?!\s+(?:up|for|into|at|after|through|out|around)\b)"
                      r"|\b(?:do|will|would) i look\b(?!\s+(?:up|for|into|at|after|through|out|around)\b)"
                      r"|\bwhat (?:do|does) i look like\b"
                      r"|\b(?:outfit|wearing|dressed|clothes|clothing|shirt|jacket|tie|hair|haircut|hairstyle|beard|shave|makeup|skin|"
                      r"posture|slouch\w*|grooming|groomed|appearance|lighting)\b"
                      r"|\bbackground (?:for|ok|okay|good|tidy|messy)\b"
                      r"|\b(?:for|on|in) (?:a|my|the) (?:video )?(?:call|meeting|interview|zoom|stream)\b"
                      r"|\b(?:does|do|will) (?:this|these|it) (?:match|go with|suit)\b")
APPEARANCE_QUESTION = re.compile(APPEARANCE_PATTERN, re.IGNORECASE)
APPEARANCE_GUIDANCE = ("They are asking how they look, so give honest, specific, kind and practical feedback: say what works, "
                       "what to change, and one or two concrete suggestions they can act on now. Talk only about what is visible: "
                       "clothes, hair, grooming, posture, lighting, framing and what is behind them. Never guess their identity, "
                       "age, ethnicity, health or any other sensitive trait, never rate how attractive they are with a number or a "
                       "score, and never compare them to other people.")


def is_appearance_question(question: str) -> bool:
    return bool(APPEARANCE_QUESTION.search(question or ""))


def with_guidance(prompt: str, question: str) -> str:
    return f"{prompt} {APPEARANCE_GUIDANCE}" if is_appearance_question(question) else prompt


OWN_SCREEN_TOOL = "computer_look"
SCREEN_WORDS = r"(?:screens?|desktop|monitors?|windows?|tabs?|computer|pc|laptop)"
SCREEN_ONLY_WORDS = r"(?:screens?|desktop|monitors?|windows?|tabs?)"
APP_WORDS = (r"(?:discord|slack|teams|whatsapp|telegram|signal|messenger|steam|spotify|browser|chrome|firefox|terminal|"
             r"vs ?code|code editor)")
CHAT_APPS = (r"(?:discord|slack|whatsapp|telegram|steam|(?:teams|signal)(?=\s+(?:messages|chats?|dms|app)\b))")
LOOK_VERBS = r"(?:look(?:ing)? (?:at|in|on|through)|have a look (?:at|in|on)|take a look (?:at|in|on))"
OWN_SCREEN_REQUEST = re.compile(
    rf"\b{LOOK_VERBS}\s+(?:my|this|the)\s+(?:own\s+)?(?:{SCREEN_WORDS}|{APP_WORDS})\b(?!['’]s)|"
    rf"\bwhat(?:['’]s| is) (?:on|in|open on|open in|showing on)\s+(?:my|this|the)\s+(?:{SCREEN_ONLY_WORDS}|{CHAT_APPS})\b|"
    rf"\bwhat (?:you|u) (?:can )?see (?:on|in)\s+(?:my|this|the)\s+(?:{SCREEN_ONLY_WORDS}|{APP_WORDS})\b|"
    rf"\b(?:read|check|see)\s+(?:this|my|the)\s+(?:{SCREEN_ONLY_WORDS})\b|"
    rf"\b(?:read|check)\s+my\s+{CHAT_APPS}\b(?!['’]s)", re.IGNORECASE)
RELATIONS = (r"(?:girlfriend|boyfriend|wife|husband|partner|ex|son|daughter|kids?|child(?:ren)?|mum|mom|dad|mother|father|"
             r"brother|sister|flatmate|roommate|housemate|friends?|boss|colleagues?|cousin|nan|gran\w*|neighbou?r)")
NOT_POSSESSIVE = r"(?!(?:my|what|it|that|there|here|let|this|where|how|who)['’]s)"
RELATION_ACTS = (r"(?:texting|messaging|talking|chatting|saying|sending|visit\w*|search\w*|watch\w*|looking at|doing|"
                 r"typed|wrote|posted|browsed|viewed|logged in|left)")
SOMEONE_ELSES = re.compile(r"\b(?:his|her|their|someone(?: else)?['’]s|somebody(?: else)?['’]s|"
                           rf"{NOT_POSSESSIVE}\w+['’]s|my {RELATIONS})\s+(?:\w+\s+)?"
                           rf"(?:{SCREEN_WORDS}|{APP_WORDS}|phone|account|messages|dms|chats?|texts?|history)\b|"
                           r"\b(?:spy\w*|snoop\w*|secretly|behind (?:his|her|their) back|"
                           r"without (?:\w+\s+){0,2}(?:knowing|noticing|permission|consent))\b|"
                           r"\b(?:she|he|they)(?:['’]s|['’]ve| has| have| is| are| was| were)?\s+(?:been\s+)?"
                           r"(?:texting|messaging|talking|chatting|saying|sending|visit\w*|search\w*|watch\w*|looking at|doing)\b|"
                           r"\bleft\b[^.?!]{0,40}\blogged in\b|\b(?:someone|somebody) else\b|"
                           rf"\bmy {RELATIONS}(?:['’]s)?\s+(?:(?:has|have|had|is|was|['’]s)\s+)?(?:been\s+)?{RELATION_ACTS}\b",
                           re.IGNORECASE)
NOT_A_PERSON = r"(?!(?:My|Your|It|What|That|There|Here|Let|He|She|Who|This|The|Arty|Discord|Slack|Teams|Steam|Spotify)\b)"
NOT_A_THING = (r"(?!(?:my|the|a|an|this|that|these|those|me|you|us|them|it|two|both|your|his|her|their|our|tabs?|"
               r"windows?|screens?|apps?)\b)")
NAMED_PEOPLES = re.compile(
    rf"(?i:\bbetween\s+(?!{APP_WORDS}\s+and\s+{APP_WORDS}\b){NOT_A_THING}[a-z]+\s+and\s+{NOT_A_THING}[a-z]+\b)|"
    rf"\b{NOT_A_PERSON}[A-Z][a-z]+['’]s\s+(?i:(?:\w+\s+)?(?:messages|dms|chats?|texts?|account|posts?|phone|history|"
    r"conversations?|inbox|emails?|profile|photos))\b|"
    rf"\b(?i:has|is|was|had)\s+{NOT_A_PERSON}[A-Z][a-z]+\s+been\b|"
    r"(?i:\bforgot to log out\b|\bstill logged in\b)")


def asks_to_look_at_own_screen(text: str) -> bool:
    text = text or ""
    return bool(OWN_SCREEN_REQUEST.search(text)) and not (SOMEONE_ELSES.search(text) or NAMED_PEOPLES.search(text))

