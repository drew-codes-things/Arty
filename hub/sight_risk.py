import hashlib
import hmac
import json
import re
import unicodedata
from urllib.parse import unquote, urlsplit

HARMLESS = frozenset("continue next back previous close open show see view read more less hide expand collapse menu".split())
JOINING = frozenset("a an the this that to of on in button link icon picture image item tab page here".split())
MARKS_BESIDE_WORDS = re.compile(r"[\s.,:!<>«»‹›←→↑↓×✕✖+|-]+")
ACTS_IN_AN_ADDRESS = re.compile(
    r"buy|pay|checkout|purchas|order|cart|basket|donat|subscri|transfer|withdraw|deposit|delet|remov|eras|destroy|cancel|sign(?:in|up|out|off)|"
    r"log(?:in|out|on|off)|register|authori[sz]|approv|confirm|accept|agree|consent|send|submit|publish|install|download|upload|sell")
ACTING_WORDS_IN_AN_ADDRESS = frozenset("post share book bid log sign join add allow grant invite vote reset clear wipe run".split())
ADDRESS_PIECES = re.compile(r"[/?&=#;:]+")
WORDS_IN_AN_ADDRESS = re.compile(r"[^\W\d_]+")
CAMEL_HUMP = re.compile(r"(?<=[a-z])(?=[A-Z])")
NOT_A_LETTER = re.compile(r"[\W\d_]+")
WEB_SCHEMES = ("http", "https")
APPROVAL = "approval"
WORDS, SECRETS, AT_STAKE, AGREED, SEAL = "words", "asks_for_secrets", "at_stake", "agreed", "seal"
WORDS_MARK, AGREED_TO = "words_mark", ""
NOT_AGREED = ("BLOCKED: this click by sight needs the user's OK first and came without one, so nothing was clicked. Call ask_user to ask "
              "the user (as 'you') to click it on your desktop, if they want it.")


def tokens(text) -> set[str]:
    plain = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return {word for word in MARKS_BESIDE_WORDS.split(plain) if word}


def is_harmless(text) -> bool:
    words = tokens(text)
    return bool(words & HARMLESS) and words <= HARMLESS | JOINING


def telling_words(text) -> frozenset[str]:
    return frozenset(tokens(text) - JOINING)


def names_of(element: dict) -> list[str]:
    names = element.get("names")
    return [str(name) for name in names] if isinstance(names, list) else [str(element.get("label") or "")]


def disagree(texts: list[str]) -> bool:
    return len(set(filter(None, map(telling_words, texts)))) > 1


def leads_elsewhere(element: dict, url: str) -> str:
    address, site = str(element.get("address") or ""), str(element.get("site") or "")
    try:
        here = urlsplit(url)
        another_site = site if site != here.netloc else ""
        if not address:
            return another_site
        there = urlsplit(address)
        is_the_same = there.scheme in WEB_SCHEMES and (there.scheme, there.netloc) == (here.scheme, here.netloc)
    except ValueError:
        return address or site or url
    return another_site if is_the_same else there.netloc or address


def acts_when_opened(address) -> bool:
    plain = unquote(unquote(str(address or "")))
    past_the_site = plain.partition("://")[2].partition("/")[2]
    words = {word.casefold() for word in WORDS_IN_AN_ADDRESS.findall(CAMEL_HUMP.sub(" ", past_the_site))}
    pieces = (NOT_A_LETTER.sub("", piece).casefold() for piece in ADDRESS_PIECES.split(past_the_site))
    return bool(words & ACTING_WORDS_IN_AN_ADDRESS) or any(map(ACTS_IN_AN_ADDRESS.search, pieces))


def needs_a_yes(words: list[str], element: dict, url: str, asks_for_secrets: bool, at_stake=True) -> bool:
    said = [*words, *names_of(element)]
    everything = [text for text in (*said, str(element.get("label") or "")) if telling_words(text)]
    if at_stake is not False or not everything or disagree(said) or not all(map(is_harmless, everything)):
        return True
    if element.get("knows_target") is not True or not element.get("site"):
        return True
    return asks_for_secrets is not False or bool(leads_elsewhere(element, url)) or acts_when_opened(element.get("address"))


def seal(key: str, click: dict, approval: dict) -> str:
    sealed = {**click, APPROVAL: {name: value for name, value in approval.items() if name != SEAL}}
    return hmac.new(key.encode(), json.dumps(sealed, sort_keys=True).encode(), hashlib.sha256).hexdigest()


def with_approval(key: str, click: dict, words: list[str], asks_for_secrets: bool, agreed: bool, at_stake=True) -> dict:
    approval = {WORDS: words, SECRETS: asks_for_secrets, AT_STAKE: at_stake, AGREED: agreed}
    return {**click, APPROVAL: {**approval, SEAL: seal(key, click, approval)}}


def is_sealed(key: str, click: dict, approval) -> bool:
    given = approval.get(SEAL) if isinstance(approval, dict) else None
    return isinstance(given, str) and hmac.compare_digest(given.encode("utf-8", "replace"), seal(key, click, approval).encode())


def refusal(key: str, click: dict, approval) -> str:
    if not is_sealed(key, click, approval):
        return NOT_AGREED
    element, words = click.get("element"), approval.get(WORDS)
    if not isinstance(element, dict) or not isinstance(words, list):
        return NOT_AGREED
    is_risky = needs_a_yes([str(text) for text in words], element, str(click.get("url") or ""), approval.get(SECRETS), approval.get(AT_STAKE))
    is_unread = not click.get(WORDS_MARK)
    return NOT_AGREED if (is_risky or is_unread) and approval.get(AGREED) is not True else ""
