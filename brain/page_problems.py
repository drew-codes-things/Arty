import re
from http import HTTPStatus

ERROR_STATUS, REAL_TEXT_CHARS, BARE_ERROR_CHARS = 400, 400, 200
STATUS_NOTE = "(the site answered with error {status})"
ANSWERED_WITH_ERROR = "the site answered with error {status}"
SHOWS_AN_ERROR = "it only shows an error page ({error})"
NEEDS_A_PERSON = "it asks a person to sign in or to pass a check"

OTHER_NAMES = {HTTPStatus.SERVICE_UNAVAILABLE: ("Service Temporarily Unavailable",), HTTPStatus.GATEWAY_TIMEOUT: ("Gateway Time-out",)}
NAMED_ERRORS = "|".join(rf"{status.value}\W{{1,3}}(?:{'|'.join(map(re.escape, (status.phrase, *OTHER_NAMES.get(status, ()))))})"
                        for status in HTTPStatus if status >= ERROR_STATUS)
SERVER_ERROR = re.compile(rf"(?:(?:HTTP|error|status)\W{{1,3}})+[45]\d\d|(?:(?:HTTP|error|status)\W{{1,3}})*(?:{NAMED_ERRORS})\W?", re.IGNORECASE)
SERVER_NAME = re.compile(r"[a-z][\w-]*|[A-Za-z][\w -]*/\d[\w.]*(?: \([^)]*\))?(?: Server at \S+ Port \d+)?")
BROWSER_START = r"(?P<blocked>BLOCKED: this page needs a human[^\n]*\n\n)?\[The page below comes from a website[^\]]*\]\n\n"
BROWSER_PAGE = re.compile(rf"{BROWSER_START}(?P<title>[^\n]*) \| [^\n]*(?:\n\n\(the site answered with error (?P<status>\d+)\))?"
                          r"(?:.*?\nPage text:\n(?P<text>.*))?", re.DOTALL)
LISTED_ITEMS = re.compile(rf"{BROWSER_START}[^\n]* \| [^\n]*\n\n(?:(?!Page text:)[^\n]+\n\n)*?Clickable/typeable items:\n"
                          r"(?P<items>(?:\[\d+\] [^\n]*(?:\n|\Z))+)")
ITEM_LINE = re.compile(r'^\[(\d+)\] [^"\n]*"(.*)"$', re.MULTILINE)
FETCHED_WITH_ERROR = re.compile(r"Contents of \S+:\n\(the site answered with error (\d+)\)")


def bare_server_error(title: str, text: str) -> str:
    lines = [line.strip() for line in f"{title}\n{text}".splitlines() if line.strip()]
    others = [line for line in lines if not SERVER_ERROR.fullmatch(line)]
    is_short = sum(map(len, lines)) < BARE_ERROR_CHARS
    is_bare = len(others) < len(lines) and (not others or (others == lines[-1:] and SERVER_NAME.fullmatch(others[0])))
    return lines[0] if is_short and is_bare else ""


def why_unread(title: str, text: str, status: int = 0) -> str:
    if status >= ERROR_STATUS and len(text.strip()) < REAL_TEXT_CHARS:
        return ANSWERED_WITH_ERROR.format(status=status)
    error = bare_server_error(title, text)
    return SHOWS_AN_ERROR.format(error=error) if error else ""


def items_in(browser_result: str) -> list[tuple[str, str]]:
    listed = LISTED_ITEMS.match(browser_result)
    return ITEM_LINE.findall(listed["items"]) if listed else []


def error_beside(fetched: str) -> str:
    found = FETCHED_WITH_ERROR.match(fetched)
    return ANSWERED_WITH_ERROR.format(status=found[1]) if found else ""


def problem_in(browser_result: str) -> str:
    page = BROWSER_PAGE.match(browser_result)
    if page is None:
        return ""
    text = (page["text"] or "").strip()
    is_stopped = page["blocked"] and len(text) < REAL_TEXT_CHARS
    return NEEDS_A_PERSON if is_stopped else why_unread(page["title"], text, int(page["status"] or 0))
