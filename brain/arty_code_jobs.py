import http.client
import logging
import signal
import threading
import time
from collections import deque
from collections.abc import Callable

import allow_cards
import archive
import arty_code
import arty_code_checks
import arty_code_git
import arty_code_request
import arty_code_server
import arty_code_worker
import background_tasks
import connections
import helper_jobs
import notify
import pc_job_chat
import secret_scrub
import store
import turn_limits
from steering import task_links

log = logging.getLogger("brain.arty_code_jobs")

TOOL = "arty_code"
STATE = "arty_code"
IDLE_SECONDS = 2
PROGRESS_SECONDS = 1
STOP_LOOK_SECONDS = 0.5
STEP_CHARS = 160
QUESTION_CHARS = 1500
REPORT_CHARS = 4000
LINE_BREAK = " \u23ce "
OPEN_STATUSES = ("queued", "running", "waiting")
LIMITS = arty_code_worker.Limits()
is_stopping = threading.Event()
stop_listeners: list[Callable[[], None]] = []

CARD = ("Pass this coding job to ArtyCode?\nJob: {job}\nFolder: {folder}\nIt may read and change files in that folder and run commands "
        "there, under its own approval rules. Anything it asks comes back to you.\n{where} Don't count on a sandbox: its commands can do all that "
        "this account may.\nEdits land directly in that folder and I can't undo them, so commit or copy your work first.")
AS_AN_ACCOUNT = "It runs on this computer as the account {account}."
ON_ITS_OWN_SERVER = "It runs on a server of its own, under that server's account."
QUESTION_CARD = "ArtyCode asks, about job #{id}: \"{question}\"\nAllow means yes and Deny means no. A yes counts once. I wait one hour, then the job ends."
CUT_OFF = "\nThe question is longer than what is shown here, so say no if you aren't sure."
ASKED = "I can pass this to ArtyCode, in {folder}. Nothing has started: it waits for your yes on the Allow card (job #{id})."
WHICH_FOLDER = "ArtyCode only works in the folders in Arty's settings, so nothing has started. Name one of these: {names}."
WAITS_FOR_A_YES = "ArtyCode job #{id} waits for your answer on its Allow card."
IN_LINE = "ArtyCode job #{id} is in line and starts by itself. ArtyCode does one job at a time."
AT_WORK = "ArtyCode is working on job #{id}. Its last step: {step}"
NO_STEP_YET = "it hasn't reported one yet."
STOPPING = "I'm stopping ArtyCode job #{id}."
SAID_NO = "Not started: you said no. Nothing was done."
NOT_SET_UP = "ArtyCode isn't set up any more."
FOLDER_GONE = "That folder isn't one ArtyCode may work in any more, or it now leads somewhere else through a link."
STOPPED = "Stopped, as you asked."
FINISHED = "ArtyCode says it is finished."
REPORTED = "It reported: \"{said}\""
CHECKED = "What I checked myself: {files} {tests}"
PART_MAY_BE_DONE = "Part of it may have been done."
MAY_STILL_WORK_THERE = ("I couldn't make sure that its session on ArtyCode's own server ended. It may still be working in the folder, and the next job may be "
                        "turned down until it ends, so check there or restart that server.")
CHECK_THERE = "I closed the line to it, but it runs on its own server, so check there that it stopped."


def left_session_is_over(session: dict) -> bool:
    place = place_now()
    if place is None or place.address != session["address"]:
        return False
    try:
        return arty_code_server.Session(arty_code_server.Api(place.address, place.key()), session["id"]).end()
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.warning("couldn't end the session a job left: %s", secret_scrub.error_text(error))
        return False


def end_left(tasks: list[dict]) -> None:
    for task in tasks:
        session = ((task["history"] or {}).get(STATE) or {}).get("session")
        is_over = session is None or left_session_is_over(session)
        words = background_tasks.INTERRUPTED if is_over else f"{background_tasks.INTERRUPTED} {MAY_STILL_WORK_THERE}"
        if store.end_task(task["id"], "failed", words, OPEN_STATUSES) or not is_over:
            notify.send(f"Arty: task #{task['id']} was interrupted", f"{task['title']}\n\n{words}", category=notify.TASKS)
        if session is not None:
            store.note_arty_code_session(task["id"], None)


def init() -> None:
    end_left(store.unfinished_arty_code_tasks())


def place_now() -> arty_code.Place | None:
    return arty_code.place_in(connections.load_config())


def open_job(chat: str) -> dict | None:
    return next((task for status in OPEN_STATUSES[::-1] for task in store.list_tasks(status, chat=chat) if task["source"] == store.ARTY_CODE), None)


def is_at_work_for(chat: str) -> bool:
    return bool(chat) and any(task["source"] == store.ARTY_CODE for status in ("queued", "running") for task in store.list_tasks(status, chat=chat))


def forget_chat(chat: str) -> None:
    while chat and (task := open_job(chat)) is not None:
        background_tasks.cancel_task(task)
    if chat and store.remove_arty_code_tasks(chat):
        allow_cards.tell_followers()


def how_far(task: dict) -> str:
    words = {"waiting": WAITS_FOR_A_YES, "queued": IN_LINE}.get(task["status"], AT_WORK)
    return words.format(id=task["id"], step=task["result"] or NO_STEP_YET)


def about_a_job(typed: str, chat: str) -> str | None:
    asks, stops = arty_code_request.HOW_FAR.fullmatch(typed), arty_code_request.STOP.fullmatch(typed)
    task = open_job(chat) if asks or stops else None
    if task is None:
        return None
    if asks:
        return how_far(task)
    status, told = background_tasks.cancel_task(task)
    return STOPPING.format(id=task["id"]) if status == 200 else told


def where_it_runs(place: arty_code.Place) -> str:
    return AS_AN_ACCOUNT.format(account=place.account) if place.command else ON_ITS_OWN_SERVER


def ask_first(wanted: arty_code_request.Wanted, chat: str, place: arty_code.Place) -> str:
    same = next((task for task in store.list_tasks("waiting", chat=chat)
                 if task["source"] == store.ARTY_CODE and task["instructions"] == wanted.text), None)
    if same is not None:
        return ASKED.format(folder=wanted.folder, id=same["id"]) if same["waiting"].get("starts") else how_far(same)
    task = store.create_task(wanted.text, wanted.text, store.ARTY_CODE, shown_title=helper_jobs.own_title("", wanted.text), chat=chat)
    state = {"messages": [], STATE: {"folder": wanted.folder}}
    hold(task, CARD.format(job=wanted.text, folder=wanted.folder, where=where_it_runs(place)), state, {"starts": True}, only_while="queued")
    return ASKED.format(folder=wanted.folder, id=task["id"])


def hold(task: dict, message: str, state: dict, more: dict, only_while: str) -> bool:
    waiting = {"kind": "approval", "message": message, "call": {"name": TOOL}, **more}
    if not allow_cards.hold_task_on_card(task["id"], waiting, only_while=only_while, status="waiting", history=state, result=None):
        return False
    buttons = task_links(store.get_task(task["id"]), [("Approve", "approve"), ("Deny", "deny"), ("Cancel task", "cancel")])
    notify.send(f"Arty wants approval (task #{task['id']})", message, buttons, urgent=True, category=notify.APPROVALS)
    return True


def reply_to(messages: list, config: dict) -> str | None:
    place = arty_code.place_in(config)
    if place is None or turn_limits.is_private() or turn_limits.test_mark():
        return None
    typed = pc_job_chat.typed_without_a_quote(messages[-1])
    if not typed or (caller := pc_job_chat.asker()) is None or not caller.may_control:
        return None
    chat = archive.current_chat.get()
    if (told := about_a_job(typed, chat)) is not None:
        return told
    wanted = arty_code_request.wanted_in(typed, place)
    if wanted is None:
        return None
    if not arty_code.is_answering(place):
        return arty_code.what_is_wrong(place) if wanted.names_the_worker else None
    if not wanted.folder:
        return WHICH_FOLDER.format(names=", ".join(arty_code.usable_folders(place)) or "none is listed")
    return ask_first(wanted, chat, place)


def question_words(task_id: int, question: str) -> str:
    whole = LINE_BREAK.join(filter(None, (" ".join(line.split()) for line in question.splitlines())))
    shown = QUESTION_CARD.format(id=task_id, question=arty_code_checks.cleaned(whole, QUESTION_CHARS))
    return shown + CUT_OFF if len(whole) > QUESTION_CHARS else shown


class Follower:
    def __init__(self, task: dict, state: dict):
        self.task, self.state = task, state
        self.task_id = task["id"]
        self.steps: deque[str] = deque(maxlen=1)
        self.shown_at = self.looked_at = 0.0
        self.was_stopped = False

    def note(self, step: str) -> None:
        now = time.monotonic()
        if now - self.shown_at < PROGRESS_SECONDS:
            return
        if shown := arty_code_checks.one_line(step, STEP_CHARS):
            self.shown_at = now
            store.note_task_progress(self.task_id, shown)

    def is_stopped(self) -> bool:
        now = time.monotonic()
        if not self.was_stopped and now - self.looked_at >= STOP_LOOK_SECONDS:
            self.looked_at = now
            self.was_stopped = background_tasks.was_cancelled(self.task_id) or store.get_task(self.task_id) is None
        return self.was_stopped

    def note_session(self, session: dict | None) -> None:
        self.state[STATE]["session"] = session
        store.note_arty_code_session(self.task_id, session)

    def ask(self, question: str) -> None:
        hold(self.task, question_words(self.task_id, question), self.state, {}, only_while="running")

    def answer(self) -> arty_code_worker.Answer | None:
        task = store.get_task(self.task_id)
        waiting = task["waiting"] if task is not None and task["status"] == "queued" else None
        if not waiting or "decision" not in waiting:
            return None
        self.take_back()
        return arty_code_worker.Answer(waiting["decision"] == "approve" and not allow_cards.has_run_out(waiting), waiting.get("note", "").strip())

    def take_back(self) -> None:
        store.take_back_arty_code_task(self.task_id)
        allow_cards.tell_followers()


def end(task: dict, status: str, words: str) -> None:
    if store.end_task(task["id"], status, words, ("running",)):
        notify.send(f"Arty: {task['title']}", words, category=notify.TASKS)
        with archive.in_chat(task["chat"]):
            archive.archive_turn(connections.load_config(), f"[passed to ArtyCode] {task['instructions']}", words, [TOOL])
    elif background_tasks.was_cancelled(task["id"]):
        store.update_task(task["id"], result=words)
    allow_cards.tell_followers()
    log.info("ArtyCode job %s ended: %s", task["id"], status)


def ending_words(outcome: arty_code_worker.Outcome, folder: str, changed: list[str] | None, git_warning: str) -> str:
    first = STOPPED if outcome.state == arty_code_worker.STOPPED else outcome.why or FINISHED
    said = REPORTED.format(said=arty_code_checks.cleaned(outcome.said, REPORT_CHARS)) if outcome.said else ""
    has_reported = outcome.state in (arty_code_worker.DONE, arty_code_worker.NOT_ALL_DONE)
    tests = arty_code_checks.tests_words(changed, folder) if has_reported else arty_code_checks.NO_TESTS_RUN
    checked = CHECKED.format(files=arty_code_checks.files_words(changed, folder, bool(git_warning)), tests=tests)
    maybe = "" if has_reported else PART_MAY_BE_DONE
    there = "" if outcome.is_over else CHECK_THERE
    left = arty_code_checks.one_line(outcome.left, REPORT_CHARS)
    return "\n\n".join(part for part in (" ".join(filter(None, (first, maybe, there, left))), git_warning, said,
                                       arty_code_checks.own_checks_words(outcome.checks, folder), checked) if part)


def work_on(task: dict, state: dict) -> None:
    folder, place = state[STATE]["folder"], place_now()
    if place is None:
        return end(task, "failed", NOT_SET_UP)
    if arty_code.listed_folder_of(folder, place) != folder:
        return end(task, "failed", FOLDER_GONE)
    before, git_before = arty_code_checks.files_in(folder), arty_code_git.files_that_run(folder)
    outcome = arty_code_worker.run(place, folder, task["instructions"], Follower(task, state), LIMITS)
    changed = arty_code_checks.changed_between(before, arty_code_checks.files_in(folder))
    git_warning = arty_code_git.warning(git_before, arty_code_git.files_that_run(folder), folder)
    has_red_checks_on_its_changes = bool(outcome.why) and changed != []
    status = "done" if outcome.state == arty_code_worker.DONE and not has_red_checks_on_its_changes else "failed"
    return end(task, status, ending_words(outcome, folder, changed, git_warning))


def carry_out(task: dict) -> None:
    waiting, state = task["waiting"] or {}, task["history"]
    if allow_cards.has_run_out(waiting):
        return end(task, "cancelled", allow_cards.RAN_OUT_TASK_RESULT)
    if not waiting.get("starts") or waiting.get("decision") != "approve":
        return end(task, "cancelled", SAID_NO)
    store.update_task(task["id"], waiting=None)
    return work_on(task, state)


def step() -> bool:
    task = store.claim_arty_code_task()
    if task is None:
        return False
    try:
        carry_out(task)
    except Exception as error:
        log.exception("ArtyCode job %s failed", task["id"])
        end(task, "failed", f"failed: {secret_scrub.error_text(error)}")
    return True


def worker(left: list[dict]) -> None:
    try:
        end_left(left)
    except Exception:
        log.exception("couldn't end what ArtyCode was doing before the restart")
    while not is_stopping.is_set():
        try:
            is_busy = step()
        except Exception:
            log.exception("the ArtyCode worker hit an error; carrying on")
            is_busy = False
        if not is_busy:
            time.sleep(IDLE_SECONDS)


def stop(number: int, _frame) -> None:
    signal.signal(number, signal.SIG_DFL)
    is_stopping.set()
    for work, name in [*((listener, "stop listening") for listener in stop_listeners), (init, "end ArtyCode's job")]:
        try:
            work()
        except Exception:
            log.exception("couldn't %s before stopping", name)
    archive.finish_the_saves()
    signal.raise_signal(number)


def start() -> None:
    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=worker, args=(store.unfinished_arty_code_tasks(),), name="arty-code", daemon=True).start()
