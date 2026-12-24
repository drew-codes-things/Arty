import hashlib
import re

import home_addresses
import plain_requests
import web_host

TOOL = "workspace__browser_grade"
SETTING = "site_grading"
WRITTEN_AROUND = ".,;:!?\"'`()[]{}<>"
WRITTEN_AROUND_IPV6 = ".,;:!?\"'`(){}<>"
MOST_CHARS_SCANNED = 4000
ADDRESS = r"""(?P<address>(?-i:[^\s"'`<>\x7f-\U0010ffff]*[^\s"'`<>.,;:!?\x7f-\U0010ffff]))"""
PAGE = r"(?: (?:this|(?:(?:this|my|the) )?(?:website|web ?page|site|page|address)(?: at)?):?)?"
SEITE = r"(?: (?:(?:diese|meine|die) )?(?:webseite|website|homepage|seite):?)?"
WAYS_TO_ASK = (
    (rf"(?:(?:can|could|would) you (?:please )?)?(?:grade|rate|score|check|review|look at){PAGE}", "(?: for me)?"),
    (r"(?:what do you think of|how good is|wie gut ist|was hältst du von)", ""),
    (rf"(?:bewerte|benote|beurteile|prüfe|pruefe|teste)(?: bitte)?(?: mal)?{SEITE}", ""),
    (r"(?:schau|sieh) dir(?: bitte)?(?: mal)?", " an"),
    (rf"(?:kannst|könntest|koenntest) du(?: bitte)?{SEITE}", "(?: bitte)?(?: mal)? (?:bewerten|benoten|beurteilen|prüfen|pruefen|testen)"))
PLAIN_REQUESTS = [re.compile(rf"(?:(?:(?:hey |hi |hallo )?arty|please|bitte),? ){{0,2}}{before} {ADDRESS}{after}(?:,? (?:please|bitte))? ?[.!?]?", re.IGNORECASE)
                  for before, after in WAYS_TO_ASK]
MOST_SHOWN_CHARS = 200
MARK_CHARS = 12
CUT_SHORT = "{start}... (cut short: the whole address is {length} characters, mark {mark})"
UNNAMED_ADDRESS_NOTE = ("opening {url} without a sign-in and trying its harmless buttons and links, an address you didn't name in "
                        "this request")
UNCLEAR = "Not done: {problem}. Nothing was opened."
AT_HOME = ("Not done: {url} is on this computer or the home network, so nothing was opened. Ask the user this one question, word for word, and do "
           "nothing else: \"Do you want me to grade {url} on your home network? Then send me only this: grade {url}\"")


def is_on(config: dict | None) -> bool:
    settings = (config or {}).get(SETTING)
    return isinstance(settings, dict) and settings.get("enabled") is True


def hidden_tools(config: dict | None) -> list[str]:
    return [] if is_on(config) else [TOOL]


def address_asked_for(typed: str) -> str:
    said = plain_requests.tidied(typed).strip()
    asked = next(filter(None, (request.fullmatch(said) for request in PLAIN_REQUESTS)), None)
    return asked["address"] if asked else ""


def is_typed(page: web_host.PageAddress, said: str) -> bool:
    words = str(said or "")[:MOST_CHARS_SCANNED].split()
    for written in (word.strip(around) for word in words for around in (WRITTEN_AROUND, WRITTEN_AROUND_IPV6)):
        if not {".", ":"} & set(written):
            continue
        try:
            if web_host.page_address(written if "://" in written else f"{page.scheme}://{written}") == page:
                return True
        except web_host.UnclearAddress:
            continue
    return False


def refusal(arguments: dict, said: str) -> str:
    try:
        page = web_host.page_address(arguments.get("url"))
    except web_host.UnclearAddress as unclear:
        return UNCLEAR.format(problem=unclear)
    return AT_HOME.format(url=page.url) if home_addresses.is_home_address(page.url) and not is_typed(page, said) else ""


def checked_arguments(arguments: dict) -> dict:
    return {"url": web_host.page_address(arguments.get("url")).url}


def start_of(url: str) -> str:
    return "/".join(url.split("/", 3)[:3])


def typed_home_address(arguments: dict, said: str) -> str:
    page = web_host.page_address(arguments.get("url"))
    return start_of(page.url) if home_addresses.is_home_address(page.url) and is_typed(page, said) else ""


def shown(url: str) -> str:
    most_chars = max(MOST_SHOWN_CHARS, len(start_of(url)))
    if len(url) <= most_chars:
        return url
    return CUT_SHORT.format(start=url[:most_chars], length=len(url), mark=hashlib.sha256(url.encode()).hexdigest()[:MARK_CHARS])
