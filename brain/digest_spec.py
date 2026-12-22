import re

import secret_scrub
import watchers

CALENDAR, TASKS, NOTES, MAIL = "calendar", "tasks", "notes", "mail"
SHOWN_DIGEST = "show_digest"
OWN_PARTS = {CALENDAR: "your calendar", TASKS: "your tasks and deadlines", NOTES: "your new notes",
             MAIL: "how many unread emails you have"}
SHORT, LONG = "short", "long"
MOST_POINTS = {SHORT: 2, LONG: 4}
MOST_TOPICS = 8
MOST_TOPIC_CHARS = 80
MOST_TITLE_CHARS = 60
TITLE_START = "Digest: "
TITLE_TOPICS = 3
CUT_MARK = "..."
HOLDS_AN_ADDRESS = re.compile(r"https?://|www\.|\S@\S", re.IGNORECASE)
HAS_A_LETTER = re.compile(r"[^\W_]")

NOTHING_CHOSEN = "Name at least one topic, or one of your calendar, tasks, notes or unread mail count."
TOO_MANY_TOPICS = "A digest covers at most {most} topics, and that is {given}. Leave some out, or make a second digest."
TOPIC_TOO_LONG = "A topic is a few words, at most {most} characters: \"{start}\" is longer."
TOPIC_IS_AN_ADDRESS = "A topic is a few words, not a link or an email address."
TOPIC_IS_A_SECRET = "One of those topics looks like a password or a key, and topics are sent to the web search, so I left it all alone."
TOPICS_ARE_A_LIST = "topics is a list of short texts"
OWN_IS_A_LIST = "own is a list made of " + ", ".join(OWN_PARTS)
LENGTH_IS = "length is short or long"


class SpecProblem(ValueError):
    pass


def clean_topic(value) -> str:
    if not isinstance(value, str):
        raise SpecProblem(TOPICS_ARE_A_LIST)
    topic = watchers.plain(value, len(value)).strip(" .,;:!?")
    if not HAS_A_LETTER.search(topic):
        raise SpecProblem(TOPICS_ARE_A_LIST)
    if len(topic) > MOST_TOPIC_CHARS:
        raise SpecProblem(TOPIC_TOO_LONG.format(most=MOST_TOPIC_CHARS, start=topic[:MOST_TOPIC_CHARS // 2] + CUT_MARK))
    if HOLDS_AN_ADDRESS.search(topic):
        raise SpecProblem(TOPIC_IS_AN_ADDRESS)
    if secret_scrub.scrubbed_for_sharing(topic) != topic:
        raise SpecProblem(TOPIC_IS_A_SECRET)
    return topic


def clean_topics(values) -> list[str]:
    if not isinstance(values, list):
        raise SpecProblem(TOPICS_ARE_A_LIST)
    topics = {}
    for value in values:
        topic = clean_topic(value)
        topics.setdefault(topic.casefold(), topic)
    if len(topics) > MOST_TOPICS:
        raise SpecProblem(TOO_MANY_TOPICS.format(most=MOST_TOPICS, given=len(topics)))
    return list(topics.values())


def clean_own(values) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(value, str) or value not in OWN_PARTS for value in values):
        raise SpecProblem(OWN_IS_A_LIST)
    return [part for part in OWN_PARTS if part in values]


def clean_length(value) -> str:
    if not isinstance(value, str) or value not in MOST_POINTS:
        raise SpecProblem(LENGTH_IS)
    return value


def checked(topics, own, length) -> dict:
    spec = {"topics": clean_topics(topics), "own": clean_own(own), "length": clean_length(length)}
    if not spec["topics"] and not spec["own"]:
        raise SpecProblem(NOTHING_CHOSEN)
    return spec


def joined(words: list[str]) -> str:
    return " and ".join(part for part in (", ".join(words[:-1]), words[-1]) if part) if words else ""


def shortened(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - len(CUT_MARK)].rstrip(" ,;") + CUT_MARK


def own_title(spec: dict) -> str:
    named = spec["topics"] or [OWN_PARTS[part] for part in spec["own"]]
    more = [f"{len(named) - TITLE_TOPICS} more"] if len(named) > TITLE_TOPICS else []
    return shortened(TITLE_START + joined([*named[:TITLE_TOPICS], *more]), MOST_TITLE_CHARS)
