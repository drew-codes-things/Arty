import logging
import sqlite3
from datetime import datetime

import check_in_apps
import check_in_run
import person_memory
import turn_limits
from prompting import CHECK_IN_NOTE
from reply_rules import ON_A_PHONE_CALL

log = logging.getLogger("brain.check_ins")


def note_for(said: str, messages: list, now: datetime) -> str:
    try:
        return check_in_run.heard(said, messages, now, keeps_the_mood=not turn_limits.is_private())
    except sqlite3.Error as error:
        log.warning("couldn't see whether this chat is a check-in (%s)", type(error).__name__)
        return ""


def with_note(config: dict, said: str, messages: list, client_system: str, is_remote: bool) -> dict:
    if person_memory.is_shared(config) or person_memory.passes_on_words(config) or turn_limits.test_mark():
        return config
    now = datetime.now()
    if ON_A_PHONE_CALL in client_system:
        check_in_apps.apps.heard_on_a_call(now)
    note = note_for(said, messages, now)
    return {**config, CHECK_IN_NOTE: note} if note and not is_remote else config
