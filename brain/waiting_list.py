import time

import gpu_queue
import later_queue
import made_things
import store

JOBS_SHOWN = 20
FINISHED_SHOWN_SECONDS = 24 * 3600
LEFT_OUT = (*store.VOICE_NOTE_SOURCES, store.PC_JOB)
OPEN = f"'queued', '{store.QUEUED_FOR_ARTY_CODE}', 'running', 'waiting'"
QUEUED = "queued"
QUESTION_WORDS = {later_queue.WAITING: "Waiting", later_queue.ANSWERING: "Being answered now", later_queue.DONE: "Answered",
                  later_queue.FAILED: "Couldn't be answered", later_queue.CANCELLED: "Cancelled",
                  later_queue.EXPIRED: "Dropped after waiting too long"}
JOB_WORDS = {QUEUED: "Waiting", "running": "Being done now", "waiting": "Needs your answer: see Updates", "done": "Done",
             "failed": "Didn't work", "cancelled": "Cancelled"}


def state_words(item: dict, words: dict) -> str:
    said = words.get(item["status"], item["status"])
    if (place := item.get("place")) is None:
        return said
    in_line = "next in line" if place == 1 else f"number {place} in line"
    starts = "can't tell yet how long" if item["estimate_seconds"] is None else f"starts in {item['estimate']}"
    return f"{said}, {in_line}, {starts}"


def job(row) -> dict:
    done = row["status"] == "done"
    return {"id": row["id"], "title": row["shown_title"] or row["title"], "status": store.shown_status(row["status"]),
            "answer": (row["result"] or None) if done else None, "created": row["created"]}


def jobs(viewer: str | None, now: float | None = None) -> list[dict]:
    seen, values = made_things.seen_by("tasks", viewer)
    left_out = ", ".join("?" for _ in LEFT_OUT)
    since = (now or time.time()) - FINISHED_SHOWN_SECONDS
    with store.connect() as connection:
        rows = connection.execute(
            f"SELECT id, title, shown_title, status, result, created FROM tasks WHERE {seen} AND source NOT IN ({left_out}) "
            f"AND (status IN ({OPEN}) OR updated > ?) "
            f"ORDER BY status IN ({OPEN}) DESC, id DESC LIMIT ?", (*values, *LEFT_OUT, since, JOBS_SHOWN)).fetchall()
    return gpu_queue.with_places(gpu_queue.TASK, [job(row) for row in rows])


def with_words(items: list[dict], words: dict) -> list[dict]:
    return [{**item, "state_words": state_words(item, words)} for item in items]


def listed(query: dict, viewer: str | None) -> dict:
    questions = later_queue.listed(query, viewer)
    return {**questions, "items": with_words(questions["items"], QUESTION_WORDS),
            "jobs": [] if query.get("status") else with_words(jobs(viewer), JOB_WORDS)}
