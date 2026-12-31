import hmac
import logging
import os
import secrets
import sys
import threading
import urllib.parse
import zoneinfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import engine_extras
import engine_trial
import home_engine
import machine_look
import online_models
import secret_scrub
import settings_file
import setup_pages
import setup_parts
import setup_settings
import setup_state
import web_host

HOST_SETTING, PORT_SETTING, PUBLIC_PORT_SETTING = "ARTY_SETUP_HOST", "BRAIN_PORT", "ARTY_PUBLIC_PORT"
USUAL_HOST, USUAL_PORT = "127.0.0.1", "8081"
CONTAINER_SETTING = setup_state.CONTAINER_SETTING
WITHOUT_PARTS, MACOS = setup_parts.WITHOUT_PARTS, "darwin"
COOKIE = "arty_setup"
SESSION_BYTES = 32
MOST_BODY_BYTES = 64 * 1024
MOST_NAME_CHARS, MOST_HELP_CHARS = 80, 400
FEWEST_CONTEXT, MOST_CONTEXT = 4096, 1_048_576
REQUEST_IDLE_SECONDS = 60
ONLINE_PROVIDER, ONLINE_NAME = "online", "Online"
HOME, ONLINE = "home", "online"
IN_APPS_SWITCH = "settings_in_apps"
ALLOW, KEEP_OFF = "yes", "no"
MONEY_FIELDS = ("monthly_cap", "input_price", "output_price")
TYPED_AGAIN = ("name", "time_zone", "crisis_help", "kind", "address", "model", "context_tokens", IN_APPS_SWITCH, *MONEY_FIELDS)
KEY_REFUSALS = (401, 403)
WRONG_CODE = "That code isn't right, was already used or has run out."
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Cache-Control": "no-store",
}
FAILURES = (home_engine.EngineError, home_engine.NotUsable, online_models.OnlineModelError, online_models.UnreadableSettings)

log = logging.getLogger("brain.first_run")


class Problem(ValueError):
    pass


class NotReady(Exception):
    pass


def first_draft() -> dict:
    settings = setup_settings.current()
    draft = {"name": settings.get("user_name") or "", "time_zone": settings.get("time_zone") or "", "crisis_help": settings.get("crisis_help") or "",
             "kind": HOME, "address": "", "key": "", "model": settings.get("model") or "", "context_tokens": "", "vision": False,
             **dict.fromkeys(MONEY_FIELDS, ""), "parts": list(setup_state.finished().get("parts") or []),
             IN_APPS_SWITCH: ALLOW if settings.get(IN_APPS_SWITCH) is True else KEEP_OFF}
    if choice := online_models.find(draft["model"]):
        return {**draft, "kind": ONLINE, "address": choice.address, "key": choice.key, "model": choice.model}
    try:
        engine = home_engine.saved()
    except home_engine.NotUsable:
        engine = None
    if engine is None:
        return draft
    return {**draft, "address": engine.address, "key": engine.key, "vision": bool((engine.models.get(draft["model"]) or {}).get("vision"))}


def about_you(sent: dict) -> dict:
    name, zone, crisis_help = (sent.get(field, "").strip() for field in ("name", "time_zone", "crisis_help"))
    if not name or len(name) > MOST_NAME_CHARS or not name.isprintable():
        raise Problem(f"Your name must be 1 to {MOST_NAME_CHARS} printable characters.")
    try:
        zoneinfo.ZoneInfo(zone)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        raise Problem("That isn't a time zone I know. Use a name such as Europe/London.") from None
    crisis_help = " ".join(crisis_help.splitlines())
    if not crisis_help or len(crisis_help) > MOST_HELP_CHARS or not crisis_help.isprintable():
        raise Problem(f"The help line must be 1 to {MOST_HELP_CHARS} printable characters.")
    return {"name": name, "time_zone": zone, "crisis_help": crisis_help}


def in_owner_words(error: Exception) -> str:
    told = str(error)
    if getattr(error, "status", None) in KEY_REFUSALS:
        return f"The engine didn't accept the key. Check the key, or type one if the field was empty. It said: {told}"
    if told.startswith(home_engine.NOT_ANSWERING):
        log.warning("the setup pages got no answer: %s", told)
        return "The engine isn't answering at this address. Check that it is running, and that the address and the port are right."
    return told


def key_to_use(sent_key: str, kind: str, address: str, earlier: dict) -> str:
    is_same_place = kind == earlier["kind"] and bool(earlier["address"]) \
        and online_models.origin_of(earlier["address"]) == online_models.origin_of(address)
    return sent_key or (earlier["key"] if is_same_place else "")


def engine_for(kind: str, address: str, key: str, earlier: dict) -> home_engine.Engine:
    if kind == ONLINE:
        cleaned = online_models.cleaned_address(address, online_models.CHAT_STYLE)
        return engine_trial.online_engine(address, key_to_use(key, kind, cleaned, earlier))
    cleaned = home_engine.cleaned_address(address)
    if not home_engine.is_at_home(cleaned):
        raise Problem("That address is not on this machine or the home network. Choose the online service instead.")
    return home_engine.with_its_style(cleaned, home_engine.cleaned_key(key_to_use(key, kind, cleaned, earlier)))


def whole_number(text: str) -> int | None:
    if not text:
        return None
    if not text.isascii() or not text.isdigit() or not FEWEST_CONTEXT <= int(text) <= MOST_CONTEXT:
        raise Problem(f"The context window must be {FEWEST_CONTEXT} to {MOST_CONTEXT} tokens.")
    return int(text)


def money_in(text: str, field: str) -> float | None:
    try:
        return online_models.cleaned_money(float(text), field) if text else None
    except online_models.OnlineModelError:
        raise
    except ValueError:
        raise Problem(f"{field.replace('_', ' ')} must be a number.") from None


def prices_in(sent: dict) -> dict[str, float | None]:
    prices = {field: money_in(sent.get(field, "").strip(), field) for field in MONEY_FIELDS}
    if prices["monthly_cap"] is not None and None in prices.values():
        raise Problem("A monthly limit needs both prices, or no message would ever be sent.")
    return prices


def how_to_add(missing: list[str]) -> str:
    if not missing:
        return ""
    if os.environ.get(CONTAINER_SETTING):
        built_in = [part.name for part in setup_parts.PARTS if not setup_parts.missing_programs(part)]
        return setup_pages.parts_in_docker([name for name in setup_parts.NAMES if name in (*built_in, *missing)])
    return setup_pages.parts_by_command(setup_state.own_command(f"parts {' '.join(missing)}"))


class Setup:
    def __init__(self, machine: dict | None = None, public_port: str = USUAL_PORT, app_key: str = ""):
        self.lock = threading.RLock()
        self.done = threading.Event()
        self.session = ""
        self.machine = machine_look.noted() if machine is None else machine
        self.address = f"http://127.0.0.1:{public_port}"
        self.app_key = app_key
        self.draft = first_draft()
        self.engine: home_engine.Engine | None = None
        self.models: list[dict] = []
        self.has_extras = False
        self.trial: dict | None = None
        self.has_parts = False

    def begin(self, code) -> str:
        with self.lock:
            if self.done.is_set() or not setup_state.use_code(code):
                raise Problem(WRONG_CODE)
            self.session = secrets.token_urlsafe(SESSION_BYTES)
            return self.session

    def is_open_to(self, session: str) -> bool:
        return bool(self.session) and hmac.compare_digest(session.encode(), self.session.encode())

    def is_engine_here(self) -> bool:
        if self.draft["kind"] == ONLINE or self.engine is None:
            return False
        return web_host.is_this_machine(self.engine.address) or web_host.host_of(self.engine.address) in home_engine.home_names()

    def show(self, step: str, problem: str = "", typed: dict | None = None) -> str:
        draft = {**self.draft, **(typed or {})}
        if step == "you":
            return setup_pages.you_page(draft, problem)
        if step == "engine" and self.draft["name"]:
            return setup_pages.engine_page(draft, problem)
        if step == "model" and self.engine is not None:
            return self.show_models(draft, problem)
        if step == "parts" and self.trial is not None:
            return setup_pages.parts_page(self.trial, self.listed_parts(), setup_parts.BY_HAND, problem)
        if step == "finish" and self.trial is not None and self.has_parts:
            return setup_pages.finish_page(draft, problem)
        raise NotReady

    def show_models(self, draft: dict, problem: str) -> str:
        if not self.is_engine_here():
            return setup_pages.model_page(draft, self.models, None, "", problem, self.has_extras)
        rated = [{**model, "fit": machine_look.fit(self.machine, model["billions"], model.get("bytes") or 0)} for model in self.models]
        return setup_pages.model_page(draft, rated, self.machine, machine_look.best_of(self.machine, rated), problem, self.has_extras)

    def listed_parts(self) -> list[dict]:
        if sys.platform in WITHOUT_PARTS:
            return []
        is_a_mac = sys.platform == MACOS
        sizes, family = self.machine.get("part_sizes") or {}, setup_parts.HOMEBREW if is_a_mac else self.machine.get("family") or setup_parts.DEBIAN
        return [{"name": part.name, "title": part.title, "gives": part.gives, "needs": (*part.packages[family], *(["Homebrew"] if is_a_mac else [])), "size": sizes.get(part.name),
                 "is_here": not setup_parts.missing_programs(part), "is_wanted": part.name in self.draft["parts"]} for part in setup_parts.PARTS]

    def take(self, step: str, sent: dict, parts: list[str]) -> str:
        if step == "parts":
            return self.take_parts(parts)
        return {"you": self.take_you, "engine": self.take_engine, "model": self.take_model}[step](sent)

    def take_you(self, sent: dict) -> str:
        self.draft.update(about_you(sent))
        return "engine"

    def take_engine(self, sent: dict) -> str:
        if not self.draft["name"]:
            raise NotReady
        kind = ONLINE if sent.get("kind") == ONLINE else HOME
        engine = engine_for(kind, sent.get("address", ""), sent.get("key", "").strip(), self.draft)
        try:
            models = engine_trial.looked_over(engine)
        except home_engine.EngineError as error:
            if kind == HOME or error.status in KEY_REFUSALS:
                raise
            models = []
        if kind == HOME and not models:
            raise Problem("The engine answers, but it has no model yet. Add one to the engine and try again.")
        self.engine, self.models, self.trial, self.has_parts = engine, models, None, False
        self.has_extras = kind == HOME and engine_extras.are_offered(engine)
        self.draft.update(kind=kind, address=engine.address, key=engine.key)
        return "model"

    def take_model(self, sent: dict) -> str:
        if self.engine is None:
            raise NotReady
        name, window, prices = sent.get("model", "").strip(), whole_number(sent.get("context_tokens", "").strip()), prices_in(sent)
        listed = next((model for model in self.models if model["name"] == name), None)
        if not name or self.models and listed is None:
            raise Problem("Pick a model.")
        self.trial, self.has_parts = None, False
        self.trial = engine_trial.tried(self.engine, name, window or (listed or {}).get("context_tokens") or 0)
        self.draft.update(model=name, context_tokens=str(window or ""), vision=bool(sent.get("vision")),
                          **{field: sent.get(field, "").strip() for field in prices})
        return "parts"

    def take_parts(self, parts: list[str]) -> str:
        if self.trial is None:
            raise NotReady
        self.draft["parts"] = [part["name"] for part in self.listed_parts() if part["name"] in parts]
        self.has_parts = True
        return "finish"

    def save_online(self) -> str:
        prices = prices_in(self.draft)
        cap = prices.pop("monthly_cap")
        online_models.save_provider(ONLINE_PROVIDER, {
            "name": ONLINE_NAME, "address": self.draft["address"], "style": online_models.CHAT_STYLE, "key": self.draft["key"],
            "models": [{"model": self.draft["model"], **prices}], "monthly_cap": cap})
        home_engine.forget()
        return online_models.full_name(ONLINE_PROVIDER, self.draft["model"])

    def save_home(self) -> str:
        noted = {"tools": self.trial["tools"], "vision": self.draft["vision"], "context_tokens": self.trial["context_tokens"]}
        home_engine.save(home_engine.Engine(self.engine.address, self.engine.style, self.engine.key, {self.draft["model"]: noted}))
        return self.draft["model"]

    def switch_for_the_apps(self, answer: str | None) -> dict:
        is_on = setup_settings.current().get(IN_APPS_SWITCH) is True
        is_changed = answer in (ALLOW, KEEP_OFF) and (answer == ALLOW) is not is_on
        return {IN_APPS_SWITCH: not is_on} if is_changed else {}

    def finish(self, sent: dict) -> str:
        if self.trial is None or not self.has_parts:
            raise NotReady
        is_online, zone = self.draft["kind"] == ONLINE, self.draft["time_zone"]
        card = machine_look.card_mb(self.machine) if self.is_engine_here() else 0
        name = self.save_online() if is_online else self.save_home()
        with setup_settings.held():
            model = setup_settings.answers_for_a_model(name, setup_settings.current(), self.trial["context_tokens"], is_online or self.trial["tools"], card)
            setup_settings.change({"user_name": self.draft["name"], "time_zone": zone, "time_zone_label": f"{zone} time",
                                   "crisis_help": self.draft["crisis_help"], **model, **self.switch_for_the_apps(sent.get(IN_APPS_SWITCH))})
        setup_state.finish(self.draft["parts"])
        self.session = ""
        missing = [part.name for part in setup_parts.PARTS if part.name in self.draft["parts"] and setup_parts.missing_programs(part)]
        return setup_pages.done_page(self.app_key, self.address, how_to_add(missing))


class SetupServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], setup: Setup):
        super().__init__(address, Handler)
        self.setup = setup


class Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_IDLE_SECONDS

    def log_message(self, *_):
        return

    def segments(self) -> list[str]:
        return [part for part in urllib.parse.urlsplit(self.path).path.split("/") if part]

    def is_asked_as_this_machine(self) -> bool:
        try:
            return web_host.is_this_machine(f"http://{self.headers.get('Host') or ''}")
        except web_host.UnclearAddress:
            return False

    def is_sent_from_here(self) -> bool:
        return self.headers.get("Origin") == f"http://{self.headers.get('Host')}"

    def session(self) -> str:
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE:
                return value
        return ""

    def do_GET(self):
        segments, setup = self.segments(), self.server.setup
        if segments == ["health"]:
            return self.send(200, '{"ok": true, "setting_up": true}', "application/json")
        if not self.is_asked_as_this_machine():
            return self.send(421, setup_pages.page("Not here", "<p>Open this page as http://127.0.0.1 on the machine itself.</p>"))
        if segments == ["setup", "style.css"]:
            return self.send(200, setup_pages.STYLE, "text/css; charset=utf-8")
        if not segments:
            return self.go_to("")
        if segments[0] != "setup" or len(segments) > 2:
            return self.send(404, setup_pages.page("Not found", "<p>Arty isn't set up yet: open /setup.</p>"))
        if not setup.is_open_to(self.session()):
            return self.send(200 if len(segments) == 1 else 403, setup_pages.code_page())
        with setup.lock:
            try:
                return self.send(200, setup.show(segments[1] if len(segments) == 2 else "you"))
            except NotReady:
                return self.go_to("/you")

    def do_POST(self):
        segments = self.segments()
        length = self.headers.get("Content-Length") or "0"
        if not length.isdigit() or int(length) > MOST_BODY_BYTES:
            return self.send(413, setup_pages.page("Too much was sent", ""))
        body = self.rfile.read(int(length)).decode(errors="replace")
        if not self.is_asked_as_this_machine() or not self.is_sent_from_here():
            return self.send(403, setup_pages.page("Refused", "<p>This was sent from another page.</p>"))
        listed = urllib.parse.parse_qs(body, keep_blank_values=True)
        sent = {name: values[0] for name, values in listed.items()}
        if segments == ["setup", "code"]:
            return self.begin(sent)
        if len(segments) != 2 or segments[0] != "setup" or segments[1] not in setup_pages.STEPS:
            return self.send(404, setup_pages.page("Not found", ""))
        return self.take(segments[1], sent, listed.get("parts") or [])

    def begin(self, sent: dict) -> None:
        try:
            session = self.server.setup.begin(sent.get("code"))
        except Problem as error:
            return self.send(403, setup_pages.code_page(str(error)))
        return self.go_to("/you", {"Set-Cookie": f"{COOKIE}={session}; Path=/setup; HttpOnly; SameSite=Strict"})

    def take(self, step: str, sent: dict, parts: list[str]) -> None:
        setup = self.server.setup
        with setup.lock:
            if not setup.is_open_to(self.session()):
                return self.send(403, setup_pages.code_page())
            try:
                if step != "finish":
                    return self.go_to(f"/{setup.take(step, sent, parts)}")
                page = setup.finish(sent)
            except NotReady:
                return self.go_to("/you")
            except (Problem, *FAILURES) as error:
                shown = secret_scrub.scrubbed(in_owner_words(error))
            except settings_file.BusySettingsFile as error:
                shown = str(error)
            except OSError as error:
                log.exception("the setup pages could not save")
                shown = f"The answers could not be saved ({type(error).__name__})."
            else:
                return self.close_with(page)
            return self.send(400, setup.show(step, shown, {name: sent[name] for name in TYPED_AGAIN if name in sent}))

    def close_with(self, page: str) -> None:
        try:
            self.send(200, page)
        finally:
            self.server.setup.done.set()

    def go_to(self, ending: str, headers: dict | None = None) -> None:
        self.send(303, "", headers={"Location": f"/setup{ending}", **(headers or {})})

    def send(self, status: int, text: str, content_type: str = "text/html; charset=utf-8", headers: dict | None = None) -> None:
        data = text.encode()
        self.send_response(status)
        for name, value in {"Content-Type": content_type, "Content-Length": str(len(data)), **SECURITY_HEADERS, **(headers or {})}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


def serve_until_done(app_key: str) -> None:
    host, port = os.environ.get(HOST_SETTING) or USUAL_HOST, os.environ.get(PORT_SETTING) or USUAL_PORT
    setup = Setup(public_port=os.environ.get(PUBLIC_PORT_SETTING) or port, app_key=app_key)
    server = SetupServer((host, int(port)), setup)
    threading.Thread(target=server.serve_forever, name="setup", daemon=True).start()
    log.info("the setup pages are open on port %s", port)
    try:
        setup.done.wait()
    finally:
        server.shutdown()
        server.server_close()
