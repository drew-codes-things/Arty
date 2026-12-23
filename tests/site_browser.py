import base64
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "desktop" / "server"))

from process import cdp  # noqa: E402

ORIGIN = "http://site.invalid"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".json": "application/json",
                 ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                 ".webp": "image/webp", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8", ".woff2": "font/woff2"}
BROWSER_NAMES = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "microsoft-edge-stable", "microsoft-edge")
WINDOWS_BROWSERS = (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe")
BROWSER_ARGUMENTS = (
    "--headless=new", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--disable-sync",
    "--disable-extensions", "--disable-gpu", "--mute-audio", "--disable-background-networking", "--disable-component-update",
    "--password-store=basic", "--proxy-server=http://127.0.0.1:9", "--host-resolver-rules=MAP * ~NOTFOUND",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp", "--block-new-web-contents", "--hide-scrollbars")
START_SECONDS = 30
PAGE_SECONDS = 8
STEP_SECONDS = 60
LOOK_SECONDS = 1
WATCH_SECONDS = 0.2
SETTLE_SECONDS = 0.15
LOAD_LOOKS, LOAD_LOOK_SECONDS = 160, 0.05
SLOW_SECONDS = 2
STOP_SIGNALS = tuple(getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name))
KILLED_BY = 128
MOST_DIALOGS = 200
MEGABYTE = 1024 * 1024
MOST_MEMORY, MOST_DISK = 1536 * MEGABYTE, 512 * MEGABYTE
BEFORE_ANY_SCRIPT = """
(() => {
  const [later, Later, clock] = [window.setTimeout.bind(window), Promise, performance.now.bind(performance)];
  Object.defineProperty(window, '__wait', {value: milliseconds => new Later(done => later(done, milliseconds))});
  Object.defineProperty(window, '__age', {value: () => clock()});
  for (const type of ['pointerdown', 'keydown', 'input', 'change']) addEventListener(type, () => {
    const log = window.__log;
    if (log && log.waiting) Object.assign(log, {acted: log.events.length, actedAt: clock(), waiting: false});
  }, true);
  for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'WebSocket', 'WebTransport', 'EventSource']) {
    try { delete window[name]; } catch (error) { window[name] = undefined; }
  }
  const seen = window.__listens = new WeakSet();
  const add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, ...rest) {
    if (this instanceof Element && /^(click|mousedown|mouseup|pointerdown|pointerup|touchend)$/.test(type)) seen.add(this);
    return add.call(this, type, ...rest);
  };
  window.__effects = [];
  window.print = () => window.__effects.push('print');
  if (navigator.clipboard) {
    navigator.clipboard.writeText = navigator.clipboard.write = async () => { window.__effects.push('copy'); };
  }
  const run = document.execCommand.bind(document);
  document.execCommand = (command, ...rest) => {
    if (command === 'copy') window.__effects.push('copy');
    return run(command, ...rest);
  };
  addEventListener('submit', () => window.__effects.push('submit'), true);
  window.__quiet = new Set();
  const noting = (kind, owner, names) => {
    for (const name of names) {
      const real = owner && owner.prototype[name];
      if (real) owner.prototype[name] = function (...rest) { window.__quiet.add(kind); return real.apply(this, rest); };
    }
  };
  noting('focus', window.HTMLElement, ['focus']);
  noting('sound', window.HTMLMediaElement, ['play', 'pause']);
  noting('sound', window.AudioScheduledSourceNode, ['start']);
  noting('sound', window.AudioBufferSourceNode, ['start']);
  noting('sound', window.SpeechSynthesis, ['speak']);
  noting('animation', window.Element, ['animate']);
  noting('animation', window.Animation, ['play', 'pause', 'reverse', 'cancel']);
})();
"""


class NoBrowser(RuntimeError):
    pass


class PageHung(RuntimeError):
    pass


class HarnessTrouble(RuntimeError):
    pass


class OutOfTime(HarnessTrouble):
    pass


def find_browser(environ=None) -> str:
    environ = os.environ if environ is None else environ
    if environ.get("ARTY_BROWSER"):
        return environ["ARTY_BROWSER"]
    if sys.platform == "win32":
        bases = [environ.get(name) for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        found = [os.path.join(base, relative) for relative in WINDOWS_BROWSERS for base in bases if base]
        return next((path for path in found if os.path.isfile(path)), "")
    return next((found for found in map(shutil.which, BROWSER_NAMES) if found), "")


def leave_no_core_dumps(platform: str = sys.platform) -> None:
    if platform == "win32":
        return
    import resource

    _, most = resource.getrlimit(resource.RLIMIT_CORE)
    resource.setrlimit(resource.RLIMIT_CORE, (0, most))


def browser_environment(profile: str, environ=None, platform: str = sys.platform) -> dict:
    environ = dict(os.environ if environ is None else environ)
    environ.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR"), profile))
    if platform == "win32":
        environ.pop("USERPROFILE", None)
    else:
        environ["HOME"] = profile
    return environ


def stop_tree(process: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(START_SECONDS)


def tree_memory(root: int) -> int:
    parents, used = {}, {}
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            fields = dict(line.split(":", 1) for line in status.read_text().splitlines() if ":" in line)
        except OSError:
            continue
        pid = int(status.parent.name)
        parents[pid] = int(fields["PPid"])
        used[pid] = sum(int(fields.get(kind, "0").split()[0]) * 1024 for kind in ("RssAnon", "RssShmem"))
    family = {root}
    while more := {pid for pid, parent in parents.items() if parent in family} - family:
        family |= more
    return sum(used.get(pid, 0) for pid in family)


def folder_size(folder: str) -> int:
    total = 0
    for place, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(place, name)).st_size
            except OSError:
                continue
    return total


class Browser:
    def __init__(self, files: dict, seconds: float, binary: str = ""):
        self.files = files
        self.seconds = seconds
        self.binary = binary or find_browser()
        self.errors: list = []
        self.outside: list = []
        self.missing: list = []
        self.effects: list = []
        self.stopped_by: RuntimeError | None = None
        self.finished = threading.Event()
        self.profile = ""
        self.process = None
        self.connection = None
        self.session = ""
        self.asked_for: dict = {}
        self.seconds_late = 0.0
        self.late: dict = {}
        self.late_since_opening = False
        self.errors_while_late: list = []
        self.earlier_handlers: dict = {}
        self.stop_signal = 0
        self.must_not_be_interrupted = True

    def __enter__(self):
        if not self.binary:
            raise NoBrowser("no Chrome, Chromium or Edge is installed here, so websites cannot be graded")
        self._heed_stop_signals()
        self.profile = tempfile.mkdtemp(prefix="arty-site-")
        self.watchdog = threading.Thread(target=self._watch, daemon=True)
        try:
            self._start()
        except BaseException:
            self.__exit__()
            raise
        return self

    def _start(self) -> None:
        leave_no_core_dumps()
        self.process = subprocess.Popen([self.binary, f"--user-data-dir={self.profile}", *BROWSER_ARGUMENTS, "about:blank"],
                                        env=browser_environment(self.profile), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        start_new_session=sys.platform != "win32")
        self.must_not_be_interrupted = False
        self._leave_if_told()
        port, path = self._debugging_address()
        self.connection = cdp.Connection(cdp.WebSocketTransport.connect(port, path))
        target = self.connection.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        self.session = self.connection.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        for method, handler in (("Fetch.requestPaused", self._asked_for_a_file), ("Runtime.exceptionThrown", self._thrown),
                                ("Runtime.consoleAPICalled", self._logged), ("Page.javascriptDialogOpening", self._asked),
                                ("Page.windowOpen", self._opened), ("Page.downloadWillBegin", self._downloading),
                                ("Inspector.targetCrashed", self._crashed)):
            self.connection.subscribe(method, handler)
        for method, params in (("Page.enable", {}), ("Runtime.enable", {}), ("Inspector.enable", {}), ("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}),
                               ("Page.addScriptToEvaluateOnNewDocument", {"source": BEFORE_ANY_SCRIPT})):
            self.call(method, params)
        self.connection.call("Browser.setDownloadBehavior", {"behavior": "deny"})
        self.watchdog.start()

    def _debugging_address(self) -> tuple[str, str]:
        written = Path(self.profile) / "DevToolsActivePort"
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            if written.is_file() and len(lines := written.read_text().split()) == 2:
                return lines[0], lines[1]
            if self.process.poll() is not None:
                break
            time.sleep(0.05)
        raise NoBrowser(f"the browser at {self.binary} did not start headless")

    def _heed_stop_signals(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        for number in STOP_SIGNALS:
            if signal.getsignal(number) is not signal.SIG_IGN:
                self.earlier_handlers[number] = signal.signal(number, self._told_to_stop) or signal.SIG_DFL

    def _told_to_stop(self, number: int, frame) -> None:
        self.stop_signal = self.stop_signal or number
        if not self.must_not_be_interrupted:
            self.must_not_be_interrupted = True
            self._leave_if_told()

    def _leave_if_told(self) -> None:
        if self.stop_signal:
            raise SystemExit(KILLED_BY + self.stop_signal)

    def __exit__(self, *exception):
        self.must_not_be_interrupted = True
        try:
            self._close()
        finally:
            for number, handler in self.earlier_handlers.items():
                signal.signal(number, handler)
        self._leave_if_told()

    def _close(self) -> None:
        self.finished.set()
        if self.connection is not None:
            try:
                self.connection.send("Browser.close")
                self.process.wait(5)
            except (cdp.CdpError, OSError, subprocess.TimeoutExpired):
                pass
            self.connection.close()
        if self.process is not None:
            stop_tree(self.process)
        for _ in range(50):
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                return
            time.sleep(0.1)

    def _watch(self) -> None:
        ends = time.monotonic() + self.seconds
        while not self.finished.wait(WATCH_SECONDS):
            if time.monotonic() >= ends:
                self._stop(OutOfTime(f"grading took longer than the {self.seconds:g} seconds allowed (--seconds)"))
            elif tree_memory(self.process.pid) > MOST_MEMORY:
                self._stop(PageHung(f"the page used more than {MOST_MEMORY // MEGABYTE} MB of memory"))
            elif folder_size(self.profile) > MOST_DISK:
                self._stop(PageHung(f"the page used more than {MOST_DISK // MEGABYTE} MB of disk"))

    def _stop(self, reason: RuntimeError) -> None:
        self.finished.set()
        self.stopped_by = self.stopped_by or reason
        stop_tree(self.process)

    def _crashed(self, params: dict, session: str) -> None:
        self._stop(PageHung("the page crashed"))

    def page_seconds(self) -> float:
        processes = self.connection.call("SystemInfo.getProcessInfo", timeout=STEP_SECONDS)["processInfo"]
        return sum(process["cpuTime"] for process in processes if process["type"] == "renderer")

    def call(self, method: str, params: dict | None = None, by_page: bool = True) -> dict:
        try:
            return self._waited_for(self.connection.send(method, params, self.session), method, by_page)
        except (cdp.CdpError, OSError) as error:
            if self.stopped_by:
                raise self.stopped_by from None
            if self.connection.closed:
                raise HarnessTrouble("the browser closed by itself") from None
            if isinstance(error, OSError):
                raise HarnessTrouble(f"the browser cannot be reached ({type(error).__name__})") from None
            raise

    def _waited_for(self, call_id: int, method: str, by_page: bool) -> dict:
        ends, spent_before, asked_before = time.monotonic() + STEP_SECONDS, None, len(self.effects)
        while True:
            try:
                return self.connection.answer(call_id, method, LOOK_SECONDS)
            except cdp.CdpError as error:
                if "in time" not in str(error):
                    raise
            spent = self.page_seconds()
            spent_before = spent if spent_before is None else spent_before
            if by_page and (spent - spent_before >= PAGE_SECONDS or self.effects[asked_before:].count("dialog") >= MOST_DIALOGS):
                self._stop(PageHung("the page stopped answering, so the browser was closed"))
                raise self.stopped_by
            if time.monotonic() >= ends:
                self._stop(HarnessTrouble(f"the browser took longer than {STEP_SECONDS} seconds over {method}, and not because of the page"))
                raise self.stopped_by

    def _asked_for_a_file(self, params: dict, session: str) -> None:
        self.asked_for[params["requestId"]] = time.monotonic()
        self._answer(params, session)

    def _answered(self, params: dict) -> None:
        waited = time.monotonic() - self.asked_for.pop(params["requestId"], time.monotonic())
        self.seconds_late += waited
        if waited >= SLOW_SECONDS:
            name = urllib.parse.urlsplit(params["request"]["url"]).path.lstrip("/") or "index.html"
            self.late[name] = max(waited, self.late.get(name, 0))
            self.late_since_opening = True

    def is_waiting_for_a_file(self) -> bool:
        return bool(self.asked_for)

    def lateness(self) -> float:
        return self.seconds_late + sum(time.monotonic() - asked for asked in list(self.asked_for.values()))

    def _answer(self, params: dict, session: str) -> None:
        url, request = params["request"]["url"], {"requestId": params["requestId"]}
        parts = urllib.parse.urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}" != ORIGIN:
            self.outside.append(url)
            self.connection.send("Fetch.failRequest", {**request, "errorReason": "BlockedByClient"}, session)
            self._answered(params)
            return
        name = urllib.parse.unquote(parts.path).lstrip("/") or "index.html"
        body = self.files.get(name)
        if body is None and name != "favicon.ico":
            self.missing.append(name)
        headers = [{"name": "Content-Type", "value": CONTENT_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")}]
        self.connection.send("Fetch.fulfillRequest", {**request, "responseCode": 404 if body is None else 200, "responseHeaders": headers,
                                                      "body": base64.b64encode(body or b"").decode("ascii")}, session)
        self._answered(params)

    def _complained(self, words: str) -> None:
        (self.errors_while_late if self.late_since_opening else self.errors).append(words[:200])

    def _thrown(self, params: dict, session: str) -> None:
        details = params["exceptionDetails"]
        self._complained(str((details.get("exception") or {}).get("description") or details.get("text")))

    def _logged(self, params: dict, session: str) -> None:
        if params.get("type") == "error":
            self._complained(" ".join(str(part.get("value") or part.get("description") or "") for part in params["args"]))

    def _asked(self, params: dict, session: str) -> None:
        self.effects.append("dialog")
        self.connection.send("Page.handleJavaScriptDialog", {"accept": True, "promptText": "made up"}, session)

    def _opened(self, params: dict, session: str) -> None:
        self.effects.append("opens a window")

    def _downloading(self, params: dict, session: str) -> None:
        self.effects.append("download")

    def resize(self, width: int, height: int) -> None:
        self._own_call("Emulation.setDeviceMetricsOverride",
                       {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": width < 600})

    def open(self, name: str) -> None:
        self.call("Page.navigate", {"url": "about:blank"})
        self.call("Storage.clearDataForOrigin", {"origin": ORIGIN, "storageTypes": "all"}, by_page=False)
        self.late_since_opening = False
        self.call("Page.navigate", {"url": f"{ORIGIN}/{urllib.parse.quote(name)}"})
        looks, ends = 0, time.monotonic() + STEP_SECONDS
        while looks < LOAD_LOOKS:
            if self.is_waiting_for_a_file():
                if time.monotonic() >= ends:
                    raise HarnessTrouble(f"the page was not given its files within {STEP_SECONDS} seconds")
            elif self.run("location.href !== 'about:blank' && document.readyState === 'complete'"):
                self.wait(SETTLE_SECONDS)
                if not self.is_waiting_for_a_file():
                    return
            else:
                looks += 1
            self.wait(LOAD_LOOK_SECONDS)
        raise PageHung("the page never finished loading")

    def wait(self, seconds: float) -> None:
        milliseconds = round(seconds * 1000)
        self.run_page_code(f"window.__wait ? __wait({milliseconds}) : new Promise(done => setTimeout(done, {milliseconds}))")

    def run(self, script: str):
        self._wait_for_the_page()
        return self._evaluate(script, by_page=False)

    def run_page_code(self, script: str):
        return self._evaluate(script, by_page=True)

    def _wait_for_the_page(self) -> None:
        self._evaluate("0", by_page=True)

    def _own_call(self, method: str, params: dict) -> dict:
        self._wait_for_the_page()
        return self.call(method, params, by_page=False)

    def _evaluate(self, script: str, by_page: bool):
        asked = {"expression": script, "returnByValue": True, "awaitPromise": True}
        try:
            answer = self.call("Runtime.evaluate", {**asked, "userGesture": True}, by_page)
        except cdp.CdpError:
            time.sleep(SETTLE_SECONDS)
            answer = self.call("Runtime.evaluate", asked, by_page)
        return answer.get("result", {}).get("value")

    def click(self, x: float, y: float) -> None:
        for kind in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})

    def key(self, key: str, code: int) -> None:
        for kind in ("keyDown", "keyUp"):
            self.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": key, "windowsVirtualKeyCode": code})

    def type(self, text: str) -> None:
        self.call("Input.insertText", {"text": text})

    def screenshot(self) -> str:
        return self._own_call("Page.captureScreenshot", {"format": "png"})["data"]
