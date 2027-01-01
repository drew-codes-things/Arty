import hashlib
import json
import logging
import re
import secrets
import shutil
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

import allow_cards
import background_tasks
import connections
import held_actions
import jobs
import person_memory
import personal
import scheduler
import schedules
import store
import tryout_memory
import tryout_places
import turn_limits

from api_support import ApiError
from tryout_places import FIRST_TEST_ROW, folder_of, in_test, is_open, open_marks

log = logging.getLogger("brain.tryouts")

FIELD = "test"
DEFAULT_ID = "test"
TEST_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
SETTING, HOURS_SETTING = "test_mode", "clear_after_hours"
CLEAR_AFTER_HOURS, LONGEST_HOURS = 24, 168
HOUR_SECONDS = 3600
MOST_OPEN = 20
CLOCK_SLACK_SECONDS = 60
TOKEN_BYTES = 4
HALF_BUILT, BEING_CLEARED = ".new-", ".cleared-"
LEFTOVER_SECONDS = 600
OWNER_ONLY_FILE = 0o600
KEPT_TABLES = ("schedules", "digest_issues", "events", "list_items", "notes", "deadlines", "cards")
CHAT_ROUTES = (["v1", "chat", "completions"], ["chat", "completions"], ["v1", "chat", "jobs"])
BROKEN_LINES = "{count} broken {lines} of a chat"
TITLE_CHARS = 200
MOST_NAMED = 20
ITEMS = (("note", "notes", "text"), ("list item", "list_items", "list || ': ' || item"), ("deadline", "deadlines", "title"),
         ("revision card", "cards", "question"), ("calendar event", "events", "title"),
         ("reminder", "schedules", "title"), ("background task", "tasks", "title"))
NOTIFICATION, SCHEDULED_JOB = "notification", "scheduled job"
BAD_FIELD = "test must be true, false or an id of small letters, digits and hyphens, at most 40 long"
NEEDS_MAIN_KEY = "only Arty's own key can use test mode"
NOT_HERE = "test mode only works in a chat with Arty's own key, so nothing was done. Leave test out, or ask in a chat."
CHAT_IS_IN_A_TEST = "this chat belongs to a test, and only Arty's own key can use test mode. Start another chat"
NOT_IN_A_SHARED_PLACE = "test mode isn't available in a room, group or shared chat"
NOT_WITH_OWN_TOOLS = ("test mode can't be used while the app runs its own tools, because Arty can't hold those back. "
                      "Send test: false to leave the test, or turn the app's tools off")
TOO_MANY = "too many tests are open: clear one first (DELETE /v1/tests/<id>)"
NO_SUCH_TEST = "no such test"
WHICH_ONE = "Which test should I clear? Open now: {names}. Say, for example, \"clear test {first}\"."
CLEARED = "Cleared test {id}. Removed: {items}."
CLEARED_NOTHING = "Cleared test {id}. It hadn't made anything."
CLEAR_REQUEST = re.compile(
    r"\W*(?:(?:hey |hi )?arty\W+)?(?:(?:please|can you|could you|would you)\s+)*"
    r"(?:(?:clear|remove|delete)(?:\s+(?:up|away|out))?\s+(?:all\s+)?(?:(?:of\s+)?(?:the|my|these|those)\s+)?test(?:\s+mode)?\s+(?:items|things|data)"
    r"|clear(?:\s+(?:up|away|out))?\s+(?:the|this)\s+test"
    r"|clear(?:\s+(?:up|away|out))?\s+(?:the\s+)?test\s+(?P<id>[a-z0-9][a-z0-9-]{0,39}))"
    r"(?:\s+(?:please|now))*\W*", re.IGNORECASE)
_lock = threading.RLock()


def id_of(mark: str) -> str:
    return mark.partition("~")[0]


def mark_of(test_id: str) -> str:
    return next((mark for mark in open_marks() if id_of(mark) == test_id), "")


def is_moment(value, latest: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= latest


def is_whole(record) -> bool:
    latest = time.time() + CLOCK_SLACK_SECONDS
    return isinstance(record, dict) and all(is_moment(record.get(name), latest) for name in ("created", "last_used"))


def rebuilt_record(path: Path) -> dict:
    log.error("the record of test %s is damaged, so its times come from its file", id_of(path.parent.name))
    written = path.stat().st_mtime
    return {"created": written, "last_used": written}


def read_record(mark: str) -> dict:
    path = folder_of(mark) / tryout_places.RECORD
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError):
        record = None
    return record if is_whole(record) else rebuilt_record(path)


def write_record(folder: Path, record: dict) -> None:
    path = folder / tryout_places.RECORD
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record), encoding="utf-8")
    temporary.chmod(OWNER_ONLY_FILE)
    temporary.replace(path)


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


LEFT_OUT = {"schedules": f"WHERE job IS NULL OR NOT json_valid(job) OR json_extract(job, '$.kind') IS NOT '{jobs.CHECK_IN}'"}


def copy_database(target: Path) -> None:
    with tryout_places.outside_the_test():
        store.connect().close()
    target.touch(mode=OWNER_ONLY_FILE)
    connection = sqlite3.connect(f"{target.as_uri()}?mode=rw", uri=True, isolation_level=None)
    try:
        connection.execute("ATTACH ? AS live", (f"{Path(store.DB_FILE).absolute().as_uri()}?mode=ro",))
        connection.execute("BEGIN")
        parts = connection.execute("SELECT type, name, sql FROM live.sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
                                   "ORDER BY type = 'table' DESC").fetchall()
        for kind, name, sql in parts:
            connection.execute(sql if "AUTOINCREMENT" in sql.upper() or kind != "table"
                               else re.sub(r"INTEGER PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT", sql, count=1, flags=re.IGNORECASE))
            if name in KEPT_TABLES:
                connection.execute(f"INSERT INTO main.{quoted(name)} SELECT * FROM live.{quoted(name)} {LEFT_OUT.get(name, '')}")
        connection.execute("DELETE FROM main.sqlite_sequence")
        connection.executemany("INSERT INTO main.sqlite_sequence (name, seq) VALUES (?, ?)",
                               [(name, FIRST_TEST_ROW - 1) for kind, name, _ in parts if kind == "table"])
        connection.execute("COMMIT")
        connection.execute("DETACH live")
        connection.execute("PRAGMA journal_mode=WAL")
    finally:
        connection.close()


def built(test_id: str) -> str:
    mark = f"{test_id}~{secrets.token_hex(TOKEN_BYTES)}"
    root = tryout_places.private_folder(tryout_places.root())
    staging = tryout_places.private_folder(root / f"{HALF_BUILT}{mark}")
    try:
        for name in (tryout_places.STATE, tryout_places.SEEDS, tryout_places.CONVERSATIONS, tryout_places.FILES,
                     tryout_places.CHATS):
            tryout_places.private_folder(staging / name)
        copy_database(staging / tryout_places.DATABASE)
        now = time.time()
        write_record(staging, {"created": now, "last_used": now})
        staging.rename(folder_of(mark))
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    log.info("opened test %s", test_id)
    return mark


def opened(test_id: str, chat: str = "") -> str:
    with _lock:
        mark = mark_of(test_id)
        if not mark:
            if len(open_marks()) >= MOST_OPEN:
                raise ApiError(429, TOO_MANY)
            mark = built(test_id)
        if chat:
            leave(chat)
            chat_file(mark, chat).touch(mode=OWNER_ONLY_FILE)
        note_used(mark)
        return mark


def note_used(mark: str) -> None:
    with _lock:
        write_record(folder_of(mark), {**read_record(mark), "last_used": time.time()})


def chat_file(mark: str, chat: str) -> Path:
    return folder_of(mark) / tryout_places.CHATS / hashlib.sha256(chat.encode("utf-8", "surrogatepass")).hexdigest()


def mark_of_chat(chat: str) -> str:
    return next((mark for mark in open_marks() if chat_file(mark, chat).exists()), "") if chat else ""


def leave(chat: str) -> None:
    with _lock:
        if mark := mark_of_chat(chat):
            chat_file(mark, chat).unlink(missing_ok=True)


def asked_id(value) -> str | None:
    if value is None or value is False:
        return None
    if value is True:
        return DEFAULT_ID
    if not isinstance(value, str) or not TEST_ID.fullmatch(value):
        raise ApiError(400, BAD_FIELD)
    return value


def refuse_here(request: dict, status: int = 403, reason: str = NOT_IN_A_SHARED_PLACE) -> None:
    if asked_id(request.get(FIELD)) is not None:
        raise ApiError(status, reason)


def refuse_elsewhere(segments: list[str], request: dict) -> None:
    if segments not in CHAT_ROUTES and request.get(FIELD) not in (None, False):
        raise ApiError(400, NOT_HERE)


def limits_for(request: dict, limits: turn_limits.Limits, chat: str, is_main_key: bool, runs_own_tools: bool) -> turn_limits.Limits:
    wanted = asked_id(request.get(FIELD))
    if wanted is not None and not is_main_key:
        raise ApiError(403, NEEDS_MAIN_KEY)
    if not is_main_key and mark_of_chat(chat):
        raise ApiError(403, CHAT_IS_IN_A_TEST)
    if request.get(FIELD) is False:
        leave(chat)
        return limits
    if wanted is None and not mark_of_chat(chat):
        return limits
    messages = request.get("messages")
    if person_memory.is_shared_place(messages if isinstance(messages, list) else []):
        raise ApiError(403, NOT_IN_A_SHARED_PLACE)
    if runs_own_tools:
        raise ApiError(400, NOT_WITH_OWN_TOOLS)
    with _lock:
        mark = opened(wanted, chat) if wanted is not None else mark_of_chat(chat)
        if not mark:
            raise ApiError(409, NO_SUCH_TEST)
        note_used(mark)
    return limits._replace(test=mark)


def made_rows(connection, table: str, title: str) -> list:
    return connection.execute(f"SELECT *, {title} AS shown FROM {table} WHERE id >= ? ORDER BY id", (FIRST_TEST_ROW,)).fetchall()


def saved_rows() -> list[dict]:
    found = []
    with store.connect() as connection:
        for kind, table, title in ITEMS:
            for row in made_rows(connection, table, title):
                is_job = table == "schedules" and not row["message"]
                found.append({"kind": SCHEDULED_JOB if is_job else kind, "title": str(row["shown"])[:TITLE_CHARS], "id": row["id"]})
    return found


def object_in(text: str) -> dict | None:
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def archived_turns(folder: Path) -> list[dict]:
    lines = [line for path in sorted((folder / tryout_places.CONVERSATIONS).glob("*.jsonl"))
             for line in path.read_text(encoding="utf-8", errors="replace").split("\n") if line.strip()]
    records = [record for record in map(object_in, lines) if record is not None]
    broken = len(lines) - len(records)
    left_out = [{"kind": "left out", "title": BROKEN_LINES.format(count=broken, lines="line" if broken == 1 else "lines")}] if broken else []
    return [*({"kind": "chat message", "title": str(record.get("user") or "")[:TITLE_CHARS]} for record in records), *left_out]


def file_name(path: Path) -> str:
    try:
        record = object_in(path.read_text(encoding="utf-8", errors="replace")) or {}
    except OSError:
        record = {}
    return str(record.get("name") or path.parent.name)


def made_files(folder: Path) -> list[dict]:
    return [{"kind": "file", "title": file_name(path)} for path in sorted((folder / tryout_places.FILES).glob("*/meta.json"))]


def items_of(mark: str) -> list[dict]:
    with in_test(mark):
        folder = tryout_places.current_folder()
        return [*saved_rows(), *({"kind": "memory", "title": f"{name}: {fact}"[:TITLE_CHARS]}
                                 for name, fact in tryout_memory.facts_added(folder)),
                *made_files(folder), *archived_turns(folder),
                *({"kind": "changed setting or log", "title": name} for name in tryout_places.changed_state(folder))]


def summary(mark: str) -> dict:
    record = read_record(mark)
    return {"id": id_of(mark), "created": record["created"], "last_used": record["last_used"],
            "clears_at": record["last_used"] + clear_after_seconds(connections.load_config())}


def listed() -> list[dict]:
    return [summary(mark) for mark in open_marks()]


def shown(test_id: str) -> dict:
    mark = open_or_refuse(test_id)
    with in_test(mark):
        return {**summary(mark), "items": items_of(mark), "tasks": background_tasks.public_tasks(store.list_tasks()),
                "announcements": store.list_announcements()}


def open_or_refuse(test_id: str) -> str:
    if mark := mark_of(test_id):
        return mark
    raise ApiError(404, NO_SUCH_TEST)


def cleared_items(mark: str) -> list[dict]:
    try:
        with in_test(mark):
            told = [{"kind": NOTIFICATION, "title": row["title"]} for row in store.list_announcements()]
        return [*items_of(mark), *told]
    except Exception:
        log.exception("couldn't list everything in test %s; clearing it all the same", id_of(mark))
        return []


def remove_folder(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        log.error("couldn't remove all of %s; trying again at the next sweep", folder.name)


def clear_mark(mark: str) -> list[dict]:
    with _lock:
        if not is_open(mark):
            raise ApiError(404, NO_SUCH_TEST)
        cancelled = held_actions.holding.drop_test(mark)
        items = [*cleared_items(mark), *({"kind": "waiting step", "title": held.summary} for held in cancelled)]
        gone = tryout_places.root() / f"{BEING_CLEARED}{mark}"
        folder_of(mark).rename(gone)
        tryout_places.forget_in_memory(mark)
    remove_folder(gone)
    log.info("cleared test %s: %d items", id_of(mark), len(items))
    return items


def clear(test_id: str) -> dict:
    items = clear_mark(open_or_refuse(test_id))
    return {"ok": True, "id": test_id, "cleared": items}


def clear_after_seconds(config: dict) -> float:
    settings = config.get(SETTING)
    hours = settings.get(HOURS_SETTING, CLEAR_AFTER_HOURS) if isinstance(settings, dict) else CLEAR_AFTER_HOURS
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not hours > 0:
        hours = CLEAR_AFTER_HOURS
    return min(hours, LONGEST_HOURS) * HOUR_SECONDS


def sweep(now: float) -> None:
    kept_for = clear_after_seconds(connections.load_config())
    for mark in open_marks():
        try:
            if now - read_record(mark)["last_used"] >= kept_for:
                clear_mark(mark)
        except (OSError, ApiError):
            log.exception("couldn't check whether test %s should be cleared", id_of(mark))
    remove_leftovers(now)


def remove_leftovers(now: float) -> None:
    if not tryout_places.root().is_dir():
        return
    for folder in tryout_places.root().iterdir():
        is_ours = folder.name.startswith((HALF_BUILT, BEING_CLEARED)) or tryout_places.MARK.fullmatch(folder.name)
        if is_ours and not is_open(folder.name) and now - folder.stat().st_mtime >= LEFTOVER_SECONDS:
            remove_folder(folder)


def run_due(now: datetime) -> None:
    for schedule in schedules.due_schedules_now(now):
        if tryout_places.is_for_here(schedule["id"]):
            schedules.guarded(f"schedule {schedule['id']} of a test", lambda schedule=schedule: scheduler.run_schedule(schedule, now))
    schedules.guarded("calendar or deadline reminders of a test", schedules.send_calendar_and_deadline_reminders)
    schedules.guarded("Allow cards of a test", allow_cards.expire_due)


def tick(now: datetime) -> None:
    schedules.guarded("clearing old tests", lambda: sweep(now.timestamp()))
    for mark in open_marks():
        with in_test(mark):
            run_due(now)


def worker_step() -> bool:
    for mark in open_marks():
        with in_test(mark):
            if background_tasks.worker_step():
                return True
    return False


def at_start() -> None:
    schedules.guarded("clearing old tests", lambda: sweep(time.time()))
    for mark in open_marks():
        with in_test(mark):
            schedules.guarded("starting a test's store", store.init)
            schedules.guarded("tasks a restart interrupted in a test", background_tasks.report_interrupted_tasks)
            schedules.guarded("starting a test's lists", personal.init)


def decide_task(test_id: str, task_id: int, action: str, note: str, by: str) -> tuple[int, str]:
    with in_test(open_or_refuse(test_id)):
        return background_tasks.decide_task(task_id, action, note, by=by)


def answer(method: str, rest: list[str], request: dict | None, by: str = "") -> tuple[int, dict]:
    if method == "GET" and not rest:
        return 200, {"tests": listed()}
    if method == "GET" and len(rest) == 1:
        return 200, shown(rest[0])
    if method == "DELETE" and len(rest) == 1:
        return 200, clear(rest[0])
    if method == "POST" and len(rest) == 4 and rest[1] == "tasks" and rest[2].isdigit():
        status, message = decide_task(rest[0], int(rest[2]), rest[3], str((request or {}).get("message", "")), by)
        return status, {"message": message}
    raise ApiError(404, "not found")


def named_items(items: list[dict]) -> str:
    named = [f"{item['kind']} \"{item['title']}\"" for item in items[:MOST_NAMED]]
    more = len(items) - len(named)
    return ", ".join(named) + (f" and {more} more" if more > 0 else "")


def clear_reply(said: str, may_ask: bool = True) -> str | None:
    asked = CLEAR_REQUEST.fullmatch(said or "")
    if asked is None or not (marks := open_marks()):
        return None
    if asked.group("id"):
        chosen = mark_of(asked.group("id").lower())
    elif turn_limits.test_mark() in marks:
        chosen = turn_limits.test_mark()
    elif not may_ask:
        return None
    else:
        return WHICH_ONE.format(names=", ".join(map(id_of, marks)), first=id_of(marks[0]))
    if not chosen:
        return None
    items = clear_mark(chosen)
    return CLEARED.format(id=id_of(chosen), items=named_items(items)) if items else CLEARED_NOTHING.format(id=id_of(chosen))
