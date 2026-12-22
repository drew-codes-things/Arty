import json
from datetime import datetime

import check_in_apps
import check_in_run
import check_in_spec
import content_rules
import digests
import jobs
import safety
import timing
import turn_limits
from digest_spec import SpecProblem

PRIVATE_REFUSAL = "This is a private chat, where I keep nothing, so set up or change a check-in in a normal chat."
TEST_REFUSAL = "Check-ins aren't part of test mode, so nothing was done. Leave the test first."
NO_CHECK_INS = "You have no check-ins. Ask for one like this: \"check in with me every evening at 8 and ask how my day was\"."
NEEDS_A_TIME = "when is needed, e.g. 'daily 20:00' or 'sundays 18:00'"
UNKNOWN_FIELD = "a check-in has only these fields: " + ", ".join(check_in_spec.FIELDS)
BAD_BODY = "send a JSON object with " + ", ".join(check_in_spec.FIELDS)
BAD_REPORT = "due is the number the waiting check-in came with, and by is chat or call"
NOT_WAITING_ANY_MORE = "that check-in was already started, skipped or replaced by a newer one"
BY_CHAT, BY_CALL = "chat", "call"
STEPS = ("pause", "resume", "start", "skip", "missed", "declined", "go-on")
WAY_NAMES = {check_in_spec.MESSAGE: "a message", check_in_spec.CALL: "a voice call"}
NO_APP_RINGS = ", but none of your apps can take a call yet, so it comes as a message"


def refuse_where_nothing_is_kept() -> None:
    if turn_limits.test_mark():
        raise SpecProblem(TEST_REFUSAL)
    if turn_limits.is_private():
        raise SpecProblem(PRIVATE_REFUSAL)


def clean_when(when) -> str:
    if not isinstance(when, str) or not when.strip():
        raise SpecProblem(NEEDS_A_TIME)
    return when


def create(given: dict, config: dict, now: datetime | None = None) -> int:
    refuse_where_nothing_is_kept()
    created, said = jobs.create(jobs.CHECK_IN, check_in_spec.checked(given), clean_when(given.get("when")), check_in_spec.TITLE,
                                config.get("jobs") or {}, config.get("crisis_help"), now)
    if created is None:
        raise SpecProblem(said)
    return created["id"]


def new_time(when, now: datetime) -> dict:
    try:
        cron, first, description = timing.parse_when(clean_when(when), now)
    except ValueError as error:
        raise SpecProblem(f"Couldn't schedule it: {error}") from None
    if problem := jobs.schedule_problem(jobs.CHECK_IN, cron, now):
        raise SpecProblem(problem)
    return {"cron": cron, "description": description, "next_run": first.timestamp()}


def change(check_in_id: int, changes: dict, config: dict, now: datetime | None = None) -> None:
    refuse_where_nothing_is_kept()
    spec = check_in_spec.checked({**check_in_run.found(check_in_id)[1]["spec"], **{key: value for key, value in changes.items() if key != "when"}})
    if declined := safety.check_each(jobs.texts_in(spec), config.get("crisis_help")):
        raise SpecProblem(declined[1])
    check_in_run.settle(check_in_id, spec, new_time(changes["when"], now or datetime.now()) if "when" in changes else {})


def delete(check_in_id: int) -> None:
    check_in_run.remove(check_in_id)


def pause(check_in_id: int) -> None:
    check_in_run.pause(check_in_id)


def resume(check_in_id: int, now: datetime | None = None) -> None:
    check_in_run.resume(check_in_id, now or datetime.now())


def next_time(row: dict) -> datetime | None:
    return datetime.fromtimestamp(row["next_run"]) if check_in_run.is_on(row) else None


def about_words(spec: dict) -> str:
    return spec["about"] or "how you are"


def way_words(spec: dict, now: datetime | None = None) -> str:
    cannot_ring = spec["way"] == check_in_spec.CALL and not check_in_apps.apps.can_ring(now or datetime.now())
    return WAY_NAMES[spec["way"]] + (NO_APP_RINGS if cannot_ring else "")


def settings_lines(row: dict, job: dict) -> list[str]:
    spec, state = job["spec"], job.get("state", {})
    upcoming = next_time(row)
    is_waiting = check_in_run.is_on(row) and state.get(check_in_run.WAITING)
    return [f"- When: {row['description']}",
            f"- I ask about: {about_words(spec)}",
            *([f"- I look at: {' and '.join(check_in_spec.OWN_PARTS[part] for part in spec['own'])}"] if spec["own"] else []),
            f"- It comes as: {way_words(spec)}",
            f"- Unanswered for {spec['wait_minutes']} minutes, it waits as past due and never comes late by itself",
            f"- Next one: {digests.shown_moment(upcoming) if upcoming else 'none while it is paused'}",
            *(["- Once a week for now, because you missed the last three"] if state.get(check_in_run.SLOW) else []),
            *([f"- Waiting for you now: say \"start check-in {row['id']}\" or \"skip check-in {row['id']}\""] if is_waiting else [])]


def described(check_in_id: int) -> str:
    return "\n".join(settings_lines(*check_in_run.found(check_in_id)))


def line_for(row: dict, job: dict) -> str:
    status = "paused" if not check_in_run.is_on(row) else "waiting for you" if job.get("state", {}).get(check_in_run.WAITING) else "on"
    return f"- #{row['id']} {row['description']}, about {about_words(job['spec'])}: {status}"


def listing() -> str:
    lines = [line_for(row, job) for row, job in check_in_run.rows()]
    return "Your check-ins:\n" + "\n".join(lines) if lines else NO_CHECK_INS


def public_waiting(row: dict, job: dict) -> dict | None:
    waiting = job.get("state", {}).get(check_in_run.WAITING)
    if not waiting or not check_in_run.is_on(row):
        return None
    is_ready = waiting["phase"] == check_in_run.READY
    title = check_in_run.READY_TITLE if is_ready else check_in_run.entry_words(waiting)[0]
    return {"id": row["id"], "title": title, "due": waiting["due"], "phase": waiting["phase"], "way": waiting["way"],
            "until": waiting["until"] if is_ready else None, "asks_to_go_on": bool(waiting.get("asks"))}


def public(row: dict, job: dict) -> dict:
    upcoming = next_time(row)
    return {"id": row["id"], **job["spec"], "when": row["description"], "paused": not check_in_run.is_on(row),
            "once_a_week_for_now": bool(job.get("state", {}).get(check_in_run.SLOW)),
            "next": upcoming.timestamp() if upcoming else None, "waiting": public_waiting(row, job)}


def without_what_is_private(schedule: dict) -> dict:
    return {**schedule, "job": json.dumps({"kind": jobs.CHECK_IN})} if check_in_run.is_one(schedule) else schedule


def one(check_in_id: int) -> dict:
    return public(*check_in_run.found(check_in_id))


def all_waiting() -> list[dict]:
    return [waiting for row, job in check_in_run.rows() if (waiting := public_waiting(row, job))]


def checked_body(body) -> dict:
    if not isinstance(body, dict):
        raise SpecProblem(BAD_BODY)
    if set(body) - set(check_in_spec.FIELDS):
        raise SpecProblem(UNKNOWN_FIELD)
    return body


def report_of(body) -> tuple[float | None, bool]:
    given = {} if body is None else body
    if not isinstance(given, dict) or set(given) - {"due", "by"}:
        raise SpecProblem(BAD_REPORT)
    due, by = given.get("due"), given.get("by", BY_CHAT)
    if due is not None and (isinstance(due, bool) or not isinstance(due, (int, float))) or by not in (BY_CHAT, BY_CALL):
        raise SpecProblem(BAD_REPORT)
    return due, by == BY_CALL


def stepped(check_in_id: int, step: str, body, config: dict, now: datetime) -> tuple[int, dict]:
    check_in_run.found(check_in_id)
    due, is_rung = report_of(body)
    if step == "start":
        return 200, check_in_run.begin(check_in_id, now, is_rung, due, main_is_remote=content_rules.is_remote(config.get("model", "")))
    if step in ("missed", "declined"):
        check_in_run.no_answer(check_in_id, due, check_in_run.NOT_ANSWERED if step == "missed" else check_in_run.DECLINED, now)
    if step == "skip":
        check_in_run.skip(check_in_id, due)
    if step == "go-on":
        check_in_run.go_on(check_in_id, now)
    if step == "pause":
        pause(check_in_id)
    if step == "resume":
        resume(check_in_id, now)
    return 200, one(check_in_id)


def answer_for_one(method: str, check_in_id: int, step: str, body, config: dict, now: datetime) -> tuple[int, dict] | None:
    if step:
        return stepped(check_in_id, step, body, config, now) if method == "POST" and step in STEPS else None
    if method == "GET":
        return 200, one(check_in_id)
    if method == "PUT":
        change(check_in_id, checked_body(body), config, now)
        return 200, one(check_in_id)
    if method == "DELETE":
        delete(check_in_id)
        return 200, {"ok": True}
    return None


def answer_for_all(method: str, body, config: dict, now: datetime) -> tuple[int, dict] | None:
    if method == "GET":
        return 200, {"check_ins": [public(row, job) for row, job in check_in_run.rows()], "most": jobs.MOST_CHECK_INS}
    if method == "POST":
        return 201, one(create(checked_body(body), config, now))
    return None


def answer(method: str, rest: list[str], body, config: dict, now: datetime | None = None) -> tuple[int, dict] | None:
    now = now or datetime.now()
    try:
        if not rest:
            return answer_for_all(method, body, config, now)
        if rest == ["waiting"] and method == "GET":
            return 200, {"waiting": all_waiting()}
        if rest == ["app"] and method == "POST":
            return 200, check_in_apps.reported(body, now)
        if len(rest) in (1, 2) and rest[0].isdecimal():
            return answer_for_one(method, int(rest[0]), rest[1] if len(rest) > 1 else "", body, config, now)
    except LookupError as missing:
        return 404, {"error": {"message": missing.args[0]}}
    except check_in_run.NoLongerWaiting:
        return 409, {"error": {"message": NOT_WAITING_ANY_MORE}}
    except SpecProblem as problem:
        return 400, {"error": {"message": str(problem)}}
    return None
