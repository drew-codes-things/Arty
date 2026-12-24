import hashlib
import json
import time
from dataclasses import dataclass

import held_actions
import made_things
import store
import undo

HELD = "held-"
GROUP_COLUMNS = {"list_items": "list", "cards": "topic"}
WINDOW_MINUTES = undo.UNDO_WINDOW_SECONDS // 60
ADDED = "Added by Arty"
HELD_STATES = {held_actions.RUNNING: "Being done now", held_actions.DONE: "Done, too late to undo",
               held_actions.FAILED: "Didn't work", held_actions.CANCELLED: "Undone"}
HELD_WAITING = {held_actions.SEND: "Not sent yet", held_actions.DELETE: "Not deleted yet"}
STOPPED = "Undone. This didn't happen: {what}"
TOO_LATE = "Too late to undo: it has already been done."
CHANGED = "That has changed since, look again. Nothing was removed."
GONE = "That can't be undone any more: it's gone, or it was added more than two hours ago."


def with_a_capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def is_held_for(held: held_actions.Held, viewer: str | None) -> bool:
    return viewer is made_things.EVERYONE or held.caller == viewer


def fingerprint(value, length: int) -> str:
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:length]


@dataclass
class Made:
    table: str
    label: str
    group: object
    caller: str
    rows: list[dict]
    labels: list[str]

    @property
    def created(self) -> float:
        return self.rows[0]["created"]

    def entry(self) -> str:
        return f"{self.table}-{self.rows[0]['id']}-{fingerprint(self.created, 8)}"

    def reference(self) -> str:
        return self.entry() + fingerprint(self.rows, 16)

    def what(self) -> str:
        if self.table == "list_items":
            names = ", ".join(f'"{undo.shown_label(label)}"' for label in self.labels)
            return f"{names} on the {self.group} list"
        if self.table == "cards" and len(self.rows) > 1:
            return f"{len(self.rows)} revision cards on {self.group}"
        noun = next(noun for table, _, noun in undo.KINDS if table == self.table)
        return f'{noun} "{undo.shown_label(self.label)}"'

    def public(self) -> dict:
        return {"id": self.reference(), "kind": self.table, "what": with_a_capital(self.what()), "state": ADDED,
                "can_undo": True, "created": self.created, "seconds_left": None}


def rows_of(connection, table: str, label: str, since: float, viewer: str | None) -> list:
    own, values = ("", ()) if viewer is made_things.EVERYONE else (" AND noted.caller = ?", (viewer,))
    still_on = " AND enabled != 0" if table == "schedules" else ""
    return connection.execute(
        f"SELECT {table}.*, {table}.{label} AS label, {table}.{GROUP_COLUMNS.get(table, 'id')} AS named, noted.caller "
        f"FROM {table} JOIN made_by AS noted ON noted.kind = ? AND noted.item = {table}.id AND noted.created = {table}.created "
        f"WHERE {table}.created >= ?{own}{still_on} ORDER BY {table}.id DESC", (table, since, *values)).fetchall()


def belongs_with(group: Made, row) -> bool:
    return (group.group, group.caller) == (row["named"], row["caller"]) and group.created - row["created"] <= undo.SAME_REQUEST_SECONDS


def made_lately(connection, viewer: str | None, now: float) -> list[Made]:
    found: list[Made] = []
    for table, label, _ in undo.KINDS:
        groups: list[Made] = []
        for row in rows_of(connection, table, label, now - undo.UNDO_WINDOW_SECONDS, viewer):
            if groups and belongs_with(groups[-1], row):
                groups[-1].rows.append(dict(row))
                groups[-1].labels.insert(0, row["label"])
            else:
                groups.append(Made(table, row["label"], row["named"], row["caller"], [dict(row)], [row["label"]]))
        found += groups
    return found


def held_public(held: held_actions.Held, now: float) -> dict:
    shown = held.public(now)
    can_undo = held.state in held_actions.CANCELLABLE
    return {"id": f"{HELD}{held.id}", "kind": held.kind, "what": with_a_capital(held.summary), "can_undo": can_undo,
            "state": HELD_WAITING.get(held.kind, HELD_WAITING[held_actions.SEND]) if can_undo else HELD_STATES[held.state],
            "created": held.created, "seconds_left": shown["seconds_left"]}


def listed(viewer: str | None) -> dict:
    holding, now = held_actions.holding, time.time()
    with store.connect() as connection:
        made = [group.public() for group in made_lately(connection, viewer, now)]
    held = [held_public(item, holding.clock()) for item in holding.listed() if is_held_for(item, viewer)]
    return {"items": sorted(made + held, key=lambda item: item["created"], reverse=True), "window_minutes": WINDOW_MINUTES}


def stop_held(held_id: str, viewer: str | None) -> tuple[int, dict]:
    holding = held_actions.holding
    found = holding.find(held_id)
    if found is None or not is_held_for(found, viewer):
        return 404, {"error": {"message": GONE}}
    _, too_late = holding.undo(held_id)
    if too_late:
        return 409, {"error": {"message": TOO_LATE}}
    return 200, {"undone": True, "message": STOPPED.format(what=found.summary)}


def take_back(reference: str, viewer: str | None) -> tuple[int, dict]:
    with store.write_lock, store.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = next((made for made in made_lately(connection, viewer, time.time()) if reference.startswith(made.entry())), None)
        if group is None:
            return 404, {"error": {"message": GONE}}
        if group.reference() != reference:
            return 404, {"error": {"message": CHANGED}}
        table, ids = group.table, [(row["id"],) for row in group.rows]
        if table == "schedules":
            connection.executemany("DELETE FROM digest_issues WHERE schedule_id = ?", ids)
        connection.executemany(f"DELETE FROM {table} WHERE id = ?", ids)
        connection.executemany("DELETE FROM made_by WHERE kind = ? AND item = ?", [(table, *item) for item in ids])
    return 200, {"undone": True, "message": f"Undone. Arty removed {group.what()}."}


def answer(method: str, rest: list[str], viewer: str | None) -> tuple[int, dict] | None:
    if method == "GET" and not rest:
        return 200, listed(viewer)
    if method != "POST" or len(rest) != 1:
        return None
    return stop_held(rest[0].removeprefix(HELD), viewer) if rest[0].startswith(HELD) else take_back(rest[0], viewer)
