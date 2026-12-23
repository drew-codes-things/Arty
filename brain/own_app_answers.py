import contextvars
import logging
import queue
import threading
from datetime import datetime

import own_web_apps
import secret_scrub
from own_web_apps import AnsweredWithAnError, WebAppError

MOST_SECONDS = 8
MOST_REASON_CHARS = 160
MOST_NAMES = 500
MOST_NAME_CHARS = 200
MOST_CLOCK_DIFFERENCE_SECONDS = 5 * 60

log = logging.getLogger("brain.own_app_answers")


def _in_time(work):
    done = queue.SimpleQueue()

    def run():
        try:
            done.put((work(), None))
        except Exception as error:
            done.put((None, error))
    threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True, name="own-app-answer").start()
    try:
        answer, error = done.get(timeout=MOST_SECONDS)
    except queue.Empty:
        raise WebAppError(f"no whole answer within {MOST_SECONDS} seconds") from None
    if error is not None:
        raise error
    return answer


def _reason(error: Exception) -> str:
    if isinstance(error, AnsweredWithAnError):
        return f"answered {error.status}"
    return secret_scrub.error_text(error)[:MOST_REASON_CHARS]


def read(app: str, path: str, understood):
    try:
        settings = own_web_apps.load_settings(app)
        return None if settings is None else _in_time(
            lambda: understood(own_web_apps.call(settings, "GET", path, seconds=MOST_SECONDS)))
    except (WebAppError, OSError, ValueError, RecursionError) as error:
        log.warning("%s was left out: %r", own_web_apps.APP_NAMES[app], _reason(error))
        raise WebAppError(f"couldn't check {own_web_apps.APP_NAMES[app]}") from None


def record(value, shape: dict[str, tuple[type, ...]]) -> dict:
    if type(value) is not dict or value.keys() != shape.keys() or any(type(value[name]) not in kinds for name, kinds in shape.items()):
        raise WebAppError("an answer in another shape than expected")
    return value


def named_records(values: list, shape: dict[str, tuple[type, ...]]) -> list[dict]:
    if len(values) > MOST_NAMES:
        raise WebAppError("more names than expected")
    found = [record(value, shape) for value in values]
    if any(len(entry["name"]) > MOST_NAME_CHARS for entry in found):
        raise WebAppError("a longer name than expected")
    return found


def moment(text: str) -> float:
    try:
        found = datetime.fromisoformat(text)
        if found.tzinfo is None:
            raise WebAppError("a time without its time zone")
        return found.timestamp()
    except (ValueError, OverflowError):
        raise WebAppError("a time that can't be read") from None


def refuse_an_old_check(checked_at: str, now: float, most_seconds: float) -> None:
    if not -MOST_CLOCK_DIFFERENCE_SECONDS <= now - moment(checked_at) <= most_seconds:
        raise WebAppError("a last check that is too old or still to come")
