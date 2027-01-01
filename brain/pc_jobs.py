import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass

import allow_cards
import announcements
import archive
import connections
import device_presence
import held_actions
import helper_jobs
import notify
import online_typed
import policy
import remote_sessions
import secret_scrub
import store
import turn_limits
from api_support import ApiError
from native_calls import declined_reply
from steering import task_links

log = logging.getLogger("brain.pc_jobs")

SCHEMA = """
CREATE TABLE IF NOT EXISTS pcs (id TEXT PRIMARY KEY, name TEXT NOT NULL, heard REAL NOT NULL);
CREATE TABLE IF NOT EXISTS pc_jobs (
  task_id INTEGER PRIMARY KEY, pc TEXT NOT NULL, pc_name TEXT NOT NULL, chat TEXT NOT NULL DEFAULT '', asked_by TEXT NOT NULL,
  asked_on TEXT NOT NULL, may_wait INTEGER NOT NULL DEFAULT 0, began REAL, steps TEXT NOT NULL DEFAULT '[]',
  turns TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS pc_jobs_chat ON pc_jobs(chat);
"""
TOOL = "pc_job"
CARD_TOOL = "pc_step"
HOUR, DAY = 3600, 24 * 3600
HERE_SECONDS = 60
LOST_SECONDS = 180
NOTE_EVERY_SECONDS = 30
RECHECK_SECONDS = 5
LONGEST_WAIT_HOURS = 12
FORGET_PC_DAYS = 30
MOST_OPEN = 10
MOST_LISTED = 30
MOST_STEPS = 60
STEP_CHARS = 200
TASK_CHARS = 4000
RESULT_CHARS = 20_000
MAX_BODY_BYTES = 1024 * 1024
QUESTION_CHARS = 2000
WAITING_FOR_PC, RUNNING, NEEDS_YES, DONE, FAILED, CANCELLED = "waiting_for_pc", "running", "needs_yes", "done", "failed", "cancelled"
STEP_STATES = ("running", "done", "failed")
OPEN_STATUSES = ("queued", "running", "waiting")
OPEN = "t.status IN ('queued', 'running', 'waiting')"
JOB = ("SELECT t.id, t.title, t.instructions, t.status, t.waiting, t.result, t.created, p.pc, p.pc_name, p.chat, p.asked_by, p.asked_on, "
       "p.may_wait, p.began, p.steps, p.turns FROM tasks t JOIN pc_jobs p ON p.task_id = t.id")

MAY_NOT_CONTROL = "This device may not use jobs on your PC. Turn on remote control for it under Approved devices first."
NO_PC = "No PC takes jobs yet. Open Arty on the PC and turn on jobs from your other devices there."
NO_SUCH_PC = "There's no PC with that id."
WHICH_PC = "You have more than one PC, so say which: {names}."
PC_AWAY = "{pc} is off or asleep, or Arty isn't open on it. Nothing was started. I can start it when {pc} is back."
PRIVATE = "This is a private chat, where nothing is kept, so it can't go to your PC. Ask in a normal chat."
TOO_MANY = f"{MOST_OPEN} jobs for your PC are open already. Wait for one to finish or cancel one."
NOT_THEIR_OWN = "Only what you typed yourself can start a job on your PC."
BAD_TASK = f"task must be text of at most {TASK_CHARS} characters"
BAD_QUESTION = f"text must say what needs a yes, in at most {QUESTION_CHARS} characters"
BAD_STEPS = f"steps must be a list of at most {MOST_STEPS} steps, each with text and a state: {', '.join(STEP_STATES)}"
BAD_ENDING = "send ok (true or false) and result (text)"
OWN_ID = re.compile(r"[\w-]{16,100}")
PC_ID_CHARS = 16
NAME_NEEDED = "with Arty's own key, send the PC's name in name"
OWN_ID_NEEDED = "with Arty's own key, send pc_id: 16 to 100 random letters and digits this PC made once and keeps to itself"
NO_SUCH_JOB = "no such job"
NOT_THIS_PC = "that job is for another PC"
NOT_OPEN = "that job is over ({state}), so stop working on it"
NOT_BEGUN = "that job hasn't been started; start it first"
NOT_TO_START = "that job was already started, or is over"
NOT_RUNNING = "that job isn't running, so it can't ask for a yes"

SENT = "Sent to {pc}. It hasn't started yet."
AWAY_WAITS = ("{pc} is off or asleep, or Arty isn't open on it. Nothing has started. It starts when {pc} is back, "
              f"within {LONGEST_WAIT_HOURS} hours of asking.")
AWAY = "{pc} is off or asleep, or Arty isn't open on it. Nothing has started."
WORKS = "{pc} is working on it."
QUIET = "{pc} has stopped answering, so I can't say how far it is."
ASKS = "{pc} needs your yes to go on."
ENDED = {DONE: "Done on {pc}.", FAILED: "It didn't work on {pc}.", CANCELLED: "Cancelled."}
WENT_AWAY = "Not started: {pc} went away before it began. Nothing was done. Ask again and I can wait for it."
WAITED_TOO_LONG = f"Not started: {{pc}} didn't come back within {LONGEST_WAIT_HOURS} hours. Nothing was done."
LOST = "{pc} stopped answering while it worked on this, so I can't say whether it was finished. Check there before you ask again."
STARTED_OVER = "Arty was closed on {pc} while it worked on this, so I can't say whether it was finished. Check there before you ask again."
PC_REMOVED = "{pc} was removed from your devices, so this stopped. If it had begun, check what was done."
ASKER_REMOVED = "Not started: the device that asked for this was removed. Nothing was done."
NO_RESULT = "{pc} says it is finished, but sent no result."
NO_REASON = "{pc} says it didn't work, but not why."

_started = time.time()
_lock = threading.Lock()
_asking = threading.Lock()
_heard: dict[str, float] = {}


@dataclass(frozen=True)
class Pc:
    id: str
    name: str

    @property
    def is_here(self) -> bool:
        return time.time() - heard_at(self.id) < HERE_SECONDS


def init() -> None:
    with store.write_lock, connect():
        pass


def connect():
    connection = store.connect()
    connection.executescript(SCHEMA)
    return connection


def heard_at(pc_id: str) -> float:
    with _lock:
        if pc_id in _heard:
            return _heard[pc_id]
    return saved_heard_at(pc_id)


def saved_heard_at(pc_id: str) -> float:
    with connect() as connection:
        row = connection.execute("SELECT heard FROM pcs WHERE id = ?", (pc_id,)).fetchone()
    return row["heard"] if row is not None else 0.0


def is_silent_for(pc_id: str, seconds: float) -> bool:
    return time.time() - max(heard_at(pc_id), _started) > seconds


def note_heard(pc: Pc) -> None:
    now, before = time.time(), heard_at(pc.id)
    with _lock:
        _heard[pc.id] = now
    if now - saved_heard_at(pc.id) >= NOTE_EVERY_SECONDS:
        with store.write_lock, connect() as connection:
            connection.execute("INSERT INTO pcs (id, name, heard) SELECT ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM approved_devices WHERE "
                               "'device:' || id = ? AND revoked IS NOT NULL) ON CONFLICT(id) DO UPDATE SET name = ?, heard = ?",
                               (pc.id, pc.name, now, pc.id, pc.name, now))
    if now - before >= HERE_SECONDS:
        allow_cards.tell_followers()


def own_pc_id(caller: remote_sessions.Caller, own_id) -> str:
    if caller.key_id != remote_sessions.MAIN_KEY_ID:
        return caller.key_id
    if not isinstance(own_id, str) or not OWN_ID.fullmatch(own_id):
        raise ApiError(400, OWN_ID_NEEDED)
    return f"{remote_sessions.MAIN_KEY_ID}:{hashlib.sha256(own_id.encode()).hexdigest()[:PC_ID_CHARS]}"


def pc_of(caller: remote_sessions.Caller, own_id, name) -> Pc:
    pc_id = own_pc_id(caller, own_id)
    if caller.key_id != remote_sessions.MAIN_KEY_ID:
        return Pc(pc_id, caller.name)
    named = remote_sessions.label(name)
    if not named:
        raise ApiError(400, NAME_NEEDED)
    return Pc(pc_id, named)


def known_pcs() -> list[Pc]:
    with connect() as connection:
        rows = connection.execute("SELECT id, name FROM pcs WHERE heard > ? ORDER BY name, id", (time.time() - FORGET_PC_DAYS * DAY,)).fetchall()
    return [Pc(row["id"], row["name"]) for row in rows]


def chosen_pc(pc_id: str) -> Pc:
    pcs = known_pcs()
    if not pcs:
        raise ApiError(409, NO_PC)
    if pc_id:
        found = next((pc for pc in pcs if pc.id == pc_id), None)
        if found is None:
            raise ApiError(404, NO_SUCH_PC)
        return found
    if len(pcs) > 1:
        raise ApiError(409, WHICH_PC.format(names=", ".join(pc.name for pc in pcs)))
    return pcs[0]


def rows_where(condition: str, values: tuple = (), order: str = "t.id") -> list[dict]:
    with connect() as connection:
        rows = connection.execute(f"{JOB} WHERE {condition} ORDER BY {order}", values).fetchall()
    return [dict(row) for row in rows]


def job(job_id: int) -> dict:
    found = rows_where("t.id = ?", (job_id,))
    if not found:
        raise ApiError(404, NO_SUCH_JOB)
    return found[0]


def job_on(caller: remote_sessions.Caller, own_id, job_id: int) -> dict:
    found = job(job_id)
    if found["pc"] != own_pc_id(caller, own_id):
        raise ApiError(403, NOT_THIS_PC)
    note_heard(Pc(found["pc"], found["pc_name"]))
    return found


def state_of(row: dict) -> str:
    if row["status"] == "queued":
        return WAITING_FOR_PC if row["began"] is None else RUNNING
    return NEEDS_YES if row["status"] == "waiting" else row["status"]


def line_of(row: dict, state: str, is_here: bool) -> str:
    if state == WAITING_FOR_PC:
        words = SENT if is_here else AWAY_WAITS if row["may_wait"] else AWAY
    elif state == RUNNING:
        words = WORKS if is_here else QUIET
    else:
        words = ASKS if state == NEEDS_YES else ENDED[state]
    return words.format(pc=row["pc_name"])


def card_of(row: dict, asker: device_presence.Device | None) -> dict | None:
    card_id = json.loads(row["waiting"] or "{}").get("card") if row["status"] == "waiting" else None
    card = store.get_allow_card(card_id) if card_id else None
    return device_presence.with_offers([allow_cards.public(card)], asker)[0] if card is not None else None


def view(row: dict, asker: device_presence.Device | None = None) -> dict:
    state, is_here = state_of(row), Pc(row["pc"], row["pc_name"]).is_here
    shown = {"id": row["id"], "task": row["instructions"], "state": state, "line": line_of(row, state, is_here),
             "pc": {"id": row["pc"], "name": row["pc_name"], "here": is_here}, "asked_on": row["asked_on"], "created": row["created"],
             "steps": json.loads(row["steps"]), "card": card_of(row, asker), "result": row["result"]}
    return {**shown, "seen": hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()[:16]}


def refuse_without_control(caller: remote_sessions.Caller) -> None:
    if not caller.may_control:
        raise ApiError(403, MAY_NOT_CONTROL)


def refuse_to_decide(caller: remote_sessions.Caller, task_id: int) -> None:
    task = store.get_task(task_id)
    if task is not None and task["source"] in store.DONE_ELSEWHERE:
        refuse_without_control(caller)


def asked_again(row: dict, turn: str, may_wait: bool) -> dict:
    turns = json.loads(row["turns"])
    if turn and turn not in turns:
        turns.append(turn)
    with store.write_lock, connect() as connection:
        connection.execute("UPDATE pc_jobs SET may_wait = MAX(may_wait, ?), turns = ? WHERE task_id = ?",
                           (int(may_wait), json.dumps(turns), row["id"]))
    return job(row["id"])


def ask(config: dict, caller: remote_sessions.Caller, text: str, chat: str, may_wait: bool, pc_id: str = "", turn: str = "") -> dict | None:
    refuse_without_control(caller)
    if not text or len(text) > TASK_CHARS:
        raise ApiError(400, BAD_TASK)
    if declined := declined_reply(config, text):
        raise ApiError(400, declined)
    sweep()
    with _asking:
        return ask_once(caller, text, chat, may_wait, pc_id, turn)


def ask_once(caller: remote_sessions.Caller, text: str, chat: str, may_wait: bool, pc_id: str, turn: str) -> dict | None:
    if turn and (asked := rows_where("EXISTS (SELECT 1 FROM json_each(p.turns) WHERE value = ?)", (turn,))):
        return asked_again(asked[0], turn, may_wait)
    pc = chosen_pc(pc_id)
    if not pc.is_here and not may_wait:
        return None
    still_open = rows_where(OPEN)
    same = next((row for row in still_open if (row["instructions"], row["chat"], row["pc"]) == (text, chat, pc.id)
                 and (not turn or state_of(row) == WAITING_FOR_PC)), None)
    if same is not None:
        return asked_again(same, turn, may_wait)
    if len(still_open) >= MOST_OPEN:
        raise ApiError(409, TOO_MANY)
    task = store.create_task(text, text, store.PC_JOB, shown_title=helper_jobs.own_title("", text))
    with store.write_lock, connect() as connection:
        connection.execute("INSERT INTO pc_jobs (task_id, pc, pc_name, chat, asked_by, asked_on, may_wait, turns) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (task["id"], pc.id, pc.name, chat, caller.key_id, caller.name, int(may_wait),
                            json.dumps([turn] if turn else [])))
    log.info("job %s goes to a PC that is %s", task["id"], "here" if pc.is_here else "away")
    allow_cards.tell_followers()
    return job(task["id"])


def end(row: dict, status: str, words: str) -> bool:
    if not store.end_task(row["id"], status, words, OPEN_STATUSES if row["began"] is not None else ("queued",)):
        return False
    allow_cards.announce_task_withdrawn(row["id"])
    log.info("job %s on a PC ended: %s", row["id"], status)
    notify.send(f"Arty: {row['title']}", words, category=notify.TASKS)
    return True


def end_unfinished(row: dict, words: str) -> None:
    end(row, CANCELLED if row["began"] is None else FAILED, words.format(pc=row["pc_name"]))


def sweep() -> None:
    now = time.time()
    for row in rows_where(OPEN):
        if row["began"] is not None:
            if is_silent_for(row["pc"], LOST_SECONDS):
                end_unfinished(row, LOST)
        elif row["may_wait"]:
            if now - row["created"] > LONGEST_WAIT_HOURS * HOUR:
                end_unfinished(row, WAITED_TOO_LONG)
        elif is_silent_for(row["pc"], HERE_SECONDS) and now - row["created"] > HERE_SECONDS:
            end_unfinished(row, WENT_AWAY)


def sweep_or_log() -> None:
    try:
        sweep()
    except Exception:
        log.exception("couldn't look over the jobs for a PC")


def forget_device(key_id: str) -> None:
    for row in rows_where(OPEN):
        if row["pc"] == key_id:
            end_unfinished(row, PC_REMOVED)
        elif row["asked_by"] == key_id and row["began"] is None:
            end_unfinished(row, ASKER_REMOVED)
    with store.write_lock, connect() as connection:
        connection.execute("DELETE FROM pcs WHERE id = ?", (key_id,))


def is_at_work_for(chat: str) -> bool:
    return bool(chat) and bool(rows_where(f"{OPEN} AND p.began IS NOT NULL AND p.chat = ?", (chat,)))


def forget_chat(chat: str) -> int:
    ids = [(row["id"],) for row in rows_where("p.chat = ?", (chat,))] if chat else []
    if ids:
        with store.write_lock, connect() as connection:
            connection.executemany("UPDATE allow_cards SET text = '', task_id = NULL WHERE task_id = ?", ids)
            connection.executemany("DELETE FROM pc_jobs WHERE task_id = ?", ids)
            connection.executemany("DELETE FROM tasks WHERE id = ?", ids)
        allow_cards.tell_followers()
    return len(ids)


def wait_until(look, wait: float):
    deadline = time.monotonic() + wait
    with allow_cards.changed:
        while True:
            found, is_news = look()
            remaining = deadline - time.monotonic()
            if is_news or remaining <= 0:
                return found
            allow_cards.changed.wait(min(remaining, RECHECK_SECONDS))


def follow(job_id: int, seen: str, wait: float, asker: device_presence.Device | None) -> dict:
    def look():
        shown = view(job(job_id), asker)
        return shown, shown["seen"] != seen
    sweep()
    return wait_until(look, wait)


def next_for(pc: Pc, wait: float) -> dict:
    note_heard(pc)
    for left in rows_where(f"{OPEN} AND p.began IS NOT NULL AND p.pc = ?", (pc.id,)):
        end_unfinished(left, STARTED_OVER)
    sweep()

    def look():
        found = rows_where("t.status = 'queued' AND p.began IS NULL AND p.pc = ?", (pc.id,))
        return (view(found[0]) if found else None), bool(found)
    waiting = wait_until(look, wait)
    note_heard(pc)
    return {"job": waiting}


def start(row: dict) -> dict:
    with archive.in_chat(row["chat"]), store.write_lock, connect() as connection:
        began = connection.execute("UPDATE pc_jobs SET began = ? WHERE task_id = ? AND began IS NULL AND EXISTS "
                                   "(SELECT 1 FROM tasks WHERE id = task_id AND status = 'queued')", (time.time(), row["id"])).rowcount
        if began:
            connection.execute("UPDATE tasks SET status = 'running', updated = ? WHERE id = ?", (time.time(), row["id"]))
    if not began:
        raise ApiError(409, NOT_TO_START)
    allow_cards.tell_followers()
    return view(job(row["id"]))


def cleaned_steps(steps) -> list[dict]:
    if not isinstance(steps, list) or len(steps) > MOST_STEPS:
        raise ApiError(400, BAD_STEPS)
    if not all(isinstance(step, dict) and isinstance(step.get("text"), str) and step.get("state") in STEP_STATES for step in steps):
        raise ApiError(400, BAD_STEPS)
    return [{"text": held_actions.scrubbed_result(" ".join(step["text"].split()))[:STEP_CHARS], "state": step["state"]} for step in steps]


def refuse_unless_begun(row: dict) -> None:
    if state_of(row) == WAITING_FOR_PC:
        raise ApiError(409, NOT_BEGUN)
    if state_of(row) in (DONE, FAILED, CANCELLED):
        raise ApiError(409, NOT_OPEN.format(state=state_of(row)))


def show_steps(row: dict, body: dict) -> dict:
    refuse_unless_begun(row)
    if "steps" in body:
        with store.write_lock, connect() as connection:
            connection.execute("UPDATE pc_jobs SET steps = ? WHERE task_id = ?",
                               (json.dumps(secret_scrub.scrubbed_value(cleaned_steps(body["steps"])), ensure_ascii=False), row["id"]))
        allow_cards.tell_followers()
    return {"state": state_of(row)}


def ask_for_a_yes(row: dict, text) -> dict:
    refuse_unless_begun(row)
    if not isinstance(text, str) or not text.strip() or len(text) > QUESTION_CHARS:
        raise ApiError(400, BAD_QUESTION)
    message = policy.with_marks(f"On {row['pc_name']}: {text.strip()}")
    waiting = json.loads(row["waiting"] or "{}")
    if waiting.get("message") == message:
        return {"card": waiting["card"]}
    card = allow_cards.hold_task_on_card(row["id"], {"kind": "approval", "message": message, "call": {"name": CARD_TOOL}},
                                         only_while="running", status="waiting") if row["status"] == "running" else ""
    if not card:
        raise ApiError(409, NOT_RUNNING)
    buttons = task_links(store.get_task(row["id"]), [("Approve", "approve"), ("Deny", "deny"), ("Cancel task", "cancel")])
    notify.send(f"Arty wants approval (task #{row['id']})", message, buttons, urgent=True, category=notify.APPROVALS)
    return {"card": card}


def carry_on_after(row: dict, card_id: str) -> None:
    with store.write_lock, connect() as connection:
        connection.execute("UPDATE tasks SET status = 'running', waiting = NULL, updated = ? WHERE id = ? AND status = 'queued' "
                           "AND json_extract(waiting, '$.card') = ?", (time.time(), row["id"], card_id))


def answer_to_card(row: dict, card_id: str, wait: float) -> dict:
    card = store.get_allow_card(card_id) if allow_cards.is_card_id(card_id) else None
    if card is None or card["task_id"] != row["id"]:
        raise ApiError(404, allow_cards.NO_SUCH_CARD)

    allow_cards.expire_due()

    def look():
        found = store.get_allow_card(card_id)
        return found, found is None or found["state"] != allow_cards.PENDING
    settled = wait_until(look, wait)
    note_heard(Pc(row["pc"], row["pc_name"]))
    if settled is None:
        raise ApiError(404, allow_cards.NO_SUCH_CARD)
    carry_on_after(row, card_id)
    allowed = settled["state"] == allow_cards.ALLOWED and state_of(job(row["id"])) == RUNNING
    return {"state": settled["state"], "allowed": allowed, "line": allow_cards.closed_line(settled)}


def finish(row: dict, body: dict) -> dict:
    ok, result = body.get("ok"), body.get("result", "")
    if not isinstance(ok, bool) or not isinstance(result, str):
        raise ApiError(400, BAD_ENDING)
    if state_of(row) in (DONE, FAILED) and (state_of(row) == DONE) == ok:
        return view(row)
    refuse_unless_begun(row)
    said = held_actions.scrubbed_result(result.strip())[:RESULT_CHARS]
    words = said or (NO_RESULT if ok else NO_REASON).format(pc=row["pc_name"])
    with archive.in_chat(row["chat"]):
        if not end(row, DONE if ok else FAILED, words):
            raise ApiError(409, NOT_OPEN.format(state=state_of(job(row["id"]))))
        archive.archive_turn(connections.load_config(), f"[on {row['pc_name']}] {row['instructions']}", words, [TOOL])
    return view(job(row["id"]))


def asked_from_app(caller: remote_sessions.Caller, body: dict, chat_id: str, turn: str) -> tuple[int, dict]:
    if turn_limits.requested(body).private:
        raise ApiError(403, PRIVATE)
    if online_typed.is_marked_not_their_own(body):
        raise ApiError(403, NOT_THEIR_OWN)
    text, pc_id = body.get("task"), body.get("pc", "")
    if not isinstance(text, str) or not isinstance(pc_id, str):
        raise ApiError(400, BAD_TASK)
    chat = archive.chat_key(chat_id)
    with archive.in_chat(chat):
        made = ask(connections.load_config(), caller, text.strip(), chat, body.get("wait") is True, pc_id, turn)
    if made is not None:
        return 201, view(made, device_presence.device_of(caller, body.get("via")))
    pc = chosen_pc(pc_id)
    return 409, {"error": {"message": PC_AWAY.format(pc=pc.name), "type": "pc_away"}, "can_wait": True, "pc": {"id": pc.id, "name": pc.name}}


def first(query: dict, name: str) -> str:
    return (query.get(name) or [""])[0]


def get(rest: list[str], query: dict, caller: remote_sessions.Caller, chat_id: str) -> tuple[int, dict] | None:
    wait, asker = announcements.wait_seconds(first(query, "wait") or 0), device_presence.device_of(caller, first(query, "via"))
    if not rest:
        sweep()
        condition, values = ("p.chat = ?", (archive.chat_key(chat_id),)) if chat_id else ("1", ())
        return 200, {"jobs": [view(row, asker) for row in rows_where(condition, values, f"t.id DESC LIMIT {MOST_LISTED}")]}
    if rest == ["pcs"]:
        return 200, {"pcs": [{"id": pc.id, "name": pc.name, "here": pc.is_here} for pc in known_pcs()]}
    if rest == ["next"]:
        return 200, next_for(pc_of(caller, first(query, "pc_id"), first(query, "name")), min(wait, remote_sessions.MAX_WAIT_SECONDS))
    if len(rest) == 1 and rest[0].isdigit():
        return 200, follow(int(rest[0]), first(query, "seen"), wait, asker)
    if len(rest) == 2 and rest[0].isdigit() and rest[1] == "answer":
        row = job_on(caller, first(query, "pc_id"), int(rest[0]))
        return 200, answer_to_card(row, first(query, "card"), min(wait, remote_sessions.MAX_WAIT_SECONDS))
    return None


def post(rest: list[str], body: dict, caller: remote_sessions.Caller, chat_id: str, turn: str) -> tuple[int, dict] | None:
    if not rest:
        return asked_from_app(caller, body, chat_id, turn)
    if len(rest) != 2 or not rest[0].isdigit():
        return None
    actions = {"start": start, "steps": lambda row: show_steps(row, body),
               "ask": lambda row: ask_for_a_yes(row, body.get("text")), "finish": lambda row: finish(row, body)}
    return (200, actions[rest[1]](job_on(caller, body.get("pc_id"), int(rest[0])))) if rest[1] in actions else None


def answer(method: str, rest: list[str], query: dict, body: dict, caller: remote_sessions.Caller, chat_id: str,
           turn: str = "") -> tuple[int, dict]:
    refuse_without_control(caller)
    found = get(rest, query, caller, chat_id) if method == "GET" else post(rest, body, caller, chat_id, turn)
    if found is None:
        raise ApiError(404, "not found")
    return found
