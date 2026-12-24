import itertools
import json
import re
import threading
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass, field

import site_gate
import site_measures

DESKTOP, PHONE = "desktop", "phone"
SIZES = {DESKTOP: (1280, 800), PHONE: (390, 844)}
MOST_CONTROLS = 40
MOST_LINKS = 15
MOST_FIRST_PRESSES = 2
MOST_LISTED = 8
MOST_ERRORS = 8
NAME_CHARS = 60
SITE_SECONDS = 90
STEP_SECONDS = 20
LOAD_SECONDS = 8
SETTLE_MS = 400
LOOK_AGAIN_MS = 100
REACT_LOOKS = 15
LINK_LOOKS = 60
PICTURE_QUALITY = 60
WATCH_SECONDS = 0.5
MADE_UP = {"email": "arty@example.com", "url": "https://example.com", "number": "3", "tel": "0000"}
MADE_UP_WORDS = "arty test"
ERROR_STATUS = 400
REDIRECTS = range(300, 400)
MOST_PAGES = 200
ERROR_PAGE = "chrome-error:"
IN_EVERY_FRAME = {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": False, "filter": [{"type": "service_worker", "exclude": True}, {}]}
WORLD = "arty-site-check"
NOTED = "artyNoted"
WORKS, BROKEN, UNCLEAR, NOT_TRIED = "works", "broken", "unclear", "not tried"
NOTHING_HAPPENED = "nothing happened"
OUT_OF_TIME = "the time for one website ran out first"
STOPPED_ANSWERING = "the page stopped answering"
TOO_LONG = "the check took longer than one website may take"
TOO_MANY_PAGES = f"it opened more than {MOST_PAGES} pages or windows, the most I open for one check"
WEIGHTS = {"contrast": 1.0, "cut off": 0.8, "overlap": 0.8, "sideways scrolling": 0.4, "tap size": 0.4, "missing alt text": 0.3,
           "pictures that did not load": 0.5}

RISKY_STARTS = (
    "pay", "buy", "purchas", "order", "checkout", "subscri", "unsubscri", "donat", "book", "reserv", "basket", "cart", "bill", "transfer",
    "withdraw", "delet", "remov", "eras", "wipe", "trash", "destroy", "deactivat", "terminat", "send", "submit", "publish", "post", "share",
    "sharing", "comment", "repl", "connect", "follow", "messag", "appl", "repost", "retweet", "tweet", "like", "invit", "accept", "agree",
    "confirm", "upload", "download", "install", "contact", "sign", "login", "logon", "logout", "logoff", "regist", "join", "account",
    "authori", "oauth", "consent", "permission", "grant", "allow", "vote", "report", "password", "call",
    "kauf", "bestell", "bezahl", "zahl", "buchen", "absend", "lösch", "entfern", "anmeld", "abmeld", "einlogg", "registrier", "zustimm",
    "achet", "command", "réserv", "envoy", "supprim", "effac", "connexion", "connect", "inscri", "accept", "compr", "pagar", "pagos",
    "enviar", "envía", "elimin", "borr", "iniciar", "acced", "acquist", "prenot", "invia", "cancell", "accett", "kop", "koop", "betal",
    "boek", "verst", "verzend", "stuur", "verwijder", "aanmeld", "inlog", "akkoord", "excluir", "apagar", "entrar", "aceit", "kup", "zapłać",
    "usuń", "wyślij", "zaloguj")
RISKY_WORDS = frozenset({"bid", "bids", "bidding"})
RISKY_PHRASES = re.compile(r"\blog (?:me )?(?:in|on|out|off)\b")
RISKY_ADDRESS = re.compile(
    r"(?:^|[^a-z])(?:pay|payments?|checkout|billing|purchase|buy|orders?|basket|cart|authori[sz]e|oauth2?|consent|permissions?|grant|"
    r"account|subscri\w*|unsubscri\w*|delete|remove|log-?out|sign-?out|log-?in|sign-?in|log-?off|transfer|donate|send|submit|confirm|"
    r"vote|sso|auth)(?:[^a-z]|$)", re.IGNORECASE)
PRIVATE_FIELD = re.compile(r"password|passcode|\bcc-|card.?(?:number|no)|cvc|cvv|security.?code|expir|iban|sort.?code|one-time-code|\bpin\b",
                           re.IGNORECASE)
CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
WORD = re.compile(r"[^\W\d_]+")
OTHER_SCRIPT = re.compile(r"[^\W\d_\u0041-\u024f\u1e00-\u1eff]")
HIDDEN = frozenset({"Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"})
PICKED = frozenset({"date", "time", "datetime-local", "month", "week", "color", "range"})
TICKED = frozenset({"checkbox", "radio"})
BUTTON_TYPES = frozenset({"button", "submit", "reset", "image"})
FILE_ENDING = re.compile(r"\.(?:exe|msi|msix|dmg|pkg|deb|rpm|apk|appimage|run|sh|bat|cmd|ps1|vbs|jar|zip|tar|gz|tgz|xz|bz2|7z|rar|iso|img)$",
                         re.IGNORECASE)


class TabFailed(RuntimeError):
    pass


@dataclass
class Tried:
    name: str
    size: str
    expected: str
    result: str
    why: str = ""


@dataclass
class Tab:
    session: object
    pause: object
    close: object
    errors: tuple
    gate: object
    is_refused: object = lambda url: False
    trouble: object = lambda: ""


@dataclass
class Heard:
    dialogs: int = 0
    windows: int = 0
    real_windows: int = 0
    prints: int = 0
    requests: int = 0
    sends_stopped: list = field(default_factory=list)
    risky_stopped: list = field(default_factory=list)
    refused: list = field(default_factory=list)
    outside: list = field(default_factory=list)
    landings: list = field(default_factory=list)

    def reacted(self) -> bool:
        return bool(self.dialogs or self.windows or self.real_windows or self.prints or self.outside or self.landings or self.sends_stopped or self.risky_stopped)


def plain(text, most: int = NAME_CHARS) -> str:
    shown = "".join(" " if unicodedata.category(character) in HIDDEN else character for character in str(text or "")[:1000])
    shown = " ".join(shown.replace('"', "'").replace("|", "/").split())
    return shown if len(shown) <= most else shown[:most].rstrip() + "..."


def words_of(text: str) -> list[str]:
    visible = "".join(character for character in unicodedata.normalize("NFKC", text) if unicodedata.category(character) not in HIDDEN)
    return [word.lower() for word in WORD.findall(CAMEL.sub(" ", visible))]


def risky_word(text: str) -> str:
    words = words_of(text)
    for word in words:
        if word in RISKY_WORDS or word.startswith(RISKY_STARTS):
            return word
    phrase = RISKY_PHRASES.search(" ".join(words))
    return phrase.group() if phrase else ""


def address_acts(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return bool(RISKY_ADDRESS.search(urllib.parse.unquote(f"{parts.path}?{parts.query}")))


def same_site(url: str, other: str) -> bool:
    def place(address):
        parts = urllib.parse.urlsplit(address)
        return (parts.hostname or "").removeprefix("www."), parts.port
    return place(url) == place(other)


def is_a_field(control: dict) -> bool:
    return control["tag"] in ("input", "select", "textarea") and control["type"] not in BUTTON_TYPES


def is_text_field(control: dict) -> bool:
    return control["tag"] == "textarea" or control["tag"] == "input" and control["type"] not in PICKED | TICKED | BUTTON_TYPES | {"file"}


def is_web_link(control: dict) -> bool:
    return control["tag"] == "a" and control["href"].startswith(("http://", "https://")) and not is_a_button_link(control)


def is_a_button_link(control: dict) -> bool:
    return control["raw"] in ("", "#", "#!") or control["raw"].lower().startswith("javascript:")


def why_not_tried(control: dict, page: str) -> str:
    if control["disabled"]:
        return "it is switched off"
    if control["type"] == "file":
        return "it chooses a file"
    if is_a_field(control) and PRIVATE_FIELD.search(f"{control['type']} {control['autocomplete']} {control['hints']}"):
        return "it asks for private details"
    if control["submits"]:
        return "it sends a form"
    if not is_text_field(control) and (word := risky_word(f"{control['hints']} {control['optionName']}")):
        return f'I would ask you first: its name or code says "{plain(word, 20)}"'
    if OTHER_SCRIPT.search(f"{control['name']} {control['optionName']}"):
        return "its name is in letters I can't check for paying, sending or deleting"
    if control["type"] in PICKED:
        return "it is a picker, which I don't work"
    if control["tag"] == "a" and not is_a_button_link(control):
        return why_link_not_tried(control, page)
    if not control["name"] and not is_text_field(control):
        return "it has no name, so I can't tell what it does"
    return ""


def why_link_not_tried(control: dict, page: str) -> str:
    url = control["href"]
    if not url.startswith(("http://", "https://")):
        return "it opens another app"
    if control["download"] or FILE_ENDING.search(urllib.parse.urlsplit(url).path):
        return "it downloads a file"
    if not same_site(url, page):
        return "it leads off the site"
    return "its address looks like it signs in, pays or changes something" if address_acts(url) else ""


def expected_of(control: dict) -> str:
    if is_web_link(control):
        return "the page it leads to opens"
    if is_text_field(control):
        return "it takes typing"
    if control["tag"] == "select":
        return "another choice can be made"
    return "it switches on or off" if control["type"] in TICKED else "something happens on the page"


class Watchdog:
    def __init__(self, tab: Tab, seconds: float, step_seconds: float):
        self.tab, self.ends, self.step_seconds = tab, time.monotonic() + seconds, step_seconds
        self.step_began = None
        self.closed_because = ""
        self.finished = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exception):
        self.finished.set()
        self.thread.join()

    def watch(self):
        while not self.finished.wait(WATCH_SECONDS):
            if why := self.reason_to_close():
                self.closed_because = why
                self.tab.close()
                return

    def reason_to_close(self) -> str:
        now, began = time.monotonic(), self.step_began
        if began is not None and now - began >= self.step_seconds:
            return STOPPED_ANSWERING
        return TOO_LONG if now >= self.ends else self.tab.trouble()


class SiteCheck:
    def __init__(self, tab: Tab, url: str, seconds: float = SITE_SECONDS, step_seconds: float = STEP_SECONDS, is_bot_check=lambda: False):
        self.tab, self.url, self.is_bot_check = tab, url, is_bot_check
        self.ends = time.monotonic() + seconds
        self.watchdog = Watchdog(tab, seconds + step_seconds, step_seconds)
        self.page, self.status, self.frame, self.world = url, 0, "", 0
        self.is_trying = self.is_checking_a_link = self.has_stopped_something = self.is_dirty = False
        self.heard = Heard()
        self.pages = self.stops_before_opening = self.stops_before_trying = 0
        self.console: list[str] = []
        self.console_after_a_stop: list[str] = []
        self.tried: list[Tried] = []
        self.looks: dict = {}
        self.pictures: list[str] = []
        self.notes: list[str] = []
        self.links_checked: dict = {}
        self.message_numbers = itertools.count(1)

    def refuse_past_a_limit(self) -> None:
        if limit := TOO_MANY_PAGES if self.pages > MOST_PAGES else self.tab.gate.limit:
            raise TabFailed(limit)

    def send(self, method: str, params: dict | None = None) -> dict:
        self.refuse_past_a_limit()
        self.watchdog.step_began = time.monotonic()
        try:
            return self.tab.session.send(method, params or {})
        except self.tab.errors as error:
            raise self.failure(error) from None
        finally:
            self.watchdog.step_began = None

    def wait(self, milliseconds: int) -> None:
        try:
            self.tab.pause(milliseconds)
        except self.tab.errors as error:
            raise self.failure(error) from None

    def failure(self, error: Exception) -> TabFailed:
        return TabFailed(self.watchdog.closed_because or plain(str(error).splitlines()[0], 200))

    def answer(self, method: str, params: dict) -> None:
        try:
            self.tab.session.send(method, params)
        except self.tab.errors as error:
            print(f"a website check could not answer {method}: {plain(error, 200)}", flush=True)

    def run(self, script: str, *arguments):
        given = ", ".join(json.dumps(argument) for argument in arguments)
        found = self.send("Runtime.evaluate", {"expression": f"arty.{script}({given})", "contextId": self.world, "returnByValue": True})
        if "exceptionDetails" in found:
            raise TabFailed("the page could not be measured")
        return found.get("result", {}).get("value")

    def is_out_of_time(self) -> bool:
        return time.monotonic() >= self.ends

    def listen(self) -> None:
        for event, handler in (("Fetch.requestPaused", self.request_came), ("Page.javascriptDialogOpening", self.dialog_came),
                               ("Page.windowOpen", self.window_came), ("Runtime.bindingCalled", self.noted), ("Runtime.exceptionThrown", self.threw), ("Runtime.consoleAPICalled", self.logged),
                               ("Log.entryAdded", self.entry_came), ("Network.responseReceived", self.response_came),
                               ("Target.attachedToTarget", self.frame_came), ("Target.receivedMessageFromTarget", self.frame_said)):
            self.tab.session.on(event, handler)
        self.frame = self.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
        for method, params in (("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}), ("Page.enable", {}), ("Runtime.enable", {}), ("Log.enable", {}),
                               ("Network.enable", {}), ("Page.setDownloadBehavior", {"behavior": "deny"}),
                               ("Runtime.addBinding", {"name": NOTED}), ("Target.setAutoAttach", IN_EVERY_FRAME),
                               ("Page.addScriptToEvaluateOnNewDocument", {"source": site_measures.BEFORE_THE_PAGE})):
            self.send(method, params)

    def frame_came(self, event: dict, way: tuple = ()) -> None:
        way = (*way, event["sessionId"])
        for method, params in (("Page.enable", {}), ("Page.addScriptToEvaluateOnNewDocument", {"source": site_measures.WITHOUT_CALLS}),
                               ("Target.setAutoAttach", IN_EVERY_FRAME), ("Runtime.runIfWaitingForDebugger", {})):
            self.tell_a_frame(way, method, params)

    def frame_said(self, event: dict, way: tuple = ()) -> None:
        said, way = json.loads(event["message"]), (*way, event["sessionId"])
        if said.get("method") == "Target.attachedToTarget":
            self.frame_came(said["params"], way)
        elif said.get("method") == "Target.receivedMessageFromTarget":
            self.frame_said(said["params"], way)

    def tell_a_frame(self, way: tuple, method: str, params: dict) -> None:
        for session in reversed(way):
            message = json.dumps({"id": next(self.message_numbers), "method": method, "params": params})
            method, params = "Target.sendMessageToTarget", {"sessionId": session, "message": message}
        self.answer(method, params)

    def stop(self, event: dict, reason: str) -> None:
        self.answer("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": reason})

    def request_came(self, event: dict) -> None:
        url, method = event["request"]["url"], event["request"]["method"].upper()
        leaves_the_page = event.get("resourceType") == "Document" and event.get("frameId") == self.frame
        self.pages += leaves_the_page and "responseStatusCode" not in event
        if "responseStatusCode" in event or "responseErrorReason" in event:
            self.landed(event, url)
        elif self.tab.is_refused(url):
            self.has_stopped_something = True
            self.heard.refused.append(url)
            self.stop(event, "BlockedByClient")
        elif method not in site_gate.READING_METHODS:
            self.has_stopped_something = True
            self.heard.sends_stopped.append(url)
            self.stop(event, "Aborted" if leaves_the_page else "BlockedByClient")
        elif self.is_trying and address_acts(url) and (leaves_the_page or event.get("resourceType") in ("XHR", "Fetch")):
            self.has_stopped_something = True
            self.heard.risky_stopped.append(url)
            self.stop(event, "Aborted" if leaves_the_page else "BlockedByClient")
        elif self.is_trying and leaves_the_page and not same_site(url, self.page):
            self.heard.outside.append(url)
            self.stop(event, "Aborted")
        else:
            self.heard.requests += 1
            looks_at_the_answer = {"interceptResponse": True} if self.is_trying and leaves_the_page else {}
            self.answer("Fetch.continueRequest", {"requestId": event["requestId"], **looks_at_the_answer})

    def landed(self, event: dict, url: str) -> None:
        status = int(event.get("responseStatusCode") or 0)
        kind = self.tab.gate.kind_of_refusal(event["request"]["method"].upper(), url)
        if kind and kind != site_gate.NO_ANSWER:
            self.heard.refused.append(url)
            self.stop(event, "Aborted")
            return
        status = 0 if kind else status
        if status in REDIRECTS and any(header["name"].lower() == "location" for header in event.get("responseHeaders") or []):
            self.answer("Fetch.continueRequest", {"requestId": event["requestId"]})
            return
        self.heard.landings.append((url, status))
        self.stop(event, "Aborted")

    def dialog_came(self, event: dict) -> None:
        self.heard.dialogs += 1
        self.answer("Page.handleJavaScriptDialog", {"accept": event.get("type") == "beforeunload"})

    def window_came(self, event: dict) -> None:
        self.pages += 1
        self.heard.real_windows += 1

    def noted(self, event: dict) -> None:
        if event.get("name") == NOTED:
            self.heard.windows += event.get("payload") == "window"
            self.heard.prints += event.get("payload") == "print"
            if event.get("payload") == "stopped":
                self.has_stopped_something = True
                self.heard.sends_stopped.append("a live connection")

    def complain(self, words) -> None:
        if self.is_checking_a_link:
            return
        has_stopped = self.has_stopped_something or self.stops_since(self.stops_before_opening)
        kept = self.console_after_a_stop if has_stopped else self.console
        if (said := plain(words, 160)) and said not in kept:
            kept.append(said)

    def stops_since(self, count: int) -> list:
        return [stop for stop in self.tab.gate.stopped[count:] if stop.kind != site_gate.NO_ANSWER]

    def hear_the_gate(self) -> None:
        self.wait(LOOK_AGAIN_MS)
        for stop in self.stops_since(self.stops_before_trying):
            is_sending = stop.kind in (site_gate.SENDS, site_gate.LIVE)
            (self.heard.sends_stopped if is_sending else self.heard.refused).append(stop.url)

    def threw(self, event: dict) -> None:
        details = event["exceptionDetails"]
        said = str((details.get("exception") or {}).get("description") or details.get("text") or "an error")
        self.complain(said.splitlines()[0])

    def logged(self, event: dict) -> None:
        if event.get("type") == "error":
            self.complain(" ".join(str(part.get("value") or part.get("description") or "") for part in event.get("args", [])))

    def entry_came(self, event: dict) -> None:
        entry = event["entry"]
        address = str(entry.get("url") or "")
        if entry.get("level") == "error" and not urllib.parse.urlsplit(address).path.endswith("/favicon.ico"):
            self.complain(f"{entry.get('text', '')} {address}")

    def response_came(self, event: dict) -> None:
        if event.get("type") == "Document" and event.get("frameId") == self.frame and not self.is_trying:
            self.status, self.page = int(event["response"]["status"]), event["response"]["url"]

    def open(self) -> None:
        self.is_trying = self.has_stopped_something = self.is_dirty = False
        self.stops_before_opening = len(self.tab.gate.stopped)
        found = self.send("Page.navigate", {"url": self.url})
        if found.get("errorText"):
            raise TabFailed(f"the page did not open ({self.why_not_opened(found['errorText'])})")
        ends = time.monotonic() + LOAD_SECONDS
        while self.of_the_page("document.readyState") != "complete" and time.monotonic() < ends:
            self.wait(LOOK_AGAIN_MS)
        if self.of_the_page("location.href").startswith(ERROR_PAGE):
            raise TabFailed(f"the page did not open ({self.why_not_opened('no answer')})")
        self.world = self.send("Page.createIsolatedWorld", {"frameId": self.frame, "worldName": WORLD})["executionContextId"]
        self.send("Runtime.evaluate", {"expression": site_measures.IN_THE_PAGE, "contextId": self.world, "returnByValue": True})
        self.wait(SETTLE_MS)
        self.is_trying = True

    def why_not_opened(self, otherwise: str) -> str:
        self.refuse_past_a_limit()
        of_this_page = [stop.why for stop in self.tab.gate.stopped[self.stops_before_opening:] if same_site(stop.url, self.page)]
        return plain(of_this_page[-1] if of_this_page else otherwise, 200)

    def of_the_page(self, expression: str) -> str:
        return str(self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True}).get("result", {}).get("value"))

    def resize(self, size: str, is_a_phone: bool = False) -> None:
        width, height = SIZES[size]
        self.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": is_a_phone})

    def look(self, size: str) -> None:
        self.resize(size, is_a_phone=size == PHONE)
        self.open()
        if self.status >= ERROR_STATUS:
            raise TabFailed(f"the site answered with error {self.status}")
        if self.is_bot_check():
            raise TabFailed("the site shows a check for a human, which I don't get around")
        self.looks[size] = self.run("measureLooks", SIZES[size][0], size == PHONE)
        shot = self.send("Page.captureScreenshot", {"format": "jpeg", "quality": PICTURE_QUALITY})
        self.pictures.append(shot["data"])

    def click(self, point: list) -> None:
        for kind in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", {"type": kind, "x": point[0], "y": point[1], "button": "left", "clickCount": 1})

    def judged(self, act) -> tuple[str, str]:
        self.heard, before = Heard(), len(self.console)
        self.stops_before_trying = len(self.tab.gate.stopped)
        self.run("getReady")
        act()
        seen = {}
        for _ in range(REACT_LOOKS):
            self.wait(LOOK_AGAIN_MS)
            seen = self.run("reaction")
            if seen["changed"] or seen["submitted"] or self.heard.reacted():
                break
        self.hear_the_gate()
        self.is_dirty = self.is_dirty or seen["changed"] or seen["moved"] or seen["submitted"] or self.heard.reacted() or self.heard.requests > 0
        return self.verdict(seen, self.console[before:])

    def verdict(self, seen: dict, errors: list) -> tuple[str, str]:
        heard = self.heard
        if seen["submitted"] or heard.sends_stopped:
            return NOT_TRIED, "pressing it wanted to send something to the site, so I stopped that and can't say whether it works"
        if heard.risky_stopped or heard.refused:
            return NOT_TRIED, "it asks for an address I don't open, such as one that signs in, pays or changes something"
        if heard.landings:
            status = heard.landings[-1][1]
            return (WORKS, "") if 0 < status < ERROR_STATUS else (BROKEN, landing_words(status))
        if heard.outside:
            return UNCLEAR, "it leads off the site, which I did not follow"
        if heard.real_windows:
            return UNCLEAR, "it opens a new window, which I did not follow"
        if seen["changed"] or heard.reacted():
            return WORKS, ""
        if errors:
            return BROKEN, f'only an error came: "{errors[0]}"'
        if heard.requests:
            return UNCLEAR, "it asked the site for something, but nothing visible changed"
        if seen["moved"]:
            return UNCLEAR, "only a part of the page that also moves by itself changed"
        return BROKEN, NOTHING_HAPPENED

    def try_control(self, control: dict) -> tuple[str, str]:
        now = self.run("describe", control["path"])
        if now is None or (now["name"], now["tag"]) != (control["name"], control["tag"]):
            return NOT_TRIED, "the page had changed when I came to it"
        if refused := why_not_tried(now, self.page):
            return NOT_TRIED, refused
        if is_web_link(now):
            return self.try_link(now)
        point = self.run("pointOf", now["path"])
        if point is None:
            return BROKEN, "something else covers it, so it can't be pressed"
        if now["tag"] == "select":
            return self.try_choice(now)
        if is_text_field(now):
            return self.try_field(now, point)
        return self.try_press(now, point)

    def try_press(self, control: dict, point: list) -> tuple[str, str]:
        if control["type"] == "radio" and control["chosen"]:
            return UNCLEAR, "it was already chosen"
        ticked = self.run("holds", control["path"])["checked"]
        found, why = self.judged(lambda: self.click(point))
        if found == BROKEN and why == NOTHING_HAPPENED and control["chosen"]:
            return UNCLEAR, "nothing happened, but it was already chosen"
        now = self.run("holds", control["path"])
        if found == WORKS and control["type"] in TICKED and now is not None and now["checked"] == ticked:
            return BROKEN, "it does not switch"
        return found, why

    def try_field(self, control: dict, point: list) -> tuple[str, str]:
        before = self.run("holds", control["path"])["value"]

        def write():
            self.click(point)
            self.send("Input.insertText", {"text": MADE_UP.get(control["type"], MADE_UP_WORDS)})

        self.judged(write)
        now = self.run("holds", control["path"])
        return (WORKS, "") if now is None or now["value"] != before else (BROKEN, "it does not take typing")

    def try_choice(self, control: dict) -> tuple[str, str]:
        if control["option"] < 0:
            return BROKEN, "it has nothing to choose from"
        kept = []
        self.judged(lambda: kept.append(self.run("choose", control["path"])))
        return (WORKS, "") if kept == [True] else (BROKEN, "the choice does not stay")

    def try_link(self, control: dict) -> tuple[str, str]:
        address, _, fragment = control["href"].partition("#")
        if address == self.page.partition("#")[0]:
            if fragment and not self.run("hasTarget", urllib.parse.unquote(fragment)):
                return BROKEN, "it points to a place that is not on the page"
            return WORKS, ""
        if address not in self.links_checked:
            if len(self.links_checked) >= MOST_LINKS:
                return NOT_TRIED, f"I check at most {MOST_LINKS} links"
            self.links_checked[address] = self.asked_for_the_link(address)
        return self.links_checked[address]

    def asked_for_the_link(self, address: str) -> tuple[str, str]:
        self.heard, self.is_checking_a_link = Heard(), True
        try:
            self.send("Runtime.evaluate", {"expression": f"location.assign({json.dumps(address)})", "contextId": self.world})
            for _ in range(LINK_LOOKS):
                if self.heard.landings or self.heard.outside or self.heard.risky_stopped or self.heard.refused:
                    break
                self.wait(LOOK_AGAIN_MS)
            self.send("Page.stopLoading")
        finally:
            self.is_checking_a_link = False
        if self.heard.landings:
            status = self.heard.landings[-1][1]
            return (WORKS, "") if 0 < status < ERROR_STATUS else (BROKEN, landing_words(status))
        if self.heard.outside:
            return NOT_TRIED, "it leads off the site"
        if self.heard.risky_stopped or self.heard.refused:
            return NOT_TRIED, "it sends on to an address I don't open"
        return BROKEN, "no answer came"

    def start_again(self, first: str = "") -> bool:
        if self.is_dirty or first:
            self.open()
        if not first:
            return True
        opener = self.run("describe", first)
        if opener is None or why_not_tried(opener, self.page) or not (point := self.run("pointOf", first)):
            return False
        return self.judged(lambda: self.click(point))[0] == WORKS

    def try_page(self, size: str, known: set) -> None:
        listed = self.run("controls")
        if listed["leftOut"]:
            self.notes.append(f"{listed['leftOut']} more controls at {size} size were not listed")
        waiting = [(control, "") for control in listed["listed"] if control["shown"] and key_of(control) not in known]
        known |= {key_of(control) for control, _ in waiting}
        worked, silent = [], []
        while waiting:
            control, opener = waiting.pop(0)
            found, why = self.outcome(control, opener)
            if why == NOTHING_HAPPENED and not opener:
                silent.append(control)
                continue
            self.keep(control, size, found, why)
            if found == WORKS and not is_text_field(control) and not is_web_link(control):
                worked.append(control["path"])
                if not opener:
                    waiting += self.newly_shown(control["path"], known)
        for control in silent:
            self.keep(control, size, *self.after_another(control, worked))
        hidden = [control for control in listed["listed"] if not control["shown"] and key_of(control) not in known]
        if size == PHONE and hidden:
            self.notes.append(f"{len(hidden)} controls were never shown, so they were not tried")

    def outcome(self, control: dict, opener: str) -> tuple[str, str]:
        if refused := why_not_tried(control, self.page):
            return NOT_TRIED, refused
        if sum(tried.result != NOT_TRIED for tried in self.tried) >= MOST_CONTROLS:
            return NOT_TRIED, f"I try at most {MOST_CONTROLS} controls"
        if self.is_out_of_time():
            return NOT_TRIED, OUT_OF_TIME
        if not self.start_again(opener):
            return NOT_TRIED, "it could not be brought back on the screen"
        try:
            return self.try_control(control)
        except TabFailed as failed:
            if self.watchdog.closed_because:
                self.keep(control, "", BROKEN, f"{self.watchdog.closed_because} after it was tried")
            raise failed

    def newly_shown(self, opener: str, known: set) -> list:
        found = [(control, opener) for control in self.run("controls")["listed"] if control["shown"] and key_of(control) not in known]
        known |= {key_of(control) for control, _ in found}
        return found

    def after_another(self, control: dict, worked: list) -> tuple[str, str]:
        for first in worked[:MOST_FIRST_PRESSES]:
            if self.is_out_of_time():
                break
            if self.start_again(first):
                found, why = self.try_control(control)
                if found == WORKS:
                    return found, why
        self.is_dirty = True
        return BROKEN, NOTHING_HAPPENED

    def keep(self, control: dict, size: str, found: str, why: str) -> None:
        kind = {"a": "link", "select": "list", "textarea": "field", "summary": "fold-out"}.get(control["tag"], "button")
        if control["tag"] == "input" and control["type"] not in BUTTON_TYPES:
            kind = control["type"] if control["type"] in TICKED else "field"
        name = plain(control["name"]) or "no name"
        self.tried.append(Tried(f'{kind} "{name}"', size, expected_of(control), found, why))

    def check_forms(self) -> None:
        for form in self.run("formChecks"):
            name = f'form "{plain(form["name"]) or "no name"}"'
            if not form["fields"]:
                continue
            if form["own"]:
                self.tried.append(Tried(name, DESKTOP, "it refuses wrong input", NOT_TRIED, "its checks only run when it is sent, which I don't do"))
                continue
            if form["needed"]:
                self.tried.append(Tried(name, DESKTOP, "it refuses to go out empty", WORKS if form["refusesEmpty"] else BROKEN,
                                        "" if form["refusesEmpty"] else "an empty form is let through"))
            else:
                self.tried.append(Tried(name, DESKTOP, "it refuses to go out empty", UNCLEAR,
                                        "no field is marked as needed; its own code may still check when it is sent, which I don't do"))
            if form["addresses"]:
                self.tried.append(Tried(name, DESKTOP, "it refuses a wrong email address", WORKS if form["refusesWrong"] else BROKEN,
                                        "" if form["refusesWrong"] else "a wrong email address is let through"))

    def grade(self) -> dict:
        problem = ""
        with self.watchdog:
            try:
                self.listen()
                for size in SIZES:
                    self.look(size)
                known: set = set()
                for size in SIZES:
                    self.resize(size)
                    self.open()
                    if size == DESKTOP:
                        self.check_forms()
                    self.try_page(size, known)
            except TabFailed as failed:
                problem = str(failed)
        return self.report(problem)

    def report(self, problem: str) -> dict:
        errors = self.console[:MOST_ERRORS]
        works, works_why = works_score(self.tried, sum(not any(error in one.why for one in self.tried) for error in self.console))
        looks, looks_why = looks_score(self.looks)
        return {"page": plain(self.page, 200), "problem": problem, "looks": looks, "looks why": looks_why, "measures": self.looks,
                "works": works, "works why": works_why, "tried": self.tried, "console errors": errors,
                "errors after a stop": len(self.console_after_a_stop), "notes": self.notes, "pictures": self.pictures}


def key_of(control: dict) -> tuple:
    return control["path"], control["name"]


def landing_words(status: int) -> str:
    return f"the page it leads to answers with error {status}" if status else "the page it leads to does not answer"


def out_of_ten(share: float, has_findings: bool) -> int:
    return min(round(10 * share), 9 if has_findings else 10)


def works_score(tried: list, errors: int) -> tuple[int | None, str]:
    good, bad = (sum(one.result == kind for one in tried) for kind in (WORKS, BROKEN))
    if not good + bad:
        return None, "nothing on the page could be tried"
    return out_of_ten(good / (good + bad + errors), bool(bad + errors)), f"{good} of {good + bad} tried things worked, {errors} other console errors"


def share_failed(check: dict) -> float:
    return check["count"] / check["checked"] if check["checked"] else 0.0


def looks_score(looks: dict) -> tuple[int | None, str]:
    if not any(measured["texts"] for measured in looks.values()):
        return None, "no text was shown, so there was nothing to measure"
    share, wrong = 1.0, []
    for name, weight in WEIGHTS.items():
        worst = max(share_failed(measured["checks"][name]) for measured in looks.values())
        share *= 1 - weight * min(1.0, worst)
        if worst:
            wrong.append(name)
    return out_of_ten(share, bool(wrong)), f"problems with {', '.join(wrong)}" if wrong else "every check was clean"


def score_line(title: str, score: int | None, why: str) -> str:
    return f"{title}: {'no score' if score is None else f'{score} out of 10'} ({why})"


def look_lines(measures: dict) -> list[str]:
    lines = []
    for size, measured in measures.items():
        width, height = SIZES[size]
        lines.append(f"  At {size} size ({width} by {height}):")
        for name, check in measured["checks"].items():
            if name == "tap size" and size == DESKTOP:
                continue
            left_out = f", {check['skipped']} not judged (over a picture or a gradient)" if check["skipped"] else ""
            examples = "; ".join(f'"{plain(found["name"], 40) or "no name"}": {plain(found["why"], 80)}' for found in check["failed"])
            lines.append(f"    {name}: {check['count']} of {check['checked']} wrong{left_out}" + (f". {examples}" if examples else ""))
        if measured["leftOut"]:
            lines.append(f"    {measured['leftOut']} parts of the page were left out: it is too long")
    return lines


def tried_lines(tried: list, result: str, title: str) -> list[str]:
    chosen = [one for one in tried if one.result == result]
    if not chosen:
        return []
    lines = [f"  {title} ({len(chosen)}):"]
    for one in chosen[:MOST_LISTED]:
        what = f"expected: {one.expected}. Happened: {one.why or 'just that'}" if result != NOT_TRIED else one.why
        lines.append(f"    {one.name}: {what}.")
    if len(chosen) > MOST_LISTED:
        lines.append(f"    and {len(chosen) - MOST_LISTED} more.")
    return lines


def report_text(report: dict) -> str:
    lines = [f"Website check of {report['page']} (this one page only, without any sign-in)."]
    if report["problem"]:
        lines.append(f"The check stopped early: {report['problem']}. What follows is only what was measured before that.")
    lines += [score_line("LOOKS, measured by code", report["looks"], report["looks why"]),
              score_line("WORKS, measured by trying", report["works"], report["works why"])]
    lines += ["", "How it looks:", *look_lines(report["measures"]), "", "What works:"]
    for result, title in ((BROKEN, "Broken"), (WORKS, "Worked"), (UNCLEAR, "Not clear, not counted"), (NOT_TRIED, "Not tried, not counted")):
        lines += tried_lines(report["tried"], result, title)
    lines += [f'  Console error: "{error}".' for error in report["console errors"]]
    if report["errors after a stop"]:
        lines.append(f"  {report['errors after a stop']} console errors came after I had stopped a request, so they are not counted.")
    lines += [f"  Note: {note}." for note in report["notes"]]
    return "\n".join(lines)
