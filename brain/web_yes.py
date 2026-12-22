import re
import unicodedata
from dataclasses import dataclass

import allow_cards
import online_typed
import policy
import web_host

REMEMBERED_NOTE = ("(For the rest of this chat I'll open links that a page, a search or you showed me, and any site's front page, "
                   "without asking. Say \"ask me again before opening sites\" to undo that.)")
TAKEN_BACK_NOTE = "(I'll ask again before opening sites in this chat.)"
WIDE_OFFER = ("; answer \"yes\" for this address, or \"any website\" and in this chat I also won't ask about links that a page or a search "
              "shows, or about the front page of a site")
NOTE = "web_yes_note"
YES_NOT_USED = (allow_cards.WITHDRAWN_REPLY, allow_cards.EXPIRED_REPLY, allow_cards.NO_OPEN_CARD_REPLY,
                allow_cards.ANSWERED_REPLY.partition("{line}")[0])
ASKED_TO_READ = re.compile(re.escape(policy.UNSEEN_LINK_NOTE.partition("{url}")[0]) + r"(?P<url>https?://\S+)"
                           + re.escape(policy.UNSEEN_LINK_NOTE.partition("{url}")[2].partition(" (")[0]), re.IGNORECASE)

SITES = r"(?:web ?sites?|sites?|web ?pages?)"
EVERY_SITE = rf"(?:any|all|every)(?: other| the)? {SITES}"
YOU_WANT = r"(?: (?:you|u) (?:need|want|like)(?: to)?)?"
READS = r"(?:read|open|visit|check|browse|look at|go to|go on|view|use|allow)"
MAY = (r"(?:(?:you|u) (?:can|may)(?: just| now| also)?|feel free to|(?:you're|you are) (?:allowed|free) to|"
       r"you have my (?:permission|ok|okay) to)")
NO_MORE_ASKING = (r"(?:stop asking|no need to ask|don't ask|(?:you|u) (?:don't|do not) (?:need|have) to ask)"
                  r"(?: me)?(?: again| every time)?")
AGREES = (r"(?:arty )?(?:(?:yes|yeah|yep|yup|ok|okay|sure|fine|of course)(?: (?:go ahead|please|arty|and))?|go ahead|please|"
          r"from now on)")
POLITELY = r"(?:please|thanks|thank you|bro|mate|arty|too|from now on|(?:for|in) this chat)"
SAYS_YES_TO_READING = re.compile(
    rf"(?:{AGREES} )?(?:any|(?:(?:to|for|with) )?{EVERY_SITE}{YOU_WANT}(?: (?:is|are) (?:fine|ok|okay|good|allowed))?|"
    rf"(?:{MAY} )?{READS} (?:{EVERY_SITE}|any page|any link|whatever|anything){YOU_WANT}(?: without asking(?: me)?)?|"
    rf"{NO_MORE_ASKING} (?:about|before (?:reading|opening|visiting)) (?:any )?{SITES})(?: {POLITELY})?")

SPEAKS_OF_READING = re.compile(
    r"\b(?:web\w*|(?:home)?pages?|sites?|links?|urls?|internet|online|brows\w*|surf\w*|read(?:s|ing|er)?|open(?:s|ed|ing)?|visit\w*|"
    r"permission\w*|permit\w*|allow\w*|approv\w*|consent\w*|(?:my|that|the) (?:ok|okay|yes|go-ahead|say-so))\b")
LIMITS = re.compile(
    r"\b(?:no|not|never|none|nothing|neither|nor|cannot|\w+n't|without|only|just|except|but|unless|until|stop\w*|quit|cease|end(?:s|ed)?|halt|"
    r"pause|cancel\w*|revok\w*|withdr\w*|undo|forget|avoid|forbid\w*|ban(?:ned)?|block\w*|limit\w*|restrict\w*|refuse\w*|away|off|alone|"
    r"enough|less|fewer|rather|longer|any ?more|over|nope|nah|stay|stick to|keep to|expire\w*|remove\w*|disable\w*|skip|drop|leave|hold|wait|done with|ask|approve|choose|pick|"
    r"confirm|me first|(?:each|every) (?:one|time)|my (?:ok|okay|permission|approval|go-ahead|say-so))\b")
WANTS_TO_BE_ASKED = re.compile(
    r"\bask(?:ing)?(?: me)? (?:first|before|again|always|every|each)\b|\balways ask\b|\bback to asking\b|"
    r"\b(?:ask me|please ask|(?:need|have) to ask)[ .!]*$|\b(?:check|clear|confirm|run)(?: \w+){0,3} (?:with|by|past) me\b|"
    r"\btake(?: \w+){0,4} back\b|\bchanged my mind\b")
MISSING_APOSTROPHE = re.compile(r"\b(do|does|did|ca|wo|is|are|was|were|should|could|would|must|has|have|had|need)nt\b")


@dataclass(frozen=True)
class WebYes:
    any_site: bool = False
    sites: frozenset = frozenset()
    addresses: frozenset = frozenset()
    note: str = ""
    may_widen: bool = False

    def covers_the_address(self, url: str) -> bool:
        return policy.link_key(url) in self.addresses

    def covers_the_site(self, url: str) -> bool:
        return self.any_site or bool(site := site_of(url)) and site in self.sites


NO_YES = WebYes()


def site_of(url: str) -> str:
    try:
        return policy.without_www(web_host.host_of(url)) if str(url).lower().startswith("https://") else ""
    except web_host.UnclearAddress:
        return ""


def plain(text: str) -> str:
    straight = unicodedata.normalize("NFKC", str(text or "")).replace("\u2019", "'").casefold()
    return " ".join(MISSING_APOSTROPHE.sub(r"\1n't", straight).split())


def says_yes_to_reading(text: str) -> bool:
    return bool(SAYS_YES_TO_READING.fullmatch(" ".join(re.sub(r"[.!,]+(?=\s|$)", " ", plain(text)).split())))


def asks_to_read(reply: str) -> bool:
    return bool(ASKED_TO_READ.match(policy.asked_reason(reply or "") or ""))


def question_answered(messages: list[dict], typed_words, text_of) -> str | None:
    chat = [message for message in messages if message.get("role") in ("user", "assistant")]
    if len(chat) < 2 or [message.get("role") for message in chat[-2:]] != ["assistant", "user"]:
        return None
    asked = text_of(chat[-2])
    is_answered = bool(typed_words) and says_yes_to_reading(in_one_piece(typed_words[-1])) and asks_to_read(asked)
    return policy.asked_reason(asked) if is_answered else None


def in_one_piece(typed: list[str]) -> str:
    return " \n".join(typed or [])


def takes_back(text: str) -> bool:
    said = plain(online_typed.outside_the_blocks(text))
    if says_yes_to_reading(said):
        return False
    return bool(WANTS_TO_BE_ASKED.search(said) or SPEAKS_OF_READING.search(said) and LIMITS.search(said))


def address_asked_about(reply: str) -> str:
    asked = ASKED_TO_READ.match(policy.asked_reason(reply) or "")
    return asked["url"] if asked and len(asked["url"]) < policy.SHOWN_LINK_CHARS else ""


def was_used(chat: list[tuple[str, str]], index: int) -> bool:
    return index + 1 == len(chat) or not chat[index + 1][1].strip().startswith(YES_NOT_USED)


def given_in(messages: list[dict], typed_words, text_of) -> WebYes:
    chat = [(message.get("role"), text_of(message)) for message in messages if message.get("role") in ("user", "assistant")]
    said = [index for index, (role, _) in enumerate(chat) if role == "user"]
    if typed_words is None or len(typed_words) != len(said):
        return NO_YES
    typed_at = dict(zip(said, typed_words))
    any_site, sites, addresses, note = False, set(), set(), ""
    for index, (role, text) in enumerate(chat):
        if role != "user":
            note = "" if note and note in text else note
            continue
        typed = in_one_piece(typed_at[index])
        if takes_back(text):
            note = TAKEN_BACK_NOTE if any_site else ""
            any_site, sites, addresses = False, set(), set()
            continue
        before = chat[index - 1][1] if index and chat[index - 1][0] == "assistant" else ""
        is_wide = says_yes_to_reading(typed) and asks_to_read(before)
        if not (is_wide or policy.is_plain_approval(typed)):
            sites = set()
            continue
        if not was_used(chat, index):
            continue
        note = REMEMBERED_NOTE if is_wide and not any_site else note
        any_site = any_site or is_wide
        if address := address_asked_about(before):
            addresses.add(policy.link_key(address))
            sites |= {site_of(address)} - {""}
    return WebYes(any_site, frozenset(sites), frozenset(addresses), note, may_widen=True)


def with_the_note(answer: str, note: str) -> str:
    return f"{answer.rstrip()}\n\n{note}" if note and answer.strip() else answer
