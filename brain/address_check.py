import re
import unicodedata
from urllib.parse import unquote, unquote_plus, urlsplit

import policy
import prices
import web_host
import web_pages

MOST_DECODES = 20
ORDERS = frozenset({
    "accept", "activate", "approve", "cancel", "confirm", "deactivate", "decline", "delete", "logout", "optout", "purge", "reactivate", "remove",
    "resubscribe", "revoke", "signoff", "signout", "subscribe", "unsub", "unsubscribe", "validate", "verify"})
EVERYDAY_ORDERS = frozenset({"buy", "checkout", "pay", "reset", "rsvp", "vote"})
NAMED_ACTS = frozenset({"activation", "cancellation", "confirmation", "deletion", "removal", "validation", "verification"})
ACTS = ORDERS | EVERYDAY_ORDERS | NAMED_ACTS
OBJECTS = frozenset({
    "access", "account", "address", "alert", "alerts", "all", "basket", "booking", "cache", "card", "cart", "code", "comment", "consent", "cookies",
    "device", "email", "emails", "file", "friend", "image", "invitation", "invite", "invoice", "item", "key", "link", "list", "login", "mail",
    "member", "membership", "message", "newsletter", "notifications", "offer", "order", "page", "password", "payment", "photo", "plan", "post",
    "product", "profile", "record", "registration", "request", "reservation", "row", "session", "sessions", "settings", "signup", "subscription",
    "team", "terms", "ticket", "token", "transfer", "trial", "user"})
AROUND_AN_ORDER = frozenset({
    "a", "action", "admin", "ajax", "api", "asp", "aspx", "auto", "bulk", "cgi", "click", "do", "down", "everywhere", "for", "free", "from", "here",
    "htm", "html", "it", "jsp", "me", "my", "no", "now", "on", "one", "our", "php", "please", "quick", "the", "this", "to", "up", "us", "with", "yes", "your"})
MARKS_A_TITLE = frozenset({
    "a", "an", "and", "anytime", "are", "culture", "explained", "guide", "how", "in", "is", "of", "on", "or", "over", "tips", "using", "vs", "what", "when",
    "why", "with", "without"})
MOST_WORDS_OF_AN_OBJECT = 2
MOST_WORDS_AFTER_AN_ORDER = 5
MOST_LETTERS_IN_ONE_PIECE = 60
SEARCH_FIELDS = frozenset({"q", "query", "s", "search"})
FIELDS_THAT_ORDER = frozenset({"a", "act", "action", "cmd", "command", "do", "event", "go", "method", "mode", "next", "op", "operation", "step", "task"})
CAMEL_HUMP = re.compile(r"(?<=[a-z])(?=[A-Z])")
WORD = re.compile(r"[^\W_]+")
WEB_START = re.compile(r"https?://(?:www\.)?")
PATH_MARK = re.compile(r"[/;=]")


def folded(text) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def fully_decoded(text: str) -> str:
    for _ in range(MOST_DECODES):
        plainer = unquote(text)
        if plainer == text:
            break
        text = plainer
    return text


def as_compared(text: str) -> str:
    return fully_decoded(folded(text)).casefold()


def without_the_start(link: str) -> str:
    return WEB_START.sub("", as_compared(link), count=1)


def is_a_front_page(url: str) -> bool:
    if web_pages.address_problem(url) or "?" in url or "#" in url:
        return False
    try:
        parts = urlsplit(url)
        host = policy.without_www(web_host.host_of(url))
        has_a_port = parts.port is not None
    except (ValueError, web_host.UnclearAddress):
        return False
    return parts.scheme == "https" and not has_a_port and parts.path in ("", "/") and host == prices.registrable_name(url)


def glued(words: list[str]) -> list[str]:
    joined = []
    for word in words:
        if joined and joined[-1] + word in ACTS:
            joined[-1] += word
        else:
            joined.append(word)
    return joined


def is_made_of_an_order(word: str) -> bool:
    ends = {(0, False)}
    for end in range(1, min(len(word), MOST_LETTERS_IN_ONE_PIECE) + 1):
        for start, has_an_act in tuple(ends):
            piece = word[start:end]
            if piece in ACTS or piece in OBJECTS or piece in AROUND_AN_ORDER:
                ends.add((end, has_an_act or piece in ACTS))
    return (len(word), True) in ends


def words_of(part: str) -> list[str]:
    return glued(WORD.findall(CAMEL_HUMP.sub(" ", folded(part)).casefold()))


def goes_with_an_order(word: str) -> bool:
    return word in OBJECTS or word in AROUND_AN_ORDER or any(map(str.isdigit, word)) or is_made_of_an_order(word)


def begins_as_an_order(words: list[str]) -> bool:
    first, rest = words[0], words[1:]
    if first not in ORDERS or not MARKS_A_TITLE.isdisjoint(rest):
        return False
    names_its_object = not OBJECTS.isdisjoint(rest) and len(rest) <= MOST_WORDS_AFTER_AN_ORDER
    return len(rest) <= MOST_WORDS_OF_AN_OBJECT or names_its_object


def is_an_order(part: str) -> bool:
    words = words_of(part)
    if not any(map(is_made_of_an_order, words)):
        return False
    return all(map(goes_with_an_order, words)) or begins_as_an_order(words)


def is_only_an_everyday_word(part: str) -> bool:
    words = words_of(part)
    return len(words) == 1 and words[0] in EVERYDAY_ORDERS


def is_an_order_at(index: int, parts: list[str]) -> bool:
    if not is_an_order(parts[index]):
        return False
    if not is_only_an_everyday_word(parts[index]):
        return True
    has_its_object_before = index > 0 and not OBJECTS.isdisjoint(words_of(parts[index - 1]))
    return has_its_object_before or all(goes_with_an_order(word) for part in parts[index + 1:] for word in words_of(part))


def holds_an_order(path: str) -> bool:
    parts = [part for part in PATH_MARK.split(path) if WORD.search(part)]
    return any(is_an_order_at(index, parts) for index in range(len(parts)))


def acts_in_the_query(name: str, value: str) -> bool:
    if (name in SEARCH_FIELDS and " " in value.strip()) or (is_only_an_everyday_word(value) and name.casefold() not in FIELDS_THAT_ORDER):
        return is_an_order(name)
    return is_an_order(name) or holds_an_order(value)


def may_act(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    fields = [[fully_decoded(unquote_plus(part)) for part in field.partition("=")[::2]] for field in parts.query.split("&")]
    return (any(is_an_order(label) and not is_only_an_everyday_word(label) for label in parts.netloc.split(".")) or holds_an_order(fully_decoded(parts.path))
            or any(acts_in_the_query(name, value) for name, value in fields))
