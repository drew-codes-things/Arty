import re
import sqlite3

import chat_switch
import skill_shape
import skill_store
import skill_use

TOOL = "skills"
NAMED = r"(?:(?P<your>the|your)\s+)?[\"'“‘]?(?P<name>[^\W_][\w '\-]{0,59}?)[\"'”’]?\s+skill"
LIST = chat_switch.command_pattern(
    r"(?:what|which)\s+skills\s+(?:do\s+you\s+(?:know|have)|have\s+you\s+(?:got|learn(?:ed|t)|saved))|"
    r"(?:list|show(?:\s+me)?|tell\s+me)\s+(?:all\s+)?(?:your|the|my)\s+(?:saved\s+)?skills")
SHOW = chat_switch.command_pattern(rf"(?:show(?:\s+me)?|describe|explain)\s+{NAMED}")
RENAME = chat_switch.command_pattern(rf"(?:rename|call)\s+{NAMED}\s+(?:to\s+|as\s+)?[\"'“‘]?(?P<new>.+?)[\"'”’]?")
FORGET = chat_switch.command_pattern(rf"(?:forget|delete|remove|drop)\s+{NAMED}")
AGAIN = chat_switch.command_pattern(rf"(?:try|check)\s+{NAMED}")
KEEPING = r"(?:to\s+)?(?:save|keep|saving|keeping)\s+(?:things\s+as\s+|new\s+|your\s+|any\s+)?(?:skills?|methods?)|skills"
STOP_OFFERS = chat_switch.command_pattern(rf"(?:stop|quit)\s+(?:offering|asking(?:\s+me)?)\s+(?:me\s+)?(?:{KEEPING}|to\s+save)")
START_OFFERS = chat_switch.command_pattern(rf"(?:start|resume|go\s+back\s+to)\s+(?:offering|asking(?:\s+me)?)\s+(?:me\s+)?(?:{KEEPING})")
LONGEST_REQUEST_CHARS = 160
NOT_A_NAME = re.compile(r"\b(?:that|this|about|my|i|a|an|fact|of|most|best|new|one)\b", re.IGNORECASE)
ASKS_WHAT_IT_CAN_DO = re.compile(r"\b(?:have|got)\b", re.IGNORECASE)
MOST_NAME_WORDS = 6
NONE_YET = "I don't know any skills yet. When a job with a few steps goes well, I'll offer to keep how I did it."
LISTED = 'I know {count}:\n{lines}\nSay "show the ... skill" for its steps, or "forget the ... skill".'
NO_SUCH = 'I have no skill called "{name}". Say "what skills do you know" to see them.'
SHOWN = '"{name}" is for requests about {topics}. {state}\n{steps}\nEvery step still asks as it always does.'
RENAMED = 'Done: that skill is now called "{name}".'
FORGOTTEN = 'Forgotten: the "{name}" skill.'
WORKS = 'The "{name}" skill works again, so I\'ll use it when it fits.'
STILL_WORKS = 'I can still do every step of the "{name}" skill.'
STILL_BROKEN = 'The "{name}" skill still doesn\'t work: {reason}. It stays set aside.'
PAUSED = 'The "{name}" skill is paused: {reason}. I\'ll use it again when that is back.'
OFFERS_OFF = 'OK, I won\'t offer to save skills. Say "start offering to save skills" to have it back.'
OFFERS_ON = "OK, I'll offer to save a skill when a job with a few steps goes well."
BAD_RENAME = 'send {"name": "..."}'
BAD_SWITCH = 'send {"offers": true} or {"offers": false}'
NOT_FOUND = 404, {"error": {"message": "no such skill"}}


def state_of(skill: dict) -> str:
    return f"Set aside: {skill['reason']}." if skill["state"] == skill_store.SET_ASIDE else ""


def listed_line(skill: dict) -> str:
    return " ".join(filter(None, (f"- {skill['name']} ({len(skill['steps'])} steps).", state_of(skill))))


def listed_reply() -> str:
    skills = skill_store.listed()
    count = f"{len(skills)} skill" + ("" if len(skills) == 1 else "s")
    return LISTED.format(count=count, lines="\n".join(map(listed_line, skills))) if skills else NONE_YET


def shown_reply(skill: dict) -> str:
    return SHOWN.format(name=skill["name"], topics=", ".join(skill["topics"]), state=state_of(skill),
                        steps=skill_shape.shown_steps(skill)).replace(". \n", ".\n")


def rechecked_reply(skill: dict, offered: dict) -> str:
    was_set_aside = skill["state"] == skill_store.SET_ASIDE
    if reason := skill_use.recheck(skill, offered):
        is_paused = reason == skill_use.PAUSED and not was_set_aside
        return (PAUSED if is_paused else STILL_BROKEN).format(name=skill["name"], reason=reason)
    return (WORKS if was_set_aside else STILL_WORKS).format(name=skill["name"])


def renamed_reply(skill: dict, name: str) -> str:
    try:
        return RENAMED.format(name=skill_store.rename(skill["id"], name)["name"])
    except skill_store.SkillError as error:
        return str(error)


def forgotten_reply(skill: dict) -> str:
    skill_store.forget(skill["id"])
    return FORGOTTEN.format(name=skill["name"])


def matched(said: str) -> tuple[re.Pattern, re.Match] | None:
    said = (said or "").strip()
    if len(said) > LONGEST_REQUEST_CHARS or "\n" in said:
        return None
    said = said.rstrip("?! .")
    found = ((shape, shape.match(said)) for shape in (LIST, STOP_OFFERS, START_OFFERS, RENAME, SHOW, FORGET, AGAIN))
    return next(((shape, match) for shape, match in found if match and not match["negated"]), None)


def is_meant_for_a_skill(match: re.Match) -> bool:
    name = match["name"]
    return bool(match["your"]) and len(name.split()) <= MOST_NAME_WORDS and not NOT_A_NAME.search(name) and bool(skill_store.listed())


def is_request(said: str) -> bool:
    if (found := matched(said)) is None:
        return False
    shape, match = found
    try:
        if shape is LIST:
            return not asks_for_abilities(said)
        return shape in (STOP_OFFERS, START_OFFERS) or skill_store.named(match["name"]) is not None or is_meant_for_a_skill(match)
    except (sqlite3.Error, OSError):
        return True


def asks_for_abilities(said: str) -> bool:
    return bool(ASKS_WHAT_IT_CAN_DO.search(said)) and not skill_store.listed()


def reply(said: str, offered) -> str | None:
    found = matched(said)
    if found is None:
        return None
    shape, match = found
    if shape is LIST:
        return None if asks_for_abilities(said) else listed_reply()
    if shape in (STOP_OFFERS, START_OFFERS):
        skill_store.set_offers(shape is START_OFFERS)
        return OFFERS_ON if shape is START_OFFERS else OFFERS_OFF
    skill = skill_store.named(match["name"])
    if skill is None:
        return NO_SUCH.format(name=match["name"]) if is_meant_for_a_skill(match) else None
    if shape is RENAME:
        return renamed_reply(skill, match.group("new"))
    if shape is AGAIN:
        return rechecked_reply(skill, offered())
    return shown_reply(skill) if shape is SHOW else forgotten_reply(skill)


def public(skill: dict) -> dict:
    return {**{field: skill[field] for field in ("id", "name", "topics", "state", "reason", "outside", "uses", "created", "last_used")},
            "steps": [skill_shape.shown_step(step) for step in skill["steps"]]}


def shelf() -> dict:
    return {"skills": [public(skill) for skill in skill_store.listed()], "offers": skill_store.offers_are_on(),
            "limit": skill_store.MOST_SKILLS}


def refused(message: str) -> tuple[int, dict]:
    return 400, {"error": {"message": message}}


def switched(body) -> tuple[int, dict]:
    if not isinstance(body, dict) or not isinstance(body.get("offers"), bool):
        return refused(BAD_SWITCH)
    skill_store.set_offers(body["offers"])
    return 200, shelf()


def renamed(skill: dict, body) -> tuple[int, dict]:
    if not isinstance(body, dict) or not isinstance(body.get("name"), str):
        return refused(BAD_RENAME)
    try:
        return 200, public(skill_store.rename(skill["id"], body["name"]))
    except skill_store.SkillError as error:
        return refused(str(error))


def rechecked(skill: dict, offered: dict) -> tuple[int, dict]:
    skill_use.recheck(skill, offered)
    return 200, public(skill_store.get(skill["id"]))


def answer(method: str, rest: list[str], body, offered) -> tuple[int, object] | None:
    if not rest:
        return (200, shelf()) if method == "GET" else switched(body) if method == "PUT" else None
    is_a_check = method == "POST" and rest[1:] == ["check"]
    if not is_a_check and (len(rest) != 1 or method not in ("GET", "PUT", "DELETE")):
        return None
    skill = skill_store.get(int(rest[0])) if rest[0].isascii() and rest[0].isdigit() and len(rest[0]) < 12 else None
    if skill is None:
        return NOT_FOUND
    if is_a_check:
        return rechecked(skill, offered())
    if method == "PUT":
        return renamed(skill, body)
    if method == "DELETE":
        return 200, {"ok": skill_store.forget(skill["id"])}
    return 200, public(skill)
