import contextlib
import contextvars
import hashlib
import json
import logging
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

import known_tools
import secret_scrub
import store
import tool_outcome
import turn_limits

log = logging.getLogger("brain")

BEGAN, ENDED, STOPPED, FAILED = "began", "ended", "stopped", "failed"
GONE = "gone"
STARTED, DONE, TRIED, HELD, HANDED = "started", "done", "tried", "held", "handed"
NOTHING_CHANGED = ""
CHANGE_STATES = (STARTED, DONE, TRIED, HELD, HANDED)
HOW_IT_WENT = {tool_outcome.CHANGED: DONE, tool_outcome.NOTHING_CHANGED: NOTHING_CHANGED, tool_outcome.UNSURE: TRIED}
CANT_BE_READ = (ValueError, TypeError, KeyError)
KEEP_SECONDS = 7 * 24 * 3600
SWEEP_EVERY_SECONDS = 3600
WAIT_SECONDS = 0.2
WAIT_BEFORE_A_CHANGE_SECONDS = 2.0
PAUSE_AFTER_A_FAILURE_SECONDS = 5.0
ID_CHARS = 32
MOST_READ_FOR_A_LINE = 2000
JOB_OWNER = "background task"
ON_THE_PHONE = "phone_"
ANSWERS_OF_CODE = frozenset({"abilities", "calculator", "cant_do", "greeting"})
MOST_ASKED_KEPT = 1000
LOOK_UP = "SELECT * FROM turns_taken WHERE id = ?"
SAVE = ("INSERT INTO turns_taken (id, owner, chat, asked, state, began, ended, answer_in, changes, talk) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET state = excluded.state, began = excluded.began, ended = excluded.ended, "
        "answer_in = excluded.answer_in, changes = excluded.changes, talk = excluded.talk")
ASKED_LAST = "SELECT question, turn, asked FROM asked_turns WHERE conversation = ?"
BEGAN_LATER = "SELECT 1 FROM turns_taken WHERE chat = ? AND began > ? AND id <> ? LIMIT 1"
KEEP_THE_BARE_ID = "INSERT OR IGNORE INTO turns_taken (id, owner, chat, asked, state, began) VALUES (?, '', '', '', ?, ?)"
FORGET_ALL_BUT_THE_ID = ("UPDATE turns_taken SET owner = '', chat = '', asked = '', state = ?, began = ?, ended = NULL, answer_in = '', "
                         "changes = '[]', talk = '' WHERE chat = ?")
WHY = {BEGAN: "This was cut off before I finished it", FAILED: "Something went wrong before I finished this",
       STOPPED: "You stopped this before I finished it", ENDED: "I finished this earlier but its answer isn't kept"}
NOT_AGAIN = "{why}, so I haven't run it again"
ALREADY_DONE = "already done: {done}"
CANT_TELL = "I had started on {unsure} and can't tell whether it went through, so check that first"
DIDNT_SAY = "I tried {tried}, but what came back doesn't say that it worked, so check that first"
NOT_THE_REST = "nothing else in it was done, so ask me for the rest if you still want it"
ASK_AGAIN = "ask me again if you still want it"
NOT_SENT_SINCE = "{held} was still waiting when I restarted, so it wasn't done"
NOT_HANDED_AGAIN = "I haven't sent {handed} to your app again, so ask me for it if you still need it"
NEVER_HANDED = "I haven't sent {handed} to your app, so ask me for it if you still need it"
CANT_TELL_HANDED = "I can't tell whether {handed} reached your app, so check that before you ask me for it again"
HOW_IT_WAS_HANDED = {ENDED: NOT_HANDED_AGAIN, STOPPED: NEVER_HANDED}
A_CHANGE = "a change"
CANT_READ_THE_MARK = ("I can't read my note of how far this got. Some of it may have been done, so I haven't run it again: check that first, "
                      "and ask me again if you still want it.")
CHAT_IS_GONE = ("The chat this was in was deleted. Some of it may have been done, so I haven't run it again: check that first, "
                "and ask me again if you still want it.")


class AskedDifferently(ValueError):
    pass


@dataclass
class Change:
    name: str
    state: str = STARTED
    words: str = ""
    held: tuple = ()


@dataclass(frozen=True)
class Settled:
    answer: str
    tools_used: tuple = ()
    is_stopped: bool = False
    at: float = 0.0


@dataclass
class Asked:
    key: str
    owner: str
    chat: str
    fingerprint: str
    kept_record: Callable[[str, str], dict | None] = lambda file, turn: None
    may_keep_words: Callable[[], bool] = lambda: False
    help_text: Callable[[], str] = lambda: ""
    as_a_talk: Callable[[str, str], str] = lambda answer, mark: answer


def hashed(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:ID_CHARS]


def is_an_action(name: str) -> bool:
    import pc_turn

    return pc_turn.is_an_action(name) and name not in known_tools.ONLY_READS and not rests_with_the_app([name])


def first_line(words: str) -> str:
    import pc_turn

    return pc_turn.first_line(secret_scrub.scrubbed_for_saving(words[:MOST_READ_FOR_A_LINE]))


def plain_name(name: str) -> str:
    return name.rsplit("__", 1)[-1].replace("_", " ").strip() or A_CHANGE


def listed(names: list[str]) -> str:
    return " and ".join(dict.fromkeys(names))


def names_of(changes: list[Change], state: str) -> str:
    return listed([plain_name(change.name) for change in changes if change.state == state])


def told_changes(changes: list[Change]) -> list[str]:
    done = listed([f'"{change.words or plain_name(change.name)}"' for change in changes if change.state == DONE])
    unsure, tried = names_of(changes, STARTED), names_of(changes, TRIED)
    return [*([ALREADY_DONE.format(done=done)] if done else []), *([CANT_TELL.format(unsure=unsure)] if unsure else []),
            *([DIDNT_SAY.format(tried=tried)] if tried else [])]


def told_as_left_out(state: str, changes: list[Change]) -> list[str]:
    held, handed = names_of(changes, HELD), names_of(changes, HANDED)
    return [*([NOT_SENT_SINCE.format(held=held)] if held else []),
            *([HOW_IT_WAS_HANDED.get(state, CANT_TELL_HANDED).format(handed=handed)] if handed else [])]


def told_instead(state: str, changes: list[Change]) -> str:
    told = told_changes(changes)
    rest = [ASK_AGAIN] if not told else [NOT_THE_REST] if state != ENDED else []
    return with_notes(f"{NOT_AGAIN.format(why=WHY[state])}: {'; '.join([*told, *rest])}.", told_as_left_out(state, changes))


def with_what_is_unsettled(answer: str, state: str, changes: list[Change]) -> str:
    return with_notes(answer, [*told_changes([change for change in changes if change.state == STARTED]), *told_as_left_out(state, changes)])


def with_notes(text: str, notes: list[str]) -> str:
    return "\n\n".join([text, *(f"{note[0].upper()}{note[1:]}." for note in notes)])


def rests_with_the_app(tools: list) -> bool:
    return bool(for_the_app(tools))


def for_the_app(tools: list) -> list[Change]:
    return [Change(str(name), HANDED) for name in tools if str(name).startswith(ON_THE_PHONE)]


def how_it_went(name: str, result: str) -> str:
    return HOW_IT_WENT[tool_outcome.what_it_changed(name, result)]


@contextlib.contextmanager
def writing(seconds: float, is_before_a_change: bool = False):
    if not store.write_lock.acquire(timeout=seconds):
        raise sqlite3.OperationalError("other writes took too long")
    try:
        with store.connect() as connection:
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
            connection.execute(f"PRAGMA busy_timeout = {int(seconds * 1000)}")
            if not is_before_a_change:
                connection.execute("PRAGMA synchronous = NORMAL")
            yield connection
            notes = _notes_to_save.waiting()
            if notes:
                store.keep_asked_turns(connection, notes, MOST_ASKED_KEPT)
        _notes_to_save.are_saved(notes)
    finally:
        store.write_lock.release()


@contextlib.contextmanager
def reading():
    with store.connect() as connection:
        connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        connection.execute(f"PRAGMA busy_timeout = {int(WAIT_SECONDS * 1000)}")
        yield connection


def readable_text(kept: bytes) -> str:
    return kept.decode(errors="replace")


def row_of(turn: str) -> sqlite3.Row | None:
    with reading() as connection:
        connection.text_factory = readable_text
        return connection.execute(LOOK_UP, (turn,)).fetchone()


def changes_in(row: sqlite3.Row) -> list[Change]:
    changes = [Change(**{**change, "held": tuple(change["held"])}) for change in json.loads(row["changes"])]
    if not all(isinstance(change.name, str) and isinstance(change.words, str) and change.state in CHANGE_STATES for change in changes):
        raise ValueError("a change this version doesn't know")
    return changes


class Pause:
    def __init__(self):
        self.until = self.swept = float("-inf")


class NotesToSave:
    def __init__(self):
        self.notes: dict[str, tuple[str, str, str, float]] = {}
        self.lock = threading.Lock()

    def add(self, note: tuple[str, str, str, float]) -> None:
        with self.lock:
            self.notes.pop(note[0], None)
            self.notes[note[0]] = note
            while len(self.notes) > MOST_ASKED_KEPT:
                del self.notes[next(iter(self.notes))]

    def waiting(self) -> list[tuple[str, str, str, float]]:
        with self.lock:
            return list(self.notes.values())

    def are_saved(self, notes: list[tuple[str, str, str, float]]) -> None:
        with self.lock:
            for note in notes:
                if self.notes.get(note[0]) is note:
                    del self.notes[note[0]]

    def forget(self, conversation: str) -> None:
        with self.lock:
            self.notes.pop(conversation, None)

    def clear(self) -> None:
        with self.lock:
            self.notes.clear()


_pause = Pause()
_notes_to_save = NotesToSave()
_gone_with_their_chat: set[str] = set()
_times_deleted: Counter[str] = Counter()
_writer = ThreadPoolExecutor(1, thread_name_prefix="turns-taken")


def is_left_to_the_writer(task: Callable[[], None]) -> bool:
    try:
        _writer.submit(task)
    except RuntimeError:
        return False
    return True


class Turn:
    def __init__(self, asked: Asked):
        self.asked = asked
        self.id = hashed("turn", asked.key)
        self.fingerprint = hashed(asked.key, asked.fingerprint)
        self.lock = threading.RLock()
        self.state, self.began, self.ended_at, self.answer_in = BEGAN, time.time(), None, ""
        self.talk = ""
        self.changes: list[Change] = []
        self.by_code: Change | None = None
        self.kept_open: sqlite3.Connection | None = None
        self.noted: tuple | None = None
        self.deleted_before = _times_deleted[asked.chat]

    def begin(self) -> Settled | None:
        if self.id in _gone_with_their_chat:
            return self.settled_as_unknown(CHAT_IS_GONE)
        try:
            row = row_of(self.id)
        except (sqlite3.Error, OSError) as error:
            log.warning("couldn't look up whether a turn was taken before, so it runs as a new one: %s", error)
            return None
        if row is not None and row["state"] == GONE:
            return self.settled_as_unknown(CHAT_IS_GONE)
        if row is not None and row["asked"] != self.fingerprint:
            raise AskedDifferently(self.id)
        try:
            settled = self.settled_before(row) if row is not None else None
        except (OSError, *CANT_BE_READ) as error:
            log.warning("couldn't read how far a turn got, so it doesn't run again: %r", error)
            return self.settled_as_unknown(CANT_READ_THE_MARK)
        if settled is None:
            is_left_to_the_writer(self.keep_open)
            self.save_soon()
        return settled

    def settled_as_unknown(self, why: str) -> Settled:
        return Settled(self.with_help(why), at=time.time())

    def settled_before(self, row: sqlite3.Row) -> Settled | None:
        changes, at = changes_in(row), float(row["ended"] or row["began"])
        if row["state"] not in WHY:
            raise ValueError("a state this version doesn't know")
        if row["state"] == STOPPED:
            return Settled(told_instead(STOPPED, changes), is_stopped=True, at=at)
        record = self.asked.kept_record(row["answer_in"], self.id) if row["answer_in"] else None
        if record is not None and not any(change.state == HANDED for change in changes):
            changes += for_the_app(record["tools"])
        is_for_the_app = any(change.state == HANDED for change in changes)
        if all(change.state in (HELD, HANDED) for change in changes) and (record is None or is_for_the_app):
            return None
        if record is not None:
            answer = with_what_is_unsettled(record["assistant"], row["state"], changes)
            shown = self.asked.as_a_talk(answer, row["talk"]) if row["talk"] else self.with_help(answer)
            return Settled(shown, tuple(record["tools"]), at=at)
        return Settled(self.with_help(told_instead(row["state"], changes)), at=at)

    def with_help(self, answer: str) -> str:
        help_text = self.asked.help_text()
        return answer if not help_text or help_text in answer else f"{answer}\n\n{help_text}"

    def keep_open(self) -> None:
        try:
            self.kept_open = store.connect()
            self.kept_open.execute(LOOK_UP, (self.id,)).fetchone()
        except (sqlite3.Error, OSError) as error:
            log.warning("couldn't keep the database open for a turn, so its notes take longer: %s", error)

    def let_go(self) -> None:
        kept_open, self.kept_open = self.kept_open, None
        if kept_open is not None:
            kept_open.close()

    def save_soon(self) -> None:
        if not is_left_to_the_writer(self.save):
            self.save()

    def save(self, is_before_a_change: bool = False) -> None:
        if not is_before_a_change and time.monotonic() < _pause.until:
            return
        with self.lock:
            values = (self.id, self.asked.owner, self.asked.chat, self.fingerprint, self.state, self.began, self.ended_at, self.answer_in,
                      json.dumps([asdict(change) for change in self.changes], ensure_ascii=False), self.talk)
            if values == self.noted and not _notes_to_save.waiting():
                return
            try:
                with writing(WAIT_BEFORE_A_CHANGE_SECONDS if is_before_a_change else WAIT_SECONDS, is_before_a_change) as connection:
                    if self.has_lost_its_chat():
                        self.keep_the_bare_id(connection)
                    else:
                        connection.execute(SAVE, values)
                self.noted = values
            except (sqlite3.Error, OSError) as error:
                _pause.until = time.monotonic() + PAUSE_AFTER_A_FAILURE_SECONDS
                log.warning("couldn't note how far a turn got, so a restart now could run it again: %s", error)

    def has_lost_its_chat(self) -> bool:
        return self.id in _gone_with_their_chat or _times_deleted[self.asked.chat] != self.deleted_before

    def keep_the_bare_id(self, connection: sqlite3.Connection) -> None:
        _gone_with_their_chat.add(self.id)
        if self.changes:
            connection.execute(KEEP_THE_BARE_ID, (self.id, GONE, time.time()))

    def step_started(self, name: str) -> Change | None:
        if not is_an_action(name):
            return None
        change = Change(name)
        with self.lock:
            self.changes.append(change)
            self.save(is_before_a_change=True)
        return change

    def step_finished(self, change: Change | None, state: str, words: str = "", held=()) -> None:
        if change is None:
            return
        with self.lock:
            if state == NOTHING_CHANGED and not held:
                self.changes = [kept for kept in self.changes if kept is not change]
            else:
                change.state, change.held = HELD if held else state, tuple(held)
                change.words = first_line(words) if words and not held and self.ended_at is None and self.asked.may_keep_words() else ""
            self.save()

    def held_moved(self, held_id: str, state: str) -> None:
        with self.lock:
            for change in [change for change in self.changes if held_id in change.held]:
                change.state = state
                self.changes = [kept for kept in self.changes if kept.state != NOTHING_CHANGED]
                self.save(is_before_a_change=state == STARTED)

    def code_may_change(self) -> None:
        with self.lock:
            if self.by_code is None:
                self.by_code = Change("")
                self.changes.append(self.by_code)
                self.save()

    def code_changed(self, tools: list, said: str | None = None) -> None:
        with self.lock:
            open_change, self.by_code = self.by_code, None
            if open_change is None:
                return
            names = [name for name in tools if is_an_action(name) and name not in ANSWERS_OF_CODE]
            if not names:
                self.changes = [kept for kept in self.changes if kept is not open_change]
                self.save_soon()
                return
            open_change.name = names[-1]
            self.step_finished(open_change, DONE if said is None else how_it_went(open_change.name, said))

    def archived(self, file: str, tools: list, said: str) -> None:
        with self.lock:
            self.answer_in = file
            if self.by_code is None:
                self.save_soon()
            self.code_changed(tools, said)

    def note_a_talk(self, mark: str) -> None:
        with self.lock:
            self.talk = mark if self.answer_in else ""
            self.save_soon()

    def end(self, state: str, handed_over: list = ()) -> None:
        with self.lock:
            self.changes += [Change(name, HANDED) for name in handed_over]
            self.state = STOPPED if self.state == STOPPED else state
            self.ended_at = time.time()
            if self.state == FAILED:
                self.answer_in = ""
            for change in self.changes:
                change.words = ""
            self.save()
        is_left_to_the_writer(self.let_go)
        sweep()

    def carry_on_from(self, earlier: "Turn") -> None:
        self.changes = list(earlier.changes)
        self.save()


class JobTurn(Turn):
    def __init__(self, task_id: int, may_keep_words: Callable[[], bool]):
        super().__init__(Asked(f"task {task_id}", JOB_OWNER, "", "", may_keep_words=may_keep_words))

    def read_earlier(self) -> None:
        try:
            row = row_of(self.id)
            self.changes = changes_in(row) if row is not None else []
        except (sqlite3.Error, OSError, *CANT_BE_READ) as error:
            log.warning("couldn't read what a task did before it waited: %s", error)


def sweep() -> None:
    now = time.monotonic()
    if now < max(_pause.until, _pause.swept + SWEEP_EVERY_SECONDS):
        return
    _pause.swept = now
    try:
        with writing(WAIT_SECONDS) as connection:
            connection.execute("DELETE FROM turns_taken WHERE began < ?", (time.time() - KEEP_SECONDS,))
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't clear old turns away; the next try is in an hour: %s", error)


def forget_chat(chat: str) -> None:
    if not chat:
        return
    with store.write_lock, store.connect() as connection:
        _gone_with_their_chat.update(row["id"] for row in connection.execute("SELECT id FROM turns_taken WHERE chat = ?", (chat,)))
        _times_deleted[chat] += 1
        connection.execute("DELETE FROM turns_taken WHERE chat = ? AND changes = '[]'", (chat,))
        connection.execute(FORGET_ALL_BUT_THE_ID, (GONE, time.time(), chat))


def save_the_notes() -> None:
    if time.monotonic() < _pause.until or not _notes_to_save.waiting():
        return
    try:
        with writing(WAIT_SECONDS):
            pass
    except (sqlite3.Error, OSError) as error:
        _pause.until = time.monotonic() + PAUSE_AFTER_A_FAILURE_SECONDS
        log.warning("couldn't save which turn began last in a chat; the next save takes it along: %s", error)


def note_asked(conversation: str, question: str, made_in: str, at: float) -> None:
    _notes_to_save.add((conversation, question, made_in, at))
    goes_with_a_record = current() is not None
    if not goes_with_a_record and not is_left_to_the_writer(save_the_notes):
        save_the_notes()


def forget_asked(conversation: str) -> None:
    _notes_to_save.forget(conversation)


def asked_last(conversation: str) -> tuple[str, str, float] | None:
    with reading() as connection:
        row = connection.execute(ASKED_LAST, (conversation,)).fetchone()
    return tuple(row) if row else None


def has_begun_another_since(chat: str, at: float) -> bool:
    with reading() as connection:
        return bool(chat) and connection.execute(BEGAN_LATER, (chat, at, current_id())).fetchone() is not None


_current: contextvars.ContextVar = contextvars.ContextVar("turns_taken_current", default=None)


def current() -> Turn | None:
    return _current.get()


def current_id() -> str:
    return turn.id if (turn := current()) is not None else ""


@contextlib.contextmanager
def for_turn(turn: Turn | None):
    token = _current.set(turn)
    try:
        yield turn
    finally:
        _current.reset(token)


@contextlib.contextmanager
def for_job(task_id: int, may_keep_words: Callable[[], bool]):
    if turn_limits.test_mark():
        yield None
        return
    turn = JobTurn(task_id, may_keep_words)
    turn.read_earlier()
    try:
        with for_turn(turn):
            yield turn
    finally:
        if turn.changes:
            turn.end(ENDED)


def done_by_job(task_id: int) -> str:
    try:
        row = row_of(JobTurn(task_id, lambda: False).id)
        told = told_changes(changes_in(row)) if row is not None else []
    except (sqlite3.Error, OSError, *CANT_BE_READ) as error:
        log.warning("couldn't read what an interrupted task had done: %s", error)
        return ""
    return " ".join(f"{part[0].upper()}{part[1:]}." for part in told)


def step_started(name: str) -> Change | None:
    return turn.step_started(name) if (turn := current()) is not None else None


def step_finished(change: Change | None, state: str, words: str = "", held=()) -> None:
    if (turn := current()) is not None:
        turn.step_finished(change, state, words, held)


def code_may_change() -> None:
    if (turn := current()) is not None:
        turn.code_may_change()


def code_changed(*tools: str, said: str | None = None) -> None:
    if (turn := current()) is not None:
        turn.code_changed(list(tools), said)


def note_a_talk(mark: str) -> None:
    if (turn := current()) is not None:
        turn.note_a_talk(mark)
