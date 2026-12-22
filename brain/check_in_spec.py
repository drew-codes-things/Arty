import re

import digest_spec
import secret_scrub
import watchers
from digest_spec import CALENDAR, TASKS, SpecProblem

MESSAGE, CALL = "message", "call"
WAYS = (MESSAGE, CALL)
OWN_PARTS = {CALENDAR: "what is in your calendar", TASKS: "how many open tasks you have"}
FIELDS = ("about", "own", "way", "when", "wait_minutes")
TITLE = "Check-in"
MOST_ABOUT_CHARS = 120
DEFAULT_WAIT_MINUTES, LEAST_WAIT_MINUTES, MOST_WAIT_MINUTES = 30, 5, 240
HAS_A_LETTER = re.compile(r"[^\W_]")

ABOUT_IS_TEXT = "about is a short text: what I should ask you about"
ABOUT_TOO_LONG = f"What I ask about is a few words, at most {MOST_ABOUT_CHARS} characters."
ABOUT_IS_AN_ADDRESS = "What I ask about is a few words, not a link or an email address."
ABOUT_IS_A_SECRET = "That looks like it holds a password or a key, so I kept none of it. Say it in other words."
OWN_IS_A_LIST = "own is a list made of " + ", ".join(OWN_PARTS)
WAY_IS = "way is message or call"
WAIT_IS = f"wait_minutes is a whole number from {LEAST_WAIT_MINUTES} to {MOST_WAIT_MINUTES}"


def clean_about(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SpecProblem(ABOUT_IS_TEXT)
    about = watchers.plain(value, len(value)).strip(" .,;:!?")
    if len(about) > MOST_ABOUT_CHARS:
        raise SpecProblem(ABOUT_TOO_LONG)
    if about and not HAS_A_LETTER.search(about):
        raise SpecProblem(ABOUT_IS_TEXT)
    if digest_spec.HOLDS_AN_ADDRESS.search(about):
        raise SpecProblem(ABOUT_IS_AN_ADDRESS)
    if secret_scrub.scrubbed_for_sharing(about) != about:
        raise SpecProblem(ABOUT_IS_A_SECRET)
    return about


def clean_own(values) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(value, str) or value not in OWN_PARTS for value in values):
        raise SpecProblem(OWN_IS_A_LIST)
    return [part for part in OWN_PARTS if part in values]


def clean_way(value) -> str:
    if not isinstance(value, str) or value not in WAYS:
        raise SpecProblem(WAY_IS)
    return value


def clean_wait(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not LEAST_WAIT_MINUTES <= value <= MOST_WAIT_MINUTES:
        raise SpecProblem(WAIT_IS)
    return value


def checked(given: dict) -> dict:
    return {"about": clean_about(given.get("about")), "own": clean_own(given.get("own", [])), "way": clean_way(given.get("way", MESSAGE)),
            "wait_minutes": clean_wait(given.get("wait_minutes", DEFAULT_WAIT_MINUTES))}
