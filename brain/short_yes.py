import re

from look_alikes import EVERY_LOOK_ALIKE

ANSWERS_ANOTHER = "answers_another"
YES_WORDS = (r"y|yes|yea|yeah|yep|yup|yes sir|aye|ok|okay|okey|k|kk|sure|alright|all right|right|correct|exactly|fine|great|perfect|cool|absolutely|definitely|"
             r"of course|sounds good|go on|go ahead|go for it|go|carry on|continue|proceed|keep going|do it|do that|do so|do this|please do|make it so|"
             r"approved?|confirm(?:ed)?|agreed|send it|post it|publish it|that's fine|that's ok(?:ay)?|works for me|why not|whatever you think|if you (?:want|like)|as you like|warum nicht|wie du meinst|wenn du (?:willst|magst)|"
             r"ja|jo|jep|jup|joa|jawohl|klar|na klar|alles klar|gerne?|genau|passt|einverstanden|nat\u00fcrlich|sicher|in ordnung|los|leg los|weiter|mach weiter|"
             r"mach(?:e)?(?: (?:das|es|mal|ruhig|so))+|mach|mach's|tu (?:es|das)|ja bitte|"
             r"oui|si|s\u00ed|da|\u0434\u0430|sim|tak|evet|hai|\u306f\u3044|\u662f|\u597d|vale|d'accord|"
             r"yess+|yeahh+|sure thing|certainly|indeed|by all means|sounds (?:great|perfect|fine)|(?:good|great) idea|that(?:'d| would) be (?:great|good|nice|lovely|perfect|helpful)|"
             r"sehr gerne?|auf jeden fall|selbstverst\u00e4ndlich|unbedingt|perfekt|super|gute idee|das w\u00e4re (?:gut|nett|super|toll)|"
             r"ouais|bien s\u00fbr|bien sur|\u00e7a marche|(?:vas|allez) y|fais (?:le|\u00e7a)|volontiers|avec plaisir|parfait|entendu|tr\u00e8s bien|bonne id\u00e9e|"
             r"claro(?: que s[i\u00ed])?|por supuesto|desde luego|adelante|hazlo|dale|venga|de acuerdo|perfecto|muy bien|buena idea|"
             r"let's (?:do (?:it|this|that)|go)|that works")
POLITE = (r"please|pls|plz|bitte|thanks(?: a lot| so much)?|thank you(?: (?:so|very) much)?|many thanks|thx|cheers|danke(?: (?:dir|sch\u00f6n|sehr))?|vielen dank|dankesch\u00f6n|"
          r"merci(?: (?:beaucoup|bien))?|s'il (?:te|vous) pla[i\u00ee]t|stp|svp|(?:muchas )?gracias|por favor|arty")
WITH_A_YES = rf"{POLITE}|and|und|now|jetzt|then|dann|just|for me|f\u00fcr mich|mal|doch|sofort|you can|you may"
OPENS_A_YES = r"oh|ah|please|bitte|por favor|s'il (?:te|vous) pla[i\u00ee]t|(?:(?:hey|hi|hello|hallo|ok|salut|hola) )?arty"
THANKS_AND_A_YES = r"(?:thanks|thank you|cheers|danke|merci|gracias)\W+(?=(?:yes|yeah|yep|ja|oui|si|s\u00ed)\b)"
SAID_WITH_A_SNEER = re.compile(r"\W*(?:oh\W+)?(?:yeah+|yea|sure)\W+right\W*", re.IGNORECASE)
FRENCH_HYPHEN = re.compile(r"(?<=\w)-(?=(?:y|le|la|les)\b)", re.IGNORECASE)
PLAIN_YES_SIGNS = "\U0001f44d\U0001f44c\u2705\u2714\u2611\U0001f197"
KIND_SIGNS = "\U0001f64f\U0001f44f\U0001f91d\U0001f642\U0001f600\U0001f60a\u2764\U0001f4af\U0001fae1"
YES_SIGNS = PLAIN_YES_SIGNS + KIND_SIGNS
SIGNS_BESIDE_A_YES = (YES_SIGNS + "\u2713\U0001f603\U0001f604\U0001f601\u263a\U0001f970\U0001f917\u2665\U0001f9e1\U0001f49b\U0001f49a\U0001f499\U0001f49c\U0001faf6"
                      "\U0001f389\U0001f38a\U0001f973\U0001f64c\U0001f64b")
SIGN_ENDINGS = re.compile(rf"(?<=[{SIGNS_BESIDE_A_YES}])(?:[\U0001f3fb-\U0001f3ff]\ufe0f?|\ufe0f)")
SENT_AS_A_STICKER = re.compile(rf"(?<=[{SIGNS_BESIDE_A_YES}]) ?\(sent as a sticker\)\Z", re.IGNORECASE)
SPELLED_SIGNS = re.compile(r"[+]1|:(?:\+1|thumbsup|ok_hand|white_check_mark):", re.IGNORECASE)
WRITTEN_SMILES = re.compile(r"(?:(?<=[\w\s.,!])|\A)(?::-?\)|\^\^)(?=\s|\Z)")
MARKS_OF_OTHER_LANGUAGES = str.maketrans({"\u2019": "'", "\u3002": ".", "\uff01": "!", "\u2026": "...", "\u00a0": " ", "\u202f": " ", "\u2009": " "})
OPENING_MARK = re.compile(r"\A\u00a1(?=\w)")
BETWEEN_TWO_PARTS = re.compile(r"(?<=\w)(?:\s+[-\u2013\u2014]\s+|;\s+)(?=\w)")
POLITE_IN_BRACKETS = re.compile(r"(?<=\w )\((please|bitte|thanks|thank you|thx|danke)\)", re.IGNORECASE)
BOLD = re.compile(r"(?<!\w)(\*\*|__|\*)(?![\s*_])([^*_]*)(?<!\s)\1(?!\w)")
LETTERS_LIKE_OTHERS = "\u0130\u0131\u017f\u212a"
IS_NO_YES = re.compile(rf"[^\w .,!'\t\r\n{SIGNS_BESIDE_A_YES}]|[_{LETTERS_LIKE_OTHERS}]|(?<!\w)'|'(?!\w)|\A[.,!]")
A_YES = re.compile(rf"\W*(?:(?:{OPENS_A_YES})\W+|{THANKS_AND_A_YES})*(?:{YES_WORDS})(?:\W+(?:{YES_WORDS}|{WITH_A_YES}))*\W*|[{YES_SIGNS}\s]+", re.IGNORECASE)
MOST_YES_CHARS = 80
MOST_WISH_CHARS = 500
HOW_IT_GOES = r"right(?!\s+(?:now|away))|correct|exactly|fine|great|perfect|cool|definitely|absolutely|sure|alright|all\s+right"
SAID_WITH_A_SIGH = re.compile(rf"\W*oh\W+(?:{HOW_IT_GOES})\W*", re.IGNORECASE)
SAYS_TO_SEND = r"(?:(?:do|go(?:\s+and)?)\s+)?(?:send|post|publish)\s+it"
AROUND_IT = r"please|bitte|thanks|thank you|thx|danke|and|und|now|jetzt|then|dann|just|for me|f\u00fcr mich|mal|doch|arty|sofort|right\s+now|right\s+away|straight\s+away|at\s+once|immediately|asap|quickly|kindly|cheers|very\s+much|if\s+you\s+(?:want|like)"
A_DAY = r"today|tonight|tomorrow|heute|morgen|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
A_NUMBER = r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
A_CLOCK = (rf"(?:half\s+(?:past\s+)?|(?:a\s+)?quarter\s+(?:past|to)\s+)?(?:\d{{1,2}}(?:[:.]\d\d|(?![:.]\d))|{A_NUMBER})"
           r"(?:\s+(?:o'?clock|fifteen|thirty|forty-?five|uhr))?(?:\s*[ap](?:m\b|\.m\b\.?))?")
ANOTHER_TIME = (rf"later(?:\s+on)?|soon|sp\u00e4ter|(?:(?:on|by|this|next)\s+)?(?:{A_DAY})(?:\s+(?:morning|afternoon|evening|night))?|(?:this|next|in\s+the)\s+(?:morning|afternoon|evening|week)|"
                rf"(?:(?:at|by|around|about|um)\s+)?(?:noon|midnight|{A_CLOCK})|in\s+(?:an?|half\s+an|\d{{1,3}}|{A_NUMBER})\s+(?:minute|hour|day|week)s?")
BESIDE_IT = rf"{AROUND_IT}|{ANOTHER_TIME}|sent\s+as\s+a\s+sticker"
ANY_SIGNS = r"[\W_]"
SAYS_TO_SEND_NOW = re.compile(rf"\W*(?:(?:{AROUND_IT})\W+)*(?:{SAYS_TO_SEND})(?:\W+(?:{SAYS_TO_SEND}|{AROUND_IT}))*\W*", re.IGNORECASE)
ONLY_SAYS_TO_SEND = re.compile(rf"{ANY_SIGNS}*(?:(?:{BESIDE_IT}){ANY_SIGNS}+)*(?:{SAYS_TO_SEND})(?:\s+(?:{HOW_IT_GOES}))?"
                               rf"(?:{ANY_SIGNS}+(?:(?:{SAYS_TO_SEND})(?:\s+(?:{HOW_IT_GOES}))?|{BESIDE_IT}))*{ANY_SIGNS}*", re.IGNORECASE)
A_YES_WITH_ANY_SIGNS = re.compile(rf"{ANY_SIGNS}*(?:(?:{YES_WORDS})(?:{ANY_SIGNS}+(?:{YES_WORDS}|{WITH_A_YES}))*{ANY_SIGNS}*)?", re.IGNORECASE)
ONLY_KIND_SIGNS = re.compile(rf"[{KIND_SIGNS}\s]+")
REFUSALS = (r"n|no|nope|nah|nein|n\u00f6|nee|non|n\u00e3o|\u043d\u0435\u0442|never|no way|no need|not now|not today|rather not|better not|absolutely not|definitely not|certainly not|"
            r"(?:do not|don't|never)(?: (?:do|send|post|publish) (?:it|that|this))?|stop|nie|niemals|nicht|jetzt nicht|heute nicht|lieber nicht|besser nicht|bitte nicht|auf keinen fall|keinesfalls|"
            r"(?:mach|tu) (?:das|es) nicht|jamais|pas question|surtout pas|pas maintenant|pas aujourd'hui|(?:ne (?:le |la )?)?fais pas(?: [\u00e7c]a)?|"
            r"nunca|jam[a\u00e1]s|ni hablar|de ninguna manera|de ning[u\u00fa]n modo|ahora no|hoy no|mejor no|no lo hagas?|para nada")
LETS_IT_GO = r"forget it|leave it|skip it|cancel(?: (?:it|that))?|never ?mind|lass (?:es|das)(?: sein)?|vergiss es|laisse tomber|oublie|d[e\u00e9]jalo|olv[i\u00ed]dalo"
NO_WORDS = rf"{REFUSALS}|not|don't|stop|wait|warte|maybe|perhaps|vielleicht|but|aber|or|oder"
SAYS_NO = re.compile(rf"(?<!\w)(?:{NO_WORDS})(?!\w)", re.IGNORECASE)
ONLY_AN_ANSWER = re.compile(rf"{ANY_SIGNS}*(?:{NO_WORDS}|{YES_WORDS}|{WITH_A_YES})(?:{ANY_SIGNS}+(?:{NO_WORDS}|{YES_WORDS}|{WITH_A_YES}))*{ANY_SIGNS}*", re.IGNORECASE)
STICKER_NOTE = re.compile(r"\(sent as a sticker\)\Z", re.IGNORECASE)
A_REFUSAL = re.compile(rf"{ANY_SIGNS}*(?:(?:{POLITE}){ANY_SIGNS}+)*(?:{REFUSALS}|{LETS_IT_GO})(?:{ANY_SIGNS}+(?:{REFUSALS}|{LETS_IT_GO}|{POLITE}))*{ANY_SIGNS}*", re.IGNORECASE)
REFUSING_SIGNS = re.compile(r"[\U0001f44e\u274c\u2716\U0001f6ab\u26d4\U0001f6d1\s]+")
AGAIN = r"again|once more|one more time|repeat(?: (?:it|that))?|nochmals?|noch ?mal|noch einmal|wiederhol(?:e)?(?: (?:es|das))?|encore(?: une fois)?|\u00e0 nouveau|refais(?:-le)?|otra vez|de nuevo|una vez m[a\u00e1]s|rep[i\u00ed]telo"
BESIDE_AGAIN = rf"{YES_WORDS}|{WITH_A_YES}|fais-le"
ONLY_SAYS_AGAIN = re.compile(rf"{ANY_SIGNS}*(?:(?:{BESIDE_AGAIN}){ANY_SIGNS}+)*(?:{AGAIN})(?:{ANY_SIGNS}+(?:{AGAIN}|{BESIDE_AGAIN}))*{ANY_SIGNS}*", re.IGNORECASE)
LED_BY_A_YES = re.compile(rf"(?!\W*(?:(?:{AROUND_IT})\W+)*(?:{SAYS_TO_SEND})\b)\W*(?:(?:{OPENS_A_YES})\W+|{THANKS_AND_A_YES})*(?:{YES_WORDS})(?:\W+(?:{YES_WORDS}|{WITH_A_YES}))*\W+(?=\w)", re.IGNORECASE)
LED_BY_A_NO = re.compile(rf"\W*(?:no|nope|nah|nein|n\u00f6|nee|non)(?:\W+(?:{POLITE}))*\s*[,.;:!]\s*(?=\w)", re.IGNORECASE)
POLITE_AT_THE_END = re.compile(rf"(?:\W+(?:{POLITE}))*\W*\Z", re.IGNORECASE)
SPELLED_NO = re.compile(r"-1|:(?:-1|thumbsdown|x):", re.IGNORECASE)
IN_LATIN_LETTERS = str.maketrans({**EVERY_LOOK_ALIKE, "\u017f": "s"})
UNSEEN_OR_STRUCK = re.compile("[\u00ad\u0300-\u036f\u200b-\u200f\u202a-\u202e\u2060-\u2069\u20d0-\u20f0\ufe00-\ufe0f\ufeff]")


def plain_words(said: str) -> str:
    text = SENT_AS_A_STICKER.sub("", SIGN_ENDINGS.sub("", (said or "").translate(MARKS_OF_OTHER_LANGUAGES).strip()))
    text = FRENCH_HYPHEN.sub(" ", text if not SPELLED_SIGNS.fullmatch(text) else YES_SIGNS[0])
    text = BETWEEN_TWO_PARTS.sub(", ", WRITTEN_SMILES.sub(" ", OPENING_MARK.sub("", text)))
    text = BOLD.sub(r"\2", POLITE_IN_BRACKETS.sub(r"\1", text)).strip()
    return "" if IS_NO_YES.search(text) else text


def is_a_yes(said: str) -> bool:
    text = plain_words(said)
    return 0 < len(text) <= MOST_YES_CHARS and bool(A_YES.fullmatch(text)) and not SAID_WITH_A_SNEER.fullmatch(text)


def wish_after(led_by: re.Pattern, said: str) -> str:
    begun = led_by.match(said) if said and len(said) <= MOST_WISH_CHARS else None
    return POLITE_AT_THE_END.sub("", said[begun.end():], count=1) if begun else ""


def is_half_a_yes(said: str) -> bool:
    text = plain_words(said)
    return any(half.fullmatch(text) for half in (ONLY_KIND_SIGNS, SAID_WITH_A_SIGH))


def has_letters_like_others(said: str) -> bool:
    return any(letter in LETTERS_LIKE_OTHERS for letter in said or "")


def words_under_the_signs(said: str) -> str:
    return UNSEEN_OR_STRUCK.sub("", said or "").replace("\u2019", "'")


def ways_to_read(said: str) -> tuple[str, str]:
    text = words_under_the_signs(said)
    return text, text.translate(IN_LATIN_LETTERS)


def only_says_to_send(said: str) -> bool:
    return any(map(ONLY_SAYS_TO_SEND.fullmatch, ways_to_read(said)))


def says_to_send_now(said: str) -> bool:
    return SAYS_TO_SEND_NOW.fullmatch(plain_words(said)) is not None


def is_a_yes_to_anything(said: str) -> bool:
    return is_a_yes(said) and not only_says_to_send(said)


def agrees_unclearly(said: str) -> bool:
    return any(0 < len(text.strip()) <= MOST_YES_CHARS and A_YES_WITH_ANY_SIGNS.fullmatch(text.strip()) for text in ways_to_read(said)) and not is_a_yes(said)


def turns_it_down(said: str) -> bool:
    text = words_under_the_signs(said).strip()
    return len(text) <= MOST_YES_CHARS and ONLY_AN_ANSWER.fullmatch(text) is not None and SAYS_NO.search(text) is not None


def refuses(said: str) -> bool:
    text = words_under_the_signs(said).strip()
    signs = STICKER_NOTE.sub("", text).strip()
    return len(text) <= MOST_YES_CHARS and "?" not in text and any(found.fullmatch(signs) for found in (A_REFUSAL, REFUSING_SIGNS, SPELLED_NO))


def only_says_again(said: str) -> bool:
    text = words_under_the_signs(said).strip()
    return len(text) <= MOST_YES_CHARS and ONLY_SAYS_AGAIN.fullmatch(text) is not None


def has_only_signs(said: str) -> bool:
    text = STICKER_NOTE.sub("", said or "").strip()
    return not is_a_yes(text) and (SPELLED_NO.fullmatch(text) is not None or not re.search(r"\w", text))
