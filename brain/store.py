"""SQLite storage for background tasks and schedules.

One small database on the shared AI disk (/srv/ai), so it is in the nightly
Google Drive sync. A fresh connection per call keeps it safe across the HTTP,
worker and scheduler threads; WAL mode lets them read while one writes.
"""
import itertools
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

import kept_changes
import kept_origin
import made_things
import notify
import secret_scrub
import tryout_places

log = logging.getLogger("brain")

DB_FILE = os.environ.get("BRAIN_DB", "/srv/ai/brain/state/arty.db")
TASK_STATES = ("queued", "running", "waiting", "done", "failed", "cancelled")
REBUILT_EACH_RUN = ("prefix", "rounds", "recalled")
ADDED_TASK_COLUMNS = {"shown_title": "TEXT NOT NULL DEFAULT ''", "front": "REAL", "chat": "TEXT NOT NULL DEFAULT ''"}
write_lock = threading.Lock()
OWNER_ONLY = 0o600

ALLOW_CARDS_SCHEMA = """
CREATE TABLE IF NOT EXISTS allow_cards (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  kind TEXT NOT NULL,
  turn TEXT NOT NULL DEFAULT '',
  task_id INTEGER,
  text TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending',
  answered_by TEXT NOT NULL DEFAULT '',
  answer_key TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  closed REAL,
  expires REAL NOT NULL,
  version INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS allow_cards_version ON allow_cards(version);
CREATE INDEX IF NOT EXISTS allow_cards_task ON allow_cards(task_id);
CREATE TABLE IF NOT EXISTS asked_calls (
  question TEXT PRIMARY KEY,
  calls TEXT NOT NULL,
  asked REAL NOT NULL
);
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  instructions TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  source TEXT NOT NULL DEFAULT 'api',
  schedule_id INTEGER,
  token TEXT NOT NULL,
  history TEXT,
  waiting TEXT,
  result TEXT,
  tools_used TEXT,
  snapshot_taken INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS tasks_finished ON tasks(status, updated);
CREATE TABLE IF NOT EXISTS announcements (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  task_id INTEGER,
  actions TEXT,
  created REAL NOT NULL,
  category TEXT NOT NULL DEFAULT 'other',
  card TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  starts REAL NOT NULL,
  ends REAL NOT NULL,
  all_day INTEGER NOT NULL DEFAULT 0,
  repeat TEXT,
  location TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approved_devices (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  address TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  created REAL NOT NULL,
  last_used REAL,
  revoked REAL
);
CREATE TABLE IF NOT EXISTS schedules (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  instructions TEXT NOT NULL,
  cron TEXT,
  description TEXT NOT NULL,
  next_run REAL,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run REAL,
  last_task_id INTEGER,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS job_times (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  seconds REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS digest_issues (
  id INTEGER PRIMARY KEY,
  schedule_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  points TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS digest_issues_schedule ON digest_issues(schedule_id, id);
CREATE TABLE IF NOT EXISTS pictures (
    id TEXT PRIMARY KEY, chat TEXT NOT NULL, wish TEXT NOT NULL, size TEXT NOT NULL, state TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, finished REAL
);
CREATE INDEX IF NOT EXISTS pictures_by_chat ON pictures (chat, created);
CREATE TABLE IF NOT EXISTS picture_refusals (refused REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reminder_replies (
  conversation TEXT NOT NULL,
  reply TEXT NOT NULL,
  told TEXT NOT NULL,
  PRIMARY KEY (conversation, reply)
);
CREATE TABLE IF NOT EXISTS asked_turns (
  conversation TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  turn TEXT NOT NULL,
  asked REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS turns_taken (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  chat TEXT NOT NULL,
  asked TEXT NOT NULL,
  state TEXT NOT NULL,
  began REAL NOT NULL,
  ended REAL,
  answer_in TEXT NOT NULL DEFAULT '',
  changes TEXT NOT NULL DEFAULT '[]',
  talk TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS turns_taken_began ON turns_taken(began);
"""


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *details):
        try:
            return super().__exit__(*details)
        finally:
            self.close()


_wal_files: set[str] = set()


def keep_to_this_user() -> None:
    os.close(os.open(DB_FILE, os.O_CREAT | os.O_RDWR, OWNER_ONLY))
    for path in (DB_FILE, f"{DB_FILE}-wal", f"{DB_FILE}-shm"):
        if os.path.exists(path):
            os.chmod(path, OWNER_ONLY)


def database() -> str:
    return tryout_places.database() or DB_FILE


def connection_to(address: str, **options) -> sqlite3.Connection:
    connection = sqlite3.connect(address, timeout=30, factory=ClosingConnection, **options)
    connection.row_factory = sqlite3.Row
    return connection


def connect() -> sqlite3.Connection:
    if own := tryout_places.database():
        return connection_to(f"{Path(own).as_uri()}?mode=rw", uri=True)
    os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
    if DB_FILE not in _wal_files:
        keep_to_this_user()
    connection = connection_to(DB_FILE)
    if DB_FILE not in _wal_files:
        connection.execute("PRAGMA journal_mode=WAL")
        _wal_files.add(DB_FILE)
    return connection


DAMAGED_CODES = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
PRIMARY_CODE = 0xFF
damaged_copies: list[str] = []


def is_damaged(path: str) -> bool:
    if not os.path.exists(path):
        return False
    connection = connection_to(path)
    try:
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    except sqlite3.DatabaseError as error:
        return getattr(error, "sqlite_errorcode", 0) & PRIMARY_CODE in DAMAGED_CODES
    finally:
        connection.close()
    return False


def set_aside(path: str) -> str:
    kept = f"{path}.damaged-{time.time_ns()}"
    for ending in ("-wal", "-shm", ""):
        if os.path.exists(path + ending):
            os.replace(path + ending, kept + ending)
    _wal_files.discard(path)
    log.error("the brain's database can't be read; it is kept as %s and a new one is started", kept)
    return kept


QUEUED, QUEUED_FOR_ARTY_CODE = "queued", "queued for ArtyCode"
KEEP_CODING_JOBS_OUT_OF_THE_LINE = "".join(
    f"CREATE TRIGGER IF NOT EXISTS coding_job_queued_{name} AFTER {event} ON tasks WHEN NEW.source = 'ArtyCode' AND NEW.status = '{QUEUED}' "
    f"BEGIN UPDATE tasks SET status = '{QUEUED_FOR_ARTY_CODE}' WHERE id = NEW.id; END;\n"
    for name, event in (("new", "INSERT"), ("again", "UPDATE OF status")))


def init():
    if not tryout_places.database() and is_damaged(DB_FILE):
        damaged_copies.append(set_aside(DB_FILE))
    with write_lock, connect() as connection:
        connection.executescript(SCHEMA)
        connection.executescript(ALLOW_CARDS_SCHEMA)
        connection.executescript(made_things.SCHEMA)
        connection.executescript(kept_changes.SCHEMA)
        connection.executescript(KEEP_CODING_JOBS_OUT_OF_THE_LINE)
        connection.execute("BEGIN IMMEDIATE")
        # Added later: plain reminders store the exact text to send, and need no model when they fire.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(schedules)")}
        if "message" not in columns:
            connection.execute("ALTER TABLE schedules ADD COLUMN message TEXT")
        if "attempts" not in columns:
            connection.execute("ALTER TABLE schedules ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
        if "job" not in columns:
            connection.execute("ALTER TABLE schedules ADD COLUMN job TEXT")
        if "shown_title" not in columns:
            connection.execute("ALTER TABLE schedules ADD COLUMN shown_title TEXT NOT NULL DEFAULT ''")
        task_columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
        for column, kind in ADDED_TASK_COLUMNS.items():
            if column not in task_columns:
                connection.execute(f"ALTER TABLE tasks ADD COLUMN {column} {kind}")
        device_columns = {row["name"] for row in connection.execute("PRAGMA table_info(approved_devices)")}
        if "remote_control" not in device_columns:
            connection.execute("ALTER TABLE approved_devices ADD COLUMN remote_control INTEGER NOT NULL DEFAULT 0")
        if "kind" not in device_columns:
            connection.execute("ALTER TABLE approved_devices ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
        announcement_columns = {row["name"] for row in connection.execute("PRAGMA table_info(announcements)")}
        if "category" not in announcement_columns:
            connection.execute(f"ALTER TABLE announcements ADD COLUMN category TEXT NOT NULL DEFAULT '{notify.OTHER}'")
        if "check_in" not in announcement_columns:
            connection.execute("ALTER TABLE announcements ADD COLUMN check_in INTEGER")
        if "card" not in announcement_columns:
            connection.execute("ALTER TABLE announcements ADD COLUMN card TEXT NOT NULL DEFAULT ''")
        if "from_outside" not in {row["name"] for row in connection.execute("PRAGMA table_info(events)")}:
            connection.execute(f"ALTER TABLE events ADD COLUMN {kept_origin.COLUMN}")
        if "turn" not in {row["name"] for row in connection.execute("PRAGMA table_info(made_by)")}:
            connection.execute("ALTER TABLE made_by ADD COLUMN turn TEXT NOT NULL DEFAULT ''")
        if "talk" not in {row["name"] for row in connection.execute("PRAGMA table_info(turns_taken)")}:
            connection.execute("ALTER TABLE turns_taken ADD COLUMN talk TEXT NOT NULL DEFAULT ''")
        connection.execute("UPDATE tasks SET status = 'queued', updated = ? WHERE status = 'running' AND source IN (?, ?)",
                           (time.time(), *VOICE_NOTE_SOURCES))
        connection.execute("UPDATE tasks SET status = status WHERE status = ? AND source = ?", (QUEUED, ARTY_CODE))


def shown_status(status: str) -> str:
    return QUEUED if status == QUEUED_FOR_ARTY_CODE else status


def _task(row) -> dict | None:
    if row is None:
        return None
    task = {**dict(row), "status": shown_status(row["status"])}
    for key in ("history", "waiting", "tools_used"):
        task[key] = json.loads(task[key]) if task[key] else None
    task["history"] = history_to_keep(task["history"])
    return task


def history_to_keep(history: dict | None) -> dict | None:
    if not isinstance(history, dict):
        return history
    return {key: value for key, value in history.items() if key not in REBUILT_EACH_RUN}


class LineIsFull(Exception):
    pass


def create_task(title: str, instructions: str, source: str, schedule_id: int | None = None, shown_title: str = "",
                chat: str = "", most_waiting: int | None = None) -> dict:
    now = time.time()
    with write_lock, connect() as connection:
        if most_waiting is not None and connection.execute(COUNT_QUEUED, (*VOICE_NOTE_SOURCES, *DONE_ELSEWHERE)).fetchone()[0] >= most_waiting:
            raise LineIsFull
        cursor = connection.execute(
            "INSERT INTO tasks (title, instructions, source, schedule_id, token, created, updated, shown_title, chat) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title[:120], instructions, source, schedule_id, secrets.token_urlsafe(24), now, now, shown_title, chat),
        )
        made_things.note(connection, "tasks")
        return get_task(cursor.lastrowid, connection)


def get_task(task_id: int, connection: sqlite3.Connection | None = None) -> dict | None:
    if connection is not None:
        return _task(connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
    with connect() as fresh:
        return _task(fresh.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())


def list_tasks(status: str = "", limit: int = 30, chat: str = "") -> list[dict]:
    in_line = (QUEUED, QUEUED_FOR_ARTY_CODE) if status == QUEUED else (status, status)
    wanted = {condition: values for condition, values in (("status IN (?, ?)", in_line), ("chat = ?", (chat,))) if any(values)}
    where = f"WHERE {' AND '.join(wanted)} " if wanted else ""
    with connect() as connection:
        rows = connection.execute(f"SELECT * FROM tasks {where}ORDER BY id DESC LIMIT ?", (*itertools.chain(*wanted.values()), limit)).fetchall()
    return [_task(row) for row in rows]


def waiting_runs(schedule_id: int) -> list[dict]:
    with connect() as connection:
        rows = connection.execute("SELECT * FROM tasks WHERE status = 'waiting' AND schedule_id = ? ORDER BY id", (schedule_id,)).fetchall()
    return [_task(row) for row in rows]


HELPER_TASK_COLUMNS = "id, shown_title, source, status, json_extract(waiting, '$.kind') AS waits_for, created"
HELPER_TASKS_QUERY = " UNION ALL ".join(
    f"SELECT * FROM (SELECT {HELPER_TASK_COLUMNS} FROM tasks WHERE {condition} AND source NOT IN (:left_out, :private_voice_note) ORDER BY id DESC LIMIT :limit)"
    for condition in ("status = 'waiting'", "status = 'running'", "status = 'done' AND updated > :finished_since",
                      "status = 'failed' AND updated > :finished_since"))


def helper_tasks_values(left_out: str, finished_since: float, limit: int) -> dict:
    return {"left_out": left_out, "private_voice_note": PRIVATE_VOICE_NOTE, "finished_since": finished_since, "limit": limit}


def helper_tasks(left_out: str, finished_since: float, limit: int) -> list[dict]:
    with connect() as connection:
        return [dict(row) for row in connection.execute(HELPER_TASKS_QUERY, helper_tasks_values(left_out, finished_since, limit))]


def update_task(task_id: int, **fields):
    if not fields:
        return
    with write_lock, connect() as connection:
        _update_task_row(connection, task_id, fields)


def _update_task_row(connection: sqlite3.Connection, task_id: int, fields: dict) -> None:
    fields = dict(fields)
    if isinstance(fields.get("result"), str):
        fields["result"] = secret_scrub.scrubbed_for_the_owner(fields["result"])
    if "history" in fields:
        fields["history"] = history_to_keep(fields["history"])
    for key in ("history", "waiting", "tools_used"):
        if key in fields and fields[key] is not None:
            fields[key] = json.dumps(fields[key], ensure_ascii=False)
    fields["updated"] = time.time()
    columns = ", ".join(f"{key} = ?" for key in fields)
    connection.execute(f"UPDATE tasks SET {columns} WHERE id = ?", (*fields.values(), task_id))


VOICE_NOTE, PRIVATE_VOICE_NOTE, PC_JOB, ARTY_CODE = "voice note", "private voice note", "on your PC", "ArtyCode"
VOICE_NOTE_SOURCES = (VOICE_NOTE, PRIVATE_VOICE_NOTE)
DONE_ELSEWHERE = (PC_JOB, ARTY_CODE)
COUNT_QUEUED = "SELECT COUNT(*) FROM tasks WHERE status = 'queued' AND source NOT IN (?, ?) AND source NOT IN (?, ?)"
SCHEDULED_SOURCE, SELF_HEAL_SOURCE = "schedule", "self-heal"
ASKED, SCHEDULED, UPKEEP = 0, 1, 2
STEP_BACK_SECONDS = 3600
TASK_CLASS = (f"CASE WHEN json_extract(waiting, '$.decision') IS NOT NULL THEN {ASKED} WHEN source = '{SCHEDULED_SOURCE}' THEN {SCHEDULED} "
              f"WHEN source = '{SELF_HEAL_SOURCE}' THEN {UPKEEP} ELSE {ASKED} END")
TASK_TURN = f"created + {STEP_BACK_SECONDS} * ({TASK_CLASS})"
NEXT_QUEUED = f"SELECT id FROM tasks WHERE status = 'queued' AND source {{}} (?, ?) AND source NOT IN (?, ?) {{}}ORDER BY front IS NULL, front DESC, {TASK_TURN}, id LIMIT 1"
VOICE_NOTES_IN_HAND = "FROM tasks WHERE status IN ('queued', 'running') AND source IN (?, ?)"


def claim_next_task(only_from: tuple[str, ...] = ()) -> dict | None:
    only = f"AND source IN ({', '.join('?' * len(only_from))}) " if only_from else ""
    with write_lock, connect() as connection:
        return _claimed(connection, NEXT_QUEUED.format("NOT IN", only), only_from)


def claim_next_voice_note() -> dict | None:
    with write_lock, connect() as connection:
        return _claimed(connection, NEXT_QUEUED.format("IN", ""))


def _claimed(connection: sqlite3.Connection, next_queued: str, only_from: tuple[str, ...] = ()) -> dict | None:
    row = connection.execute(next_queued, (*VOICE_NOTE_SOURCES, *DONE_ELSEWHERE, *only_from)).fetchone()
    if row is None:
        return None
    connection.execute("UPDATE tasks SET status = 'running', updated = ? WHERE id = ?", (time.time(), row["id"]))
    return get_task(row["id"], connection)


def _voice_notes_or_others(query: str, *values) -> list[dict]:
    with connect() as connection:
        return [_task(row) for row in connection.execute(query, (*VOICE_NOTE_SOURCES, *values))]


def interrupted_tasks() -> list[dict]:
    return _voice_notes_or_others("SELECT * FROM tasks WHERE status = 'running' AND source NOT IN (?, ?) AND source NOT IN (?, ?) ORDER BY id",
                                  *DONE_ELSEWHERE)


ANSWERED = "json_extract(waiting, '$.decision') IS NOT NULL"
HAS_A_SESSION = "json_extract(history, '$.arty_code.session') IS NOT NULL"
ASKED_WHILE_AT_WORK = "json_extract(waiting, '$.starts') IS NULL"


def claim_arty_code_task() -> dict | None:
    with write_lock, connect() as connection:
        row = connection.execute(f"SELECT id FROM tasks WHERE status = ? AND source = ? AND {ANSWERED} ORDER BY id LIMIT 1",
                                 (QUEUED_FOR_ARTY_CODE, ARTY_CODE)).fetchone()
        if row is None:
            return None
        connection.execute("UPDATE tasks SET status = 'running', updated = ? WHERE id = ?", (time.time(), row["id"]))
        return get_task(row["id"], connection)


def take_back_arty_code_task(task_id: int) -> None:
    now = time.time()
    with write_lock, _cards_connection() as connection:
        cursor = connection.execute("UPDATE tasks SET status = 'running', waiting = NULL, updated = ? "
                                    "WHERE id = ? AND source = ? AND status IN ('waiting', ?)", (now, task_id, ARTY_CODE, QUEUED_FOR_ARTY_CODE))
        if cursor.rowcount == 1:
            _withdraw_where(connection, "task_id = ?", (task_id,), now)


def unfinished_arty_code_tasks() -> list[dict]:
    with connect() as connection:
        return [_task(row) for row in connection.execute(
            f"SELECT * FROM tasks WHERE source = ? AND (status = 'running' OR status = ? AND NOT {ANSWERED} "
            f"OR status IN (?, 'waiting') AND {ASKED_WHILE_AT_WORK} OR {HAS_A_SESSION}) ORDER BY id",
            (ARTY_CODE, QUEUED_FOR_ARTY_CODE, QUEUED_FOR_ARTY_CODE))]


def note_arty_code_session(task_id: int, session: dict | None) -> None:
    with write_lock, connect() as connection:
        connection.execute("UPDATE tasks SET history = json_set(history, '$.arty_code.session', json(?)) WHERE id = ? AND source = ?",
                           (json.dumps(session), task_id, ARTY_CODE))


def remove_arty_code_tasks(chat: str) -> int:
    with write_lock, _cards_connection() as connection:
        ids = [(row["id"],) for row in connection.execute("SELECT id FROM tasks WHERE source = ? AND chat = ?", (ARTY_CODE, chat))]
        connection.executemany("UPDATE allow_cards SET text = '', task_id = NULL WHERE task_id = ?", ids)
        connection.executemany("DELETE FROM tasks WHERE id = ?", ids)
        return len(ids)


def running_voice_notes() -> list[dict]:
    return _voice_notes_or_others("SELECT * FROM tasks WHERE status = 'running' AND source IN (?, ?) ORDER BY id")


def newest_voice_notes(limit: int) -> list[dict]:
    return _voice_notes_or_others("SELECT * FROM tasks WHERE source IN (?, ?) ORDER BY id DESC LIMIT ?", limit)


def move_task_to_front(task_id: int) -> bool:
    with write_lock, connect() as connection:
        return connection.execute("UPDATE tasks SET front = ? WHERE id = ? AND status IN (?, ?) AND source NOT IN (?, ?)",
                                  (time.time(), task_id, QUEUED, QUEUED_FOR_ARTY_CODE, *VOICE_NOTE_SOURCES)).rowcount == 1


JOB_TIMES_KEPT = 20


def note_job_time(kind: str, seconds: float) -> None:
    with write_lock, connect() as connection:
        connection.execute("INSERT INTO job_times (kind, seconds) VALUES (?, ?)", (kind, seconds))
        connection.execute("DELETE FROM job_times WHERE kind = ? AND id NOT IN (SELECT id FROM job_times WHERE kind = ? ORDER BY id DESC LIMIT ?)",
                           (kind, kind, JOB_TIMES_KEPT))


def job_times() -> dict[str, list[float]]:
    times: dict[str, list[float]] = {}
    with connect() as connection:
        for row in connection.execute("SELECT kind, seconds FROM job_times"):
            times.setdefault(row["kind"], []).append(row["seconds"])
    return times


def count_voice_notes_in_hand() -> int:
    with connect() as connection:
        return connection.execute(f"SELECT COUNT(*) {VOICE_NOTES_IN_HAND}", VOICE_NOTE_SOURCES).fetchone()[0]


def voice_note_instructions_in_hand() -> set[str]:
    with connect() as connection:
        rows = connection.execute(f"SELECT instructions {VOICE_NOTES_IN_HAND}", VOICE_NOTE_SOURCES)
        return {row["instructions"] for row in rows}


def note_task_progress(task_id: int, progress: str) -> None:
    with write_lock, connect() as connection:
        connection.execute("UPDATE tasks SET result = ?, updated = ? WHERE id = ? AND status = 'running'",
                           (secret_scrub.scrubbed_for_the_owner(progress), time.time(), task_id))


def finish_running_task(task_id: int, status: str, result: str) -> bool:
    with write_lock, connect() as connection:
        cursor = connection.execute("UPDATE tasks SET status = ?, result = ?, updated = ? WHERE id = ? AND status = 'running'",
                                    (status, secret_scrub.scrubbed_for_the_owner(result), time.time(), task_id))
        return cursor.rowcount == 1


ANNOUNCEMENTS_KEPT = 500
MOST_ANNOUNCED_CHARS = 4_000
MOST_QUESTION_CHARS = 20_000
APPROVE = "approve"
CUT_MARK = "\n... [cut here]"
QUESTION_CUT_MARK = CUT_MARK + ("\nThis is too long to show here, so it can't be approved here. Open Tasks in the Android app to read all of it "
                               "and answer.")
CHECK_IN_KIND = "check_in"
OPENER_KIND = "opener"


def fitted(message: str, actions: list[str] | None) -> tuple[str, list[str] | None]:
    is_question = APPROVE in (actions or [])
    most, mark = (MOST_QUESTION_CHARS, QUESTION_CUT_MARK) if is_question else (MOST_ANNOUNCED_CHARS, CUT_MARK)
    if len(message) <= most:
        return message, actions
    return message[:most - len(mark)] + mark, [action for action in actions or [] if action != APPROVE]


def add_announcement(kind: str, title: str, message: str, task_id: int | None = None, actions: list[str] | None = None,
                     category: str = notify.OTHER, card: str = "") -> int:
    """Records something Arty told the user (reminder, task result, alert), for the apps' feeds."""
    title, message = map(secret_scrub.scrubbed_for_the_owner, (title, message))
    message, actions = fitted(message, actions)
    with write_lock, connect() as connection:
        cursor = connection.execute(
            "INSERT INTO announcements (kind, title, message, task_id, actions, created, category, card) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, title[:200], message, task_id, json.dumps(actions) if actions else None, time.time(),
             notify.known_category(category), card),
        )
        connection.execute("DELETE FROM announcements WHERE id <= ?", (cursor.lastrowid - ANNOUNCEMENTS_KEPT,))
        return cursor.lastrowid


def add_check_in_announcement(check_in_id: int, title: str, message: str, actions: list[str], category: str) -> int:
    title, message = map(secret_scrub.scrubbed_for_the_owner, (title, message))
    with write_lock, connect() as connection:
        cursor = connection.execute(
            "INSERT INTO announcements (kind, title, message, actions, created, category, check_in) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (CHECK_IN_KIND, title[:200], message[:4000], json.dumps(actions), time.time(), notify.known_category(category), check_in_id))
        connection.execute("DELETE FROM announcements WHERE check_in = ? AND id < ?", (check_in_id, cursor.lastrowid))
        connection.execute("DELETE FROM announcements WHERE id <= ?", (cursor.lastrowid - ANNOUNCEMENTS_KEPT,))
        return cursor.lastrowid


def is_announced_after(announcement_id: int, check_in_ids: tuple[int, ...]) -> bool:
    marks = ", ".join("?" * len(check_in_ids))
    with connect() as connection:
        return connection.execute(f"SELECT 1 FROM announcements WHERE id > ? AND check_in IN ({marks})", (announcement_id, *check_in_ids)).fetchone() is not None


def reword_check_in(check_in_id: int, title: str, message: str, is_over: bool = False) -> None:
    title, message = map(secret_scrub.scrubbed_for_the_owner, (title, message))
    with write_lock, connect() as connection:
        connection.execute("UPDATE announcements SET title = ?, message = ?, actions = CASE WHEN ? THEN NULL ELSE actions END WHERE check_in = ?",
                           (title, message, int(is_over), check_in_id))


def close_announcements(kind: str, title: str, message: str) -> None:
    title, message = map(secret_scrub.scrubbed_for_the_owner, (title, message))
    with write_lock, connect() as connection:
        connection.execute("UPDATE announcements SET title = ?, message = ?, actions = NULL WHERE kind = ? AND actions IS NOT NULL", (title, message, kind))


def announcement_times(kind: str) -> list[float]:
    with connect() as connection:
        return [row["created"] for row in connection.execute("SELECT created FROM announcements WHERE kind = ?", (kind,)).fetchall()]


def list_announcements(after: int = 0, limit: int = 50) -> list[dict]:
    with connect() as connection:
        if after:
            rows = connection.execute("SELECT * FROM announcements WHERE id > ? ORDER BY id LIMIT ?", (after, limit)).fetchall()
        else:
            rows = list(reversed(connection.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT ?", (limit,)).fetchall()))
    announcements = [dict(row) for row in rows]
    for item in announcements:
        item["actions"] = json.loads(item["actions"]) if item["actions"] else []
        item["check_in"] = item["check_in"] or None
    return announcements


def latest_announcement_id() -> int:
    with connect() as connection:
        return connection.execute("SELECT COALESCE(MAX(id), 0) FROM announcements").fetchone()[0]


def add_event(title: str, starts: float, ends: float, all_day: bool, repeat: str | None, location: str = "", notes: str = "") -> dict:
    """An event in Arty's own calendar. `repeat` is a cron rule for repeating events."""
    with write_lock, connect() as connection:
        cursor = connection.execute(
            "INSERT INTO events (title, starts, ends, all_day, repeat, location, notes, created, from_outside) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title[:200], starts, ends, int(all_day), repeat, location[:200], notes[:1000], time.time(), int(kept_origin.is_from_outside(connection, title, location, notes))),
        )
        made_things.note(connection, "events")
        return dict(connection.execute("SELECT * FROM events WHERE id = ?", (cursor.lastrowid,)).fetchone())


def is_from_outside(*texts: str) -> bool:
    with connect() as connection:
        return kept_origin.is_from_outside(connection, *texts)


def list_events() -> list[dict]:
    with connect() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY starts").fetchall()]


def get_event(event_id: int) -> dict | None:
    with connect() as connection:
        row = connection.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return dict(row) if row else None


def update_event(event_id: int, **fields) -> bool:
    columns = ", ".join(f"{key} = ?" for key in fields)
    with write_lock, connect() as connection, kept_changes.noting(connection, "events", [event_id]):
        return connection.execute(f"UPDATE events SET {columns} WHERE id = ?", (*fields.values(), event_id)).rowcount > 0


def take_out_event(event_id: int) -> None:
    with write_lock, connect() as connection, kept_changes.noting(connection, "events", [event_id]):
        connection.execute("DELETE FROM events WHERE id = ?", (event_id,))


def delete_event(event_id: int) -> bool:
    with write_lock, connect() as connection:
        return connection.execute("DELETE FROM events WHERE id = ?", (event_id,)).rowcount > 0


ON, ON_UNSEEN_BY_OLDER_BRAINS = 1, 2


def _schedule(row) -> dict:
    return {**dict(row), "enabled": int(row["enabled"] != 0)}


def create_schedule(title: str, instructions: str, cron: str | None, description: str, next_run: float,
                    message: str | None = None, job: dict | None = None, shown_title: str = "", enabled: int = ON) -> dict:
    with write_lock, connect() as connection:
        cursor = connection.execute(
            "INSERT INTO schedules (title, instructions, cron, description, next_run, created, message, job, shown_title, enabled) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title[:120], instructions, cron, description, next_run, time.time(), message, json.dumps(job) if job else None, shown_title, enabled),
        )
        made_things.note(connection, "schedules")
        return _schedule(connection.execute("SELECT * FROM schedules WHERE id = ?", (cursor.lastrowid,)).fetchone())


def get_schedule(schedule_id: int) -> dict | None:
    with connect() as connection:
        row = connection.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    return _schedule(row) if row else None


def delete_schedule(schedule_id: int) -> bool:
    with write_lock, connect() as connection:
        connection.execute("DELETE FROM digest_issues WHERE schedule_id = ?", (schedule_id,))
        return connection.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,)).rowcount > 0


DIGEST_ISSUES_KEPT = 10


def add_digest_issue(schedule_id: int, schedule_created: float, now: float, title: str, text: str, points: list[dict]) -> bool:
    with write_lock, connect() as connection:
        added = connection.execute(
            "INSERT INTO digest_issues (schedule_id, title, text, points, created) SELECT id, ?, ?, ?, ? FROM schedules "
            "WHERE id = ? AND created = ? AND enabled = 1",
            (*map(secret_scrub.scrubbed_for_saving, (title, text)), json.dumps(secret_scrub.scrubbed_value(points), ensure_ascii=False), now, schedule_id, schedule_created)).rowcount > 0
        connection.execute("DELETE FROM digest_issues WHERE schedule_id = ? AND id NOT IN (SELECT id FROM digest_issues "
                           "WHERE schedule_id = ? ORDER BY id DESC LIMIT ?)", (schedule_id, schedule_id, DIGEST_ISSUES_KEPT))
        return added


def digest_issues(schedule_id: int) -> list[dict]:
    with connect() as connection:
        rows = connection.execute("SELECT * FROM digest_issues WHERE schedule_id = ? ORDER BY id DESC", (schedule_id,)).fetchall()
    return [{**dict(row), "points": json.loads(row["points"])} for row in rows]


def keep_reminder_reply(conversation: str, reply: str, told: dict | None, most_kept: int) -> None:
    with write_lock, connect() as connection:
        connection.execute("DELETE FROM reminder_replies WHERE conversation = ? AND reply = ?", (conversation, reply))
        if told is not None:
            connection.execute("INSERT INTO reminder_replies (conversation, reply, told) VALUES (?, ?, ?)",
                               (conversation, reply, json.dumps(told)))
            connection.execute("DELETE FROM reminder_replies WHERE rowid NOT IN "
                               "(SELECT rowid FROM reminder_replies ORDER BY rowid DESC LIMIT ?)", (most_kept,))


def keep_asked_turns(connection: sqlite3.Connection, notes: list[tuple[str, str, str, float]], most_kept: int) -> None:
    connection.executemany("INSERT OR REPLACE INTO asked_turns (conversation, question, turn, asked) VALUES (?, ?, ?, ?)", notes)
    connection.execute("DELETE FROM asked_turns WHERE rowid NOT IN (SELECT rowid FROM asked_turns ORDER BY rowid DESC LIMIT ?)", (most_kept,))


def newest_asked_turn(besides_chat: str) -> str:
    with connect() as connection:
        row = connection.execute("SELECT turn FROM asked_turns WHERE conversation != ? ORDER BY rowid DESC LIMIT 1", (besides_chat,)).fetchone()
    return row["turn"] if row else ""


def forget_reminder_replies(conversation: str) -> int:
    with write_lock, connect() as connection:
        connection.execute("DELETE FROM asked_turns WHERE conversation = ?", (conversation,))
        return connection.execute("DELETE FROM reminder_replies WHERE conversation = ?", (conversation,)).rowcount


def reminder_reply(conversation: str, reply: str) -> dict | None:
    with connect() as connection:
        row = connection.execute("SELECT told FROM reminder_replies WHERE conversation = ? AND reply = ?", (conversation, reply)).fetchone()
    return json.loads(row["told"]) if row else None


def list_job_schedules() -> list[dict]:
    with connect() as connection:
        return [_schedule(row) for row in connection.execute("SELECT * FROM schedules WHERE job IS NOT NULL ORDER BY id").fetchall()]


def save_job(schedule_id: int, job: dict) -> bool:
    return update_schedule(schedule_id, job=json.dumps(job))


def swap_jobs(changes: list[tuple[dict, dict, dict]]) -> bool:
    with write_lock, connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        for row, job, fields in changes:
            columns = "".join(f", {key} = ?" for key in fields)
            swapped = connection.execute(f"UPDATE schedules SET job = ?{columns} WHERE id = ? AND enabled <> 0 AND next_run IS ? AND job = ?",
                                         (json.dumps(job), *fields.values(), row["id"], row["next_run"], row["job"])).rowcount
            if not swapped:
                connection.rollback()
                return False
        return True


def list_schedules(include_disabled: bool = False) -> list[dict]:
    query = "SELECT * FROM schedules" + ("" if include_disabled else " WHERE enabled <> 0") + " ORDER BY next_run"
    with connect() as connection:
        return [_schedule(row) for row in connection.execute(query).fetchall()]


def due_schedules(now: float) -> list[dict]:
    with connect() as connection:
        return [_schedule(row) for row in connection.execute("SELECT * FROM schedules WHERE enabled <> 0 AND next_run <= ?", (now,)).fetchall()]


def update_schedule(schedule_id: int, **fields) -> bool:
    columns = ", ".join(f"{key} = ?" for key in fields)
    with write_lock, connect() as connection:
        return connection.execute(f"UPDATE schedules SET {columns} WHERE id = ?", (*fields.values(), schedule_id)).rowcount > 0


def change_reminder(schedule_id: int, **fields) -> None:
    columns = ", ".join(f"{key} = ?" for key in fields)
    with write_lock, connect() as connection, kept_changes.noting(connection, "schedules", [schedule_id]):
        connection.execute(f"UPDATE schedules SET {columns} WHERE id = ?", (*fields.values(), schedule_id))


def forget_old_changes() -> None:
    with write_lock, connect() as connection:
        kept_changes.forget_old(connection, time.time())


DEVICE_TOUCH_SECONDS = 60


def add_device(name: str, address: str, key_hash: str, kind: str = "") -> int:
    with write_lock, connect() as connection:
        cursor = connection.execute("INSERT INTO approved_devices (name, address, key_hash, created, kind) VALUES (?, ?, ?, ?, ?)",
                                    (name, address, key_hash, time.time(), kind))
        return cursor.lastrowid


def active_device(key_hash: str) -> dict | None:
    with connect() as connection:
        row = connection.execute("SELECT * FROM approved_devices WHERE key_hash = ? AND revoked IS NULL", (key_hash,)).fetchone()
    if row is None:
        return None
    device = dict(row)
    if not device["last_used"] or time.time() - device["last_used"] > DEVICE_TOUCH_SECONDS:
        with write_lock, connect() as connection:
            connection.execute("UPDATE approved_devices SET last_used = ? WHERE id = ?", (time.time(), device["id"]))
    return device


def active_device_hashes() -> list[str]:
    with connect() as connection:
        return [row["key_hash"] for row in connection.execute("SELECT key_hash FROM approved_devices WHERE revoked IS NULL")]


def list_devices() -> list[dict]:
    with connect() as connection:
        rows = connection.execute("SELECT id, name, address, created, last_used, remote_control, kind FROM approved_devices "
                                  "WHERE revoked IS NULL ORDER BY created")
        return [dict(row, remote_control=bool(row["remote_control"])) for row in rows]


def set_device_remote_control(device_id: int, allowed: bool) -> bool:
    with write_lock, connect() as connection:
        cursor = connection.execute("UPDATE approved_devices SET remote_control = ? WHERE id = ? AND revoked IS NULL",
                                    (int(allowed), device_id))
        return cursor.rowcount > 0


def device_key_hash(device_id: int) -> str:
    with connect() as connection:
        row = connection.execute("SELECT key_hash FROM approved_devices WHERE id = ?", (device_id,)).fetchone()
    return row["key_hash"] if row is not None else ""


def revoke_device(device_id: int) -> bool:
    with write_lock, connect() as connection:
        cursor = connection.execute("UPDATE approved_devices SET revoked = ? WHERE id = ? AND revoked IS NULL",
                                    (time.time(), device_id))
        return cursor.rowcount > 0


CARD_PENDING = "pending"
CARD_WITHDRAWN = "withdrawn"
CARD_EXPIRED = "expired"
CARDS_KEPT = 1000


def _cards_connection() -> sqlite3.Connection:
    connection = connect()
    connection.executescript(ALLOW_CARDS_SCHEMA)
    return connection


def _card(row) -> dict | None:
    return dict(row) if row is not None else None


def keep_asked_calls(question: str, calls: str, asked: float, forget_before: float) -> None:
    with write_lock, _cards_connection() as connection:
        connection.execute("INSERT OR REPLACE INTO asked_calls (question, calls, asked) VALUES (?, ?, ?)", (question, calls, asked))
        connection.execute("DELETE FROM asked_calls WHERE asked < ?", (forget_before,))


def asked_calls_of(question: str) -> str | None:
    with _cards_connection() as connection:
        found = connection.execute("SELECT calls FROM asked_calls WHERE question = ?", (question,)).fetchone()
    return found["calls"] if found else None


def _next_card_version(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM allow_cards").fetchone()[0]


def add_allow_card(card_id: str, owner: str, kind: str, text: str, expires: float, turn: str = "",
                   task_id: int | None = None) -> dict:
    with write_lock, _cards_connection() as connection:
        return _insert_card(connection, card_id, owner, kind, text, expires, turn, task_id)


def add_task_card(card_id: str, owner: str, kind: str, text: str, expires: float, task_id: int, task_fields: dict,
                  only_while: str = "") -> dict | None:
    with write_lock, _cards_connection() as connection:
        if only_while and (get_task(task_id, connection) or {}).get("status") != only_while:
            return None
        card = _insert_card(connection, card_id, owner, kind, text, expires, "", task_id)
        _update_task_row(connection, task_id, task_fields)
        return card


def _insert_card(connection: sqlite3.Connection, card_id: str, owner: str, kind: str, text: str, expires: float, turn: str,
                 task_id: int | None) -> dict:
    version = _next_card_version(connection)
    connection.execute(
        "INSERT INTO allow_cards (id, owner, kind, turn, task_id, text, created, expires, version) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (card_id, owner, kind, turn, task_id, text, time.time(), expires, version))
    connection.execute("DELETE FROM allow_cards WHERE version <= ? AND state != ?", (version - CARDS_KEPT, CARD_PENDING))
    return _card(connection.execute("SELECT * FROM allow_cards WHERE id = ?", (card_id,)).fetchone())


def get_allow_card(card_id: str) -> dict | None:
    with _cards_connection() as connection:
        return _card(connection.execute("SELECT * FROM allow_cards WHERE id = ?", (card_id,)).fetchone())


def _close_card(connection: sqlite3.Connection, card_id: str, owner: str, state: str, answered_by: str, answer_key: str,
                now: float) -> bool:
    cursor = connection.execute(
        "UPDATE allow_cards SET state = ?, answered_by = ?, answer_key = ?, closed = ?, version = ? "
        "WHERE id = ? AND owner = ? AND state = ? AND expires > ?",
        (state, answered_by, answer_key, now, _next_card_version(connection), card_id, owner, CARD_PENDING, now))
    return cursor.rowcount == 1


def close_allow_card(card_id: str, owner: str, state: str, answered_by: str, answer_key: str = "") -> bool:
    with write_lock, _cards_connection() as connection:
        return _close_card(connection, card_id, owner, state, answered_by, answer_key, time.time())


def _withdraw_where(connection: sqlite3.Connection, condition: str, values: tuple, now: float) -> int:
    ids = [row["id"] for row in connection.execute(
        f"SELECT id FROM allow_cards WHERE state = ? AND {condition} ORDER BY created", (CARD_PENDING, *values))]
    for card_id in ids:
        connection.execute("UPDATE allow_cards SET state = ?, closed = ?, version = ? WHERE id = ? AND state = ?",
                           (CARD_WITHDRAWN, now, _next_card_version(connection), card_id, CARD_PENDING))
    return len(ids)


def withdraw_turn_cards(turn: str) -> int:
    if not turn:
        return 0
    with write_lock, _cards_connection() as connection:
        return _withdraw_where(connection, "turn = ?", (turn,), time.time())


def withdraw_owner_cards(owner: str, kind: str) -> int:
    with write_lock, _cards_connection() as connection:
        return _withdraw_where(connection, "owner = ? AND kind = ?", (owner, kind), time.time())


def expire_allow_cards(not_run_history: Callable[[dict], dict | None], task_result: str) -> list[dict]:
    now = time.time()
    with write_lock, _cards_connection() as connection:
        ids = [row["id"] for row in connection.execute(
            "SELECT id FROM allow_cards WHERE state = ? AND expires <= ?", (CARD_PENDING, now))]
        expired = []
        for card_id in ids:
            connection.execute("UPDATE allow_cards SET state = ?, closed = ?, version = ? WHERE id = ? AND state = ?",
                               (CARD_EXPIRED, now, _next_card_version(connection), card_id, CARD_PENDING))
            card = _card(connection.execute("SELECT * FROM allow_cards WHERE id = ?", (card_id,)).fetchone())
            _end_task_waiting_on(connection, card, not_run_history, task_result)
            expired.append(card)
        return expired


def _end_task_waiting_on(connection: sqlite3.Connection, card: dict, not_run_history: Callable[[dict], dict | None],
                         task_result: str) -> None:
    task = get_task(card["task_id"], connection) if card["task_id"] is not None else None
    if task is None or task["status"] != "waiting" or (task["waiting"] or {}).get("card") != card["id"]:
        return
    history = not_run_history(task)
    kept = json.dumps(history_to_keep(history), ensure_ascii=False) if history is not None else None
    connection.execute("UPDATE tasks SET status = 'cancelled', waiting = NULL, history = COALESCE(?, history), result = ?, "
                       "updated = ? WHERE id = ? AND status = 'waiting'", (kept, task_result, time.time(), task["id"]))


def allow_cards_after(version: int, owner: str, limit: int = 100) -> list[dict]:
    with _cards_connection() as connection:
        rows = connection.execute("SELECT * FROM allow_cards WHERE version > ? AND owner = ? ORDER BY version LIMIT ?",
                                  (version, owner, limit)).fetchall()
    return [_card(row) for row in rows]


def pending_allow_cards(owner: str, limit: int = 100) -> list[dict]:
    with _cards_connection() as connection:
        rows = connection.execute("SELECT * FROM allow_cards WHERE owner = ? AND state = ? AND expires > ? ORDER BY created LIMIT ?",
                                  (owner, CARD_PENDING, time.time(), limit)).fetchall()
    return [_card(row) for row in rows]


def latest_allow_card_version() -> int:
    with _cards_connection() as connection:
        return connection.execute("SELECT COALESCE(MAX(version), 0) FROM allow_cards").fetchone()[0]


def newest_card_for(owner: str, kind: str, text: str) -> dict | None:
    with _cards_connection() as connection:
        return _card(connection.execute(
            "SELECT * FROM allow_cards WHERE owner = ? AND kind = ? AND text = ? ORDER BY created DESC, version DESC LIMIT 1",
            (owner, kind, text)).fetchone())


def newest_turn_card(turn: str) -> dict | None:
    with _cards_connection() as connection:
        return _card(connection.execute("SELECT * FROM allow_cards WHERE turn = ? ORDER BY version DESC LIMIT 1", (turn,)).fetchone())


def turns_with_a_waiting_card(kind: str) -> set[str]:
    with _cards_connection() as connection:
        return {row["turn"] for row in connection.execute(
            "SELECT turn FROM allow_cards WHERE kind = ? AND state = ? AND expires > ? AND turn != ''",
            (kind, CARD_PENDING, time.time()))}


def newest_task_card(task_id: int) -> dict | None:
    with _cards_connection() as connection:
        return _card(connection.execute(
            "SELECT * FROM allow_cards WHERE task_id = ? ORDER BY version DESC LIMIT 1", (task_id,)).fetchone())


def answer_task_card(task_id: int, card_id: str, owner: str, state: str, answered_by: str, waiting: dict) -> bool:
    now = time.time()
    with write_lock, _cards_connection() as connection:
        if not _close_card(connection, card_id, owner, state, answered_by, "", now):
            return False
        cursor = connection.execute("UPDATE tasks SET status = 'queued', waiting = ?, updated = ? WHERE id = ? AND status = 'waiting'",
                                    (json.dumps(waiting, ensure_ascii=False), now, task_id))
        if cursor.rowcount != 1:
            connection.rollback()
            return False
        return True


def answer_waiting_task(task_id: int, waiting: dict) -> bool:
    with write_lock, _cards_connection() as connection:
        cursor = connection.execute("UPDATE tasks SET status = 'queued', waiting = ?, updated = ? WHERE id = ? AND status = 'waiting'",
                                    (json.dumps(waiting, ensure_ascii=False), time.time(), task_id))
        return cursor.rowcount == 1


def cancel_task(task_id: int, history: dict | None) -> bool:
    now = time.time()
    kept = json.dumps(history_to_keep(history), ensure_ascii=False) if history is not None else None
    with write_lock, _cards_connection() as connection:
        cursor = connection.execute(
            "UPDATE tasks SET status = 'cancelled', waiting = NULL, history = COALESCE(?, history), updated = ? "
            "WHERE id = ? AND status NOT IN ('done', 'failed', 'cancelled')", (kept, now, task_id))
        if cursor.rowcount != 1:
            return False
        _withdraw_where(connection, "task_id = ?", (task_id,), now)
        return True


def end_task(task_id: int, status: str, result: str, while_in: tuple) -> bool:
    now = time.time()
    while_in = (*while_in, QUEUED_FOR_ARTY_CODE) if QUEUED in while_in else while_in
    with write_lock, _cards_connection() as connection:
        cursor = connection.execute(
            f"UPDATE tasks SET status = ?, waiting = NULL, result = ?, updated = ? WHERE id = ? AND status IN ({', '.join('?' * len(while_in))})",
            (status, secret_scrub.scrubbed_for_the_owner(result), now, task_id, *while_in))
        if cursor.rowcount != 1:
            return False
        _withdraw_where(connection, "task_id = ?", (task_id,), now)
        return True
