import time
from dataclasses import dataclass

import own_app_answers
from own_web_apps import MAIL_SORTER, WebAppError

PATH = "/api/v1/groups"
ANSWER = {"checkedAt": (str,), "groups": (list,)}
GROUP = {"name": (str,), "needsAnswer": (bool,), "mails": (list,)}
MAIL = {"from": (str,), "subject": (str,)}
OLDEST_CHECK_SECONDS = 24 * 3600


@dataclass(frozen=True)
class Waiting:
    counts: tuple[tuple[str, int], ...] = ()
    mails: frozenset[tuple[str, str]] = frozenset()


def mail_key(address: str, subject: str) -> tuple[str, str]:
    return address.strip().lower(), " ".join(subject.split()).casefold()


def understood(answer, now: float) -> Waiting:
    answer = own_app_answers.record(answer, ANSWER)
    own_app_answers.refuse_an_old_check(answer["checkedAt"], now, OLDEST_CHECK_SECONDS)
    counts, keys = [], set()
    for group in own_app_answers.named_records(answer["groups"], GROUP):
        mails = [own_app_answers.record(entry, MAIL) for entry in group["mails"]]
        if group["needsAnswer"] and mails:
            counts.append((group["name"], len(mails)))
            keys.update(mail_key(mail["from"], mail["subject"]) for mail in mails)
    return Waiting(tuple(counts), frozenset(keys))


def waiting(now: float | None = None, told=lambda found: found):
    now = time.time() if now is None else now
    found = own_app_answers.read(MAIL_SORTER, PATH, lambda answer: told(understood(answer, now)))
    return told(Waiting()) if found is None else found


def hints() -> frozenset[tuple[str, str]]:
    try:
        return waiting().mails
    except WebAppError:
        return frozenset()
