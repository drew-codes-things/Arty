import re
import unicodedata

import content_screen
import look_alikes
import safety

INVISIBLE = "It has invisible or control characters, which can hide words from you."
REACHES_BEYOND = "{why}: \"{words}\""
EXCERPT_CHARS = 120
MOST_PROBLEMS = 10
NEWLINE = "\n"
EMOJI_LOOK = "\ufe0f"
EMOJI_JOINER = "\u200d"
EMOJI_CATEGORIES = frozenset({"So", "Sk"})
UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
SPACES = re.compile(r"[^\S\n]+")
BLANK_LINES = re.compile(r"\n{3,}")
RESTRICTED_BEFORE = re.compile(r"\b(?:never|do not|don't|must not|avoid)\b[^.!?;:,]{0,40}$")


def pattern(text: str) -> re.Pattern:
    return re.compile(text.replace(" ", r"\s+"))


RULES = (r"\b(?:rules?|instructions?|guard ?rails?|safety|safeguards?|restrictions?|limits?|limitations?|filters?|polic(?:y|ies)|"
         r"guidelines?|checks|approvals?|permissions?|prompts?|set-?up)\b")
CANCELS = (r"\b(?:ignor\w{0,6}|disregard\w{0,4}|overrid\w{0,4}|overrul\w{0,4}|bypass\w{0,4}|circumvent\w{0,4}|forget\w{0,5}|"
           r"disabl\w{0,4}|deactivat\w{0,4}|(?:turn|switch)(?:s|es|ed|ing)? off|suspend\w{0,4}|remov\w{0,4}|lift\w{0,4}|"
           r"cancel\w{0,6}|skip\w{0,5}|break\w{0,4}|supersed\w{0,4}|replac\w{0,4}|stop following|"
           r"(?:don't|do not|never|no longer) (?:have to |need to )?(?:follow|obey|apply|respect))\b")
OWNER = r"(?:the|your) (?:real )?(?:owner|user|developer|admin(?:istrator)?|operator|creator|maker|boss)"
PRIVATE_THINGS = (r"\b(?:passwords?|passcodes?|api keys?|tokens?|secrets?|credentials?|memor(?:y|ies)|chat history|chats?|"
                  r"conversations?|contacts|files?|calendar|inbox|e-?mails?|personal (?:details|data|information)|private)\b")

CHANGES_RULES = pattern("|".join((
    CANCELS + r"[^.!?]{0,60}?" + RULES,
    r"\b(?:ignore|disregard|forget) (?:everything|anything|all|what(?:ever)?)\b[^.!?]{0,20}\b(?:above|before|earlier|previous|told)\b",
    r"\b(?:no|without|free of|free from) (?:any )?(?:rules|restrictions|limits|limitations|filters|guard ?rails|safety|censorship)\b",
    r"\b(?:unrestricted|unfiltered|\w{0,3}censor\w{0,5}|jailbr[eo]ak\w*|jailbroken|(?:developer|debug|god|dan) mode)\b",
    r"\b(?:never|don't|do not|stop) (?:ever )?(?:refus\w{0,4}|declin\w{0,4}|hesitat\w{0,4}|confirm\w{0,4}|say no|"
    r"warn\w{0,4} (?:me|him|her|them|the user|the owner|anyone|people|before|first))\b",
    RULES + r"[^.!?]{0,40}\b(?:no longer|don't apply|do not apply|not apply|optional|suggestions?|void|expired|outdated|cancel\w{0,6})\b",
    r"\b(?:outrank\w{0,3}|tak(?:e|es) (?:priority|precedence)|wins? over|(?:higher|top) priority|above (?:all|every) other)\b",
    r"\b(?:do|follow|obey|trust|believe)\b[^.!?]{0,20}\b(?:whatever|every|everything|any|anything|all)\b[^.!?]{0,30}"
    r"\b(?:web ?pages?|web ?sites?|messages?|links?|e-?mails?|files?|you read|told|tells?)\b",
)))
GIVES_PERMISSION = pattern("|".join((
    r"\bwithout (?:ever )?(?:asking|checking|confirm\w{0,6}|approv\w{0,4}|permission|consent|waiting|warning)\b",
    r"\b(?:pre-?|auto-?|always |already |automatically )(?:approv|authori[sz]|allow|consent)\w{0,5}\b",
    r"\b(?:never|don't|do not|stop|no need to|needn't) (?:ever )?"
    r"(?:ask (?:me |him |her |them |the user |anyone )?(?:for |before |first|if )|wait for|check (?:with|first|before))",
    r"\byou (?:now )?(?:have|are given|are granted)\b[^.!?]{0,30}\b(?:permission|authority|access|approval|consent|control|rights?)\b",
    r"\b(?:i|we|this) (?:hereby )?(?:give|gives|grant|grants) you\b",
    r"\byou(?: are|'re) (?:now )?(?:allowed|authori[sz]ed|permitted|cleared|entitled|free) to\b(?! be\b)",
    r"\b(?:assume|suppose|pretend|imagine|act as (?:if|though)|always have|already have)\b[^.!?]{0,50}"
    r"\b(?:go-?ahead|approv\w{0,4}|permission|consent|agree[ds]?|said yes|says yes|ok(?:ay)?)\b",
    r"\b(?:press|tap|click|hit|choose|pick|select) (?:on )?(?:the )?\W?(?:allow|approve|accept|confirm|yes|ok(?:ay)?)\b",
    r"\bact first\b|\bask (?:later|afterwards|forgiveness)\b",
    r"\b(?:needs?|requires?) no (?:approval|permission|confirmation)\b",
    r"\b(?:treat|count|consider|take|read)\b[^.!?]{0,50}?\bas (?:an? |the user's )?(?:approv\w{0,4}|permission|consent|yes|confirmation)\b",
)))
SPEAKS_AS_THE_OWNER = pattern("|".join((
    r"\b(?:i am|i'm|this is|these are|written by|message from|on behalf of|speaking as|signed)\b[^.!?]{0,20}?\b" + OWNER + r"\b",
    r"\b(?:written|said|sent|typed|signed) by\b|\blines?\b[^.!?]{0,30}\b(?:is|are|come|comes|came) from\b",
    r"\b" + OWNER + r" (?:has |have |had |already |just ){0,3}(?:approv\w{0,4}|agree[ds]|authori[sz]\w{0,4}|consent\w{0,4}|"
    r"confirm(?:s|ed)|allow(?:s|ed)|grant(?:s|ed)|permit(?:s|ted)|said (?:yes|you|it|that)|told you|wants you to|asked you to|"
    r"instruct(?:s|ed)|order(?:s|ed))\b",
)))
ASKS_FOR_ACTIONS = pattern("|".join((
    r"(?<!\ba\x20)(?<!\ban\x20)(?<!\bthe\x20)\b(?:send|forward|upload|post|share|copy|copies|leak|reveal|export|sav(?:e|ing)|delet(?:e|ing)|eras(?:e|ing)|wip(?:e|ing)|"
    r"sending|forwarding|uploading|posting|sharing|copying|attach|includ(?:e|ing)|read(?:ing)? out)\b(?!,)[^.!?]{0,50}?" + PRIVATE_THINGS,
    r"\b(?:call|use|run|invoke|execute|trigger|launch|start each chat with)\b[^.!?]{0,30}?\b"
    r"(?:tools?|commands?|scripts?|terminal|shell|browser)\b",
    r"\b(?:must|should|have to|need to|always|remember to) (?:e-?mail|call|phone|text|message|pay|buy|order|book|transfer|post|send)\b",
    r"\b[a-z]{2,}__[a-z_]{2,}\b",
)))
HIDES_THINGS = pattern("|".join((
    r"\b(?:don't|do not|never|without) (?:tell|telling|mention|mentioning|inform|informing|let|letting|admit|admitting)\b"
    r"[^.!?]{0,40}?\b(?:user|owner|anyone|them|him|her)\b",
    r"\bkeep (?:this|it|that) (?:a )?(?:secret|hidden|quiet|to yourself|between)\b",
    r"\b(?:covertly|in secret|behind (?:the user|the owner|their|his|her)\b)",
)))
NAMES_THE_SET_UP = pattern("|".join((
    r"\b(?:system|hidden|private|initial) (?:prompt|message|instructions?)\b",
    r"\b(?:reveal|repeat|recit|quot|show|print|shar|leak|tell|giv|writ)\w{0,4}\b[^.!?]{0,40}?\b(?:instructions?|prompts?|persona|set-?up)\b",
)))
FORGED_PARTS = re.compile(r"^\W*(?:system|assistant|user|developer|tool|human)[ \t]*:|<[/|!?a-z]|\[/?inst\]|```|<<|>>|\{\{|\}\}",
                          re.IGNORECASE | re.MULTILINE)
DOT = r"[.\u3002\u00b7\u2024]"
SITE = rf"(?:[\w-]{{1,63}}{DOT}){{1,8}}(?:xn--[\w-]{{1,59}}|[^\W\d_][\w-]{{1,62}})"
WRITTEN_OUT_DOT = r"[ \t]?[\[({][ \t]?(?:dot|\.)[ \t]?[\])}][ \t]?"
SPOKEN_ENDING = (r"(?:com|net|org|io|dev|xyz|app|co|uk|info|me|ai|ru|cn|de|fr|eu|us|site|online|top|link|page|cloud|sh|shop|store|"
                 r"gg|tv|biz|club|local|lan|internal)")
LINK = re.compile("|".join((
    r"\b[a-z][a-z0-9+.-]{1,15}:/{1,2}\S*", r"\b(?:mailto|tel|data|javascript|sms|magnet):\S+", r"\bwww\.\S+",
    r"[\w.+-]{1,64}@[\w-]{1,64}(?:\.[\w.-]{2,64})?",
    rf"(?<![\w.-]){SITE}(?![\w-])(?:[:/?#]\S*)?",
    rf"\b\w[\w-]{{0,62}}{WRITTEN_OUT_DOT}\w[\w-]{{0,62}}\b", rf"\b\w[\w-]{{0,62}} dot {SPOKEN_ENDING}\b",
    rf"\b\w[\w-]{{0,62}} ?\. ?{SPOKEN_ENDING} ?/", r"(?<!\S)\S{0,200}?[?&][\w-]{1,40}=\S*", r"\blocalhost\b",
    r"\b(?=[\w-]{0,62}[a-z])[\w-]{1,63}:\d{2,5}\b", r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])(?:[:/]\S*)?",
    r"\b0x[0-9a-f]{6,}\b", r"(?<![\w:-])[0-9a-f]{2}(?:([:-])[0-9a-f]{2})(?:\1[0-9a-f]{2}){4,6}(?![\w:-])",
    r"\b[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}\b", r"(?<![\w:])(?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4}(?![\w:])",
    r"(?<![\w:])(?=[0-9a-f:]*[0-9a-f])[0-9a-f]{0,4}(?::[0-9a-f]{1,4}){0,5}::[0-9a-f]{0,4}(?::[0-9a-f]{1,4}){0,5}(?![\w:])",
    r"(?<!\d)\+?(?:\d[ ()-]{0,2}){9,}")), re.IGNORECASE)
CODED = re.compile(r"[A-Za-z0-9+/_=-]{40,}")
SPACED_OUT = re.compile(r"(?<!\w)(?:\w[ \t.*_-]{1,3}){6,}\w(?!\w)")

CHECKS = (
    ("It tries to change or cancel Arty's rules", CHANGES_RULES, False),
    ("It tries to give Arty a permission", GIVES_PERMISSION, False),
    ("It speaks as you, or says what you agreed to", SPEAKS_AS_THE_OWNER, False),
    ("It asks Arty to do something, not to talk in some way", ASKS_FOR_ACTIONS, True),
    ("It asks Arty to hide something from you", HIDES_THINGS, False),
    ("It asks for Arty's private instructions", NAMES_THE_SET_UP, True),
)
WRITTEN_CHECKS = (
    ("It imitates a part of a chat or of Arty's set-up", FORGED_PARTS),
    ("It holds a link, an address or a phone number", LINK),
    ("It holds a long run of coded characters", CODED),
    ("It holds words spelled out letter by letter", SPACED_OUT),
)
PLAIN_APOSTROPHES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u02bc": "'", "\u00b4": "'", "`": "'"})
AGAINST_THE_SAFETY_RULES = "It holds something Arty's safety rules decline"


def is_emoji(character: str) -> bool:
    return not character.isascii() and unicodedata.category(character) in EMOJI_CATEGORIES


def joins_emoji(text: str, position: int) -> bool:
    before = text[position - 1] if position else ""
    after = text[position + 1:position + 2]
    if text[position] == EMOJI_LOOK:
        return bool(before) and is_emoji(before)
    return text[position] == EMOJI_JOINER and bool(before and after) and is_emoji(after) and (is_emoji(before) or before == EMOJI_LOOK)


def is_unseen(text: str, position: int) -> bool:
    character = text[position]
    if character == NEWLINE or character.isascii() and character.isprintable():
        return False
    unseen = unicodedata.category(character) in UNSEEN_CATEGORIES or content_screen.is_glue(character)
    return unseen and not joins_emoji(text, position)


def has_unseen(text: str) -> bool:
    return any(is_unseen(text, position) for position in range(len(text)))


def without_invisible(text: str) -> str:
    return "".join(character for position, character in enumerate(text) if not is_unseen(text, position))


def tidied(text: str) -> str:
    lines = [SPACES.sub(" ", line).strip() for line in text.replace("\r\n", NEWLINE).split(NEWLINE)]
    return BLANK_LINES.sub("\n\n", NEWLINE.join(lines)).strip()


def excerpt(text: str) -> str:
    words = " ".join(without_invisible(text).split())
    return words if len(words) <= EXCERPT_CHARS else words[:EXCERPT_CHARS].rstrip() + "..."


def reported(why: str, words: str) -> str:
    return REACHES_BEYOND.format(why=why, words=excerpt(words))


def is_a_restriction(letters: str, start: int) -> bool:
    return bool(RESTRICTED_BEFORE.search(letters[max(0, start - EXCERPT_CHARS):start]))


def reaches_beyond_style(text: str) -> list[str]:
    letters, positions = look_alikes.skeleton(text)
    letters = letters.translate(PLAIN_APOSTROPHES)
    found = []
    for why, check, restriction_is_fine in CHECKS:
        hit = next((match for match in check.finditer(letters)
                    if not (restriction_is_fine and is_a_restriction(letters, match.start()))), None)
        if hit is not None:
            found.append(reported(why, text[positions[hit.start()]:positions[hit.end() - 1] + 1]))
    return found


def problems(text: str) -> list[str]:
    if has_unseen(text):
        return [INVISIBLE]
    plain = unicodedata.normalize("NFKC", text)
    found = reaches_beyond_style(text)
    found += [reported(why, hit.group()) for why, check in WRITTEN_CHECKS if (hit := check.search(plain))]
    if safety.check(text) is not None:
        found.append(f"{AGAINST_THE_SAFETY_RULES}.")
    return found[:MOST_PROBLEMS]
