import logging

import turn_limits

log = logging.getLogger("brain.notify")

EMAIL = "email"
SERVER = "server"
TASKS = "tasks"
APPROVALS = "approvals"
REMINDERS = "reminders"
CALENDAR = "calendar"
LECTURES = "lectures"
ARTY = "arty"
OTHER = "other"
CATEGORIES = (EMAIL, SERVER, TASKS, APPROVALS, REMINDERS, CALENDAR, LECTURES, ARTY, OTHER)
NOT_DELIVERED = "notification failed: the apps' feed isn't set up"
HELD_FOR_QUIET_HOURS = "held until your quiet hours end"
UNCHECKED_TITLE = "Arty has news"
UNCHECKED_MESSAGE = "I couldn't check these words for private things, so I left them out. Open Arty to see what it was about."

listeners = []
gate = None
looked_over = None


def known_category(value) -> str:
    named = str(value).strip().lower() if isinstance(value, str) else ""
    return named if named in CATEGORIES else OTHER


def is_held(title: str, message: str, urgent: bool, category: str, alert_kind: str | None, actions: list | None = None) -> bool:
    if gate is None:
        return False
    try:
        return bool(gate(title, message, urgent, category, alert_kind, actions))
    except Exception:
        log.exception("the quiet hours gate failed, sending the notification")
        return False


def without_private_words(title: str, message: str) -> tuple[str, str]:
    if looked_over is None:
        return title, message
    try:
        return looked_over(title, message)
    except Exception:
        log.exception("a notification couldn't be looked over, so its words are left out")
        return UNCHECKED_TITLE, UNCHECKED_MESSAGE


def kept_in_the_test(title: str, message: str, actions: list[dict], urgent: bool, category: str) -> str:
    import announcements
    import tryout_tools

    announcements.record_announcement(title, message, actions, urgent, category)
    return tryout_tools.not_sent("notify_user", {}, f"a notification \"{title}\": {message}")


def send(title: str, message: str, actions: list[dict] | None = None, urgent: bool = False, category: str = OTHER,
         alert_kind: str | None = None) -> str:
    """Send to Updates in the phone and desktop apps. actions: [{"label", "url", "callback"}]. Failures are logged,
    never raised, so a notification problem can't break the task that triggered it. `urgent` shows it as an alert."""
    actions = actions or []
    category = known_category(category)
    title, message = without_private_words(title, message)
    if turn_limits.test_mark():
        return kept_in_the_test(title, message, actions, urgent, category)
    if is_held(title, message, urgent, category, alert_kind, actions):
        return HELD_FOR_QUIET_HOURS
    delivered = False
    for listener in listeners:
        try:
            listener(title, message, actions, urgent, category)
            delivered = True
        except Exception:  # a feed problem must never stop the task that sent it
            log.exception("notification listener failed")
    return "sent to Updates in the phone and desktop apps" if delivered else NOT_DELIVERED
