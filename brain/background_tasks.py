import json
import logging
import time

import allow_cards
import auto_ask
import connections
import engine_guard
import held_actions
import models
import inbox_tidy
import notify
import policy
import private_saves
import secret_scrub
import store
import tryout_places
import tryout_tools
import voice_notes
import turn_limits
import turn_sources

from native_tools import NATIVE_TOOLS
from reply_rules import trim_offers, NOT_RUN, TOOL_FAILED
from steering import on_my_desktop, task_links
from replies import tidy_answer
from native_calls import run_native_safely
from agent_loop import AgentRun, MessageTooLong, run_agent
from archive import archive_turn

log = logging.getLogger("brain")


WORKER_IDLE_SECONDS = 3
CARD_SWEEP_SECONDS = 60
SHORT_REPORT_CHARS = 60


# ---------- background tasks ----------

def fix_still_needed(waiting: dict) -> tuple[bool, str]:
    recheck = waiting.get("recheck")
    if not recheck:
        return True, ""
    try:
        diagnosis = json.loads(connections.hub.call("homelab__diagnose", {"address": recheck["address"], "port": recheck["port"],
                                                              "guest_name": ""}))
    except (ValueError, TypeError, KeyError) as error:
        return True, f"I couldn't check it again first ({error}), so I went ahead as approved. "
    summary = str(diagnosis.get("summary") or "")
    fix = diagnosis.get("fix")
    approved = waiting.get("call") or {}
    if not fix and TOOL_FAILED.search(summary):
        return True, f"I couldn't check it again first ({summary}), so I went ahead as approved. "
    if not fix:
        return False, (f"Not done: by the time the user approved, it no longer needed fixing ({summary}). "
                       "Tell them nothing was restarted.")
    wanted = "homelab__start_guest" if fix.get("action") == "start" else "homelab__restart_guest"
    if wanted != approved.get("name") or fix.get("vmid") != (approved.get("arguments") or {}).get("vmid"):
        return False, (f"Not done: things changed since the user approved ({summary}). Tell them, and ask again "
                       "before doing anything.")
    return True, ""


def run_approved_call(call: dict) -> str:
    return held_actions.scrubbed_result(approved_call_result(call))


def approved_call_result(call: dict) -> str:
    name, arguments = call["name"], call.get("arguments") or {}
    if name == inbox_tidy.APPLY_TOOL:
        return inbox_tidy.apply_approved(inbox_tidy.connected(), arguments)
    if name in NATIVE_TOOLS:
        return run_native_safely(name, arguments, connections.load_config(), True, None)[0]
    return connections.hub.call(name, arguments)


APPROVED = "The user approved. {note}Result:\n{outcome}"
DENIED = "The user said no to this. Don't do it; carry on without it, or finish and report."
SEND_FAILED = "The user approved, but this one failed, so it was not sent: {error}"
NOT_SENT_AFTER_A_FAILURE = "Not sent: an earlier message on the same approval failed first. Ask the user before trying again."
NOT_RUN_WHILE_ASKING = ("Not run: the user was asked about the messages in this step first. Call it again if it is "
                        "still needed.")


MARKED_NOT_RUN = {NOT_RUN: True}


def tool_result(state: dict, name: str, content: str, **mark):
    state["messages"].append({"role": "tool", "content": content, "tool_name": name, **mark})


def held_kinds(calls: list) -> bool:
    return any(held_actions.kind_of(call["name"]) is not None for call in calls)


def run_in_order(calls: list) -> str:
    results = []
    for index, call in enumerate(calls):
        try:
            outcome = run_approved_call(call)
        except Exception as error:  # noqa: BLE001
            log.exception("an approved %s failed after its undo window", call["name"])
            outcome = f"failed, so it was not sent: {secret_scrub.error_text(error)}"
        results.append(f"{call['name']}: {outcome}")
        if held_actions.did_not_work(outcome):
            results += [f"{left['name']}: {NOT_SENT_AFTER_A_FAILURE}" for left in calls[index + 1:]]
            return "failed: " + "\n".join(results)
    return "\n".join(results)


def hold_approved_calls(state: dict, calls: list, note: str, keep_record, config: dict) -> None:
    summary = "; ".join(held_actions.describe(call["name"], call.get("arguments") or {}) for call in calls)
    tool = next(call["name"] for call in calls if held_actions.kind_of(call["name"]) is not None)
    held = held_actions.hold_or_run(tool, {}, lambda: run_in_order(calls), config, summary)
    for index, call in enumerate(calls):
        tool_result(state, call["name"], APPROVED.format(note=note if index == 0 else "", outcome=held))
    keep_record(state)


def run_approved_calls(state: dict, calls: list, note: str, keep_record) -> None:
    if held_kinds(calls) and held_actions.window_seconds(config := connections.load_config()):
        return hold_approved_calls(state, calls, note, keep_record, config)
    for index, call in enumerate(calls):
        try:
            outcome = run_approved_call(call)
        except Exception as error:
            log.exception("an approved %s failed", call["name"])
            tool_result(state, call["name"], SEND_FAILED.format(error=secret_scrub.error_text(error)))
            for left in calls[index + 1:]:
                tool_result(state, left["name"], NOT_SENT_AFTER_A_FAILURE, **MARKED_NOT_RUN)
            keep_record(state)
            return
        policy.remember_tool_result(state.setdefault("context", {}), call["name"], outcome)
        turn_sources.note_read(state["context"], call["name"], call.get("arguments") or {})
        turn_sources.keep_work_for_later(call["name"], call.get("arguments") or {}, state["context"])
        tool_result(state, call["name"], APPROVED.format(note=note if index == 0 else "", outcome=outcome))
        keep_record(state)


def apply_decision(state: dict, waiting: dict, decision: str, note: str, keep_record=lambda state: None):
    call = waiting.get("call") or {}
    calls = [call, *waiting.get("also", [])]
    if waiting.get("kind") != "approval":
        tool_result(state, call.get("name", "ask_user"), "The user says he has done it" + (f": {note}" if note else ".") + " Carry on.")
    elif decision != "approve":
        auto_ask.note_refused(state.setdefault("context", {}), waiting.get("message") or "", calls)
        for refused in calls:
            tool_result(state, refused.get("name", "ask_user"), DENIED)
    else:
        still_needed, recheck_note = fix_still_needed(waiting)
        if still_needed:
            with voice_notes.asked_in(state["messages"]):
                run_approved_calls(state, calls, recheck_note, keep_record)
        else:
            tool_result(state, call.get("name", "ask_user"), recheck_note)
    for name in waiting.get("not_run", []):
        tool_result(state, name, NOT_RUN_WHILE_ASKING, **MARKED_NOT_RUN)


INTERRUPTED_DECISION = ("Arty restarted while carrying out what the user approved, so it may or may not have happened. "
                        "Check whether it took effect before doing anything else, and never do it a second time unasked.")


def carries_out_an_approval(waiting: dict) -> bool:
    return waiting.get("kind") == "approval" and waiting.get("decision") == "approve"


def settle_inbox_card(task: dict, waiting: dict):
    approved = waiting.get("decision") == "approve"
    result = run_approved_call(waiting["call"]) if approved else inbox_tidy.DENIED_TEXT
    store.update_task(task["id"], status="done", waiting=None, result=result)
    notify.send(f"Arty: {task['title']}", result, category=notify.EMAIL)


def process_task(task: dict):
    if task.get("source") == inbox_tidy.SOURCE:
        return settle_inbox_card(task, task["waiting"] or {})
    config = connections.load_config()
    state = task["history"] or {"messages": [{"role": "user", "content": f"Background task #{task['id']}: {task['title']}\n\n{task['instructions']}"}],
                                "context": turn_sources.job_context(task["instructions"])}
    waiting = task["waiting"] or {}
    if waiting.get("decision") and waiting.get("applying"):
        state["messages"].append({"role": "tool", "content": INTERRUPTED_DECISION,
                                  "tool_name": (waiting.get("call") or {}).get("name", "ask_user")})
    elif waiting.get("decision"):
        if carries_out_an_approval(waiting):
            store.update_task(task["id"], waiting={**waiting, "applying": True})
        connections.hub.refresh()
        apply_decision(state, waiting, waiting["decision"], waiting.get("note", ""),
                       lambda done: store.update_task(task["id"], history=done))
    store.update_task(task["id"], history=state, waiting=None)
    outcome = run_agent(config, state, run=AgentRun(background=True, task=task))
    tools_used = (task["tools_used"] or []) + outcome["tools_used"]
    if outcome["status"] == "cancelled" or (store.get_task(task["id"]) or {}).get("status") == "cancelled":
        store.update_task(task["id"], history=state, tools_used=tools_used)
        log.info("task %s cancelled", task["id"])
        return
    if outcome["status"] == "waiting":
        pending = outcome["waiting"]
        if pending["kind"] == "approval":
            allow_cards.hold_task_on_card(task["id"], pending, status="waiting", history=state, tools_used=tools_used)
        else:
            store.update_task(task["id"], status="waiting", history=state, waiting=pending, tools_used=tools_used)
        refreshed = store.get_task(task["id"])
        if pending["kind"] == "approval":
            buttons = task_links(refreshed, [("Approve", "approve"), ("Deny", "deny"), ("Cancel task", "cancel")])
            notify.send(f"Arty wants approval (task #{task['id']})", f"{task['title']}\n\nArty wants to: {pending['message']}", buttons, urgent=True,
                        category=notify.APPROVALS)
        else:
            buttons = task_links(refreshed, [("Done", "done"), ("Cancel task", "cancel")])
            notify.send(f"Arty needs you (task #{task['id']})", f"{task['title']}\n\n{pending['message']}\n\n{on_my_desktop(config)}, "
                        "double-click \"Sign in to websites\", sign in, close that window, then tap Done.", buttons, urgent=True,
                        category=notify.TASKS)
        log.info("task %s waiting for the user: %s", task["id"], turn_limits.for_the_log(pending["message"]))
        return
    answer = tidy_answer(trim_offers(outcome["answer"])) or "(Arty finished without writing a report.)"
    answer = tryout_tools.with_held_note(answer, tryout_tools.held_so_far())
    store.update_task(task["id"], status="done", history=state, result=answer, tools_used=tools_used)
    archive_turn(config, f"[background task #{task['id']}] {task['title']}: {task['instructions'][:500]}", answer, tools_used)
    # A short report ("done", "triggered") is meaningless on its own, e.g. for reminders, so include the job itself.
    message = answer if len(answer) >= SHORT_REPORT_CHARS else f"{task['instructions'][:1000]}\n\n{answer}".strip()
    notify.send(f"Arty: {task['title']}", message, category=notify.TASKS)
    log.info("task %s done", task["id"])


def fail_task(task: dict, error: Exception):
    try:
        store.update_task(task["id"], status="failed", result=f"failed: {secret_scrub.error_text(error)}")
        notify.send(f"Arty: task #{task['id']} failed", f"{task['title']}\n\n{secret_scrub.error_text(error)}", category=notify.TASKS)
    except Exception:
        log.exception("couldn't record that task %s failed", task["id"])


def put_back_in_the_queue(task: dict, error: Exception):
    log.info("task %s goes back in the queue: %s", task["id"], error)
    try:
        store.update_task(task["id"], status="queued")
    except Exception as failure:
        log.exception("couldn't put task %s back in the queue", task["id"])
        fail_task(task, failure)


def was_cancelled(task_id: int) -> bool:
    try:
        return (store.get_task(task_id) or {}).get("status") == "cancelled"
    except tryout_places.TestIsGone:
        return True
    except Exception:
        log.exception("couldn't read whether task %s was cancelled", task_id)
        return False


def worker_step() -> bool:
    if models.manual_rpc_in_use():
        return False
    try:
        task = store.claim_next_task()
    except Exception:
        log.exception("couldn't take the next task")
        return False
    if task is None:
        return False
    carry_out_claimed(task)
    return True


def carry_out_claimed(task: dict) -> None:
    limits = turn_limits.current()._replace(private=private_saves.is_private_task(task))
    with turn_limits.for_turn(limits), tryout_tools.noting_held():
        carry_out(task)


def carry_out(task: dict) -> None:
    log.info("task %s started: %s", task["id"], turn_limits.for_the_log(task["title"]))
    try:
        with engine_guard.background(lambda: was_cancelled(task["id"]), task=True):
            process_task(task)
    except engine_guard.WaitedTooLong as error:
        if not was_cancelled(task["id"]):
            put_back_in_the_queue(task, error)
    except engine_guard.TurnStopped as error:
        if not was_cancelled(task["id"]):
            fail_task(task, error)
    except MessageTooLong as too_long:
        log.info("task %s failed: it did not fit the model's window", task["id"])
        fail_task(task, too_long)
    except Exception as error:
        log.exception("task %s failed", task["id"])
        fail_task(task, error)


def tests_worker_step() -> bool:
    import tryouts

    return tryouts.worker_step()


def worker_loop():
    swept = 0.0
    while True:
        try:
            if time.monotonic() - swept >= CARD_SWEEP_SECONDS:
                allow_cards.expire_due()
                swept = time.monotonic()
            busy = worker_step() or tests_worker_step()
        except Exception:
            log.exception("the task worker hit an error; carrying on")
            busy = False
        if not busy:
            time.sleep(WORKER_IDLE_SECONDS)


ANSWERS = {"approve": "Approved, Arty is carrying on.", "deny": "Denied, Arty will carry on without it.",
           "done": "Thanks, Arty is carrying on."}
ALREADY_ANSWERED_TASK = "That task was already answered, so this answer changed nothing."
CARD_NOT_FOR_THIS_TASK = "That Allow card isn't the one this task is waiting on, so nothing was done."


def cancel_task(task: dict) -> tuple[int, str]:
    if not store.cancel_task(task["id"], allow_cards.not_run_history(task, allow_cards.WITHDRAWN_RESULT)):
        current = store.get_task(task["id"]) or task
        return 409, f"Task is already {current['status']}."
    voice_notes.withdraw(task)
    allow_cards.announce_task_withdrawn(task["id"])
    return 200, "Task cancelled."


def task_card(task: dict, waiting: dict) -> str:
    card_id = waiting.get("card")
    if allow_cards.is_card_id(card_id):
        return card_id
    return allow_cards.hold_task_on_card(task["id"], waiting)


def answer_approval(task: dict, waiting: dict, action: str, note: str, by: str, card_id: str | None) -> tuple[int, str]:
    current = task_card(task, waiting)
    if card_id is not None and card_id != current:
        refused = allow_cards.refusal(allow_cards.owned_card(card_id, allow_cards.OWNER))
        return (refused.status, refused.message) if refused.card is not None else (409, CARD_NOT_FOR_THIS_TASK)
    decided = {**waiting, "card": current, "decision": action, "note": note[:500]}
    answered = allow_cards.answer_task_card(task["id"], current, action == "approve", by, decided)
    return (200, ANSWERS[action]) if answered.status == 200 else (answered.status, answered.message)


def not_waiting(task: dict) -> tuple[int, str]:
    card = store.newest_task_card(task["id"])
    if card is not None and card["state"] != allow_cards.PENDING:
        refused = allow_cards.refusal(card)
        return refused.status, refused.message
    return 409, f"Task isn't waiting (it's {task['status']})."


def decide_task(task_id: int, action: str, note: str = "", by: str = allow_cards.MAIN_KEY_LABEL,
                card_id: str | None = None) -> tuple[int, str]:
    task = store.get_task(task_id)
    if task is None:
        return 404, "No such task."
    if action == "cancel":
        if task["status"] in ("done", "failed", "cancelled"):
            return 409, f"Task is already {task['status']}."
        return cancel_task(task)
    waiting = task["waiting"] or {}
    if task["status"] != "waiting":
        return not_waiting(task)
    expected = ("approve", "deny") if waiting.get("kind") == "approval" else ("done",)
    if action not in expected:
        return 409, f"This task is waiting for: {' or '.join(expected)}."
    if waiting.get("kind") == "approval":
        return answer_approval(task, waiting, action, note, by, card_id)
    if not store.answer_waiting_task(task_id, {**waiting, "decision": action, "note": note[:500]}):
        return 409, ALREADY_ANSWERED_TASK
    return 200, ANSWERS[action]


def public_task(task: dict, with_history: bool = False) -> dict:
    hidden = {"token"} | (set() if with_history else {"history"})
    return {key: value for key, value in task.items() if key not in hidden}
