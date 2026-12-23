import contextlib
import contextvars
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime

import connections
import engine_guard
import homelab_plan_store as plans
import notify
import person_memory
import quiet_hours
import turn_limits
import turn_trace

from homelab_plan_store import RUN_TOOL, Plan, Step
from prompting import local_zone
from sandbox_rules import Named, ToolPolicy
from tool_places import BRAIN_DATABASE, TOOL_HUB

log = logging.getLogger("brain.homelab_plans")

MAKE_TOOL = "homelab_plan_make"
STATE_TOOL = "homelab__plan_state"
PLAN_SECONDS = 24 * 3600
CHECK_SECONDS = 180
SECONDS_BETWEEN_CHECKS = 3
LEAST_UPTIME_SECONDS = 60
STATE_CHARS = 200_000
SHOWN_ANSWER_CHARS = 200
GUEST_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,62})")
GAME_NAME = re.compile(r"\w[\w .,'+-]{0,59}")
GAME_ID = re.compile(r"[A-Za-z0-9-]{1,40}")
DESKTOP = "a snapshot of Arty's desktop"
UNTIL_FORMAT = "%a %d %b %Y %H:%M"

NOT_SET_UP = "Not done: homelab plans aren't switched on. The owner can set HOMELAB_PLANS=on (docs/setup.md, Homelab plans)."
ONLY_WITH_THE_OWNER = "Not done: a homelab plan is only made and started in the owner's own chat, not a shared or private one."
NO_SUCH_PLAN = f"Not done: there's no such plan. Make one with {MAKE_TOOL} first."
NEEDS_A_YES = "Not done: plan {plan} only runs on a yes to exactly the card it shows, and there is none."
OVER = {plans.DONE: "Not done: plan {plan} was already carried out. A plan runs once; make a new one.",
        plans.STOPPED: "Not done: plan {plan} was stopped before. A plan runs once; make a new one.",
        plans.INTERRUPTED: "Not done: plan {plan} was interrupted and is never carried on. Look at what is there, then make a new one.",
        plans.EXPIRED: "Not done: plan {plan} ran out. Make a new one.",
        plans.RUNNING: "Not done: plan {plan} is running now."}
TAKEN = "Not done: plan {plan} can't start now, because it or another plan is already running."
MADE = (f"Plan {{plan}} is saved. Nothing has been done yet. Call {RUN_TOOL} with plan {{plan}} now: the user is shown the whole plan and "
        "asked first.")
WHOLE_PLAN_DONE = "Plan {plan} is done. Every step was checked: {steps}."
WAITS = f"Plan {{plan}} is waiting before step {{number}}, which can't be undone. {{done}}Call {RUN_TOOL} with plan {{plan}} again to ask the user."
STOPPED_AT = "Plan {plan} stopped at step {number} ({what}): {problem}."
UNDONE = "Undone, last one first: {steps}."
NOTHING_TO_UNDO = "Nothing else had been changed."
AS_BEFORE = "Already as before, so left alone: {steps}."
COULD_NOT_UNDO = "COULD NOT BE UNDONE, so look at it yourself: {steps}."
PUT_BACK = "To put it back yourself, last one first: {steps}. "
STOPPED_BY_THE_OWNER = "you stopped it"
MAY_COME_LATE = "nothing changed yet, but it was asked for and may still happen"
CANNOT_BE_UNDONE = "this kind of step has no undo"
NOT_SENT = "nothing was sent"
SURELY_REFUSED = re.compile(r"\b(?:Proxmox|PufferPanel) said (?:4(?!08)\d\d|50[01]):|^(?:There's no guest |Couldn't check the guests before )")
STOPPED_TITLE = "Homelab plan stopped"
STOPPED_WHILE_WAITING = "Plan {plan} was waiting before step {number} when you stopped it, so it ended there. {done}{left}Nothing was undone. {back}"
FINISHED_TITLE = "Homelab plan was already finished"
FINISHED_FIRST = "{result} It was finished before it could be stopped, so nothing was undone. {back}"
TOLD_OUTCOME = re.compile(r"^Plan (\d{1,9}) (?:is|stopped) ", re.MULTILINE)
INTERRUPTED_TITLE = "Homelab plan interrupted"
INTERRUPTED = ("Plan {plan} was broken off before it was finished, by a restart or a problem. It is never carried on, and what is listed as "
               "in place was not undone. {done}{doing}{undone}{left}{back}"
               "Check your servers, then ask for a new plan if you want one.")
EXPIRED_TITLE = "Homelab plan ran out"
RAN_OUT = "Plan {plan} got no yes for step {number}, so it ended there. {done}{left}Nothing was undone. Ask me if you want that put back."
IN_PLACE = "Done and still in place: {steps}. "
HALF_DONE = "May be half done: {steps}. "
PUT_BACK_BEFORE = "Already put back: {steps}. "
NOT_STARTED = "Not started: {steps}. "

_approved: contextvars.ContextVar = contextvars.ContextVar("homelab_plan_approved", default=None)
clock = time.monotonic
pause = time.sleep


class Refused(ValueError):
    pass


class Unreadable(RuntimeError):
    pass


@contextlib.contextmanager
def on_a_yes_to(card: str | None):
    token = _approved.set(card)
    try:
        yield
    finally:
        _approved.reset(token)


def is_approved(plan: Plan) -> bool:
    approved = _approved.get()
    return isinstance(approved, str) and " ".join(approved.split()) == " ".join(plans.card_of(plan).split())


def is_set_up() -> bool:
    return STATE_TOOL in connections.hub.routes


def is_offered(name: str) -> bool:
    return name not in TOOLS or is_set_up()


def states_of(kind: str) -> list[dict]:
    answer = connections.hub.call(STATE_TOOL, {"kind": kind}, STATE_CHARS)
    try:
        told = json.loads(answer)
        items = told.get("items")
        if not isinstance(items, list):
            raise Unreadable(on_one_line(told.get("error") or "no list came back"))
        return [item for item in items if isinstance(item, dict)]
    except (ValueError, AttributeError):
        raise Unreadable(on_one_line(answer)) from None


def on_one_line(text) -> str:
    return " ".join(str(text).split())[:SHOWN_ANSWER_CHARS].rstrip(".")


def chosen(items: list[dict], wanted: str, id_field: str) -> dict:
    found = [item for item in items if str(item.get(id_field)) == wanted] \
        or [item for item in items if str(item.get("name", "")).casefold() == wanted.casefold()]
    if len(found) != 1:
        raise Refused(f"{'more than one server is' if found else 'no server is'} called {on_one_line(wanted) or 'nothing'}")
    return found[0]


def guest_step(action: str, wanted: str, items: list[dict]) -> Step:
    guest = chosen(items, wanted, "vmid")
    if guest.get("own"):
        raise Refused("that is Arty's own container, which it never stops or starts")
    vmid, name = int(guest["vmid"]), str(guest.get("name", ""))
    shown = f" {name}" if GUEST_NAME.fullmatch(name) else ""
    return Step(action, vmid, name, f"{'CT' if guest.get('kind') == 'CT' else 'VM'} {vmid}{shown}")


def game_step(action: str, wanted: str, items: list[dict]) -> Step:
    server = chosen(items, wanted, "id")
    server_id, name = str(server.get("id")), str(server.get("name", ""))
    if not GAME_ID.fullmatch(server_id):
        raise Refused("that game server has an id Arty can't use")
    shown = f"{name} " if GAME_NAME.fullmatch(name) else ""
    return Step(action, server_id, name, f"game server {shown}({server_id})")


def read_step(asked, items_of: dict) -> Step:
    action = str(asked.get("action") or "") if isinstance(asked, dict) else ""
    if action not in plans.ACTIONS:
        raise Refused(f"the action must be one of {', '.join(plans.ACTIONS)}")
    wanted = str(asked.get("target") or "").strip()
    kind = plans.ACTIONS[action].kind
    if kind == plans.SNAPSHOTS:
        return Step(action, "", "", DESKTOP)
    if kind not in items_of:
        items_of[kind] = states_of(kind)
    return (guest_step if kind == plans.GUESTS else game_step)(action, wanted, items_of[kind])


def check_the_order(steps: tuple[Step, ...], items_of: dict) -> None:
    status = {(kind, item.get("vmid" if kind == plans.GUESTS else "id")): item.get("status") for kind, items in items_of.items() for item in items}
    for number, step in enumerate(steps, 1):
        if step.rules.kind == plans.SNAPSHOTS:
            continue
        place = (step.rules.kind, step.target)
        if status.get(place) != step.rules.before:
            raise Refused(f"step {number} can't {step.what}, because it would be {on_one_line(status.get(place))} by then")
        status[place] = step.rules.after


def read_steps(asked) -> tuple[Step, ...]:
    if not isinstance(asked, list) or not plans.FEWEST_STEPS <= len(asked) <= plans.MOST_STEPS:
        raise Refused(f"a plan has {plans.FEWEST_STEPS} to {plans.MOST_STEPS} steps; do a single one with its own tool")
    items_of: dict[str, list[dict]] = {}
    steps = tuple(read_step(step, items_of) for step in asked)
    check_the_order(steps, items_of)
    return steps


def is_not_the_owner_alone(config: dict) -> bool:
    return person_memory.passes_on_words(config) or person_memory.is_shared(config) or turn_limits.is_private()


def make(arguments: dict, config: dict) -> str:
    if not is_set_up():
        return NOT_SET_UP
    if is_not_the_owner_alone(config):
        return ONLY_WITH_THE_OWNER
    try:
        steps = read_steps(arguments.get("steps"))
    except Refused as refused:
        return f"Not done: no plan was made, {refused}."
    except Unreadable as unreadable:
        return f"Not done: no plan was made, because the servers couldn't be read: {unreadable}."
    expires = time.time() + PLAN_SECONDS
    until = datetime.fromtimestamp(expires, local_zone(config)).strftime(UNTIL_FORMAT)
    if len(plans.plan_card(10 ** 9, steps, until)) > plans.MOST_CARD_CHARS:
        return "Not done: no plan was made, because it is too long to show whole on one Allow card. Split it into two."
    return MADE.format(plan=plans.add(steps, expires, until).id)


@dataclass
class Seen:
    status: str = ""
    uptime: int = 0
    snapshots: frozenset = frozenset()


def look_at(step: Step) -> Seen:
    items = states_of(step.rules.kind)
    if step.rules.kind == plans.SNAPSHOTS:
        return Seen(snapshots=frozenset(str(item.get("name")) for item in items))
    id_field = "vmid" if step.rules.kind == plans.GUESTS else "id"
    found = next((item for item in items if item.get(id_field) == step.target), None)
    if found is None or str(found.get("name", "")) != step.name:
        raise Unreadable("that server isn't there any more under the same name")
    return Seen(str(found.get("status") or "unknown"), int(found.get("uptime") or 0))


def why_not_now(step: Step, seen: Seen) -> str:
    if seen.status != step.rules.before:
        return f"it is {on_one_line(seen.status)}, not {step.rules.before} as planned"
    if step.action == plans.RESTART_GUEST and seen.uptime < LEAST_UPTIME_SECONDS:
        return "it started less than a minute ago, so a restart couldn't be checked"
    return ""


def has_worked(step: Step, before: Seen, now: Seen, seconds: float) -> bool:
    if step.rules.kind == plans.SNAPSHOTS:
        return bool(now.snapshots - before.snapshots)
    if step.action == plans.RESTART_GUEST:
        return now.status == plans.RUNS and 0 < now.uptime <= seconds
    return now.status == step.rules.after


def arguments_for(step: Step) -> dict:
    if step.rules.kind == plans.GUESTS:
        return {"vmid": step.target}
    if step.rules.kind == plans.GAME_SERVERS:
        return {"server": step.target, "action": step.rules.verb}
    return {"note": "part of a homelab plan"}


@dataclass
class Run:
    plan: Plan
    trace: object = None
    done: list[int] = field(default_factory=list)
    unsure: list[int] = field(default_factory=list)
    undone: list[int] = field(default_factory=list)
    was_sent: bool = False

    def is_stopped(self) -> bool:
        return (self.trace is not None and self.trace.is_cancelled()) or engine_guard.is_this_work_cancelled()

    def note(self, doing: int | None) -> None:
        plans.note_progress(self.plan.id, self.done, doing, self.unsure, self.undone)

    def problem_with(self, step: Step, may_stop: bool = True) -> str:
        self.was_sent = False
        try:
            before = look_at(step)
        except Unreadable as unreadable:
            return f"{NOT_SENT}, because its state couldn't be read: {unreadable}"
        if problem := why_not_now(step, before):
            return f"{NOT_SENT}, because {problem}"
        if may_stop and self.is_stopped():
            return STOPPED_BY_THE_OWNER
        self.was_sent, sent_at = True, clock()
        answer = connections.hub.call(step.rules.tool, arguments_for(step))
        if not answer.startswith(step.rules.asks):
            if self.is_there_anyway(step, before, sent_at):
                return ""
            self.was_sent = not SURELY_REFUSED.search(answer)
            return f"it was refused or failed: {on_one_line(answer)}"
        return self.failed_check(step, before, sent_at, may_stop)

    def is_there_anyway(self, step: Step, before: Seen, sent_at: float) -> bool:
        try:
            return has_worked(step, before, look_at(step), clock() - sent_at)
        except Unreadable:
            return False

    def failed_check(self, step: Step, before: Seen, sent_at: float, may_stop: bool) -> str:
        last = ""
        while True:
            try:
                now = look_at(step)
                if has_worked(step, before, now, clock() - sent_at):
                    return ""
                last = f"it is {on_one_line(now.status)}" if now.status else "nothing new is listed"
            except Unreadable as unreadable:
                last = f"its state couldn't be read: {unreadable}"
            if may_stop and self.is_stopped():
                return STOPPED_BY_THE_OWNER
            if clock() - sent_at >= CHECK_SECONDS:
                return f"its check failed ({step.rules.check}): after {CHECK_SECONDS} seconds {last}"
            pause(SECONDS_BETWEEN_CHECKS)

    def may_come_late(self, places: list[int], status: str) -> bool:
        return any(place in self.unsure and self.plan.steps[place].rules.after != status for place in places)

    def undo(self, places: list[int]) -> tuple[str, str]:
        self.was_sent = False
        first = self.plan.steps[places[0]]
        if not first.can_be_undone:
            return COULD_NOT_UNDO, CANNOT_BE_UNDONE
        try:
            status = look_at(first).status
        except Unreadable as unreadable:
            return COULD_NOT_UNDO, f"its state couldn't be read: {unreadable}"
        if status == first.rules.before:
            return (COULD_NOT_UNDO, MAY_COME_LATE) if self.may_come_late(places, status) else (AS_BEFORE, "")
        problem = self.problem_with(first.undoing(), may_stop=False)
        return (COULD_NOT_UNDO, problem) if problem else (UNDONE, "")

    def note_undone(self, places: list[int], is_back: bool) -> None:
        if not is_back and not self.was_sent:
            return
        self.done = [place for place in self.done if place not in places]
        self.unsure = [place for place in self.unsure if place not in places]
        (self.undone if is_back else self.unsure).extend(places)

    def undo_from(self, places: list[int]) -> list[str]:
        told: dict[str, list[str]] = {UNDONE: [], AS_BEFORE: [], COULD_NOT_UNDO: []}
        left: list[int] = []
        for together in by_server(self.plan, places):
            self.note(together[-1])
            ending, problem = self.undo(together)
            self.note_undone(together, ending != COULD_NOT_UNDO)
            shown = plans.numbered(self.plan, reversed(together))
            told[ending].append(f"{shown}: {problem}" if problem else shown)
            left += together if problem else []
        self.note(None)
        lines = [line.format(steps=("; " if line == COULD_NOT_UNDO else ", ").join(shown)) for line, shown in told.items() if shown]
        return [*(lines or [NOTHING_TO_UNDO]), how_to_put_back(self.plan, left, left)]

    def stopped(self, place: int, problem: str) -> str:
        step, first_untouched = self.plan.steps[place], place + 1 if self.was_sent else place
        self.unsure = [place] if self.was_sent else []
        head = STOPPED_AT.format(plan=self.plan.id, number=place + 1, what=step.what, problem=problem)
        lines = [head, *self.undo_from([*self.done, *self.unsure]), not_started(self.plan, range(first_untouched, len(self.plan.steps)))]
        result = "\n".join(line.strip() for line in lines if line)
        plans.end(self.plan.id, plans.RUNNING, plans.STOPPED, result)
        if self.is_stopped():
            tell(STOPPED_TITLE, result)
        return result

    def waiting(self, place: int) -> str:
        plans.end(self.plan.id, plans.RUNNING, plans.PAUSED)
        return WAITS.format(plan=self.plan.id, number=place + 1, done=in_place(self.plan, self.done))

    def carry_out(self) -> str:
        first = self.plan.next_step
        has_its_own_yes = self.plan.state == plans.PAUSED
        for place in range(first, len(self.plan.steps)):
            step = self.plan.steps[place]
            self.was_sent = False
            if self.is_stopped():
                return self.stopped(place, STOPPED_BY_THE_OWNER)
            if not step.can_be_undone and not (has_its_own_yes and place == first):
                return self.waiting(place)
            self.note(place)
            if problem := self.problem_with(step):
                return self.stopped(place, problem)
            self.done.append(place)
            self.note(None)
        result = WHOLE_PLAN_DONE.format(plan=self.plan.id, steps=plans.numbered(self.plan, self.done))
        plans.end(self.plan.id, plans.RUNNING, plans.DONE, result)
        if self.is_stopped():
            tell_it_was_finished(plans.get(self.plan.id))
        return result


def tell(title: str, message: str) -> None:
    notify.send(title, message.strip(), category=notify.SERVER, alert_kind=quiet_hours.HOMELAB_PLAN)


def by_server(plan: Plan, places) -> list[list[int]]:
    found: dict[tuple, list[int]] = {}
    for place in sorted(places):
        step = plan.steps[place]
        found.setdefault((step.rules.kind, step.target) if step.can_be_undone else (place,), []).append(place)
    return sorted(found.values(), key=max, reverse=True)


def how_to_put_back(plan: Plan, places, unsure=()) -> str:
    asked = []
    for together in by_server(plan, places):
        first, last = plan.steps[together[0]], plan.steps[together[-1]]
        if first.can_be_undone and (last.rules.after != first.rules.before or together[-1] in unsure):
            asked.append(first.undoing().what)
    return PUT_BACK.format(steps=", ".join(asked)) if asked else ""


def not_started(plan: Plan, places) -> str:
    return NOT_STARTED.format(steps=plans.numbered(plan, places)) if places else ""


def in_place(plan: Plan, done) -> str:
    return IN_PLACE.format(steps=plans.numbered(plan, done)) if done else ""


def refusal(plan: Plan) -> str:
    if plan.can_start:
        return "" if is_approved(plan) else NEEDS_A_YES.format(plan=plan.id)
    return OVER.get(plan.state, OVER[plans.EXPIRED]).format(plan=plan.id)


def run(arguments: dict, config: dict) -> str:
    if not is_set_up():
        return NOT_SET_UP
    if is_not_the_owner_alone(config):
        return ONLY_WITH_THE_OWNER
    plan = plans.named_in(arguments)
    if plan is None:
        return NO_SUCH_PLAN
    if refused := refusal(plan):
        return refused
    if not plans.claim(plan):
        return TAKEN.format(plan=plan.id)
    trace = turn_trace.current()
    try:
        with turn_trace.tracing(None):
            return Run(plan, trace, list(plan.done)).carry_out()
    except Exception:
        log.exception("homelab plan %s broke off", plan.id)
        return interrupt(plans.get(plan.id))


def interrupt(plan: Plan) -> str:
    half_done = sorted({*plan.unsure, *([] if plan.doing is None else [plan.doing])})
    done = [place for place in plan.done if place not in half_done]
    undone = [place for place in plan.undone if place not in half_done]
    left = [place for place in range(len(plan.steps)) if place not in {*half_done, *done, *undone}]
    told = INTERRUPTED.format(
        plan=plan.id, done=in_place(plan, done), left=not_started(plan, left), back=how_to_put_back(plan, [*done, *half_done], half_done),
        doing=HALF_DONE.format(steps=plans.numbered(plan, half_done)) if half_done else "",
        undone=PUT_BACK_BEFORE.format(steps=plans.numbered(plan, undone)) if undone else "")
    if plans.end(plan.id, plan.state, plans.INTERRUPTED, told):
        tell(INTERRUPTED_TITLE, told)
    return told


def tell_it_was_finished(plan: Plan) -> None:
    tell(FINISHED_TITLE, FINISHED_FIRST.format(result=plan.result, back=how_to_put_back(plan, plan.done)))


def stop_waiting(plan: Plan) -> None:
    told = STOPPED_WHILE_WAITING.format(
        plan=plan.id, number=plan.next_step + 1, done=in_place(plan, plan.done), back=how_to_put_back(plan, plan.done),
        left=not_started(plan, range(plan.next_step, len(plan.steps)))).strip()
    if plans.end(plan.id, plans.PAUSED, plans.STOPPED, told):
        tell(STOPPED_TITLE, told)


def tell_after_a_cancel(history: dict | None) -> None:
    said = [message.get("content") or "" for message in (history or {}).get("messages", []) if message.get("tool_name") == RUN_TOOL]
    for plan_id in dict.fromkeys(int(number) for number in TOLD_OUTCOME.findall("\n".join(said))):
        plan = plans.get(plan_id)
        if plan is None:
            continue
        if plan.state == plans.PAUSED:
            stop_waiting(plan)
        elif plan.state == plans.DONE:
            tell_it_was_finished(plan)
        elif plan.state == plans.STOPPED:
            tell(STOPPED_TITLE, plan.result)


def report_interrupted() -> None:
    for plan in plans.in_state(plans.RUNNING, plans.PAUSED):
        log.warning("homelab plan %s was not finished before the restart; never carried on", plan.id)
        interrupt(plan)


def expire_due() -> None:
    for plan in plans.in_state(*plans.STARTABLE):
        if plan.can_start:
            continue
        left = not_started(plan, range(plan.next_step, len(plan.steps)))
        told = RAN_OUT.format(plan=plan.id, number=plan.next_step + 1, done=in_place(plan, plan.done), left=left)
        if plans.end(plan.id, plan.state, plans.EXPIRED, told) and plan.state == plans.PAUSED:
            tell(EXPIRED_TITLE, told)


def tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": properties, "required": required}}}


STEP_FIELDS = {"type": "object", "required": ["action"], "properties": {
    "action": {"type": "string", "enum": list(plans.ACTIONS)},
    "target": {"type": "string", "description": "the guest's number or name, or the game server's name or id; leave out for snapshot_desktop"}}}
TOOLS = {
    MAKE_TOOL: (make, tool(
        MAKE_TOOL,
        f"For a homelab job of {plans.FEWEST_STEPS} to {plans.MOST_STEPS} steps: save a plan of fixed actions in the order they must happen. Each "
        f"step gets its check and its undo by itself. This changes nothing. Then call {RUN_TOOL}.",
        {"steps": {"type": "array", "items": STEP_FIELDS, "minItems": plans.FEWEST_STEPS, "maxItems": plans.MOST_STEPS}}, ["steps"])),
    RUN_TOOL: (run, tool(
        RUN_TOOL,
        "Carry out a saved homelab plan by its number. The user is shown the whole plan and asked first, and asked again before each step that "
        "can't be undone. A failed check stops it and undoes what was done. Tell the user exactly what the result says, also what could not be undone.",
        {"plan": {"type": "integer", "description": f"the number {MAKE_TOOL} gave"}}, ["plan"])),
}
QUIET_HOURS = Named("the quiet hours file", lambda: (quiet_hours.STATE_FILE, quiet_hours.STATE_FILE.with_suffix(".tmp")))
POLICIES = {MAKE_TOOL: ToolPolicy(writes=(BRAIN_DATABASE,), hosts=(TOOL_HUB,)),
            RUN_TOOL: ToolPolicy(writes=(BRAIN_DATABASE, QUIET_HOURS), hosts=(TOOL_HUB,))}
