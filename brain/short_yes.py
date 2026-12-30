import re

ANSWERS_ANOTHER = "answers_another"
YES_WORDS = (r"y|yes|yea|yeah|yep|yup|yes sir|aye|ok|okay|okey|k|kk|sure|alright|all right|right|correct|exactly|fine|great|perfect|cool|absolutely|definitely|"
             r"of course|sounds good|go|go on|go ahead|go for it|carry on|continue|proceed|keep going|do it|do that|do so|do this|please do|make it so|"
             r"approved?|confirm(?:ed)?|agreed|send it|post it|publish it|that's fine|that's ok(?:ay)?|works for me|why not|whatever you think|if you (?:want|like)|as you like|warum nicht|wie du meinst|wenn du (?:willst|magst)|"
             r"ja|jo|jep|jup|joa|jawohl|klar|na klar|alles klar|gerne?|genau|passt|einverstanden|nat\u00fcrlich|sicher|in ordnung|los|leg los|weiter|mach weiter|"
             r"mach(?:e)?(?: (?:das|es|mal|ruhig|so))+|mach|mach's|tu (?:es|das)|ja bitte|"
             r"oui|si|s\u00ed|da|\u0434\u0430|sim|tak|evet|hai|\u306f\u3044|\u662f|\u597d|vale|d'accord")
WITH_A_YES = r"please|bitte|thanks|thank you|thx|danke|and|und|now|jetzt|then|dann|just|for me|f\u00fcr mich|mal|doch|arty|sofort|yes|absolutely"
YES_SIGNS = "\U0001f44d\U0001f44c\u2705\u2714\u2611\U0001f197\U0001f64f\U0001f44f\U0001f91d\U0001f642\U0001f600\U0001f60a\u2764\U0001f4af\U0001fae1"
SIGN_ENDINGS = re.compile("[\ufe0f\u200d\U0001f3fb-\U0001f3ff]")
SENT_AS_A_STICKER = re.compile(r" ?\(sent as a sticker\)\Z", re.IGNORECASE)
A_YES = re.compile(rf"\W*(?:(?:{YES_WORDS})(?:\W+(?:{YES_WORDS}|{WITH_A_YES}))*\W*|[{YES_SIGNS}\s]+|[+]1|:(?:\+1|thumbsup|ok_hand|white_check_mark):)", re.IGNORECASE)
MOST_YES_CHARS = 80


def is_a_yes(said: str) -> bool:
    text = SENT_AS_A_STICKER.sub("", SIGN_ENDINGS.sub("", said or "").replace("\u2019", "'").strip())
    return 0 < len(text) <= MOST_YES_CHARS and bool(A_YES.fullmatch(text))
