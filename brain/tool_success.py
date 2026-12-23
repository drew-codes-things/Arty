import re

import page_problems
from page_problems import BROWSER_START

EMAIL_TEXT = r"\[The text below comes from emails[^\]]*\]"
FILE_TEXT = r"\[Everything from here to the end marker comes from a file[^\]]*\]"
NUMBER = r"-?\d[\d,.]*(?:e[+-]?\d+)?"
EMAIL_LISTED = re.compile(rf"\d+ emails\. {EMAIL_TEXT}\n1\. ")
OPENED_PAGE = re.compile(rf"{BROWSER_START}.*?\nPage text:\n\s*\S", re.DOTALL)
FILE_END = "\n[End of the file's contents.]"
UNREAD_PAGE = (r"(?:\(this page has no text|\(page \d+ has no text|\(read from the scan[^\n]*\n\(the vision model gave no description)")
IN_MONEY = re.compile(rf"{NUMBER} [A-Z]{{3}} = {NUMBER} [A-Z]{{3}} \(European Central Bank")
WORKED = {
    "research__web_search": re.compile(r"(?:Quick answer: .*\n\n)?1\. .*\n\s+https?://\S", re.DOTALL),
    "fetch__fetch": re.compile(r"Contents of \S+:\n(?!\s*<error>)\s*\S"),
    "read_web_page": re.compile(r"Read \S+ at [^\n]*\n.*?\nPage text:\n(?!\n*Links on the page)\s*[^\s\[]", re.DOTALL),
    "workspace__browser_open": OPENED_PAGE,
    "workspace__browser_read": OPENED_PAGE,
    "workspace__gmail_unread": EMAIL_LISTED,
    "workspace__gmail_search": EMAIL_LISTED,
    "workspace__gmail_read": re.compile(rf"{EMAIL_TEXT}\nSubject: "),
    "email_inbox": re.compile(rf"\d+ newest emails\. {EMAIL_TEXT}\n#"),
    "email_read": re.compile(rf"{EMAIL_TEXT}\nEmail #"),
    "homelab__proxmox_status": re.compile(r"Host \S+(?: \([\d.]+\))?: \w+, CPU "),
    "homelab__service_status": re.compile(r"[^\n]+: (?:DOWN|up|pending|maintenance)(?:, \d+ ms)?(?:\n|\Z)"),
    "homelab__pufferpanel_servers": re.compile(r"[^\n]+ \(id [^\n]+, port [^\n]+\): (?:running|stopped|installing)(?:\n|\Z)"),
    "calendar_events": re.compile(r"Calendar for (?:today|the next \d+ days)\. #"),
    "calendar_app_events": re.compile(r"\[Event titles and places below[^\]]*\]\n#"),
    "weather": re.compile(r"Weather for [^\n]+\. Now: (?![^\n]*\bunknown\b)"),
    "list_show": re.compile(r"Lists: \S|[^\n]+ list:\n1\. "),
    "list_scheduled": re.compile(r"#\d+ [^\n]+, next "),
    "recall_conversations": re.compile(r"\[\d{4}-\d\d-\d\d \d\d:\d\d\] User: "),
    "read_attached_file": re.compile(
        rf"{FILE_TEXT}\n[^\n]+: (?:characters \d+ to \d+ of \d+\n\n\s*[^\s(]|"
        rf"pages \d+ to \d+ of \d+\n\n.*?--- page \d+ ---\n(?!{UNREAD_PAGE})\S)", re.DOTALL),
    "work_out": re.compile(r"Worked out exactly by running a program\b"),
    "calculate": re.compile(rf"[^\n=]+ = {NUMBER}\Z"),
    "convert_units": re.compile(rf"{NUMBER} [^\n=]+ = {NUMBER} [^\n=]+\Z"),
    "convert_currency": IN_MONEY,
    "currency_facts": IN_MONEY,
    "security_reference": re.compile(r"Source: [^\n]+, entry (?:dated \d|without a date)"),
}
WHOLE_FILE = re.compile(rf"{FILE_TEXT}\n[^\n]+: (?:characters 0 to (\d+) of \1|pages 1 to (\d+) of \2)\n\n")
LEFT_OUT = re.compile(
    rf"{UNREAD_PAGE}|\(page \d+ cut after|\(the document is longer than this reader keeps|\(cut: the result was \d+ characters|"
    r"\[\d+ characters cut\]|<error>(?:Content truncated|This is not the start of the page|The page was very long)|"
    r"\ARead [^\n]*(?: Only a part of the page is shown| only its start was read)")
READS = frozenset({"fetch__fetch", "read_web_page", "workspace__browser_open", "workspace__browser_read", "workspace__gmail_read",
                   "email_read", "read_attached_file"})
BROWSER_READS = frozenset({"workspace__browser_open", "workspace__browser_read"})
KNOWN_PARTS = {
    "workspace__read_file": re.compile(r"(?!1\t)\d+\t|1\t.*\[\d+ characters cut\]", re.DOTALL),
    "research__read_document": re.compile(r".*\S\s*\[characters \d+-\d+ of \d+; call read_document again", re.DOTALL),
}
PAGE_ADDRESS = re.compile(rf"(?:{BROWSER_START}[^\n]*\| |Contents of |Read )(?P<address>https?://\S+?)/?(?:#\S*?)?:?(?:\s|\Z)")


def is_an_unread_page(tool: str, text: str) -> bool:
    return tool in BROWSER_READS and bool(page_problems.problem_in(text))


def gave_something(tool: str, text: str) -> bool:
    shape = WORKED.get(tool)
    return shape is not None and bool(shape.match(text)) and not is_an_unread_page(tool, text)


def leaves_something_out(text: str) -> bool:
    return bool(LEFT_OUT.search(text))


def gave_everything(tool: str, text: str) -> bool:
    if tool == "read_attached_file" and not (WHOLE_FILE.match(text) and text.endswith(FILE_END)):
        return False
    return tool not in READS or not leaves_something_out(text)


def says_it_worked(tool: str, text: str) -> bool:
    return gave_something(tool, text) and gave_everything(tool, text)


def says_a_part_was_read(tool: str, text: str) -> bool:
    if tool in KNOWN_PARTS:
        return bool(KNOWN_PARTS[tool].match(text))
    return gave_something(tool, text) and not gave_everything(tool, text)


def page_address(text: str) -> str:
    found = PAGE_ADDRESS.match(text)
    return found["address"] if found else ""
