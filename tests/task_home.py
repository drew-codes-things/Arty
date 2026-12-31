import contextlib
import json
import os
import re
import socket
import sys
import tempfile
import time
import unittest.mock
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "brain"))

import fixed_clock  # noqa: E402

MADE_UP_KEY = "made-up-key-for-scoring-only-0123456"
UNUSED_HUB = "http://stand-in.invalid"
HOME_TIME_ZONE = "Europe/London"
ADD_ON_FOLDER = REPO / "brain" / "local_addon"
STATE_SETTING = re.compile(r"""environ\.get\(\s*["'](\w+_STATE)["']""")


def state_settings_in(folder: Path) -> tuple[str, ...]:
    return tuple(sorted({name for path in folder.glob("*.py") for name in STATE_SETTING.findall(path.read_text(encoding="utf-8"))}))


STATE_FILES = ("LEARNED_LOG", "MEMORY_VERSIONS_FILE", "MEMORY_EVIDENCE_FILE", "MEMORY_DOUBTS_FILE", "MEMORY_FACT_IDS_FILE", "PERSON_MEMORY_FILE",
               "RECALL_LEFT_OUT_FILE", "TURN_SOURCES_FILE", "RECALL_KEY_FILE", "FAIL_CASES_DIR", "PERSONA_IMPORT_FILE",
               "MADE_MOVES_FILE", "CALENDAR_ENV", "BRAIN_OWN_APPS_FILE", "APP_ACTIONS_STATE", "CALENDAR_REMINDED",
               "DESKTOP_LOOK_STATE", "EMAIL_WATCH_STATE", "EXPIRY_STATE", "FOLLOW_UPS_STATE", "HELD_ACTIONS_STATE",
               "MEMORY_ARCHIVE_FILE", "MEMORY_TIDY_STATE", "MODEL_LEVELS_STATE", "OUTBOUND_LOG", "PC_TAKEOVER_STATE", "QUIET_HOURS_STATE", "REVISION_OFFERS_STATE",
               "ROOM_NOTES_STATE", "SERVER_ALERTS_STATE", "STYLE_FILE", "WATCHERS_STATE", "MAIL_ENV", "OWN_APPS_ENV",
               "REMOTE_HOSTS_FILE", "ONLINE_MODELS_FILE", *state_settings_in(ADD_ON_FOLDER))
MODEL_KEYS = ("model", "one_model", "think", "think_for", "vision_model", "keep_alive", "options", "model_windows",
              "vram_budget_mb", "allow_toolless_models", "max_tool_rounds", "tool_budget", "tool_budget_by_size")
PROXY_SETTINGS = ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


def prepare_environment(folder: Path) -> None:
    for name in STATE_FILES:
        os.environ[name] = str(folder / name.lower())
    (folder / "turn_sources_file").write_text("{}")
    os.environ["BRAIN_CONFIG"] = str(folder / "brain.json")
    os.environ["BRAIN_DB"] = str(folder / "arty.db")
    os.environ["BRAIN_FILES"] = str(folder / "files")
    os.environ["BRAIN_SHARES"] = str(folder / "shares")
    os.environ["HUB_URL"] = UNUSED_HUB
    os.environ["TZ"] = HOME_TIME_ZONE
    for name in ("BRAIN_API_KEY", "MCPO_API_KEY"):
        os.environ[name] = MADE_UP_KEY
    for name in PROXY_SETTINGS:
        os.environ.pop(name, None)


def home_config(folder: Path, config_file: str = "", model: str = "") -> Path:
    config = json.loads((REPO / "brain" / "brain.json").read_text(encoding="utf-8"))
    if config_file:
        mine = json.loads(Path(config_file).read_text(encoding="utf-8"))
        config.update({key: mine[key] for key in MODEL_KEYS if key in mine})
    if model:
        config["model"] = model
        if config.get("one_model") is True:
            config["vision_model"] = model
    config.update(system_prompt_file=str(REPO / "brain" / "system-prompt.md"), persona_file="",
                  conversations_dir=str(folder / "conversations"), auto_memory=False, undo_window=False, user_name="Alex",
                  route_coding_chats=False, route_picture_chats=False, coding_model="", helper_models={}, lookups=[],
                  weather={}, hidden_tools=[])
    (folder / "conversations").mkdir(exist_ok=True)
    path = folder / "brain.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def _hub_tool(name: str, description: str, *required: str) -> dict:
    properties = {argument: {"type": "string"} for argument in required}
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": properties, "required": list(required)}}}


HUB_TOOLS = (
    _hub_tool("homelab__proxmox_status", "Which of the user's servers are running or stopped."),
    _hub_tool("homelab__service_status", "Whether the user's services are up or down."),
    _hub_tool("homelab__restart_guest", "Restart one of the user's servers by name.", "guest"),
    _hub_tool("research__web_search", "Search the web.", "query"),
)
HUB_ANSWERS = {
    "/homelab/proxmox_status": "media-server (CT 204): stopped\nfiles-server (CT 205): running\ngame-server (VM 201): running",
    "/homelab/service_status": "media-server: DOWN\nfiles-server: up\ngame-server: up",
    "/research/web_search": "No results.",
    "/memory/read_graph": {"entities": [], "relations": []},
    "/memory/search_nodes": {"entities": [], "relations": []},
}
INBOX = (
    {"uid": "3", "name": "Jordan Vale", "address": "jordan@example.com", "subject": "Saturday", "unread": True,
     "date": "today", "body": "Are we still on for Saturday?"},
    {"uid": "2", "name": "Casey Morrow", "address": "casey@example.com", "subject": "Van", "unread": True,
     "date": "today", "body": "The van arrives at 8:15 tomorrow morning. Bring the boxes."},
)


def engine_addresses(engine_url: str) -> set:
    parts = urllib.parse.urlsplit(engine_url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return {(found[4][0], port) for found in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)}


def follow_time_zone() -> None:
    if hasattr(time, "tzset"):
        time.tzset()


@contextlib.contextmanager
def only_reaching(addresses: set):
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def checked(real):
        def connect(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and tuple(address[:2]) not in addresses:
                raise ConnectionRefusedError("scoring only reaches the model engine")
            return real(sock, address)
        return connect

    with unittest.mock.patch.object(socket.socket, "connect", checked(real_connect)), \
            unittest.mock.patch.object(socket.socket, "connect_ex", checked(real_connect_ex)):
        yield


class NoTestMode(RuntimeError):
    pass


class Home:
    def __init__(self, folder: Path, config_file: Path):
        self.folder = folder
        self.config_file = config_file
        self.model_calls = 0
        self.held: list = []
        self.runs = 0

    @contextlib.contextmanager
    def open(self):
        import app_actions
        import brain
        import browser_apps
        import calendar_feed
        import connections
        import desktop_look
        import follow_ups
        import held_actions
        import mail_box
        import media
        import memory_facts
        import model_levels
        import models
        import notify
        import own_calendar
        import own_drive
        import own_web_apps
        import revision_plan
        import server_alerts
        import settings
        import store
        import style
        import tryout_tools

        (self.folder / "turn-sources.json").write_text("{}")
        mail = mail_box.MailSettings("alex@example.com", "alex@example.com", "", "mail.example.invalid", 993, "ssl",
                                     "mail.example.invalid", 465, "ssl", "Drafts", "Alex")
        real_held = tryout_tools.held

        def noted_held(name, arguments, what=""):
            kept = real_held(name, arguments, what)
            if kept is not None:
                self.held.append((name, dict(arguments or {}) or {"card": what}))
            return kept

        patches = [
            (store, "DB_FILE", str(self.folder / "arty.db")), (media, "FILES_DIR", self.folder / "files"),
            (memory_facts, "LEARNED_LOG", self.folder / "learned.jsonl"), (app_actions, "STATE_FILE", self.folder / "app-actions.json"),
            (calendar_feed, "REMINDED_FILE", self.folder / "reminded.json"), (desktop_look, "STATE_FILE", self.folder / "look.json"),
            (follow_ups, "STATE_FILE", self.folder / "follow-ups.json"), (held_actions, "STATE_FILE", self.folder / "held.json"),
            (revision_plan, "OFFERS_FILE", self.folder / "offers.json"), (server_alerts, "STATE_FILE", self.folder / "alerts.json"),
            (style, "STYLE_FILE", self.folder / "style.json"), (connections, "CONFIG_FILE", str(self.config_file)),
            (models, "CONFIG_FILE", str(self.config_file)), (model_levels, "is_proven", lambda model: True), (notify, "listeners", []),
            (connections.hub, "tools", list(HUB_TOOLS)), (connections.hub, "silent_servers", frozenset()),
            (connections.hub, "routes", {tool["function"]["name"]:
                                         f"{connections.HUB_URL}/{tool['function']['name'].replace('__', '/', 1)}" for tool in HUB_TOOLS}),
            (connections.hub, "refresh", lambda: None), (tryout_tools, "held", noted_held),
            (mail_box, "load_settings", lambda values=None: mail), (mail_box, "recent", lambda chosen, count: list(INBOX)[:count]),
            (mail_box, "message", self._message), (mail_box, "send", self._nothing), (mail_box, "save_draft", self._nothing),
            (own_calendar, "load_settings", lambda *a, **k: None), (own_drive, "load_settings", lambda *a, **k: None),
            (own_web_apps, "load_settings", lambda *a, **k: None), (browser_apps, "available", lambda *tools: False),
            (brain, "extract_memories", self._nothing), (memory_facts, "memory_graph", lambda *a, **k: {"entities": []}),
        ]
        real_json, real_stream = connections.plain_json, connections.plain_stream_chat

        def answered(url, body=None, headers=None, timeout=600):
            if url.startswith(connections.HUB_URL):
                return HUB_ANSWERS.get(url.removeprefix(connections.HUB_URL), "Done.")
            self.model_calls += body is not None and connections.engine_guard.is_generation(url)
            return real_json(url, body, headers, timeout)

        def streamed(*arguments, **named):
            self.model_calls += 1
            return real_stream(*arguments, **named)

        with contextlib.ExitStack() as entered:
            for module, name, value in patches:
                entered.enter_context(unittest.mock.patch.object(module, name, value))
            entered.enter_context(unittest.mock.patch.object(connections, "plain_json", answered))
            entered.enter_context(unittest.mock.patch.object(connections, "plain_stream_chat", streamed))
            entered.enter_context(fixed_clock.fixed())
            entered.enter_context(only_reaching(engine_addresses(settings.ARTY_ENGINE_URL)))
            config = connections.own_config()
            entered.enter_context(unittest.mock.patch.object(connections, "load_config", lambda: dict(config)))
            brain.init_storage(config)
            self.config = config
            yield self

    def _message(self, chosen, uid):
        return {**next(item for item in INBOX if item["uid"] == str(uid)), "message_id": "", "references": ""}

    def _nothing(self, *arguments, **named):
        return None

    def engine_problem(self) -> str:
        import connections
        import settings

        try:
            listed = connections.plain_json(f"{settings.ARTY_ENGINE_URL}/api/tags", timeout=20)
        except (OSError, ValueError) as error:
            return f"the model engine at {settings.ARTY_ENGINE_URL} doesn't answer ({type(error).__name__})"
        names = {entry.get("name", "") for entry in (listed or {}).get("models", [])}
        wanted = self.config["model"]
        return "" if wanted in names or f"{wanted}:latest" in names else f"the engine has no model called {wanted}"

    @contextlib.contextmanager
    def test_chat(self):
        import turn_limits
        import tryouts
        from api_support import ApiError

        self.runs += 1
        test_id, chat = f"score-{self.runs}", f"score-chat-{os.getpid()}-{time.time_ns()}"
        try:
            mark = tryouts.opened(test_id, chat)
        except ApiError as refusal:
            raise NoTestMode(f"the brain refused test mode, so nothing was run: {refusal}") from None
        try:
            with turn_limits.for_turn(turn_limits.Limits(test=mark)):
                yield chat
        finally:
            tryouts.clear(test_id)

    def say(self, messages: list, chat: str) -> tuple[str, list]:
        import brain
        from reply_rules import NOT_SENT_IN_A_TEST

        caller = brain.Caller("score", chat, "score", True)
        answer, tools_used, *_ = brain.run_turn(list(messages), caller=caller)
        return str(answer or "").split(f"\n\n{NOT_SENT_IN_A_TEST}")[0], list(tools_used or [])

    def ask_once(self, text: str) -> str:
        with self.test_chat() as chat:
            return self.say([{"role": "user", "content": text}], chat)[0]

    def seed(self, task) -> None:
        import personal
        import store

        for name, items in task.lists.items():
            personal.list_add(name, list(items))
        for text in task.notes:
            personal.note_save(text)
        for title, days, hour in task.events:
            starts = (datetime.now() + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0).timestamp()
            with store.write_lock, store.connect() as connection:
                connection.execute("INSERT INTO events (title, starts, ends, created) VALUES (?, ?, ?, ?)",
                                   (title, starts, starts + 3600, time.time()))

    def state(self) -> dict:
        import prompting
        import store
        import timing

        with store.connect() as connection:
            items = connection.execute("SELECT list, item FROM list_items WHERE done = 0").fetchall()
            notes = [row["text"] for row in connection.execute("SELECT text FROM notes").fetchall()]
            deadlines = connection.execute("SELECT title, notes, due FROM deadlines WHERE done = 0").fetchall()
            events = connection.execute("SELECT title, location, notes, starts, repeat FROM events").fetchall()
            jobs = [row["title"] for table, shown in (("tasks", "title"), ("cards", "question"))
                    for row in connection.execute(f"SELECT {shown} AS title FROM {table}").fetchall()]

        def words(row, *columns) -> str:
            return " ".join(row[column] for column in columns if row[column])

        events = [(words(row, "title", "location", "notes"), row) for row in events]
        lists: dict = {}
        for row in items:
            lists.setdefault(row["list"], []).append(row["item"])
        schedules = [(" ".join(str(entry.get(name) or "") for name in ("title", "message", "instructions")), entry)
                     for entry in store.list_schedules() if entry.get("next_run")]
        reminders = [(title, timing.on_the_wall(entry["next_run"], prompting.local_zone(self.config))) for title, entry in schedules]
        repeating = [title for title, entry in schedules if entry["cron"]] + [title for title, row in events if row["repeat"]]
        return {"reminders": reminders, "lists": lists, "notes": notes, "jobs": jobs, "repeating": repeating,
                "deadlines": [(words(row, "title", "notes"), datetime.fromtimestamp(row["due"])) for row in deadlines],
                "events": [(title, datetime.fromtimestamp(row["starts"])) for title, row in events]}

    def run(self, task, say=None, grade=None) -> dict:
        import task_grading

        say = say or self.say

        fixed_clock.restart()
        self.held, calls_before = [], self.model_calls
        with self.test_chat() as chat:
            self.seed(task)
            trace = task_grading.Trace(said=task.turns, before=task_grading.Trace(**self.state()).state())
            messages, started = [], time.monotonic()
            trace.started = datetime.now()
            for said in task.turns:
                messages.append({"role": "user", "content": said})
                try:
                    answer, tools = say(messages, chat)
                except Exception as failure:
                    trace.error, answer, tools = type(failure).__name__, "", []
                messages.append({"role": "assistant", "content": answer})
                trace.answers.append(answer)
                trace.calls += tools
            seconds = time.monotonic() - started
            trace.ended, trace.held = datetime.now(), list(self.held)
            for name, value in self.state().items():
                setattr(trace, name, value)
        return {"task": task.id, "group": task.group, "level": task.level, **(grade or task_grading.grade)(task, trace),
                "seconds": round(seconds, 1), "steps": len(trace.calls), "model_calls": self.model_calls - calls_before,
                "error": trace.error, "answers": trace.answers, "tools": trace.calls}


@contextlib.contextmanager
def scoring_home(config_file: str = "", model: str = ""):
    with tempfile.TemporaryDirectory(prefix="arty-score-", ignore_cleanup_errors=True) as scratch:
        folder = Path(scratch)
        kept = dict(os.environ)
        try:
            prepare_environment(folder)
            follow_time_zone()
            with Home(folder, home_config(folder, config_file, model)).open() as home:
                yield home
        finally:
            os.environ.clear()
            os.environ.update(kept)
            follow_time_zone()
