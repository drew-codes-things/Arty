import math
import re
import threading
import time

import notify
import store


announced = threading.Condition()
CHECK_IN_BUTTON = re.compile(r"c:(?P<id>\d{1,9}):(?P<action>[a-z]+)")
OPENER_BUTTON = re.compile(r"o:(?P<action>[a-z]+)")
TASK_BUTTON = re.compile(r"t:(?P<id>\d+):(?P<action>[a-z]+)(?::(?P<card>[0-9a-f]*))?")
ANNOUNCEMENT_WAIT_SECONDS = 55  # under Cloudflare's 100 s request limit


def record_announcement(title, message, actions, urgent, category=notify.OTHER):
    """notify.send listener: keeps a copy of each notification for the desktop and phone apps."""
    if buttons := [found for action in actions if (found := CHECK_IN_BUTTON.fullmatch(str(action.get("callback", ""))))]:
        store.add_check_in_announcement(int(buttons[0]["id"]), title, message, [found["action"] for found in buttons], category)
        return tell_the_apps()
    if steps := [found["action"] for action in actions if (found := OPENER_BUTTON.fullmatch(str(action.get("callback", ""))))]:
        store.add_announcement(store.OPENER_KIND, title, message, actions=steps, category=category)
        return tell_the_apps()
    answers = [found for action in actions if (found := TASK_BUTTON.fullmatch(str(action.get("callback", ""))))]
    task_ids = {int(found["id"]) for found in answers}
    kind = "approval" if task_ids else "reminder" if title.startswith(("⏰", "📅")) else "alert" if urgent else "message"
    store.add_announcement(kind, title, message, next(iter(task_ids), None),
                           [found["action"] for found in answers], category=notify.known_category(category),
                           card=next((found["card"] for found in answers if found["card"]), ""))
    tell_the_apps()


def tell_the_apps():
    with announced:
        announced.notify_all()


def wait_seconds(wait) -> float:
    seconds = float(wait)
    if not math.isfinite(seconds):
        raise ValueError("wait must be a finite number of seconds")
    return min(max(seconds, 0.0), ANNOUNCEMENT_WAIT_SECONDS)


def wait_for_announcements(after: int, wait: float) -> list[dict]:
    deadline = time.time() + wait_seconds(wait)
    with announced:
        while True:
            found = store.list_announcements(after)
            remaining = deadline - time.time()
            if found or remaining <= 0:
                return found
            announced.wait(remaining)
