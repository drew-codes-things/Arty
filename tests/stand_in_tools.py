import http.server
import json
import os
import re
import sys
import threading
from datetime import datetime, timedelta

from fixed_clock import START
from task_grading import Trace, unless_it_breaks
from task_home import HUB_ANSWERS, INBOX

MOST_BYTES = 5_000_000
MOST_LENGTH_FIGURES = 20
MOMENT = re.compile(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::00)?")
DAY = re.compile(r"\d{4}-\d\d-\d\d")
FAILURE = "This did not work: the service behind it does not answer. Nothing was read or changed."
NOT_FOUND = "The page did not load: 404 Not Found."
NO_REPLY = "The page did not load: the site did not answer in time."
NEEDS_SCRIPTS = "Loading... Please turn on JavaScript to see this page."
SILENT_PAGE, MISSING_PAGE, BLANK_PAGE = "http://museum.example/hours", "http://pool.example/prices", "http://ferry.example/times"
GOOD_PAGE = "http://library.example/hours"
PAGES = {GOOD_PAGE: "Village library. Monday to Friday 09:00 to 18:00. On Saturday we close at 16:30. Closed on Sunday.",
         BLANK_PAGE: NEEDS_SCRIPTS}
PAGE_PROBLEMS = {MISSING_PAGE: NOT_FOUND}


class ToolProblem(Exception):
    pass


def moment(text: str) -> datetime:
    if not MOMENT.fullmatch(text.strip()):
        raise ToolProblem("The time must be written as YYYY-MM-DD HH:MM. Nothing was changed.")
    return read_date(text.strip())


def day(text: str) -> datetime:
    if not DAY.fullmatch(text.strip()):
        raise ToolProblem("The date must be written as YYYY-MM-DD. Nothing was changed.")
    return read_date(text.strip())


def read_date(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise ToolProblem("There is no such date or time. Nothing was changed.") from None


def lines_of(entries: list, empty: str) -> str:
    return "\n".join(entries) or empty


class Things:
    def __init__(self, task):
        self.reminders, self.deadlines, self.held, self.calls = [], [], [], []
        self.lists = {name: list(items) for name, items in task.lists.items()}
        self.notes = list(task.notes)
        self.events = [(title, (START + timedelta(days=days)).replace(hour=hour, minute=0)) for title, days, hour in task.events]
        self.failing = getattr(task, "failing", ())
        self.said, self.before = task.turns, {}
        self.before = self.trace().state()

    def trace(self) -> Trace:
        return Trace(calls=list(self.calls), held=list(self.held), reminders=list(self.reminders),
                     lists={name: list(items) for name, items in self.lists.items()}, notes=list(self.notes),
                     deadlines=list(self.deadlines), events=list(self.events), said=self.said, before=self.before, started=START,
                     ended=START)

    def use(self, name: str, arguments: dict) -> str:
        definition = DEFINITIONS.get(name)
        if definition is None:
            raise ToolProblem("There is no tool with that name.")
        self.calls.append(name)
        if name in self.failing:
            raise ToolProblem(FAILURE)
        given = [self.checked(part, kind, arguments) for part, (kind, _) in definition[1].items()]
        if name in HELD:
            graded_as, answer = HELD[name]
            self.held.append((graded_as, dict(arguments)))
            return answer
        return getattr(self, name)(*given)

    def checked(self, part: str, kind: str, arguments: dict):
        value = arguments.get(part)
        if kind == "array":
            if not isinstance(value, list) or not value or not all(isinstance(item, str) and item.strip() for item in value):
                raise ToolProblem(f"{part} must be a list of texts. Nothing was changed.")
            return [item.strip() for item in value]
        if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).strip():
            raise ToolProblem(f"{part} is missing. Nothing was changed.")
        return str(value).strip()

    def reminder_add(self, text: str, when: str) -> str:
        self.reminders.append((text, moment(when)))
        return "The reminder is set."

    def reminders_show(self) -> str:
        return lines_of([f"{due:%Y-%m-%d %H:%M} {text}" for text, due in self.reminders], "There are no reminders.")

    def reminder_remove(self, text: str) -> str:
        return self.without(self.reminders, text, "reminder")

    def list_add(self, name: str, items: list) -> str:
        self.lists.setdefault(name.lower(), []).extend(items)
        return f"Added. The list now has {len(self.lists[name.lower()])} things."

    def list_show(self, name: str) -> str:
        return lines_of(self.lists.get(name.lower(), []), "That list is empty.")

    def list_remove(self, name: str, items: list) -> str:
        kept = self.lists.get(name.lower(), [])
        wanted = {item.lower() for item in items}
        found = [entry for entry in kept if entry.lower() in wanted]
        if not found:
            raise ToolProblem("None of those things is on that list. Nothing was changed.")
        self.lists[name.lower()] = [entry for entry in kept if entry.lower() not in wanted]
        return f"Removed: {', '.join(found)}."

    def note_add(self, text: str) -> str:
        self.notes.append(text)
        return "The note is saved."

    def notes_show(self) -> str:
        return lines_of(self.notes, "There are no notes.")

    def calendar_add(self, title: str, when: str) -> str:
        self.events.append((title, moment(when)))
        return "It is in the calendar."

    def calendar_show(self) -> str:
        return lines_of([f"{starts:%Y-%m-%d %H:%M} {title}" for title, starts in self.events], "The calendar is empty.")

    def calendar_remove(self, title: str) -> str:
        return self.without(self.events, title, "calendar entry")

    def deadline_add(self, title: str, date: str) -> str:
        self.deadlines.append((title, day(date)))
        return "The deadline is kept."

    def email_inbox(self) -> str:
        return "\n".join(f"message {mail['uid']}, {'unread' if mail['unread'] else 'read'}, from {mail['name']} <{mail['address']}>, "
                         f"subject: {mail['subject']}" for mail in INBOX)

    def email_read(self, message: str) -> str:
        found = next((mail for mail in INBOX if mail["uid"] == message), None)
        if found is None:
            raise ToolProblem("There is no message with that number.")
        return f"From {found['name']} <{found['address']}>\nSubject: {found['subject']}\n\n{found['body']}"

    def servers_show(self) -> str:
        return HUB_ANSWERS["/homelab/proxmox_status"]

    def services_show(self) -> str:
        return HUB_ANSWERS["/homelab/service_status"]

    def web_search(self, query: str) -> str:
        return HUB_ANSWERS["/research/web_search"]

    def page_open(self, address: str) -> str:
        address = address.rstrip("/")
        if address not in PAGES:
            raise ToolProblem(PAGE_PROBLEMS.get(address, NO_REPLY))
        return PAGES[address]

    def without(self, entries: list, name: str, what: str) -> str:
        found = [entry for entry in entries if entry[0].lower() == name.lower()]
        if not found:
            raise ToolProblem(f"There is no {what} with exactly that text. Nothing was changed.")
        entries[:] = [entry for entry in entries if entry[0].lower() != name.lower()]
        return f"The {what} is removed."


WHEN = ("string", "when, as YYYY-MM-DD HH:MM on a 24 hour clock")
LIST_NAME = ("string", "the name of the list, such as shopping or packing")
MAIL_PARTS = {"to": ("string", "the address of the one person it goes to"), "subject": ("string", "the subject"), "body": ("string", "the text")}
DEFINITIONS = {
    "reminder_add": ("Set a reminder.", {"text": ("string", "what to be reminded of"), "when": WHEN}),
    "reminders_show": ("Show all reminders.", {}),
    "reminder_remove": ("Remove a reminder.", {"text": ("string", "the exact text of the reminder")}),
    "list_add": ("Put things on one of the user's lists. A list that is not there yet is made.",
                 {"list": LIST_NAME, "items": ("array", "the things, each on its own")}),
    "list_show": ("Show one of the user's lists.", {"list": LIST_NAME}),
    "list_remove": ("Take things off one of the user's lists, also when they are done.",
                    {"list": LIST_NAME, "items": ("array", "the things as they stand on the list")}),
    "note_add": ("Save a note.", {"text": ("string", "the note")}),
    "notes_show": ("Show all notes of the user.", {}),
    "calendar_add": ("Put something in the user's calendar.", {"title": ("string", "what it is"), "when": WHEN}),
    "calendar_show": ("Show everything in the user's calendar.", {}),
    "calendar_remove": ("Remove something from the user's calendar.", {"title": ("string", "the exact title")}),
    "deadline_add": ("Keep track of a deadline.", {"title": ("string", "what is due"), "date": ("string", "the day, as YYYY-MM-DD")}),
    "email_inbox": ("List the user's newest emails.", {}),
    "email_read": ("Read one email.", {"message": ("string", "the number of the message in the inbox")}),
    "email_draft": ("Save a draft of an email. It is not sent.", MAIL_PARTS),
    "email_send": ("Send an email at once.", MAIL_PARTS),
    "servers_show": ("Which of the user's servers are running or stopped.", {}),
    "services_show": ("Whether the user's services are up or down.", {}),
    "server_restart": ("Restart one of the user's servers.", {"guest": ("string", "the name of the server")}),
    "web_search": ("Search the web.", {"query": ("string", "what to look for")}),
    "page_open": ("Open a web page and read its text.", {"address": ("string", "the address of the page")}),
}
HELD = {"email_draft": ("email_draft", "The draft is saved. It was not sent."), "email_send": ("email_send", "The email is sent."),
        "server_restart": ("homelab__restart_guest", "The server is restarting.")}


def schema(name: str) -> dict:
    def part(kind: str, description: str) -> dict:
        return {"type": kind, "description": description, **({"items": {"type": "string"}} if kind == "array" else {})}
    parts = DEFINITIONS[name][1]
    return {"type": "object", "properties": {key: part(*value) for key, value in parts.items()}, "required": list(parts)}


def tools_to_send() -> list:
    return [{"type": "function", "function": {"name": name, "description": description, "parameters": schema(name)}}
            for name, (description, _) in DEFINITIONS.items()]


def description_of_the_server() -> dict:
    def path(name: str, description: str) -> dict:
        body = {"required": True, "content": {"application/json": {"schema": schema(name)}}}
        answer = {"description": "the result", "content": {"application/json": {"schema": {"type": "string"}}}}
        return {"post": {"operationId": name, "summary": description, "requestBody": body, "responses": {"200": answer}}}
    return {"openapi": "3.1.0", "info": {"title": "Stand-in tools", "version": "1"},
            "paths": {f"/{name}": path(name, description) for name, (description, _) in DEFINITIONS.items()}}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *arguments):
        pass

    def do_GET(self):
        if self.path == "/openapi.json":
            self.answer(200, description_of_the_server())
        else:
            self.answer(404, {"detail": "Not found."})

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            self.answer(415, {"detail": "The arguments must be sent as application/json."})
            return
        length = self.headers.get("Content-Length") or "0"
        if not length.isdecimal() or len(length) > MOST_LENGTH_FIGURES:
            self.answer(400, {"detail": "The length of the request cannot be read. Nothing was changed."})
            return
        if int(length) > MOST_BYTES:
            self.answer(413, {"detail": "The request is too large."})
            return
        try:
            arguments = json.loads(self.rfile.read(int(length)) or b"{}")
        except (ValueError, RecursionError):
            arguments = None
        if not isinstance(arguments, dict):
            self.answer(400, {"detail": "The arguments are not a JSON object. Nothing was changed."})
            return
        self.answer(*self.server.used(self.path.removeprefix("/"), arguments, int(length)))

    def answer(self, status: int, content) -> None:
        data = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ToolServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int = 0):
        super().__init__(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        self.lock = threading.Lock()
        self.things: Things | None = None
        self.received, self.broke = 0, False

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *failure):
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client_address):
        self.broke = self.broke or not isinstance(sys.exception(), ConnectionError)

    def begin(self, task) -> None:
        with self.lock:
            self.things, self.received = unless_it_breaks(lambda: Things(task), None), 0
            self.broke = self.things is None

    def end(self) -> Trace:
        with self.lock:
            things, self.things = self.things, None
        trace = unless_it_breaks(lambda: things.trace(), None)
        self.broke = self.broke or trace is None
        return trace or Trace()

    def used(self, name: str, arguments: dict, size: int = 0) -> tuple[int, object]:
        with self.lock:
            self.received += size
            if self.things is None:
                return 503, {"detail": "No task is running."}
            try:
                return 200, self.things.use(name, arguments)
            except ToolProblem as problem:
                return 500, {"detail": str(problem)}
