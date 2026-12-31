import contextlib
import json
import time
import uuid
from typing import NamedTuple

import made_things

SCHEMA = """
CREATE TABLE IF NOT EXISTS kept_changes (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  item INTEGER NOT NULL,
  turn TEXT NOT NULL,
  changed REAL NOT NULL,
  before TEXT NOT NULL,
  after TEXT
);
"""
KEPT_SECONDS = 2 * 3600


class Change(NamedTuple):
    number: int
    kind: str
    item: int
    turn: str
    changed: float
    before: dict
    after: dict | None


def rows_of(connection, kind: str, items: list[int]) -> dict[int, dict]:
    marks = ", ".join("?" * len(items))
    return {row["id"]: dict(row) for row in connection.execute(f"SELECT * FROM {kind} WHERE id IN ({marks})", items)}


@contextlib.contextmanager
def noting(connection, kind: str, items: list[int]):
    before = rows_of(connection, kind, items)
    yield
    after, now, turn = rows_of(connection, kind, items), time.time(), made_things.turn() or uuid.uuid4().hex
    forget_old(connection, now)
    connection.executemany("INSERT INTO kept_changes (kind, item, turn, changed, before, after) VALUES (?, ?, ?, ?, ?, ?)", [
        (kind, item, turn, now, json.dumps(row), json.dumps(after[item]) if item in after else None)
        for item, row in before.items() if after.get(item) != row])


def forget_old(connection, now: float) -> None:
    connection.execute("DELETE FROM kept_changes WHERE changed < ?", (now - KEPT_SECONDS,))


def change_in(row) -> Change:
    return Change(row["id"], row["kind"], row["item"], row["turn"], row["changed"], json.loads(row["before"]), json.loads(row["after"]) if row["after"] else None)


def lately(connection, since: float, until: float = float("inf")) -> list[Change]:
    return [change_in(row) for row in connection.execute("SELECT * FROM kept_changes WHERE changed >= ? AND changed <= ? ORDER BY id DESC", (since, until))]


def put_back(connection, change: Change) -> bool:
    now = rows_of(connection, change.kind, [change.item]).get(change.item)
    connection.execute("DELETE FROM kept_changes WHERE id = ?", (change.number,))
    if change.after is None:
        fields = {name: value for name, value in change.before.items() if name != "id" or now is None}
        connection.execute(f"INSERT INTO {change.kind} ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})", list(fields.values()))
        return True
    fields = {name: value for name, value in change.before.items() if change.after[name] != value}
    if now is None or any(now[name] != change.after[name] for name in fields):
        return False
    connection.execute(f"UPDATE {change.kind} SET {', '.join(f'{name} = ?' for name in fields)} WHERE id = ?", (*fields.values(), change.item))
    return True
