import contextlib
import contextvars
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS made_by (
  kind TEXT NOT NULL,
  item INTEGER NOT NULL,
  created REAL NOT NULL,
  caller TEXT NOT NULL DEFAULT '',
  turn TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (kind, item)
);
"""
EVERYONE = None

_caller: contextvars.ContextVar = contextvars.ContextVar("made_things_caller", default="")
_turn: contextvars.ContextVar = contextvars.ContextVar("made_things_turn", default="")


@contextlib.contextmanager
def made_for(caller: str, turn: str | None = None):
    token, turn_token = _caller.set(caller), _turn.set(uuid.uuid4().hex if turn is None else turn)
    try:
        yield
    finally:
        _caller.reset(token)
        _turn.reset(turn_token)


def carrying(work):
    caller, made_in = current(), turn()

    def work_for_that_turn(*arguments, **keywords):
        with made_for(caller, made_in):
            return work(*arguments, **keywords)
    return work_for_that_turn


def current() -> str:
    return _caller.get()


def turn() -> str:
    return _turn.get()


def note(connection, kind: str, count: int = 1) -> None:
    connection.execute(f"INSERT OR REPLACE INTO made_by (kind, item, created, caller, turn) SELECT ?, id, created, ?, ? FROM {kind} "
                       "ORDER BY id DESC LIMIT ?", (kind, current(), turn(), count))


def note_row(connection, kind: str, item: int) -> None:
    connection.execute(f"INSERT OR REPLACE INTO made_by (kind, item, created, caller, turn) SELECT ?, id, created, ?, ? FROM {kind} WHERE id = ?",
                       (kind, current(), turn(), item))


def seen_by(kind: str, viewer: str | None) -> tuple[str, tuple]:
    if viewer is EVERYONE:
        return "1", ()
    return (f"EXISTS (SELECT 1 FROM made_by WHERE made_by.kind = '{kind}' AND made_by.item = {kind}.id "
            f"AND made_by.created = {kind}.created AND made_by.caller = ?)"), (viewer,)
