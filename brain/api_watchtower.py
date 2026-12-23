from dataclasses import dataclass

import own_app_answers
from own_web_apps import API_WATCHTOWER, WebAppError

PATH = "/api/v1/status"
ANSWER = {"checkedAt": (str,), "apis": (list,)}
API = {"name": (str,), "status": (str,), "changedAt": (str, type(None))}
UP, DOWN = "up", "down"
OLDEST_CHECK_SECONDS = 3 * 3600
CAME_BACK_SECONDS = 24 * 3600


@dataclass(frozen=True)
class Changes:
    down: tuple[str, ...] = ()
    back: tuple[str, ...] = ()


def understood(answer, now: float) -> Changes:
    answer = own_app_answers.record(answer, ANSWER)
    own_app_answers.refuse_an_old_check(answer["checkedAt"], now, OLDEST_CHECK_SECONDS)
    down, back = [], []
    for api in own_app_answers.named_records(answer["apis"], API):
        if api["status"] not in (UP, DOWN):
            raise WebAppError("a status that is neither up nor down")
        changed = None if api["changedAt"] is None else own_app_answers.moment(api["changedAt"])
        if api["status"] == DOWN:
            down.append(api["name"])
        elif changed is not None and now - changed <= CAME_BACK_SECONDS:
            back.append(api["name"])
    return Changes(tuple(down), tuple(back))


def changes(now: float, told=lambda found: found):
    found = own_app_answers.read(API_WATCHTOWER, PATH, lambda answer: told(understood(answer, now)))
    return told(Changes()) if found is None else found
