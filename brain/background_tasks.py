import json
import logging
import time
from typing import NamedTuple

import allow_cards
import auto_ask
import chat_only
import connections
import engine_guard
import gpu_queue
import guest_pairing
import held_actions
import homelab_plans
import models
import inbox_tidy
import later_queue
import leak_guard
import named_note
import notify
import open_page
import outbound_watch
import page_grading
import pc_jobs
import pc_pause
import personal
import plugin_store
import plugins
import policy
import private_saves
import reply_wait
import schedules
import secret_scrub
import store
import tryout_places
import tryout_tools
import voice_notes
import turn_limits
import turn_sources
import turns_taken

from native_tools import NATIVE_TOOLS
from reply_rules import FAILED_NOTE, trim_offers, NOT_RUN, NotRun, SAID_BY_ARTY, TOOL_FAILED
from steering import on_my_desktop, task_links
from replies import tidy_answer
from native_calls import run_native_safely
from agent_loop import (FAILED_AFTER_A_YES, AgentRun, MessageTooLong, how_it_went, refusal_after_a_yes, run_agent, run_agreed_hub_call, run_at_once, situation,
                        turn_after_a_yes, was_not_run, with_failure_noted)
from archive import archive_turn

log = logging.getLogger("brain")


WORKER_IDLE_SECONDS = 3
CARD_SWEEP_SECONDS = 60
SHORT_REPORT_CHARS = 60
DONE_BY_CODE = (guest_pairing.SOURCE, inbox_tidy.SOURCE, plugins.SOURCE)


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


class Job(NamedTuple):
    state: dict
    question: str = ""
    task: dict | None = None


PLUGIN_NEEDS_A_CHAT = "I couldn't run that: a plugin only runs in your own chat, never in a background job, so ask me for it there."


def tell_that_a_plugin_needs_a_chat(task: dict | None) -> str:
    notify.send("Arty: a plugin was not run", f"{task['title']}\n\n{PLUGIN_NEEDS_A_CHAT}" if task else PLUGIN_NEEDS_A_CHAT, category=notify.TASKS)
    return NotRun(PLUGIN_NEEDS_A_CHAT)


def run_approved_call(call: dict, job: Job | None = None) -> str:
    change = turns_taken.step_started(call["name"])
    with leak_guard.agreed_call(call["name"], call.get("arguments")):
        result = approved_call_result(call, job or Job({"messages": []}))
    turns_taken.step_finished(change, how_it_went(call["name"], str(result), not was_not_run(call["name"], result)),
                              str(result) if call["name"] in NATIVE_TOOLS else "")
    scrubbed = held_actions.scrubbed_result(result)
    return NotRun(scrubbed) if was_not_run(call["name"], result) else scrubbed


def approved_call_result(call: dict, job: Job) -> str:
    name, arguments = call["name"], call.get("arguments") or {}
    if name == inbox_tidy.APPLY_TOOL:
        return inbox_tidy.apply_approved(inbox_tidy.connected(), arguments)
    config = connections.load_config()
    turn = turn_after_a_yes(config, job.state, job.task)
    if refused := refusal_after_a_yes(turn, name, arguments):
        return NotRun(refused)
    if plugin_store.is_plugin_tool(name):
        return tell_that_a_plugin_needs_a_chat(job.task)
    if name == page_grading.TOOL:
        arguments = page_grading.checked_arguments(arguments)
    auto_ask.note_call(name, arguments, situation(turn))
    with outbound_watch.for_tool(name), personal.saving_outside_text(name in named_note.KEEPS_WORDS):
        result = run_native_safely(name, arguments, config, True, job.task)[0] if name in NATIVE_TOOLS else \
            run_agreed_hub_call(turn, name, arguments, job.question, hold_or_run=run_at_once)
    auto_ask.note_done(name, arguments, turn.context)
    return open_page.outcome_of_a_press(call, turn.context, result)


APPROVED = "The user approved. {note}Result:\n{outcome}"
DENIED = "The user said no to this. Don't do it; carry on without it, or finish and report."
SEND_FAILED = "The user approved, but this one failed, so it was not sent: {error}"
NOT_SENT_AFTER_A_FAILURE = "Not sent: an earlier message on the same approval failed first. Ask the user before trying again."
NOT_RUN_WHILE_ASKING = ("Not run: the user was asked about another call of this step first. Call it again if it is "
                        "still needed.")


MARKED_NOT_RUN = {NOT_RUN: True}
MARKED_SAID_BY_ARTY = {SAID_BY_ARTY: True}
STOPPED_BY_A_RECHECK = ("Not done: by the time the user approved, things had changed or it no longer needed fixing. Nothing was restarted. "
                        "Tell them, and ask again before doing anything.")


PAGE_HAS_CHANGED = ("Not done: the page in the browser is no longer the one the user approved this for, or that item is something else now. "
                    "Nothing was pressed. Read the page, and ask again before doing anything.")


def tool_result(state: dict, name: str, content: str, **mark):
    state["messages"].append({"role": "tool", "content": content, "tool_name": name, **mark})


def held_kinds(calls: list) -> bool:
    return any(held_actions.kind_of(call["name"]) is not None for call in calls)


def run_in_order(calls: list, job: Job) -> str:
    results = []
    for index, call in enumerate(calls):
        try:
            outcome = run_approved_call(call, job)
        except Exception as error:  # noqa: BLE001
            log.exception("an approved %s failed after its undo window", call["name"])
            outcome = f"failed, so it was not sent: {secret_scrub.error_text(error)}"
        results.append(f"{call['name']}: {outcome}")
        if held_actions.did_not_work(outcome):
            results += [f"{left['name']}: {NOT_SENT_AFTER_A_FAILURE}" for left in calls[index + 1:]]
            return "failed: " + "\n".join(results)
    return "\n".join(results)


def with_the_page_as_agreed(calls: list, job: Job) -> Job:
    if not any(call["name"] in policy.PAGE_ACTIONS for call in calls):
        return job
    return job._replace(state={**job.state, "context": dict(job.state.get("context") or {})})


def hold_approved_calls(state: dict, calls: list, note: str, keep_record, config: dict, job: Job) -> None:
    summary = "; ".join(held_actions.describe(call["name"], call.get("arguments") or {}) for call in calls)
    tool = next(call["name"] for call in calls if held_actions.kind_of(call["name"]) is not None)
    agreed = with_the_page_as_agreed(calls, job)
    held = held_actions.hold_or_run(tool, {}, lambda: run_in_order(calls, agreed), config, summary)
    for index, call in enumerate(calls):
        tool_result(state, call["name"], APPROVED.format(note=note if index == 0 else "", outcome=held))
    keep_record(state)


def run_approved_calls(state: dict, calls: list, note: str, keep_record, question: str = "", task: dict | None = None) -> None:
    job = Job(state, question, task)
    if held_kinds(calls) and held_actions.window_seconds(config := connections.load_config()):
        return hold_approved_calls(state, calls, note, keep_record, config, job)
    failed = state.setdefault("context", {}).setdefault(FAILED_AFTER_A_YES, [])
    for index, call in enumerate(calls):
        try:
            outcome = run_approved_call(call, job)
        except Exception as error:
            log.exception("an approved %s failed", call["name"])
            told = SEND_FAILED.format(error=secret_scrub.error_text(error))
            failed.append((call["name"], told))
            tool_result(state, call["name"], told + FAILED_NOTE)
            for left in calls[index + 1:]:
                tool_result(state, left["name"], NOT_SENT_AFTER_A_FAILURE, **MARKED_NOT_RUN)
            keep_record(state)
            return
        policy.remember_tool_result(state["context"], call["name"], outcome)
        turn_sources.note_read(state["context"], call["name"], call.get("arguments") or {})
        turn_sources.keep_work_for_later(call["name"], call.get("arguments") or {}, state["context"])
        told = with_failure_noted(failed, call["name"], outcome)
        tool_result(state, call["name"], APPROVED.format(note=note if index == 0 else "", outcome=told),
                    **(MARKED_NOT_RUN if isinstance(outcome, NotRun) else {}))
        keep_record(state)


def apply_decision(state: dict, waiting: dict, decision: str, note: str, keep_record=lambda state: None, task: dict | None = None):
    if pc_pause.is_paused_for_the_pc(waiting):
        return pc_pause.note_not_run(state, waiting)
    call = waiting.get("call") or {}
    calls = [call, *waiting.get("also", [])]
    if waiting.get("kind") != "approval":
        tool_result(state, call.get("name", "ask_user"), "The user says he has done it" + (f": {note}" if note else ".") + " Carry on.",
                    **MARKED_SAID_BY_ARTY)
    elif decision != "approve":
        auto_ask.note_refused(state.setdefault("context", {}), waiting.get("message") or "", calls)
        for refused in calls:
            tool_result(state, refused.get("name", "ask_user"), DENIED, **MARKED_SAID_BY_ARTY)
    elif not all(open_page.is_as_agreed(agreed, state.setdefault("context", {})) for agreed in calls):
        told = state["context"].get("gave_up") or PAGE_HAS_CHANGED
        tool_result(state, call.get("name", "ask_user"), told, **{SAID_BY_ARTY: told})
    else:
        still_needed, recheck_note = fix_still_needed(waiting)
        if still_needed:
            with voice_notes.asked_in(state["messages"]), homelab_plans.on_a_yes_to(auto_ask.action_on(waiting.get("message"))):
                run_approved_calls(state, calls, recheck_note, keep_record, waiting.get("message") or "", task)
        else:
            tool_result(state, call.get("name", "ask_user"), recheck_note, **{SAID_BY_ARTY: STOPPED_BY_A_RECHECK})
    for name in waiting.get("not_run", []):
        tool_result(state, name, NOT_RUN_WHILE_ASKING, **MARKED_NOT_RUN)


INTERRUPTED_DECISION = ("Arty restarted while carrying out what the user approved, so it may or may not have happened. "
                        "Check whether it took effect before doing anything else, and never do it a second time unasked.")


def carries_out_an_approval(waiting: dict) -> bool:
    return waiting.get("kind") == "approval" and waiting.get("decision") == "approve"


def is_too_late_to_carry_out(waiting: dict) -> bool:
    return carries_out_an_approval(waiting) and not waiting.get("applying") and allow_cards.has_run_out(waiting)


def end_too_late(task: dict) -> None:
    store.update_task(task["id"], status="cancelled", history=allow_cards.not_run_history(task, allow_cards.RAN_OUT_RESULT) or task["history"],
                      waiting=None, result=allow_cards.RAN_OUT_TASK_RESULT)
    log.info("task %s was approved too long ago to carry out", task["id"])
    notify.send(f"Arty: task #{task['id']} was not done", f"{task['title']}\n\n{allow_cards.RAN_OUT_TASK_RESULT}", category=notify.TASKS)


ASKED_ALREADY = "Not done: an earlier run of this job (task #{id}) still waits for the user's answer about exactly this step."


def calls_waiting_in(waiting: dict) -> list[str]:
    return [auto_ask.call_key(call.get("name") or "", call.get("arguments") or {}) for call in [waiting.get("call") or {}, *waiting.get("also", [])]]


def run_that_asks_the_same(task: dict, pending: dict) -> int | None:
    if task.get("schedule_id") is None:
        return None
    asked = calls_waiting_in(pending)
    return next((earlier["id"] for earlier in store.waiting_runs(task["schedule_id"])
                 if (earlier["waiting"] or {}).get("kind") == "approval" and calls_waiting_in(earlier["waiting"]) == asked), None)


def settle_inbox_card(task: dict, waiting: dict):
    if pc_pause.is_outdated(waiting, {}):
        allow_cards.hold_task_on_card(task["id"], pc_pause.without_the_answer(waiting), status="waiting")
        return ask_for_approval(task, waiting["message"])
    approved = waiting.get("decision") == "approve"
    result = run_approved_call(waiting["call"]) if approved else inbox_tidy.DENIED_TEXT
    store.update_task(task["id"], status="done", waiting=None, result=result)
    notify.send(f"Arty: {task['title']}", result, category=notify.EMAIL)


def ask_for_approval(task: dict, message: str) -> None:
    buttons = task_links(store.get_task(task["id"]), [("Approve", "approve"), ("Deny", "deny"), ("Cancel task", "cancel")])
    notify.send(f"Arty wants approval (task #{task['id']})", f"{task['title']}\n\nArty wants to: {message}", buttons, urgent=True,
                category=notify.APPROVALS)


def process_task(task: dict):
    if task.get("source") == guest_pairing.SOURCE:
        return guest_pairing.settle(task)
    with leak_guard.watching([task["instructions"]]) as guard, \
            turns_taken.for_job(task["id"], lambda: not turn_limits.is_private()):
        work_on(task, guard)


def work_on(task: dict, guard: leak_guard.Guard):
    if is_too_late_to_carry_out(task["waiting"] or {}):
        return end_too_late(task)
    if task.get("source") == inbox_tidy.SOURCE:
        return settle_inbox_card(task, task["waiting"] or {})
    if task.get("source") == plugins.SOURCE:
        return plugins.settle(task, task["waiting"] or {})
    config = connections.load_config()
    state = task["history"] or {"messages": [{"role": "user", "content": f"Background task #{task['id']}: {task['title']}\n\n{task['instructions']}"}],
                                "context": turn_sources.job_context(task["instructions"])}
    waiting = task["waiting"] or {}
    if waiting.get("decision") and waiting.get("applying"):
        state["messages"].append({"role": "tool", "content": INTERRUPTED_DECISION,
                                  "tool_name": (waiting.get("call") or {}).get("name", "ask_user"), **MARKED_SAID_BY_ARTY})
    elif pc_pause.is_outdated(waiting, state):
        pc_pause.note_not_run(state, waiting)
    elif waiting.get("decision"):
        if carries_out_an_approval(waiting):
            store.update_task(task["id"], waiting={**waiting, "applying": True})
        connections.hub.refresh()
        apply_decision(state, waiting, waiting["decision"], waiting.get("note", ""),
                       lambda done: store.update_task(task["id"], history=done), task)
    store.update_task(task["id"], history=state, waiting=None)
    outcome = run_agent(config, state, run=AgentRun(background=True, task=task))
    tools_used = (task["tools_used"] or []) + outcome["tools_used"]
    if outcome["status"] == "cancelled" or (store.get_task(task["id"]) or {}).get("status") == "cancelled":
        store.update_task(task["id"], history=state, tools_used=tools_used)
        log.info("task %s cancelled", task["id"])
        return
    if outcome["status"] == "waiting":
        pending = outcome["waiting"]
        if pending["kind"] == "approval" and (asked_in := run_that_asks_the_same(task, pending)) is not None:
            store.update_task(task["id"], status="cancelled", waiting=None, tools_used=tools_used, result=ASKED_ALREADY.format(id=asked_in),
                              history=allow_cards.not_run_history({"history": state, "waiting": pending}, ASKED_ALREADY.format(id=asked_in)))
            log.info("task %s asks what task %s already waits for, so no second card was made", task["id"], asked_in)
            return
        if pending["kind"] == "approval":
            allow_cards.hold_task_on_card(task["id"], pending, status="waiting", history=state, tools_used=tools_used)
        else:
            store.update_task(task["id"], status="waiting", history=state, waiting=pending, tools_used=tools_used)
        if pending["kind"] == "approval":
            ask_for_approval(task, pending["message"])
        elif pc_pause.is_paused_for_the_pc(pending):
            pc_pause.carry_on_tasks()
        else:
            buttons = task_links(store.get_task(task["id"]), [("Done", "done"), ("Cancel task", "cancel")])
            notify.send(f"Arty needs you (task #{task['id']})", f"{task['title']}\n\n{pending['message']}\n\n{on_my_desktop(config)}, "
                        "double-click \"Sign in to websites\", sign in, close that window, then tap Done.", buttons, urgent=True,
                        category=notify.TASKS)
        log.info("task %s waiting for the user: %s", task["id"], turn_limits.for_the_log(pending["message"]))
        return
    answer = tidy_answer(trim_offers(outcome["answer"])) or "(Arty finished without writing a report.)"
    answer = guard.finished(tryout_tools.with_held_note(answer, tryout_tools.held_so_far()))
    with secret_scrub.may_show([*guard.here, *guard.read]):
        kept = leak_guard.saying_what_was_left_out(secret_scrub.scrubbed_for_the_owner(answer), answer)
        store.update_task(task["id"], status="done", history=state, result=kept, tools_used=tools_used)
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


def needs_a_model(task: dict) -> bool:
    return task["source"] not in (*DONE_BY_CODE, *store.VOICE_NOTE_SOURCES, *store.DONE_ELSEWHERE)


def tell_which_tasks_wait(why: str) -> None:
    for task in filter(needs_a_model, store.list_tasks("queued", gpu_queue.MOST_WAITING)):
        chat_only.tell_a_job_waits(f"task {task['id']}", task["title"], why)


def worker_step() -> bool:
    if models.manual_rpc_in_use():
        return False
    try:
        why_they_wait = chat_only.why_jobs_wait()
        if why_they_wait:
            tell_which_tasks_wait(why_they_wait)
        task = store.claim_next_task(DONE_BY_CODE if why_they_wait else ())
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
    kind = gpu_queue.kind_of_task(task.get("source"), bool(task.get("history")))
    with gpu_queue.worker.busy_with(kind, lambda: is_done(task["id"])):
        carry_out_safely(task)


def is_done(task_id: int) -> bool:
    return (store.get_task(task_id) or {}).get("status") == "done"


def carry_out_safely(task: dict) -> None:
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


INTERRUPTED = ("Interrupted: Arty restarted while this was running, so it was stopped and not started again. Part of it may have been "
               "done already. Ask again if you still want it.")
OUTCOME_LOST = ("Interrupted: something went wrong while this was running and how it ended couldn't be saved. Part of it may have been "
                "done already. Ask again if you still want it.")
DAMAGED_TITLE = "Arty's saved data couldn't be read"
DAMAGED = ("Arty's database was damaged, so it started a new one. Reminders, tasks and lists from before are missing until it is "
           "repaired. The old file is kept as {path}.")
LONGEST_WAIT_FOR_CHATS_SECONDS = 10 * 60
turn_takers = {gpu_queue.LECTURE: gpu_queue.shared_turn.lend}


def close_what_was_left_running() -> None:
    schedules.guarded("questions left without an answer", later_queue.put_back_unanswered)
    schedules.guarded("tasks left running", lambda: report_interrupted_tasks(OUTCOME_LOST))


def report_after_a_restart() -> None:
    while store.damaged_copies:
        notify.send(DAMAGED_TITLE, DAMAGED.format(path=store.damaged_copies.pop()), category=notify.TASKS)
    report_interrupted_tasks()
    homelab_plans.report_interrupted()


def report_interrupted_tasks(why: str = INTERRUPTED) -> None:
    for task in store.interrupted_tasks():
        told = " ".join(filter(None, [why, turns_taken.done_by_job(task["id"])]))
        if store.finish_running_task(task["id"], "failed", told):
            store.update_task(task["id"], waiting=None)
            log.warning("task %s was left running; not started again", task["id"])
            notify.send(f"Arty: task #{task['id']} was interrupted", f"{task['title']}\n\n{told}", category=notify.TASKS)


def jobs_in_order() -> list[str]:
    try:
        return [entry.job for entry in gpu_queue.line()]
    except Exception:
        log.exception("couldn't read the line of waiting jobs, so only background tasks are taken")
        return []


def took_a_turn(job: str, taker) -> bool:
    try:
        return taker()
    except Exception:
        log.exception("a waiting %s couldn't take its turn, so the jobs behind it go first", job)
        return False


def line_step() -> bool:
    if jobs_in_order():
        reply_wait.wait_for_the_reply(LONGEST_WAIT_FOR_CHATS_SECONDS)
    takers = {**turn_takers, gpu_queue.TASK: worker_step}
    return any(took_a_turn(job, takers[job]) for job in dict.fromkeys([*jobs_in_order(), gpu_queue.TASK]) if job in takers)


def look_over_waiting_jobs() -> None:
    for look in (allow_cards.expire_due, close_what_was_left_running, pc_jobs.sweep_or_log, homelab_plans.expire_due, pc_pause.carry_on_tasks):
        try:
            look()
        except Exception:
            log.exception("one look over the waiting jobs failed; the others and the jobs themselves go on: %s", look)


def worker_loop():
    swept = 0.0
    while True:
        try:
            if time.monotonic() - swept >= CARD_SWEEP_SECONDS:
                look_over_waiting_jobs()
                swept = time.monotonic()
            busy = line_step() or tests_worker_step()
        except Exception:
            log.exception("the task worker hit an error; carrying on")
            busy = False
        if not busy:
            time.sleep(WORKER_IDLE_SECONDS)


ANSWERS = {"approve": "Approved, Arty is carrying on.", "deny": "Denied, Arty will carry on without it.",
           "done": "Thanks, Arty is carrying on."}
ALREADY_ANSWERED_TASK = "That task was already answered, so this answer changed nothing."
NAME_THE_CARD = ("ArtyCode's questions are answered one by one, and this answer didn't say which one it is for, so nothing was done. Answer on the "
                 "newest Allow card. If that doesn't help, update the app.")
CARD_NOT_FOR_THIS_TASK = "That Allow card isn't the one this task is waiting on, so nothing was done."


def cancel_task(task: dict) -> tuple[int, str]:
    if not store.cancel_task(task["id"], allow_cards.not_run_history(task, allow_cards.WITHDRAWN_RESULT)):
        current = store.get_task(task["id"]) or task
        return 409, f"Task is already {current['status']}."
    schedules.guarded("homelab plans of a cancelled task", lambda: homelab_plans.tell_after_a_cancel(task["history"]))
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
    decided = pc_pause.with_its_time({**waiting, "card": current, "decision": action, "note": note[:500]})
    answered = allow_cards.answer_task_card(task["id"], current, action == "approve", by, decided)
    if answered.status == 200 and task["source"] == guest_pairing.SOURCE:
        guest_pairing.settle({**task, "waiting": decided})
        return 200, store.get_task(task["id"])["result"]
    return (200, ANSWERS[action]) if answered.status == 200 else (answered.status, answered.message)


def not_waiting(task: dict) -> tuple[int, str]:
    card = store.newest_task_card(task["id"])
    if card is not None and card["state"] != allow_cards.PENDING:
        refused = allow_cards.refusal(card)
        return refused.status, refused.message
    return 409, f"Task isn't waiting (it's {task['status']})."


FRONT = "front"


def move_to_front(task: dict) -> tuple[int, str]:
    if not store.move_task_to_front(task["id"]):
        current = store.get_task(task["id"]) or task
        return 409, f"Only a task waiting in line can move to the front (it's {current['status']})."
    return 200, "That task is next in line."


def decide_task(task_id: int, action: str, note: str = "", by: str = allow_cards.MAIN_KEY_LABEL,
                card_id: str | None = None) -> tuple[int, str]:
    task = store.get_task(task_id)
    if task is None:
        return 404, "No such task."
    if action == "cancel":
        if task["status"] in ("done", "failed", "cancelled"):
            return 409, f"Task is already {task['status']}."
        return cancel_task(task)
    if action == FRONT:
        return move_to_front(task)
    waiting = task["waiting"] or {}
    if task["status"] != "waiting":
        return not_waiting(task)
    if pc_pause.is_paused_for_the_pc(waiting):
        return 409, pc_pause.HAND_IT_BACK
    expected = ("approve", "deny") if waiting.get("kind") == "approval" else ("done",)
    if action not in expected:
        return 409, f"This task is waiting for: {' or '.join(expected)}."
    if waiting.get("kind") == "approval" and card_id is None and task["source"] == store.ARTY_CODE:
        return 409, NAME_THE_CARD
    if waiting.get("kind") == "approval":
        return answer_approval(task, waiting, action, note, by, card_id)
    if not store.answer_waiting_task(task_id, {**waiting, "decision": action, "note": note[:500]}):
        return 409, ALREADY_ANSWERED_TASK
    return 200, ANSWERS[action]


def public_task(task: dict, with_history: bool = False) -> dict:
    hidden = {"token", "front", "chat"} | (set() if with_history else {"history"})
    return {key: value for key, value in task.items() if key not in hidden}


def public_tasks(tasks: list[dict], with_history: bool = False) -> list[dict]:
    listed = gpu_queue.with_places(gpu_queue.TASK, [public_task(task, with_history) for task in tasks])
    why = chat_only.why_jobs_wait() if any(task["status"] == "queued" for task in tasks) else None
    return [{**item, "waits_because": why} if why and item["status"] == "queued" and needs_a_model(item) else item for item in listed]
