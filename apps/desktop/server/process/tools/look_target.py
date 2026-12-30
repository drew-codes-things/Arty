import re

from process.vision import chat_lines

MIN_NAME_CHARS = 3
CHAT_APPS = frozenset({"discord", "slack", "whatsapp", "telegram", "telegramdesktop", "signal", "teams", "ms teams", "microsoft teams",
                       "messenger", "element", "messages"})
PLAIN_WORDS = frozenset({"calendar", "code", "documents", "edge", "element", "files", "mail", "maps", "messages", "messenger", "music",
                         "notes", "photos", "preview", "settings", "signal", "teams", "terminal", "videos", "word"})
GENERAL_ENDINGS = frozenset({"desktop", "app", "client"})
ALSO_CALLED = {"code": "visual studio code", "ms-teams": "microsoft teams", "msedge": "microsoft edge", "telegramdesktop": "telegram",
               "winword": "word"}
WANTS_EVERYTHING = re.compile(r"\b(?:whole|entire|full) (?:screen|desktop)\b|\ball (?:of )?(?:my|the) (?:windows|screens?)\b"
                              r"|\beverything (?:on|that)\b|\bwhat(?:['’]s| is) open\b", re.I)
WANTS_THE_FRONT = re.compile(r"\b(?:this|the (?:front|active|current|focused)) window\b", re.I)


def names_of(app):
    known = app.strip().casefold()
    dotted = [part for part in known.split(".") if part not in GENERAL_ENDINGS]
    parts = {known, known.replace("-", " ").replace("_", " "), ALSO_CALLED.get(known, ""), dotted[-1] if dotted else ""}
    return {name for part in parts if len(name := part.strip()) >= MIN_NAME_CHARS}


def _is_said(name, question):
    said = rf"(?<!\w){re.escape(name)}(?!\w)"
    if name in PLAIN_WORDS:
        said = rf"\b(?:in|on|from) (?:my |the )?{said}|{said} (?:window|app)\b"
    return bool(re.search(said, question, re.I))


def only_one(windows, front):
    if len(windows) > 1 and len({window.app for window in windows}) == 1 and front is not None:
        windows = [window for window in windows if (window.app, window.title) == tuple(front)[:2]]
    return windows[0] if len(windows) == 1 else None


def _words(text):
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _shares_a_name(app, wanted):
    program, asked = _words(app), _words(wanted)
    shared = program & asked
    return len("".join(shared)) >= MIN_NAME_CHARS and shared in (program, asked)


def _is_called(app, wanted):
    return bool(wanted) and (wanted == app.strip().casefold() or wanted in names_of(app))


def named_window(named, windows, front):
    wanted = named.strip().casefold().removesuffix(".desktop")
    of_the_program = ([window for window in windows if _is_called(window.app, wanted)]
                      or [window for window in windows if any(_shares_a_name(name, wanted) for name in names_of(window.app))])
    titled = [window for window in of_the_program if window.title.strip().casefold() == wanted]
    return only_one(titled or of_the_program, front)


def meant_by(question, windows, front):
    if WANTS_EVERYTHING.search(question):
        return None
    named = [window for window in windows if any(_is_said(name, question) for name in names_of(window.app))]
    if named:
        return only_one(named, front)
    if WANTS_THE_FRONT.search(question):
        return only_one([window for window in windows if front is not None and (window.app, window.title) == tuple(front)[:2]], front)
    if chat_lines.asks_for_the_latest(question):
        return only_one([window for window in windows if names_of(window.app) & CHAT_APPS], front)
    return None
