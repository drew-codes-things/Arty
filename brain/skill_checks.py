import re
from dataclasses import dataclass

import app_actions
import connections
import file_reading
import honesty
import image_text
import media
import research
import store

LEAST_READ_CHARS = 40
LINK = re.compile(r"https?://[^\s/]+\.[^\s/]+")
DEGREES = re.compile(r"\AWeather for [^\n]*\d\s?°")
CHEAPEST = re.compile(r"^Cheapest\b[^\n]*\d", re.MULTILINE)
SUM = r"\A[^\n]* = -?\d"
MONEY_CHANGED = r"\A[\d,.]+ [A-Z]{3} = [\d,.]+ [A-Z]{3}\b"
PAGE_READ = r"\ARead \S+ at [^\n]+\n"
MARKED = rf"\A{re.escape(file_reading.UNTRUSTED_START)}"
DOCUMENT_READ = (MARKED + r"[^\n]+(?: workbook with \d|: (?:pages|characters) \d+ to \d+ of \d+\n\s*(?:--- page \d+ ---\n\s*)?+"
                 r"(?!\((?:this page|page \d+) has no text layer)[^\s\[])")
PICTURE_READ = MARKED + rf"(?!{re.escape(image_text.NOTHING_SEEN)})"
SAYS_IT_FAILED = re.compile(
    rf"\A\W*(?:refused\s*(?:[:.]|\Z)|traceback \(most recent|{'|'.join(map(re.escape, research.SEARCH_FAILED))}|no such file\b|unsupported\b|"
    r"[^\n.:]{1,60} isn't (?:set up|connected|running)\b|"
    r"(?-i:[a-z./])[\w./-]*: [^\n]*(?:no such file|not found|denied|cannot|can't|unable|error|failed|refused|timed out)\b)", re.IGNORECASE)
FILE_LINK = re.compile(rf"/{re.escape(media.DOWNLOAD_PREFIX)}/([^/\s)]+)/")
NOTHING_THERE = re.compile(r"^\W*(?:nothing|no (?:results|notes|deadlines|events)|there are no|you don't have|the [\w -]+ list is empty)\b",
                           re.IGNORECASE)
FILE = "file"
SAID = "said"


@dataclass(frozen=True)
class Step:
    does: str
    checked_by: str
    finds: re.Pattern | None = None
    table: str = ""
    topics: tuple[str, ...] = ()


def read(does: str, wording: str = "", *topics: str) -> Step:
    return Step(does, "it gave back something to read", re.compile(wording) if wording else None, topics=topics)


def worked_out(does: str, wording: str) -> Step:
    return Step(does, "it gave back a figure", re.compile(wording))


def added(does: str, wording: str, table: str = "") -> Step:
    return Step(does, "it is really there afterwards" if table else "the app confirmed it", re.compile(wording), table)


def made_file(does: str) -> Step:
    return Step(does, "the file exists", FILE_LINK, FILE)


STEPS = {
    "research__web_search": Step("search the web", "it gave back links", LINK),
    "read_web_page": read("read a web page", PAGE_READ),
    "fetch__fetch": read("read a web page", r"\AContents of \S+:\n\s*\S"),
    "research__read_document": read("read a document"),
    "read_attached_file": read("read an attached file", DOCUMENT_READ),
    "read_image_text": read("read the words in a picture", PICTURE_READ),
    "spreadsheet": read("read a spreadsheet", MARKED),
    "weather": Step("check the weather", "it gave back a temperature", DEGREES),
    "check_price": Step("check a price", "it gave back a price", CHEAPEST),
    "calculate": worked_out("do a sum", SUM),
    "work_out": worked_out("work something out", r"\AWorked out exactly\b[^\n]*\n[^\n]*\S"),
    "date_maths": worked_out("work out a date", r"\AToday is \w"),
    "date_facts": worked_out("look up a date", r"\AToday is [^\n]+\n[^\n]+: \w+ \d"),
    "clock_maths": worked_out("work out a time", r"\A\d\d:\d\d [+-] [^\n]* = \d\d:\d\d"),
    "place_time": worked_out("look up the time somewhere", r"\AAt home [^\n]+\nIn [^\n]* it is \d"),
    "convert_units": worked_out("convert units", r"\A-?[\d.,e+]+ \S+ = -?\d"),
    "convert_currency": worked_out("convert money", MONEY_CHANGED),
    "currency_facts": worked_out("look up a currency", MONEY_CHANGED),
    "calendar_events": read("look at your calendar", r"\ACalendar for ", "calendar"),
    "calendar_app_events": read("look at your calendar", rf"\A{re.escape(app_actions.CALENDAR_IS_DATA)}", "calendar"),
    "deadlines_show": read("look at your deadlines", r"\ADeadlines:\n", "deadline"),
    "list_show": read("look at a list", r"\A(?:Lists: |[^\n]+ list:\n1\. )", "shopping list", "to-do list"),
    "homelab__proxmox_status": read("check the servers", r"\A(?:Host|VM|CT|Storage) [^\n]+: ", "server", "status"),
    "homelab__service_status": read("check the services", r"\A[^\n]+: (?:DOWN|up|pending|maintenance)\b", "server", "status", "website"),
    "note_save": added("save a note", r"^Noted \(#(\d+)\)", "notes"),
    "deadline_add": added("add a deadline", r"^Deadline #(\d+) added", "deadlines"),
    "card_add": added("add a revision card", r"^Card #(\d+) added", "cards"),
    "schedule_task": added("set a reminder", r"^Scheduled #(\d+)", "schedules"),
    "list_add": added("add to a list", r"^Added to the .{1,80} list:"),
    "calendar_add": added("add to your calendar", r"^Added to the calendar:"),
    "calendar_app_add": added("add to your calendar", r"^Added to the Starfire Calendar app:"),
    "tasks_add": added("add a task", r"^Added to Starfire Tasks:"),
    "read_later_add": added("save a link to read later", r"^Saved \S+ to Starfire Read Later"),
    "keep_add": added("save a note", r"^Saved the note to Starfire Notes"),
    "make_document": made_file("make a document"),
    "convert_file": made_file("convert a file"),
}
NEEDS_A_FILE = frozenset({"read_attached_file", "read_image_text", "convert_file"})
FILE_INPUTS = frozenset({"file_id"})
STEP_TABLES = frozenset(step.table for step in STEPS.values() if step.table and step.table != FILE)


def says_it_failed(result: str) -> bool:
    return connections.is_tool_failure(result) or honesty.did_not_work(result) or bool(SAYS_IT_FAILED.match(result))


def evidence(tool: str, result: str) -> tuple[str, str] | None:
    step, result = STEPS.get(tool), (result or "").strip()
    if step is None or not result or says_it_failed(result) or NOTHING_THERE.match(result):
        return None
    if step.finds is None:
        return (SAID, "") if len(result) >= LEAST_READ_CHARS else None
    found = step.finds.search(result)
    if found is None:
        return None
    kept = (step.table, found.group(1)) if step.table else (SAID, "")
    return kept if is_still_there(*kept) else None


def is_still_there(kind: str, value: str) -> bool:
    if kind == SAID:
        return True
    if kind == FILE:
        return media.get(value) is not None
    if kind not in STEP_TABLES or not value.isdigit():
        return False
    with store.connect() as connection:
        return connection.execute(f"SELECT 1 FROM {kind} WHERE id = ?", (int(value),)).fetchone() is not None


def offered_inputs(tools: list) -> dict:
    return {tool["function"]["name"]: tool["function"].get("parameters") or {} for tool in tools}


def problem(steps: list[dict], offered: dict) -> str:
    for step in steps:
        does = STEPS[step["tool"]].does
        takes = offered.get(step["tool"])
        if takes is None:
            return f"I can't {does} any more"
        given = {*step["inputs"], *step["fixed"]}
        if given - set(takes.get("properties") or {}) or set(takes.get("required") or ()) - given:
            return f"the way I {does} has changed"
    return ""


def needs_a_file(steps: list[dict]) -> bool:
    return any(step["tool"] in NEEDS_A_FILE or FILE_INPUTS & set(step["inputs"]) for step in steps)
