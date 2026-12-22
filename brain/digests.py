import re
from datetime import datetime

import digest_spec
import jobs
import safety
import store
import timing
import turn_limits
import watchers
from digest_spec import SpecProblem

FIELDS = ("topics", "own", "length", "when", "title")
DEFAULT_LENGTH = digest_spec.SHORT
CLOCK_AT_THE_END = re.compile(r" at (\d\d:\d\d)$")
PRIVATE_REFUSAL = "This is a private chat, where I keep nothing, so set up or change a digest in a normal chat."
NO_DIGESTS = "You have no digests. Ask for one like this: \"every Sunday at 9 send me a digest about electric cars and Welsh rugby\"."
NO_SUCH_DIGEST = "There is no digest #{id}."
NEEDS_A_TIME = "when is needed, e.g. 'sundays 09:00' or 'daily 08:00'"
UNKNOWN_FIELD = "a digest has only these fields: " + ", ".join(FIELDS)
BAD_TITLE = "title is a short text"
BAD_BODY = "send a JSON object with " + ", ".join(FIELDS)
IS_PAUSED = "Digest #{id} is paused, so resume it first."
IS_RUNNING = "Digest #{id} is being put together right now."
ON_ITS_WAY = "I'm putting digest #{id} together now. It arrives in Updates in a few minutes."


def rows() -> list[tuple[dict, dict]]:
    return [(row, job) for row, job in jobs.job_rows() if job["kind"] == jobs.DIGEST]


def find(digest_id: int) -> tuple[dict, dict] | None:
    return next(((row, job) for row, job in rows() if row["id"] == digest_id), None)


def found(digest_id: int) -> tuple[dict, dict]:
    pair = find(digest_id)
    if pair is None:
        raise LookupError(NO_SUCH_DIGEST.format(id=digest_id))
    return pair


def refuse_in_private() -> None:
    if turn_limits.is_private():
        raise SpecProblem(PRIVATE_REFUSAL)


def clean_when(when) -> str:
    if not isinstance(when, str) or not when.strip():
        raise SpecProblem(NEEDS_A_TIME)
    return when


def clean_title(title, spec: dict) -> str:
    if title is not None and not isinstance(title, str):
        raise SpecProblem(BAD_TITLE)
    return watchers.plain(title or "", digest_spec.MOST_TITLE_CHARS) or digest_spec.own_title(spec)


def create(topics, own, length, when, config: dict, title=None, now: datetime | None = None) -> int:
    refuse_in_private()
    spec = digest_spec.checked(topics, own, length)
    created, said = jobs.create(jobs.DIGEST, spec, clean_when(when), clean_title(title, spec), config.get("jobs") or {},
                                config.get("crisis_help"), now)
    if created is None:
        raise SpecProblem(said)
    return created["id"]


def new_time(when: str, now: datetime) -> dict:
    try:
        cron, first, description = timing.parse_when(clean_when(when), now)
    except ValueError as error:
        raise SpecProblem(f"Couldn't schedule it: {error}") from None
    if problem := jobs.schedule_problem(jobs.DIGEST, cron, now):
        raise SpecProblem(problem)
    return {"cron": cron, "description": description, "next_run": first.timestamp()}


def change(digest_id: int, changes: dict, config: dict, now: datetime | None = None) -> None:
    refuse_in_private()
    row, job = found(digest_id)
    old = job["spec"]
    spec = digest_spec.checked(changes.get("topics", old["topics"]), changes.get("own", old["own"]), changes.get("length", old["length"]))
    is_named_by_code = row["title"] == digest_spec.own_title(old)
    title = clean_title(changes.get("title", None if is_named_by_code else row["title"]), spec)
    if declined := safety.check_each([title, *jobs.texts_in(spec)], config.get("crisis_help")):
        raise SpecProblem(declined[1])
    timed = new_time(changes["when"], now or datetime.now()) if "when" in changes else {}
    store.update_schedule(digest_id, title=title, **timed)
    latest = found(digest_id)[1]
    state = {key: value for key, value in latest.get("state", {}).items() if not (timed and key == jobs.WAITING_SINCE)}
    store.save_job(digest_id, {**latest, "spec": spec, "state": state})


def delete(digest_id: int) -> None:
    found(digest_id)
    jobs.delete(digest_id)


def pause(digest_id: int) -> None:
    found(digest_id)
    jobs.pause(digest_id)


def resume(digest_id: int) -> None:
    if not found(digest_id)[0]["enabled"]:
        jobs.resume(digest_id)


def send_now(digest_id: int, now: datetime | None = None) -> str:
    row, job = found(digest_id)
    if not row["enabled"]:
        raise SpecProblem(IS_PAUSED.format(id=digest_id))
    if job.get("state", {}).get(jobs.TRIES):
        return IS_RUNNING.format(id=digest_id)
    store.update_schedule(digest_id, next_run=(now or datetime.now()).timestamp())
    return ON_ITS_WAY.format(id=digest_id)


def next_issue(row: dict, now: datetime | None = None) -> datetime | None:
    return timing.next_run(row["cron"], now or datetime.now()) if row["enabled"] else None


def with_clock(row: dict, clock: str) -> str | None:
    return CLOCK_AT_THE_END.sub(f" at {clock}", row["description"]) if CLOCK_AT_THE_END.search(row["description"]) else None


def with_days(row: dict, days: str) -> str:
    kept = CLOCK_AT_THE_END.search(row["description"])
    return f"{days} at {kept[1]}" if kept else days


def shown_moment(moment: datetime) -> str:
    return f"{moment:%A} {moment.day} {moment:%B} at {moment:%H:%M}"


def settings_lines(row: dict, job: dict) -> list[str]:
    spec = job["spec"]
    upcoming = next_issue(row)
    most = digest_spec.MOST_POINTS[spec["length"]]
    state = jobs.status_of(row, job)
    return [f"- Topics: {'; '.join(spec['topics']) or 'none'}",
            f"- Your own data: {'; '.join(digest_spec.OWN_PARTS[part] for part in spec['own']) or 'none'}",
            f"- When: {row['description']}",
            f"- Length: {spec['length']} (up to {most} points a topic)",
            f"- Next issue: {shown_moment(upcoming) if upcoming else 'none while it is paused'}",
            *([f"- State: {state}"] if state != "active" else [])]


def described(digest_id: int) -> str:
    return "\n".join(settings_lines(*found(digest_id)))


def listing() -> str:
    lines = [f"- #{row['id']} {row['title']}: {row['description']}, {jobs.status_of(row, job)}" for row, job in rows()]
    return "Your digests:\n" + "\n".join(lines) if lines else NO_DIGESTS


def public(row: dict, job: dict) -> dict:
    upcoming, issues = next_issue(row), store.digest_issues(row["id"])
    return {"id": row["id"], "title": row["title"], **job["spec"], "when": row["description"], "paused": not row["enabled"],
            "state": jobs.status_of(row, job), "next_issue": upcoming.timestamp() if upcoming else None,
            "issues": len(issues), "last_issue": issues[0]["created"] if issues else None}


def public_issue(issue: dict) -> dict:
    return {name: issue[name] for name in ("id", "title", "text", "points", "created")}


def checked_body(body) -> dict:
    if not isinstance(body, dict):
        raise SpecProblem(BAD_BODY)
    if set(body) - set(FIELDS):
        raise SpecProblem(UNKNOWN_FIELD)
    return body


def one(digest_id: int) -> dict:
    return public(*found(digest_id))


def created_by_api(body, config: dict) -> tuple[int, dict]:
    given = checked_body(body)
    digest_id = create(given.get("topics", []), given.get("own", []), given.get("length", DEFAULT_LENGTH), given.get("when"), config,
                       given.get("title"))
    return 201, one(digest_id)


def answer_for_one(method: str, digest_id: int, step: str, body, config: dict) -> tuple[int, dict] | None:
    if method == "GET" and step == "issues":
        found(digest_id)
        return 200, {"issues": [public_issue(issue) for issue in store.digest_issues(digest_id)]}
    if method == "POST" and step in ("pause", "resume"):
        {"pause": pause, "resume": resume}[step](digest_id)
        return 200, one(digest_id)
    if method == "POST" and step == "send":
        return 202, {"message": send_now(digest_id)}
    if step:
        return None
    if method == "GET":
        return 200, one(digest_id)
    if method == "PUT":
        change(digest_id, checked_body(body), config)
        return 200, one(digest_id)
    if method == "DELETE":
        delete(digest_id)
        return 200, {"ok": True}
    return None


def answer(method: str, rest: list[str], body, config: dict) -> tuple[int, dict] | None:
    try:
        if not rest and method == "GET":
            return 200, {"digests": [public(row, job) for row, job in rows()]}
        if not rest and method == "POST":
            return created_by_api(body, config)
        if len(rest) in (1, 2) and rest[0].isdecimal():
            return answer_for_one(method, int(rest[0]), rest[1] if len(rest) > 1 else "", body, config)
    except LookupError as missing:
        return 404, {"error": {"message": missing.args[0]}}
    except SpecProblem as problem:
        return 400, {"error": {"message": str(problem)}}
    return None
