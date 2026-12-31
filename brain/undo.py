import re
import time
from datetime import datetime

import kept_changes
import reminder_replies
import store

UNDO_WINDOW_SECONDS = kept_changes.KEPT_SECONDS
LONGEST_HELD_BACK_SECONDS = 130
# List items added in one request are written one after another: they go together.
SAME_REQUEST_SECONDS = 2

# "undo that", "undo the last thing", "take that back", "scrap that": the whole message, nothing else.
REQUEST = re.compile(r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:(?:please|can you|could you)\s+)*(?:undo(?: that| it| the last(?: thing| one)?)?"
                     r"|take that back|scrap that|remove what you just (?:added|made|set))(?: please)?\W*$", re.IGNORECASE)

# (table, the column that names a row, what to call it in the reply); list items are worded separately.
KINDS = [
    ("schedules", "title", "the reminder"),
    ("events", "title", "the calendar event"),
    ("list_items", "item", ""),
    ("notes", "text", "the note"),
    ("deadlines", "title", "the deadline"),
    ("cards", "question", "the revision card"),
]
LABELS = {table: (label, noun) for table, label, noun in KINDS}
CLOSES_A_ROW = ("done", "enabled")
LABEL_CHARS = 80
SHOWN_EDITS = {"title": "title", "message": "words", "location": "place", "notes": "notes", "starts": "time", "ends": "end", "description": "time"}
MOMENTS = frozenset({"starts", "ends"})
ASKS_ABOUT_EDITS = "It has been changed since I added it, and undoing it would throw that away too: "
LOSES_EDITS = ASKS_ABOUT_EDITS + "{lost}. Nothing is undone yet. Shall I remove it anyway?"
LEFT_AS_IT_IS = "OK, I've left it as it is. Nothing was undone."


def is_request(text: str) -> bool:
    return bool(REQUEST.search(text or ""))


def asks_in(reply: str) -> bool:
    return ASKS_ABOUT_EDITS in reply


def newest(connection, since: float, until: float = float("inf")):
    """(table, row id, created, label column value, list name or None) of the newest recent row, or None."""
    found = None
    for table, label, _ in KINDS:
        columns = f"id, created, {label}" + (", list" if table == "list_items" else "")
        row = connection.execute(f"SELECT {columns} FROM {table} WHERE created >= ? AND created <= ? ORDER BY created DESC LIMIT 1",
                                 (since, until)).fetchone()
        if row and (found is None or row[1] > found[2]):
            found = (table, row[0], row[1], row[2], row[3] if table == "list_items" else None)
    return found


def undo_last(now: float | None = None, made_between: tuple[float, float] | None = None, made_in: str | None = None, agreed_to: str = "") -> str:
    now = time.time() if now is None else now
    since, until, changed_until = now - UNDO_WINDOW_SECONDS, now, now
    if made_between is not None:
        since, until = max(since, made_between[0]), min(until, made_between[1])
        changed_until = min(now, made_between[1] + LONGEST_HELD_BACK_SECONDS)
    with store.write_lock, store.connect() as connection:
        found, changes = newest(connection, since, until), kept_changes.lately(connection, since, changed_until)
        if made_in is not None:
            return undo_made_in(connection, made_in, changes, since, agreed_to) if made_in else ""
        is_a_change = bool(changes) and (found is None or changes[0].changed >= found[2])
        turn = changes[0].turn if is_a_change else turn_that_made(connection, found) if found else ""
        if turn:
            return undo_made_in(connection, turn, changes, since, agreed_to)
        if found is None:
            return "There's nothing recent for me to undo: I haven't set or added anything in the last couple of hours."
        table, row_id, created, label, list_name = found
        if table == "list_items":
            items = connection.execute("SELECT id, item FROM list_items WHERE list = ? AND created >= ? ORDER BY id",
                                       (list_name, created - SAME_REQUEST_SECONDS)).fetchall()
            connection.executemany("DELETE FROM list_items WHERE id = ?", [(item_id,) for item_id, _ in items])
            names = ", ".join(f'"{item}"' for _, item in items)
            return f"Undone: I removed {names} from the {list_name} list."
        connection.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
    if table == "schedules":
        reminder_replies.note_cancelled()
    noun = next(noun for name, _, noun in KINDS if name == table)
    return f'Undone: I removed {noun} "{shown_label(label)}".'


def turn_that_made(connection, found: tuple) -> str:
    row = connection.execute("SELECT turn FROM made_by WHERE kind = ? AND item = ? AND created = ?", found[:3]).fetchone()
    return row["turn"] if row else ""


def undo_made_in(connection, turn: str, changes: list[kept_changes.Change], since: float, agreed_to: str) -> str:
    made, changed = made_rows(connection, turn, since), [change for change in changes if change.turn == turn]
    if not any(made.values()) and not changed:
        return ""
    lost = lost_edits(connection, made, turn)
    if lost and (question := LOSES_EDITS.format(lost=lost)) not in agreed_to:
        return question
    return undo_turn(connection, changed, made)


def is_within_reach(at: float) -> bool:
    return at >= time.time() - UNDO_WINDOW_SECONDS


def did_something_in(turn: str) -> bool:
    since = time.time() - UNDO_WINDOW_SECONDS
    with store.connect() as connection:
        return any(made_rows(connection, turn, since).values()) or any(change.turn == turn for change in kept_changes.lately(connection, since))


def made_rows(connection, turn: str, since: float) -> dict[str, dict[int, dict]]:
    return {table: {row["id"]: dict(row) for row in connection.execute(
        f"SELECT {table}.* FROM {table} JOIN made_by ON made_by.kind = ? AND made_by.item = {table}.id "
        f"AND made_by.created = {table}.created WHERE made_by.turn = ? AND {table}.created >= ? ORDER BY {table}.id", (table, turn, since))}
        for table in LABELS}


def lost_edits(connection, made: dict[str, dict[int, dict]], turn: str) -> str:
    before_the_edits = {}
    for change in kept_changes.lately(connection, 0):
        if change.turn != turn:
            before_the_edits[change.kind, change.item, change.before["created"]] = change.before
    rows = [(table, row, before_the_edits.get((table, number, row["created"]), row)) for table, found in made.items() for number, row in found.items()]
    return "; ".join(f"{named(table, [before[LABELS[table][0]]])} ({', '.join(edits_told(before, row))})" for table, row, before in rows if before != row)


def edits_told(before: dict, now: dict) -> list[str]:
    changed = [field for field in now if now[field] != before[field]]
    edits = [f'the new {word} "{shown_value(field, now[field])}"' for field, word in SHOWN_EDITS.items() if field in changed]
    closed = [told for field, told in (("done", "it was ticked off"), ("enabled", "it was cancelled")) if field in changed]
    return [*edits, *closed] or ["a detail of it"]


def shown_value(field: str, value) -> str:
    return f"{datetime.fromtimestamp(value):%a %d %b %Y %H:%M}" if field in MOMENTS else shown_label(value)


def is_put_back(change: kept_changes.Change) -> bool:
    return change.after is None or any(change.before.get(field) != change.after.get(field) for field in CLOSES_A_ROW)


def undo_turn(connection, changes: list[kept_changes.Change], made: dict[str, dict[int, dict]]) -> str:
    done, left = {}, {}
    for change in changes:
        if change.item in made[change.kind]:
            continue
        label, _ = LABELS[change.kind]
        how = "put" if is_put_back(change) else "changed"
        told = done if kept_changes.put_back(connection, change) else left
        labels = told.setdefault((how, change.kind, change.before.get("list")), [])
        if change.before[label] not in labels:
            labels.insert(0, change.before[label])
    for table, rows in made.items():
        connection.executemany(f"DELETE FROM {table} WHERE id = ?", [(number,) for number in rows])
        for row in rows.values():
            done.setdefault(("removed", table, row.get("list")), []).append(row[LABELS[table][0]])
    if any((how, table) == ("removed", "schedules") for how, table, _ in done):
        reminder_replies.note_cancelled()
    undone = f"Undone: I {' and '.join(told_as_done(*what, labels) for what, labels in done.items())}." if done else "Nothing was undone."
    kept = " and ".join(named(table, labels) + (f" on the {group} list" if group else "") for (_, table, group), labels in left.items())
    return undone + (f" I left {kept} as it is, because that has changed since." if kept else "")


def told_as_done(how: str, table: str, group: str | None, labels: list) -> str:
    if how == "removed":
        return f"removed {named(table, labels)}" + (f" from the {group} list" if group else "")
    return f"{how} {named(table, labels)} back" + (f" on the {group} list" if group else "")


def named(table: str, labels: list) -> str:
    noun = f"{LABELS[table][1]} ".lstrip()
    return ", ".join(f'{noun}"{shown_label(label)}"' for label in labels)


def shown_label(label) -> str:
    text = " ".join(str(label).split())
    return text if len(text) <= LABEL_CHARS else text[:LABEL_CHARS].rstrip() + "..."
