import json
import logging
import math
import urllib.request

import app_settings
import settings
import turn_limits
import writing_habits

log = logging.getLogger("brain.voice_checker")

ANSWER_SECONDS = 3.0
MOST_TEXT_CHARS = 20_000
MOST_ANSWER_BYTES = 64 * 1024
MOST_DIFFERENCES = 10
AS_WORDS = {writing_habits.SENTENCE_LENGTH: math.exp, writing_habits.LENGTH_SPREAD: math.expm1}


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)


def is_on() -> bool:
    return app_settings.is_safe_address(settings.VOICE_CHECKER_URL)


def shared_habits(profile: dict) -> dict[str, float]:
    found = {habit: writing_habits.usual(profile, habit) for habit in writing_habits.HABITS}
    return {habit: round(AS_WORDS.get(habit, float)(value), 2) for habit, value in found.items() if value is not None}


def understood(answer) -> list[tuple[str, bool]]:
    items = answer.get("differences") if isinstance(answer, dict) else None
    return [(item["habit"], item["more"]) for item in (items if isinstance(items, list) else [])[:MOST_DIFFERENCES]
            if isinstance(item, dict) and item.get("habit") in writing_habits.HABITS and isinstance(item.get("more"), bool)]


def differences(profile: dict, text: str) -> list[tuple[str, bool]]:
    if not is_on() or turn_limits.is_private() or turn_limits.test_mark():
        return []
    body = json.dumps({"text": text[:MOST_TEXT_CHARS], "habits": shared_habits(profile)}).encode()
    request = urllib.request.Request(settings.VOICE_CHECKER_URL, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with _OPENER.open(request, timeout=ANSWER_SECONDS) as response:
            return understood(json.loads(response.read(MOST_ANSWER_BYTES)))
    except (OSError, ValueError, TypeError) as error:
        log.warning("the voice checker gave no usable answer, so its part is left out: %s", type(error).__name__)
        return []
