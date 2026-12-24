import contextlib
import contextvars

SCHEMA = """
CREATE TABLE IF NOT EXISTS made_by (
  kind TEXT NOT NULL,
  item INTEGER NOT NULL,
  created REAL NOT NULL,
  caller TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (kind, item)
);
"""
EVERYONE = None

_caller: contextvars.ContextVar = contextvars.ContextVar("made_things_caller", default="")


@contextlib.contextmanager
def made_for(caller: str):
    token = _caller.set(caller)
    try:
        yield
    finally:
        _caller.reset(token)


def current() -> str:
    return _caller.get()


def note(connection, kind: str, count: int = 1) -> None:
    connection.execute(f"INSERT OR REPLACE INTO made_by (kind, item, created, caller) SELECT ?, id, created, ? FROM {kind} "
                       "ORDER BY id DESC LIMIT ?", (kind, current(), count))


def note_row(connection, kind: str, item: int) -> None:
    connection.execute(f"INSERT OR REPLACE INTO made_by (kind, item, created, caller) SELECT ?, id, created, ? FROM {kind} WHERE id = ?",
                       (kind, current(), item))


def seen_by(kind: str, viewer: str | None) -> tuple[str, tuple]:
    if viewer is EVERYONE:
        return "1", ()
    return (f"EXISTS (SELECT 1 FROM made_by WHERE made_by.kind = '{kind}' AND made_by.item = {kind}.id "
            f"AND made_by.created = {kind}.created AND made_by.caller = ?)"), (viewer,)
