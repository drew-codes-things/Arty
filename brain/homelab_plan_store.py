import json
import re
import time
from dataclasses import dataclass

import secret_scrub
import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_plans (
  id INTEGER PRIMARY KEY AUTOINCREMENT, steps TEXT NOT NULL, state TEXT NOT NULL, made REAL NOT NULL, expires REAL NOT NULL,
  until TEXT NOT NULL, done TEXT NOT NULL DEFAULT '[]', doing INTEGER, result TEXT NOT NULL DEFAULT '',
  unsure TEXT NOT NULL DEFAULT '[]', undone TEXT NOT NULL DEFAULT '[]'
);
"""
RUN_TOOL = "homelab_plan_run"
READY, PAUSED, RUNNING, DONE, STOPPED, INTERRUPTED, EXPIRED = "ready", "paused", "running", "done", "stopped", "interrupted", "expired"
STARTABLE = (READY, PAUSED)
PLANS_KEPT = 200
FEWEST_STEPS, MOST_STEPS = 2, 8
MOST_CARD_CHARS = 1500
GUESTS, GAME_SERVERS, SNAPSHOTS = "guests", "game_servers", "desktop_snapshots"
RUNS, STANDS_STILL = "running", "stopped"
PLAN_NUMBER = re.compile(r"\s*#?\s*(\d{1,9})\s*")


@dataclass(frozen=True)
class Action:
    kind: str
    tool: str
    asks: str
    verb: str
    before: str
    after: str
    changes: str
    check: str
    undo: str = ""


START_GUEST, STOP_GUEST, RESTART_GUEST = "start_guest", "stop_guest", "restart_guest"
START_GAME, STOP_GAME, SNAPSHOT = "start_game_server", "stop_game_server", "snapshot_desktop"
PROXMOX_ASKED, PUFFERPANEL_ASKED = "Asked Proxmox to ", "Asked PufferPanel to "
ACTIONS = {
    START_GUEST: Action(GUESTS, "homelab__start_guest", PROXMOX_ASKED, "start", STANDS_STILL, RUNS, "it runs", "Proxmox says running", STOP_GUEST),
    STOP_GUEST: Action(GUESTS, "homelab__stop_guest", PROXMOX_ASKED, "stop", RUNS, STANDS_STILL, "it and all it runs go down",
                       "Proxmox says stopped", START_GUEST),
    RESTART_GUEST: Action(GUESTS, "homelab__restart_guest", PROXMOX_ASKED, "restart", RUNS, RUNS, "it and all it runs go down and come back",
                          "Proxmox says freshly started"),
    START_GAME: Action(GAME_SERVERS, "homelab__pufferpanel_power", PUFFERPANEL_ASKED, "start", STANDS_STILL, RUNS, "players can join",
                       "PufferPanel says running", STOP_GAME),
    STOP_GAME: Action(GAME_SERVERS, "homelab__pufferpanel_power", PUFFERPANEL_ASKED, "stop", RUNS, STANDS_STILL, "players are thrown off",
                      "PufferPanel says stopped", START_GAME),
    SNAPSHOT: Action(SNAPSHOTS, "homelab__snapshot_desktop", "snapshot ", "take", "", "", "one more snapshot, and Arty's oldest may go",
                     "the new one is listed"),
}
STEP = "{number}. {what}. Changes: {changes}. Check: {check}. Undo: {undo}."
NO_UNDO = "NOT POSSIBLE, so I ask again before this step"
PLAN_CARD = ("carrying out homelab plan {plan}, all {count} steps in this order, if started before {until}:\n{steps}\n"
             "If a check fails I stop and undo the steps already done, last one first")
STEP_CARD = ("step {number} of homelab plan {plan}, which can't be undone: {what}. Changes: {changes}. Check: {check}. "
             "{done}If you don't say yes before {until}, the plan ends here and what is done stays")
DONE_BEFORE = "Done so far: {steps}. "


@dataclass(frozen=True)
class Step:
    action: str
    target: int | str
    name: str
    label: str

    @property
    def rules(self) -> Action:
        return ACTIONS[self.action]

    @property
    def can_be_undone(self) -> bool:
        return bool(self.rules.undo)

    @property
    def what(self) -> str:
        return f"{self.rules.verb} {self.label}"

    def undoing(self) -> "Step":
        return Step(self.rules.undo, self.target, self.name, self.label)


@dataclass(frozen=True)
class Plan:
    id: int
    steps: tuple[Step, ...]
    state: str
    expires: float
    until: str
    done: tuple[int, ...]
    doing: int | None
    result: str
    unsure: tuple[int, ...] = ()
    undone: tuple[int, ...] = ()

    @property
    def next_step(self) -> int:
        return len(self.done)

    @property
    def can_start(self) -> bool:
        return self.state in STARTABLE and time.time() < self.expires


def step_line(number: int, step: Step) -> str:
    undo = ACTIONS[step.rules.undo].verb + " it again" if step.can_be_undone else NO_UNDO
    return STEP.format(number=number, what=step.what, changes=step.rules.changes, check=step.rules.check, undo=undo)


def plan_card(plan_id: int, steps: tuple[Step, ...], until: str) -> str:
    lines = "\n".join(step_line(number, step) for number, step in enumerate(steps, 1))
    return PLAN_CARD.format(plan=plan_id, count=len(steps), until=until, steps=lines)


def numbered(plan: Plan, places) -> str:
    return ", ".join(f"{place + 1} ({plan.steps[place].what})" for place in places)


def step_card(plan: Plan) -> str:
    step = plan.steps[plan.next_step]
    done = DONE_BEFORE.format(steps=numbered(plan, plan.done)) if plan.done else ""
    return STEP_CARD.format(number=plan.next_step + 1, plan=plan.id, what=step.what, changes=step.rules.changes, check=step.rules.check,
                            done=done, until=plan.until)


def card_of(plan: Plan) -> str:
    return step_card(plan) if plan.state == PAUSED else plan_card(plan.id, plan.steps, plan.until)


def connect():
    connection = store.connect()
    connection.executescript(SCHEMA)
    return connection


def read_plan(row) -> Plan:
    return Plan(row["id"], tuple(Step(**step) for step in json.loads(row["steps"])), row["state"], row["expires"], row["until"],
                tuple(json.loads(row["done"])), row["doing"], row["result"], tuple(json.loads(row["unsure"])), tuple(json.loads(row["undone"])))


def add(steps: tuple[Step, ...], expires: float, until: str) -> Plan:
    written = json.dumps([vars(step) for step in steps], ensure_ascii=False)
    with store.write_lock, connect() as connection:
        plan_id = connection.execute("INSERT INTO homelab_plans (steps, state, made, expires, until) VALUES (?, ?, ?, ?, ?)",
                                     (written, READY, time.time(), expires, until)).lastrowid
        connection.execute("DELETE FROM homelab_plans WHERE id <= ? AND state NOT IN (?, ?)", (plan_id - PLANS_KEPT, RUNNING, PAUSED))
    return get(plan_id)


def get(plan_id: int) -> Plan | None:
    with connect() as connection:
        row = connection.execute("SELECT * FROM homelab_plans WHERE id = ?", (plan_id,)).fetchone()
    return read_plan(row) if row is not None else None


def named_in(arguments: dict) -> Plan | None:
    found = PLAN_NUMBER.fullmatch(str(arguments.get("plan") or ""))
    return get(int(found[1])) if found else None


def claim(plan: Plan) -> bool:
    with store.write_lock, connect() as connection:
        cursor = connection.execute(
            "UPDATE homelab_plans SET state = ? WHERE id = ? AND state = ? AND done = ? AND expires > ? "
            "AND NOT EXISTS (SELECT 1 FROM homelab_plans WHERE state = ?)",
            (RUNNING, plan.id, plan.state, json.dumps(plan.done), time.time(), RUNNING))
        return cursor.rowcount == 1


def note_progress(plan_id: int, done: list[int], doing: int | None, unsure: list[int], undone: list[int]) -> None:
    with store.write_lock, connect() as connection:
        connection.execute("UPDATE homelab_plans SET done = ?, doing = ?, unsure = ?, undone = ? WHERE id = ?",
                           (json.dumps(done), doing, json.dumps(unsure), json.dumps(undone), plan_id))


def end(plan_id: int, was: str, state: str, result: str = "") -> bool:
    with store.write_lock, connect() as connection:
        cursor = connection.execute("UPDATE homelab_plans SET state = ?, result = ? WHERE id = ? AND state = ?",
                                    (state, secret_scrub.scrubbed_for_saving(result), plan_id, was))
        return cursor.rowcount == 1


def in_state(*states: str) -> list[Plan]:
    with connect() as connection:
        rows = connection.execute(f"SELECT * FROM homelab_plans WHERE state IN ({', '.join('?' * len(states))}) ORDER BY id",
                                  states).fetchall()
    return [read_plan(row) for row in rows]


def approval_reason(arguments: dict, config: dict) -> str | None:
    plan = named_in(arguments)
    return card_of(plan) if plan is not None and plan.can_start else None
