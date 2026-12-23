import re

import archive
import gpu_queue
import later_queue
import lectures
import person_memory
import store
import turn_limits
import voice_notes

JOB_REF = re.compile(r"\s*(?:(?P<job>task|later|lecture)\s*)?#?\s*(?P<id>\d{1,12})\s*", re.IGNORECASE)
LISTED = 10
RESULT_CHARS = 200
QUESTION_CHARS = 80
READY_IN_THE_PRIVATE_CHAT = "ready in the private chat"
NONE_YET = "No background tasks yet."
NONE_FROM_HERE = "No background tasks were started from this chat."
NOTHING_CHANGED_HERE = "Not done: no background tasks were started from this chat."
NOT_THE_OWNER = "Not done: only the user can list or change background tasks, and this message passes on someone else's words."
WHICH = "Say which one, as it is listed: a task's number, 'later 4' or 'lecture 2'."
NEXT_IN_LINE = "That is next in line."
ON_THE_PC = "Not done: a job on your PC is stopped from the PC jobs list in the app, not from a chat."


def sees_everything(config: dict) -> bool:
    return not person_memory.is_shared(config) and not turn_limits.is_private()


def started_here(task: dict) -> bool:
    return bool(task["chat"]) and task["chat"] == archive.current_chat.get()


def place_words(item: dict) -> str:
    if "place" not in item:
        return ""
    starts = "can't tell yet when it starts" if item["estimate_seconds"] is None else f"starts in {item['estimate']}"
    return f", place {item['place']} in line, {starts}"


def task_line(task: dict) -> str:
    result = f": {task['result'][:RESULT_CHARS]}" if task["result"] else ""
    return f"#{task['id']} [{task['status']}{place_words(task)}] {task['title']}{result}"


def is_a_note_others_could_read(task: dict, config: dict) -> bool:
    return person_memory.is_shared(config) and task["source"] in store.VOICE_NOTE_SOURCES


def without_a_private_note(task: dict, config: dict) -> dict:
    if not is_a_note_others_could_read(task, config):
        return task
    return {**task, "title": voice_notes.PRIVATE_TITLE, "result": READY_IN_THE_PRIVATE_CHAT if task["status"] == "done" else ""}


def newest_and_waiting(chat: str = "") -> list[dict]:
    newest = store.list_tasks(limit=LISTED, chat=chat)
    known = {task["id"] for task in newest}
    return newest + [task for task in store.list_tasks("queued", gpu_queue.MOST_WAITING, chat) if task["id"] not in known]


def tasks_shown(config: dict) -> list[dict]:
    if sees_everything(config):
        return newest_and_waiting()
    chat = archive.current_chat.get()
    own = newest_and_waiting(chat) if chat else []
    notes = store.newest_voice_notes(LISTED) if person_memory.is_shared(config) else []
    shown = {task["id"]: without_a_private_note(task, config) for task in own + notes}
    return [shown[task_id] for task_id in sorted(shown, reverse=True)]


def later_shown(config: dict) -> list[dict]:
    if turn_limits.test_mark():
        return []
    return later_queue.waiting_items(None if sees_everything(config) else archive.current_chat.get())


def lectures_shown(config: dict) -> list[dict]:
    if turn_limits.test_mark() or not sees_everything(config):
        return []
    return [lecture for lecture in lectures.recent() if lecture["status"] not in lectures.FINISHED]


def listing(config: dict) -> str:
    if person_memory.passes_on_words(config):
        return NOT_THE_OWNER
    tasks = gpu_queue.with_places(gpu_queue.TASK, tasks_shown(config), config)
    later = gpu_queue.with_places(gpu_queue.LATER, later_shown(config), config)
    waiting_lectures = gpu_queue.with_places(gpu_queue.LECTURE, lectures_shown(config), config)
    lines = [*map(task_line, tasks),
             *(f"later {item['id']} [waiting{place_words(item)}] {later_queue.shortened(item['message'], QUESTION_CHARS)}" for item in later),
             *(f"lecture {item['id']} [{item['status']}{place_words(item)}] {item['title']}" for item in waiting_lectures)]
    return "\n".join(lines) or (NONE_YET if sees_everything(config) else NONE_FROM_HERE)


def named_job(arguments: dict) -> tuple[str, int] | None:
    found = JOB_REF.fullmatch(str(arguments.get("job") or ""))
    return ((found["job"] or gpu_queue.TASK).lower(), int(found["id"])) if found else None


def may_change(job: str, item_id: int, config: dict) -> bool:
    if job == gpu_queue.TASK:
        task = store.get_task(item_id)
        return sees_everything(config) or (task is not None and started_here(task))
    if turn_limits.test_mark():
        return False
    return sees_everything(config) or job == gpu_queue.LATER and any(item["id"] == item_id for item in later_shown(config))


def runs_on_a_pc(task_id: int) -> bool:
    task = store.get_task(task_id)
    return task is not None and task["source"] == store.PC_JOB


def changed(arguments: dict, config: dict, action: str, on_other_jobs: dict, done: str) -> str:
    import background_tasks

    if person_memory.passes_on_words(config):
        return NOT_THE_OWNER
    if (named := named_job(arguments)) is None:
        return WHICH
    job, item_id = named
    if not may_change(job, item_id, config):
        return NOTHING_CHANGED_HERE
    if job == gpu_queue.TASK and runs_on_a_pc(item_id):
        return ON_THE_PC
    if job == gpu_queue.TASK:
        status, told = background_tasks.decide_task(item_id, action)
        return told if status == 200 else f"Not done: {told}"
    status, body = on_other_jobs[job](item_id)
    return done if status == 200 else f"Not done: {body['error']['message']}."


def cancel_task(arguments: dict, config: dict) -> str:
    return changed(arguments, config, "cancel", {gpu_queue.LATER: later_queue.cancel, gpu_queue.LECTURE: lectures.cancel}, "Cancelled.")


def move_task_first(arguments: dict, config: dict) -> str:
    return changed(arguments, config, "front", {gpu_queue.LATER: later_queue.move_to_front, gpu_queue.LECTURE: lectures.move_to_front},
                   NEXT_IN_LINE)


def tool(name: str, description: str) -> dict:
    job = {"type": "string", "description": "the job as list_tasks shows it: a task's number, 'later 4' or 'lecture 2'"}
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": {"job": job}, "required": ["job"]}}}


TOOLS = {
    "cancel_task": (cancel_task, tool("cancel_task", "Cancel one background task, answer-later question or lecture that is waiting or running.")),
    "move_task_first": (move_task_first, tool("move_task_first", "Move one waiting background task, answer-later question or lecture to the "
                                                                 "front of the line, so it runs next.")),
}
